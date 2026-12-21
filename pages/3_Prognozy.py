import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.data import StockData, get_portfolio_snapshot, render_sidebar_profile

st.set_page_config(page_title="Prognozy i Symulacje", layout="wide")
st.title("🔮 Prognozy i Symulacje")
render_sidebar_profile()

# --- TWORZENIE ZAKŁADEK NA STRONIE ---
tab1, tab2 = st.tabs(["💰 Rentier (Procent Składany)", "🎲 Monte Carlo (Scenariusze Rynkowe)"])

# ==========================================
# ZAKŁADKA 1: PROCENT SKŁADANY
# ==========================================
with tab1:
    with st.spinner("Liczenie wartości Twojego obecnego portfela..."):
        start_capital, _ = get_portfolio_snapshot()

    initial_balance_input = float(round(start_capital, 2))

    col_input1, col_input2, col_input3, col_input4 = st.columns(4)
    with col_input1:
        initial_balance = st.number_input(
            "Kapitał startowy (PLN)",
            value=initial_balance_input,
            step=1000.0,
            min_value=0.0,
            format="%.2f",
            key="sim_cap",
        )
    with col_input2:
        monthly_contribution = st.number_input(
            "Miesięczna wpłata (PLN)",
            value=2000.0,
            step=100.0,
            min_value=0.0,
            format="%.2f",
            key="sim_mth",
        )
    with col_input3:
        years = st.number_input(
            "Horyzont czasowy (lata)",
            min_value=1,
            max_value=40,
            value=10,
            key="sim_yrs",
        )
    with col_input4:
        interest_rate = st.number_input(
            "Średni zysk roczny (%)",
            min_value=1.0,
            max_value=25.0,
            value=8.0,
            step=0.5,
            key="sim_int",
        )

    # --- MATEMATYKA ---
    months = int(years) * 12
    monthly_rate = (interest_rate / 100.0) / 12.0
    future_values, invested_cash, dates = [], [], []
    current_val, total_invested = float(initial_balance), float(initial_balance)
    start_date = pd.Timestamp.now()

    for m in range(months + 1):
        future_values.append(current_val)
        invested_cash.append(total_invested)
        dates.append(start_date + pd.DateOffset(months=m))
        current_val = current_val * (1.0 + monthly_rate) + monthly_contribution
        total_invested += monthly_contribution

    # --- KPI W KAFELKACH ---
    final_value = future_values[-1]
    final_invested = invested_cash[-1]
    pure_profit = final_value - final_invested
    multiplier = final_value / final_invested if final_invested > 0 else 0.0

    st.markdown("### 📊 Wyniki Symulacji")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("🏁 Przewidywany Majątek", f"{final_value:,.0f} PLN")
    with c2:
        st.metric("💸 Wpłacisz łącznie", f"{final_invested:,.0f} PLN")
    with c3:
        st.metric("📈 Czysty Zysk", f"{pure_profit:,.0f} PLN", delta="Z rynku")
    with c4:
        st.metric("Mnożnik Kapitału", f"{multiplier:.2f}x")

    # --- WYKRES ---
    with st.container(border=True):
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=future_values,
                mode="lines",
                name="Majątek z Zyskiem",
                fill="tozeroy",
                line=dict(color="#00CC96", width=3),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=invested_cash,
                mode="lines",
                name="Tylko Wpłaty",
                line=dict(color="#EF553B", width=2, dash="dash"),
            )
        )
        fig.update_layout(
            title=f"Prognoza: {years} lat, {interest_rate}% zysku rocznie",
            xaxis_title="Rok",
            yaxis_title="PLN",
            hovermode="x unified",
            margin=dict(l=20, r=20, t=40, b=20),
        )
        st.plotly_chart(fig, use_container_width=True, theme="streamlit", key="plot_compound")

# ==========================================
# ZAKŁADKA 2: MONTE CARLO
# ==========================================
with tab2:
    st.markdown("#### Symulator Prawdopodobieństwa (Monte Carlo)")

    mc_col1, mc_col2, mc_col3 = st.columns(3)
    with mc_col1:
        ticker = st.text_input("Symbol giełdowy (np. AAPL, BTC-USD):", value="BTC-USD").upper().strip()
    with mc_col2:
        days_to_predict = st.number_input("Horyzont czasowy (dni):", min_value=30, max_value=730, value=90)
    with mc_col3:
        num_simulations = st.number_input("Liczba scenariuszy:", min_value=10, max_value=1000, value=200)

    run_mc = st.button("🚀 Uruchom Symulację Monte Carlo", type="primary")

    if run_mc:
        fetcher = StockData()
        hist_data = fetcher.get_data(ticker, period="1y", interval="1d")

        if hist_data.empty or "Close" not in hist_data.columns:
            st.error(f"Nie udało się pobrać danych dla {ticker}.")
        else:
            close = hist_data["Close"].squeeze().dropna()
            if len(close) < 10:
                st.error(f"Za mało danych historycznych dla {ticker} (wymagane min. 10 sesji).")
            else:
                log_returns = np.log(close / close.shift(1)).dropna()
                u = float(log_returns.mean())
                var = float(log_returns.var())
                stdev = float(log_returns.std())
                last_price = float(close.iloc[-1])

                if pd.isna(stdev) or stdev == 0 or last_price <= 0:
                    st.error("Niewystarczająca zmienność danych do uruchomienia symulacji Monte Carlo.")
                else:
                    with st.spinner("Generowanie alternatywnych wszechświatów... 🌌"):
                        drift = u - (0.5 * var)
                        days_int = int(days_to_predict)
                        sims_int = int(num_simulations)

                        daily_volatility = stdev * np.random.normal(size=(days_int, sims_int))
                        daily_returns = np.exp(drift + daily_volatility)

                        price_paths = np.zeros((days_int + 1, sims_int))
                        price_paths[0] = last_price

                        for t in range(1, days_int + 1):
                            price_paths[t] = price_paths[t - 1] * daily_returns[t - 1]

                        simulation_df = pd.DataFrame(price_paths)

                    with st.container(border=True):
                        fig_mc = go.Figure()
                        limit_lines = min(sims_int, 100)

                        for i in range(limit_lines):
                            fig_mc.add_trace(
                                go.Scatter(
                                    y=simulation_df[i],
                                    mode="lines",
                                    line=dict(width=1, color="rgba(100, 100, 255, 0.2)"),
                                    showlegend=False,
                                    hoverinfo="skip",
                                )
                            )

                        mean_path = simulation_df.mean(axis=1)
                        fig_mc.add_trace(
                            go.Scatter(
                                y=mean_path,
                                mode="lines",
                                name="Średnia Oczekiwana",
                                line=dict(width=4, color="#D4AF37"),
                            )
                        )
                        fig_mc.add_annotation(
                            x=0,
                            y=last_price,
                            text=f"Start: {last_price:.2f}",
                            showarrow=True,
                            arrowhead=1,
                        )
                        final_mean = float(mean_path.iloc[-1])
                        fig_mc.add_annotation(
                            x=days_int,
                            y=final_mean,
                            text=f"Średnia: {final_mean:.2f}",
                            showarrow=True,
                            arrowhead=1,
                            ax=20,
                        )

                        fig_mc.update_layout(
                            title=f"Wizualizacja Ścieżek dla {ticker} ({days_int} dni)",
                            xaxis_title="Dni w przyszłość",
                            yaxis_title="Cena Symulowana",
                            margin=dict(l=20, r=20, t=40, b=20),
                        )
                        st.plotly_chart(fig_mc, use_container_width=True, theme="streamlit", key="plot_montecarlo")

                    st.subheader(
                        "📊 Analiza Ryzyka (Wynik za N dni)",
                        help="Model sugeruje, że z 90% prawdopodobieństwem cena znajdzie się w przedziale między scenariuszem pesymistycznym a optymistycznym.",
                    )
                    final_prices = simulation_df.iloc[-1]

                    r1, r2, r3 = st.columns(3)
                    with r1:
                        with st.container(border=True):
                            st.metric(
                                "Pesymistyczny (5%)",
                                f"{np.percentile(final_prices, 5):.2f}",
                                delta_color="inverse",
                            )
                    with r2:
                        with st.container(border=True):
                            st.metric("Średni (Mediana)", f"{np.median(final_prices):.2f}")
                    with r3:
                        with st.container(border=True):
                            st.metric("Optymistyczny (95%)", f"{np.percentile(final_prices, 95):.2f}")
