import math
from datetime import datetime, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from src.data import (
    get_exchange_rate,
    get_ticker_currency,
    get_valued_portfolio,
    render_sidebar_profile,
)
from src.database import PortfolioDB
from src.rebalancer import calculate_dca_rebalancing
from src.simulators import STRESS_TEST_PRESETS, run_portfolio_stress_test
from src.ui import (
    CHART_COLORS,
    apply_app_theme,
    apply_column_style,
    is_privacy_mode,
    mask_value,
    render_page_header,
    style_plotly_chart,
    style_signed_pnl,
)

try:
    from pypfopt import EfficientFrontier, expected_returns, risk_models
except ImportError:
    st.error("Biblioteka 'PyPortfolioOpt' nie jest zainstalowana. Użyj: pip install PyPortfolioOpt")
    st.stop()

st.set_page_config(page_title="Narzędzia Analityczne", layout="wide", page_icon="🛠️")
apply_app_theme()
render_page_header(
    "Zaawansowane Narzędzia Portfelowe",
    "Mapa korelacji, optymalizator Markowitza z limitem wagi oraz kalkulator rebalancingu DCA",
    badge="NARZĘDZIA",
)
render_sidebar_profile()


def _extract_close_matrix(raw: pd.DataFrame, ticker_list: tuple) -> pd.DataFrame:
    """Wyciąga macierz cen zamknięcia z yfinance niezależnie od formatu MultiIndex."""
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        lvl0 = raw.columns.get_level_values(0)
        col_name = "Adj Close" if "Adj Close" in lvl0 else "Close"
        if col_name not in lvl0:
            return pd.DataFrame()
        df_close = raw[col_name].copy()
    else:
        col_name = "Adj Close" if "Adj Close" in raw.columns else "Close"
        if col_name not in raw.columns:
            return pd.DataFrame()
        df_close = raw[[col_name]].rename(columns={col_name: ticker_list[0]})
    if isinstance(df_close, pd.Series):
        df_close = df_close.to_frame(name=ticker_list[0])
    df_close.index = pd.to_datetime(df_close.index).tz_localize(None)
    return df_close.sort_index()


@st.cache_data(ttl=3600)
def get_close_prices_history(ticker_tuple: tuple, days_back: int = 365) -> pd.DataFrame:
    start_date = datetime.now() - timedelta(days=days_back)
    raw = yf.download(list(ticker_tuple), start=start_date, progress=False)
    return _extract_close_matrix(raw, ticker_tuple)


def convert_prices_to_pln(df_prices: pd.DataFrame) -> pd.DataFrame:
    """Przelicza historyczne szeregi cenowe aktywów na PLN przy zachowaniu skali GBp."""
    out = pd.DataFrame(index=df_prices.index)
    for col in df_prices.columns:
        curr, scale = get_ticker_currency(str(col))
        fx = get_exchange_rate(curr, "PLN")
        out[col] = df_prices[col] * scale * fx
    return out


# --- WSPÓŁDZIELONE DANE (TYLKO OTWARTE POZYCJE FIFO) ---
df_portfolio = get_valued_portfolio()

if df_portfolio.empty:
    st.warning("⚠️ Twój portfel jest pusty. Dodaj aktywa, aby korzystać z narzędzi analitycznych.")
    st.stop()

df_portfolio["ticker"] = df_portfolio["ticker"].astype(str)
tickers = tuple(
    sorted(
        {
            t
            for t in df_portfolio.loc[df_portfolio["quantity"] > 0, "ticker"].unique()
            if not t.startswith("#")
        }
    )
)

# --- TWORZENIE ZAKŁADEK ---
tab1, tab2, tab3, tab4 = st.tabs(
    ["🔗 Mapa Korelacji", "🧠 Optymalizator (Markowitz)", "⚖️ Rebalancing (DCA)", "⚡ Stress-Test"]
)

# ==========================================
# ZAKŁADKA 1: KORELACJE
# ==========================================
with tab1:
    st.markdown("#### Powiązania między Twoimi aktywami")

    if len(tickers) < 2:
        st.info(
            "💡 Potrzebujesz co najmniej **2 różnych aktywów giełdowych**, aby analizować ich korelację."
        )
    else:
        with st.container(border=True):
            col_info, col_legend = st.columns([1, 2])
            with col_info:
                st.write("**Badane pozycje:**")
                st.caption(", ".join(tickers))
            with col_legend:
                st.markdown("""
                **Jak to czytać?**
                🟥 **Blisko 1.0:** Rosną i spadają razem (słaba dywersyfikacja).
                ⬜ **Ok. 0.0:** Żyją własnym życiem.
                🟦 **Blisko -1.0:** Odwrotność (świetny stabilizator).
                """)

        df_prices_corr = pd.DataFrame()
        corr_err = None
        with st.spinner("Rysuję mapę korelacji..."):
            try:
                raw_corr = get_close_prices_history(tickers, days_back=365)
                df_prices_corr = raw_corr.dropna(axis=1, how="all").ffill().dropna()
            except Exception as e:
                corr_err = str(e)

        if corr_err:
            st.error(f"Błąd analizy: {corr_err}")
        elif df_prices_corr.shape[1] < 2:
            st.error("Brak wystarczających danych historycznych.")
        else:
            returns = df_prices_corr.pct_change().dropna()
            corr_matrix = returns.corr()

            with st.container(border=True):
                fig_corr = px.imshow(
                    corr_matrix,
                    text_auto=".2f",
                    aspect="auto",
                    color_continuous_scale="RdBu_r",
                    zmin=-1,
                    zmax=1,
                    labels=dict(color="Korelacja"),
                )
                fig_corr.update_layout(margin=dict(t=25, b=25, l=25, r=25))
                style_plotly_chart(fig_corr, height=580, is_heatmap=True)
                st.plotly_chart(fig_corr, use_container_width=True, key="heatmap_corr", theme=None)

# ==========================================
# ZAKŁADKA 2: OPTYMALIZATOR
# ==========================================
with tab2:
    st.markdown("#### Poszukiwanie Portfela Idealnego (Max Sharpe Ratio, w PLN)")

    if len(tickers) < 2:
        st.info(
            "💡 Potrzebujesz co najmniej **2 różnych aktywów giełdowych**, aby uruchomić optymalizator Markowitza."
        )
    else:
        df_prices_opt = pd.DataFrame()
        opt_fetch_err = None
        with st.spinner("Pobieram dane historyczne do optymalizacji... 🤖"):
            try:
                raw_opt = get_close_prices_history(tickers, days_back=365 * 2)
                df_prices_opt = raw_opt.dropna(axis=1, how="all").ffill().dropna()
            except Exception as e:
                opt_fetch_err = str(e)

        if opt_fetch_err:
            st.error(f"Wystąpił błąd obliczeń: {opt_fetch_err}")
        elif df_prices_opt.empty or df_prices_opt.shape[1] < 2:
            st.error("Za mało płynnych danych historycznych do analizy algorytmem.")
        else:
            try:
                df_prices_pln = convert_prices_to_pln(df_prices_opt)
                n_assets = df_prices_pln.shape[1]
                min_max_w = min(100, math.ceil(100 / n_assets))

                with st.container(border=True):
                    ctrl_col1, ctrl_col2 = st.columns([1, 1])
                    with ctrl_col1:
                        opt_mode = st.radio(
                            "Cel optymalizacji:",
                            ["Max Sharpe (Zysk / Ryzyko)", "Min Volatility (Minimalne Ryzyko)"],
                            horizontal=True,
                            key="opt_mode",
                        )
                    with ctrl_col2:
                        if n_assets >= 3:
                            max_weight_pct = st.slider(
                                "Maksymalna waga 1 aktywa (%)",
                                min_value=min_max_w,
                                max_value=100,
                                value=max(40, min_max_w),
                                step=5,
                                key="opt_max_w",
                                help="Zapobiega koncentracji całego portfela w 1–2 aktywach.",
                            )
                        else:
                            max_weight_pct = 100
                            st.caption("ℹ️ Limit wagi poniżej 100% wymaga co najmniej 3 aktywów w portfelu.")

                mu = expected_returns.mean_historical_return(df_prices_pln)
                S = risk_models.sample_cov(df_prices_pln)
                ef = EfficientFrontier(mu, S, weight_bounds=(0.0, max_weight_pct / 100.0))

                if opt_mode.startswith("Max Sharpe"):
                    try:
                        ef.max_sharpe()
                    except ValueError:
                        st.warning(
                            "⚠️ Żadne aktywo nie przekroczyło stopy wolnej od ryzyka w badanym okresie — "
                            "wyświetlam portfel o minimalnym ryzyku (Min Volatility)."
                        )
                        ef = EfficientFrontier(mu, S, weight_bounds=(0.0, max_weight_pct / 100.0))
                        ef.min_volatility()
                else:
                    ef.min_volatility()

                cleaned_weights = ef.clean_weights()
                perf = ef.portfolio_performance(verbose=False)

                st.markdown("##### 🏆 Metryki dla wariantu optymalnego")
                k1, k2, k3 = st.columns(3)
                with k1:
                    with st.container(border=True):
                        st.metric("Oczekiwany Roczny Zysk", f"{perf[0] * 100:.2f}%")
                with k2:
                    with st.container(border=True):
                        st.metric("Ryzyko (Zmienność)", f"{perf[1] * 100:.2f}%", delta_color="inverse")
                with k3:
                    with st.container(border=True):
                        st.metric(
                            "Wskaźnik Sharpe'a",
                            f"{perf[2]:.2f}",
                            help="Stosunek zysku do ryzyka. Im wyższy, tym portfel jest wydajniejszy.",
                        )

                st.markdown("---")
                c1, c2 = st.columns(2)

                with c1:
                    with st.container(border=True):
                        st.markdown("##### ⚖️ Sugerowane Wagi (Matematyka)")
                        df_weights = pd.DataFrame.from_dict(cleaned_weights, orient="index", columns=["Waga"])
                        df_weights = df_weights[df_weights["Waga"] > 0.0001]
                        fig_pie = px.pie(
                            df_weights,
                            values="Waga",
                            names=df_weights.index,
                            hole=0.52,
                            color_discrete_sequence=CHART_COLORS,
                        )
                        fig_pie.update_layout(
                            margin=dict(t=15, b=15, l=15, r=15),
                            legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
                        )
                        style_plotly_chart(fig_pie, height=340, is_pie=True)
                        st.plotly_chart(fig_pie, use_container_width=True, key="opt_pie", theme=None)

                with c2:
                    with st.container(border=True):
                        st.markdown("##### 🆚 Twój Skład (PLN) vs Model Idealny")

                        equity_valued = df_portfolio[~df_portfolio["ticker"].str.startswith("#")]
                        my_weights_pln = (
                            equity_valued.groupby("ticker")["Wartość (PLN)"].sum().to_dict()
                            if not equity_valued.empty
                            else {}
                        )
                        my_total_value = sum(my_weights_pln.values())

                        if my_total_value > 0:
                            comparison_data = []
                            for t in df_prices_pln.columns:
                                comparison_data.append(
                                    {
                                        "Ticker": t,
                                        "Obecnie (%)": (my_weights_pln.get(t, 0.0) / my_total_value) * 100.0,
                                        "Sugerowane (%)": cleaned_weights.get(t, 0.0) * 100.0,
                                    }
                                )
                            df_comp = pd.DataFrame(comparison_data).set_index("Ticker")

                            fig_bar = px.bar(
                                df_comp,
                                barmode="group",
                                labels={"value": "Waga w Portfelu (%)"},
                                color_discrete_sequence=["#3B82F6", "#10B981"],
                            )
                            fig_bar.update_layout(
                                margin=dict(t=15, b=15, l=15, r=15),
                                legend_title_text=None,
                                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                            )
                            style_plotly_chart(fig_bar, height=340)
                            st.plotly_chart(fig_bar, use_container_width=True, key="opt_bar", theme=None)
                        else:
                            st.info("Kup aktywa do portfela, by zobaczyć porównanie.")
            except Exception as e:
                st.error(f"Wystąpił błąd obliczeń: {e}")

# ==========================================
# ZAKŁADKA 3: REBALANCING (DCA)
# ==========================================
with tab3:
    st.markdown("#### ⚖️ Kalkulator Rebalancingu — Same Dokupy (DCA)")
    st.caption(
        "Podaj kwotę nowej wpłaty oraz docelowe udziały procentowe. Kalkulator podzieli wpłatę "
        "wyłącznie na niedoważone pozycje — bez sprzedaży i bez podatku Belki."
    )

    with st.container(border=True):
        rc1, rc2 = st.columns([1, 1])
        with rc1:
            rebal_scope = st.radio(
                "Poziom rebalancingu:",
                ["Klasy aktywów", "Poszczególne aktywa"],
                horizontal=True,
                key="rebal_scope",
            )
        with rc2:
            contribution_pln = st.number_input(
                "Kwota nowej wpłaty do podziału (PLN):",
                min_value=0.0,
                value=2000.0,
                step=100.0,
                key="rebal_contrib",
            )

    group_col = "Kategoria" if rebal_scope == "Klasy aktywów" else "Nazwa"
    current_series = df_portfolio.groupby(group_col)["Wartość (PLN)"].sum().sort_values(ascending=False)
    current_values_pln = {str(k): float(v) for k, v in current_series.items()}

    preset_weights_pct: dict[str, float] | None = None
    if rebal_scope == "Poszczególne aktywa":
        saved_baskets = PortfolioDB().get_baskets()
        if saved_baskets:
            basket_names = ["(własne / obecne)"] + [b["name"] for b in saved_baskets]
            chosen_preset = st.selectbox(
                "Opcjonalnie wczytaj wagi docelowe z własnego koszyka ETF:",
                options=basket_names,
                key="rebal_basket_preset",
            )
            if chosen_preset != "(własne / obecne)":
                b_obj = next((b for b in saved_baskets if b["name"] == chosen_preset), None)
                if b_obj:
                    preset_weights_pct = {t: float(w) * 100.0 for t, w in b_obj["items"].items()}
                    ticker_vals = (
                        df_portfolio.groupby("ticker")["Wartość (PLN)"].sum().to_dict()
                    )
                    current_values_pln = {
                        str(t): float(ticker_vals.get(t, 0.0)) for t in preset_weights_pct.keys()
                    }
                    # Uwzględniamy również inne posiadane aktywa z wagą 0%
                    for t_exist, v_exist in ticker_vals.items():
                        if not str(t_exist).startswith("#") and str(t_exist) not in current_values_pln:
                            current_values_pln[str(t_exist)] = float(v_exist)

    total_curr = sum(current_values_pln.values())

    st.markdown("##### 🎯 Docelowe wagi (%)")
    items = list(current_values_pln.keys())
    n_cols = min(4, max(1, len(items)))
    w_cols = st.columns(n_cols)
    target_weights: dict[str, float] = {}

    preset_tag = str(st.session_state.get("rebal_basket_preset", "none")) if preset_weights_pct else "own"
    for idx, name in enumerate(items):
        if preset_weights_pct is not None:
            default_pct = round(preset_weights_pct.get(name, 0.0), 1)
        elif total_curr > 0:
            default_pct = round((current_values_pln[name] / total_curr) * 100.0, 1)
        else:
            default_pct = round(100.0 / len(items), 1)
        with w_cols[idx % n_cols]:
            target_weights[name] = st.number_input(
                label=name,
                min_value=0.0,
                max_value=100.0,
                value=float(default_pct),
                step=1.0,
                format="%.1f",
                key=f"rebal_w_{rebal_scope}_{preset_tag}_{name}",
            )

    sum_weights = sum(target_weights.values())
    if abs(sum_weights - 100.0) < 0.5:
        st.success(f"✅ Suma wag docelowych: **{sum_weights:.1f}%**")
    else:
        st.warning(
            f"⚠️ Suma wag wynosi **{sum_weights:.1f}%** — kalkulator automatycznie przeskaluje proporcje do **100%**."
        )

    rebal_df = calculate_dca_rebalancing(current_values_pln, target_weights, contribution_pln)

    st.markdown("##### 💡 Sugerowany podział wpłaty")
    rebal_styled = apply_column_style(
        rebal_df.style,
        style_signed_pnl,
        subset=["Odchylenie (pkt %)"],
    ).format(
        {
            "Obecnie (PLN)": "{:,.2f} zł",
            "Obecnie (%)": "{:.1f}%",
            "Cel (%)": "{:.1f}%",
            "Odchylenie (pkt %)": "{:+.1f} pkt %",
            "Do dokupienia (PLN)": "{:,.2f} zł",
            "Po wpłacie (%)": "{:.1f}%",
        }
    )
    st.dataframe(
        rebal_styled,
        use_container_width=True,
        hide_index=True,
    )

    chart_df = rebal_df.set_index("Pozycja")[["Obecnie (%)", "Po wpłacie (%)", "Cel (%)"]]
    fig_rebal = px.bar(
        chart_df,
        barmode="group",
        labels={"value": "Udział (%)", "variable": "Wariant"},
        color_discrete_sequence=["#64748B", "#3B82F6", "#D4AF37"],
    )
    fig_rebal.update_layout(
        margin=dict(l=20, r=20, t=20, b=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    style_plotly_chart(fig_rebal, height=360)
    st.plotly_chart(
        fig_rebal,
        use_container_width=True,
        key=f"rebal_bar_{rebal_scope}",
        theme=None,
    )

# ==========================================
# ZAKŁADKA 4: STRESS-TEST PORTFELA
# ==========================================
with tab4:
    st.markdown("#### ⚡ Stress-Test Portfela — „Co jeśli przyjdzie krach?”")
    st.caption(
        "Symuluje natychmiastowy wpływ wybranego scenariusza rynkowego i walutowego "
        "na Twój aktualny portfel w PLN (szok FX dotyczy wyłącznie pozycji w walutach obcych)."
    )

    priv_st = is_privacy_mode()
    if priv_st:
        st.info("🙈 Tryb prywatności aktywny — kwoty PLN są ukryte, procentowe zmiany pozostają widoczne.")

    with st.container(border=True):
        preset_name = st.selectbox(
            "Wybierz scenariusz:",
            options=list(STRESS_TEST_PRESETS.keys()),
            index=0,
            key="stress_preset_select",
        )
        defaults = STRESS_TEST_PRESETS[preset_name]
        sc1, sc2, sc3, sc4, sc5 = st.columns(5)
        with sc1:
            eq_shock = st.slider(
                "Akcje / ETF (%)",
                min_value=-70,
                max_value=40,
                value=int(defaults["equity_pct"]),
                step=1,
                key=f"st_{preset_name}_eq",
            )
        with sc2:
            bond_shock = st.slider(
                "Obligacje (%)",
                min_value=-30,
                max_value=20,
                value=int(defaults["bonds_pct"]),
                step=1,
                key=f"st_{preset_name}_bond",
            )
        with sc3:
            gold_shock = st.slider(
                "Złoto / Surowce (%)",
                min_value=-40,
                max_value=40,
                value=int(defaults["gold_pct"]),
                step=1,
                key=f"st_{preset_name}_gold",
            )
        with sc4:
            crypto_shock = st.slider(
                "Krypto (%)",
                min_value=-90,
                max_value=80,
                value=int(defaults["crypto_pct"]),
                step=1,
                key=f"st_{preset_name}_crypto",
            )
        with sc5:
            fx_shock = st.slider(
                "Waluty obce vs PLN (%)",
                min_value=-30,
                max_value=30,
                value=int(defaults["fx_pct"]),
                step=1,
                key=f"st_{preset_name}_fx",
                help="Ujemna wartość oznacza umocnienie złotego (spadek kursów USD/EUR w PLN).",
            )

    st_res = run_portfolio_stress_test(
        df_portfolio,
        {
            "equity_pct": eq_shock,
            "bonds_pct": bond_shock,
            "gold_pct": gold_shock,
            "crypto_pct": crypto_shock,
            "fx_pct": fx_shock,
        },
    )

    sk1, sk2, sk3, sk4 = st.columns(4)
    with sk1:
        with st.container(border=True):
            st.metric(
                "Obecna wartość portfela",
                mask_value(f"{st_res['current_total_pln']:,.0f} zł", priv_st),
            )
    with sk2:
        with st.container(border=True):
            st.metric(
                "Wartość po szoku",
                mask_value(f"{st_res['stressed_total_pln']:,.0f} zł", priv_st),
                delta=f"{st_res['delta_pct']:+.2f}%",
            )
    with sk3:
        with st.container(border=True):
            st.metric(
                "Wpływ na majątek",
                mask_value(f"{st_res['delta_pln']:+,.0f} zł", priv_st),
                delta=f"{st_res['delta_pct']:+.2f}%",
                delta_color="normal",
            )
    with sk4:
        with st.container(border=True):
            cushion_pln = st_res["cushion_vs_100pct_equity_pln"]
            cushion_pct = (
                (cushion_pln / st_res["current_total_pln"] * 100.0)
                if st_res["current_total_pln"] > 0
                else 0.0
            )
            st.metric(
                "Poduszka vs 100% Akcji",
                mask_value(f"{cushion_pln:+,.0f} zł", priv_st),
                delta=f"{cushion_pct:+.2f} pkt %",
                help="O ile lepiej (lub gorzej) zachowuje się Twój portfel względem hipotetycznego portfela w 100% akcyjnego przy tym samym szoku dla akcji.",
            )

    cat_st_df = st_res["by_category_df"]
    if not cat_st_df.empty:
        with st.container(border=True):
            st.markdown("##### 📊 Wpływ scenariusza na klasy aktywów")
            bar_y = cat_st_df["Zmiana (%)"] if priv_st else cat_st_df["Zmiana (PLN)"]
            bar_colors = ["#10B981" if float(v) >= 0 else "#F43F5E" for v in bar_y]
            bar_text = [
                f"{p:+.1f}%" if priv_st else f"{d:+,.0f} zł ({p:+.1f}%)"
                for d, p in zip(cat_st_df["Zmiana (PLN)"], cat_st_df["Zmiana (%)"])
            ]
            fig_st = go.Figure(
                go.Bar(
                    x=cat_st_df["Kategoria"],
                    y=bar_y,
                    marker=dict(color=bar_colors, line=dict(color="#0B0F17", width=1)),
                    text=bar_text,
                    textposition="outside",
                    textfont=dict(color="#E2E8F0"),
                )
            )
            fig_st.update_layout(
                margin=dict(l=20, r=20, t=24, b=20),
                yaxis_title="Zmiana (%)" if priv_st else "Zmiana (PLN)",
            )
            style_plotly_chart(fig_st, height=340)
            st.plotly_chart(fig_st, use_container_width=True, theme=None, key="stress_test_bar")

        st.markdown("##### 📋 Rozbicie na poszczególne pozycje")
        asset_st_df = st_res["by_asset_df"].copy()
        if priv_st:
            disp_st = asset_st_df[["Nazwa", "Kategoria", "Waluta", "Zmiana (%)"]].copy()
            styled_st = apply_column_style(
                disp_st.style,
                style_signed_pnl,
                subset=["Zmiana (%)"],
            ).format({"Zmiana (%)": "{:+.2f}%"})
        else:
            styled_st = apply_column_style(
                asset_st_df.style,
                style_signed_pnl,
                subset=["Zmiana (PLN)", "Zmiana (%)"],
            ).format(
                {
                    "Obecnie (PLN)": "{:,.2f} zł",
                    "Po szoku (PLN)": "{:,.2f} zł",
                    "Zmiana (PLN)": "{:+,.2f} zł",
                    "Zmiana (%)": "{:+.2f}%",
                }
            )
        st.dataframe(styled_st, use_container_width=True, hide_index=True)
