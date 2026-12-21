import io
from datetime import datetime, timedelta
from io import BytesIO

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from src.config import BASKET_1_STRATEGY, BASKET_2_STRATEGY, format_asset_name
from src.data import (
    clear_portfolio_caches,
    get_exchange_rate,
    get_historical_price,
    get_portfolio_history_6m,
    get_ticker_currency,
    get_valued_portfolio,
    render_sidebar_profile,
)
from src.database import PortfolioDB

st.set_page_config(page_title="Mój Portfel", layout="wide")
st.title("💼 Mój Portfel Inwestycyjny")
render_sidebar_profile()

db = PortfolioDB()

XTB_SUFFIX_MAP = {
    ".PL": ".WA",
    ".UK": ".L",
    ".US": "",
    ".FR": ".PA",
    ".NL": ".AS",
}


def normalize_xtb_ticker(raw_ticker: str) -> str:
    clean = str(raw_ticker).strip().upper()
    for src_suffix, dst_suffix in XTB_SUFFIX_MAP.items():
        if clean.endswith(src_suffix):
            return clean[: -len(src_suffix)] + dst_suffix
    return clean


# --- PANEL BOCZNY (DODAWANIE) ---
st.sidebar.header("Zarządzanie Portfelem")

mode = st.sidebar.radio(
    "Co chcesz dodać?",
    [
        "➕ Akcje / ETF / Krypto",
        "🏦 Obligacje (Skarbowe)",
        "🥇 Złoto (Gramy)",
        "🏦 Automat ETF",
        "📥 Import z XTB (CSV)",
    ],
)

# 1. AKCJE / ETF / KRYPTO
if mode == "➕ Akcje / ETF / Krypto":
    with st.sidebar.form("add_stock"):
        st.write("Dodaj aktywo giełdowe")
        ticker = st.text_input("Symbol (np. AAPL, BTC-USD)").upper().strip()
        qty = st.number_input("Ilość sztuk", min_value=0.00000001, format="%.8f")
        price_input = st.number_input("Cena zakupu (za 1 szt.)", min_value=0.01)
        buy_date = st.date_input("Data zakupu", datetime.now().date())
        is_pln = st.checkbox("Cena podana w PLN (przelicz na walutę notowania)", value=False)

        if st.form_submit_button("Zapisz"):
            if not ticker:
                st.error("Podaj symbol giełdowy!")
            else:
                native_curr, _ = get_ticker_currency(ticker)
                rate_date = buy_date if buy_date < datetime.now().date() else None
                fx_rate = get_exchange_rate(native_curr, "PLN", rate_date)

                if is_pln and native_curr != "PLN":
                    final_price = price_input / fx_rate
                else:
                    final_price = price_input

                stored_curr = native_curr if (is_pln or native_curr != "PLN") else "PLN"
                stored_fx = fx_rate if stored_curr != "PLN" else 1.0
                ts_str = buy_date.strftime("%Y-%m-%d 12:00:00")

                db.add_position(
                    ticker,
                    qty,
                    final_price,
                    timestamp=ts_str,
                    currency=stored_curr,
                    fx_rate=stored_fx,
                )
                clear_portfolio_caches()
                st.success(f"Dodano {ticker}!")
                st.rerun()

# 2. OBLIGACJE
elif mode == "🏦 Obligacje (Skarbowe)":
    st.sidebar.info("Obligacje o stałym oprocentowaniu.")
    with st.sidebar.form("add_bond"):
        name = st.text_input("Nazwa (np. EDO1034)", "EDO").upper().strip()
        interest = st.number_input("Oprocentowanie (%)", 0.0, 20.0, 6.0, step=0.1)
        amount = st.number_input("Zainwestowana Kwota (PLN)", min_value=100.0, step=100.0)
        buy_date = st.date_input("Data zakupu", datetime.now().date())
        maturity_date = st.date_input("Data Wykupu", datetime.now().date() + timedelta(days=365 * 10))
        bond_ticker = f"#OBLIGACJE_{name}_{interest}%_{maturity_date}"

        if st.form_submit_button("Dodaj Obligacje"):
            ts_str = buy_date.strftime("%Y-%m-%d 12:00:00")
            db.add_position(
                bond_ticker,
                1.0,
                amount,
                timestamp=ts_str,
                currency="PLN",
                fx_rate=1.0,
            )
            clear_portfolio_caches()
            st.success(f"Dodano {name}!")
            st.rerun()

# 3. ZŁOTO
elif mode == "🥇 Złoto (Gramy)":
    with st.sidebar.form("add_gold"):
        weight_g = st.number_input("Waga (Gramy)", min_value=1.0, step=1.0)
        buy_cost_total = st.number_input("Koszt całkowity (PLN)", min_value=1.0)
        buy_date = st.date_input("Data zakupu", datetime.now().date())
        if st.form_submit_button("Dodaj Złoto"):
            oz_qty = weight_g / 31.1034768
            price_per_oz_pln = buy_cost_total / oz_qty
            ts_str = buy_date.strftime("%Y-%m-%d 12:00:00")
            db.add_position(
                "GC=F",
                oz_qty,
                price_per_oz_pln,
                timestamp=ts_str,
                currency="PLN",
                fx_rate=1.0,
            )
            clear_portfolio_caches()
            st.success(f"Dodano {weight_g}g złota!")
            st.rerun()

# 4. AUTOMAT ETF (Z WSPARCIEM DLA 2 KOSZYKÓW)
elif mode == "🏦 Automat ETF":
    st.sidebar.markdown("---")
    st.sidebar.info("Symuluje zakup koszyka w wybranym dniu.")

    chosen_basket = st.sidebar.radio("Wybierz strategię ETF:", ["Koszyk 1 (Globalny)", "Koszyk 2 (Polska + EM)"])

    with st.sidebar.form("add_basket"):
        total_pln = st.number_input("Kwota do zainwestowania (PLN)", min_value=50.0, step=50.0)
        buy_date = st.date_input("Data zakupu", datetime.now().date())

        if st.form_submit_button("🚀 Kup Koszyk"):
            progress_bar = st.sidebar.progress(0)
            status_text = st.sidebar.empty()

            active_strategy = BASKET_1_STRATEGY if chosen_basket == "Koszyk 1 (Globalny)" else BASKET_2_STRATEGY
            total_tickers = len(active_strategy)
            is_historical = buy_date < datetime.now().date()
            ts_str = buy_date.strftime("%Y-%m-%d 12:00:00")
            added_count = 0

            for count, (ticker, weight) in enumerate(active_strategy.items(), start=1):
                status_text.write(f"Przetwarzam: {ticker}...")
                progress_bar.progress(count / total_tickers)

                target_pln = total_pln * weight
                try:
                    currency, price_scale = get_ticker_currency(ticker)
                    if is_historical:
                        raw_price = get_historical_price(ticker, buy_date)
                        if raw_price is None:
                            st.sidebar.error(f"Brak danych dla {ticker} na {buy_date}")
                            continue
                    else:
                        raw_price = yf.Ticker(ticker).fast_info.last_price

                    if not raw_price:
                        st.sidebar.error(f"Błąd ceny dla {ticker}")
                        continue

                    price_native = float(raw_price) * price_scale
                    fx_rate = get_exchange_rate(currency, "PLN", buy_date if is_historical else None)
                    price_in_pln = price_native * fx_rate
                    qty = target_pln / price_in_pln

                    db.add_position(
                        ticker,
                        qty,
                        price_native,
                        timestamp=ts_str,
                        currency=currency,
                        fx_rate=fx_rate,
                    )
                    added_count += 1
                except Exception as e:
                    st.sidebar.error(f"Błąd dla {ticker}: {e}")

            progress_bar.empty()
            if added_count > 0:
                clear_portfolio_caches()
                status_text.write("✅ Gotowe!")
                st.success(f"Zainwestowano w {added_count}/{total_tickers} pozycji z {chosen_basket}.")
                st.rerun()

# 5. IMPORT Z XTB (CSV)
elif mode == "📥 Import z XTB (CSV)":
    st.sidebar.markdown("---")
    st.sidebar.info("Wgraj plik CSV wygenerowany w XTB (Open Positions). System automatycznie pominie duplikaty!")

    uploaded_file = st.sidebar.file_uploader("Wybierz plik CSV", type=["csv"])

    if uploaded_file is not None:
        if st.sidebar.button("⚙️ Przetwórz i Dodaj"):
            with st.spinner("Czytam raport XTB..."):
                try:
                    content = uploaded_file.getvalue().decode("utf-8-sig")
                    lines = content.splitlines()

                    header_idx = -1
                    for i, line in enumerate(lines):
                        if line.startswith("Product,Instrument/Position,Ticker"):
                            header_idx = i
                            break

                    if header_idx == -1:
                        st.sidebar.error(
                            "Nie znaleziono odpowiedniej tabeli w pliku. Upewnij się, że to raport z XTB."
                        )
                    else:
                        xtb_df = pd.read_csv(io.StringIO("\n".join(lines[header_idx:])))
                        trades = xtb_df[xtb_df["Type"].isin(["BUY"])]

                        current_portfolio = db.get_portfolio(include_matured=True)
                        seen_positions: list[tuple[str, float, float, str]] = []
                        if not current_portfolio.empty:
                            for _, exist_row in current_portfolio.iterrows():
                                exist_ts = pd.to_datetime(exist_row.get("timestamp"), errors="coerce")
                                exist_date = exist_ts.strftime("%Y-%m-%d") if pd.notna(exist_ts) else ""
                                seen_positions.append(
                                    (
                                        str(exist_row["ticker"]),
                                        float(exist_row["quantity"]),
                                        float(exist_row["avg_price"]),
                                        exist_date,
                                    )
                                )

                        count_added = 0
                        count_skipped = 0

                        for _, row in trades.iterrows():
                            clean_ticker = normalize_xtb_ticker(row["Ticker"])
                            qty = pd.to_numeric(row["Volume"], errors="coerce")
                            price = pd.to_numeric(row["Open price"], errors="coerce")

                            if pd.isna(qty) or pd.isna(price) or not clean_ticker or clean_ticker == "NAN":
                                continue

                            open_time = pd.to_datetime(row.get("Open time"), errors="coerce")
                            trade_date_str = open_time.strftime("%Y-%m-%d") if pd.notna(open_time) else ""
                            ts_str = open_time.strftime("%Y-%m-%d %H:%M:%S") if pd.notna(open_time) else None

                            is_duplicate = False
                            for ex_t, ex_q, ex_p, ex_d in seen_positions:
                                if (
                                    ex_t == clean_ticker
                                    and abs(ex_q - float(qty)) < 0.000001
                                    and abs(ex_p - float(price)) < 0.000001
                                    and (not trade_date_str or not ex_d or ex_d == trade_date_str)
                                ):
                                    is_duplicate = True
                                    break

                            if is_duplicate:
                                count_skipped += 1
                                continue

                            currency, _ = get_ticker_currency(clean_ticker)
                            rate_date = open_time.date() if pd.notna(open_time) else None
                            fx_rate = get_exchange_rate(currency, "PLN", rate_date)

                            db.add_position(
                                clean_ticker,
                                float(qty),
                                float(price),
                                timestamp=ts_str,
                                currency=currency,
                                fx_rate=fx_rate,
                            )
                            seen_positions.append((clean_ticker, float(qty), float(price), trade_date_str))
                            count_added += 1

                        clear_portfolio_caches()
                        st.sidebar.success(
                            f"✅ Dodano {count_added} nowych transakcji (Pominięto {count_skipped} duplikatów)."
                        )
                        st.rerun()

                except Exception as e:
                    st.sidebar.error(f"Wystąpił błąd podczas analizy pliku: {e}")

# --- GŁÓWNA CZĘŚĆ (WYCENA ZE WSPÓLNEGO SERWISU) ---
df = get_valued_portfolio()

if df.empty:
    st.info("Portfel pusty. Dodaj coś po lewej!")
else:
    # Ostrzeżenie dla pozycji bez bieżącej wyceny rynkowej
    failed_df = df[~df["wycena_ok"]]
    if not failed_df.empty:
        failed_names = ", ".join(sorted(failed_df["ticker"].unique()))
        st.warning(f"⚠️ Nie udało się pobrać aktualnej ceny dla: {failed_names}. Użyto ceny zakupu.")

    # Bezpieczna obsługa wykupionych obligacji (archiwizacja zamiast automatycznego kasowania!)
    matured_df = df[df["is_matured"]]
    if not matured_df.empty:
        with st.container(border=True):
            st.warning(
                f"🏦 Wykryto {len(matured_df)} zapadłych serii obligacji "
                f"({', '.join(matured_df['Nazwa'].unique())}). "
                "Nie zostały one usunięte automatycznie, aby zachować historię wpłat."
            )
            if st.button("📦 Archiwizuj wykupione obligacje"):
                for pos_id in matured_df["id"].tolist():
                    db.mark_matured(int(pos_id))
                clear_portfolio_caches()
                st.success("Obligacje przeniesione do archiwum (wciąż widoczne w zakładce Historia).")
                st.rerun()

    df_grouped = (
        df.groupby("ticker")
        .agg(
            {
                "quantity": "sum",
                "Wartość (PLN)": "sum",
                "Koszt (PLN)": "sum",
                "Kategoria": "first",
                "Waluta": "first",
            }
        )
        .reset_index()
    )

    df_grouped["Zysk (PLN)"] = df_grouped["Wartość (PLN)"] - df_grouped["Koszt (PLN)"]
    df_grouped["Zysk (%)"] = df_grouped.apply(
        lambda r: (r["Zysk (PLN)"] / r["Koszt (PLN)"] * 100.0) if r["Koszt (PLN)"] > 0 else 0.0,
        axis=1,
    )
    df_grouped["Nazwa"] = df_grouped["ticker"].apply(format_asset_name)

    # --- KPI & KAFELKI ---
    st.markdown("### 📊 Podsumowanie Twojego Majątku")
    k1, k2, k3 = st.columns(3)
    with k1:
        with st.container(border=True):
            st.metric("Wartość Portfela", f"{df_grouped['Wartość (PLN)'].sum():,.2f} PLN")
    with k2:
        with st.container(border=True):
            calkowity_zysk = df_grouped["Zysk (PLN)"].sum()
            st.metric("Całkowity Zysk", f"{calkowity_zysk:+,.2f} PLN", delta_color="normal")
    with k3:
        with st.container(border=True):
            ilosc_pozycji = len(df_grouped)
            st.metric("Ilość Aktywów", f"{ilosc_pozycji}")

    # --- WYKRES HISTORYCZNY (CACHE + BATCH) ---
    st.markdown("---")
    st.subheader("📈 Trend Wartości Twojego Obecnego Składu (Ostatnie 6 miesięcy)")

    with st.container(border=True):
        with st.spinner("Przeliczam historyczną wycenę (w tym obligacje)..."):
            try:
                equities_tuple = tuple(
                    sorted(
                        (str(t), float(df[df["ticker"] == t]["quantity"].sum()))
                        for t in df["ticker"].unique()
                        if not str(t).startswith("#")
                    )
                )
                bond_rows = df[df["ticker"].str.startswith("#OBLIGACJE")]
                bonds_tuple = tuple(
                    (
                        str(row["ticker"]),
                        float(row["Koszt (PLN)"]),
                        str(row["timestamp"]) if pd.notna(row["timestamp"]) else "",
                    )
                    for _, row in bond_rows.iterrows()
                )

                portfolio_history = get_portfolio_history_6m(equities_tuple, bonds_tuple)

                if not portfolio_history.empty:
                    fig_hist = go.Figure()
                    fig_hist.add_trace(
                        go.Scatter(
                            x=portfolio_history.index,
                            y=portfolio_history.values,
                            mode="lines",
                            name="Wartość (PLN)",
                            line=dict(color="#D4AF37", width=3),
                        )
                    )
                    fig_hist.update_layout(
                        margin=dict(l=10, r=10, t=10, b=10),
                        height=300,
                        xaxis_title="",
                        yaxis_title="Wartość w PLN",
                        hovermode="x unified",
                        xaxis=dict(showgrid=False),
                        yaxis=dict(showgrid=True, gridcolor="rgba(255,255,255,0.1)"),
                    )
                    st.plotly_chart(
                        fig_hist,
                        use_container_width=True,
                        key="portfolio_hist_chart_final_with_bonds",
                    )
                else:
                    st.info("Brak wystarczających, płynnych danych do wyrysowania trendu.")
            except Exception as e:
                st.error(f"Szczegóły błędu: {e}")

    # --- WYKRESY KOŁOWE ---
    st.markdown("---")
    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
            st.subheader("📊 Struktura Portfela")
            fig1 = px.pie(df_grouped, values="Wartość (PLN)", names="Nazwa", hole=0.4)
            st.plotly_chart(fig1, use_container_width=True, key="wykres_struktura")
    with c2:
        with st.container(border=True):
            st.subheader("🛡️ Alokacja Ryzyka")
            color_map = {
                "📈 Akcje / ETF": "#636EFA",
                "🏦 Obligacje / Bezpieczne": "#00CC96",
                "🥇 Surowce / Złoto": "#FFD700",
                "🪙 Krypto": "#FFA15A",
            }
            fig2 = px.pie(
                df.groupby("Kategoria")["Wartość (PLN)"].sum().reset_index(),
                values="Wartość (PLN)",
                names="Kategoria",
                hole=0.4,
                color="Kategoria",
                color_discrete_map=color_map,
            )
            st.plotly_chart(fig2, use_container_width=True, key="wykres_alokacja")

    # --- DOLNA SEKCJA (RANKING + TABELA) ---
    st.markdown("---")
    col_left, col_right = st.columns([1, 2])

    with col_left:
        st.subheader("🏆 Liderzy i Maruderzy")
        with st.container(border=True):
            if len(df_grouped) > 1:
                best = df_grouped.sort_values(by="Zysk (%)", ascending=False).iloc[0]
                worst = df_grouped.sort_values(by="Zysk (%)", ascending=True).iloc[0]
                st.markdown("##### 🔥 Najlepszy wynik")
                st.metric(best["Nazwa"], f"{best['Wartość (PLN)']:,.2f} zł", f"{best['Zysk (%)']:+.2f}%")
                st.markdown("---")
                st.markdown("##### 🧊 Najsłabsze ogniwo")
                st.metric(worst["Nazwa"], f"{worst['Wartość (PLN)']:,.2f} zł", f"{worst['Zysk (%)']:+.2f}%")
            else:
                st.info("Dodaj więcej aktywów, aby zobaczyć ranking.")

    with col_right:
        st.subheader("📋 Szczegóły Portfela")
        with st.container(border=True):
            def color_profit(val):
                if isinstance(val, (int, float)):
                    if val > 0:
                        return "color: #00CC96; font-weight: bold;"
                    elif val < 0:
                        return "color: #EF553B; font-weight: bold;"
                return "color: gray;"

            display_df = df_grouped[
                ["Nazwa", "Kategoria", "Wartość (PLN)", "Zysk (PLN)", "Zysk (%)"]
            ].copy()
            try:
                styled_df = display_df.style.map(color_profit, subset=["Zysk (PLN)", "Zysk (%)"])
            except AttributeError:
                styled_df = display_df.style.applymap(color_profit, subset=["Zysk (PLN)", "Zysk (%)"])

            styled_df = styled_df.format(
                {
                    "Wartość (PLN)": "{:,.2f} zł",
                    "Zysk (PLN)": "{:+,.2f} zł",
                    "Zysk (%)": "{:+.2f}%",
                }
            )
            st.dataframe(styled_df, use_container_width=True, hide_index=True)

    # --- PANEL ZARZĄDZANIA ---
    st.markdown("---")
    with st.expander("🗑️ Zarządzanie (Usuwanie transakcji z bazy)"):
        st.write("Wybierz pozycję, aby trwale ją usunąć.")
        to_del = st.selectbox(
            "Wybierz transakcję (ID : Ticker):",
            df["id"].astype(str) + " : " + df["ticker"],
        )
        if st.button("Usuń wybraną pozycję"):
            db.delete_position(int(to_del.split(" : ")[0]))
            clear_portfolio_caches()
            st.success("Usunięto pomyślnie!")
            st.rerun()

    # --- EXPORT I SYMULATOR CZASU ---
    st.sidebar.markdown("---")
    st.sidebar.header("💾 Bezpieczeństwo")

    try:
        output = BytesIO()
        with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
            df_grouped.to_excel(writer, index=False, sheet_name="Portfel")
        excel_data = output.getvalue()
        st.sidebar.download_button(
            label="📥 Pobierz Portfel (.xlsx)",
            data=excel_data,
            file_name=f"portfel_backup_{datetime.now().strftime('%Y%m%d')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception:
        csv_data = df_grouped.to_csv(index=False).encode("utf-8")
        st.sidebar.download_button(
            label="📥 Pobierz Portfel (.csv)",
            data=csv_data,
            file_name=f"portfel_backup_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
        )

    st.sidebar.markdown("---")
    st.sidebar.header("🛠️ Symulator Czasu")
    with st.sidebar.expander("Zmiana daty zakupu"):
        options = {f"{row['ticker']} (ID: {row['id']})": row["id"] for _, row in df.iterrows()}
        if options:
            selected_option = st.selectbox("Wybierz pozycję do zmiany:", list(options.keys()))
            new_date = st.date_input("Ustaw datę zakupu na:", datetime.now().date() - timedelta(days=365))
            if st.button("🕒 Zmień datę i przelicz"):
                try:
                    position_id = options[selected_option]
                    new_timestamp = new_date.strftime("%Y-%m-%d 12:00:00")
                    db.update_timestamp(position_id, new_timestamp)
                    clear_portfolio_caches()
                    st.toast("Data zmieniona pomyślnie! Odświeżam...", icon="✅")
                    st.rerun()
                except Exception as e:
                    st.error(f"Wystąpił błąd: {e}")
        else:
            st.info("Brak pozycji do edycji.")
