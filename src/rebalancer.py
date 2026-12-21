"""Kalkulator rebalancingu portfela metodą samych dokupów (DCA, bez sprzedaży i podatku Belki)."""

import pandas as pd


def calculate_dca_rebalancing(
    current_values_pln: dict[str, float],
    target_weights_pct: dict[str, float],
    contribution_pln: float,
) -> pd.DataFrame:
    """
    Oblicza podział nowej wpłaty (`contribution_pln`) wyłącznie na dokupy niedoważonych pozycji,
    tak aby zbliżyć portfel do docelowych wag bez sprzedawania aktywów.
    """
    cols = [
        "Pozycja",
        "Obecnie (PLN)",
        "Obecnie (%)",
        "Cel (%)",
        "Odchylenie (pkt %)",
        "Do dokupienia (PLN)",
        "Po wpłacie (%)",
    ]
    keys = list(dict.fromkeys(list(target_weights_pct.keys()) + list(current_values_pln.keys())))
    if not keys:
        return pd.DataFrame(columns=cols)

    contrib = max(0.0, float(contribution_pln or 0.0))
    curr_vals = {k: max(0.0, float(current_values_pln.get(k, 0.0) or 0.0)) for k in keys}
    raw_weights = {k: max(0.0, float(target_weights_pct.get(k, 0.0) or 0.0)) for k in keys}

    weight_sum = sum(raw_weights.values())
    if weight_sum > 0:
        norm_w = {k: raw_weights[k] / weight_sum for k in keys}
    else:
        equal = 1.0 / len(keys)
        norm_w = {k: equal for k in keys}

    current_total = sum(curr_vals.values())
    future_total = current_total + contrib

    deficits = {k: max(0.0, future_total * norm_w[k] - curr_vals[k]) for k in keys}
    deficit_sum = sum(deficits.values())

    buys: dict[str, float] = {}
    for k in keys:
        if contrib == 0.0:
            buys[k] = 0.0
        elif deficit_sum > 0:
            buys[k] = contrib * (deficits[k] / deficit_sum)
        else:
            buys[k] = contrib * norm_w[k]

    rows = []
    for k in keys:
        curr_v = curr_vals[k]
        buy_v = buys[k]
        after_v = curr_v + buy_v
        curr_pct = (curr_v / current_total * 100.0) if current_total > 0 else 0.0
        target_pct = norm_w[k] * 100.0
        after_pct = (after_v / future_total * 100.0) if future_total > 0 else 0.0
        rows.append(
            {
                "Pozycja": k,
                "Obecnie (PLN)": curr_v,
                "Obecnie (%)": curr_pct,
                "Cel (%)": target_pct,
                "Odchylenie (pkt %)": curr_pct - target_pct,
                "Do dokupienia (PLN)": buy_v,
                "Po wpłacie (%)": after_pct,
            }
        )

    return pd.DataFrame(rows, columns=cols).sort_values(
        "Do dokupienia (PLN)", ascending=False
    ).reset_index(drop=True)
