from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.bonds import evaluate_bond
from src.config import format_asset_name
from src.data import (
    get_exchange_rate,
    get_macro_assumptions,
    get_nbp_rate_d_minus_1,
    get_portfolio_dividends_calendar,
    get_ticker_currency,
    get_valued_portfolio,
    render_sidebar_profile,
)
from src.database import PortfolioDB
from src.taxes import (
    calculate_fifo_lots_and_realized,
    summarize_pit38_by_year,
)
from src.ui import (
    apply_app_theme,
    apply_column_style,
    is_privacy_mode,
    mask_value,
    render_page_header,
    style_plotly_chart,
    style_signed_pnl,
    style_tx_type,
)

st.set_page_config(page_title="Operacje, Dywidendy i Podatki", layout="wide", page_icon="📜")
apply_app_theme()
render_page_header(
    "Operacje, Dywidendy i Podatki (PIT-38)",
    "Pełny dziennik transakcji, kalendarz dywidend oraz automatyczne rozliczenie FIFO z kursami NBP D-1",
    badge="HISTORIA I PODATKI",
)
render_sidebar_profile()

db = PortfolioDB()
raw_market = db.get_portfolio(include_matured=True)
bonds_df = db.get_bonds(include_inactive=True)

if raw_market.empty and bonds_df.empty:
    st.info("Brak transakcji w bazie.")
    st.stop()


def enrich_market_transactions(df_in: pd.DataFrame, use_nbp: bool = False) -> pd.DataFrame:
    """Uzupełnia waluty, kursy FX (opcjonalnie NBP D-1) oraz wartości w PLN dla transakcji."""
    if df_in.empty:
        return df_in.copy()

    out = df_in.copy()
    out["timestamp"] = pd.to_datetime(out["timestamp"], errors="coerce")
    currencies = []
    fx_rates = []
    fx_sources = []

    for _, row in out.iterrows():
        t = str(row["ticker"])
        price = float(row["avg_price"])
        ts = row["timestamp"]
        purchase_date = ts.date() if pd.notna(ts) else None
        stored_curr = row.get("currency")
        stored_fx = row.get("fx_rate")

        if t.startswith("#OBLIGACJE"):
            curr = "PLN"
        elif pd.notna(stored_curr) and str(stored_curr).strip():
            curr = str(stored_curr).strip().upper()
        elif t == "GC=F" and price > 6000:
            curr = "PLN"
        else:
            curr, _ = get_ticker_currency(t)

        src = "PLN"
        if curr == "PLN":
            fx = 1.0
        elif use_nbp and purchase_date is not None:
            nbp_rate, nbp_date = get_nbp_rate_d_minus_1(curr, purchase_date)
            if nbp_rate is not None:
                fx = nbp_rate
                src = f"NBP ({nbp_date})"
            elif pd.notna(stored_fx) and float(stored_fx) > 0:
                fx = float(stored_fx)
                src = "Zapisany (brak NBP)"
            else:
                fx = get_exchange_rate(curr, "PLN", purchase_date)
                src = "Yahoo FX (fallback)"
        elif pd.notna(stored_fx) and float(stored_fx) > 0:
            fx = float(stored_fx)
            src = "Zapisany"
        else:
            fx = get_exchange_rate(curr, "PLN", purchase_date)
            src = "Yahoo FX"

        currencies.append(curr)
        fx_rates.append(fx)
        fx_sources.append(src)

    out["currency"] = currencies
    out["fx_to_pln"] = fx_rates
    out["fx_source"] = fx_sources
    out["tx_type"] = out["tx_type"].fillna("BUY").astype(str).str.upper().str.strip()
    out["account"] = out["account"].fillna("XTB").astype(str).str.strip()
    out["fee"] = pd.to_numeric(out["fee"], errors="coerce").fillna(0.0)
    out["tax_withheld"] = pd.to_numeric(out["tax_withheld"], errors="coerce").fillna(0.0)
    out["Nazwa"] = out["ticker"].apply(lambda t: format_asset_name(t, with_emoji=True))
    out["Wartość (PLN)"] = out["quantity"].astype(float) * out["avg_price"].astype(float) * out["fx_to_pln"]
    return out


# Podstawowe wyliczenia (bez NBP API dla szybkiego ładowania pierwszych 2 zakładek)
enriched_market = enrich_market_transactions(raw_market, use_nbp=False)
fifo_res = calculate_fifo_lots_and_realized(enriched_market)
sales_df = fifo_res["realized_sales"]
divs_df = fifo_res["dividends"]

# Ujednolicony dziennik operacji
journal_frames = []
if not enriched_market.empty:
    jm = enriched_market[
        ["timestamp", "tx_type", "account", "Nazwa", "quantity", "avg_price", "currency", "fee", "Wartość (PLN)"]
    ].copy()
    jm.columns = ["timestamp", "Typ", "Konto", "Aktywo", "Ilość", "Cena / Kwota", "Waluta", "Prowizja", "Wartość (PLN)"]
    journal_frames.append(jm)

if not bonds_df.empty:
    jb = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(bonds_df["purchase_date"], errors="coerce"),
            "Typ": "OBLIGACJE",
            "Konto": "Obligacje",
            "Aktywo": bonds_df.apply(lambda r: f"🏦 Obligacje {r['series']} ({r['bond_type']})", axis=1),
            "Ilość": bonds_df["units"].astype(float),
            "Cena / Kwota": 100.0,
            "Waluta": "PLN",
            "Prowizja": 0.0,
            "Wartość (PLN)": bonds_df["units"].astype(float) * 100.0,
        }
    )
    journal_frames.append(jb)

journal_df = pd.concat(journal_frames, ignore_index=True)

tab_journal, tab_dividends, tab_pit = st.tabs(
    ["📜 Dziennik Operacji", "💵 Dywidendy i Kalendarz", "🧾 Podatek Belki (PIT-38 / FIFO)"]
)

# ==========================================
# ZAKŁADKA 1: DZIENNIK OPERACJI
# ==========================================
with tab_journal:
    priv_hist = is_privacy_mode()
    if priv_hist:
        st.info("🙈 Tryb prywatności aktywny — główne kwoty w PLN są ukryte.")
    st.markdown("### 📊 Podsumowanie Operacji")
    total_buys_pln = float(
        journal_df.loc[journal_df["Typ"].isin(["BUY", "OBLIGACJE"]), "Wartość (PLN)"].sum()
    )
    total_sells_pln = float(
        journal_df.loc[journal_df["Typ"] == "SELL", "Wartość (PLN)"].sum()
    )
    total_divs_net_pln = float(divs_df["net_pln"].sum()) if not divs_df.empty else 0.0

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        with st.container(border=True):
            st.metric("Liczba operacji", len(journal_df))
    with k2:
        with st.container(border=True):
            st.metric("Łączne zakupy", mask_value(f"{total_buys_pln:,.0f} PLN", priv_hist, "•••• PLN"))
    with k3:
        with st.container(border=True):
            st.metric("Wpływy ze sprzedaży", mask_value(f"{total_sells_pln:,.0f} PLN", priv_hist, "•••• PLN"))
    with k4:
        with st.container(border=True):
            st.metric("Dywidendy netto", mask_value(f"{total_divs_net_pln:,.2f} PLN", priv_hist, "•••• PLN"))

    buys_only = journal_df[journal_df["Typ"].isin(["BUY", "OBLIGACJE"])].copy()
    if not buys_only.empty:
        st.markdown("---")
        st.subheader("📈 Historia Wpłat (Zakupy) w Czasie")
        with st.container(border=True):
            df_sorted = buys_only.dropna(subset=["timestamp"]).sort_values("timestamp").copy()
            df_sorted["Skumulowane wpłaty (PLN)"] = df_sorted["Wartość (PLN)"].cumsum()
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=df_sorted["timestamp"],
                    y=df_sorted["Skumulowane wpłaty (PLN)"],
                    mode="lines+markers",
                    name="Skumulowane wpłaty",
                    fill="tozeroy",
                    fillcolor="rgba(16, 185, 129, 0.14)",
                    line=dict(color="#10B981", width=2.8),
                    marker=dict(size=6, color="#10B981", line=dict(color="#0B0F17", width=1)),
                    hovertemplate="%{x|%d.%m.%Y}<br>Łącznie: %{y:,.0f} PLN<extra></extra>",
                )
            )
            fig.update_layout(
                margin=dict(l=20, r=20, t=20, b=20),
                yaxis_title="PLN",
                xaxis_title="",
            )
            style_plotly_chart(fig, height=330, hovermode="x unified")
            st.plotly_chart(fig, use_container_width=True, theme=None, key="journal_cum_buys")

        st.markdown("---")
        st.subheader("🏦 Ile Zainwestowałeś w Każde Aktywo")
        with st.container(border=True):
            df_per_asset = (
                buys_only.groupby("Aktywo")["Wartość (PLN)"]
                .sum()
                .sort_values(ascending=True)
                .reset_index()
            )
            fig2 = go.Figure(
                go.Bar(
                    x=df_per_asset["Wartość (PLN)"],
                    y=df_per_asset["Aktywo"],
                    orientation="h",
                    marker=dict(color="#3B82F6", line=dict(color="rgba(59, 130, 246, 0.3)", width=1)),
                    text=df_per_asset["Wartość (PLN)"].apply(lambda x: f"{x:,.0f} PLN"),
                    textposition="outside",
                    textfont=dict(color="#E2E8F0"),
                )
            )
            fig2.update_layout(
                margin=dict(l=20, r=100, t=20, b=20),
                xaxis_title="Wpłacona kwota (PLN)",
                yaxis_title="",
            )
            style_plotly_chart(fig2, height=400)
            st.plotly_chart(fig2, use_container_width=True, theme=None, key="journal_per_asset")

    st.markdown("---")
    st.subheader("📋 Wszystkie Operacje")
    with st.container(border=True):
        f1, f2, f3, f4 = st.columns(4)
        with f1:
            types_opts = ["Wszystkie"] + sorted(journal_df["Typ"].unique().tolist())
            filtr_typ = st.selectbox("Typ operacji:", types_opts, key="j_typ")
        with f2:
            acc_opts = ["Wszystkie"] + sorted(journal_df["Konto"].unique().tolist())
            filtr_konto = st.selectbox("Konto:", acc_opts, key="j_acc")
        with f3:
            asset_opts = ["Wszystkie"] + sorted(journal_df["Aktywo"].unique().tolist())
            filtr_aktywo = st.selectbox("Aktywo:", asset_opts, key="j_asset")
        with f4:
            min_date = journal_df["timestamp"].dropna().min()
            default_from = min_date.date() if pd.notna(min_date) else pd.Timestamp.now().date()
            filtr_od = st.date_input("Od daty:", default_from, key="j_from")

        df_filtered = journal_df.copy()
        if filtr_typ != "Wszystkie":
            df_filtered = df_filtered[df_filtered["Typ"] == filtr_typ]
        if filtr_konto != "Wszystkie":
            df_filtered = df_filtered[df_filtered["Konto"] == filtr_konto]
        if filtr_aktywo != "Wszystkie":
            df_filtered = df_filtered[df_filtered["Aktywo"] == filtr_aktywo]
        df_filtered = df_filtered[
            df_filtered["timestamp"].isna() | (df_filtered["timestamp"].dt.date >= filtr_od)
        ]

        # Sortowanie po prawdziwej dacie (przed zamianą na tekst!)
        df_filtered = df_filtered.sort_values("timestamp", ascending=False, na_position="last")
        display = df_filtered.copy()
        display["Data"] = display["timestamp"].dt.strftime("%d.%m.%Y %H:%M").fillna("---")
        display = display[
            ["Data", "Typ", "Konto", "Aktywo", "Ilość", "Cena / Kwota", "Waluta", "Prowizja", "Wartość (PLN)"]
        ]

        journal_styled = apply_column_style(
            display.style,
            style_tx_type,
            subset=["Typ"],
        ).format(
            {
                "Ilość": "{:.6f}",
                "Cena / Kwota": "{:,.4f}",
                "Prowizja": "{:,.2f}",
                "Wartość (PLN)": "{:,.2f} zł",
            }
        )
        st.dataframe(
            journal_styled,
            use_container_width=True,
            hide_index=True,
        )

# ==========================================
# ZAKŁADKA 2: DYWIDENDY I KALENDARZ
# ==========================================
with tab_dividends:
    st.markdown("### 💵 Zarejestrowane Dywidendy i Przychody Pasywne")

    bonds_paid_net = 0.0
    if not bonds_df.empty:
        f_cpi, f_nbp = get_macro_assumptions()
        for _, b_row in bonds_df.iterrows():
            ev = evaluate_bond(b_row.to_dict(), forecast_cpi=f_cpi, forecast_nbp=f_nbp)
            bonds_paid_net += ev["paid_interest_net"]

    d_gross = float(divs_df["gross_pln"].sum()) if not divs_df.empty else 0.0
    d_wht = float(divs_df["wht_pln"].sum()) if not divs_df.empty else 0.0
    d_tax_pl = float(divs_df["tax_due_pl_pln"].sum()) if not divs_df.empty else 0.0
    d_net = float(divs_df["net_pln"].sum()) if not divs_df.empty else 0.0

    dk1, dk2, dk3, dk4 = st.columns(4)
    with dk1:
        with st.container(border=True):
            st.metric("Dywidendy brutto", mask_value(f"{d_gross:,.2f} zł", priv_hist))
    with dk2:
        with st.container(border=True):
            st.metric("Podatek u źródła (WHT)", mask_value(f"{d_wht:,.2f} zł", priv_hist))
    with dk3:
        with st.container(border=True):
            st.metric("Dopłata Belki PL", mask_value(f"{d_tax_pl:,.2f} zł", priv_hist))
    with dk4:
        with st.container(border=True):
            st.metric(
                "Pasywny dochód netto",
                mask_value(f"{d_net + bonds_paid_net:,.2f} zł", priv_hist),
                help=f"Dywidendy netto: {d_net:,.2f} zł + wypłacone odsetki z obligacji netto: {bonds_paid_net:,.2f} zł" if not priv_hist else None,
            )

    if divs_df.empty:
        st.info("Nie zarejestrowałeś jeszcze żadnych dywidend. Dodasz je w `💼 Portfel` → **💰 Dywidenda**.")
    else:
        with st.container(border=True):
            st.markdown("##### 📊 Dywidendy netto wg miesiąca")
            monthly = divs_df.copy()
            monthly["Miesiąc"] = pd.to_datetime(monthly["pay_date"]).dt.strftime("%Y-%m")
            m_agg = monthly.groupby("Miesiąc")["net_pln"].sum().reset_index()
            fig_div = go.Figure(
                go.Bar(
                    x=m_agg["Miesiąc"],
                    y=m_agg["net_pln"],
                    marker=dict(color="#10B981", line=dict(color="rgba(16, 185, 129, 0.3)", width=1)),
                    text=m_agg["net_pln"].apply(lambda x: f"{x:,.2f} zł"),
                    textposition="outside",
                    textfont=dict(color="#E2E8F0"),
                )
            )
            fig_div.update_layout(margin=dict(l=20, r=20, t=24, b=20), yaxis_title="PLN")
            style_plotly_chart(fig_div, height=310)
            st.plotly_chart(fig_div, use_container_width=True, theme=None, key="div_monthly_chart")

        div_disp = divs_df[
            ["pay_date", "ticker", "account", "gross_native", "currency", "gross_pln", "wht_pln", "tax_due_pl_pln", "net_pln"]
        ].copy()
        div_disp = div_disp.sort_values("pay_date", ascending=False)
        div_disp["pay_date"] = pd.to_datetime(div_disp["pay_date"]).dt.strftime("%d.%m.%Y")
        div_disp.columns = [
            "Data wypłaty",
            "Ticker",
            "Konto",
            "Brutto (waluta)",
            "Waluta",
            "Brutto (PLN)",
            "WHT (PLN)",
            "Dopłata PL (PLN)",
            "Netto (PLN)",
        ]
        st.dataframe(
            div_disp.style.format(
                {
                    "Brutto (waluta)": "{:,.2f}",
                    "Brutto (PLN)": "{:,.2f} zł",
                    "WHT (PLN)": "{:,.2f} zł",
                    "Dopłata PL (PLN)": "{:,.2f} zł",
                    "Netto (PLN)": "{:,.2f} zł",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    st.markdown("---")
    st.subheader("📅 Kalendarz i Szacunek Dywidend z Twojego Portfela (Yahoo Finance)")
    valued_df = get_valued_portfolio()
    market_open = valued_df[(valued_df["source"] == "portfolio") & (valued_df["quantity"] > 0)]
    if market_open.empty:
        st.info("Brak otwartych pozycji akcyjnych / ETF w portfelu.")
    else:
        holdings_tuple = tuple(
            sorted(
                (str(t), float(g))
                for t, g in market_open.groupby("ticker")["quantity"].sum().items()
                if not str(t).startswith("#")
            )
        )
        cal_df = None
        cal_err = None
        with st.spinner("Sprawdzam harmonogram dywidend w Yahoo Finance..."):
            try:
                cal_df = get_portfolio_dividends_calendar(holdings_tuple)
            except Exception as exc:
                cal_err = str(exc)

        if cal_err:
            st.error(f"Błąd pobierania danych dywidendowych: {cal_err}")
        elif cal_df is None or cal_df.empty:
            st.info("Posiadane aktywa nie mają danych o wypłatach dywidend w Yahoo Finance (np. ETF-y akumulujące).")
        else:
            est_total = float(cal_df["Szac. roczny przychód brutto (PLN)"].sum())
            st.metric("Szacowany roczny przychód z dywidend (brutto)", f"{est_total:,.2f} zł")
            st.dataframe(
                cal_df.style.format(
                    {
                        "Ilość": "{:,.4f}",
                        "Ostatnia dywidenda / szt.": "{:,.4f}",
                        "Roczna dywidenda / szt.": "{:,.4f}",
                        "Szac. roczny przychód brutto (PLN)": "{:,.2f} zł",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )

# ==========================================
# ZAKŁADKA 3: PODATEK BELKI (PIT-38 / FIFO)
# ==========================================
with tab_pit:
    st.markdown("### 🧾 Szacunkowe Rozliczenie Podatku Belki (PIT-38 / FIFO)")

    years_set = {datetime.now().year}
    if not sales_df.empty:
        years_set.update(int(y) for y in sales_df["tax_year"].dropna().unique())
    if not divs_df.empty:
        years_set.update(int(y) for y in divs_df["tax_year"].dropna().unique())
    available_years = sorted(years_set, reverse=True)

    p_ctrl1, p_ctrl2 = st.columns([1, 2])
    with p_ctrl1:
        selected_year = st.selectbox("Rok podatkowy:", options=available_years, index=0, key="pit_year")
    with p_ctrl2:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        use_nbp_pit = st.checkbox(
            "Przelicz transakcje walutowe po oficjalnych kursach NBP (Tabela A, dzień roboczy D-1)",
            value=False,
            key="pit_use_nbp",
        )

    pit_sales_src = sales_df
    pit_divs_src = divs_df
    if use_nbp_pit and not raw_market.empty:
        nbp_err = None
        nbp_res = None
        with st.spinner("Pobieram oficjalne kursy NBP (D-1) z api.nbp.pl..."):
            try:
                nbp_enriched = enrich_market_transactions(raw_market, use_nbp=True)
                nbp_res = calculate_fifo_lots_and_realized(nbp_enriched)
            except Exception as exc:
                nbp_err = str(exc)
        if nbp_err:
            st.warning(f"Nie udało się pobrać części kursów NBP: {nbp_err}")
        elif nbp_res is not None:
            pit_sales_src = nbp_res["realized_sales"]
            pit_divs_src = nbp_res["dividends"]

    pit = summarize_pit38_by_year(pit_sales_src, pit_divs_src, selected_year)

    t1, t2, t3, t4 = st.columns(4)
    with t1:
        with st.container(border=True):
            st.metric("Przychód ze sprzedaży", mask_value(f"{pit['sales_revenue_pln']:,.2f} zł", priv_hist))
    with t2:
        with st.container(border=True):
            st.metric("Koszty (FIFO + prowizje)", mask_value(f"{pit['sales_cost_pln']:,.2f} zł", priv_hist))
    with t3:
        with st.container(border=True):
            st.metric("Dochód / Strata ze sprzedaży", mask_value(f"{pit['sales_profit_pln']:+,.2f} zł", priv_hist))
    with t4:
        with st.container(border=True):
            st.metric(
                "Szac. podatek do zapłaty (PL)",
                mask_value(f"{pit['total_tax_due_pl_pln']:,.2f} zł", priv_hist),
                help=(
                    f"Giełda (19%): {pit['capital_gains_tax_pln']:,.2f} zł + dopłata od dywidend: {pit['dividends_tax_due_pl_pln']:,.2f} zł"
                    if not priv_hist
                    else None
                ),
            )

    if pit["exempt_sales_gain_pln"] != 0 or pit["exempt_dividends_net_pln"] > 0:
        st.info(
            f"🛡️ **Konta zwolnione z podatku (IKE / IKZE) w {selected_year}:** "
            f"wynik ze sprzedaży: **{pit['exempt_sales_gain_pln']:+,.2f} zł**, "
            f"dywidendy: **{pit['exempt_dividends_net_pln']:,.2f} zł** (wyłączone z PIT-38)."
        )

    st.markdown("#### Zrealizowane sprzedaże (opodatkowane, FIFO)")
    taxable_sales = pit["taxable_sales_df"]
    if taxable_sales.empty:
        st.info(f"Brak opodatkowanych sprzedaży w roku {selected_year}.")
    else:
        unmatched_rows = taxable_sales[taxable_sales["unmatched_qty"] > 1e-6]
        if not unmatched_rows.empty:
            st.warning(
                "⚠️ Dla części sprzedaży brakuje wcześniejszych zakupów (BUY) na tym samym koncie — "
                "koszt nabycia dla niedopasowanej ilości został przyjęty jako 0 zł."
            )
        s_disp = taxable_sales[
            ["sell_date", "ticker", "account", "quantity", "sell_price_native", "currency", "fx_rate", "proceeds_pln", "cost_pln", "gain_pln"]
        ].copy()
        s_disp["sell_date"] = pd.to_datetime(s_disp["sell_date"]).dt.strftime("%d.%m.%Y")
        s_disp.columns = [
            "Data sprzedaży",
            "Ticker",
            "Konto",
            "Ilość",
            "Cena",
            "Waluta",
            "Kurs FX",
            "Przychód (PLN)",
            "Koszt FIFO (PLN)",
            "Zysk/Strata (PLN)",
        ]
        sales_styled = apply_column_style(
            s_disp.style,
            style_signed_pnl,
            subset=["Zysk/Strata (PLN)"],
        ).format(
            {
                "Ilość": "{:.6f}",
                "Cena": "{:,.4f}",
                "Kurs FX": "{:.4f}",
                "Przychód (PLN)": "{:,.2f} zł",
                "Koszt FIFO (PLN)": "{:,.2f} zł",
                "Zysk/Strata (PLN)": "{:+,.2f} zł",
            }
        )
        st.dataframe(
            sales_styled,
            use_container_width=True,
            hide_index=True,
        )

        csv_sales = s_disp.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label=f"📥 Pobierz raport PIT-38 sprzedaży ({selected_year}) [.csv]",
            data=csv_sales,
            file_name=f"pit38_sprzedaze_{selected_year}.csv",
            mime="text/csv",
        )

    st.markdown("#### Opodatkowane dywidendy (rozliczenie z PIT-38)")
    taxable_divs = pit["taxable_dividends_df"]
    if taxable_divs.empty:
        st.info(f"Brak opodatkowanych dywidend w roku {selected_year}.")
    else:
        dv_disp = taxable_divs[
            ["pay_date", "ticker", "account", "gross_pln", "wht_pln", "tax_due_pl_pln", "net_pln"]
        ].copy()
        dv_disp["pay_date"] = pd.to_datetime(dv_disp["pay_date"]).dt.strftime("%d.%m.%Y")
        dv_disp.columns = [
            "Data wypłaty",
            "Ticker",
            "Konto",
            "Brutto (PLN)",
            "WHT (PLN)",
            "Dopłata PL (PLN)",
            "Netto (PLN)",
        ]
        st.dataframe(
            dv_disp.style.format(
                {
                    "Brutto (PLN)": "{:,.2f} zł",
                    "WHT (PLN)": "{:,.2f} zł",
                    "Dopłata PL (PLN)": "{:,.2f} zł",
                    "Netto (PLN)": "{:,.2f} zł",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    st.caption(
        "Wyświetlane wartości są szacunkowe (metoda FIFO, kursy D-1 z NBP jeśli zaznaczono) "
        "i nie zastępują oficjalnego formularza PIT-8C ani konsultacji z doradcą podatkowym."
    )
