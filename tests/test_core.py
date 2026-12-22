from contextlib import closing
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

import numpy as np
import pandas as pd

from src.analyzer import StockAnalyzer
from src.backtester import SimpleBacktester
from src.config import assign_category, format_asset_name, infer_currency_from_ticker
from src.data import calculate_bond_value, flatten_ohlcv_dataframe
from src.database import PortfolioDB, WatchlistDB


class TestConfigHelpers(unittest.TestCase):
    def test_assign_category(self):
        self.assertEqual(assign_category("#OBLIGACJE_EDO_6.0%_2035-01-01"), "🏦 Obligacje / Bezpieczne")
        self.assertEqual(assign_category("GC=F"), "🥇 Surowce / Złoto")
        self.assertEqual(assign_category("BTC-USD"), "🪙 Krypto")
        self.assertEqual(assign_category("CSPX.L"), "📈 Akcje / ETF")

    def test_infer_currency(self):
        self.assertEqual(infer_currency_from_ticker("CSPX.L"), "USD")
        self.assertEqual(infer_currency_from_ticker("IWDA.L"), "USD")
        self.assertEqual(infer_currency_from_ticker("IS3N.DE"), "EUR")
        self.assertEqual(infer_currency_from_ticker("CDR.WA"), "PLN")
        self.assertEqual(infer_currency_from_ticker("#OBLIGACJE_EDO_6.0%_2035-01-01"), "PLN")
        self.assertEqual(infer_currency_from_ticker("VOD.L"), "GBP")

    def test_format_asset_name(self):
        self.assertEqual(format_asset_name("#OBLIGACJE_EDO_6.0%_2035-01-01"), "Obligacje EDO 6.0%")
        self.assertEqual(format_asset_name("#OBLIGACJE_EDO_6.0%_2035-01-01", with_emoji=True), "🏦 Obligacje EDO 6.0%")
        self.assertEqual(format_asset_name("CDR.WA"), "CD Projekt")
        self.assertEqual(format_asset_name("UNKNOWN"), "UNKNOWN")


class TestStockAnalyzer(unittest.TestCase):
    def _make_df(self, closes):
        idx = pd.date_range("2025-01-01", periods=len(closes), freq="D")
        return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": 1000}, index=idx)

    def test_multiindex_flattening(self):
        base = self._make_df([100.0, 102.0, 104.0])
        base.columns = pd.MultiIndex.from_product([base.columns, ["AAPL"]])
        analyzer = StockAnalyzer(base)
        self.assertFalse(isinstance(analyzer.df.columns, pd.MultiIndex))
        stats = analyzer.basic_stats()
        self.assertAlmostEqual(stats["średnia cena"], 102.0)

    def test_rsi_all_gains_is_100(self):
        df = self._make_df(np.linspace(100.0, 140.0, 30))
        analyzer = StockAnalyzer(df)
        rsi = analyzer.calculate_rsi(window=14)
        self.assertAlmostEqual(float(rsi.iloc[-1]), 100.0)

    def test_rsi_flat_price_is_50(self):
        df = self._make_df([100.0] * 30)
        analyzer = StockAnalyzer(df)
        rsi = analyzer.calculate_rsi(window=14)
        self.assertAlmostEqual(float(rsi.iloc[-1]), 50.0)

    def test_risk_metrics_zero_volatility(self):
        df = self._make_df([100.0] * 10)
        analyzer = StockAnalyzer(df)
        metrics = analyzer.get_risk_metrics()
        self.assertEqual(metrics["sharpe_ratio"], 0.0)
        self.assertEqual(metrics["max_drawdown"], 0.0)

    def test_risk_metrics_drawdown(self):
        df = self._make_df([100.0, 120.0, 60.0, 90.0])
        analyzer = StockAnalyzer(df)
        metrics = analyzer.get_risk_metrics()
        self.assertAlmostEqual(metrics["max_drawdown"], -0.5)


class TestSimpleBacktester(unittest.TestCase):
    def test_valid_run(self):
        df = pd.DataFrame({"Close": [100.0, 150.0]}, index=pd.date_range("2025-01-01", periods=2))
        res = SimpleBacktester(df, initial_capital=1000.0).run_strategy()
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["final_value"], 1500.0)
        self.assertAlmostEqual(res["profit"], 500.0)
        self.assertAlmostEqual(res["roi"], 50.0)

    def test_edge_cases(self):
        self.assertIsNone(SimpleBacktester(pd.DataFrame()).run_strategy())
        self.assertIsNone(SimpleBacktester(pd.DataFrame({"Close": [100.0]})).run_strategy())
        self.assertIsNone(SimpleBacktester(pd.DataFrame({"Close": [0.0, 10.0]})).run_strategy())


class TestDatabaseAndMigration(unittest.TestCase):
    def test_legacy_schema_migration_preserves_data(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "legacy.db")
            with closing(sqlite3.connect(db_path)) as conn:
                conn.execute(
                    """
                    CREATE TABLE portfolio (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ticker TEXT NOT NULL,
                        quantity REAL NOT NULL,
                        avg_price REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO portfolio (ticker, quantity, avg_price) VALUES ('AAPL', 2.0, 150.0)"
                )
                conn.commit()

            db = PortfolioDB(db_path)
            df = db.get_portfolio()
            self.assertEqual(len(df), 1)
            self.assertEqual(df.iloc[0]["ticker"], "AAPL")
            self.assertEqual(df.iloc[0]["status"], "ACTIVE")

            db.add_position(
                "#OBLIGACJE_EDO_6.0%_2025-01-01",
                1.0,
                1000.0,
                timestamp="2020-01-01 12:00:00",
                currency="PLN",
                fx_rate=1.0,
            )
            bond_id = int(db.get_portfolio().iloc[-1]["id"])
            db.mark_matured(bond_id)

            self.assertEqual(len(db.get_portfolio(include_matured=False)), 1)
            self.assertEqual(len(db.get_portfolio(include_matured=True)), 2)

    def test_update_position(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "update.db")
            db = PortfolioDB(db_path)
            db.add_position("MSFT", 1.0, 300.0, timestamp="2024-01-10 12:00:00", currency="USD", fx_rate=4.0)
            pos_id = int(db.get_portfolio().iloc[0]["id"])

            db.update_position(pos_id, 3.5, 410.25, "2025-05-20 12:00:00")
            updated = db.get_portfolio().iloc[0]
            self.assertAlmostEqual(float(updated["quantity"]), 3.5)
            self.assertAlmostEqual(float(updated["avg_price"]), 410.25)
            self.assertEqual(str(updated["timestamp"]), "2025-05-20 12:00:00")

    def test_watchlist_db(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "watchlist.db")
            wdb = WatchlistDB(db_path)
            wdb.add_ticker("AAPL")
            wdb.add_ticker("AAPL")  # duplicate ignored
            self.assertEqual(wdb.get_tickers(), ["AAPL"])
            wdb.remove_ticker("AAPL")
            self.assertEqual(wdb.get_tickers(), [])


class TestDataHelpers(unittest.TestCase):
    def test_flatten_ohlcv_dataframe(self):
        idx = pd.date_range("2025-01-01", periods=2)
        df = pd.DataFrame({("Close", "AAPL"): [100.0, 101.0], ("Open", "AAPL"): [99.0, 100.0]}, index=idx)
        flat = flatten_ohlcv_dataframe(df)
        self.assertListEqual(list(flat.columns), ["Close", "Open"])
        self.assertTrue(flatten_ohlcv_dataframe(pd.DataFrame()).empty)

    def test_bond_value_active_and_matured(self):
        val, rate, matured = calculate_bond_value(
            "#OBLIGACJE_EDO_10.0%_2030-01-01",
            1000.0,
            "2025-01-01 12:00:00",
            as_of_date=datetime(2026, 1, 1, 12, 0, 0),
        )
        self.assertAlmostEqual(rate, 0.10)
        self.assertFalse(matured)
        self.assertGreater(val, 1099.0)
        self.assertLess(val, 1101.0)

        val_matured, _, is_matured = calculate_bond_value(
            "#OBLIGACJE_TOS_10.0%_2025-01-01",
            1000.0,
            "2024-01-01 12:00:00",
            as_of_date=datetime(2027, 1, 1, 12, 0, 0),
        )
        self.assertTrue(is_matured)
        # Wartość zatrzymuje się na dacie wykupu (1 rok, nie 3 lata)
        self.assertLess(val_matured, 1110.0)


class TestPortfolioBulkDelete(unittest.TestCase):
    def test_delete_positions_by_ids(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db = PortfolioDB(os.path.join(tmpdir, "bulk.db"))
            db.add_position("AAPL", 2.0, 180.0, currency="USD", fx_rate=4.0)
            db.add_position("XTB.WA", 5.0, 70.0, currency="PLN", fx_rate=1.0)
            db.add_position("GC=F", 0.5, 0.0, currency="PLN", fx_rate=1.0)
            df_all = db.get_portfolio()
            eq_ids = [
                int(r["id"])
                for _, r in df_all.iterrows()
                if assign_category(str(r["ticker"])) == "📈 Akcje / ETF"
            ]
            self.assertEqual(len(eq_ids), 2)
            removed = db.delete_positions_by_ids(eq_ids)
            self.assertEqual(removed, 2)
            remaining = db.get_portfolio()
            self.assertEqual(len(remaining), 1)
            self.assertEqual(str(remaining.iloc[0]["ticker"]), "GC=F")

    def test_validate_and_restore_backup_bytes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = os.path.join(tmpdir, "source.db")
            dst_path = os.path.join(tmpdir, "target.db")
            other_path = os.path.join(tmpdir, "other.db")

            src_db = PortfolioDB(src_path)
            src_db.add_position("NVDA", 1.0, 120.0, currency="USD", fx_rate=4.0)
            with open(src_path, "rb") as fh:
                valid_bytes = fh.read()

            # Niepoprawne bajty
            ok_bad, _ = PortfolioDB.validate_backup_bytes(b"not a sqlite file")
            self.assertFalse(ok_bad)

            # Poprawny SQLite bez tabeli portfolio
            with closing(sqlite3.connect(other_path)) as conn:
                conn.execute("CREATE TABLE dummy (id INTEGER)")
                conn.commit()
            with open(other_path, "rb") as fh:
                other_bytes = fh.read()
            ok_other, _ = PortfolioDB.validate_backup_bytes(other_bytes)
            self.assertFalse(ok_other)

            # Przywrócenie do istniejącej bazy tworzy .before_restore.bak
            dst_db = PortfolioDB(dst_path)
            dst_db.add_position("AAPL", 5.0, 180.0, currency="USD", fx_rate=4.0)
            ok_res, _ = dst_db.restore_from_bytes(valid_bytes)
            self.assertTrue(ok_res)
            self.assertTrue(os.path.exists(f"{dst_path}.before_restore.bak"))
            restored_df = dst_db.get_portfolio()
            self.assertEqual(len(restored_df), 1)
            self.assertEqual(str(restored_df.iloc[0]["ticker"]), "NVDA")


if __name__ == "__main__":
    unittest.main()
