import html
import pandas as pd
import plotly.express as px
import streamlit as st

from src.bonds import get_upcoming_bond_events
from src.config import format_asset_name
from src.data import (
    get_macro_assumptions,
    get_market_indices_snapshot,
    get_valued_portfolio,
    render_sidebar_profile,
)
from src.database import PortfolioDB
from src.ui import (
    ASSET_COLOR_MAP,
    apply_app_theme,
    apply_column_style,
    compute_goal_progress,
    is_privacy_mode,
    mask_value,
    render_page_header,
    style_plotly_chart,
    style_tx_type,
)

st.set_page_config(page_title="Smart Portfolio Studio", layout="wide", page_icon="📈")
apply_app_theme()

render_page_header(
    "Smart Portfolio Studio",
    "Centrum dowodzenia Twoimi finansami — rynek, portfel i obligacje w jednym miejscu",
    badge="DASHBOARD",
)
render_sidebar_profile()

# --- POBIERANIE DANYCH (poza elementami UI!) ---
indices = get_market_indices_snapshot()
valued_df = None
valued_err = None
with st.spinner("Ładuję podsumowanie portfela..."):
    try:
        valued_df = get_valued_portfolio()
    except Exception as exc:
        valued_err = str(exc)

db = PortfolioDB()
active_bonds = db.get_bonds(include_inactive=False)
f_cpi, f_nbp = get_macro_assumptions()
events_df = get_upcoming_bond_events(
    active_bonds,
    horizon_days=365,
    forecast_cpi=f_cpi,
    forecast_nbp=f_nbp,
)

# --- 1. PULS RYNKU ---
st.markdown("#### 🌍 Puls Rynku (Na żywo)")

for row_start in range(0, len(indices), 3):
    row_items = indices[row_start : row_start + 3]
    cols = st.columns(3)
    for item, col in zip(row_items, cols):
        with col:
            with st.container(border=True):
                is_fx = str(item.get("ticker", "")).endswith("=X")
                val_str = f"{item['price']:.4f} zł" if is_fx else f"{item['price']:,.2f}"
                st.metric(
                    label=item["name"],
                    value=val_str,
                    delta=f"{item['change']:+.2f}%",
                )

# --- 2. PODSUMOWANIE PORTFELA ---
st.markdown("---")
st.markdown("#### 💼 Przegląd Twojego Portfela")

if valued_err:
    st.error(f"Nie udało się załadować portfela: {valued_err}")
elif valued_df is None or valued_df.empty:
    with st.container(border=True):
        st.markdown("#### 👋 Pierwsze kroki — skonfiguruj swój portfel")
        st.caption(
            "Wszystkie bazy danych (`portfolio.db` i `watchlist.db`) zostały już automatycznie utworzone lokalnie. "
            "Ustaw swoje imię i cel majątkowy, a następnie zaimportuj plik z XTB lub dodaj pierwszą pozycję ręcznie."
        )
        cur_onboard_name = db.get_setting("user_name", "Inwestor") or "Inwestor"
        cur_onboard_goal_raw = db.get_setting("portfolio_goal_pln", "100000")
        try:
            cur_onboard_goal = float(str(cur_onboard_goal_raw).replace(",", ".").strip())
        except (ValueError, TypeError):
            cur_onboard_goal = 100000.0

        with st.form("onboarding_quick_setup"):
            oc1, oc2, oc3 = st.columns([1.2, 1.2, 0.8])
            with oc1:
                ob_name = st.text_input("Twoje imię / pseudonim:", value=cur_onboard_name)
            with oc2:
                ob_goal = st.number_input(
                    "Cel majątkowy (PLN, 0 = ukryj pasek):",
                    min_value=0.0,
                    value=max(0.0, cur_onboard_goal),
                    step=5000.0,
                    format="%.0f",
                )
            with oc3:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                ob_save = st.form_submit_button("💾 Zapisz", type="primary", use_container_width=True)
            if ob_save:
                db.set_setting("user_name", ob_name.strip() or "Inwestor")
                db.set_setting("portfolio_goal_pln", f"{float(ob_goal):.2f}")
                st.toast("Zapisano ustawienia startowe!", icon="✅")
                st.rerun()

        st.markdown("---")
        sc_xtb, sc_man = st.columns(2)
        with sc_xtb:
            with st.container(border=True):
                st.markdown("##### 📥 Masz konto w XTB?")
                st.caption(
                    "Wyeksportuj historię rachunku jako `.xlsx` (xStation → Historia → Eksport), "
                    "a następnie w panelu bocznym strony *Portfel* wybierz **Import z XTB**."
                )
                st.page_link("pages/2_Portfel.py", label="🚀 Przejdź do Portfela (Import XTB)", use_container_width=True)
        with sc_man:
            with st.container(border=True):
                st.markdown("##### 🏦 Dodaj pozycje ręcznie")
                st.caption(
                    "Wpisz akcje, ETF-y, krypto, złoto (w gramach, także darowizny z kosztem 0 zł) "
                    "lub polskie obligacje skarbowe (`OTS/ROR/DOR/TOS/COI/EDO`)."
                )
                st.page_link("pages/2_Portfel.py", label="➕ Dodaj pierwszą pozycję", use_container_width=True)
else:
    total_gross = float(valued_df["Wartość (PLN)"].sum())
    total_net = float(valued_df["Wartość netto (PLN)"].sum())
    total_cost = float(valued_df["Koszt (PLN)"].sum())
    total_profit = total_gross - total_cost
    total_pct = (total_profit / total_cost * 100.0) if total_cost > 0 else 0.0
    unique_assets = int(valued_df["ticker"].nunique())
    unique_cats = int(valued_df["Kategoria"].nunique())

    priv = is_privacy_mode()
    if priv:
        st.info("🙈 Tryb prywatności aktywny — kwoty w PLN są ukryte (procenty i wagi pozostają widoczne).")

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        with st.container(border=True):
            st.metric(
                "Wartość portfela (brutto)",
                mask_value(f"{total_gross:,.0f} zł", priv),
                delta=f"{total_pct:+.2f}%" if priv else f"{total_profit:+,.0f} zł ({total_pct:+.2f}%)",
            )
    with k2:
        with st.container(border=True):
            st.metric(
                "Wartość netto (z obligacjami na rękę)",
                mask_value(f"{total_net:,.0f} zł", priv),
                help="Dla obligacji uwzględnia opłatę za wcześniejszy wykup i 19% podatku Belki.",
            )
    with k3:
        with st.container(border=True):
            st.metric(
                "Struktura aktywów",
                f"{unique_assets} pozycji",
                delta=f"{unique_cats} klasy aktywów",
                delta_color="off",
            )
    with k4:
        with st.container(border=True):
            if not events_df.empty:
                nxt = events_df.iloc[0]
                st.metric(
                    "Najbliższe zdarzenie obligacyjne",
                    nxt["Data"].strftime("%d.%m.%Y"),
                    delta=f"Za {int(nxt['Za ile dni'])} dni · {nxt['Seria']}",
                    delta_color="off",
                )
            else:
                st.metric(
                    "Najbliższe zdarzenie obligacyjne",
                    "Brak",
                    delta="W najbliższych 12 mies.",
                    delta_color="off",
                )

    # --- 2B. PASEK CELU FINANSOWEGO ---
    goal_name = db.get_setting("portfolio_goal_name", "Cel majątkowy") or "Cel majątkowy"
    goal_target_raw = db.get_setting("portfolio_goal_pln", "100000")
    try:
        goal_target = float(str(goal_target_raw).replace(",", ".").strip())
    except (ValueError, TypeError):
        goal_target = 0.0

    if goal_target > 0:
        gp = compute_goal_progress(total_gross, goal_target)
        safe_goal_name = html.escape(str(goal_name))
        if priv:
            stats_txt = f"•••• zł / •••• zł &nbsp;·&nbsp; <strong>{gp['pct']:.1f}%</strong>"
            status_txt = "Kwota ukryta (tryb prywatności)"
        else:
            stats_txt = f"{total_gross:,.0f} zł / {goal_target:,.0f} zł &nbsp;·&nbsp; <strong>{gp['pct']:.1f}%</strong>"
            if gp["reached"]:
                status_txt = f"🎉 Cel osiągnięty! Nadwyżka: <strong>+{gp['excess_pln']:,.0f} zł</strong>"
            else:
                status_txt = f"Brakuje: <strong>{gp['remaining_pln']:,.0f} zł</strong>"
        with st.container(border=True):
            st.markdown(
                f"""
                <div class="sps-goal-header">
                    <p class="sps-goal-title">🎯 {safe_goal_name}</p>
                    <div class="sps-goal-stats">
                        {stats_txt}
                    </div>
                </div>
                <div class="sps-goal-track">
                    <div class="sps-goal-fill" style="width: {gp['clamped_pct']:.2f}%;"></div>
                </div>
                <div class="sps-goal-foot">
                    <span>{status_txt}</span>
                    <span>Edycja celu: <em>Portfel → Koszyki i Ustawienia</em></span>
                </div>
                """,
                unsafe_allow_html=True,
            )

    # --- 3. WYKRES ALOKACJI + KALENDARZ + OSTATNIE OPERACJE ---
    col_chart, col_side = st.columns([1, 1.3])

    with col_chart:
        with st.container(border=True):
            st.markdown("##### 🛡️ Alokacja wg Klas Aktywów")
            cat_df = valued_df.groupby("Kategoria")["Wartość (PLN)"].sum().reset_index()
            fig_alloc = px.pie(
                cat_df,
                values="Wartość (PLN)",
                names="Kategoria",
                hole=0.58,
                color="Kategoria",
                color_discrete_map=ASSET_COLOR_MAP,
            )
            donut_center_html = (
                "<b>Ukryte</b><br><span style='font-size:11px;color:#94A3B8'>Prywatność</span>"
                if priv
                else f"<b>{total_gross:,.0f} zł</b><br><span style='font-size:11px;color:#94A3B8'>Brutto</span>"
            )
            fig_alloc.update_layout(
                margin=dict(l=10, r=10, t=10, b=10),
                legend=dict(orientation="h", yanchor="top", y=-0.06, xanchor="center", x=0.5),
                annotations=[
                    dict(
                        text=donut_center_html,
                        x=0.5,
                        y=0.5,
                        font=dict(size=15, color="#F8FAFC"),
                        showarrow=False,
                    )
                ],
            )
            style_plotly_chart(fig_alloc, height=320, is_pie=True)
            st.plotly_chart(
                fig_alloc,
                use_container_width=True,
                theme=None,
                key="dashboard_alloc_pie",
            )

    with col_side:
        with st.container(border=True):
            st.markdown("##### 📅 Najbliższe zdarzenia obligacyjne")
            if events_df.empty:
                st.caption("Brak nadchodzących wypłat odsetek ani wykupów w najbliższych 12 miesiącach.")
            else:
                top_ev = events_df.head(5)[["Data", "Za ile dni", "Seria", "Zdarzenie", "Kwota netto (PLN)"]].copy()
                top_ev["Data"] = top_ev["Data"].apply(lambda d: d.strftime("%d.%m.%Y"))
                if priv:
                    top_ev["Kwota netto (PLN)"] = "••••"
                    st.dataframe(top_ev, use_container_width=True, hide_index=True)
                else:
                    st.dataframe(
                        top_ev.style.format({"Kwota netto (PLN)": "{:,.2f} zł"}),
                        use_container_width=True,
                        hide_index=True,
                    )

        with st.container(border=True):
            st.markdown("##### 📜 Ostatnie 5 operacji")
            raw_m = db.get_portfolio(include_matured=True)
            all_b = db.get_bonds(include_inactive=True)
            rec_frames = []
            if not raw_m.empty:
                rm = pd.DataFrame(
                    {
                        "_dt": pd.to_datetime(raw_m["timestamp"], errors="coerce"),
                        "Typ": raw_m["tx_type"].fillna("BUY").astype(str).str.upper(),
                        "Aktywo": raw_m["ticker"].apply(format_asset_name),
                        "Ilość": raw_m["quantity"].astype(float),
                    }
                )
                rec_frames.append(rm)
            if not all_b.empty:
                rb = pd.DataFrame(
                    {
                        "_dt": pd.to_datetime(all_b["purchase_date"], errors="coerce"),
                        "Typ": "OBLIGACJE",
                        "Aktywo": all_b.apply(lambda r: f"{r['series']} ({r['bond_type']})", axis=1),
                        "Ilość": all_b["units"].astype(float),
                    }
                )
                rec_frames.append(rb)
            if rec_frames:
                rec_df = (
                    pd.concat(rec_frames, ignore_index=True)
                    .sort_values("_dt", ascending=False, na_position="last")
                    .head(5)
                )
                rec_df["Data"] = rec_df["_dt"].dt.strftime("%d.%m.%Y").fillna("---")
                rec_styled = apply_column_style(
                    rec_df[["Data", "Typ", "Aktywo", "Ilość"]].style,
                    style_tx_type,
                    subset=["Typ"],
                ).format({"Ilość": "{:,.4f}"})
                st.dataframe(
                    rec_styled,
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption("Brak zapisanych operacji.")

# --- 4. SZYBKI DOSTĘP DO MODUŁÓW I CYTAT ---
st.markdown("---")
st.markdown("#### 🧭 Szybki dostęp do modułów")

nav_r1_c1, nav_r1_c2, nav_r1_c3 = st.columns(3)
with nav_r1_c1:
    with st.container(border=True):
        st.page_link("pages/1_Analiza.py", label="📊 Analiza Akcji i ETF", use_container_width=True)
        st.markdown(
            '<p class="sps-nav-desc">Świece, RSI Wildera, MACD, EMA, sygnały techniczne, fundamenty i porównanie Lump Sum vs DCA.</p>',
            unsafe_allow_html=True,
        )
with nav_r1_c2:
    with st.container(border=True):
        st.page_link("pages/2_Portfel.py", label="💼 Portfel i Obligacje", use_container_width=True)
        st.markdown(
            '<p class="sps-nav-desc">Akcje, ETF-y, krypto, złoto, krzywa kapitału XIRR/TWR/PME oraz pełny moduł obligacji skarbowych.</p>',
            unsafe_allow_html=True,
        )
with nav_r1_c3:
    with st.container(border=True):
        st.page_link("pages/3_Prognozy.py", label="🔮 Prognozy i Symulacje", use_container_width=True)
        st.markdown(
            '<p class="sps-nav-desc">Kalkulator Rentier z inflacją i podatkiem Belki oraz symulator scenariuszy Monte Carlo.</p>',
            unsafe_allow_html=True,
        )

nav_r2_c1, nav_r2_c2, nav_r2_c3 = st.columns([1, 1, 1])
with nav_r2_c1:
    with st.container(border=True):
        st.page_link("pages/4_Narzedzia.py", label="🛠️ Narzędzia Portfelowe", use_container_width=True)
        st.markdown(
            '<p class="sps-nav-desc">Mapa korelacji, optymalizator Markowitza z limitem wagi i kalkulator rebalancingu DCA.</p>',
            unsafe_allow_html=True,
        )
with nav_r2_c2:
    with st.container(border=True):
        st.page_link("pages/5_Historia.py", label="📜 Historia i PIT-38", use_container_width=True)
        st.markdown(
            '<p class="sps-nav-desc">Dziennik operacji, kalendarz dywidend oraz rozliczenie podatku Belki (PIT-38 / FIFO / NBP D-1).</p>',
            unsafe_allow_html=True,
        )
with nav_r2_c3:
    with st.container(border=True):
        st.markdown(
            """
            <div class="sps-quote-box">
                <p class="sps-quote-text">„Rynek to mechanizm przenoszenia pieniędzy od niecierpliwych do cierpliwych.”</p>
                <p class="sps-quote-author">— Warren Buffett</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
