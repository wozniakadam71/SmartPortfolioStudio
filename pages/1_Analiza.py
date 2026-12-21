import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# Import własnych modułów zapisanych w innych plikach
from src.config import PREDEFINED_TICKERS
from src.data import StockData, render_sidebar_profile
from src.analyzer import StockAnalyzer
from src.database import WatchlistDB
from src.backtester import SimpleBacktester
from src.ui import apply_app_theme, render_page_header, style_plotly_chart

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

# --- GŁÓWNY PANEL ---
company_name = ticker_info.get("longName") or ticker_info.get("shortName") or ticker
st.markdown(f"### {company_name}")
if ticker_info.get("website"):
    st.markdown(
        f"[{ticker_info['website']}]({ticker_info['website']}) • {ticker_info.get('sector', '')} • {ticker_info.get('industry', '')}"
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
    st.stop()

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