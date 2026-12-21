from contextlib import closing
from datetime import date
import os
import sqlite3
import tempfile
import unittest

import pandas as pd

from src.bonds import (
    BELKA_TAX_RATE,
    BOND_SPECS,
    add_months,
    build_bond_ladder,
    compare_bond_early_switch,
    evaluate_bond,
    get_upcoming_bond_events,
    parse_legacy_bond_ticker,
    suggest_bond_series,
)
from src.database import PortfolioDB


class TestBondHelpers(unittest.TestCase):
    def test_add_months_clamps_end_of_month(self):
        self.assertEqual(add_months(date(2025, 1, 31), 1), date(2025, 2, 28))
        self.assertEqual(add_months(date(2024, 1, 31), 1), date(2024, 2, 29))
        self.assertEqual(add_months(date(2026, 3, 15), -2), date(2026, 1, 15))

    def test_suggest_bond_series(self):
        self.assertEqual(suggest_bond_series("EDO", date(2026, 12, 21)), "EDO1236")
        self.assertEqual(suggest_bond_series("TOS", date(2026, 12, 21)), "TOS1229")
        self.assertEqual(suggest_bond_series("COI", date(2026, 12, 21)), "COI1230")
        self.assertEqual(len(BOND_SPECS), 6)
        self.assertNotIn("ROS", BOND_SPECS)
        self.assertNotIn("ROD", BOND_SPECS)

    def test_parse_legacy_bond_ticker(self):
        parsed = parse_legacy_bond_ticker(
            "#OBLIGACJE_EDO_6.5%_2035-04-01",
            1000.0,
            "2025-04-01 12:00:00",
        )
        self.assertEqual(parsed["bond_type"], "EDO")
        self.assertAlmostEqual(parsed["units"], 10.0)
        self.assertAlmostEqual(parsed["first_rate"], 6.5)
        self.assertEqual(parsed["purchase_date"], "2025-04-01")
        self.assertEqual(parsed["maturity_date"], "2035-04-01")


class TestBondValuationEngine(unittest.TestCase):
    def test_ots_early_redemption_forfeits_interest(self):
        bond = {
            "series": "OTS0426",
            "bond_type": "OTS",
            "units": 10,
            "purchase_date": "2026-01-01",
            "maturity_date": "2026-04-01",
            "first_rate": 4.0,
            "margin": 0.0,
            "early_redemption_fee": 0.0,
        }
        mid = evaluate_bond(bond, as_of_date=date(2026, 2, 15))
        self.assertFalse(mid["is_matured"])
        self.assertGreater(mid["gross_value"], 1000.0)
        self.assertAlmostEqual(mid["net_redemption_value"], 1000.0)
        self.assertAlmostEqual(mid["tax_pln"], 0.0)

        matured = evaluate_bond(bond, as_of_date=date(2026, 4, 1))
        self.assertTrue(matured["is_matured"])
        self.assertAlmostEqual(matured["gross_profit"], 10.0, places=2)
        self.assertAlmostEqual(matured["tax_pln"], 10.0 * BELKA_TAX_RATE, places=2)
        self.assertAlmostEqual(matured["total_net_value"], 1000.0 + 10.0 * (1 - BELKA_TAX_RATE), places=2)

    def test_tos_compounding_and_principal_protection(self):
        bond = {
            "series": "TOS0129",
            "bond_type": "TOS",
            "units": 10,
            "purchase_date": "2026-01-01",
            "maturity_date": "2029-01-01",
            "first_rate": 6.0,
            "margin": 0.0,
            "early_redemption_fee": 1.0,
        }
        # Po 1 dniu naliczone odsetki są mniejsze niż opłata 10 zł -> nominał musi być chroniony!
        day1 = evaluate_bond(bond, as_of_date=date(2026, 1, 2))
        self.assertGreaterEqual(day1["net_redemption_value"], 1000.0)
        self.assertAlmostEqual(day1["early_fee_pln"], day1["gross_profit"], places=4)

        # W dniu wykupu: kapitalizacja 1000 * 1.06^3 = 1191.016
        mat = evaluate_bond(bond, as_of_date=date(2029, 1, 1))
        expected_gross = 1000.0 * (1.06 ** 3)
        self.assertAlmostEqual(mat["gross_value"], expected_gross, places=2)
        self.assertAlmostEqual(mat["early_fee_pln"], 0.0)
        self.assertAlmostEqual(
            mat["total_net_value"],
            1000.0 + (expected_gross - 1000.0) * (1 - BELKA_TAX_RATE),
            places=2,
        )

    def test_edo_deflation_floor_and_cpi_indexation(self):
        bond = {
            "series": "EDO0136",
            "bond_type": "EDO",
            "units": 10,
            "purchase_date": "2026-01-01",
            "maturity_date": "2036-01-01",
            "first_rate": 6.0,
            "margin": 2.0,
            "early_redemption_fee": 3.0,
        }
        ev = evaluate_bond(bond, as_of_date=date(2029, 1, 1), forecast_cpi=-3.0)
        # Rok 3 (2028) używa CPI z 2027-11 (spoza historii) -> ujemna prognoza obcięta do 0% + marża 2%
        year3 = ev["schedule"][2]
        self.assertAlmostEqual(year3["rate_pct"], 2.0)
        self.assertIn("prognoza", year3["rate_source"])

    def test_coi_annual_payout_no_compounding(self):
        bond = {
            "series": "COI0130",
            "bond_type": "COI",
            "units": 10,
            "purchase_date": "2026-01-01",
            "maturity_date": "2030-01-01",
            "first_rate": 6.0,
            "margin": 1.5,
            "early_redemption_fee": 2.0,
        }
        # Dokładnie po 1 roku: 60 zł odsetek brutto wypłacone na konto (48.60 zł netto)
        after_y1 = evaluate_bond(bond, as_of_date=date(2027, 1, 1))
        self.assertAlmostEqual(after_y1["paid_interest_gross"], 60.0, places=2)
        self.assertAlmostEqual(after_y1["paid_interest_net"], 60.0 * 0.81, places=2)
        self.assertAlmostEqual(after_y1["net_redemption_value"], 1000.0, places=2)
        self.assertAlmostEqual(after_y1["total_net_value"], 1048.60, places=2)
        # Kapitał w 2. roku nadal wynosi 1000 zł (brak kapitalizacji)
        self.assertAlmostEqual(after_y1["schedule"][1]["opening_principal"], 1000.0)

    def test_ror_and_dor_monthly_payouts(self):
        ror = {
            "series": "ROR0127",
            "bond_type": "ROR",
            "units": 12,
            "purchase_date": "2026-01-01",
            "maturity_date": "2027-01-01",
            "first_rate": 5.0,
            "margin": 0.0,
            "early_redemption_fee": 0.5,
        }
        dor = {
            "series": "DOR0128",
            "bond_type": "DOR",
            "units": 12,
            "purchase_date": "2026-01-01",
            "maturity_date": "2028-01-01",
            "first_rate": 5.0,
            "margin": 0.25,
            "early_redemption_fee": 0.7,
        }
        ev_ror = evaluate_bond(ror, as_of_date=date(2026, 2, 1), forecast_nbp=4.5)
        self.assertEqual(len(ev_ror["schedule"]), 12)
        # 1. miesiąc: 1200 * 0.05 / 12 = 5.00 zł brutto
        self.assertAlmostEqual(ev_ror["paid_interest_gross"], 5.0, places=2)
        self.assertAlmostEqual(ev_ror["paid_interest_net"], 5.0 * 0.81, places=2)

        ev_dor = evaluate_bond(dor, as_of_date=date(2026, 2, 1), forecast_nbp=4.5)
        self.assertEqual(len(ev_dor["schedule"]), 24)
        self.assertAlmostEqual(ev_dor["schedule"][1]["rate_pct"], 4.75, places=2)

    def test_upcoming_bond_events_sorted(self):
        bonds_df = pd.DataFrame(
            [
                {
                    "series": "COI0130",
                    "bond_type": "COI",
                    "units": 10,
                    "purchase_date": "2026-01-01",
                    "maturity_date": "2030-01-01",
                    "first_rate": 6.0,
                    "margin": 1.5,
                    "early_redemption_fee": 2.0,
                },
                {
                    "series": "ROR0127",
                    "bond_type": "ROR",
                    "units": 10,
                    "purchase_date": "2026-01-01",
                    "maturity_date": "2027-01-01",
                    "first_rate": 5.0,
                    "margin": 0.0,
                    "early_redemption_fee": 0.5,
                },
            ]
        )
        events = get_upcoming_bond_events(bonds_df, as_of_date=date(2026, 1, 15), horizon_days=365)
        self.assertFalse(events.empty)
        self.assertTrue(events["Data"].is_monotonic_increasing)
        self.assertIn("Wykup obligacji", events["Zdarzenie"].tolist())
        self.assertIn("Wypłata odsetek", events["Zdarzenie"].tolist())

    def test_build_bond_ladder_edo_and_coi(self):
        bonds_df = pd.DataFrame(
            [
                {
                    "series": "EDO0136",
                    "bond_type": "EDO",
                    "units": 10,
                    "purchase_date": "2026-01-01",
                    "maturity_date": "2036-01-01",
                    "first_rate": 6.0,
                    "margin": 2.0,
                    "early_redemption_fee": 3.0,
                    "status": "ACTIVE",
                },
                {
                    "series": "COI0130",
                    "bond_type": "COI",
                    "units": 10,
                    "purchase_date": "2026-01-01",
                    "maturity_date": "2030-01-01",
                    "first_rate": 6.0,
                    "margin": 1.5,
                    "early_redemption_fee": 2.0,
                    "status": "ACTIVE",
                },
                {
                    "series": "OLD2025",
                    "bond_type": "TOS",
                    "units": 5,
                    "purchase_date": "2022-01-01",
                    "maturity_date": "2025-01-01",
                    "first_rate": 6.0,
                    "margin": 0.0,
                    "early_redemption_fee": 1.0,
                    "status": "MATURED",
                },
            ]
        )
        ladder = build_bond_ladder(bonds_df, as_of_date=date(2026, 2, 1), forecast_cpi=3.5)
        self.assertFalse(ladder.empty)
        self.assertTrue(ladder["Rok"].is_monotonic_increasing)
        # Aktywny kapitał: EDO (1000 w 2036) + COI (1000 w 2030) = 2000 (MATURED pominięte)
        self.assertAlmostEqual(float(ladder["Kapitał / Nominał (PLN)"].sum()), 2000.0, places=2)
        y2030 = ladder[ladder["Rok"] == 2030].iloc[0]
        self.assertAlmostEqual(float(y2030["Kapitał / Nominał (PLN)"]), 1000.0, places=2)
        self.assertGreater(float(y2030["Odsetki netto (PLN)"]), 0.0)
        y2036 = ladder[ladder["Rok"] == 2036].iloc[0]
        self.assertAlmostEqual(float(y2036["Kapitał / Nominał (PLN)"]), 1000.0, places=2)
        self.assertGreater(float(y2036["Odsetki netto (PLN)"]), 0.0)

    def test_compare_bond_early_switch(self):
        old_tos = {
            "series": "TOS0129",
            "bond_type": "TOS",
            "units": 100,
            "purchase_date": "2026-01-01",
            "maturity_date": "2029-01-01",
            "first_rate": 4.0,
            "margin": 0.0,
            "early_redemption_fee": 1.0,
        }
        res_worse = compare_bond_early_switch(
            old_tos,
            new_rate_pct=4.0,
            new_bond_type="TOS",
            as_of_date=date(2026, 6, 1),
        )
        self.assertFalse(res_worse["is_profitable"])
        self.assertLess(res_worse["diff_pln"], 0.0)

        res_better = compare_bond_early_switch(
            old_tos,
            new_rate_pct=9.0,
            new_bond_type="TOS",
            as_of_date=date(2026, 6, 1),
        )
        self.assertTrue(res_better["is_profitable"])
        self.assertGreater(res_better["diff_pln"], 0.0)


class TestBondDatabaseMigrationAndCRUD(unittest.TestCase):
    def test_legacy_bond_migration_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "legacy_bonds.db")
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
                conn.execute(
                    """
                    INSERT INTO portfolio (ticker, quantity, avg_price, timestamp)
                    VALUES ('#OBLIGACJE_EDO_6.0%_2035-01-01', 1.0, 2000.0, '2025-01-01 12:00:00')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO portfolio (ticker, quantity, avg_price, timestamp)
                    VALUES ('AAPL', 2.0, 180.0, '2025-02-01 12:00:00')
                    """
                )
                conn.commit()

            # Pierwsza inicjalizacja migruje obligację
            db1 = PortfolioDB(db_path)
            bonds1 = db1.get_bonds(include_inactive=True)
            self.assertEqual(len(bonds1), 1)
            self.assertEqual(bonds1.iloc[0]["bond_type"], "EDO")
            self.assertAlmostEqual(float(bonds1.iloc[0]["units"]), 20.0)
            # Zmigrowana obligacja znika z tabeli portfolio (nawet include_matured=True)
            self.assertEqual(len(db1.get_portfolio(include_matured=True)), 1)
            self.assertEqual(db1.get_portfolio(include_matured=True).iloc[0]["ticker"], "AAPL")

            # Druga inicjalizacja nie tworzy duplikatów
            db2 = PortfolioDB(db_path)
            self.assertEqual(len(db2.get_bonds(include_inactive=True)), 1)

    def test_bond_crud_and_settings(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "bonds_crud.db")
            db = PortfolioDB(db_path)

            db.add_bond("EDO1236", "EDO", 15, "2026-12-01", "2036-12-01", 6.25, 2.0, 3.0, notes="Test")
            bonds = db.get_bonds()
            self.assertEqual(len(bonds), 1)
            bond_id = int(bonds.iloc[0]["id"])

            db.update_bond(bond_id, "EDO1236", "EDO", 20, "2026-12-01", "2036-12-01", 6.5, 2.0, 3.0, "ACTIVE", "Edytowano")
            updated = db.get_bonds().iloc[0]
            self.assertAlmostEqual(float(updated["units"]), 20.0)
            self.assertAlmostEqual(float(updated["first_rate"]), 6.5)

            db.mark_bond_status(bond_id, "MATURED")
            self.assertEqual(len(db.get_bonds(include_inactive=False)), 0)
            self.assertEqual(len(db.get_bonds(include_inactive=True)), 1)

            db.delete_bond(bond_id)
            self.assertEqual(len(db.get_bonds(include_inactive=True)), 0)

            self.assertEqual(db.get_setting("forecast_cpi", "3.5"), "3.5")
            db.set_setting("forecast_cpi", "4.2")
            self.assertEqual(db.get_setting("forecast_cpi"), "4.2")


if __name__ == "__main__":
    unittest.main()
