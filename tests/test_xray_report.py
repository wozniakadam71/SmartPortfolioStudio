from datetime import date
import unittest

import pandas as pd

from src.geo_xray import calculate_geo_xray, infer_ticker_geo_weights
from src.report_generator import generate_investor_report_html


class TestGeoXRay(unittest.TestCase):
    def test_infer_ticker_geo_weights(self):
        w_bond, src_b = infer_ticker_geo_weights("#BOND:EDO1236", "🏦 Obligacje / Bezpieczne")
        self.assertEqual(src_b, "country")
        self.assertAlmostEqual(w_bond["POL"], 1.0)

        w_wa, src_wa = infer_ticker_geo_weights("XTB.WA", "📈 Akcje / ETF")
        self.assertEqual(src_wa, "country")
        self.assertAlmostEqual(w_wa["POL"], 1.0)

        w_us, src_us = infer_ticker_geo_weights("AAPL", "📈 Akcje / ETF")
        self.assertEqual(src_us, "country")
        self.assertAlmostEqual(w_us["USA"], 1.0)

        w_etf, src_etf = infer_ticker_geo_weights("VWRA.L", "📈 Akcje / ETF")
        self.assertEqual(src_etf, "etf")
        self.assertAlmostEqual(sum(w_etf.values()), 1.0, places=5)
        self.assertGreater(w_etf["USA"], 0.5)
        self.assertIn("JPN", w_etf)

        w_gold, src_g = infer_ticker_geo_weights("GC=F", "🥇 Surowce / Złoto")
        self.assertEqual(src_g, "global")
        self.assertEqual(w_gold, {})

    def test_calculate_geo_xray_mixed_portfolio(self):
        df = pd.DataFrame(
            [
                {"ticker": "XTB.WA", "Kategoria": "📈 Akcje / ETF", "Wartość (PLN)": 5000.0},
                {"ticker": "#BOND:EDO1236", "Kategoria": "🏦 Obligacje / Bezpieczne", "Wartość (PLN)": 5000.0},
                {"ticker": "CSPX.L", "Kategoria": "📈 Akcje / ETF", "Wartość (PLN)": 8000.0},
                {"ticker": "BTC-USD", "Kategoria": "🪙 Krypto", "Wartość (PLN)": 2000.0},
            ]
        )
        res = calculate_geo_xray(df)
        self.assertAlmostEqual(res["total_pln"], 20000.0, places=2)
        self.assertAlmostEqual(res["global_unassigned_pln"], 2000.0, places=2)
        self.assertEqual(res["etf_lookthrough_count"], 1)
        self.assertAlmostEqual(float(res["regions_df"]["Udział (%)"].sum()), 100.0, places=2)
        self.assertEqual(res["top_country_name"], "Polska")
        self.assertAlmostEqual(res["top_country_pct"], 50.0, places=2)


class TestInvestorReportHTML(unittest.TestCase):
    def test_generate_report_normal_xss_and_privacy(self):
        df = pd.DataFrame(
            [
                {
                    "ticker": "AAPL",
                    "Nazwa": "Apple <script>alert(1)</script>",
                    "Kategoria": "📈 Akcje / ETF",
                    "Waluta": "USD",
                    "Koszt (PLN)": 8000.0,
                    "Wartość (PLN)": 10000.0,
                    "Wartość netto (PLN)": 10000.0,
                }
            ]
        )
        perf = {"xirr": 0.125, "twr": 0.25, "max_drawdown": -0.08}
        bonds_rows = [
            {
                "Seria": "EDO1236",
                "Typ": "EDO",
                "Sztuki": 10.0,
                "Nominał (PLN)": 1000.0,
                "Oproc. bieżące": 6.25,
                "Na rękę dziś (PLN)": 1050.0,
                "Wykup": "01.12.2036",
            }
        ]
        events_df = pd.DataFrame(
            [
                {
                    "Data": date(2027, 12, 1),
                    "Seria": "EDO1236",
                    "Zdarzenie": "Koniec okresu (kapitalizacja)",
                    "Kwota netto (PLN)": 50.63,
                }
            ]
        )
        geo = calculate_geo_xray(df)

        html_out = generate_investor_report_html(
            user_name="Adam",
            user_role="Inwestor",
            valued_df=df,
            perf=perf,
            bonds_eval_rows=bonds_rows,
            events_df=events_df,
            geo_xray=geo,
            privacy_mode=False,
            report_date=date(2026, 12, 22),
        )
        self.assertIn("<!DOCTYPE html>", html_out)
        self.assertIn("@media print", html_out)
        self.assertIn("22.12.2026", html_out)
        self.assertIn("10 000.00 zł", html_out)
        self.assertIn("EDO1236", html_out)
        self.assertIn("+12.50%", html_out)
        self.assertNotIn("<script>alert(1)</script>", html_out)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_out)

        html_priv = generate_investor_report_html(
            user_name="Adam",
            user_role="Inwestor",
            valued_df=df,
            perf=perf,
            bonds_eval_rows=bonds_rows,
            events_df=events_df,
            geo_xray=geo,
            privacy_mode=True,
            report_date=date(2026, 12, 22),
        )
        self.assertIn("TRYB PRYWATNOŚCI", html_priv)
        self.assertIn("•••• zł", html_priv)
        self.assertNotIn("10 000.00 zł", html_priv)
        self.assertIn("+25.00%", html_priv)


if __name__ == "__main__":
    unittest.main()
