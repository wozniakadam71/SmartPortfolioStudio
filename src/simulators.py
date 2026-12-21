"""Czyste silniki symulacyjne (zero importów Streamlit): uśrednianie ceny, FIRE, Stress-Test."""

from __future__ import annotations

import pandas as pd

BELKA_TAX_RATE = 0.19

STRESS_TEST_PRESETS: dict[str, dict[str, float]] = {
    "📉 Krach giełdowy (2008 / COVID)": {
        "equity_pct": -35.0,
        "bonds_pct": 4.0,
        "gold_pct": 8.0,
        "crypto_pct": -55.0,
        "fx_pct": 6.0,
    },
    "🔥 Inflacja i stopy (2022)": {
        "equity_pct": -22.0,
        "bonds_pct": 6.0,
        "gold_pct": 2.0,
        "crypto_pct": -65.0,
        "fx_pct": 8.0,
    },
    "❄️ Krypto-zima": {
        "equity_pct": -10.0,
        "bonds_pct": 0.0,
        "gold_pct": 3.0,
        "crypto_pct": -70.0,
        "fx_pct": 0.0,
    },
    "💪 Mocny złoty (PLN w górę)": {
        "equity_pct": 0.0,
        "bonds_pct": 0.0,
        "gold_pct": 0.0,
        "crypto_pct": 0.0,
        "fx_pct": -15.0,
    },
    "🌍 Globalna korekta (-15%)": {
        "equity_pct": -15.0,
        "bonds_pct": 2.0,
        "gold_pct": 5.0,
        "crypto_pct": -30.0,
        "fx_pct": 3.0,
    },
    "🎛️ Własny scenariusz": {
        "equity_pct": -20.0,
        "bonds_pct": 0.0,
        "gold_pct": 5.0,
        "crypto_pct": -40.0,
        "fx_pct": 0.0,
    },
}


def calculate_averaging_simulation(
    current_qty: float,
    current_avg_price: float,
    current_market_price: float,
    added_budget_native: float = 0.0,
    target_avg_price: float | None = None,
) -> dict:
    """
    Symuluje uśrednienie ceny zakupu po dokupieniu za `added_budget_native`
    oraz (opcjonalnie) wylicza ile sztuk/kapitału potrzeba do osiągnięcia `target_avg_price`.
    """
    qty = max(0.0, float(current_qty or 0.0))
    avg_p = max(0.0, float(current_avg_price or 0.0))
    mkt_p = max(0.0, float(current_market_price or 0.0))
    budget = max(0.0, float(added_budget_native or 0.0))

    added_qty = (budget / mkt_p) if (mkt_p > 0 and budget > 0) else 0.0
    new_total_qty = qty + added_qty
    new_total_cost = (qty * avg_p) + (added_qty * mkt_p)
    new_avg_price = (new_total_cost / new_total_qty) if new_total_qty > 0 else avg_p
    breakeven_move_pct = (
        ((new_avg_price / mkt_p) - 1.0) * 100.0 if mkt_p > 0 and new_avg_price > 0 else 0.0
    )

    target_possible = False
    required_qty: float | None = None
    required_budget: float | None = None

    if target_avg_price is not None and float(target_avg_price) > 0 and qty > 0 and mkt_p > 0:
        tgt = float(target_avg_price)
        is_between_down = mkt_p < tgt < avg_p
        is_between_up = avg_p < tgt < mkt_p
        if is_between_down or is_between_up:
            req_q = qty * (avg_p - tgt) / (tgt - mkt_p)
            if req_q > 0:
                target_possible = True
                required_qty = float(req_q)
                required_budget = float(req_q * mkt_p)

    return {
        "added_qty": float(added_qty),
        "new_total_qty": float(new_total_qty),
        "new_avg_price": float(new_avg_price),
        "new_total_cost": float(new_total_cost),
        "breakeven_move_pct": float(breakeven_move_pct),
        "target_possible": target_possible,
        "required_qty_for_target": required_qty,
        "required_budget_for_target": required_budget,
    }


def calculate_fire_metrics(
    initial_balance: float,
    monthly_contribution: float,
    annual_return_pct: float,
    annual_inflation_pct: float,
    years: int,
    monthly_expense_today: float = 0.0,
    swr_pct: float = 4.0,
    apply_belka: bool = True,
) -> dict:
    """
    Symuluje wzrost majątku (procent składany z inflacją i podatkiem Belki)
    oraz wylicza liczbę FIRE i moment osiągnięcia wolności finansowej.
    """
    init_bal = max(0.0, float(initial_balance or 0.0))
    m_contrib = max(0.0, float(monthly_contribution or 0.0))
    horizon_years = max(1, int(years))
    horizon_months = horizon_years * 12
    sim_months = max(horizon_years, 50) * 12
    monthly_rate = (float(annual_return_pct) / 100.0) / 12.0
    inf_rate = float(annual_inflation_pct) / 100.0
    swr = float(swr_pct) / 100.0
    expense = max(0.0, float(monthly_expense_today or 0.0))

    fire_target_real = ((expense * 12.0) / swr) if (expense > 0 and swr > 0) else 0.0

    future_gross: list[float] = []
    future_net: list[float] = []
    real_values: list[float] = []
    invested_cash: list[float] = []
    months_idx: list[int] = []

    current_val = init_bal
    total_invested = init_bal
    fire_month_index: int | None = None

    for m in range(sim_months + 1):
        gain = max(0.0, current_val - total_invested)
        tax = gain * BELKA_TAX_RATE if apply_belka else 0.0
        net_val = current_val - tax
        inflation_factor = (1.0 + inf_rate) ** (m / 12.0)
        real_val = net_val / inflation_factor if inflation_factor > 0 else net_val

        if m <= horizon_months:
            future_gross.append(current_val)
            future_net.append(net_val)
            real_values.append(real_val)
            invested_cash.append(total_invested)
            months_idx.append(m)

        if fire_target_real > 0 and fire_month_index is None and real_val >= fire_target_real:
            fire_month_index = m

        current_val = current_val * (1.0 + monthly_rate) + m_contrib
        total_invested += m_contrib

    final_gross = float(future_gross[-1])
    final_net = float(future_net[-1])
    final_real = float(real_values[-1])
    final_invested = float(invested_cash[-1])
    pure_profit_net = final_net - final_invested
    total_tax = final_gross - final_net
    final_passive_monthly_real = (final_real * swr / 12.0) if swr > 0 else 0.0
    fire_progress_pct = (
        (final_real / fire_target_real * 100.0) if fire_target_real > 0 else 0.0
    )
    fire_years_needed = (
        (fire_month_index / 12.0) if fire_month_index is not None else None
    )
    fire_reached_within_horizon = bool(
        fire_month_index is not None and fire_month_index <= horizon_months
    )

    return {
        "future_gross": future_gross,
        "future_net": future_net,
        "real_values": real_values,
        "invested_cash": invested_cash,
        "months_idx": months_idx,
        "final_gross": final_gross,
        "final_net": final_net,
        "final_real": final_real,
        "final_invested": final_invested,
        "pure_profit_net": pure_profit_net,
        "total_tax": total_tax,
        "fire_target_real": float(fire_target_real),
        "fire_month_index": fire_month_index,
        "fire_years_needed": fire_years_needed,
        "fire_reached_within_horizon": fire_reached_within_horizon,
        "final_passive_monthly_real": float(final_passive_monthly_real),
        "fire_progress_at_horizon_pct": float(fire_progress_pct),
    }


def _category_shock_key(category: str) -> str:
    c = str(category or "").lower()
    if "obligac" in c or "bezpiecz" in c:
        return "bonds_pct"
    if "surowc" in c or "złot" in c or "zlot" in c or "gold" in c:
        return "gold_pct"
    if "krypto" in c or "crypto" in c:
        return "crypto_pct"
    return "equity_pct"


def run_portfolio_stress_test(
    valued_df: pd.DataFrame,
    shocks: dict[str, float],
) -> dict:
    """
    Symuluje wpływ szoków rynkowych i walutowych na aktualny portfel (PLN).
    Szok walutowy (`fx_pct`) jest stosowany wyłącznie do aktywów o walucie != 'PLN'.
    """
    empty_cat = pd.DataFrame(
        columns=["Kategoria", "Obecnie (PLN)", "Po szoku (PLN)", "Zmiana (PLN)", "Zmiana (%)"]
    )
    empty_asset = pd.DataFrame(
        columns=["Nazwa", "Kategoria", "Waluta", "Obecnie (PLN)", "Po szoku (PLN)", "Zmiana (PLN)", "Zmiana (%)"]
    )
    if valued_df is None or valued_df.empty:
        return {
            "current_total_pln": 0.0,
            "stressed_total_pln": 0.0,
            "delta_pln": 0.0,
            "delta_pct": 0.0,
            "cushion_vs_100pct_equity_pln": 0.0,
            "by_category_df": empty_cat,
            "by_asset_df": empty_asset,
        }

    eq_shock = float(shocks.get("equity_pct", 0.0))
    fx_shock = float(shocks.get("fx_pct", 0.0))

    rows = []
    for _, row in valued_df.iterrows():
        cur_val = float(row.get("Wartość (PLN)") or 0.0)
        if cur_val <= 0:
            continue
        cat = str(row.get("Kategoria") or "📈 Akcje / ETF")
        curr = str(row.get("Waluta") or "PLN").strip().upper()
        name = str(row.get("Nazwa") or row.get("ticker") or "")
        asset_shock = float(shocks.get(_category_shock_key(cat), 0.0))
        applied_fx = fx_shock if curr != "PLN" else 0.0

        mult = max(0.0, (1.0 + asset_shock / 100.0) * (1.0 + applied_fx / 100.0))
        stressed_val = cur_val * mult
        delta = stressed_val - cur_val
        delta_pct = (delta / cur_val * 100.0) if cur_val > 0 else 0.0

        rows.append(
            {
                "Nazwa": name,
                "Kategoria": cat,
                "Waluta": curr,
                "Obecnie (PLN)": cur_val,
                "Po szoku (PLN)": stressed_val,
                "Zmiana (PLN)": delta,
                "Zmiana (%)": delta_pct,
            }
        )

    if not rows:
        return {
            "current_total_pln": 0.0,
            "stressed_total_pln": 0.0,
            "delta_pln": 0.0,
            "delta_pct": 0.0,
            "cushion_vs_100pct_equity_pln": 0.0,
            "by_category_df": empty_cat,
            "by_asset_df": empty_asset,
        }

    asset_df = pd.DataFrame(rows)
    grouped_asset = (
        asset_df.groupby(["Nazwa", "Kategoria", "Waluta"], as_index=False)[
            ["Obecnie (PLN)", "Po szoku (PLN)", "Zmiana (PLN)"]
        ]
        .sum()
    )
    grouped_asset["Zmiana (%)"] = (
        grouped_asset["Zmiana (PLN)"] / grouped_asset["Obecnie (PLN)"] * 100.0
    ).fillna(0.0)
    grouped_asset = grouped_asset.sort_values("Zmiana (PLN)", ascending=True).reset_index(drop=True)

    cat_df = (
        asset_df.groupby("Kategoria", as_index=False)[
            ["Obecnie (PLN)", "Po szoku (PLN)", "Zmiana (PLN)"]
        ]
        .sum()
    )
    cat_df["Zmiana (%)"] = (
        cat_df["Zmiana (PLN)"] / cat_df["Obecnie (PLN)"] * 100.0
    ).fillna(0.0)
    cat_df = cat_df.sort_values("Zmiana (PLN)", ascending=True).reset_index(drop=True)

    current_total = float(asset_df["Obecnie (PLN)"].sum())
    stressed_total = float(asset_df["Po szoku (PLN)"].sum())
    delta_total = stressed_total - current_total
    delta_total_pct = (delta_total / current_total * 100.0) if current_total > 0 else 0.0

    all_equity_stressed = current_total * max(0.0, 1.0 + eq_shock / 100.0)
    cushion = stressed_total - all_equity_stressed

    return {
        "current_total_pln": current_total,
        "stressed_total_pln": stressed_total,
        "delta_pln": delta_total,
        "delta_pct": delta_total_pct,
        "cushion_vs_100pct_equity_pln": float(cushion),
        "by_category_df": cat_df,
        "by_asset_df": grouped_asset,
    }
