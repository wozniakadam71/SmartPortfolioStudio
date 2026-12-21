import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# Import własnych modułów zapisanych w innych plikach
from src.config import PREDEFINED_TICKERS
from src.data import StockData, get_valued_portfolio, render_sidebar_profile
from src.analyzer import StockAnalyzer
from src.database import WatchlistDB
from src.backtester import SimpleBacktester
from src.simulators import calculate_averaging_simulation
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

# Setup glownej strony
st.set_page_config(page_title="Analiza Akcji", layout="wide", page_icon="📊")
apply_app_theme()
render_page_header(
    "Analiza Akcji i ETF",
    "Wykresy świecowe, sygnały techniczne (RSI Wildera, MACD, EMA), fundamenty i porównanie Lump Sum vs DCA",
    badge="ANALIZA RYNKU",
)
render_sidebar_profile()

# Panel boczny
st.sidebar.header("⚙️ Opcje użytkownika")

if st.sidebar.button("Odśwież dane", help="Wymusza pobranie nowych danych z Yahoo Finance."):
    st.cache_data.clear()
    st.rerun()

period = st.sidebar.selectbox("Wybierz okres analizy", options=["1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"], index=2)
interval = st.sidebar.selectbox("Wybierz interwał", options=["1d", "1wk", "1mo"], index=0)

# --- WYBÓR AKTYWA ---
st.sidebar.header("Wybór Aktywa")
db = WatchlistDB()
saved_tickers = db.get_tickers()

source_option = st.sidebar.radio(
    "Źródło listy:",
    ["⭐ Moje Ulubione", "Predefiniowane", "🔍 Katalog (CSV)"],
    horizontal=False,
)

if source_option == "⭐ Moje Ulubione":
    current_list = saved_tickers if saved_tickers else ["AAPL", "NVDA", "BTC-USD"]
    selected_ticker_from_list = st.sidebar.selectbox("Wybierz spółkę:", options=current_list, index=0)
elif source_option == "Predefiniowane":
    selected_ticker_from_list = st.sidebar.selectbox("Wybierz spółkę:", options=PREDEFINED_TICKERS, index=0)
else:
    try:
        catalog_df = pd.read_csv("stocks_list.csv").dropna(subset=["ticker"])
        catalog_df["label"] = catalog_df["ticker"].astype(str).str.strip() + " — " + catalog_df["name"].astype(str).str.strip()
        chosen_label = st.sidebar.selectbox(
            "Szukaj po nazwie lub tickerze:",
            options=catalog_df["label"].tolist(),
            index=0,
        )
        selected_ticker_from_list = chosen_label.split(" — ")[0].strip().upper()
    except Exception:
        st.sidebar.warning("Brak pliku stocks_list.csv — używam listy predefiniowanej.")
        selected_ticker_from_list = st.sidebar.selectbox("Wybierz spółkę:", options=PREDEFINED_TICKERS, index=0)

custom_ticker = st.sidebar.text_input("Lub wpisz symbol ręcznie:", placeholder="np. PLTR, XTB.WA").upper().strip()
ticker = custom_ticker if custom_ticker else selected_ticker_from_list

# Przyciski bazy
col_add, col_del = st.sidebar.columns(2)
with col_add:
    if st.button("⭐ Dodaj"):
        db.add_ticker(ticker)
        st.success(f"Dodano {ticker}!")
        st.rerun()

with col_del:
    if st.button("🗑️ Usuń"):
        if ticker in saved_tickers:
            db.remove_ticker(ticker)
            st.warning(f"Usunięto {ticker}!")
            st.rerun()
        else:
            st.error("Nie ma na liście.")

st.sidebar.markdown("---")
st.sidebar.markdown(f"**Wybrano:** `{ticker}`")

# Pobieranie danych
fetcher = StockData()
df = fetcher.get_data(ticker, period=period, interval=interval)
ticker_info = fetcher.get_ticker_info(ticker)
currency = ticker_info.get("currency", "USD")

# Benchmark
st.sidebar.markdown("### Porównanie (Benchmark)")
benchmarks_dict = {
    "Brak": None,
    "S&P 500 (USA)": "SPY",
    "NASDAQ (Tech)": "QQQ",
    "WIG20 TR (ETF)": "ETFBW20TR.WA",
    "WIG20 (Indeks)": "^WIG20",
    "DAX (Niemcy)": "^GDAXI",
    "Złoto": "GLD",
    "Bitcoin": "BTC-USD",
    "Inny (wpisz ręcznie)": "CUSTOM",
}
selected_bench_label = st.sidebar.selectbox("Wybierz punkt odniesienia:", options=list(benchmarks_dict.keys()), index=0)
benchmark_ticker = benchmarks_dict[selected_bench_label]

if benchmark_ticker == "CUSTOM":
    benchmark_ticker = st.sidebar.text_input("Wpisz symbol benchmarku:", value="MSFT").upper().strip()

def _render_single_analysis(df):
    # --- GŁÓWNY PANEL ---
    company_name = ticker_info.get("longName") or ticker_info.get("shortName") or ticker
    st.markdown(f"### {company_name}")
    if ticker_info.get("website"):
        st.markdown(
            f"[{ticker_info['website']}]({ticker_info['website']}) • {ticker_info.get('sector', '')} • {ticker_info.get('industry', '')}"
        )

    # --- KONTEKST PORTFELA (JEŚLI POSIADASZ TĘ POZYCJĘ) ---
    priv_an = is_privacy_mode()
    avg_buy_native = 0.0
    held_qty_total = 0.0
    held_row_found = False
    try:
        port_df = get_valued_portfolio()
    except Exception:
        port_df = pd.DataFrame()

    if not port_df.empty and "ticker" in port_df.columns:
        match = port_df[
            (port_df["source"] == "portfolio")
            & (port_df["ticker"].astype(str).str.upper() == ticker.upper())
            & (port_df["quantity"].astype(float) > 0)
        ]
        if not match.empty:
            held_row_found = True
            held_qty_total = float(match["quantity"].sum())
            held_val_pln = float(match["Wartość (PLN)"].sum())
            held_cost_pln = float(match["Koszt (PLN)"].sum())
            held_profit_pln = held_val_pln - held_cost_pln
            held_profit_pct = (held_profit_pln / held_cost_pln * 100.0) if held_cost_pln > 0 else 0.0
            if "avg_price" in match.columns and held_qty_total > 0:
                avg_buy_native = float(
                    (match["avg_price"].astype(float) * match["quantity"].astype(float)).sum()
                    / held_qty_total
                )
            with st.container(border=True):
                st.markdown(f"##### 💼 Masz tę pozycję w portfelu (`{ticker}`)")
                pc1, pc2, pc3, pc4 = st.columns(4)
                with pc1:
                    st.metric("Posiadana ilość", mask_value(f"{held_qty_total:,.4f} szt.", priv_an, "•••• szt."))
                with pc2:
                    st.metric(
                        "Średnia cena zakupu",
                        f"{avg_buy_native:,.2f} {currency}" if avg_buy_native > 0 else "---",
                    )
                with pc3:
                    st.metric("Wartość pozycji (PLN)", mask_value(f"{held_val_pln:,.2f} zł", priv_an))
                with pc4:
                    st.metric(
                        "Wynik pozycji",
                        f"{held_profit_pct:+.2f}%",
                        delta=None if priv_an else f"{held_profit_pln:+,.2f} zł",
                    )

    # 1. FUNDAMENTY W KAFELKACH
    st.markdown("#### 🏢 Dane Fundamentalne")
    fund_col1, fund_col2, fund_col3, fund_col4 = st.columns(4)

    with fund_col1:
        with st.container(border=True):
            mcap = ticker_info.get("marketCap")
            mcap_str = (
                f"{mcap / 1e9:.2f} mld"
                if mcap and mcap > 1e9
                else f"{mcap / 1e6:.2f} mln"
                if mcap
                else "---"
            )
            st.metric("Kapitalizacja", mcap_str)

    with fund_col2:
        with st.container(border=True):
            pe = ticker_info.get("trailingPE")
            st.metric("Cena / Zysk (P/E)", f"{pe:.2f}" if pe is not None else "---")

    with fund_col3:
        with st.container(border=True):
            trailing_div = ticker_info.get("trailingAnnualDividendYield")
            raw_div = ticker_info.get("dividendYield")
            if trailing_div is not None:
                div_str = f"{trailing_div * 100:.2f}%"
            elif raw_div is not None:
                # yfinance 1.0 zwraca dividendYield czasem już w procentach (np. 2.5), a starsze wersje jako ułamek (0.025)
                div_pct = raw_div * 100 if raw_div <= 0.5 else raw_div
                div_str = f"{div_pct:.2f}%"
            else:
                div_str = "---"
            st.metric("Dywidenda", div_str)

    with fund_col4:
        with st.container(border=True):
            f_pe = ticker_info.get("forwardPE")
            st.metric("Prognoza P/E", f"{f_pe:.2f}" if f_pe is not None else "---")

    st.markdown("---")

    if df.empty:
        st.warning("Brak danych dla wybranej spółki.")
        return

    # Analiza techniczna (StockAnalyzer zwraca oczyszczoną kopię DataFrame)
    analyzer = StockAnalyzer(df)
    analyzer.calculate_returns()
    analyzer.calculate_volatility()
    analyzer.calculate_ema(short_window=12, long_window=26)
    analyzer.calculate_macd()
    analyzer.calculate_rsi()
    df = analyzer.df

    # 2. STATYSTYKI W KAFELKACH
    st.subheader("📈 Statystyki Techniczne i Ryzyko")
    stats = analyzer.basic_stats()
    risk_metrics = analyzer.get_risk_metrics()

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        with st.container(border=True):
            st.metric("Średnia cena", f"{stats['średnia cena']:.2f} {currency}")
    with c2:
        with st.container(border=True):
            st.metric("Mediana ceny", f"{stats['mediana ceny']:.2f} {currency}")
    with c3:
        with st.container(border=True):
            last_rsi_val = analyzer.rsi.iloc[-1] if analyzer.rsi is not None and not analyzer.rsi.empty else None
            rsi_str = f"{float(last_rsi_val):.2f}" if pd.notna(last_rsi_val) else "---"
            st.metric("RSI (14)", rsi_str)
    with c4:
        with st.container(border=True):
            vol_str = f"{analyzer.volatility * 100:.2f}%" if pd.notna(analyzer.volatility) else "---"
            st.metric("Zmienność dzienna", vol_str)

    r1, r2 = st.columns(2)
    with r1:
        with st.container(border=True):
            st.metric(
                "Sharpe Ratio (roczny)",
                f"{risk_metrics['sharpe_ratio']:.2f}",
                help="Stosunek średniego zwrotu do zmienności (bez stopy wolnej od ryzyka).",
            )
    with r2:
        with st.container(border=True):
            st.metric(
                "Max Drawdown",
                f"{risk_metrics['max_drawdown'] * 100:.2f}%",
                help="Największe historyczne obsunięcie ceny od lokalnego szczytu w wybranym okresie.",
            )

    # --- PANEL SYGNAŁÓW TECHNICZNYCH ---
    st.markdown("---")
    st.subheader("🧭 Sygnały Techniczne (Podsumowanie Wskaźników)")


    def get_technical_signals(df_tech):
        trend = {"label": "⚪ Brak danych", "value": "---", "delta": None, "note": "Za mało danych do wyliczenia EMA 26."}
        if (
            "EMA_long" in df_tech.columns
            and pd.notna(df_tech["EMA_long"].iloc[-1])
            and pd.notna(df_tech["Close"].iloc[-1])
            and float(df_tech["EMA_long"].iloc[-1]) != 0
        ):
            close_val = float(df_tech["Close"].iloc[-1])
            ema_val = float(df_tech["EMA_long"].iloc[-1])
            diff_pct = ((close_val - ema_val) / ema_val) * 100.0
            if close_val > ema_val:
                trend = {
                    "label": "🟢 Wzrostowy",
                    "value": f"{close_val:.2f} > {ema_val:.2f}",
                    "delta": f"{diff_pct:+.2f}% vs EMA 26",
                    "note": "Cena znajduje się powyżej średniej wykładniczej EMA 26.",
                }
            else:
                trend = {
                    "label": "🔴 Spadkowy",
                    "value": f"{close_val:.2f} ≤ {ema_val:.2f}",
                    "delta": f"{diff_pct:+.2f}% vs EMA 26",
                    "note": "Cena znajduje się poniżej średniej wykładniczej EMA 26.",
                }

        momentum = {"label": "⚪ Brak danych", "value": "---", "delta": None, "note": "Za mało danych do wyliczenia MACD."}
        if (
            "MACD" in df_tech.columns
            and "MACD_signal" in df_tech.columns
            and pd.notna(df_tech["MACD"].iloc[-1])
            and pd.notna(df_tech["MACD_signal"].iloc[-1])
        ):
            macd_val = float(df_tech["MACD"].iloc[-1])
            sig_val = float(df_tech["MACD_signal"].iloc[-1])
            hist_val = macd_val - sig_val
            if hist_val > 0:
                momentum = {
                    "label": "🟢 Pozytywny",
                    "value": f"Hist: {hist_val:+.3f}",
                    "delta": f"MACD {macd_val:+.3f}",
                    "note": "Linia MACD znajduje się powyżej linii sygnału.",
                }
            elif hist_val < 0:
                momentum = {
                    "label": "🔴 Negatywny",
                    "value": f"Hist: {hist_val:+.3f}",
                    "delta": f"MACD {macd_val:+.3f}",
                    "note": "Linia MACD znajduje się poniżej linii sygnału.",
                }
            else:
                momentum = {
                    "label": "⚪ Neutralny",
                    "value": "Hist: 0.000",
                    "delta": f"MACD {macd_val:+.3f}",
                    "note": "Linia MACD pokrywa się z linią sygnału.",
                }

        rsi_info = {"label": "⚪ Brak danych", "value": "---", "delta": None, "note": "Za mało danych do wyliczenia RSI (14)."}
        if "RSI" in df_tech.columns and pd.notna(df_tech["RSI"].iloc[-1]):
            last_rsi = float(df_tech["RSI"].iloc[-1])
            if last_rsi < 30:
                rsi_info = {
                    "label": "🟢 Wyprzedanie (< 30)",
                    "value": f"{last_rsi:.1f}",
                    "delta": "Niska strefa",
                    "note": "Odczyt sugeruje silną presję spadkową w krótkim terminie.",
                }
            elif last_rsi > 70:
                rsi_info = {
                    "label": "🔴 Wykupienie (> 70)",
                    "value": f"{last_rsi:.1f}",
                    "delta": "Wysoka strefa",
                    "note": "Odczyt sugeruje silne wykupienie po ostatnich wzrostach.",
                }
            else:
                rsi_info = {
                    "label": "⚪ Neutralna (30–70)",
                    "value": f"{last_rsi:.1f}",
                    "delta": "W normie",
                    "note": "Brak skrajnego wykupienia ani wyprzedania.",
                }

        return trend, momentum, rsi_info


    if len(df) > 30:
        trend_sig, macd_sig, rsi_sig = get_technical_signals(df)
        s_col1, s_col2, s_col3 = st.columns(3)
        with s_col1:
            with st.container(border=True):
                st.markdown(f"**Trend (EMA 26):** {trend_sig['label']}")
                st.metric("Relacja ceny do EMA", trend_sig["value"], delta=trend_sig["delta"])
                st.caption(trend_sig["note"])
        with s_col2:
            with st.container(border=True):
                st.markdown(f"**Impet (MACD):** {macd_sig['label']}")
                st.metric("Histogram MACD", macd_sig["value"], delta=macd_sig["delta"])
                st.caption(macd_sig["note"])
        with s_col3:
            with st.container(border=True):
                st.markdown(f"**Strefa RSI (14):** {rsi_sig['label']}")
                st.metric("Wartość RSI", rsi_sig["value"], delta=rsi_sig["delta"])
                st.caption(rsi_sig["note"])
        st.caption("Podsumowanie wskaźników ma charakter wyłącznie informacyjny i nie jest rekomendacją inwestycyjną.")
    else:
        st.warning("⚠️ Za mało danych historycznych, aby podsumować wskaźniki techniczne.")

    # --- SEKCJA FUNDAMENTALNA - RADAR ---
    st.markdown("---")
    st.subheader("💎 Radar Fundamentalny")

    try:
        info = ticker_info
        if "trailingPE" in info or "totalRevenue" in info:
            pe_raw = info.get("trailingPE")
            pe_for_score = pe_raw if pe_raw is not None else 50
            score_value = max(0, min(100, 100 - (pe_for_score * 1.5)))
            margin = info.get("profitMargins", 0) or 0
            score_profit = 90 if margin > 0.2 else max(0, min(100, margin * 100 * 2))
            roe = info.get("returnOnEquity", 0) or 0
            score_efficiency = max(0, min(100, roe * 100 * 2))
            debt_eq = info.get("debtToEquity", 100) or 100
            score_health = max(0, min(100, 100 - (debt_eq / 2)))
            current_p = info.get("currentPrice") or 0
            target_p = info.get("targetMeanPrice")
            score_growth = (
                max(0, min(100, 50 + (((target_p - current_p) / current_p) * 100)))
                if target_p and current_p
                else 50
            )

            with st.container(border=True):
                col_radar, col_desc = st.columns([1, 1])
                with col_radar:
                    categories = [
                        "Wycena (Taniość)",
                        "Zyskowność",
                        "Efektywność (ROE)",
                        "Bezpieczeństwo",
                        "Potencjał Wzrostu",
                    ]
                    values = [score_value, score_profit, score_efficiency, score_health, score_growth]
                    values += [values[0]]
                    categories += [categories[0]]

                    fig = go.Figure(
                        go.Scatterpolar(
                            r=values,
                            theta=categories,
                            fill="toself",
                            name=ticker,
                            line=dict(color="#10B981", width=2.5),
                            fillcolor="rgba(16, 185, 129, 0.22)",
                        )
                    )
                    fig.update_layout(
                        polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
                        margin=dict(l=40, r=40, t=20, b=20),
                    )
                    style_plotly_chart(fig, height=300, showlegend=False, is_polar=True)
                    st.plotly_chart(fig, use_container_width=True, theme=None, key="radar_chart")

                with col_desc:
                    st.markdown("#### 🔍 Szybka Diagnoza")
                    if pe_raw is not None:
                        st.write(f"**🏷️ P/E (Cena/Zysk):** {pe_raw:.2f}")
                        if pe_raw < 15:
                            st.caption("✅ Spółka wyceniana atrakcyjnie.")
                        elif pe_raw > 40:
                            st.caption("⚠️ Spółka jest droga.")
                    else:
                        st.write("**🏷️ P/E (Cena/Zysk):** Brak danych")
                    st.write(f"**💰 Marża Netto:** {margin * 100:.1f}%")
                    if margin > 0.2:
                        st.caption("🔥 To maszynka do robienia pieniędzy.")
                    st.write(f"**🛡️ Zadłużenie/Kapitał:** {debt_eq:.2f}%")
                    avg_score = sum(values[:-1]) / 5
                    st.markdown("---")
                    st.metric("Ogólna Ocena Fundamentów", f"{avg_score:.0f}/100")
    except Exception:
        pass

    # --- WYKRESY CENOWE ---
    st.markdown("---")
    st.subheader(f"🕯️ Wykres Cenowy: {ticker}")

    fig_price = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_width=[0.2, 0.7])
    fig_price.add_trace(
        go.Candlestick(
            x=df.index,
            open=df['Open'],
            high=df['High'],
            low=df['Low'],
            close=df['Close'],
            name='Cena',
            increasing_line_color="#10B981",
            decreasing_line_color="#F43F5E",
            increasing_fillcolor="#10B981",
            decreasing_fillcolor="#F43F5E",
        ),
        row=1,
        col=1,
    )

    if "EMA_short" in df.columns and "EMA_long" in df.columns:
        fig_price.add_trace(
            go.Scatter(x=df.index, y=df["EMA_short"], mode="lines", name="EMA 12", line=dict(color="#F59E0B", width=1.6)),
            row=1, col=1)
        fig_price.add_trace(
            go.Scatter(x=df.index, y=df["EMA_long"], mode="lines", name="EMA 26", line=dict(color="#A78BFA", width=1.6)),
            row=1, col=1)

    if held_row_found and avg_buy_native > 0:
        fig_price.add_hline(
            y=avg_buy_native,
            line_dash="dot",
            line_color="#D4AF37",
            line_width=2,
            annotation_text=f"Twoja średnia: {avg_buy_native:.2f} {currency}",
            annotation_font_color="#F5C542",
            row=1,
            col=1,
        )

    colors = [
        "rgba(16, 185, 129, 0.65)" if float(c) >= float(o) else "rgba(244, 63, 94, 0.65)"
        for o, c in zip(df["Open"], df["Close"])
    ]
    fig_price.add_trace(go.Bar(x=df.index, y=df["Volume"], name="Wolumen", marker_color=colors), row=2, col=1)

    fig_price.update_layout(
        xaxis_rangeslider_visible=False,
        margin=dict(l=20, r=20, t=25, b=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        xaxis=dict(rangebreaks=[dict(bounds=["sat", "mon"])]) if "USD" not in ticker else None,
    )
    style_plotly_chart(fig_price, height=580, hovermode="x unified")

    with st.container(border=True):
        st.plotly_chart(fig_price, use_container_width=True, theme=None, key="main_price_chart")

    with st.expander("ℹ️ Jak czytać ten wykres? (Świece + EMA)"):
        st.markdown("""
        * **Świece (Candles):** Pokazują walkę popytu i podaży. Zielona = cena wzrosła, Czerwona = spadła. Knoty pokazują max/min cenę w danym okresie.
        * **Słupki na dole (Wolumen):** Jak dużo akcji zmieniło właściciela. Wysoki słupek przy zmianie ceny potwierdza siłę ruchu.
        * **EMA 12 (Pomarańczowa) i 26 (Fioletowa):** Średnie ruchome. Gdy cena jest nad nimi -> Trend wzrostowy. Przecięcie linii to sygnał transakcyjny.
        """)

    # --- PORÓWNANIE Z BENCHMARKIEM ---
    if benchmark_ticker:
        st.markdown("---")
        st.subheader(f"⚖️ Porównanie: {ticker} vs {benchmark_ticker}")

        bench_df = fetcher.get_data(benchmark_ticker, period=period, interval=interval)

        if not bench_df.empty and "Close" in bench_df.columns:
            main_close = df["Close"].dropna()
            bench_close = bench_df["Close"].dropna()
            if not main_close.empty and not bench_close.empty and float(main_close.iloc[0]) != 0 and float(bench_close.iloc[0]) != 0:
                with st.container(border=True):
                    norm_main = main_close / float(main_close.iloc[0]) * 100
                    norm_bench = bench_close / float(bench_close.iloc[0]) * 100

                    fig_compare = go.Figure()
                    fig_compare.add_trace(
                        go.Scatter(x=norm_main.index, y=norm_main, mode="lines", name=ticker, line=dict(color="#3B82F6", width=2.5))
                    )
                    fig_compare.add_trace(
                        go.Scatter(
                            x=norm_bench.index,
                            y=norm_bench,
                            mode="lines",
                            name=benchmark_ticker,
                            line=dict(color="#D4AF37", width=2.2, dash="dash"),
                        )
                    )

                    fig_compare.update_layout(
                        xaxis_title="Data",
                        yaxis_title="Wartość znormalizowana",
                        margin=dict(l=20, r=20, t=42, b=20),
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    )
                    style_plotly_chart(
                        fig_compare,
                        title="Porównanie stopy zwrotu (Start = 100)",
                        height=360,
                        hovermode="x unified",
                    )
                    st.plotly_chart(fig_compare, use_container_width=True, theme=None, key="compare_chart")
            else:
                st.warning(f"Nieprawidłowe dane do porównania dla {benchmark_ticker}.")
        else:
            st.warning(f"Nie udało się pobrać danych dla {benchmark_ticker}. Może to błędny symbol?")

    # --- WYKRES MACD ---
    if "MACD" in df.columns and "MACD_signal" in df.columns:
        st.markdown("---")
        st.subheader("📊 Wskaźnik MACD")
        with st.container(border=True):
            fig_macd = go.Figure()
            macd_hist = df["MACD"] - df["MACD_signal"]
            hist_colors = [
                "rgba(16, 185, 129, 0.5)" if float(v) >= 0 else "rgba(244, 63, 94, 0.5)"
                for v in macd_hist.fillna(0.0)
            ]
            fig_macd.add_trace(
                go.Bar(x=df.index, y=macd_hist, name="Histogram", marker_color=hist_colors)
            )
            fig_macd.add_trace(
                go.Scatter(x=df.index, y=df["MACD"], mode="lines", name="MACD (Szybka)", line=dict(color="#3B82F6", width=2))
            )
            fig_macd.add_trace(
                go.Scatter(x=df.index, y=df["MACD_signal"], mode="lines", name="Sygnał (Wolna)", line=dict(color="#F43F5E", width=2))
            )

            fig_macd.update_layout(
                margin=dict(l=20, r=20, t=42, b=20),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            style_plotly_chart(
                fig_macd,
                title=f"MACD dla {ticker}",
                height=330,
                hovermode="x unified",
            )
            st.plotly_chart(fig_macd, use_container_width=True, theme=None, key="macd_chart")

            with st.expander("ℹ️ Jak czytać sygnały MACD? (Kliknij, aby rozwinąć)"):
                st.markdown("""
                **Legenda:**
                * 🔵 **Linia Niebieska (MACD):** Pokazuje aktualny impet ceny. Reaguje szybko.
                * 🔴 **Linia Czerwona (Sygnał):** To średnia z linii niebieskiej. Reaguje wolniej.

                **Sygnały transakcyjne:**
                1.   **KUPUJ (Golden Cross):** Gdy **Niebieska** przecina Czerwoną od dołu i idzie w górę. Oznacza to, że cena nabiera rozpędu.
                2.   **SPRZEDAWAJ (Death Cross):** Gdy **Niebieska** przecina Czerwoną od góry i spada w dół. Oznacza to, że wzrosty słabną.
                """)

    # --- WYKRES RSI ---
    if "RSI" in df.columns:
        st.markdown("---")
        st.subheader("📉 Wskaźnik RSI")
        with st.container(border=True):
            fig_rsi = go.Figure()
            fig_rsi.add_hrect(y0=70, y1=100, fillcolor="rgba(244, 63, 94, 0.10)", line_width=0)
            fig_rsi.add_hrect(y0=0, y1=30, fillcolor="rgba(16, 185, 129, 0.10)", line_width=0)
            fig_rsi.add_trace(
                go.Scatter(x=df.index, y=df["RSI"], mode="lines", name="RSI", line=dict(color="#A78BFA", width=2.2))
            )

            # Poziome linie
            fig_rsi.add_hline(y=70, line_dash="dash", line_color="#F43F5E", annotation_text="Wykupienie (70)")
            fig_rsi.add_hline(y=30, line_dash="dash", line_color="#10B981", annotation_text="Wyprzedanie (30)")

            fig_rsi.update_layout(
                margin=dict(l=20, r=20, t=42, b=20),
                yaxis=dict(range=[0, 100]),
            )
            style_plotly_chart(
                fig_rsi,
                title=f"RSI dla {ticker}",
                height=300,
                hovermode="x unified",
            )
            st.plotly_chart(fig_rsi, use_container_width=True, theme=None, key="rsi_chart")

    # PORÓWNANIE STRATEGII: LUMP SUM vs DCA
    st.markdown("---")
    st.subheader("🕹️ Symulator Strategii: Jednorazowo (Lump Sum) vs Regularnie (DCA)")

    with st.container(border=True):
        col_sim1, col_sim2 = st.columns([1, 2.2])
        with col_sim1:
            investment = st.number_input(
                f"Łączny kapitał do zainwestowania ({currency}):",
                min_value=100,
                value=10000,
                step=500,
            )
            st.caption(
                "Porównuje jednorazowy zakup na początku okresu z równym podziałem kapitału "
                "na zakupy w pierwszym dniu sesyjnym każdego miesiąca."
            )

        if len(df) < 2:
            with col_sim2:
                st.error("Za mało danych do symulacji (wymagane min. 2 sesje).")
        else:
            backtester = SimpleBacktester(df, initial_capital=investment)
            res_dca = backtester.run_dca_comparison()
            with col_sim2:
                if not res_dca:
                    st.error("Nie udało się przeprowadzić symulacji dla podanych danych.")
                else:
                    m1, m2, m3 = st.columns(3)
                    m1.metric(
                        "Jednorazowo (Lump Sum)",
                        f"{res_dca['lump_sum_final']:,.2f} {currency}",
                        delta=f"{res_dca['lump_sum_roi']:+.2f}%",
                    )
                    m2.metric(
                        f"Regularnie DCA ({res_dca['months_count']} mies.)",
                        f"{res_dca['dca_final']:,.2f} {currency}",
                        delta=f"{res_dca['dca_roi']:+.2f}%",
                    )
                    diff_val = res_dca["lump_sum_final"] - res_dca["dca_final"]
                    winner = "Lump Sum" if diff_val >= 0 else "DCA"
                    m3.metric(
                        "Przewaga strategii",
                        winner,
                        delta=f"{abs(diff_val):,.2f} {currency}",
                        delta_color="off",
                    )

            if res_dca:
                curves = res_dca["curves_df"]
                fig_dca = go.Figure()
                fig_dca.add_trace(
                    go.Scatter(
                        x=curves.index,
                        y=curves["Jednorazowo (Lump Sum)"],
                        mode="lines",
                        name="Jednorazowo (Lump Sum)",
                        line=dict(color="#D4AF37", width=2.5),
                    )
                )
                fig_dca.add_trace(
                    go.Scatter(
                        x=curves.index,
                        y=curves["Regularnie (DCA)"],
                        mode="lines",
                        name=f"Regularnie (DCA, {res_dca['monthly_chunk']:,.0f} {currency}/mies.)",
                        line=dict(color="#10B981", width=2.5),
                    )
                )
                fig_dca.add_trace(
                    go.Scatter(
                        x=curves.index,
                        y=curves["Wpłacony kapitał (DCA)"],
                        mode="lines",
                        name="Wpłacony kapitał (DCA)",
                        line=dict(color="#F43F5E", width=1.6, dash="dash"),
                    )
                )
                fig_dca.update_layout(
                    margin=dict(l=20, r=20, t=20, b=20),
                    yaxis_title=currency,
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                style_plotly_chart(fig_dca, height=330, hovermode="x unified")
                st.plotly_chart(fig_dca, use_container_width=True, theme=None, key="lump_sum_vs_dca_chart")

    # NEWSY
    st.markdown("---")
    clean_ticker = ticker.replace(".WA", "")
    news_url = f"https://www.bankier.pl/gielda/notowania/akcje/{clean_ticker}/wiadomosci" if ticker.endswith(
        ".WA") else f"https://finance.yahoo.com/quote/{ticker}/news"
    source_name = "Bankier.pl" if ticker.endswith(".WA") else "Yahoo Finance"

    with st.container(border=True):
        st.info(f"Najnowsze wiadomości dla **{ticker}** znajdziesz w serwisie **{source_name}**.")
        st.link_button(f"🔗 Zobacz najnowsze newsy na {source_name}", news_url)

    # --- KALKULATOR UŚREDNIANIA CENY ---
    st.markdown("---")
    last_close_val = float(df["Close"].dropna().iloc[-1]) if not df["Close"].dropna().empty else 100.0
    with st.expander("🧮 Kalkulator uśredniania ceny (Ile dokupić?)", expanded=False):
        ac1, ac2, ac3, ac4 = st.columns(4)
        with ac1:
            avg_cur_qty = st.number_input(
                "Obecna liczba sztuk:",
                min_value=0.0,
                value=float(held_qty_total) if held_row_found else 10.0,
                step=1.0,
                format="%.4f",
                key=f"avg_qty_{ticker}",
            )
        with ac2:
            avg_cur_price = st.number_input(
                f"Obecna średnia ({currency}):",
                min_value=0.01,
                value=float(avg_buy_native) if (held_row_found and avg_buy_native > 0) else last_close_val,
                step=1.0,
                format="%.2f",
                key=f"avg_price_{ticker}",
            )
        with ac3:
            avg_budget = st.number_input(
                f"Planowana dopłata ({currency}):",
                min_value=0.0,
                value=1000.0,
                step=100.0,
                format="%.2f",
                key=f"avg_budget_{ticker}",
            )
        with ac4:
            avg_target = st.number_input(
                f"Cel średniej ({currency}, 0 = brak):",
                min_value=0.0,
                value=0.0,
                step=1.0,
                format="%.2f",
                key=f"avg_target_{ticker}",
            )

        avg_res = calculate_averaging_simulation(
            current_qty=avg_cur_qty,
            current_avg_price=avg_cur_price,
            current_market_price=last_close_val,
            added_budget_native=avg_budget,
            target_avg_price=avg_target if avg_target > 0 else None,
        )
        am1, am2, am3, am4 = st.columns(4)
        with am1:
            with st.container(border=True):
                st.metric("Kurs bieżący", f"{last_close_val:,.2f} {currency}")
        with am2:
            with st.container(border=True):
                st.metric(
                    "Nowa średnia cena",
                    f"{avg_res['new_avg_price']:,.2f} {currency}",
                    delta=f"{avg_res['new_avg_price'] - avg_cur_price:+,.2f} {currency}",
                    delta_color="inverse",
                )
        with am3:
            with st.container(border=True):
                st.metric(
                    "Nowa liczba sztuk",
                    f"{avg_res['new_total_qty']:,.4f}",
                    delta=f"+{avg_res['added_qty']:,.4f} szt.",
                    delta_color="off",
                )
        with am4:
            with st.container(border=True):
                st.metric(
                    "Ruch do wyjścia na 0%",
                    f"{avg_res['breakeven_move_pct']:+.2f}%",
                    help="O ile procent kurs musi się zmienić od obecnej ceny, aby osiągnąć nową średnią zakupu.",
                )

        if avg_target > 0:
            if avg_res["target_possible"]:
                st.success(
                    f"🎯 Aby zejść/dojść do średniej **{avg_target:,.2f} {currency}** po kursie **{last_close_val:,.2f} {currency}**, "
                    f"potrzebujesz dokupić **{avg_res['required_qty_for_target']:,.4f} szt.** "
                    f"(ok. **{avg_res['required_budget_for_target']:,.2f} {currency}**)."
                )
            else:
                st.warning(
                    f"⚠️ Cel **{avg_target:,.2f} {currency}** musi leżeć ściśle pomiędzy bieżącym kursem "
                    f"(**{last_close_val:,.2f}**) a obecną średnią (**{avg_cur_price:,.2f}**)."
                )


def _extract_div_yield_pct(info: dict) -> float | None:
    trailing_div = info.get("trailingAnnualDividendYield")
    raw_div = info.get("dividendYield")
    if trailing_div is not None:
        return float(trailing_div) * 100.0
    if raw_div is not None:
        val = float(raw_div)
        return val * 100.0 if val <= 0.5 else val
    return None


def _render_multi_comparator():
    st.markdown("#### ⚔️ Porównywarka 2–5 Aktywów obok siebie")
    st.caption(
        "Porównuje znormalizowaną stopę zwrotu (Start = 100), zmienność, wskaźnik Sharpe'a, "
        "maksymalne obsunięcie (Max Drawdown) oraz podstawowe mnożniki."
    )

    try:
        p_df = get_valued_portfolio()
        held_list = (
            sorted(
                {
                    str(t)
                    for t in p_df.loc[(p_df["source"] == "portfolio") & (p_df["quantity"] > 0), "ticker"].dropna()
                    if not str(t).startswith("#")
                }
            )
            if not p_df.empty
            else []
        )
    except Exception:
        held_list = []

    pool = sorted(set(held_list + saved_tickers + PREDEFINED_TICKERS))
    default_picks = [t for t in (held_list[:2] if len(held_list) >= 2 else ["AAPL", "MSFT", "CSPX.L"]) if t in pool][:3]
    if len(default_picks) < 2 and len(pool) >= 2:
        default_picks = pool[:2]

    with st.container(border=True):
        mc1, mc2, mc3 = st.columns([2, 1.4, 0.8])
        with mc1:
            picked = st.multiselect(
                "Wybierz 2–5 aktywów z listy:",
                options=pool,
                default=default_picks,
                max_selections=5,
                key="multi_cmp_select",
            )
        with mc2:
            extra_raw = st.text_input(
                "Dodatkowe tickery (po przecinku):",
                placeholder="np. IWDA.L, XTB.WA",
                key="multi_cmp_extra",
            )
        with mc3:
            cmp_period = st.selectbox(
                "Okres:",
                options=["3mo", "6mo", "1y", "2y", "5y"],
                index=2,
                key="multi_cmp_period",
            )

    extra_list = [x.strip().upper() for x in extra_raw.split(",") if x.strip()]
    compare_tickers = list(dict.fromkeys(picked + extra_list))[:5]

    if len(compare_tickers) < 2:
        st.info("💡 Wybierz co najmniej **2 aktywa** (maksymalnie 5), aby uruchomić porównanie.")
        return

    norm_series: dict[str, pd.Series] = {}
    summary_rows: list[dict] = []
    missing_tickers: list[str] = []

    with st.spinner("Pobieram dane do porównania..."):
        for tk in compare_tickers:
            t_df = fetcher.get_data(tk, period=cmp_period, interval="1d")
            if t_df.empty or "Close" not in t_df.columns or len(t_df["Close"].dropna()) < 2:
                missing_tickers.append(tk)
                continue
            closes = t_df["Close"].dropna()
            first_c = float(closes.iloc[0])
            if first_c == 0:
                missing_tickers.append(tk)
                continue
            norm_series[tk] = (closes / first_c) * 100.0

            an = StockAnalyzer(t_df)
            an.calculate_returns()
            risk = an.get_risk_metrics()
            info = fetcher.get_ticker_info(tk)
            total_ret = ((float(closes.iloc[-1]) / first_c) - 1.0) * 100.0
            ann_vol = float(an.df["Returns"].std() * (252 ** 0.5) * 100.0) if "Returns" in an.df.columns else 0.0
            sharpe = risk.get("sharpe_ratio")
            max_dd = risk.get("max_drawdown")
            pe = info.get("trailingPE")
            div_pct = _extract_div_yield_pct(info)

            summary_rows.append(
                {
                    "Ticker": tk,
                    "Waluta": info.get("currency", "---"),
                    "Zwrot (%)": total_ret,
                    "Zmienność r/r (%)": ann_vol,
                    "Sharpe": float(sharpe) if sharpe is not None else float("nan"),
                    "Max Drawdown (%)": float(max_dd) * 100.0 if max_dd is not None else float("nan"),
                    "P/E": float(pe) if pe is not None else float("nan"),
                    "Dywidenda (%)": float(div_pct) if div_pct is not None else float("nan"),
                }
            )

    if missing_tickers:
        st.warning(f"Nie udało się pobrać danych dla: {', '.join(missing_tickers)}")

    if len(norm_series) < 2:
        st.error("Za mało aktywów z poprawnymi danymi, aby wygenerować wykres porównawczy.")
        return

    with st.container(border=True):
        fig_multi = go.Figure()
        for idx, (tk, ser) in enumerate(norm_series.items()):
            fig_multi.add_trace(
                go.Scatter(
                    x=ser.index,
                    y=ser.values,
                    mode="lines",
                    name=tk,
                    line=dict(color=CHART_COLORS[idx % len(CHART_COLORS)], width=2.4),
                )
            )
        fig_multi.update_layout(
            xaxis_title="Data",
            yaxis_title="Wartość znormalizowana (Start = 100)",
            margin=dict(l=20, r=20, t=44, b=20),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        style_plotly_chart(
            fig_multi,
            title=f"Porównanie stopy zwrotu (Start = 100 · {cmp_period})",
            height=410,
            hovermode="x unified",
        )
        st.plotly_chart(fig_multi, use_container_width=True, theme=None, key="multi_compare_chart")

    st.markdown("##### 📋 Zestawienie metryk")
    sum_df = pd.DataFrame(summary_rows).sort_values("Zwrot (%)", ascending=False)
    sum_styled = apply_column_style(
        sum_df.style,
        style_signed_pnl,
        subset=["Zwrot (%)", "Max Drawdown (%)"],
    ).format(
        {
            "Zwrot (%)": "{:+.2f}%",
            "Zmienność r/r (%)": "{:.2f}%",
            "Sharpe": "{:.2f}",
            "Max Drawdown (%)": "{:.2f}%",
            "P/E": "{:.2f}",
            "Dywidenda (%)": "{:.2f}%",
        },
        na_rep="—",
    )
    st.dataframe(sum_styled, use_container_width=True, hide_index=True)


# --- GŁÓWNE ZAKŁADKI STRONY ---
tab_single, tab_compare = st.tabs(["🔎 Analiza Spółki", "⚔️ Porównanie Aktywów (2–5)"])

with tab_single:
    _render_single_analysis(df)

with tab_compare:
    _render_multi_comparator()