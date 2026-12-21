from contextlib import closing
from datetime import date
import os
import sqlite3
import tempfile
import unittest

import pandas as pd

from src.database import PortfolioDB
from src.performance import build_equity_curve
from src.taxes import calculate_fifo_lots_and_realized, summarize_pit38_by_year


class TestFIFOTaxEngine(unittest.TestCase):
    def test_fifo_multi_lot_and_fees(self):
        tx = pd.DataFrame(
            [
                {"id": 1, "ticker": "PKO.WA", "quantity": 5.0, "avg_price": 100.0, "timestamp": "2025-01-10", "currency": "PLN", "fx_rate": 1.0, "tx_type": "BUY", "fee": 5.0, "account": "XTB"},
                {"id": 2, "ticker": "PKO.WA", "quantity": 5.0, "avg_price": 200.0, "timestamp": "2025-02-10", "currency": "PLN", "fx_rate": 1.0, "tx_type": "BUY", "fee": 5.0, "account": "XTB"},
                {"id": 3, "ticker": "PKO.WA", "quantity": 7.0, "avg_price": 250.0, "timestamp": "2025-06-15", "currency": "PLN", "fx_rate": 1.0, "tx_type": "SELL", "fee": 10.0, "account": "XTB"},
            ]
        )
        res = calculate_fifo_lots_and_realized(tx)
        sales = res["realized_sales"]
        self.assertEqual(len(sales), 1)
        # Koszt: 5*(101) + 2*(201) + 10 = 505 + 402 + 10 = 917
        # Przychód: 7*250 = 1750 -> Zysk: 833
        self.assertAlmostEqual(float(sales.iloc[0]["proceeds_pln"]), 1750.0, places=2)
        self.assertAlmostEqual(float(sales.iloc[0]["cost_pln"]), 917.0, places=2)
        self.assertAlmostEqual(float(sales.iloc[0]["gain_pln"]), 833.0, places=2)
        # Pozostały lot: 3 szt. z drugiego zakupu (koszt 3 * 201 = 603)
        self.assertEqual(len(res["open_lots"]), 1)
        self.assertAlmostEqual(float(res["open_lots"][0]["quantity"]), 3.0)
        self.assertAlmostEqual(float(res["open_lots"][0]["cost_pln"]), 603.0, places=2)

    def test_account_separation_and_ike_exemption(self):
        tx = pd.DataFrame(
            [
                {"id": 1, "ticker": "AAPL", "quantity": 2.0, "avg_price": 100.0, "timestamp": "2025-01-01", "currency": "USD", "fx_rate": 4.0, "tx_type": "BUY", "account": "XTB"},
                {"id": 2, "ticker": "AAPL", "quantity": 2.0, "avg_price": 150.0, "timestamp": "2025-01-02", "currency": "USD", "fx_rate": 4.0, "tx_type": "BUY", "account": "IKE"},
                {"id": 3, "ticker": "AAPL", "quantity": 2.0, "avg_price": 200.0, "timestamp": "2025-05-01", "currency": "USD", "fx_rate": 4.0, "tx_type": "SELL", "account": "IKE"},
            ]
        )
        res = calculate_fifo_lots_and_realized(tx)
        # Sprzedaż z IKE nie naruszyła lotu na XTB
        self.assertEqual(len(res["open_lots"]), 1)
        self.assertEqual(res["open_lots"][0]["account"], "XTB")
        # Zysk z IKE wyłączony z PIT-38
        pit = summarize_pit38_by_year(res["realized_sales"], res["dividends"], 2025)
        self.assertEqual(pit["total_tax_due_pl_pln"], 0.0)
        self.assertAlmostEqual(pit["exempt_sales_gain_pln"], 400.0, places=2)

    def test_dividend_wht_and_belka_rules(self):
        tx = pd.DataFrame(
            [
                # Polska dywidenda: 19% WHT -> 0 zł dopłaty w PL
                {"id": 1, "ticker": "PKO.WA", "quantity": 1.0, "avg_price": 100.0, "timestamp": "2025-05-01", "currency": "PLN", "fx_rate": 1.0, "tx_type": "DIVIDEND", "tax_withheld": 19.0, "account": "XTB"},
                # USA z W-8BEN (15% WHT): 4% dopłaty w PL
                {"id": 2, "ticker": "KO", "quantity": 1.0, "avg_price": 100.0, "timestamp": "2025-06-01", "currency": "USD", "fx_rate": 4.0, "tx_type": "DIVIDEND", "tax_withheld": 15.0, "account": "XTB"},
                # Zagraniczna 30% WHT: odliczenie ograniczone do 15% -> nadal 4% dopłaty w PL
                {"id": 3, "ticker": "BADWHT", "quantity": 1.0, "avg_price": 100.0, "timestamp": "2025-07-01", "currency": "USD", "fx_rate": 4.0, "tx_type": "DIVIDEND", "tax_withheld": 30.0, "account": "XTB"},
            ]
        )
        res = calculate_fifo_lots_and_realized(tx)
        divs = res["dividends"]
        self.assertAlmostEqual(float(divs.iloc[0]["tax_due_pl_pln"]), 0.0, places=2)
        self.assertAlmostEqual(float(divs.iloc[1]["tax_due_pl_pln"]), 16.0, places=2)
        self.assertAlmostEqual(float(divs.iloc[2]["tax_due_pl_pln"]), 16.0, places=2)

    def test_pit38_year_filter_and_loss(self):
        tx = pd.DataFrame(
            [
                {"id": 1, "ticker": "AAA", "quantity": 10.0, "avg_price": 100.0, "timestamp": "2024-01-01", "currency": "PLN", "fx_rate": 1.0, "tx_type": "BUY", "account": "XTB"},
                {"id": 2, "ticker": "AAA", "quantity": 10.0, "avg_price": 80.0, "timestamp": "2025-03-01", "currency": "PLN", "fx_rate": 1.0, "tx_type": "SELL", "account": "XTB"},
            ]
        )
        res = calculate_fifo_lots_and_realized(tx)
        pit_2025 = summarize_pit38_by_year(res["realized_sales"], res["dividends"], 2025)
        self.assertAlmostEqual(pit_2025["sales_profit_pln"], -200.0, places=2)
        self.assertEqual(pit_2025["capital_gains_tax_pln"], 0.0)
        pit_2024 = summarize_pit38_by_year(res["realized_sales"], res["dividends"], 2024)
        self.assertEqual(pit_2024["sales_revenue_pln"], 0.0)


class TestDatabasePhase3AndEquityCurve(unittest.TestCase):
    def test_db_sell_dividend_and_migration(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "phase3.db")
            with closing(sqlite3.connect(db_path)) as conn:
                conn.execute(
                    """
                    CREATE TABLE portfolio (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ticker TEXT NOT NULL,
                        quantity REAL NOT NULL,
                        avg_price REAL NOT NULL,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                conn.execute("INSERT INTO portfolio (ticker, quantity, avg_price) VALUES ('AAPL', 5.0, 150.0)")
                conn.commit()

            db = PortfolioDB(db_path)
            db.add_sell("AAPL", 2.0, 200.0, timestamp="2026-01-10 12:00:00", currency="USD", fx_rate=4.0, fee=1.0, account="XTB")
            db.add_dividend("AAPL", 10.0, timestamp="2026-02-01 12:00:00", currency="USD", fx_rate=4.0, tax_withheld=1.5, account="XTB")

            all_rows = db.get_portfolio()
            self.assertEqual(len(all_rows), 3)
            types = set(all_rows["tx_type"].tolist())
            self.assertEqual(types, {"BUY", "SELL", "DIVIDEND"})

    def test_equity_curve_handles_sell_and_dividend(self):
        market_df = pd.DataFrame(
            [
                {"ticker": "AAA", "quantity": 10.0, "avg_price": 100.0, "timestamp": "2026-01-01", "Koszt (PLN)": 1000.0, "tx_type": "BUY"},
                {"ticker": "AAA", "quantity": 4.0, "avg_price": 120.0, "timestamp": "2026-01-03", "Koszt (PLN)": 480.0, "tx_type": "SELL"},
                {"ticker": "AAA", "quantity": 1.0, "avg_price": 20.0, "timestamp": "2026-01-04", "Koszt (PLN)": 20.0, "tx_type": "DIVIDEND"},
            ]
        )
        idx = pd.date_range("2026-01-01", "2026-01-05", freq="D")
        prices = pd.DataFrame({"AAA": [100.0, 110.0, 120.0, 120.0, 130.0]}, index=idx)

        res = build_equity_curve(
            market_positions=market_df,
            bonds_df=pd.DataFrame(),
            price_history_pln=prices,
            as_of_date=date(2026, 1, 5),
        )
        hist = res["history_df"]
        # Dzień 2: 10 * 110 = 1100
        self.assertAlmostEqual(float(hist.loc["2026-01-02", "Wartość Portfela (PLN)"]), 1100.0)
        # Dzień 3 (po sprzedaży 4 szt.): 6 * 120 = 720
        self.assertAlmostEqual(float(hist.loc["2026-01-03", "Wartość Portfela (PLN)"]), 720.0)
        # Dzień 5: 6 * 130 = 780 (dywidenda nie zmienia liczby akcji)
        self.assertAlmostEqual(res["final_value"], 780.0)


if __name__ == "__main__":
    unittest.main()
