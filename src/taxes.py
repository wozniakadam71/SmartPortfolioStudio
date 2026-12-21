"""Silnik FIFO, dywidend oraz szacunkowego rozliczenia podatku Belki (PIT-38)."""

from collections import defaultdict, deque
from datetime import date, datetime

import pandas as pd

BELKA_TAX_RATE = 0.19
FOREIGN_WHT_CREDIT_CAP = 0.15
TAX_EXEMPT_ACCOUNTS = {"IKE", "IKZE"}
ACCOUNT_OPTIONS = ["XTB", "IKE", "IKZE", "Bossa", "mBank", "IBKR", "Inne"]

_TX_ORDER = {"BUY": 0, "DIVIDEND": 1, "SELL": 2}


def _to_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None or pd.isna(value):
        return date.today()
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return date.today()
    return parsed.date()


def calculate_fifo_lots_and_realized(transactions_df: pd.DataFrame) -> dict:
    """
    Przetwarza chronologicznie transakcje `BUY`, `SELL` i `DIVIDEND` metodą FIFO
    (z rozdzieleniem na pary `(ticker, account)`).
    """
    sales_cols = [
        "id",
        "sell_date",
        "tax_year",
        "ticker",
        "account",
        "quantity",
        "sell_price_native",
        "currency",
        "fx_rate",
        "proceeds_pln",
        "cost_pln",
        "fee_pln",
        "gain_pln",
        "is_tax_exempt",
        "unmatched_qty",
    ]
    div_cols = [
        "id",
        "pay_date",
        "tax_year",
        "ticker",
        "account",
        "gross_native",
        "currency",
        "fx_rate",
        "gross_pln",
        "wht_native",
        "wht_pln",
        "tax_due_pl_pln",
        "net_pln",
        "is_tax_exempt",
    ]

    if transactions_df is None or transactions_df.empty:
        return {
            "open_lots": [],
            "realized_sales": pd.DataFrame(columns=sales_cols),
            "dividends": pd.DataFrame(columns=div_cols),
        }

    df = transactions_df.copy()
    df["_ts"] = pd.to_datetime(df.get("timestamp"), errors="coerce").fillna(pd.Timestamp.now())
    if "tx_type" not in df.columns:
        df["tx_type"] = "BUY"
    df["_tx_type"] = df["tx_type"].fillna("BUY").astype(str).str.upper().str.strip()
    df["_tx_order"] = df["_tx_type"].map(_TX_ORDER).fillna(0).astype(int)
    if "id" not in df.columns:
        df["id"] = range(1, len(df) + 1)
    df["_sort_id"] = pd.to_numeric(df["id"], errors="coerce").fillna(0)

    df = df.sort_values(["_ts", "_tx_order", "_sort_id"]).reset_index(drop=True)

    lot_queues: dict[tuple[str, str], deque] = defaultdict(deque)
    realized_sales: list[dict] = []
    dividends: list[dict] = []

    for _, row in df.iterrows():
        tx_type = str(row["_tx_type"])
        ticker = str(row["ticker"])
        account = str(row.get("account") or "XTB").strip() or "XTB"
        qty = float(row.get("quantity") or 0.0)
        avg_price = float(row.get("avg_price") or 0.0)
        fee = float(row.get("fee") or 0.0)
        tax_withheld = float(row.get("tax_withheld") or 0.0)
        tx_dt = _to_date(row["_ts"])

        raw_curr = row.get("currency")
        currency = str(raw_curr).strip().upper() if pd.notna(raw_curr) and str(raw_curr).strip() else "PLN"

        if currency == "PLN":
            fx = 1.0
        elif "fx_to_pln" in row and pd.notna(row["fx_to_pln"]) and float(row["fx_to_pln"]) > 0:
            fx = float(row["fx_to_pln"])
        elif pd.notna(row.get("fx_rate")) and float(row.get("fx_rate")) > 0:
            fx = float(row["fx_rate"])
        else:
            fx = 1.0

        is_tax_exempt = account.upper() in TAX_EXEMPT_ACCOUNTS
        key = (ticker, account)

        if tx_type == "BUY":
            if qty <= 0:
                continue
            buy_cost_pln = (qty * avg_price + fee) * fx
            lot_queues[key].append(
                {
                    "id": row["id"],
                    "ticker": ticker,
                    "account": account,
                    "quantity": qty,
                    "remaining_qty": qty,
                    "avg_price": avg_price,
                    "unit_cost_pln": buy_cost_pln / qty,
                    "timestamp": row.get("timestamp"),
                    "currency": currency,
                    "fx_rate": fx,
                }
            )

        elif tx_type == "SELL":
            if qty <= 0:
                continue
            proceeds_pln = qty * avg_price * fx
            sell_fee_pln = fee * fx
            qty_to_match = qty
            matched_buy_cost_pln = 0.0

            q = lot_queues[key]
            while qty_to_match > 1e-12 and q:
                lot = q[0]
                take = min(lot["remaining_qty"], qty_to_match)
                matched_buy_cost_pln += take * lot["unit_cost_pln"]
                lot["remaining_qty"] -= take
                qty_to_match -= take
                if lot["remaining_qty"] <= 1e-12:
                    q.popleft()

            unmatched_qty = qty_to_match if qty_to_match > 1e-9 else 0.0
            total_cost_pln = matched_buy_cost_pln + sell_fee_pln
            gain_pln = proceeds_pln - total_cost_pln

            realized_sales.append(
                {
                    "id": row["id"],
                    "sell_date": tx_dt,
                    "tax_year": tx_dt.year,
                    "ticker": ticker,
                    "account": account,
                    "quantity": qty,
                    "sell_price_native": avg_price,
                    "currency": currency,
                    "fx_rate": fx,
                    "proceeds_pln": proceeds_pln,
                    "cost_pln": total_cost_pln,
                    "fee_pln": sell_fee_pln,
                    "gain_pln": gain_pln,
                    "is_tax_exempt": is_tax_exempt,
                    "unmatched_qty": unmatched_qty,
                }
            )

        elif tx_type == "DIVIDEND":
            gross_native = qty * avg_price
            gross_pln = gross_native * fx
            wht_pln = tax_withheld * fx

            if is_tax_exempt:
                tax_due_pl_pln = 0.0
            elif currency == "PLN":
                tax_due_pl_pln = max(0.0, gross_pln * BELKA_TAX_RATE - wht_pln)
            else:
                creditable_wht = min(wht_pln, gross_pln * FOREIGN_WHT_CREDIT_CAP)
                tax_due_pl_pln = max(0.0, gross_pln * BELKA_TAX_RATE - creditable_wht)

            net_pln = gross_pln - wht_pln - tax_due_pl_pln

            dividends.append(
                {
                    "id": row["id"],
                    "pay_date": tx_dt,
                    "tax_year": tx_dt.year,
                    "ticker": ticker,
                    "account": account,
                    "gross_native": gross_native,
                    "currency": currency,
                    "fx_rate": fx,
                    "gross_pln": gross_pln,
                    "wht_native": tax_withheld,
                    "wht_pln": wht_pln,
                    "tax_due_pl_pln": tax_due_pl_pln,
                    "net_pln": net_pln,
                    "is_tax_exempt": is_tax_exempt,
                }
            )

    open_lots: list[dict] = []
    for q in lot_queues.values():
        for lot in q:
            if lot["remaining_qty"] > 1e-9:
                open_lots.append(
                    {
                        "id": lot["id"],
                        "ticker": lot["ticker"],
                        "account": lot["account"],
                        "quantity": lot["remaining_qty"],
                        "cost_pln": lot["remaining_qty"] * lot["unit_cost_pln"],
                        "avg_price": lot["avg_price"],
                        "timestamp": lot["timestamp"],
                        "currency": lot["currency"],
                        "fx_rate": lot["fx_rate"],
                    }
                )

    return {
        "open_lots": open_lots,
        "realized_sales": pd.DataFrame(realized_sales, columns=sales_cols),
        "dividends": pd.DataFrame(dividends, columns=div_cols),
    }


def summarize_pit38_by_year(
    realized_sales_df: pd.DataFrame,
    dividends_df: pd.DataFrame,
    tax_year: int,
) -> dict:
    """Agreguje roczne podsumowanie PIT-38 (giełda + dywidendy), wyłączając konta IKE/IKZE."""
    if realized_sales_df is not None and not realized_sales_df.empty:
        yr_sales = realized_sales_df[realized_sales_df["tax_year"] == int(tax_year)].copy()
        taxable_sales = yr_sales[~yr_sales["is_tax_exempt"]].copy()
        exempt_sales = yr_sales[yr_sales["is_tax_exempt"]].copy()
    else:
        taxable_sales = pd.DataFrame()
        exempt_sales = pd.DataFrame()

    if dividends_df is not None and not dividends_df.empty:
        yr_divs = dividends_df[dividends_df["tax_year"] == int(tax_year)].copy()
        taxable_divs = yr_divs[~yr_divs["is_tax_exempt"]].copy()
        exempt_divs = yr_divs[yr_divs["is_tax_exempt"]].copy()
    else:
        taxable_divs = pd.DataFrame()
        exempt_divs = pd.DataFrame()

    sales_revenue = float(taxable_sales["proceeds_pln"].sum()) if not taxable_sales.empty else 0.0
    sales_cost = float(taxable_sales["cost_pln"].sum()) if not taxable_sales.empty else 0.0
    sales_profit = sales_revenue - sales_cost
    capital_gains_tax = max(0.0, sales_profit * BELKA_TAX_RATE)

    div_gross = float(taxable_divs["gross_pln"].sum()) if not taxable_divs.empty else 0.0
    div_wht = float(taxable_divs["wht_pln"].sum()) if not taxable_divs.empty else 0.0
    div_tax_due = float(taxable_divs["tax_due_pl_pln"].sum()) if not taxable_divs.empty else 0.0
    div_net = float(taxable_divs["net_pln"].sum()) if not taxable_divs.empty else 0.0

    exempt_sales_gain = float(exempt_sales["gain_pln"].sum()) if not exempt_sales.empty else 0.0
    exempt_div_net = float(exempt_divs["net_pln"].sum()) if not exempt_divs.empty else 0.0

    return {
        "tax_year": int(tax_year),
        "sales_revenue_pln": sales_revenue,
        "sales_cost_pln": sales_cost,
        "sales_profit_pln": sales_profit,
        "capital_gains_tax_pln": capital_gains_tax,
        "dividends_gross_pln": div_gross,
        "dividends_wht_pln": div_wht,
        "dividends_tax_due_pl_pln": div_tax_due,
        "dividends_net_pln": div_net,
        "total_tax_due_pl_pln": capital_gains_tax + div_tax_due,
        "exempt_sales_gain_pln": exempt_sales_gain,
        "exempt_dividends_net_pln": exempt_div_net,
        "taxable_sales_df": taxable_sales,
        "taxable_dividends_df": taxable_divs,
    }
