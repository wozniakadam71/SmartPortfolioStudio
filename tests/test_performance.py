from datetime import date
import unittest

import pandas as pd

from src.performance import (
    build_equity_curve,
    build_monthly_returns_table,
    calculate_drawdown_series,
    calculate_max_drawdown_from_twr,
    calculate_twr_series,
    calculate_xirr,
)


class TestXIRR(unittest.TestCase):
    def test_exact_one_year_gain(self):
        rate = calculate_xirr([(date(2025, 1, 1), -1000.0), (date(2026, 1, 1), 1100.0)])
        self.assertIsNotNone(rate)
        self.assertAlmostEqual(rate, 0.10, places=4)

    def test_exact_one_year_loss(self):
        rate = calculate_xirr([(date(2025, 1, 1), -1000.0), (date(2026, 1, 1), 800.0)])
        self.assertIsNotNone(rate)
        self.assertAlmostEqual(rate, -0.20, places=4)

    def test_multiple_cashflows_npv_zero(self):
        flows = [
            (date(2024, 1, 1), -1000.0),
            (date(2024, 7, 1), -500.0),
            (date(2025, 1, 1), -1200.0),
            (date(2026, 1, 1), 3200.0),
        ]
        rate = calculate_xirr(flows)
        self.assertIsNotNone(rate)
        d0 = flows[0][0]
        npv = sum(amt / ((1.0 + rate) ** ((d - d0).days / 365.0)) for d, amt in flows)
        self.assertAlmostEqual(npv, 0.0, places=4)

    def test_edge_cases(self):
        self.assertIsNone(calculate_xirr([]))
        self.assertIsNone(calculate_xirr([(date(2025, 1, 1), -1000.0)]))
        self.assertIsNone(calculate_xirr([(date(2025, 1, 1), -1000.0), (date(2025, 1, 1), 1100.0)]))
        self.assertEqual(calculate_xirr([(date(2025, 1, 1), -1000.0), (date(2026, 1, 1), 0.0)]), -1.0)


class TestTWRAndDrawdown(unittest.TestCase):
    def test_twr_is_neutral_to_deposits(self):
        idx = pd.date_range("2025-01-01", periods=4, freq="D")
        values = pd.Series([1000.0, 1100.0, 11100.0, 11100.0], index=idx)
        flows = pd.Series([1000.0, 0.0, 10000.0, 0.0], index=idx)
        twr = calculate_twr_series(values, flows)
        self.assertAlmostEqual(float(twr.iloc[-1]), 0.10, places=6)

    def test_max_drawdown_ignores_deposits(self):
        idx = pd.date_range("2025-01-01", periods=4, freq="D")
        values = pd.Series([1000.0, 800.0, 5800.0, 5800.0], index=idx)
        flows = pd.Series([1000.0, 0.0, 5000.0, 0.0], index=idx)
        twr = calculate_twr_series(values, flows)
        dd = calculate_max_drawdown_from_twr(twr)
        self.assertAlmostEqual(dd, -0.20, places=6)

    def test_calculate_drawdown_series(self):
        idx = pd.date_range("2025-01-01", periods=4, freq="D")
        twr = pd.Series([0.0, 0.20, 0.08, 0.25], index=idx)
        dd = calculate_drawdown_series(twr)
        self.assertAlmostEqual(float(dd.iloc[0]), 0.0, places=4)
        self.assertAlmostEqual(float(dd.iloc[1]), 0.0, places=4)
        # 1.08 / 1.20 - 1 = -0.10 => -10%
        self.assertAlmostEqual(float(dd.iloc[2]), -10.0, places=4)
        self.assertAlmostEqual(float(dd.iloc[3]), 0.0, places=4)

    def test_build_monthly_returns_table(self):
        dates = pd.to_datetime(
            ["2025-11-01", "2025-11-30", "2025-12-31", "2026-01-31", "2026-02-28"]
        )
        # wealth: 1.00 -> 1.10 (+10% Lis) -> 1.21 (+10% Gru) -> 1.1495 (-5% Sty) -> 1.26445 (+10% Lut)
        twr_pct = pd.Series([0.0, 10.0, 21.0, 14.95, 26.445], index=dates)
        hist = pd.DataFrame({"TWR (%)": twr_pct}, index=dates)
        tbl = build_monthly_returns_table(hist)
        self.assertEqual(list(tbl["Rok"]), [2026, 2025])
        row_2025 = tbl[tbl["Rok"] == 2025].iloc[0]
        row_2026 = tbl[tbl["Rok"] == 2026].iloc[0]
        self.assertAlmostEqual(float(row_2025["Lis"]), 10.0, places=2)
        self.assertAlmostEqual(float(row_2025["Gru"]), 10.0, places=2)
        self.assertAlmostEqual(float(row_2025["Rok (%)"]), 21.0, places=2)
        self.assertTrue(pd.isna(row_2025["Sty"]))
        self.assertAlmostEqual(float(row_2026["Sty"]), -5.0, places=2)
        self.assertAlmostEqual(float(row_2026["Lut"]), 10.0, places=2)
        self.assertAlmostEqual(float(row_2026["Rok (%)"]), 4.5, places=2)


class TestBuildEquityCurve(unittest.TestCase):
    def test_purchase_date_and_benchmark_pme(self):
        market_df = pd.DataFrame(
            [
                {"ticker": "AAA", "quantity": 10.0, "avg_price": 100.0, "timestamp": "2026-01-01", "Koszt (PLN)": 1000.0},
                {"ticker": "BBB", "quantity": 5.0, "avg_price": 200.0, "timestamp": "2026-01-03", "Koszt (PLN)": 1000.0},
            ]
        )
        idx = pd.date_range("2026-01-01", "2026-01-05", freq="D")
        prices = pd.DataFrame(
            {
                "AAA": [100.0, 105.0, 110.0, 110.0, 120.0],
                "BBB": [190.0, 195.0, 200.0, 210.0, 220.0],
            },
            index=idx,
        )
        bench = pd.Series([100.0, 100.0, 100.0, 110.0, 110.0], index=idx)

        res = build_equity_curve(
            market_positions=market_df,
            bonds_df=pd.DataFrame(),
            price_history_pln=prices,
            benchmark_series_pln=bench,
            as_of_date=date(2026, 1, 5),
        )
        hist = res["history_df"]
        # Dzień 1: tylko AAA (10 * 100 = 1000)
        self.assertAlmostEqual(float(hist.loc["2026-01-01", "Wartość Portfela (PLN)"]), 1000.0)
        # Dzień 2: nadal tylko AAA (10 * 105 = 1050)
        self.assertAlmostEqual(float(hist.loc["2026-01-02", "Wartość Portfela (PLN)"]), 1050.0)
        # Dzień 3: AAA (1100) + BBB (1000) = 2100
        self.assertAlmostEqual(float(hist.loc["2026-01-03", "Wartość Portfela (PLN)"]), 2100.0)
        # Dzień 5: AAA (1200) + BBB (1100) = 2300
        self.assertAlmostEqual(res["final_value"], 2300.0)
        self.assertAlmostEqual(res["total_invested"], 2000.0)
        # Benchmark PME: kupione 10 szt. po 100 i 10 szt. po 100 -> 20 szt. * 110 = 2200
        self.assertAlmostEqual(res["benchmark_final_value"], 2200.0)
        self.assertIn("Drawdown (%)", hist.columns)
        self.assertIn("Benchmark Drawdown (%)", hist.columns)
        self.assertTrue((hist["Drawdown (%)"] <= 0.0).all())

    def test_bond_and_missing_ticker_fallback(self):
        market_df = pd.DataFrame(
            [{"ticker": "MISSING", "quantity": 2.0, "avg_price": 250.0, "timestamp": "2026-01-01", "Koszt (PLN)": 500.0}]
        )
        bonds_df = pd.DataFrame(
            [
                {
                    "series": "TOS0129",
                    "bond_type": "TOS",
                    "units": 10.0,
                    "purchase_date": "2026-01-03",
                    "maturity_date": "2029-01-03",
                    "first_rate": 6.0,
                    "margin": 0.0,
                    "early_redemption_fee": 1.0,
                }
            ]
        )
        res = build_equity_curve(
            market_positions=market_df,
            bonds_df=bonds_df,
            price_history_pln=pd.DataFrame(),
            as_of_date=date(2026, 1, 10),
        )
        hist = res["history_df"]
        # Przed zakupem obligacji: tylko fallback MISSING = 500 zł
        self.assertAlmostEqual(float(hist.loc["2026-01-02", "Wartość Portfela (PLN)"]), 500.0)
        # Po zakupie obligacji: 500 + 1000 + narosłe odsetki
        self.assertGreater(res["final_value"], 1500.0)
        self.assertAlmostEqual(res["total_invested"], 1500.0)


if __name__ == "__main__":
    unittest.main()
