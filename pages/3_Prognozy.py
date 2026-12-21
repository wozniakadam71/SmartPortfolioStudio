import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.data import StockData, get_portfolio_snapshot, render_sidebar_profile
from src.simulators import calculate_fire_metrics
from src.ui import apply_app_theme, render_page_header, style_plotly_chart

st.set_page_config(page_title="Prognozy i Symulacje", layout="wide", page_icon="🔮")
apply_app_theme()
render_page_header(
    "Prognozy i Symulacje",
    "Kalkulator Rentier z uwzględnieniem inflacji i podatku Belki oraz symulator scenariuszy Monte Carlo",
    badge="PROGNOZY",
)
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

    col_input5, col_input6, col_input7, col_input8 = st.columns([1, 1.2, 1, 1.1])
    with col_input5:
        inflation_rate = st.number_input(
            "Średnia inflacja roczna (%)",
            min_value=0.0,
            max_value=15.0,
            value=3.0,
            step=0.5,
            key="sim_inf",
        )
    with col_input6:
        monthly_expense_today = st.number_input(
            "Wydatki mies. FIRE (dzisiejsze PLN, 0 = wyłącz)",
            min_value=0.0,
            value=5000.0,
            step=500.0,
            format="%.0f",
            key="sim_fire_exp",
        )
    with col_input7:
        swr_pct = st.number_input(
            "Reguła wypłat FIRE (%)",
            min_value=2.0,
            max_value=7.0,
            value=4.0,
            step=0.25,
            format="%.2f",
            key="sim_fire_swr",
        )
    with col_input8:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        apply_belka = st.checkbox(
            "Podatek Belki (19%)",
            value=True,
            key="sim_belka",
        )

    # --- MATEMATYKA (Rentier + FIRE) ---
    fire = calculate_fire_metrics(
        initial_balance=float(initial_balance),
        monthly_contribution=float(monthly_contribution),
        annual_return_pct=float(interest_rate),
        annual_inflation_pct=float(inflation_rate),
        years=int(years),
        monthly_expense_today=float(monthly_expense_today),
        swr_pct=float(swr_pct),
        apply_belka=bool(apply_belka),
    )
    start_date = pd.Timestamp.now()
    dates = [start_date + pd.DateOffset(months=m) for m in fire["months_idx"]]
    future_gross = fire["future_gross"]
    future_net = fire["future_net"]
    real_values = fire["real_values"]
    invested_cash = fire["invested_cash"]

    # --- KPI W KAFELKACH ---
    final_gross = fire["final_gross"]
    final_net = fire["final_net"]
    final_real = fire["final_real"]
    final_invested = fire["final_invested"]
    pure_profit_net = fire["pure_profit_net"]
    total_tax = fire["total_tax"]

    st.markdown("### 📊 Wyniki Symulacji")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        with st.container(border=True):
            st.metric("🏁 Majątek nominalny (netto)", f"{final_net:,.0f} PLN")
    with c2:
        with st.container(border=True):
            st.metric(
                "🛒 Realna siła nabywcza (dziś)",
                f"{final_real:,.0f} PLN",
                help=f"Wartość w dzisiejszych złotówkach po uwzględnieniu inflacji {inflation_rate:.1f}% r/r.",
            )
    with c3:
        with st.container(border=True):
            st.metric("💸 Wpłacisz łącznie", f"{final_invested:,.0f} PLN")
    with c4:
        with st.container(border=True):
            st.metric("📈 Czysty Zysk Netto", f"{pure_profit_net:,.0f} PLN")

    if apply_belka:
        st.caption(f"ℹ️ Szacowany podatek Belki (19%) na końcu okresu: **{total_tax:,.0f} PLN**.")

    if monthly_expense_today > 0:
        st.markdown("#### 🔥 Wolność Finansowa (FIRE)")
        fc1, fc2, fc3 = st.columns(3)
        with fc1:
            with st.container(border=True):
                st.metric(
                    "Liczba FIRE (dzisiejsze PLN)",
                    f"{fire['fire_target_real']:,.0f} PLN",
                    delta=f"Reguła {swr_pct:.2f}% / rok",
                    delta_color="off",
                )
        with fc2:
            with st.container(border=True):
                if fire["fire_years_needed"] is not None:
                    yrs_needed = fire["fire_years_needed"]
                    fire_year = (start_date + pd.DateOffset(months=int(fire["fire_month_index"]))).year
                    fire_val = f"{yrs_needed:.1f} lat ({fire_year})"
                    fire_delta = (
                        "W Twoim horyzoncie!"
                        if fire["fire_reached_within_horizon"]
                        else f"Poza horyzontem {int(years)} lat"
                    )
                    fire_d_col = "normal" if fire["fire_reached_within_horizon"] else "off"
                else:
                    fire_val = "> 50 lat"
                    fire_delta = "Zwiększ wpłatę lub zysk"
                    fire_d_col = "off"
                st.metric("Czas do osiągnięcia FIRE", fire_val, delta=fire_delta, delta_color=fire_d_col)
        with fc3:
            with st.container(border=True):
                st.metric(
                    f"Pasywny dochód za {int(years)} lat (dziś)",
                    f"{fire['final_passive_monthly_real']:,.0f} PLN / mies.",
                    delta=f"{fire['fire_progress_at_horizon_pct']:.1f}% celu FIRE",
                    delta_color="off",
                )

    # --- WYKRES ---
    with st.container(border=True):
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=future_net,
                mode="lines",
                name="Majątek nominalny (netto)",
                fill="tozeroy",
                fillcolor="rgba(16, 185, 129, 0.16)",
                line=dict(color="#10B981", width=2.8),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=real_values,
                mode="lines",
                name="Realna siła nabywcza (po inflacji)",
                line=dict(color="#D4AF37", width=2.5),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=invested_cash,
                mode="lines",
                name="Tylko Wpłaty",
                line=dict(color="#F43F5E", width=2, dash="dash"),
            )
        )
        if monthly_expense_today > 0 and fire["fire_target_real"] > 0:
            fig.add_hline(
                y=fire["fire_target_real"],
                line_dash="dot",
                line_color="#F5C542",
                line_width=2,
                annotation_text=f"Cel FIRE (realny): {fire['fire_target_real']:,.0f} PLN",
                annotation_position="top left",
                annotation_font_color="#F5C542",
            )
            if fire["fire_reached_within_horizon"] and fire["fire_month_index"] is not None:
                fire_dt = start_date + pd.DateOffset(months=int(fire["fire_month_index"]))
                fire_y = float(real_values[int(fire["fire_month_index"])])
                fig.add_trace(
                    go.Scatter(
                        x=[fire_dt],
                        y=[fire_y],
                        mode="markers+text",
                        name="🔥 FIRE osiągnięte",
                        text=["🔥 FIRE!"],
                        textposition="top center",
                        marker=dict(color="#10B981", size=12, symbol="star", line=dict(color="#F8FAFC", width=1)),
                    )
                )
        fig.update_layout(
            xaxis_title="Rok",
            yaxis_title="PLN",
            margin=dict(l=20, r=20, t=44, b=20),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        style_plotly_chart(
            fig,
            title=f"Prognoza: {years} lat, {interest_rate}% zysku, {inflation_rate}% inflacji",
            height=420,
            hovermode="x unified",
        )
        st.plotly_chart(fig, use_container_width=True, theme=None, key="plot_compound")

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
                                    line=dict(width=1, color="rgba(59, 130, 246, 0.16)"),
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
                                line=dict(width=3.5, color="#D4AF37"),
                            )
                        )
                        fig_mc.add_annotation(
                            x=0,
                            y=last_price,
                            text=f"Start: {last_price:.2f}",
                            showarrow=True,
                            arrowhead=1,
                            arrowcolor="#D4AF37",
                            bgcolor="#0F172A",
                            bordercolor="#D4AF37",
                            borderwidth=1,
                            font=dict(color="#F8FAFC"),
                        )
                        final_mean = float(mean_path.iloc[-1])
                        fig_mc.add_annotation(
                            x=days_int,
                            y=final_mean,
                            text=f"Średnia: {final_mean:.2f}",
                            showarrow=True,
                            arrowhead=1,
                            arrowcolor="#D4AF37",
                            ax=-20,
                            bgcolor="#0F172A",
                            bordercolor="#D4AF37",
                            borderwidth=1,
                            font=dict(color="#F8FAFC"),
                        )

                        fig_mc.update_layout(
                            xaxis_title="Dni w przyszłość",
                            yaxis_title="Cena Symulowana",
                            margin=dict(l=20, r=20, t=44, b=20),
                        )
                        style_plotly_chart(
                            fig_mc,
                            title=f"Wizualizacja Ścieżek dla {ticker} ({days_int} dni)",
                            height=420,
                        )
                        st.plotly_chart(fig_mc, use_container_width=True, theme=None, key="plot_montecarlo")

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
