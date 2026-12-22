"""Generator samodzielnego Raportu Inwestora w HTML (offline, gotowy do druku / PDF przez Ctrl+P)."""

from __future__ import annotations

from datetime import date
import html

import pandas as pd


def _esc(val) -> str:
    return html.escape(str(val if val is not None else ""))


def _fmt_pln(val: float, privacy: bool, signed: bool = False) -> str:
    if privacy:
        return "•••• zł"
    if signed:
        return f"{float(val):+,.2f} zł".replace(",", " ")
    return f"{float(val):,.2f} zł".replace(",", " ")


def _render_bars_html(items: list[tuple[str, float, float, str]], privacy: bool) -> str:
    if not items:
        return '<p class="muted">Brak danych do wyświetlenia.</p>'
    rows = []
    for label, amount_pln, pct, color in items:
        clamped = max(0.0, min(100.0, float(pct)))
        amt_txt = "•••• zł" if privacy else f"{float(amount_pln):,.0f} zł".replace(",", " ")
        rows.append(
            f'<div class="bar-row">'
            f'  <div class="bar-meta">'
            f'    <span class="bar-label">{_esc(label)}</span>'
            f'    <span class="bar-val">{amt_txt} &nbsp;<strong>{pct:.1f}%</strong></span>'
            f'  </div>'
            f'  <div class="bar-track">'
            f'    <div class="bar-fill" style="width:{clamped:.2f}%;background:{color};"></div>'
            f'  </div>'
            f'</div>'
        )
    return "\n".join(rows)


def generate_investor_report_html(
    user_name: str,
    user_role: str,
    valued_df: pd.DataFrame,
    perf: dict | None = None,
    bonds_eval_rows: list[dict] | None = None,
    events_df: pd.DataFrame | None = None,
    geo_xray: dict | None = None,
    privacy_mode: bool = False,
    report_date: date | None = None,
) -> str:
    """Generuje kompletny, responsywny plik HTML gotowy do zapisu jako PDF (Ctrl+P)."""
    rep_date = report_date or date.today()
    date_str = rep_date.strftime("%d.%m.%Y")

    has_data = valued_df is not None and not valued_df.empty
    if has_data:
        total_gross = float(valued_df["Wartość (PLN)"].sum())
        total_net = (
            float(valued_df["Wartość netto (PLN)"].sum())
            if "Wartość netto (PLN)" in valued_df.columns
            else total_gross
        )
        total_cost = (
            float(valued_df["Koszt (PLN)"].sum())
            if "Koszt (PLN)" in valued_df.columns
            else total_gross
        )
    else:
        total_gross = 0.0
        total_net = 0.0
        total_cost = 0.0

    total_profit = total_gross - total_cost
    total_pct = (total_profit / total_cost * 100.0) if total_cost > 0 else 0.0
    profit_cls = "pos" if total_profit >= 0 else "neg"

    # Metryki efektywności (jeśli dostępne)
    perf_cards_html = ""
    if perf:
        xirr_val = perf.get("xirr")
        xirr_str = f"{xirr_val * 100:+.2f}%" if xirr_val is not None else "—"
        twr_str = f"{float(perf.get('twr') or 0.0) * 100:+.2f}%"
        mdd_str = f"{float(perf.get('max_drawdown') or 0.0) * 100:.2f}%"
        perf_cards_html = f"""
        <div class="kpi-grid kpi-3">
            <div class="kpi-card">
                <div class="kpi-label">XIRR (rocznie)</div>
                <div class="kpi-value">{_esc(xirr_str)}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">TWR (cały okres)</div>
                <div class="kpi-value">{_esc(twr_str)}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Max Drawdown</div>
                <div class="kpi-value">{_esc(mdd_str)}</div>
            </div>
        </div>
        """

    # Paski alokacji klas aktywów
    asset_palette = {
        "📈 Akcje / ETF": "#2563EB",
        "🏦 Obligacje / Bezpieczne": "#059669",
        "🥇 Surowce / Złoto": "#B8860B",
        "🪙 Krypto": "#D97706",
    }
    cat_bars = []
    fx_bars = []
    if has_data and total_gross > 0:
        cat_agg = valued_df.groupby("Kategoria")["Wartość (PLN)"].sum().sort_values(ascending=False)
        for cat_name, val in cat_agg.items():
            cat_bars.append(
                (str(cat_name), float(val), float(val) / total_gross * 100.0, asset_palette.get(str(cat_name), "#475569"))
            )
        if "Waluta" in valued_df.columns:
            fx_colors = {"PLN": "#059669", "USD": "#2563EB", "EUR": "#B8860B", "GBP": "#7C3AED", "CHF": "#0891B2"}
            fx_agg = valued_df.groupby("Waluta")["Wartość (PLN)"].sum().sort_values(ascending=False)
            for curr_name, val in fx_agg.items():
                fx_bars.append(
                    (str(curr_name), float(val), float(val) / total_gross * 100.0, fx_colors.get(str(curr_name).upper(), "#64748B"))
                )

    geo_bars = []
    if geo_xray and isinstance(geo_xray.get("regions_df"), pd.DataFrame) and not geo_xray["regions_df"].empty:
        reg_colors = ["#2563EB", "#059669", "#B8860B", "#7C3AED", "#D97706", "#0891B2"]
        for idx, (_, r) in enumerate(geo_xray["regions_df"].iterrows()):
            geo_bars.append(
                (
                    str(r["Region"]),
                    float(r["Wartość (PLN)"]),
                    float(r["Udział (%)"]),
                    reg_colors[idx % len(reg_colors)],
                )
            )

    # Tabela pozycji
    positions_html = '<p class="muted">Brak otwartych pozycji w portfelu.</p>'
    if has_data:
        grp = (
            valued_df.groupby("ticker", as_index=False)
            .agg(
                {
                    "Nazwa": "first",
                    "Kategoria": "first",
                    "Waluta": "first",
                    "Koszt (PLN)": "sum",
                    "Wartość (PLN)": "sum",
                }
            )
        )
        grp["Zysk (PLN)"] = grp["Wartość (PLN)"] - grp["Koszt (PLN)"]
        grp["Zysk (%)"] = grp.apply(
            lambda r: (r["Zysk (PLN)"] / r["Koszt (PLN)"] * 100.0) if r["Koszt (PLN)"] > 0 else 0.0,
            axis=1,
        )
        grp = grp.sort_values("Wartość (PLN)", ascending=False)

        row_htmls = []
        for _, r in grp.iterrows():
            z_cls = "pos" if float(r["Zysk (%)"]) >= 0 else "neg"
            row_htmls.append(
                "<tr>"
                f"<td><strong>{_esc(r['Nazwa'])}</strong></td>"
                f"<td>{_esc(r['Kategoria'])}</td>"
                f"<td>{_esc(r['Waluta'])}</td>"
                f"<td class='num'>{_fmt_pln(r['Koszt (PLN)'], privacy_mode)}</td>"
                f"<td class='num'>{_fmt_pln(r['Wartość (PLN)'], privacy_mode)}</td>"
                f"<td class='num {z_cls}'>{_fmt_pln(r['Zysk (PLN)'], privacy_mode, signed=True)}</td>"
                f"<td class='num {z_cls}'>{float(r['Zysk (%)']):+.2f}%</td>"
                "</tr>"
            )
        positions_html = f"""
        <table>
            <thead>
                <tr>
                    <th>Pozycja</th>
                    <th>Klasa</th>
                    <th>Waluta</th>
                    <th class="num">Koszt (PLN)</th>
                    <th class="num">Wartość (PLN)</th>
                    <th class="num">Zysk (PLN)</th>
                    <th class="num">Wynik (%)</th>
                </tr>
            </thead>
            <tbody>
                {"".join(row_htmls)}
            </tbody>
        </table>
        """

    # Obligacje i zdarzenia
    bonds_section_html = ""
    if bonds_eval_rows:
        b_rows = []
        for b in bonds_eval_rows:
            units_txt = "••••" if privacy_mode else f"{float(b.get('Sztuki', 0)):,.2f}"
            b_rows.append(
                "<tr>"
                f"<td><strong>{_esc(b.get('Seria'))}</strong></td>"
                f"<td>{_esc(b.get('Typ'))}</td>"
                f"<td class='num'>{units_txt}</td>"
                f"<td class='num'>{_fmt_pln(b.get('Nominał (PLN)', 0), privacy_mode)}</td>"
                f"<td class='num'>{float(b.get('Oproc. bieżące', 0)):.2f}%</td>"
                f"<td class='num'>{_fmt_pln(b.get('Na rękę dziś (PLN)', 0), privacy_mode)}</td>"
                f"<td>{_esc(b.get('Wykup'))}</td>"
                "</tr>"
            )
        bonds_section_html += f"""
        <section class="card">
            <h2>🏦 Aktywne obligacje skarbowe</h2>
            <table>
                <thead>
                    <tr>
                        <th>Seria</th>
                        <th>Typ</th>
                        <th class="num">Sztuki</th>
                        <th class="num">Nominał</th>
                        <th class="num">Oproc.</th>
                        <th class="num">Na rękę dziś</th>
                        <th>Wykup</th>
                    </tr>
                </thead>
                <tbody>{"".join(b_rows)}</tbody>
            </table>
        </section>
        """

    if events_df is not None and not events_df.empty:
        ev_rows = []
        for _, ev in events_df.head(8).iterrows():
            d_val = ev["Data"]
            d_txt = d_val.strftime("%d.%m.%Y") if hasattr(d_val, "strftime") else str(d_val)
            ev_rows.append(
                "<tr>"
                f"<td>{_esc(d_txt)}</td>"
                f"<td><strong>{_esc(ev.get('Seria'))}</strong></td>"
                f"<td>{_esc(ev.get('Zdarzenie'))}</td>"
                f"<td class='num'>{_fmt_pln(ev.get('Kwota netto (PLN)', 0), privacy_mode)}</td>"
                "</tr>"
            )
        bonds_section_html += f"""
        <section class="card">
            <h2>📅 Najbliższe zdarzenia obligacyjne</h2>
            <table>
                <thead>
                    <tr>
                        <th>Data</th>
                        <th>Seria</th>
                        <th>Zdarzenie</th>
                        <th class="num">Kwota netto (PLN)</th>
                    </tr>
                </thead>
                <tbody>{"".join(ev_rows)}</tbody>
            </table>
        </section>
        """

    priv_badge = (
        '<span class="badge badge-priv">TRYB PRYWATNOŚCI</span>' if privacy_mode else ""
    )

    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Raport Portfela — {_esc(date_str)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, Arial, sans-serif;
    margin: 0;
    padding: 28px;
    background: #F4F6FA;
    color: #0F172A;
    line-height: 1.45;
  }}
  .container {{
    max-width: 980px;
    margin: 0 auto;
  }}
  .header {{
    background: linear-gradient(135deg, #0B0F17 0%, #172033 100%);
    color: #F8FAFC;
    padding: 24px 28px;
    border-radius: 14px;
    border-bottom: 3px solid #D4AF37;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 18px;
  }}
  .header h1 {{
    margin: 0;
    font-size: 22px;
    letter-spacing: -0.02em;
  }}
  .header .sub {{
    margin: 4px 0 0;
    color: #CBD5E1;
    font-size: 13px;
  }}
  .badge {{
    display: inline-block;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.1em;
    padding: 3px 9px;
    border-radius: 999px;
    background: rgba(212, 175, 55, 0.2);
    border: 1px solid #D4AF37;
    color: #F5C542;
    margin-bottom: 6px;
  }}
  .badge-priv {{
    background: rgba(244, 63, 94, 0.2);
    border-color: #F43F5E;
    color: #FDA4AF;
    margin-left: 6px;
  }}
  .date-box {{
    text-align: right;
    font-size: 13px;
    color: #E2E8F0;
  }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 12px;
    margin-bottom: 14px;
  }}
  .kpi-grid.kpi-3 {{
    grid-template-columns: repeat(3, 1fr);
  }}
  .kpi-card {{
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 14px 16px;
    box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
  }}
  .kpi-label {{
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #64748B;
    font-weight: 600;
  }}
  .kpi-value {{
    font-size: 20px;
    font-weight: 700;
    color: #0F172A;
    margin-top: 4px;
    font-variant-numeric: tabular-nums;
  }}
  .kpi-delta {{
    font-size: 12px;
    font-weight: 600;
    margin-top: 2px;
    font-variant-numeric: tabular-nums;
  }}
  .card {{
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 18px 20px;
    margin-bottom: 14px;
    page-break-inside: avoid;
  }}
  .card h2 {{
    margin: 0 0 12px;
    font-size: 15px;
    color: #0F172A;
    border-bottom: 1px solid #F1F5F9;
    padding-bottom: 8px;
  }}
  .split-grid {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 12px;
    margin-bottom: 14px;
  }}
  .bar-row {{ margin-bottom: 10px; }}
  .bar-meta {{
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    margin-bottom: 4px;
  }}
  .bar-label {{ color: #334155; font-weight: 500; }}
  .bar-val {{ color: #475569; font-variant-numeric: tabular-nums; }}
  .bar-track {{
    width: 100%;
    height: 8px;
    background: #E2E8F0;
    border-radius: 999px;
    overflow: hidden;
  }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
  }}
  th, td {{
    padding: 8px 10px;
    border-bottom: 1px solid #E2E8F0;
    text-align: left;
  }}
  th {{
    background: #F8FAFC;
    color: #475569;
    font-weight: 600;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.03em;
  }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .pos {{ color: #059669; font-weight: 600; }}
  .neg {{ color: #E11D48; font-weight: 600; }}
  .muted {{ color: #64748B; font-size: 12px; margin: 0; }}
  .footer {{
    text-align: center;
    color: #64748B;
    font-size: 11px;
    margin-top: 18px;
  }}
  @media (max-width: 780px) {{
    .kpi-grid, .kpi-grid.kpi-3, .split-grid {{ grid-template-columns: 1fr; }}
  }}
  @media print {{
    body {{ background: #FFFFFF; padding: 10px; }}
    .card, .kpi-card {{ box-shadow: none; }}
  }}
</style>
</head>
<body>
  <div class="container">
    <div class="header">
      <div>
        <span class="badge">SMART PORTFOLIO STUDIO</span>{priv_badge}
        <h1>Raport Inwestora</h1>
        <p class="sub">{_esc(user_name)} · {_esc(user_role)}</p>
      </div>
      <div class="date-box">
        <div>Stan na dzień</div>
        <strong>{_esc(date_str)}</strong>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Wartość brutto</div>
        <div class="kpi-value">{_fmt_pln(total_gross, privacy_mode)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Wartość netto (na rękę)</div>
        <div class="kpi-value">{_fmt_pln(total_net, privacy_mode)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Wpłacony kapitał</div>
        <div class="kpi-value">{_fmt_pln(total_cost, privacy_mode)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Zysk / Strata</div>
        <div class="kpi-value {profit_cls}">{total_pct:+.2f}%</div>
        <div class="kpi-delta {profit_cls}">{_fmt_pln(total_profit, privacy_mode, signed=True)}</div>
      </div>
    </div>

    {perf_cards_html}

    <div class="split-grid">
      <section class="card">
        <h2>🛡️ Klasy aktywów</h2>
        {_render_bars_html(cat_bars, privacy_mode)}
      </section>
      <section class="card">
        <h2>💱 Ekspozycja walutowa</h2>
        {_render_bars_html(fx_bars, privacy_mode)}
      </section>
      <section class="card">
        <h2>🌍 Regiony (X-Ray)</h2>
        {_render_bars_html(geo_bars, privacy_mode)}
      </section>
    </div>

    <section class="card">
      <h2>📋 Otwarte pozycje portfela</h2>
      {positions_html}
    </section>

    {bonds_section_html}

    <div class="footer">
      Wygenerowano lokalnie przez Smart Portfolio Studio dnia {_esc(date_str)}.
      Dane geograficzne dla ETF-ów mają charakter przybliżony (look-through).
      Aby zapisać jako PDF, użyj skrótu <strong>Ctrl+P → Zapisz jako PDF</strong>.
    </div>
  </div>
</body>
</html>"""
