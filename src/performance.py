"""Silnik krzywej kapitału, metryk zwrotu (XIRR, TWR, Max Drawdown) oraz benchmarku PME."""

from datetime import date, datetime

import numpy as np
import pandas as pd

from src.bonds import (
    DEFAULT_FORECAST_CPI,
    DEFAULT_FORECAST_NBP,
    FACE_VALUE,
    evaluate_bond,
)


def _to_date(value, default: date | None = None) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None or pd.isna(value):
        return default or date.today()
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return default or date.today()
    return parsed.date()


def calculate_xirr(cashflows: list[tuple[date, float]]) -> float | None:
    """
    Oblicza roczną stopę zwrotu ważoną kapitałem (XIRR) metodą bisekcji.
    Wpłaty powinny mieć wartość ujemną, a końcowa wycena portfela — dodatnią.
    """
    if not cashflows or len(cashflows) < 2:
        return None

    all_flows = [(_to_date(d), float(amt)) for d, amt in cashflows]
    all_flows.sort(key=lambda x: x[0])
    d0 = all_flows[0][0]
    total_days = (all_flows[-1][0] - d0).days
    if total_days < 1:
        return None

    has_neg = any(a < 0 for _, a in all_flows)
    has_pos = any(a > 0 for _, a in all_flows)
    if not has_neg:
        return None
    if not has_pos:
        return -1.0

    normalized = [(d, a) for d, a in all_flows if a != 0]
    if len(normalized) < 2:
        return None

    d0 = normalized[0][0]
    years = np.array([(d - d0).days / 365.0 for d, _ in normalized], dtype=float)
    amounts = np.array([a for _, a in normalized], dtype=float)

    def npv(rate: float) -> float:
        return float(np.sum(amounts / ((1.0 + rate) ** years)))

    low = -0.9999
    high = 10.0
    f_low = npv(low)
    f_high = npv(high)

    # Rozszerzamy górny zakres, jeśli stopa zwrotu przekracza 1000% rocznie
    while f_low * f_high > 0 and high < 1000.0:
        high *= 2.0
        f_high = npv(high)

    if f_low == 0.0:
        return low
    if f_high == 0.0:
        return high
    if f_low * f_high > 0:
        return None

    for _ in range(120):
        mid = (low + high) / 2.0
        f_mid = npv(mid)
        if abs(f_mid) < 1e-8 or (high - low) < 1e-9:
            return float(mid)
        if f_low * f_mid <= 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid

    return float((low + high) / 2.0)


def calculate_twr_series(portfolio_values: pd.Series, daily_cashflows: pd.Series) -> pd.Series:
    """
    Oblicza skumulowaną stopę zwrotu ważoną czasem (TWR) niezależną od wielkości wpłat.
    Zwraca szereg ułamkowy (np. 0.15 = +15%).
    """
    if portfolio_values is None or portfolio_values.empty:
        return pd.Series(dtype=float)

    vals = portfolio_values.astype(float).to_numpy()
    cfs = daily_cashflows.reindex(portfolio_values.index).fillna(0.0).astype(float).to_numpy()
    n = len(vals)
    daily_returns = np.zeros(n, dtype=float)

    if n > 0:
        if cfs[0] > 0 and vals[0] > 0:
            daily_returns[0] = (vals[0] / cfs[0]) - 1.0
        else:
            daily_returns[0] = 0.0

    for t in range(1, n):
        v_prev = vals[t - 1]
        v_curr = vals[t]
        cf = cfs[t]
        if v_prev > 0:
            daily_returns[t] = ((v_curr - cf) / v_prev) - 1.0
        elif cf > 0 and v_curr > 0:
            daily_returns[t] = (v_curr / cf) - 1.0
        else:
            daily_returns[t] = 0.0

    cum_twr = np.cumprod(1.0 + daily_returns) - 1.0
    return pd.Series(cum_twr, index=portfolio_values.index, dtype=float)


def calculate_max_drawdown_from_twr(twr_series: pd.Series) -> float:
    """Wylicza maksymalne obsunięcie (Max Drawdown) z krzywej TWR (odporne na dopłaty)."""
    if twr_series is None or twr_series.empty:
        return 0.0
    wealth = 1.0 + twr_series.astype(float)
    running_max = wealth.cummax()
    drawdown = (wealth / running_max) - 1.0
    min_dd = drawdown.min()
    return float(min_dd) if pd.notna(min_dd) else 0.0


def calculate_drawdown_series(twr_series: pd.Series) -> pd.Series:
    """
    Zwraca dzienną serię obsunięcia od historycznego szczytu (drawdown) w procentach (<= 0.0)
    na podstawie ułamkowej serii TWR (np. 0.10 = +10%).
    """
    if twr_series is None or twr_series.empty:
        return pd.Series(dtype=float)
    wealth = (1.0 + twr_series.fillna(0.0)).clip(lower=0.0)
    running_max = wealth.cummax().replace(0.0, np.nan)
    dd_pct = ((wealth / running_max) - 1.0).fillna(0.0) * 100.0
    return dd_pct.clip(upper=0.0)


def build_monthly_returns_table(history_df: pd.DataFrame) -> pd.DataFrame:
    """
    Buduje miesięczną tabelę stóp zwrotu (TWR %) z kolumną roczną.
    Nie używa przestarzałych aliasów resample('M'/'ME').
    """
    month_labels = ["Sty", "Lut", "Mar", "Kwi", "Maj", "Cze", "Lip", "Sie", "Wrz", "Paź", "Lis", "Gru"]
    columns = ["Rok"] + month_labels + ["Rok (%)"]
    if history_df is None or history_df.empty or "TWR (%)" not in history_df.columns:
        return pd.DataFrame(columns=columns)

    twr = history_df["TWR (%)"].dropna()
    if twr.empty:
        return pd.DataFrame(columns=columns)

    idx = pd.to_datetime(twr.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    wealth = pd.Series(1.0 + (twr.astype(float).values / 100.0), index=idx).sort_index()

    grouped = wealth.groupby([wealth.index.year, wealth.index.month])
    period_keys = sorted(grouped.groups.keys())

    monthly_returns: dict[tuple[int, int], float] = {}
    prev_end: float | None = None
    for ym in period_keys:
        grp = grouped.get_group(ym)
        end_w = float(grp.iloc[-1])
        base_w = prev_end if prev_end is not None else float(grp.iloc[0])
        if base_w > 0:
            monthly_returns[ym] = ((end_w / base_w) - 1.0) * 100.0
        else:
            monthly_returns[ym] = 0.0
        prev_end = end_w

    years = sorted({y for y, _ in period_keys}, reverse=True)
    rows = []
    for yr in years:
        row: dict = {"Rok": int(yr)}
        ytd_factor = 1.0
        has_any = False
        for m_num, m_label in enumerate(month_labels, start=1):
            val = monthly_returns.get((yr, m_num))
            if val is not None:
                row[m_label] = val
                ytd_factor *= 1.0 + (val / 100.0)
                has_any = True
            else:
                row[m_label] = np.nan
        row["Rok (%)"] = (ytd_factor - 1.0) * 100.0 if has_any else np.nan
        rows.append(row)

    return pd.DataFrame(rows, columns=columns)


def build_equity_curve(
    market_positions: pd.DataFrame,
    bonds_df: pd.DataFrame,
    price_history_pln: pd.DataFrame,
    benchmark_series_pln: pd.Series | None = None,
    as_of_date: date | None = None,
    forecast_cpi: float = DEFAULT_FORECAST_CPI,
    forecast_nbp: float = DEFAULT_FORECAST_NBP,
) -> dict:
    """
    Buduje prawdziwą dzienną krzywą kapitału portfela (PLN) od pierwszej transakcji:
    każde aktywo i obligacja wchodzą do wyceny dokładnie w dniu swojego zakupu.
    """
    today = _to_date(as_of_date) if as_of_date is not None else date.today()
    purchase_dates: list[date] = []

    if market_positions is not None and not market_positions.empty:
        for _, row in market_positions.iterrows():
            purchase_dates.append(_to_date(row.get("timestamp"), default=today))
    if bonds_df is not None and not bonds_df.empty:
        for _, row in bonds_df.iterrows():
            purchase_dates.append(_to_date(row.get("purchase_date"), default=today))

    if not purchase_dates:
        empty_df = pd.DataFrame(
            columns=[
                "Wartość Portfela (PLN)",
                "Wpłacony Kapitał (PLN)",
                "TWR (%)",
                "Drawdown (%)",
                "Benchmark (PLN)",
                "Benchmark TWR (%)",
                "Benchmark Drawdown (%)",
            ]
        )
        return {
            "history_df": empty_df,
            "xirr": None,
            "twr": 0.0,
            "max_drawdown": 0.0,
            "total_invested": 0.0,
            "final_value": 0.0,
            "benchmark_final_value": None,
            "benchmark_twr": None,
            "benchmark_xirr": None,
            "days_span": 0,
        }

    start_date = min(min(purchase_dates), today)
    date_index = pd.date_range(start=start_date, end=today, freq="D")

    daily_cashflow = pd.Series(0.0, index=date_index, dtype=float)
    xirr_flows: list[tuple[date, float]] = []

    # 1. AKTYWA RYNKOWE (macierzowo: holdings_df * prices_pln; wspiera BUY, SELL, DIVIDEND)
    market_value = pd.Series(0.0, index=date_index, dtype=float)
    if market_positions is not None and not market_positions.empty:
        tx_types = (
            market_positions["tx_type"].fillna("BUY").astype(str).str.upper().str.strip()
            if "tx_type" in market_positions.columns
            else pd.Series("BUY", index=market_positions.index)
        )
        non_div_mask = tx_types != "DIVIDEND"
        unique_tickers = list(
            dict.fromkeys([str(t) for t in market_positions.loc[non_div_mask, "ticker"].dropna()])
        )
        delta_qty = pd.DataFrame(0.0, index=date_index, columns=unique_tickers, dtype=float)
        unit_cost_fallback: dict[str, float] = {}

        for idx, row in market_positions.iterrows():
            tx_type = str(tx_types.loc[idx])
            t = str(row["ticker"])
            qty = float(row.get("quantity") or 0.0)
            tx_dt = _to_date(row.get("timestamp"), default=today)
            tx_ts = pd.Timestamp(min(tx_dt, today))

            if "Koszt (PLN)" in row and pd.notna(row["Koszt (PLN)"]):
                amount_pln = float(row["Koszt (PLN)"])
            else:
                fx_val = float(row["fx_to_pln"]) if ("fx_to_pln" in row and pd.notna(row["fx_to_pln"]) and float(row["fx_to_pln"]) > 0) else 1.0
                amount_pln = qty * float(row.get("avg_price", 0.0)) * fx_val

            if tx_type == "DIVIDEND":
                if "net_pln" in row and pd.notna(row["net_pln"]):
                    div_net = float(row["net_pln"])
                else:
                    div_net = amount_pln
                if div_net > 0:
                    xirr_flows.append((tx_dt, div_net))
                continue

            if tx_type == "SELL":
                if t in delta_qty.columns:
                    delta_qty.loc[tx_ts, t] -= qty
                daily_cashflow.loc[tx_ts] -= amount_pln
                xirr_flows.append((tx_dt, amount_pln))
            else:  # BUY
                if t in delta_qty.columns:
                    delta_qty.loc[tx_ts, t] += qty
                daily_cashflow.loc[tx_ts] += amount_pln
                xirr_flows.append((tx_dt, -amount_pln))
                if qty > 0 and t not in unit_cost_fallback:
                    unit_cost_fallback[t] = amount_pln / qty

        if unique_tickers:
            holdings_df = delta_qty.cumsum().clip(lower=0.0)

            aligned_prices = pd.DataFrame(index=date_index, columns=unique_tickers, dtype=float)
            if price_history_pln is not None and not price_history_pln.empty:
                hist_clean = price_history_pln.copy()
                hist_clean.index = pd.to_datetime(hist_clean.index).tz_localize(None)
                hist_clean = hist_clean.sort_index()
                for t in unique_tickers:
                    if t in hist_clean.columns:
                        col_series = hist_clean[t].reindex(date_index).ffill().bfill()
                        aligned_prices[t] = col_series

            for t in unique_tickers:
                if aligned_prices[t].isna().all():
                    aligned_prices[t] = unit_cost_fallback.get(t, 0.0)
                else:
                    aligned_prices[t] = aligned_prices[t].ffill().bfill().fillna(unit_cost_fallback.get(t, 0.0))

            market_value = (holdings_df * aligned_prices).sum(axis=1)

    # 2. OBLIGACJE SKARBOWE (dzienna wycena brutto od daty zakupu)
    bonds_value = pd.Series(0.0, index=date_index, dtype=float)
    if bonds_df is not None and not bonds_df.empty:
        for _, b_row in bonds_df.iterrows():
            b_dict = b_row.to_dict()
            buy_dt = _to_date(b_dict.get("purchase_date"), default=today)
            buy_ts = pd.Timestamp(min(buy_dt, today))
            nominal = float(b_dict["units"]) * FACE_VALUE

            daily_cashflow.loc[buy_ts] += nominal
            xirr_flows.append((buy_dt, -nominal))

            vals = []
            for d in date_index:
                d_date = d.date()
                if d_date < buy_dt:
                    vals.append(0.0)
                else:
                    vals.append(
                        evaluate_bond(
                            b_dict,
                            as_of_date=d_date,
                            forecast_cpi=forecast_cpi,
                            forecast_nbp=forecast_nbp,
                        )["gross_value"]
                    )
            bonds_value += pd.Series(vals, index=date_index, dtype=float)

    portfolio_value = market_value + bonds_value
    invested_capital = daily_cashflow.cumsum()
    twr_series = calculate_twr_series(portfolio_value, daily_cashflow)
    max_dd = calculate_max_drawdown_from_twr(twr_series)

    final_value = float(portfolio_value.iloc[-1])
    total_invested = float(invested_capital.iloc[-1])
    xirr_val = calculate_xirr(xirr_flows + [(today, final_value)])

    # 3. SYMULOWANY BENCHMARK (PME — te same wpłaty w tych samych dniach)
    bench_value = pd.Series(np.nan, index=date_index, dtype=float)
    bench_twr = pd.Series(np.nan, index=date_index, dtype=float)
    bench_final: float | None = None
    bench_twr_final: float | None = None
    bench_xirr: float | None = None

    if benchmark_series_pln is not None and not benchmark_series_pln.empty:
        b_clean = benchmark_series_pln.copy().dropna()
        if not b_clean.empty:
            b_clean.index = pd.to_datetime(b_clean.index).tz_localize(None)
            b_clean = b_clean.sort_index().reindex(date_index).ffill().bfill()
            if not b_clean.isna().all() and float(b_clean.iloc[0]) > 0:
                bench_units = (daily_cashflow / b_clean).fillna(0.0).cumsum()
                bench_value = bench_units * b_clean
                bench_twr = (b_clean / float(b_clean.iloc[0])) - 1.0
                bench_final = float(bench_value.iloc[-1])
                bench_twr_final = float(bench_twr.iloc[-1])
                bench_xirr = calculate_xirr(xirr_flows + [(today, bench_final)])

    drawdown_pct = calculate_drawdown_series(twr_series)
    bench_drawdown_pct = (
        calculate_drawdown_series(bench_twr)
        if not bench_twr.isna().all()
        else pd.Series(np.nan, index=date_index, dtype=float)
    )

    history_df = pd.DataFrame(
        {
            "Wartość Portfela (PLN)": portfolio_value,
            "Wpłacony Kapitał (PLN)": invested_capital,
            "TWR (%)": twr_series * 100.0,
            "Drawdown (%)": drawdown_pct,
            "Benchmark (PLN)": bench_value,
            "Benchmark TWR (%)": bench_twr * 100.0,
            "Benchmark Drawdown (%)": bench_drawdown_pct,
        },
        index=date_index,
    )

    return {
        "history_df": history_df,
        "xirr": xirr_val,
        "twr": float(twr_series.iloc[-1]) if not twr_series.empty else 0.0,
        "max_drawdown": max_dd,
        "total_invested": total_invested,
        "final_value": final_value,
        "benchmark_final_value": bench_final,
        "benchmark_twr": bench_twr_final,
        "benchmark_xirr": bench_xirr,
        "days_span": (today - start_date).days,
    }
