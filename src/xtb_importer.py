"""Parser raportów XTB (.xlsx i .csv) z obsługą BUY, SELL, dywidend, WHT i deduplikacji."""

from datetime import datetime, timedelta
import io
import re
import xml.etree.ElementTree as ET
import zipfile

import pandas as pd

XTB_SUFFIX_MAP = {
    ".PL": ".WA",
    ".UK": ".L",
    ".US": "",
    ".FR": ".PA",
    ".NL": ".AS",
}


def normalize_xtb_ticker(raw_ticker: str) -> str:
    """Zamienia sufiksy giełdowe XTB (np. .PL, .UK, .US) na format Yahoo Finance."""
    clean = str(raw_ticker or "").strip().upper()
    if not clean or clean == "NAN":
        return ""
    for src_suffix, dst_suffix in XTB_SUFFIX_MAP.items():
        if clean.endswith(src_suffix):
            return clean[: -len(src_suffix)] + dst_suffix
    return clean


def _col_ref_to_idx(cell_ref: str) -> int:
    match = re.match(r"([A-Za-z]+)", str(cell_ref or ""))
    if not match:
        return 0
    idx = 0
    for ch in match.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _read_xlsx_sheets_stdlib(file_bytes: bytes) -> dict[str, list[list]]:
    """
    Minimalny czytnik plików .xlsx oparty wyłącznie o bibliotekę standardową
    (działa nawet bez zainstalowanego pakietu openpyxl).
    """
    sheets: dict[str, list[list]] = {}
    ns_main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
        names = set(zf.namelist())

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            sst_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sst_root.findall(f"{{{ns_main}}}si"):
                parts = [t.text or "" for t in si.iter(f"{{{ns_main}}}t")]
                shared_strings.append("".join(parts))

        rels_map: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                rid = rel.attrib.get("Id")
                target = rel.attrib.get("Target", "")
                if rid and target:
                    if not target.startswith("xl/"):
                        target = "xl/" + target.lstrip("/")
                    rels_map[rid] = target

        if "xl/workbook.xml" not in names:
            return sheets

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_elems = wb_root.findall(f".//{{{ns_main}}}sheet")

        for sheet_el in sheet_elems:
            name = sheet_el.attrib.get("name", "Sheet")
            rid = sheet_el.attrib.get(f"{{{ns_rel}}}id", "")
            target = rels_map.get(rid)
            if not target or target not in names:
                continue

            ws_root = ET.fromstring(zf.read(target))
            rows_out: list[list] = []
            for row_el in ws_root.findall(f".//{{{ns_main}}}sheetData/{{{ns_main}}}row"):
                row_map: dict[int, object] = {}
                max_col = -1
                for c_el in row_el.findall(f"{{{ns_main}}}c"):
                    col_idx = _col_ref_to_idx(c_el.attrib.get("r", "A1"))
                    max_col = max(max_col, col_idx)
                    c_type = c_el.attrib.get("t", "")
                    val: object = None

                    if c_type == "inlineStr":
                        val = "".join(t.text or "" for t in c_el.iter(f"{{{ns_main}}}t"))
                    else:
                        v_el = c_el.find(f"{{{ns_main}}}v")
                        if v_el is not None and v_el.text is not None:
                            raw_txt = v_el.text
                            if c_type == "s":
                                try:
                                    val = shared_strings[int(raw_txt)]
                                except (ValueError, IndexError):
                                    val = raw_txt
                            elif c_type in ("str", "b"):
                                val = raw_txt
                            else:
                                try:
                                    num = float(raw_txt)
                                    val = int(num) if num.is_integer() else num
                                except ValueError:
                                    val = raw_txt

                    row_map[col_idx] = val

                if max_col >= 0:
                    rows_out.append([row_map.get(i) for i in range(max_col + 1)])
                else:
                    rows_out.append([])
            sheets[name] = rows_out

    return sheets


def read_xlsx_sheets(file_bytes: bytes) -> dict[str, list[list]]:
    """Odczytuje wszystkie arkusze pliku .xlsx (preferuje openpyxl, fallback na stdlib)."""
    try:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
        try:
            return {
                name: [list(row) for row in wb[name].iter_rows(values_only=True)]
                for name in wb.sheetnames
            }
        finally:
            wb.close()
    except ImportError:
        return _read_xlsx_sheets_stdlib(file_bytes)


def _parse_excel_datetime(val) -> datetime | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, datetime):
        return val
    if isinstance(val, pd.Timestamp):
        return val.to_pydatetime()
    if isinstance(val, (int, float)):
        if val > 20000:
            try:
                return datetime(1899, 12, 30) + timedelta(days=float(val))
            except Exception:
                return None
        return None
    txt = str(val).strip()
    if not txt or txt.lower() == "nan":
        return None
    parsed = pd.to_datetime(txt, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.to_pydatetime()


def _to_float(val) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    txt = str(val).strip().replace(" ", "").replace(",", ".")
    if not txt:
        return None
    try:
        return float(txt)
    except ValueError:
        return None


def _find_table_in_rows(rows: list[list], required_headers: set[str]) -> pd.DataFrame:
    """Znajduje tabelę z wymaganymi nagłówkami w arkuszu i zwraca oczyszczony DataFrame."""
    req = {h.lower() for h in required_headers}
    header_idx = -1
    headers: list[str] = []

    for idx, row in enumerate(rows):
        norm = [str(c).strip() if c is not None else "" for c in row]
        lower_set = {c.lower() for c in norm if c}
        if req.issubset(lower_set):
            header_idx = idx
            headers = norm
            break

    if header_idx == -1:
        return pd.DataFrame()

    data_rows = []
    for row in rows[header_idx + 1 :]:
        if not row or all(c is None or str(c).strip() == "" for c in row):
            break
        first_cell = str(row[0]).strip().lower() if row[0] is not None else ""
        if first_cell.startswith("total") or first_cell.startswith("razem"):
            break
        padded = list(row) + [None] * max(0, len(headers) - len(row))
        data_rows.append(padded[: len(headers)])

    if not data_rows:
        return pd.DataFrame(columns=headers)

    clean_headers = []
    seen: dict[str, int] = {}
    for h in headers:
        base = h if h else "unnamed"
        count = seen.get(base, 0)
        seen[base] = count + 1
        clean_headers.append(base if count == 0 else f"{base}_{count}")

    return pd.DataFrame(data_rows, columns=clean_headers)


def _get_col_value(row: pd.Series, candidates: tuple[str, ...]):
    col_map = {str(c).strip().lower(): c for c in row.index}
    for cand in candidates:
        key = cand.lower()
        if key in col_map:
            return row[col_map[key]]
    return None


def parse_xtb_excel_bytes(file_bytes: bytes) -> list[dict]:
    """
    Parsuje raport XTB `.xlsx` (OPEN POSITION, CLOSED POSITION HISTORY, CASH OPERATION HISTORY)
    i zwraca znormalizowaną listę operacji (`BUY`, `SELL`, `DIVIDEND`).
    """
    sheets = read_xlsx_sheets(file_bytes)
    results: list[dict] = []

    for sheet_name, rows in sheets.items():
        sname = sheet_name.upper()

        # 1. OTWARTE POZYCJE (BUY)
        if "OPEN POSITION" in sname:
            df_open = _find_table_in_rows(rows, {"symbol", "type", "volume", "open price"})
            if df_open.empty:
                df_open = _find_table_in_rows(rows, {"ticker", "type", "volume", "open price"})
            for _, row in df_open.iterrows():
                op_type = str(_get_col_value(row, ("Type",)) or "").strip().upper()
                if op_type != "BUY":
                    continue
                ticker = normalize_xtb_ticker(_get_col_value(row, ("Symbol", "Ticker")))
                qty = _to_float(_get_col_value(row, ("Volume",)))
                price = _to_float(_get_col_value(row, ("Open price",)))
                open_dt = _parse_excel_datetime(_get_col_value(row, ("Open time",)))
                comm = abs(_to_float(_get_col_value(row, ("Commission",))) or 0.0)
                if not ticker or not qty or qty <= 0 or price is None or price <= 0:
                    continue
                results.append(
                    {
                        "ticker": ticker,
                        "tx_type": "BUY",
                        "quantity": qty,
                        "price": price,
                        "timestamp": open_dt.strftime("%Y-%m-%d %H:%M:%S") if open_dt else None,
                        "fee": comm,
                        "tax_withheld": 0.0,
                        "source_sheet": sheet_name,
                    }
                )

        # 2. ZAMKNIĘTE POZYCJE (BUY + SELL)
        elif "CLOSED POSITION" in sname:
            df_closed = _find_table_in_rows(rows, {"symbol", "type", "volume", "open price", "close price"})
            if df_closed.empty:
                df_closed = _find_table_in_rows(rows, {"ticker", "type", "volume", "open price", "close price"})
            for _, row in df_closed.iterrows():
                op_type = str(_get_col_value(row, ("Type",)) or "").strip().upper()
                if op_type != "BUY":
                    continue
                ticker = normalize_xtb_ticker(_get_col_value(row, ("Symbol", "Ticker")))
                qty = _to_float(_get_col_value(row, ("Volume",)))
                open_price = _to_float(_get_col_value(row, ("Open price",)))
                close_price = _to_float(_get_col_value(row, ("Close price",)))
                open_dt = _parse_excel_datetime(_get_col_value(row, ("Open time",)))
                close_dt = _parse_excel_datetime(_get_col_value(row, ("Close time",)))
                comm = abs(_to_float(_get_col_value(row, ("Commission",))) or 0.0)
                if not ticker or not qty or qty <= 0:
                    continue
                if open_price is not None and open_price > 0:
                    results.append(
                        {
                            "ticker": ticker,
                            "tx_type": "BUY",
                            "quantity": qty,
                            "price": open_price,
                            "timestamp": open_dt.strftime("%Y-%m-%d %H:%M:%S") if open_dt else None,
                            "fee": 0.0,
                            "tax_withheld": 0.0,
                            "source_sheet": sheet_name,
                        }
                    )
                if close_price is not None and close_price > 0:
                    results.append(
                        {
                            "ticker": ticker,
                            "tx_type": "SELL",
                            "quantity": qty,
                            "price": close_price,
                            "timestamp": close_dt.strftime("%Y-%m-%d %H:%M:%S") if close_dt else None,
                            "fee": comm,
                            "tax_withheld": 0.0,
                            "source_sheet": sheet_name,
                        }
                    )

        # 3. OPERACJE GOTÓWKOWE (DYWIDENDY + WHT)
        elif "CASH OPERATION" in sname:
            df_cash = _find_table_in_rows(rows, {"type", "time", "amount"})
            if df_cash.empty:
                continue
            divs_map: list[dict] = []
            wht_map: dict[tuple[str, str], float] = {}

            for _, row in df_cash.iterrows():
                op_type = str(_get_col_value(row, ("Type",)) or "").strip().lower()
                ticker = normalize_xtb_ticker(_get_col_value(row, ("Symbol", "Ticker")))
                dt = _parse_excel_datetime(_get_col_value(row, ("Time",)))
                amt = _to_float(_get_col_value(row, ("Amount",)))
                if not ticker or dt is None or amt is None:
                    continue
                day_key = dt.strftime("%Y-%m-%d")

                if "dividen" in op_type and amt > 0:
                    divs_map.append(
                        {
                            "ticker": ticker,
                            "tx_type": "DIVIDEND",
                            "quantity": 1.0,
                            "price": amt,
                            "timestamp": dt.strftime("%Y-%m-%d %H:%M:%S"),
                            "day_key": day_key,
                            "fee": 0.0,
                            "tax_withheld": 0.0,
                            "source_sheet": sheet_name,
                        }
                    )
                elif "withholding tax" in op_type or "wht" in op_type:
                    key = (ticker, day_key)
                    wht_map[key] = wht_map.get(key, 0.0) + abs(amt)

            for dv in divs_map:
                key = (dv["ticker"], dv["day_key"])
                if key in wht_map:
                    dv["tax_withheld"] = wht_map.pop(key)
                dv.pop("day_key", None)
                results.append(dv)

    return results


def parse_xtb_csv_bytes(file_bytes: bytes) -> list[dict]:
    """Parsuje raport CSV z XTB (`Open Positions`) do ujednoliconej listy operacji."""
    content = file_bytes.decode("utf-8-sig")
    lines = content.splitlines()
    header_idx = -1
    for i, line in enumerate(lines):
        if line.startswith("Product,Instrument/Position,Ticker"):
            header_idx = i
            break
    if header_idx == -1:
        raise ValueError("Nie znaleziono odpowiedniej tabeli w pliku. Upewnij się, że to raport z XTB.")

    xtb_df = pd.read_csv(io.StringIO("\n".join(lines[header_idx:])))
    trades = xtb_df[xtb_df["Type"].isin(["BUY"])]
    results: list[dict] = []

    for _, row in trades.iterrows():
        ticker = normalize_xtb_ticker(row.get("Ticker"))
        qty = _to_float(row.get("Volume"))
        price = _to_float(row.get("Open price"))
        open_dt = _parse_excel_datetime(row.get("Open time"))
        if not ticker or not qty or qty <= 0 or price is None or price <= 0:
            continue
        results.append(
            {
                "ticker": ticker,
                "tx_type": "BUY",
                "quantity": qty,
                "price": price,
                "timestamp": open_dt.strftime("%Y-%m-%d %H:%M:%S") if open_dt else None,
                "fee": 0.0,
                "tax_withheld": 0.0,
                "source_sheet": "CSV",
            }
        )
    return results


def filter_duplicate_xtb_rows(
    parsed_rows: list[dict], existing_df: pd.DataFrame
) -> tuple[list[dict], int]:
    """Odsiewa duplikaty względem bazy danych oraz wewnątrz samego importowanego pliku."""
    seen: list[tuple[str, str, float, float, str]] = []
    if existing_df is not None and not existing_df.empty:
        for _, ex in existing_df.iterrows():
            ex_ts = pd.to_datetime(ex.get("timestamp"), errors="coerce")
            ex_date = ex_ts.strftime("%Y-%m-%d") if pd.notna(ex_ts) else ""
            ex_type = str(ex.get("tx_type") or "BUY").strip().upper()
            seen.append(
                (
                    str(ex["ticker"]),
                    ex_type,
                    float(ex["quantity"]),
                    float(ex["avg_price"]),
                    ex_date,
                )
            )

    new_rows: list[dict] = []
    skipped = 0

    for item in parsed_rows:
        dt = pd.to_datetime(item.get("timestamp"), errors="coerce")
        d_str = dt.strftime("%Y-%m-%d") if pd.notna(dt) else ""
        t = str(item["ticker"])
        tx_type = str(item.get("tx_type") or "BUY").strip().upper()
        qty = float(item["quantity"])
        price = float(item["price"])

        is_dup = False
        for ex_t, ex_type, ex_q, ex_p, ex_d in seen:
            if (
                ex_t == t
                and ex_type == tx_type
                and abs(ex_q - qty) < 1e-6
                and abs(ex_p - price) < 1e-6
                and (not d_str or not ex_d or ex_d == d_str)
            ):
                is_dup = True
                break

        if is_dup:
            skipped += 1
        else:
            seen.append((t, tx_type, qty, price, d_str))
            new_rows.append(item)

    return new_rows, skipped
