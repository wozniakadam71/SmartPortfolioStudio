import streamlit as st
from src.data import get_market_indices_snapshot, render_sidebar_profile

st.set_page_config(page_title="Smart Portfolio Studio", layout="wide", page_icon="📈")

st.title("🚀 Smart Portfolio Studio")
render_sidebar_profile()
st.markdown("### Centrum dowodzenia Twoimi finansami")

# --- SZYBKI PODGLĄD RYNKU ---
st.markdown("---")
st.markdown("#### 🌍 Puls Rynku (Na żywo)")

indices = get_market_indices_snapshot()
cols = st.columns(max(len(indices), 1))

for item, col in zip(indices, cols):
    with col:
        with st.container(border=True):
            st.metric(
                label=item["name"],
                value=f"{item['price']:,.2f}",
                delta=f"{item['change']:+.2f}%",
            )

st.markdown("---")

# --- NAWIGACJA / OPIS ---
c1, c2 = st.columns([2, 1])

with c1:
    with st.container(border=True):
        st.info("👈 **Użyj menu po lewej**, aby nawigować między modułami.")
        st.subheader("🛠️ Dostępne Moduły:")
        st.markdown("""
        * 📊 **Analiza:** Wykresy świecowe, wskaźniki (RSI, MACD, EMA), fundamenty, metryki ryzyka (Sharpe Ratio, Max Drawdown) i symulator „Kup i Trzymaj”.
        * 💼 **Portfel:** Rejestr inwestycji z obsługą walut, obligacji skarbowych, złota, koszyków ETF oraz importu z XTB.
        * 🔮 **Prognozy:** Kalkulator procentu składanego (*Rentier*) oraz symulacje stochastyczne *Monte Carlo*.
        * 🛠️ **Narzędzia:** Mapa korelacji aktywów i optymalizator portfela (*Markowitz Max Sharpe*).
        * 📜 **Historia:** Pełny dziennik wpłat i transakcji (włącznie z archiwalnymi obligacjami).
        * 🤖 **Asystent AI:** Rozmowa z analitykiem Gemini mającym aktualny kontekst Twojego portfela.
        """)

with c2:
    with st.container(border=True):
        st.success("💡 **Cytat Dnia:**")
        st.markdown("> *„Rynek to mechanizm przenoszenia pieniędzy od niecierpliwych do cierpliwych.”*")
        st.caption("— Warren Buffett")