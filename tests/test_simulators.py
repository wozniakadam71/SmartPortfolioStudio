import unittest

import pandas as pd

from src.simulators import (
    STRESS_TEST_PRESETS,
    calculate_averaging_simulation,
    calculate_fire_metrics,
    run_portfolio_stress_test,
)


class TestAveragingSimulation(unittest.TestCase):
    def test_average_down_with_budget_and_target(self):
        # 10 szt. @ 100 zł, kurs 50 zł, dopłata 500 zł -> +10 szt., nowa średnia 75 zł
        res = calculate_averaging_simulation(
            current_qty=10.0,
            current_avg_price=100.0,
            current_market_price=50.0,
            added_budget_native=500.0,
            target_avg_price=75.0,
        )
        self.assertAlmostEqual(res["added_qty"], 10.0, places=4)
        self.assertAlmostEqual(res["new_total_qty"], 20.0, places=4)
        self.assertAlmostEqual(res["new_avg_price"], 75.0, places=4)
        self.assertAlmostEqual(res["breakeven_move_pct"], 50.0, places=2)
        self.assertTrue(res["target_possible"])
        self.assertAlmostEqual(res["required_qty_for_target"], 10.0, places=4)
        self.assertAlmostEqual(res["required_budget_for_target"], 500.0, places=2)

    def test_average_up_and_impossible_target(self):
        res_up = calculate_averaging_simulation(
            current_qty=10.0,
            current_avg_price=50.0,
            current_market_price=100.0,
            target_avg_price=75.0,
        )
        self.assertTrue(res_up["target_possible"])
        self.assertAlmostEqual(res_up["required_qty_for_target"], 10.0, places=4)

        res_imp = calculate_averaging_simulation(
            current_qty=10.0,
            current_avg_price=100.0,
            current_market_price=50.0,
            target_avg_price=40.0,
        )
        self.assertFalse(res_imp["target_possible"])
        self.assertIsNone(res_imp["required_budget_for_target"])


class TestFIREMetrics(unittest.TestCase):
    def test_fire_number_and_horizon_reached(self):
        res = calculate_fire_metrics(
            initial_balance=500000.0,
            monthly_contribution=5000.0,
            annual_return_pct=8.0,
            annual_inflation_pct=3.0,
            years=20,
            monthly_expense_today=5000.0,
            swr_pct=4.0,
            apply_belka=True,
        )
        # 5000 * 12 / 0.04 = 1 500 000 zł
        self.assertAlmostEqual(res["fire_target_real"], 1_500_000.0, places=2)
        self.assertTrue(res["fire_reached_within_horizon"])
        self.assertIsNotNone(res["fire_years_needed"])
        self.assertLessEqual(res["fire_years_needed"], 20.0)
        self.assertGreater(res["final_passive_monthly_real"], 5000.0)
        self.assertEqual(len(res["real_values"]), 20 * 12 + 1)

    def test_fire_disabled_and_unreached_case(self):
        res_off = calculate_fire_metrics(
            initial_balance=10000.0,
            monthly_contribution=1000.0,
            annual_return_pct=6.0,
            annual_inflation_pct=3.0,
            years=10,
            monthly_expense_today=0.0,
        )
        self.assertEqual(res_off["fire_target_real"], 0.0)
        self.assertIsNone(res_off["fire_years_needed"])
        self.assertFalse(res_off["fire_reached_within_horizon"])


class TestStressTest(unittest.TestCase):
    def test_selective_fx_and_bond_cushion(self):
        valued = pd.DataFrame(
            [
                {
                    "Nazwa": "S&P 500 (ETF)",
                    "Kategoria": "📈 Akcje / ETF",
                    "Waluta": "USD",
                    "Wartość (PLN)": 10000.0,
                },
                {
                    "Nazwa": "Obligacje EDO",
                    "Kategoria": "🏦 Obligacje / Bezpieczne",
                    "Waluta": "PLN",
                    "Wartość (PLN)": 10000.0,
                },
            ]
        )
        res = run_portfolio_stress_test(
            valued,
            {"equity_pct": -30.0, "bonds_pct": 5.0, "gold_pct": 0.0, "crypto_pct": -50.0, "fx_pct": -10.0},
        )
        # Akcje USD: 10000 * 0.7 * 0.9 = 6300; Obligacje PLN (bez FX!): 10000 * 1.05 = 10500
        self.assertAlmostEqual(res["current_total_pln"], 20000.0, places=2)
        self.assertAlmostEqual(res["stressed_total_pln"], 16800.0, places=2)
        self.assertAlmostEqual(res["delta_pln"], -3200.0, places=2)
        self.assertAlmostEqual(res["delta_pct"], -16.0, places=2)
        # Gdyby wszystko było w akcjach (-30%): 14000 -> poduszka = +2800 zł
        self.assertAlmostEqual(res["cushion_vs_100pct_equity_pln"], 2800.0, places=2)
        self.assertIn("📉 Krach giełdowy (2008 / COVID)", STRESS_TEST_PRESETS)


if __name__ == "__main__":
    unittest.main()
