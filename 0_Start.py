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

st.set_page_config(page_title="Smart Portfolio Studio", layout="wide", page_icon="📈")

st.title("🚀 Smart Portfolio Studio")
render_sidebar_profile()
st.markdown("### Centrum dowodzenia Twoimi finansami")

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
st.markdown("---")
st.markdown("#### 🌍 Puls Rynku (Na żywo)")

cols = st.columns(max(len(indices), 1))
for item, col in zip(indices, cols):
    with col:
        with st.container(border=True):
            st.metric(
                label=item["name"],
                value=f"{item['price']:,.2f}",
                delta=f"{item['change']:+.2f}%",
            )

# --- 2. PODSUMOWANIE PORTFELA ---
st.markdown("---")
st.markdown("#### 💼 Przegląd Twojego Portfela")

if valued_err:
    st.error(f"Nie udało się załadować portfela: {valued_err}")
elif valued_df is None or valued_df.empty:
    st.info(
        "Twój portfel jest jeszcze pusty. Przejdź do modułu **💼 Portfel** w menu po lewej, "
        "aby dodać pierwsze akcje, ETF-y lub obligacje skarbowe."
    )
else:
    total_gross = float(valued_df["Wartość (PLN)"].sum())
    total_net = float(valued_df["Wartość netto (PLN)"].sum())
    total_cost = float(valued_df["Koszt (PLN)"].sum())
    total_profit = total_gross - total_cost
    total_pct = (total_profit / total_cost * 100.0) if total_cost > 0 else 0.0
    unique_assets = int(valued_df["ticker"].nunique())
    unique_cats = int(valued_df["Kategoria"].nunique())

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        with st.container(border=True):
            st.metric(
                "Wartość portfela (brutto)",
                f"{total_gross:,.0f} zł",
                delta=f"{total_profit:+,.0f} zł ({total_pct:+.2f}%)",
            )
    with k2:
        with st.container(border=True):
            st.metric(
                "Wartość netto (z obligacjami na rękę)",
                f"{total_net:,.0f} zł",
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

    # --- 3. WYKRES ALOKACJI + KALENDARZ + OSTATNIE OPERACJE ---
    col_chart, col_side = st.columns([1, 1.3])

    with col_chart:
        with st.container(border=True):
            st.markdown("##### 🛡️ Alokacja wg Klas Aktywów")
            color_map = {
                "📈 Akcje / ETF": "#636EFA",
                "🏦 Obligacje / Bezpieczne": "#00CC96",
                "🥇 Surowce / Złoto": "#FFD700",
                "🪙 Krypto": "#FFA15A",
            }
            cat_df = valued_df.groupby("Kategoria")["Wartość (PLN)"].sum().reset_index()
            fig_alloc = px.pie(
                cat_df,
                values="Wartość (PLN)",
                names="Kategoria",
                hole=0.45,
                color="Kategoria",
                color_discrete_map=color_map,
            )
            fig_alloc.update_layout(
                height=310,
                margin=dict(l=10, r=10, t=10, b=10),
                legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
            )
            st.plotly_chart(fig_alloc, use_container_width=True, key="dashboard_alloc_pie")

    with col_side:
        with st.container(border=True):
            st.markdown("##### 📅 Najbliższe zdarzenia obligacyjne")
            if events_df.empty:
                st.caption("Brak nadchodzących wypłat odsetek ani wykupów w najbliższych 12 miesiącach.")
            else:
                top_ev = events_df.head(5)[["Data", "Za ile dni", "Seria", "Zdarzenie", "Kwota netto (PLN)"]].copy()
                top_ev["Data"] = top_ev["Data"].apply(lambda d: d.strftime("%d.%m.%Y"))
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
                st.dataframe(
                    rec_df[["Data", "Typ", "Aktywo", "Ilość"]].style.format({"Ilość": "{:,.4f}"}),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption("Brak zapisanych operacji.")

# --- 4. NAWIGACJA I CYTAT ---
st.markdown("---")
c1, c2 = st.columns([2, 1])

with c1:
    with st.container(border=True):
        st.info("👈 **Użyj menu po lewej**, aby przejść do szczegółowych modułów.")
        st.markdown("""
        * 📊 **Analiza:** Wykresy świecowe, RSI Wildera, MACD, EMA, panel sygnałów technicznych, fundamenty i *Buy & Hold*.
        * 💼 **Portfel:** Akcje, ETF-y, krypto, złoto, sprzedaże (`SELL`), dywidendy, **prawdziwa krzywa kapitału (XIRR/TWR/PME)** oraz pełny moduł **obligacji skarbowych** (`OTS/ROR/DOR/TOS/COI/EDO`).
        * 🔮 **Prognozy:** Kalkulator *Rentier* (procent składany) i symulator *Monte Carlo*.
        * 🛠️ **Narzędzia:** Mapa korelacji, optymalizator *Markowitza* (z limitem wagi) i **Rebalancing (DCA)**.
        * 📜 **Historia:** Dziennik operacji, kalendarz dywidend oraz kalkulator **podatku Belki (PIT-38 / FIFO / NBP D-1)**.
        * 🤖 **Asystent AI:** Analityk Gemini z aktualnym składem portfela i szczegółami obligacji.
        """)

with c2:
    with st.container(border=True):
        st.success("💡 **Cytat Dnia:**")
        st.markdown("> *„Rynek to mechanizm przenoszenia pieniędzy od niecierpliwych do cierpliwych.”*")
        st.caption("— Warren Buffett")
