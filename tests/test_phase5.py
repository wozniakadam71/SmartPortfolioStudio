import io
import os
import tempfile
import unittest
import zipfile

import pandas as pd

from src.backtester import SimpleBacktester
from src.database import PortfolioDB
from src.xtb_importer import (
    filter_duplicate_xtb_rows,
    normalize_xtb_ticker,
    parse_xtb_csv_bytes,
    parse_xtb_excel_bytes,
)


def _build_minimal_xlsx(sheets: dict[str, list[list]], broken_dimension: bool = False) -> bytes:
    """Buduje poprawny plik .xlsx w pamięci przy użyciu stdlib zipfile (bez openpyxl)."""
    buf = io.BytesIO()
    sheet_names = list(sheets.keys())

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        sheet_overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
            f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(len(sheet_names))
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f'{sheet_overrides}</Types>',
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            '</Relationships>',
        )
        wb_sheets_xml = "".join(
            f'<sheet name="{name}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
            for i, name in enumerate(sheet_names)
        )
        zf.writestr(
            "xl/workbook.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets>{wb_sheets_xml}</sheets></workbook>',
        )
        rels_xml = "".join(
            f'<Relationship Id="rId{i + 1}" '
            f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i + 1}.xml"/>'
            for i in range(len(sheet_names))
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{rels_xml}</Relationships>',
        )

        for i, name in enumerate(sheet_names):
            rows_xml = []
            for r_idx, row in enumerate(sheets[name], start=1):
                cells_xml = []
                for c_idx, val in enumerate(row):
                    col_letter = chr(ord("A") + c_idx)
                    ref = f"{col_letter}{r_idx}"
                    if isinstance(val, (int, float)):
                        cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
                    elif val is not None:
                        esc = str(val).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                        cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{esc}</t></is></c>')
                rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')
            dim_xml = '<dimension ref="A1"/>' if broken_dimension else ""
            zf.writestr(
                f"xl/worksheets/sheet{i + 1}.xml",
                f'<?xml version="1.0" encoding="UTF-8"?>'
                f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'{dim_xml}<sheetData>{"".join(rows_xml)}</sheetData></worksheet>',
            )
    return buf.getvalue()


class TestXTBImporter(unittest.TestCase):
    def test_normalize_xtb_ticker(self):
        self.assertEqual(normalize_xtb_ticker("XTB.PL"), "XTB.WA")
        self.assertEqual(normalize_xtb_ticker("CSPX.UK"), "CSPX.L")
        self.assertEqual(normalize_xtb_ticker("AAPL.US"), "AAPL")
        self.assertEqual(normalize_xtb_ticker("MC.FR"), "MC.PA")

    def test_parse_xtb_excel_all_sheets(self):
        xlsx_bytes = _build_minimal_xlsx(
            {
                "OPEN POSITION": [
                    ["Symbol", "Type", "Volume", "Open time", "Open price", "Commission"],
                    ["XTB.PL", "BUY", 10, "2026-01-15 10:00:00", 60.5, 0.0],
                ],
                "CLOSED POSITION HISTORY": [
                    ["Symbol", "Type", "Volume", "Open time", "Open price", "Close time", "Close price", "Commission"],
                    ["AAPL.US", "BUY", 2, "2025-05-01 12:00:00", 180.0, "2026-02-01 15:00:00", 220.0, -1.5],
                ],
                "CASH OPERATION HISTORY": [
                    ["Type", "Symbol", "Time", "Amount"],
                    ["DIVIDEND", "AAPL.US", "2026-02-15 08:00:00", 10.0],
                    ["Withholding Tax", "AAPL.US", "2026-02-15 08:00:01", -1.5],
                ],
            }
        )
        rows = parse_xtb_excel_bytes(xlsx_bytes)
        self.assertEqual(len(rows), 4)
        types = [r["tx_type"] for r in rows]
        self.assertEqual(types.count("BUY"), 2)
        self.assertEqual(types.count("SELL"), 1)
        self.assertEqual(types.count("DIVIDEND"), 1)

        div_row = next(r for r in rows if r["tx_type"] == "DIVIDEND")
        self.assertAlmostEqual(div_row["price"], 10.0)
        self.assertAlmostEqual(div_row["tax_withheld"], 1.5)

        sell_row = next(r for r in rows if r["tx_type"] == "SELL")
        self.assertEqual(sell_row["ticker"], "AAPL")
        self.assertAlmostEqual(sell_row["fee"], 1.5)

    def test_parse_xtb_excel_polish_headers_and_leading_blank_col(self):
        xlsx_bytes = _build_minimal_xlsx(
            {
                "Otwarte pozycje": [
                    [None, "Raport XTB"],
                    [None, "Symbol", "Typ", "Wolumen", "Czas otwarcia", "Cena otwarcia", "Prowizja"],
                    [None, "XTB.PL", "KUP", 5, "2026-03-01 10:00:00", 70.0, 0.0],
                    [None, "Razem", "", 5, "", "", 0.0],
                ],
                "Historia zamkniętych pozycji": [
                    [None, "Symbol", "Typ", "Wolumen", "Czas otwarcia", "Cena otwarcia", "Czas zamknięcia", "Cena zamknięcia", "Prowizja"],
                    [None, "CDR.PL", "KUP", 2, "2025-10-01 11:00:00", 150.0, "2026-04-01 14:00:00", 190.0, -2.5],
                ],
                "Operacje gotówkowe": [
                    [None, "Typ", "Symbol", "Data", "Kwota"],
                    [None, "Dywidenda", "XTB.PL", "2026-05-10 09:00:00", 25.0],
                    [None, "Podatek od dywidendy", "XTB.PL", "2026-05-10 09:00:01", -4.75],
                ],
            }
        )
        rows = parse_xtb_excel_bytes(xlsx_bytes)
        self.assertEqual(len(rows), 4)
        types = [r["tx_type"] for r in rows]
        self.assertEqual(types.count("BUY"), 2)
        self.assertEqual(types.count("SELL"), 1)
        self.assertEqual(types.count("DIVIDEND"), 1)
        div_row = next(r for r in rows if r["tx_type"] == "DIVIDEND")
        self.assertAlmostEqual(div_row["price"], 25.0)
        self.assertAlmostEqual(div_row["tax_withheld"], 4.75)

    def test_parse_xtb_excel_with_broken_dimension_a1(self):
        xlsx_bytes = _build_minimal_xlsx(
            {
                "Open Positions": [
                    ["Report header"],
                    ["Symbol", "Type", "Volume", "Open time", "Open price", "Commission"],
                    ["AAPL.US", "BUY", 3, "2026-06-01 12:00:00", 200.0, 0.0],
                ],
                "Closed Positions": [
                    ["Symbol", "Type", "Volume", "Open time", "Open price", "Close time", "Close price", "Commission"],
                    ["MSFT.US", "BUY", 1, "2025-01-01 10:00:00", 400.0, "2026-01-10 15:00:00", 450.0, 0.0],
                ],
                "Cash Operations": [
                    ["Type", "Symbol", "Time", "Amount"],
                    ["DIVIDEND", "AAPL.US", "2026-07-01 08:00:00", 12.0],
                ],
            },
            broken_dimension=True,
        )
        rows = parse_xtb_excel_bytes(xlsx_bytes)
        self.assertEqual(len(rows), 4)

    def test_parse_xtb_excel_utc_time_and_summary_rows(self):
        xlsx_bytes = _build_minimal_xlsx(
            {
                "Closed Positions": [
                    ["Account number", 51791544],
                    [
                        "Instrument",
                        "Ticker",
                        "Category",
                        "Type",
                        "Volume",
                        "Open Price",
                        "Open Time (UTC)",
                        "Close Price",
                        "Close Time (UTC)",
                        "Commission",
                    ],
                    [
                        "FTSE All-World",
                        "VWRA.UK",
                        "ETF",
                        "BUY",
                        0.0483,
                        136.56,
                        "2025-03-12 08:00:55",
                        136.8,
                        "2025-04-25 07:04:45",
                        0,
                    ],
                    ["Profit/loss", "", "", "", "", "", "", "", "", ""],
                ],
                "Cash Operations": [
                    ["Type", "Instrument", "Ticker", "Category", "Time", "Amount"],
                    ["Withholding tax", "XTB", "XTB.PL", "STOCK", "2026-06-24 05:50:32", -0.77],
                    ["Dividend", "XTB", "XTB.PL", "STOCK", "2026-06-24 05:50:32", 4.07],
                    ["Total", "", "", "", "", 3.3],
                ],
                "Open Positions": [
                    [
                        "Product",
                        "Instrument/Position",
                        "Ticker",
                        "Category",
                        "Type",
                        "Volume",
                        "Open price",
                        "Open time (UTC)",
                        "Open Commission",
                    ],
                    # Wiersz zbiorczy z pustym Type -> ma zostać pominięty
                    ["My Trades", "Cyber_Folks", "CBF.PL", "STOCK", None, 5, 195.57, None, None],
                    ["My Trades", "2909357597", "CBF.PL", None, "BUY", 2, 187.9, "2026-11-02 11:51:13", 0.0],
                    ["My Trades", "2884115441", "CBF.PL", None, "BUY", 1.5, 195.9, "2026-10-20 07:00:24", 0.5],
                ],
            }
        )
        rows = parse_xtb_excel_bytes(xlsx_bytes)
        self.assertEqual(len(rows), 5)  # 1 closed BUY + 1 closed SELL + 1 DIV + 2 open BUY
        self.assertTrue(all(r["timestamp"] is not None for r in rows))
        open_buys = [r for r in rows if r["source_sheet"] == "Open Positions"]
        self.assertEqual(len(open_buys), 2)
        self.assertEqual(open_buys[0]["timestamp"], "2026-11-02 11:51:13")
        self.assertEqual(open_buys[1]["timestamp"], "2026-10-20 07:00:24")
        self.assertAlmostEqual(open_buys[1]["fee"], 0.5)
        closed_sell = next(r for r in rows if r["tx_type"] == "SELL")
        self.assertEqual(closed_sell["timestamp"], "2025-04-25 07:04:45")
        div_row = next(r for r in rows if r["tx_type"] == "DIVIDEND")
        self.assertEqual(div_row["timestamp"], "2026-06-24 05:50:32")
        self.assertAlmostEqual(div_row["tax_withheld"], 0.77)

    def test_parse_csv_and_deduplicate(self):
        csv_bytes = (
            "Report header\n"
            "Product,Instrument/Position,Ticker,Type,Volume,Open price,Open time\n"
            "Stocks,Apple,AAPL.US,BUY,2,180.0,2026-01-10 10:00:00\n"
            "Stocks,Orlen,PKN.PL,BUY,5,65.0,2026-01-11 10:00:00\n"
        ).encode("utf-8")
        parsed = parse_xtb_csv_bytes(csv_bytes)
        self.assertEqual(len(parsed), 2)

        existing = pd.DataFrame(
            [{"ticker": "AAPL", "tx_type": "BUY", "quantity": 2.0, "avg_price": 180.0, "timestamp": "2026-01-10 12:00:00"}]
        )
        new_rows, skipped = filter_duplicate_xtb_rows(parsed, existing)
        self.assertEqual(len(new_rows), 1)
        self.assertEqual(new_rows[0]["ticker"], "PKN.WA")
        self.assertEqual(skipped, 1)


class TestBasketsCRUD(unittest.TestCase):
    def test_baskets_seed_once_and_crud(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "baskets.db")
            db = PortfolioDB(db_path)
            initial = db.get_baskets()
            self.assertEqual(len(initial), 2)

            db.save_basket("Global 80/20", {"vwra.l": 80, "is3n.de": 20})
            names = [b["name"] for b in db.get_baskets()]
            self.assertIn("Global 80/20", names)
            saved = next(b for b in db.get_baskets() if b["name"] == "Global 80/20")
            self.assertAlmostEqual(saved["items"]["VWRA.L"], 0.8, places=4)
            self.assertAlmostEqual(saved["items"]["IS3N.DE"], 0.2, places=4)

            for b_name in list(names):
                db.delete_basket(b_name)
            self.assertEqual(len(db.get_baskets()), 0)

            # Ponowne otwarcie bazy nie przywraca usuniętych domyślnych koszyków
            db2 = PortfolioDB(db_path)
            self.assertEqual(len(db2.get_baskets()), 0)


class TestDCABacktesterComparison(unittest.TestCase):
    def test_rising_market_lump_sum_beats_dca(self):
        dates = pd.to_datetime(["2026-01-02", "2026-01-15", "2026-02-02", "2026-03-02"])
        df = pd.DataFrame({"Close": [100.0, 120.0, 150.0, 200.0]}, index=dates)
        res = SimpleBacktester(df, initial_capital=3000.0).run_dca_comparison()
        self.assertIsNotNone(res)
        self.assertEqual(res["months_count"], 3)
        self.assertAlmostEqual(res["lump_sum_final"], 6000.0, places=2)
        # DCA: 1000/100 + 1000/150 + 1000/200 = 10 + 6.6667 + 5 = 21.6667 * 200 = 4333.33
        self.assertAlmostEqual(res["dca_final"], 4333.33, places=2)
        self.assertGreater(res["lump_sum_final"], res["dca_final"])


if __name__ == "__main__":
    unittest.main()
