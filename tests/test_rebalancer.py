import unittest

from src.rebalancer import calculate_dca_rebalancing


class TestDCARebalancer(unittest.TestCase):
    def test_buy_only_allocates_to_underweight_assets(self):
        current = {"Akcje": 7000.0, "Obligacje": 2000.0, "Złoto": 1000.0}
        target = {"Akcje": 50.0, "Obligacje": 30.0, "Złoto": 20.0}
        df = calculate_dca_rebalancing(current, target, contribution_pln=2000.0)

        buy_map = dict(zip(df["Pozycja"], df["Do dokupienia (PLN)"]))
        # Akcje są mocno przeważone -> 0 zł dokupu
        self.assertAlmostEqual(buy_map["Akcje"], 0.0, places=2)
        # Suma dokupów równa dokładnie wpłacie 2000 zł
        self.assertAlmostEqual(df["Do dokupienia (PLN)"].sum(), 2000.0, places=2)
        # Deficyty przy przyszłej wartości 12000: Obligacje=1600, Złoto=1400 -> 1600/3000 i 1400/3000
        self.assertAlmostEqual(buy_map["Obligacje"], 2000.0 * (1600.0 / 3000.0), places=2)
        self.assertAlmostEqual(buy_map["Złoto"], 2000.0 * (1400.0 / 3000.0), places=2)

    def test_auto_normalization_of_weights(self):
        current = {"A": 0.0, "B": 0.0}
        target = {"A": 30.0, "B": 20.0}  # suma 50 -> skalowane do 60% / 40%
        df = calculate_dca_rebalancing(current, target, contribution_pln=1000.0)
        buy_map = dict(zip(df["Pozycja"], df["Do dokupienia (PLN)"]))
        self.assertAlmostEqual(buy_map["A"], 600.0, places=2)
        self.assertAlmostEqual(buy_map["B"], 400.0, places=2)

    def test_zero_contribution(self):
        current = {"A": 600.0, "B": 400.0}
        target = {"A": 50.0, "B": 50.0}
        df = calculate_dca_rebalancing(current, target, contribution_pln=0.0)
        self.assertEqual(df["Do dokupienia (PLN)"].sum(), 0.0)
        pct_map = dict(zip(df["Pozycja"], df["Po wpłacie (%)"]))
        self.assertAlmostEqual(pct_map["A"], 60.0, places=2)
        self.assertAlmostEqual(pct_map["B"], 40.0, places=2)

    def test_balanced_portfolio_splits_proportionally(self):
        current = {"A": 5000.0, "B": 5000.0}
        target = {"A": 50.0, "B": 50.0}
        df = calculate_dca_rebalancing(current, target, contribution_pln=2000.0)
        buy_map = dict(zip(df["Pozycja"], df["Do dokupienia (PLN)"]))
        self.assertAlmostEqual(buy_map["A"], 1000.0, places=2)
        self.assertAlmostEqual(buy_map["B"], 1000.0, places=2)


if __name__ == "__main__":
    unittest.main()
