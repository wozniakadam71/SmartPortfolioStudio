import io
from datetime import datetime, timedelta
from io import BytesIO

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from src.bonds import (
    BOND_SPECS,
    build_bond_ladder,
    calculate_maturity_date,
    compare_bond_early_switch,
    evaluate_bond,
    get_upcoming_bond_events,
    suggest_bond_series,
)
from src.config import (
    DEFAULT_USER_NAME,
    DEFAULT_USER_ROLE,
    PORTFOLIO_BENCHMARKS,
    assign_category,
    format_asset_name,
)
from src.data import (
    clear_portfolio_caches,
    get_exchange_rate,
    get_historical_price,
    get_historical_prices_in_pln,
    get_macro_assumptions,
    get_nbp_rate_d_minus_1,
    get_ticker_currency,
    get_valued_portfolio,
    render_sidebar_profile,
)
from src.database import PortfolioDB
from src.performance import build_equity_curve, build_monthly_returns_table
from src.geo_xray import calculate_geo_xray
from src.report_generator import generate_investor_report_html
from src.taxes import ACCOUNT_OPTIONS
from src.xtb_importer import (
    filter_duplicate_xtb_rows,
    inspect_xlsx_structure,
    parse_xtb_csv_bytes,
    parse_xtb_excel_bytes,
)
from src.ui import (
    ASSET_COLOR_MAP,
    CHART_COLORS,
    CURRENCY_COLOR_MAP,
    apply_app_theme,
    apply_column_style,
    is_privacy_mode,
    mask_value,
    render_page_header,
    style_plotly_chart,
    style_signed_pnl,
)

st.set_page_config(page_title="Mój Portfel", layout="wide", page_icon="💼")
apply_app_theme()
render_page_header(
    "Mój Portfel Inwestycyjny",
    "Akcje, ETF-y, obligacje skarbowe, krzywa kapitału XIRR / TWR / PME oraz zarządzanie koszykami",
    badge="PORTFEL",
)
render_sidebar_profile()

db = PortfolioDB()


# --- PANEL BOCZNY (DODAWANIE) ---
st.sidebar.header("Zarządzanie Portfelem")

mode = st.sidebar.radio(
    "Co chcesz dodać?",
    [
        "➕ Akcje / ETF / Krypto",
        "💸 Sprzedaż (SELL)",
        "💰 Dywidenda",
        "🏦 Obligacje (Skarbowe)",
        "🥇 Złoto (Gramy)",
        "🏦 Automat ETF",
        "📥 Import z XTB (XLSX / CSV)",
    ],
)

# 1. AKCJE / KRYPTO (BUY)
if mode == "➕ Akcje / ETF / Krypto":
    with st.sidebar.form("add_stock"):
        st.write("Dodaj zakup aktywa giełdowego")
        ticker = st.text_input("Symbol (np. AAPL, BTC-USD)").upper().strip()
        qty = st.number_input("Ilość sztuk", min_value=0.00000001, format="%.8f")
        price_input = st.number_input("Cena zakupu (za 1 szt.)", min_value=0.01)
        fee_input = st.number_input("Prowizja (w walucie transakcji)", min_value=0.0, value=0.0, format="%.2f")
        account = st.selectbox("Konto maklerskie:", options=ACCOUNT_OPTIONS, index=0)
        buy_date = st.date_input("Data zakupu", datetime.now().date())
        is_pln = st.checkbox("Cena podana w PLN (przelicz na walutę notowania)", value=False)
        use_nbp = st.checkbox("Użyj oficjalnego kursu NBP (D-1) do PIT-38", value=False)

        if st.form_submit_button("Zapisz"):
            if not ticker:
                st.error("Podaj symbol giełdowy!")
            else:
                native_curr, _ = get_ticker_currency(ticker)
                rate_date = buy_date if buy_date < datetime.now().date() else None
                fx_rate = None
                if native_curr != "PLN" and use_nbp:
                    nbp_rate, _ = get_nbp_rate_d_minus_1(native_curr, buy_date)
                    fx_rate = nbp_rate
                if fx_rate is None:
                    fx_rate = get_exchange_rate(native_curr, "PLN", rate_date)

                if is_pln and native_curr != "PLN":
                    final_price = price_input / fx_rate
                    final_fee = fee_input / fx_rate
                else:
                    final_price = price_input
                    final_fee = fee_input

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
                    tx_type="BUY",
                    fee=final_fee,
                    account=account,
                )
                clear_portfolio_caches()
                st.success(f"Dodano zakup {ticker}!")
                st.rerun()

# 1B. SPRZEDAŻ (SELL)
elif mode == "💸 Sprzedaż (SELL)":
    current_valued = get_valued_portfolio()
    held_equities = (
        sorted(
            {
                str(t)
                for t in current_valued.loc[current_valued["source"] == "portfolio", "ticker"].dropna()
                if not str(t).startswith("#")
            }
        )
        if not current_valued.empty
        else []
    )
    with st.sidebar.form("add_sell_form"):
        st.write("Zarejestruj sprzedaż (FIFO)")
        chosen_held = st.selectbox(
            "Wybierz z posiadanych:",
            options=["(wpisz ręcznie)"] + held_equities,
            index=1 if held_equities else 0,
        )
        custom_sell_ticker = st.text_input("Lub wpisz symbol:", placeholder="np. AAPL").upper().strip()
        sell_ticker = custom_sell_ticker if custom_sell_ticker else (chosen_held if chosen_held != "(wpisz ręcznie)" else "")
        sell_qty = st.number_input("Ilość sprzedanych sztuk", min_value=0.00000001, value=1.0, format="%.8f")
        sell_price = st.number_input("Cena sprzedaży (za 1 szt.)", min_value=0.01, format="%.4f")
        sell_fee = st.number_input("Prowizja sprzedaży", min_value=0.0, value=0.0, format="%.2f")
        sell_account = st.selectbox("Konto:", options=ACCOUNT_OPTIONS, index=0)
        sell_date = st.date_input("Data sprzedaży", datetime.now().date())
        use_nbp_sell = st.checkbox("Użyj oficjalnego kursu NBP (D-1) do PIT-38", value=True)
        sell_notes = st.text_input("Notatka (opcjonalnie)")

        if st.form_submit_button("💾 Zapisz sprzedaż"):
            if not sell_ticker:
                st.error("Wybierz lub wpisz symbol spółki!")
            else:
                native_curr, _ = get_ticker_currency(sell_ticker)
                fx_rate = None
                if native_curr != "PLN" and use_nbp_sell:
                    nbp_rate, _ = get_nbp_rate_d_minus_1(native_curr, sell_date)
                    fx_rate = nbp_rate
                if fx_rate is None:
                    rate_date = sell_date if sell_date < datetime.now().date() else None
                    fx_rate = get_exchange_rate(native_curr, "PLN", rate_date)

                db.add_sell(
                    ticker=sell_ticker,
                    quantity=sell_qty,
                    price=sell_price,
                    timestamp=sell_date.strftime("%Y-%m-%d 12:00:00"),
                    currency=native_curr,
                    fx_rate=1.0 if native_curr == "PLN" else fx_rate,
                    fee=sell_fee,
                    account=sell_account,
                    notes=sell_notes,
                )
                clear_portfolio_caches()
                st.success(f"Zarejestrowano sprzedaż {sell_ticker} ({sell_qty:g} szt.)!")
                st.rerun()

# 1C. DYWIDENDA
elif mode == "💰 Dywidenda":
    current_valued = get_valued_portfolio()
    held_equities = (
        sorted(
            {
                str(t)
                for t in current_valued.loc[current_valued["source"] == "portfolio", "ticker"].dropna()
                if not str(t).startswith("#")
            }
        )
        if not current_valued.empty
        else []
    )
    with st.sidebar.form("add_dividend_form"):
        st.write("Zarejestruj otrzymaną dywidendę")
        chosen_div = st.selectbox(
            "Wybierz spółkę / ETF:",
            options=["(wpisz ręcznie)"] + held_equities,
            index=1 if held_equities else 0,
        )
        custom_div_ticker = st.text_input("Lub wpisz symbol:", placeholder="np. KO, XTB.WA").upper().strip()
        div_ticker = custom_div_ticker if custom_div_ticker else (chosen_div if chosen_div != "(wpisz ręcznie)" else "")
        div_curr = st.selectbox("Waluta dywidendy:", options=["USD", "PLN", "EUR", "GBP"], index=0)
        div_gross = st.number_input("Kwota BRUTTO", min_value=0.01, format="%.2f")
        div_wht = st.number_input(
            "Pobrany podatek u źródła (WHT)",
            min_value=0.0,
            value=0.0,
            format="%.2f",
            help="Np. 15% dla akcji USA z formularzem W-8BEN lub 19% dla spółek z GPW.",
        )
        div_account = st.selectbox("Konto:", options=ACCOUNT_OPTIONS, index=0)
        div_date = st.date_input("Data wypłaty", datetime.now().date())
        use_nbp_div = st.checkbox("Użyj kursu NBP (D-1) do PIT-38", value=True)
        div_notes = st.text_input("Notatka (opcjonalnie)")

        if st.form_submit_button("💾 Zapisz dywidendę"):
            if not div_ticker:
                st.error("Wybierz lub wpisz symbol spółki!")
            else:
                fx_rate = 1.0
                if div_curr != "PLN":
                    nbp_rate, _ = get_nbp_rate_d_minus_1(div_curr, div_date) if use_nbp_div else (None, None)
                    if nbp_rate is not None:
                        fx_rate = nbp_rate
                    else:
                        rate_date = div_date if div_date < datetime.now().date() else None
                        fx_rate = get_exchange_rate(div_curr, "PLN", rate_date)

                db.add_dividend(
                    ticker=div_ticker,
                    gross_amount=div_gross,
                    timestamp=div_date.strftime("%Y-%m-%d 12:00:00"),
                    currency=div_curr,
                    fx_rate=fx_rate,
                    tax_withheld=div_wht,
                    account=div_account,
                    notes=div_notes,
                )
                clear_portfolio_caches()
                st.success(f"Dodano dywidendę {div_ticker} ({div_gross:.2f} {div_curr} brutto)!")
                st.rerun()

# 2. OBLIGACJE SKARBOWE (OTS, ROR, DOR, TOS, COI, EDO)
elif mode == "🏦 Obligacje (Skarbowe)":
    bond_type = st.sidebar.selectbox(
        "Typ obligacji:",
        options=list(BOND_SPECS.keys()),
        format_func=lambda k: BOND_SPECS[k]["name"],
        key="bond_add_type",
    )
    spec = BOND_SPECS[bond_type]
    buy_date = st.sidebar.date_input(
        "Data zakupu",
        datetime.now().date(),
        key="bond_add_buy_date",
    )
    auto_maturity = calculate_maturity_date(buy_date, bond_type)
    auto_series = suggest_bond_series(bond_type, buy_date)

    with st.sidebar.form(f"add_bond_{bond_type}"):
        series = st.text_input("Seria (np. EDO1236)", value=auto_series).upper().strip()
        units = st.number_input("Liczba sztuk (1 szt. = 100 zł)", min_value=1, value=10, step=1)
        st.caption(
            f"Kwota inwestycji: **{units * 100:,.0f} PLN** | "
            f"Wykup: **{auto_maturity.strftime('%d.%m.%Y')}**"
        )
        first_rate = st.number_input(
            "Oprocentowanie 1. okresu (%)",
            min_value=0.0,
            max_value=25.0,
            value=float(spec["default_first_rate"]),
            step=0.05,
            format="%.2f",
        )
        if spec["rate_mode"] in ("cpi", "nbp"):
            margin_label = (
                "Marża ponad inflację CPI (%)"
                if spec["rate_mode"] == "cpi"
                else "Marża ponad stopę NBP (%)"
            )
            margin = st.number_input(
                margin_label,
                min_value=0.0,
                max_value=10.0,
                value=float(spec["default_margin"]),
                step=0.05,
                format="%.2f",
            )
        else:
            margin = 0.0

        early_fee = st.number_input(
            "Opłata za wcześniejszy wykup (zł / szt.)",
            min_value=0.0,
            max_value=20.0,
            value=float(spec["default_early_fee"]),
            step=0.10,
            format="%.2f",
            help="Dla OTS wcześniejszy wykup oznacza utratę narosłych odsetek.",
        )
        notes = st.text_input("Notatka (opcjonalnie)", placeholder="np. PKO BP")

        if st.form_submit_button("Dodaj Obligacje"):
            if not series:
                st.error("Podaj nazwę serii obligacji!")
            else:
                db.add_bond(
                    series=series,
                    bond_type=bond_type,
                    units=units,
                    purchase_date=buy_date.isoformat(),
                    maturity_date=auto_maturity.isoformat(),
                    first_rate=first_rate,
                    margin=margin,
                    early_redemption_fee=early_fee,
                    status="ACTIVE",
                    notes=notes,
                )
                clear_portfolio_caches()
                st.success(f"Dodano serię {series} ({units} szt.)!")
                st.rerun()

# 3. ZŁOTO
elif mode == "🥇 Złoto (Gramy)":
    with st.sidebar.form("add_gold"):
        weight_g = st.number_input("Waga (Gramy)", min_value=0.1, value=1.0, step=0.5)
        buy_cost_total = st.number_input(
            "Koszt całkowity (PLN, 0 = prezent / darowizna)",
            min_value=0.0,
            value=0.0,
            step=100.0,
        )
        buy_date = st.date_input("Data zakupu / otrzymania", datetime.now().date())
        if st.form_submit_button("Dodaj Złoto"):
            oz_qty = weight_g / 31.1034768
            price_per_oz_pln = (buy_cost_total / oz_qty) if buy_cost_total > 0 else 0.0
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

# 4. AUTOMAT ETF (WŁASNE KOSZYKI Z BAZY)
elif mode == "🏦 Automat ETF":
    st.sidebar.markdown("---")
    saved_baskets = db.get_baskets()
    if not saved_baskets:
        st.sidebar.info("Brak zapisanych koszyków. Utwórz własny koszyk w zakładce **⚙️ Koszyki i Ustawienia**.")
    else:
        st.sidebar.info("Kupuje cały koszyk według zapisanych wag (edycja w zakładce **⚙️ Koszyki i Ustawienia**).")
        basket_map = {b["name"]: b["items"] for b in saved_baskets}
        chosen_basket = st.sidebar.radio("Wybierz koszyk ETF:", list(basket_map.keys()))
        active_strategy = basket_map[chosen_basket]
        st.sidebar.caption(
            "Skład: " + ", ".join(f"{t} ({w * 100:.0f}%)" for t, w in active_strategy.items())
        )

        with st.sidebar.form("add_basket"):
            total_pln = st.number_input("Kwota do zainwestowania (PLN)", min_value=50.0, step=50.0)
            buy_date = st.date_input("Data zakupu", datetime.now().date())
            basket_acc = st.selectbox("Konto:", options=ACCOUNT_OPTIONS, index=0)

            if st.form_submit_button("🚀 Kup Koszyk"):
                progress_bar = st.sidebar.progress(0)
                status_text = st.sidebar.empty()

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
                            tx_type="BUY",
                            account=basket_acc,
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

# 5. IMPORT Z XTB (XLSX / CSV)
elif mode == "📥 Import z XTB (XLSX / CSV)":
    st.sidebar.markdown("---")
    st.sidebar.info(
        "Wgraj raport z XTB:\n"
        "• **`.xlsx`** — OPEN POSITION, CLOSED POSITION HISTORY (`BUY`+`SELL`) oraz CASH OPERATION HISTORY (dywidendy + WHT)\n"
        "• **`.csv`** — Open Positions (`BUY`).\n\n"
        "Duplikaty zostaną automatycznie pominięte!"
    )

    uploaded_file = st.sidebar.file_uploader("Wybierz plik XTB", type=["xlsx", "csv"])
    imp_account = st.sidebar.selectbox("Przypisz do konta:", options=ACCOUNT_OPTIONS, index=0, key="xtb_imp_acc")
    imp_use_nbp = st.sidebar.checkbox("Pobierz kursy NBP (D-1) dla walut obcych", value=False, key="xtb_imp_nbp")

    if uploaded_file is not None:
        raw_bytes = uploaded_file.getvalue()
        fname = uploaded_file.name.lower()
        parsed_rows = None
        parse_err = None
        try:
            if fname.endswith(".xlsx"):
                parsed_rows = parse_xtb_excel_bytes(raw_bytes)
            else:
                parsed_rows = parse_xtb_csv_bytes(raw_bytes)
        except Exception as e:
            parse_err = str(e)

        if parse_err:
            st.sidebar.error(f"Błąd odczytu pliku: {parse_err}")
        elif parsed_rows is not None:
            new_rows, skipped_count = filter_duplicate_xtb_rows(
                parsed_rows, db.get_portfolio(include_matured=True)
            )
            n_buy = sum(1 for r in new_rows if r["tx_type"] == "BUY")
            n_sell = sum(1 for r in new_rows if r["tx_type"] == "SELL")
            n_div = sum(1 for r in new_rows if r["tx_type"] == "DIVIDEND")

            if len(parsed_rows) == 0:
                st.sidebar.warning(
                    "Nie wykryto transakcji w tym pliku XTB. "
                    "To nie oznacza duplikatów — prawdopodobnie raport ma inne nazwy arkuszy lub kolumn."
                )
                if fname.endswith(".xlsx"):
                    try:
                        diag = inspect_xlsx_structure(raw_bytes)
                        with st.sidebar.expander("🔍 Wykryte arkusze i nagłówki"):
                            for d in diag:
                                st.markdown(f"**{d['sheet']}** ({d['row_count']} wierszy)")
                                for sh in d["sample_headers"]:
                                    st.caption(sh)
                    except Exception:
                        pass
            else:
                st.sidebar.success(
                    f"Nowe: **{len(new_rows)}** (`BUY`: {n_buy}, `SELL`: {n_sell}, `DIV`: {n_div})\n\n"
                    f"Pominięte duplikaty: **{skipped_count}**"
                )

            if new_rows:
                with st.sidebar.expander("👀 Podgląd nowych operacji"):
                    prev_df = pd.DataFrame(new_rows)[["tx_type", "ticker", "quantity", "price", "timestamp"]]
                    st.dataframe(prev_df, use_container_width=True, hide_index=True)

                if st.sidebar.button("✅ Zapisz zaimportowane operacje", key="xtb_imp_save"):
                    imp_err = None
                    saved_count = 0
                    with st.spinner("Zapisuję operacje i przeliczam kursy FX..."):
                        try:
                            for item in new_rows:
                                tk_symbol = str(item["ticker"])
                                currency, _ = get_ticker_currency(tk_symbol)
                                ts_str = item.get("timestamp")
                                rate_date = pd.to_datetime(ts_str).date() if ts_str else None
                                fx_rate = 1.0
                                if currency != "PLN":
                                    if imp_use_nbp and rate_date is not None:
                                        nbp_r, _ = get_nbp_rate_d_minus_1(currency, rate_date)
                                        fx_rate = nbp_r if nbp_r is not None else get_exchange_rate(currency, "PLN", rate_date)
                                    else:
                                        fx_rate = get_exchange_rate(currency, "PLN", rate_date)

                                tx_type = item["tx_type"]
                                if tx_type == "SELL":
                                    db.add_sell(
                                        ticker=tk_symbol,
                                        quantity=float(item["quantity"]),
                                        price=float(item["price"]),
                                        timestamp=ts_str,
                                        currency=currency,
                                        fx_rate=fx_rate,
                                        fee=float(item.get("fee") or 0.0),
                                        account=imp_account,
                                    )
                                elif tx_type == "DIVIDEND":
                                    db.add_dividend(
                                        ticker=tk_symbol,
                                        gross_amount=float(item["price"]),
                                        timestamp=ts_str,
                                        currency=currency,
                                        fx_rate=fx_rate,
                                        tax_withheld=float(item.get("tax_withheld") or 0.0),
                                        account=imp_account,
                                    )
                                else:
                                    db.add_position(
                                        ticker=tk_symbol,
                                        quantity=float(item["quantity"]),
                                        price=float(item["price"]),
                                        timestamp=ts_str,
                                        currency=currency,
                                        fx_rate=fx_rate,
                                        tx_type="BUY",
                                        fee=float(item.get("fee") or 0.0),
                                        account=imp_account,
                                    )
                                saved_count += 1
                        except Exception as e:
                            imp_err = str(e)

                    if imp_err:
                        st.sidebar.error(f"Błąd zapisu: {imp_err}")
                    else:
                        clear_portfolio_caches()
                        st.sidebar.success(f"✅ Zaimportowano {saved_count} operacji!")
                        st.rerun()

# --- WSPÓLNE DANE ---
df = get_valued_portfolio()
forecast_cpi, forecast_nbp = get_macro_assumptions()

perf_for_report = None
geo_xray_res = calculate_geo_xray(df) if not df.empty else None
bonds_eval_rows_for_report: list[dict] = []
events_for_report = pd.DataFrame()

tab_overview, tab_bonds, tab_settings = st.tabs(
    ["📊 Przegląd Portfela", "🏦 Obligacje Skarbowe", "⚙️ Koszyki i Ustawienia"]
)

# ==========================================
# ZAKŁADKA 1: PRZEGLĄD PORTFELA
# ==========================================
with tab_overview:
    if df.empty:
        st.info("Portfel pusty. Dodaj coś po lewej!")
    else:
        failed_df = df[~df["wycena_ok"]]
        if not failed_df.empty:
            failed_names = ", ".join(sorted(failed_df["ticker"].unique()))
            st.warning(f"⚠️ Nie udało się pobrać aktualnej ceny dla: {failed_names}. Użyto ceny zakupu.")

        matured_df = df[df["is_matured"]]
        if not matured_df.empty:
            with st.container(border=True):
                st.warning(
                    f"🏦 Wykryto {len(matured_df)} zapadłych serii obligacji "
                    f"({', '.join(matured_df['Nazwa'].unique())}). "
                    "Nie zostały one usunięte automatycznie, aby zachować historię wpłat."
                )
                if st.button("📦 Archiwizuj wykupione obligacje"):
                    for _, m_row in matured_df.iterrows():
                        if m_row.get("source") == "bonds":
                            db.mark_bond_status(int(m_row["id"]), "MATURED")
                        else:
                            db.mark_matured(int(m_row["id"]))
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

        def _pretty_grouped_name(t: str) -> str:
            if t.startswith("#BOND:"):
                return f"Obligacje {t.split(':', 1)[1]}"
            return format_asset_name(t)

        df_grouped["Nazwa"] = df_grouped["ticker"].apply(_pretty_grouped_name)

        # --- KPI & KAFELKI ---
        priv_port = is_privacy_mode()
        if priv_port:
            st.info("🙈 Tryb prywatności aktywny — kwoty majątku w PLN są ukryte (procenty i wagi pozostają widoczne).")

        st.markdown("### 📊 Podsumowanie Twojego Majątku")
        k1, k2, k3 = st.columns(3)
        with k1:
            with st.container(border=True):
                st.metric(
                    "Wartość Portfela",
                    mask_value(f"{df_grouped['Wartość (PLN)'].sum():,.2f} PLN", priv_port, "•••• PLN"),
                )
        with k2:
            with st.container(border=True):
                calkowity_zysk = df_grouped["Zysk (PLN)"].sum()
                st.metric(
                    "Całkowity Zysk",
                    mask_value(f"{calkowity_zysk:+,.2f} PLN", priv_port, "•••• PLN"),
                    delta_color="normal",
                )
        with k3:
            with st.container(border=True):
                ilosc_pozycji = len(df_grouped)
                st.metric("Ilość Aktywów", f"{ilosc_pozycji}")

        # --- PRAWDZIWA KRZYWA KAPITAŁU + XIRR / TWR / BENCHMARK ---
        st.markdown("---")
        st.subheader("📈 Prawdziwa Krzywa Kapitału i Efektywność Portfela")

        with st.container(border=True):
            ctrl_r, ctrl_b, ctrl_m = st.columns([1.2, 1.3, 1.2])
            with ctrl_r:
                range_choice = st.radio(
                    "Zakres:",
                    ["3M", "6M", "1R", "YTD", "MAX"],
                    index=4,
                    horizontal=True,
                    key="curve_range",
                )
            with ctrl_b:
                bench_label = st.selectbox(
                    "Benchmark (PME w PLN):",
                    options=list(PORTFOLIO_BENCHMARKS.keys()),
                    index=1,
                    key="curve_bench",
                )
                bench_ticker = PORTFOLIO_BENCHMARKS[bench_label]
            with ctrl_m:
                chart_mode = st.radio(
                    "Widok wykresu:",
                    ["Wartość (PLN)", "Zwrot TWR (%)", "Drawdown (%)"],
                    horizontal=True,
                    key="curve_mode",
                )

            perf = None
            perf_error = None
            with st.spinner("Buduję dzienną krzywą kapitału (uwzględnia daty zakupu, sprzedaże, dywidendy, FX i obligacje)..."):
                try:
                    raw_tx_df = db.get_portfolio(include_matured=False)
                    if not raw_tx_df.empty:
                        curve_market_df = raw_tx_df.copy()
                        curve_costs = []
                        curve_fx = []
                        for _, r_tx in curve_market_df.iterrows():
                            t_tx = str(r_tx["ticker"])
                            q_tx = float(r_tx["quantity"])
                            p_tx = float(r_tx["avg_price"])
                            f_tx = float(r_tx.get("fee") or 0.0)
                            w_tx = float(r_tx.get("tax_withheld") or 0.0)
                            tx_kind = str(r_tx.get("tx_type") or "BUY").upper()
                            c_raw = r_tx.get("currency")
                            fx_raw = r_tx.get("fx_rate")
                            ts_raw = r_tx.get("timestamp")
                            if pd.notna(c_raw) and str(c_raw).strip():
                                c_tx = str(c_raw).strip().upper()
                            elif t_tx == "GC=F" and p_tx > 6000:
                                c_tx = "PLN"
                            else:
                                c_tx, _ = get_ticker_currency(t_tx)
                            if c_tx == "PLN":
                                fx_val = 1.0
                            elif pd.notna(fx_raw) and float(fx_raw) > 0:
                                fx_val = float(fx_raw)
                            else:
                                d_tx = pd.to_datetime(ts_raw).date() if pd.notna(ts_raw) else None
                                fx_val = get_exchange_rate(c_tx, "PLN", d_tx)
                            curve_fx.append(fx_val)
                            if tx_kind == "SELL":
                                curve_costs.append(max(0.0, (q_tx * p_tx - f_tx) * fx_val))
                            elif tx_kind == "DIVIDEND":
                                curve_costs.append(max(0.0, (q_tx * p_tx - w_tx) * fx_val))
                            else:
                                curve_costs.append((q_tx * p_tx + f_tx) * fx_val)
                        curve_market_df["fx_to_pln"] = curve_fx
                        curve_market_df["Koszt (PLN)"] = curve_costs
                    else:
                        curve_market_df = pd.DataFrame()

                    active_bonds_df = db.get_bonds(include_inactive=False)

                    date_candidates = []
                    if not curve_market_df.empty:
                        parsed_m = pd.to_datetime(curve_market_df["timestamp"], errors="coerce").dropna()
                        if not parsed_m.empty:
                            date_candidates.append(parsed_m.min().date())
                    if not active_bonds_df.empty:
                        parsed_b = pd.to_datetime(active_bonds_df["purchase_date"], errors="coerce").dropna()
                        if not parsed_b.empty:
                            date_candidates.append(parsed_b.min().date())

                    earliest_dt = min(date_candidates) if date_candidates else datetime.now().date()
                    portfolio_tickers = sorted(
                        {
                            str(t)
                            for t in curve_market_df["ticker"].dropna()
                            if not str(t).startswith("#")
                        }
                    ) if not curve_market_df.empty else []

                    # Osobne klucze cache dla portfela i benchmarku — zmiana benchmarku nie pobiera ponownie całego portfela
                    prices_pln = get_historical_prices_in_pln(
                        tuple(portfolio_tickers),
                        earliest_dt.isoformat(),
                    )
                    bench_series = None
                    if bench_ticker:
                        bench_df = get_historical_prices_in_pln(
                            (bench_ticker,),
                            earliest_dt.isoformat(),
                        )
                        if not bench_df.empty and bench_ticker in bench_df.columns:
                            bench_series = bench_df[bench_ticker]

                    perf = build_equity_curve(
                        market_positions=curve_market_df,
                        bonds_df=active_bonds_df,
                        price_history_pln=prices_pln,
                        benchmark_series_pln=bench_series,
                        forecast_cpi=forecast_cpi,
                        forecast_nbp=forecast_nbp,
                    )
                except Exception as e:
                    perf_error = str(e)

            if perf_error:
                st.error(f"Szczegóły błędu: {perf_error}")
            elif perf is not None:
                perf_for_report = perf
                # --- KPI EFEKTYWNOŚCI ---
                p1, p2, p3, p4 = st.columns(4)
                with p1:
                    xirr_str = f"{perf['xirr'] * 100:+.2f}%" if perf["xirr"] is not None else "---"
                    st.metric(
                        "XIRR (rocznie)",
                        xirr_str,
                        help="Roczny zwrot ważony kapitałem — uwzględnia dokładne terminy wpłat.",
                    )
                    if perf["days_span"] < 30:
                        st.caption("ℹ️ Krótka historia (< 30 dni) może zniekształcać wynik roczny.")
                with p2:
                    st.metric(
                        "TWR (cały okres)",
                        f"{perf['twr'] * 100:+.2f}%",
                        help="Zwrot ważony czasem — niezależny od wielkości i terminów dopłat.",
                    )
                with p3:
                    st.metric(
                        "Max Drawdown",
                        f"{perf['max_drawdown'] * 100:.2f}%",
                        help="Największe obsunięcie wartości portfela od szczytu (na krzywej TWR).",
                    )
                with p4:
                    if bench_ticker and perf["benchmark_final_value"] is not None:
                        diff_pln = perf["final_value"] - perf["benchmark_final_value"]
                        alpha_pp = (
                            (perf["twr"] - perf["benchmark_twr"]) * 100.0
                            if perf["benchmark_twr"] is not None
                            else None
                        )
                        st.metric(
                            f"vs {bench_label}",
                            f"{diff_pln:+,.0f} zł",
                            delta=f"{alpha_pp:+.2f} pkt % (TWR)" if alpha_pp is not None else None,
                            help="Różnica wartości końcowej względem identycznych wpłat w benchmark w tych samych dniach.",
                        )
                    else:
                        st.metric("Wpłacony kapitał", f"{perf['total_invested']:,.2f} zł")

                # --- FILTROWANIE OKRESU ---
                hist_view = perf["history_df"].copy()
                if not hist_view.empty:
                    end_ts = hist_view.index.max()
                    if range_choice == "3M":
                        start_cut = end_ts - pd.Timedelta(days=90)
                    elif range_choice == "6M":
                        start_cut = end_ts - pd.Timedelta(days=180)
                    elif range_choice == "1R":
                        start_cut = end_ts - pd.Timedelta(days=365)
                    elif range_choice == "YTD":
                        start_cut = pd.Timestamp(year=end_ts.year, month=1, day=1)
                    else:
                        start_cut = hist_view.index.min()

                    hist_view = hist_view[hist_view.index >= start_cut].copy()

                if not hist_view.empty:
                    fig_hist = go.Figure()
                    if chart_mode == "Wartość (PLN)":
                        s_port = hist_view["Wartość Portfela (PLN)"].dropna()
                        fig_hist.add_trace(
                            go.Scatter(
                                x=s_port.index,
                                y=s_port.values,
                                mode="lines",
                                name="Wartość Portfela (PLN)",
                                fill="tozeroy",
                                fillcolor="rgba(16, 185, 129, 0.12)",
                                line=dict(color="#10B981", width=2.8),
                            )
                        )
                        s_cap = hist_view["Wpłacony Kapitał (PLN)"].dropna()
                        fig_hist.add_trace(
                            go.Scatter(
                                x=s_cap.index,
                                y=s_cap.values,
                                mode="lines",
                                name="Wpłacony Kapitał (PLN)",
                                line=dict(color="#F43F5E", width=2, dash="dash"),
                            )
                        )
                        if bench_ticker and hist_view["Benchmark (PLN)"].notna().any():
                            s_bench = hist_view["Benchmark (PLN)"].dropna()
                            fig_hist.add_trace(
                                go.Scatter(
                                    x=s_bench.index,
                                    y=s_bench.values,
                                    mode="lines",
                                    name=f"Symulacja {bench_label}",
                                    line=dict(color="#3B82F6", width=2, dash="dot"),
                                )
                            )
                        y_title = "Wartość w PLN"
                    elif chart_mode == "Drawdown (%)":
                        s_dd = hist_view["Drawdown (%)"].dropna()
                        if not s_dd.empty:
                            fig_hist.add_trace(
                                go.Scatter(
                                    x=s_dd.index,
                                    y=s_dd.values,
                                    mode="lines",
                                    name="Twój Portfel (Drawdown %)",
                                    fill="tozeroy",
                                    fillcolor="rgba(244, 63, 94, 0.22)",
                                    line=dict(color="#F43F5E", width=2.4),
                                )
                            )
                        if bench_ticker and "Benchmark Drawdown (%)" in hist_view.columns and hist_view["Benchmark Drawdown (%)"].notna().any():
                            sb_dd = hist_view["Benchmark Drawdown (%)"].dropna()
                            if not sb_dd.empty:
                                fig_hist.add_trace(
                                    go.Scatter(
                                        x=sb_dd.index,
                                        y=sb_dd.values,
                                        mode="lines",
                                        name=f"{bench_label} (Drawdown %)",
                                        line=dict(color="#3B82F6", width=2, dash="dash"),
                                    )
                                )
                        y_title = "Obsunięcie od szczytu (%)"
                    else:
                        port_w = (1.0 + (hist_view["TWR (%)"] / 100.0)).dropna()
                        if not port_w.empty:
                            base_p = float(port_w.iloc[0]) if float(port_w.iloc[0]) > 0 else 1.0
                            rebased_port_twr = ((port_w / base_p) - 1.0) * 100.0
                            fig_hist.add_trace(
                                go.Scatter(
                                    x=rebased_port_twr.index,
                                    y=rebased_port_twr.values,
                                    mode="lines",
                                    name="Twój Portfel (TWR %)",
                                    line=dict(color="#10B981", width=2.8),
                                )
                            )
                        if bench_ticker and hist_view["Benchmark TWR (%)"].notna().any():
                            b_w = (1.0 + (hist_view["Benchmark TWR (%)"] / 100.0)).dropna()
                            if not b_w.empty and float(b_w.iloc[0]) > 0:
                                rebased_b = ((b_w / float(b_w.iloc[0])) - 1.0) * 100.0
                                fig_hist.add_trace(
                                    go.Scatter(
                                        x=rebased_b.index,
                                        y=rebased_b.values,
                                        mode="lines",
                                        name=f"{bench_label} (%)",
                                        line=dict(color="#3B82F6", width=2, dash="dash"),
                                    )
                                )
                        y_title = "Stopa zwrotu (%)"

                    fig_hist.update_layout(
                        margin=dict(l=10, r=10, t=10, b=10),
                        xaxis_title="",
                        yaxis_title=y_title,
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    )
                    style_plotly_chart(fig_hist, height=370, hovermode="x unified")
                    chart_key = f"equity_curve_{chart_mode}_{bench_label}_{range_choice}"
                    st.plotly_chart(
                        fig_hist,
                        use_container_width=True,
                        theme=None,
                        key=chart_key,
                    )

                    with st.expander("📆 Miesięczna tabela stóp zwrotu (TWR %)", expanded=False):
                        monthly_df = build_monthly_returns_table(perf["history_df"])
                        if monthly_df.empty:
                            st.info("Za mało danych do wyliczenia miesięcznej tabeli stóp zwrotu.")
                        else:
                            month_cols = [c for c in monthly_df.columns if c != "Rok"]
                            fmt_map = {c: "{:+.2f}%" for c in month_cols}
                            m_styled = apply_column_style(
                                monthly_df.style,
                                style_signed_pnl,
                                subset=month_cols,
                            ).format(fmt_map, na_rep="—")
                            st.dataframe(m_styled, use_container_width=True, hide_index=True)
                else:
                    st.info("Brak danych dla wybranego zakresu czasowego.")

        # --- WYKRESY KOŁOWE ---
        st.markdown("---")
        c1, c2 = st.columns(2)
        with c1:
            with st.container(border=True):
                st.subheader("📊 Struktura Portfela")
                fig1 = px.pie(
                    df_grouped,
                    values="Wartość (PLN)",
                    names="Nazwa",
                    hole=0.52,
                    color_discrete_sequence=CHART_COLORS,
                )
                fig1.update_layout(
                    margin=dict(l=10, r=10, t=10, b=10),
                    legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
                )
                style_plotly_chart(fig1, height=340, is_pie=True)
                st.plotly_chart(fig1, use_container_width=True, theme=None, key="wykres_struktura")
        with c2:
            with st.container(border=True):
                st.subheader("🛡️ Alokacja Ryzyka")
                fig2 = px.pie(
                    df.groupby("Kategoria")["Wartość (PLN)"].sum().reset_index(),
                    values="Wartość (PLN)",
                    names="Kategoria",
                    hole=0.52,
                    color="Kategoria",
                    color_discrete_map=ASSET_COLOR_MAP,
                )
                fig2.update_layout(
                    margin=dict(l=10, r=10, t=10, b=10),
                    legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
                )
                style_plotly_chart(fig2, height=340, is_pie=True)
                st.plotly_chart(fig2, use_container_width=True, theme=None, key="wykres_alokacja")

        # --- MAPA PORTFELA (TREEMAP) + EKSPOZYCJA WALUTOWA ---
        col_tree, col_fx = st.columns([1.65, 1])
        with col_tree:
            with st.container(border=True):
                st.subheader("🗺️ Mapa Portfela (Treemap)")
                df_tree = df_grouped[df_grouped["Wartość (PLN)"] > 0].copy()
                if df_tree.empty:
                    st.info("Brak aktywów do wyświetlenia na mapie.")
                else:
                    q95 = float(df_tree["Zysk (%)"].abs().quantile(0.95)) if not df_tree["Zysk (%)"].isna().all() else 15.0
                    max_abs = max(15.0, q95)
                    fig_tree = px.treemap(
                        df_tree,
                        path=[px.Constant("Portfel"), "Kategoria", "Nazwa"],
                        values="Wartość (PLN)",
                        color="Zysk (%)",
                        custom_data=["Zysk (%)"],
                        color_continuous_scale=["#F43F5E", "#1E293B", "#10B981"],
                        color_continuous_midpoint=0.0,
                        range_color=[-max_abs, max_abs],
                    )
                    if priv_port:
                        t_template = "<b>%{label}</b><br>%{percentRoot:.1%}<br>%{customdata[0]:+.1f}%"
                        h_template = "<b>%{label}</b><br>Udział: %{percentRoot:.1%}<br>Wynik: %{customdata[0]:+.2f}%<extra></extra>"
                    else:
                        t_template = "<b>%{label}</b><br>%{value:,.0f} zł<br>%{customdata[0]:+.1f}%"
                        h_template = "<b>%{label}</b><br>Wartość: %{value:,.2f} zł<br>Wynik: %{customdata[0]:+.2f}%<extra></extra>"
                    fig_tree.update_traces(
                        texttemplate=t_template,
                        hovertemplate=h_template,
                        marker=dict(line=dict(color="#0B0F17", width=2)),
                    )
                    fig_tree.update_layout(margin=dict(l=6, r=6, t=10, b=6))
                    style_plotly_chart(fig_tree, height=370, is_heatmap=True)
                    st.plotly_chart(fig_tree, use_container_width=True, theme=None, key="wykres_treemap")

        with col_fx:
            with st.container(border=True):
                st.subheader("💱 Ekspozycja Walutowa")
                fx_df = (
                    df.groupby("Waluta")["Wartość (PLN)"]
                    .sum()
                    .reset_index()
                    .sort_values("Wartość (PLN)", ascending=True)
                )
                total_fx = float(fx_df["Wartość (PLN)"].sum())
                if total_fx <= 0:
                    st.info("Brak danych o walutach.")
                else:
                    fx_df["Udział (%)"] = (fx_df["Wartość (PLN)"] / total_fx) * 100.0
                    fx_colors = [CURRENCY_COLOR_MAP.get(str(w).upper(), "#64748B") for w in fx_df["Waluta"]]
                    fig_fx = go.Figure(
                        go.Bar(
                            x=fx_df["Wartość (PLN)"],
                            y=fx_df["Waluta"],
                            orientation="h",
                            marker=dict(color=fx_colors, line=dict(color="#0B0F17", width=1)),
                            text=[
                                f"{pct:.1f}% ({val:,.0f} zł)"
                                for pct, val in zip(fx_df["Udział (%)"], fx_df["Wartość (PLN)"])
                            ],
                            textposition="auto",
                            textfont=dict(color="#F8FAFC"),
                            cliponaxis=False,
                            hovertemplate="<b>%{y}</b><br>Wartość: %{x:,.2f} zł<extra></extra>",
                        )
                    )
                    fig_fx.update_layout(
                        margin=dict(l=10, r=24, t=10, b=40),
                        xaxis_title="Wartość (PLN)",
                        yaxis_title="",
                    )
                    style_plotly_chart(fig_fx, height=340)
                    st.plotly_chart(fig_fx, use_container_width=True, theme=None, key="wykres_waluty")
                    st.caption("ℹ️ Wskazuje walutę notowania aktywa (dla ETF-ów zagranicznych na LSE/Xetra: USD lub EUR).")

        # --- GEOGRAFICZNY X-RAY (MAPA ŚWIATA + REGIONY) ---
        if geo_xray_res and geo_xray_res["total_pln"] > 0:
            st.markdown("---")
            st.subheader("🌍 Geograficzny „X-Ray” Portfela (Mapa Świata)")
            g_col_map, g_col_reg = st.columns([1.45, 1.15])
            with g_col_map:
                with st.container(border=True):
                    countries_df = geo_xray_res["countries_df"]
                    if countries_df.empty:
                        st.info("Twój portfel zawiera wyłącznie aktywa globalne (złoto / krypto) bez przypisania do krajów.")
                    else:
                        hover_vals = (
                            ["••••" for _ in countries_df["Wartość (PLN)"]]
                            if priv_port
                            else [f"{v:,.0f} zł" for v in countries_df["Wartość (PLN)"]]
                        )
                        c_map_df = countries_df.copy()
                        c_map_df["Wartość_txt"] = hover_vals
                        fig_geo = px.choropleth(
                            c_map_df,
                            locations="ISO3",
                            locationmode="ISO-3",
                            color="Udział (%)",
                            hover_name="Kraj",
                            custom_data=["Region", "Wartość_txt", "Udział (%)"],
                            color_continuous_scale=["#131926", "#1D4ED8", "#3B82F6", "#D4AF37", "#F5C542"],
                        )
                        fig_geo.update_traces(
                            hovertemplate=(
                                "<b>%{hovertext}</b><br>"
                                "Region: %{customdata[0]}<br>"
                                "Wartość: %{customdata[1]}<br>"
                                "Udział w portfelu: <b>%{customdata[2]:.1f}%</b><extra></extra>"
                            ),
                            marker_line_color="#0B0F17",
                            marker_line_width=0.6,
                        )
                        fig_geo.update_geos(
                            showframe=False,
                            showcoastlines=True,
                            coastlinecolor="rgba(148, 163, 184, 0.25)",
                            showland=True,
                            landcolor="#151C2C",
                            showocean=True,
                            oceancolor="#0B0F17",
                            showcountries=True,
                            countrycolor="rgba(148, 163, 184, 0.16)",
                            bgcolor="rgba(0,0,0,0)",
                            projection_type="natural earth",
                        )
                        fig_geo.update_layout(
                            margin=dict(l=0, r=0, t=8, b=0),
                            coloraxis_colorbar=dict(
                                title="Udział %",
                                thickness=12,
                                len=0.72,
                                tickfont=dict(color="#94A3B8"),
                            ),
                        )
                        style_plotly_chart(fig_geo, height=380, is_heatmap=True)
                        st.plotly_chart(fig_geo, use_container_width=True, theme=None, key="wykres_geo_map")

            with g_col_reg:
                with st.container(border=True):
                    st.markdown("##### 📊 Podział na regiony")
                    reg_df = geo_xray_res["regions_df"].sort_values("Udział (%)", ascending=True).copy()
                    short_region_map = {
                        "🇺🇸 Ameryka Północna": "🇺🇸 Ameryka Płn.",
                        "🇵🇱 Polska": "🇵🇱 Polska",
                        "🇪🇺 Europa (bez PL)": "🇪🇺 Europa",
                        "🌏 Azja i Pacyfik": "🌏 Azja i Pacyfik",
                        "🌍 Rynki Wschodzące / Inne": "🌍 Rynki Wsch.",
                        "🌐 Globalne (Złoto / Krypto)": "🌐 Złoto / Krypto",
                    }
                    reg_df["ShortRegion"] = reg_df["Region"].map(lambda r: short_region_map.get(str(r), str(r)))
                    reg_colors = ["#3B82F6", "#10B981", "#D4AF37", "#A78BFA", "#F59E0B", "#06B6D4"]
                    fig_reg = go.Figure(
                        go.Bar(
                            x=reg_df["Udział (%)"],
                            y=reg_df["ShortRegion"],
                            customdata=reg_df["Region"],
                            orientation="h",
                            marker=dict(
                                color=[reg_colors[i % len(reg_colors)] for i in range(len(reg_df))],
                                line=dict(color="#0B0F17", width=1),
                            ),
                            text=[
                                f"{pct:.1f}%" if priv_port else f"{pct:.1f}% ({val:,.0f} zł)"
                                for pct, val in zip(reg_df["Udział (%)"], reg_df["Wartość (PLN)"])
                            ],
                            textposition="auto",
                            textfont=dict(color="#F8FAFC"),
                            cliponaxis=False,
                            hovertemplate="<b>%{customdata}</b><br>Udział: %{x:.1f}%<extra></extra>",
                        )
                    )
                    fig_reg.update_layout(
                        margin=dict(l=10, r=28, t=10, b=44),
                        xaxis_title="Udział w portfelu (%)",
                        yaxis_title="",
                    )
                    style_plotly_chart(fig_reg, height=320)
                    st.plotly_chart(fig_reg, use_container_width=True, theme=None, key="wykres_geo_regions")

                    top_list = geo_xray_res["countries_df"].head(5)
                    if not top_list.empty:
                        top_summary = " · ".join(
                            f"**{r['Kraj']}** {r['Udział (%)']:.1f}%"
                            for _, r in top_list.iterrows()
                        )
                        st.caption(f"🏆 Top kraje: {top_summary}")
                    if geo_xray_res["etf_lookthrough_count"] > 0:
                        st.caption(
                            f"🔍 Rozbito automatycznie skład geograficzny dla "
                            f"**{geo_xray_res['etf_lookthrough_count']}** ETF-ów (przybliżony look-through)."
                        )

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
                    st.metric(best["Nazwa"], mask_value(f"{best['Wartość (PLN)']:,.2f} zł", priv_port), f"{best['Zysk (%)']:+.2f}%")
                    st.markdown("---")
                    st.markdown("##### 🧊 Najsłabsze ogniwo")
                    st.metric(worst["Nazwa"], mask_value(f"{worst['Wartość (PLN)']:,.2f} zł", priv_port), f"{worst['Zysk (%)']:+.2f}%")
                else:
                    st.info("Dodaj więcej aktywów, aby zobaczyć ranking.")

        with col_right:
            st.subheader("📋 Szczegóły Portfela")
            with st.container(border=True):
                if priv_port:
                    display_df = df_grouped[["Nazwa", "Kategoria", "Zysk (%)"]].copy()
                    styled_df = apply_column_style(
                        display_df.style,
                        style_signed_pnl,
                        subset=["Zysk (%)"],
                    ).format({"Zysk (%)": "{:+.2f}%"})
                else:
                    display_df = df_grouped[
                        ["Nazwa", "Kategoria", "Wartość (PLN)", "Zysk (PLN)", "Zysk (%)"]
                    ].copy()
                    styled_df = apply_column_style(
                        display_df.style,
                        style_signed_pnl,
                        subset=["Zysk (PLN)", "Zysk (%)"],
                    ).format(
                        {
                            "Wartość (PLN)": "{:,.2f} zł",
                            "Zysk (PLN)": "{:+,.2f} zł",
                            "Zysk (%)": "{:+.2f}%",
                        }
                    )
                st.dataframe(styled_df, use_container_width=True, hide_index=True)

        # --- PANEL ZARZĄDZANIA (WSZYSTKIE OPERACJE RYNKOWE: BUY/SELL/DIVIDEND) ---
        st.markdown("---")
        raw_manage_df = db.get_portfolio(include_matured=False)
        with st.expander("✏️ Edycja i usuwanie operacji rynkowych (BUY / SELL / DIVIDEND)"):
            if raw_manage_df.empty:
                st.info("Brak operacji rynkowych do edycji. Obligacjami zarządzasz w zakładce **🏦 Obligacje Skarbowe**.")
            else:
                st.caption("ℹ️ Serie obligacji skarbowych edytujesz w zakładce **🏦 Obligacje Skarbowe**.")
                position_options = {}
                for _, row in raw_manage_df.iterrows():
                    ts_val = pd.to_datetime(row["timestamp"], errors="coerce")
                    date_str = ts_val.strftime("%Y-%m-%d") if pd.notna(ts_val) else "brak daty"
                    tx_lbl = str(row.get("tx_type") or "BUY").upper()
                    acc_lbl = str(row.get("account") or "XTB")
                    label = (
                        f"ID {row['id']} | [{tx_lbl} · {acc_lbl}] {row['ticker']} — "
                        f"{float(row['quantity']):.4f} szt. @ {float(row['avg_price']):.2f} ({date_str})"
                    )
                    position_options[label] = row

                selected_label = st.selectbox(
                    "Wybierz operację:",
                    options=list(position_options.keys()),
                    key="manage_position_select",
                )
                selected_row = position_options[selected_label]
                pos_id = int(selected_row["id"])
                existing_ts = pd.to_datetime(selected_row["timestamp"], errors="coerce")
                existing_date = existing_ts.date() if pd.notna(existing_ts) else datetime.now().date()
                existing_acc = str(selected_row.get("account") or "XTB")
                acc_idx = ACCOUNT_OPTIONS.index(existing_acc) if existing_acc in ACCOUNT_OPTIONS else 0

                col_edit, col_del = st.columns([2, 1])

                with col_edit:
                    st.markdown("##### Edycja danych operacji")
                    with st.form(f"edit_position_form_{pos_id}"):
                        new_qty = st.number_input(
                            "Ilość sztuk",
                            min_value=0.00000001,
                            value=max(0.00000001, float(selected_row["quantity"])),
                            format="%.8f",
                            key=f"edit_qty_{pos_id}",
                        )
                        new_price = st.number_input(
                            "Cena / kwota brutto (0 = prezent / darowizna)",
                            min_value=0.0,
                            value=max(0.0, float(selected_row["avg_price"])),
                            format="%.4f",
                            key=f"edit_price_{pos_id}",
                        )
                        new_fee = st.number_input(
                            "Prowizja",
                            min_value=0.0,
                            value=max(0.0, float(selected_row.get("fee") or 0.0)),
                            format="%.2f",
                            key=f"edit_fee_{pos_id}",
                        )
                        new_account = st.selectbox(
                            "Konto",
                            options=ACCOUNT_OPTIONS,
                            index=acc_idx,
                            key=f"edit_acc_{pos_id}",
                        )
                        new_date = st.date_input(
                            "Data operacji",
                            value=existing_date,
                            key=f"edit_date_{pos_id}",
                        )
                        if st.form_submit_button("💾 Zapisz zmiany"):
                            try:
                                db.update_position(
                                    pos_id,
                                    float(new_qty),
                                    float(new_price),
                                    new_date.strftime("%Y-%m-%d 12:00:00"),
                                    fee=float(new_fee),
                                    account=new_account,
                                )
                                clear_portfolio_caches()
                                st.toast("Operacja zaktualizowana!", icon="✅")
                                st.rerun()
                            except Exception as e:
                                st.error(f"Wystąpił błąd podczas zapisu: {e}")

                with col_del:
                    st.markdown("##### Usuwanie operacji")
                    st.warning(
                        f"Operacja **ID {pos_id}** (`{selected_row['ticker']}`) zostanie trwale usunięta z bazy."
                    )
                    confirm_del = st.checkbox(
                        "Potwierdzam trwałe usunięcie tej operacji",
                        key=f"confirm_del_{pos_id}",
                    )
                    if st.button("🗑️ Usuń operację", disabled=not confirm_del, key=f"del_btn_{pos_id}"):
                        db.delete_position(pos_id)
                        clear_portfolio_caches()
                        st.success("Usunięto pomyślnie!")
                        st.rerun()

                # --- SZYBKIE CZYSZCZENIE SAMYCH AKCJI / ETF POD NOWY IMPORT XTB ---
                equity_rows_df = raw_manage_df[
                    raw_manage_df["ticker"].apply(lambda t: assign_category(str(t)) == "📈 Akcje / ETF")
                ]
                if not equity_rows_df.empty:
                    st.markdown("---")
                    st.markdown("##### 🧹 Wyczyść wszystkie pozycje Akcje / ETF (pod czysty import XTB)")
                    eq_tickers = sorted({str(t) for t in equity_rows_df["ticker"].dropna()})
                    eq_ids = [int(i) for i in equity_rows_df["id"].tolist()]
                    st.warning(
                        f"Znaleziono **{len(eq_ids)}** operacji z klasy **📈 Akcje / ETF** "
                        f"({', '.join(eq_tickers)}). "
                        "Usunięcie **nie ruszy** 🥇 Złota (`GC=F`), 🪙 Krypto ani 🏦 Obligacji Skarbowych."
                    )
                    confirm_bulk_eq = st.checkbox(
                        "Potwierdzam usunięcie wszystkich operacji Akcje / ETF (mam kopię portfolio.db)",
                        key="confirm_bulk_delete_equities",
                    )
                    if st.button(
                        f"🧹 Usuń wszystkie pozycje Akcje / ETF ({len(eq_ids)})",
                        disabled=not confirm_bulk_eq,
                        key="btn_bulk_delete_equities",
                    ):
                        removed = db.delete_positions_by_ids(eq_ids)
                        clear_portfolio_caches()
                        st.success(f"Usunięto {removed} operacji Akcje / ETF. Możesz teraz zrobić czysty import z XTB!")
                        st.rerun()

# ==========================================
# ZAKŁADKA 2: OBLIGACJE SKARBOWE
# ==========================================
with tab_bonds:
    st.markdown("#### 🏦 Polskie Obligacje Skarbowe (OTS, ROR, DOR, TOS, COI, EDO)")

    with st.container(border=True):
        st.caption(
            "Założenia makro dla przyszłych okresów odsetkowych (dla okresów przeszłych używane są historyczne odczyty CPI/NBP)."
        )
        m_col1, m_col2, m_col3 = st.columns([1, 1, 1])
        with m_col1:
            new_cpi = st.number_input(
                "Prognoza inflacji CPI (% r/r)",
                min_value=-5.0,
                max_value=25.0,
                value=float(forecast_cpi),
                step=0.1,
                key="macro_cpi",
            )
        with m_col2:
            new_nbp = st.number_input(
                "Prognoza stopy NBP (%)",
                min_value=0.0,
                max_value=25.0,
                value=float(forecast_nbp),
                step=0.25,
                key="macro_nbp",
            )
        with m_col3:
            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            if st.button("💾 Zapisz założenia", key="save_macro_btn"):
                db.set_setting("forecast_cpi", str(new_cpi))
                db.set_setting("forecast_nbp", str(new_nbp))
                clear_portfolio_caches()
                st.toast("Zapisano założenia makro!", icon="✅")
                st.rerun()

    show_archived = st.checkbox("Pokaż także archiwalne / wykupione serie", value=False, key="show_archived_bonds")
    bonds_df = db.get_bonds(include_inactive=show_archived)
    active_bonds_only = db.get_bonds(include_inactive=False)

    if bonds_df.empty:
        st.info(
            "Nie masz jeszcze obligacji skarbowych. Wybierz **🏦 Obligacje (Skarbowe)** w menu po lewej, "
            "aby dodać pierwszą serię!"
        )
    else:
        eval_rows = []
        eval_map: dict[int, tuple[dict, dict]] = {}
        total_nominal = 0.0
        total_gross = 0.0
        total_net = 0.0
        total_paid_net = 0.0

        for _, b_row in bonds_df.iterrows():
            b_dict = b_row.to_dict()
            ev = evaluate_bond(b_dict, forecast_cpi=new_cpi, forecast_nbp=new_nbp)
            eval_map[int(b_dict["id"])] = (b_dict, ev)

            if b_dict["status"] == "ACTIVE":
                total_nominal += ev["nominal"]
                total_gross += ev["gross_value"]
                total_net += ev["total_net_value"]
                total_paid_net += ev["paid_interest_net"]

            status_label = {
                "ACTIVE": "⚠️ Do wykupu" if ev["is_matured"] else "🟢 Aktywna",
                "MATURED": "📦 Wykupiona",
                "REDEEMED": "📦 Wykupiona wcześniej",
            }.get(b_dict["status"], b_dict["status"])

            eval_rows.append(
                {
                    "ID": int(b_dict["id"]),
                    "Seria": b_dict["series"],
                    "Typ": b_dict["bond_type"],
                    "Sztuki": float(b_dict["units"]),
                    "Nominał (PLN)": ev["nominal"],
                    "Zakup": pd.to_datetime(b_dict["purchase_date"]).strftime("%d.%m.%Y"),
                    "Wykup": pd.to_datetime(b_dict["maturity_date"]).strftime("%d.%m.%Y"),
                    "Oproc. bieżące": ev["current_rate_pct"],
                    "Brutto (PLN)": ev["gross_value"],
                    "Na rękę dziś (PLN)": ev["total_net_value"],
                    "Zysk netto (PLN)": ev["net_profit"],
                    "Status": status_label,
                }
            )

        # --- KPI OBLIGACJI ---
        priv_bonds = is_privacy_mode()
        b_k1, b_k2, b_k3, b_k4 = st.columns(4)
        with b_k1:
            with st.container(border=True):
                st.metric("Nominał (aktywne)", mask_value(f"{total_nominal:,.2f} zł", priv_bonds))
        with b_k2:
            with st.container(border=True):
                gross_delta = total_gross - total_nominal
                gross_pct_b = (gross_delta / total_nominal * 100.0) if total_nominal > 0 else 0.0
                st.metric(
                    "Wartość brutto",
                    mask_value(f"{total_gross:,.2f} zł", priv_bonds),
                    delta=f"{gross_pct_b:+.2f}%" if priv_bonds else f"{gross_delta:+,.2f} zł",
                )
        with b_k3:
            with st.container(border=True):
                net_delta = total_net - total_nominal
                net_pct_b = (net_delta / total_nominal * 100.0) if total_nominal > 0 else 0.0
                st.metric(
                    "Na rękę dziś (netto)",
                    mask_value(f"{total_net:,.2f} zł", priv_bonds),
                    delta=f"{net_pct_b:+.2f}%" if priv_bonds else f"{net_delta:+,.2f} zł",
                    help="Uwzględnia opłatę za wcześniejszy wykup (bez naruszania nominału), podatek Belki 19% oraz wypłacone już odsetki netto.",
                )
        with b_k4:
            with st.container(border=True):
                st.metric(
                    "Wypłacone odsetki netto",
                    mask_value(f"{total_paid_net:,.2f} zł", priv_bonds),
                    help="Suma odsetek już wypłaconych na konto z obligacji COI, ROR i DOR (po podatku Belki 19%).",
                )

        # --- TABELA SERII ---
        bonds_eval_rows_for_report = list(eval_rows)
        st.markdown("##### 📋 Twoje Serie Obligacji")
        bonds_table = pd.DataFrame(eval_rows).drop(columns=["ID"])
        st.dataframe(
            bonds_table.style.format(
                {
                    "Sztuki": "{:,.2f}",
                    "Nominał (PLN)": "{:,.2f} zł",
                    "Oproc. bieżące": "{:.2f}%",
                    "Brutto (PLN)": "{:,.2f} zł",
                    "Na rękę dziś (PLN)": "{:,.2f} zł",
                    "Zysk netto (PLN)": "{:+,.2f} zł",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

        # --- DRABINA ZAPADALNOŚCI OBLIGACJI ---
        ladder_df = build_bond_ladder(
            active_bonds_only,
            forecast_cpi=new_cpi,
            forecast_nbp=new_nbp,
        )
        with st.container(border=True):
            st.subheader("📊 Drabina Zapadalności (Przepływy Netto wg Roku)")
            if ladder_df.empty:
                st.info("Brak przyszłych przepływów z aktywnych serii obligacji.")
            else:
                fig_ladder = go.Figure()
                years_labels = ladder_df["Rok"].astype(str)
                fig_ladder.add_trace(
                    go.Bar(
                        x=years_labels,
                        y=ladder_df["Kapitał / Nominał (PLN)"],
                        name="Kapitał / Nominał (PLN)",
                        marker=dict(color="#3B82F6", line=dict(color="#0B0F17", width=1)),
                        hovertemplate="Rok %{x}<br>Kapitał: %{y:,.2f} zł<extra></extra>",
                    )
                )
                fig_ladder.add_trace(
                    go.Bar(
                        x=years_labels,
                        y=ladder_df["Odsetki netto (PLN)"],
                        name="Odsetki netto (PLN)",
                        marker=dict(color="#10B981", line=dict(color="#0B0F17", width=1)),
                        hovertemplate="Rok %{x}<br>Odsetki netto: %{y:,.2f} zł<extra></extra>",
                    )
                )
                fig_ladder.update_layout(
                    barmode="stack",
                    margin=dict(l=20, r=20, t=20, b=20),
                    xaxis_title="Rok",
                    yaxis_title="PLN netto",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                style_plotly_chart(fig_ladder, height=320, hovermode="x unified")
                st.plotly_chart(fig_ladder, use_container_width=True, theme=None, key="bond_ladder_chart")

        # --- KALENDARZ ZDARZEŃ ---
        st.markdown("---")
        st.subheader("📅 Kalendarz Nadchodzących Zdarzeń (12 miesięcy)")
        events_df = get_upcoming_bond_events(
            active_bonds_only,
            horizon_days=365,
            forecast_cpi=new_cpi,
            forecast_nbp=new_nbp,
        )
        events_for_report = events_df.copy()
        if events_df.empty:
            st.info("Brak nadchodzących wypłat odsetek, zmian okresu lub wykupów w najbliższych 12 miesiącach.")
        else:
            disp_events = events_df.copy()
            disp_events["Data"] = disp_events["Data"].apply(lambda d: d.strftime("%d.%m.%Y"))
            st.dataframe(
                disp_events.style.format(
                    {
                        "Kwota brutto (PLN)": "{:,.2f} zł",
                        "Kwota netto (PLN)": "{:,.2f} zł",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )

        # --- HARMONOGRAM OKRESÓW DLA WYBRANEJ SERII ---
        st.markdown("---")
        st.subheader("🔍 Szczegóły i Harmonogram Okresów Odsetkowych")
        series_opts = {
            f"{b['series']} ({b['bond_type']}, ID: {b_id})": b_id
            for b_id, (b, _) in eval_map.items()
        }
        chosen_series_label = st.selectbox(
            "Wybierz serię do podglądu:",
            options=list(series_opts.keys()),
            key="bond_detail_select",
        )
        chosen_bond_id = series_opts[chosen_series_label]
        chosen_bond, chosen_ev = eval_map[chosen_bond_id]

        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Opłata za przedterm. wykup dziś", f"{chosen_ev['early_fee_pln']:,.2f} zł")
        d2.metric("Podatek Belki (19%)", f"{chosen_ev['tax_pln']:,.2f} zł")
        d3.metric("Dni do wykupu", f"{chosen_ev['days_to_maturity']}" if chosen_ev["days_to_maturity"] >= 0 else "Po terminie")
        d4.metric(
            "Najbliższe zdarzenie",
            chosen_ev["next_event_date"].strftime("%d.%m.%Y") if chosen_ev["next_event_date"] else "---",
            delta=chosen_ev["next_event_type"],
        )

        if chosen_ev["schedule"]:
            sched_df = pd.DataFrame(chosen_ev["schedule"])
            sched_df["start_date"] = sched_df["start_date"].apply(lambda d: d.strftime("%d.%m.%Y"))
            sched_df["end_date"] = sched_df["end_date"].apply(lambda d: d.strftime("%d.%m.%Y"))
            sched_df = sched_df.rename(
                columns={
                    "period_no": "Okres",
                    "start_date": "Od",
                    "end_date": "Do",
                    "rate_pct": "Oproc. (%)",
                    "rate_source": "Źródło stawki",
                    "opening_principal": "Kapitał (PLN)",
                    "gross_interest": "Odsetki brutto",
                    "net_interest": "Odsetki netto",
                    "payout_type": "Typ",
                    "status": "Status",
                }
            )
            st.dataframe(
                sched_df.style.format(
                    {
                        "Oproc. (%)": "{:.2f}%",
                        "Kapitał (PLN)": "{:,.2f} zł",
                        "Odsetki brutto": "{:,.2f} zł",
                        "Odsetki netto": "{:,.2f} zł",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )

        # --- KALKULATOR OPŁACALNOŚCI ZAMIANY SERII ---
        with st.expander("🔄 Kalkulator: Czy opłaca się zamienić tę serię na nową?", expanded=False):
            spec_keys = list(BOND_SPECS.keys())
            default_sw_idx = (
                spec_keys.index(chosen_bond["bond_type"])
                if chosen_bond["bond_type"] in spec_keys
                else 0
            )
            sw_c1, sw_c2, sw_c3 = st.columns(3)
            with sw_c1:
                sw_type = st.selectbox(
                    "Typ nowej serii:",
                    options=spec_keys,
                    index=default_sw_idx,
                    key=f"sw_type_{chosen_bond_id}",
                )
            sw_spec = BOND_SPECS[sw_type]
            with sw_c2:
                sw_rate = st.number_input(
                    "Nowe oprocentowanie 1. okresu (%):",
                    min_value=0.0,
                    max_value=25.0,
                    value=float(sw_spec["default_first_rate"]),
                    step=0.05,
                    format="%.2f",
                    key=f"sw_rate_{chosen_bond_id}_{sw_type}",
                )
            with sw_c3:
                sw_margin = st.number_input(
                    "Nowa marża (%):",
                    min_value=0.0,
                    max_value=10.0,
                    value=float(sw_spec["default_margin"]),
                    step=0.05,
                    format="%.2f",
                    key=f"sw_margin_{chosen_bond_id}_{sw_type}",
                )

            sw = compare_bond_early_switch(
                chosen_bond,
                new_rate_pct=sw_rate,
                new_margin_pct=sw_margin,
                new_bond_type=sw_type,
                forecast_cpi=new_cpi,
                forecast_nbp=new_nbp,
            )

            sm1, sm2, sm3 = st.columns(3)
            with sm1:
                with st.container(border=True):
                    st.metric("Zostawić do wykupu", f"{sw['hold_future_net']:,.2f} zł")
            with sm2:
                with st.container(border=True):
                    st.metric("Zamienić dziś (ta sama data)", f"{sw['switch_final_net']:,.2f} zł")
            with sm3:
                with st.container(border=True):
                    st.metric("Różnica netto", f"{sw['diff_pln']:+,.2f} zł")

            if sw["is_profitable"]:
                st.success(f"✅ Zamiana na nową serię **{sw['target_type']}** jest szacunkowo opłacalna o **{sw['diff_pln']:,.2f} zł netto**.")
            else:
                st.warning(f"⚠️ Na ten moment lepiej zostawić serię **{chosen_bond['series']}** (zamiana daje **{sw['diff_pln']:+,.2f} zł netto**).")

            caption_parts = [
                f"Kapitał do reinwestycji dziś: **{sw['reinvest_capital']:,.2f} zł** "
                f"(opłata za zerwanie: {sw['early_exit_cost_pln']:,.2f} zł, Belka dziś: {sw['early_exit_tax_pln']:,.2f} zł)."
            ]
            if sw["note"]:
                caption_parts.append(sw["note"])
            st.caption(" ".join(caption_parts))

        # --- EDYCJA / WYKUP / USUWANIE SERII ---
        st.markdown("---")
        with st.expander("✏️ Edycja / Wykup / Usuwanie serii obligacji"):
            eb_col, db_col = st.columns([2, 1])
            with eb_col:
                with st.form(f"edit_bond_form_{chosen_bond_id}"):
                    eb_series = st.text_input("Seria", value=str(chosen_bond["series"]))
                    eb_type = st.selectbox(
                        "Typ",
                        options=list(BOND_SPECS.keys()),
                        index=list(BOND_SPECS.keys()).index(chosen_bond["bond_type"])
                        if chosen_bond["bond_type"] in BOND_SPECS
                        else 5,
                    )
                    eb_units = st.number_input(
                        "Liczba sztuk",
                        min_value=0.01,
                        value=float(chosen_bond["units"]),
                        format="%.2f",
                    )
                    eb_buy = st.date_input(
                        "Data zakupu",
                        value=pd.to_datetime(chosen_bond["purchase_date"]).date(),
                    )
                    eb_mat = st.date_input(
                        "Data wykupu",
                        value=pd.to_datetime(chosen_bond["maturity_date"]).date(),
                    )
                    eb_rate = st.number_input(
                        "Oprocentowanie 1. okresu (%)",
                        min_value=0.0,
                        max_value=25.0,
                        value=float(chosen_bond["first_rate"]),
                        step=0.05,
                        format="%.2f",
                    )
                    eb_margin = st.number_input(
                        "Marża (%)",
                        min_value=0.0,
                        max_value=10.0,
                        value=float(chosen_bond["margin"] or 0.0),
                        step=0.05,
                        format="%.2f",
                    )
                    eb_fee = st.number_input(
                        "Opłata za wcześniejszy wykup (zł / szt.)",
                        min_value=0.0,
                        max_value=20.0,
                        value=float(chosen_bond["early_redemption_fee"] or 0.0),
                        step=0.10,
                        format="%.2f",
                    )
                    status_choices = ["ACTIVE", "MATURED", "REDEEMED"]
                    eb_status = st.selectbox(
                        "Status",
                        options=status_choices,
                        index=status_choices.index(chosen_bond["status"])
                        if chosen_bond["status"] in status_choices
                        else 0,
                    )
                    eb_notes = st.text_input("Notatka", value=str(chosen_bond.get("notes") or ""))

                    if st.form_submit_button("💾 Zapisz zmiany serii"):
                        db.update_bond(
                            bond_id=chosen_bond_id,
                            series=eb_series,
                            bond_type=eb_type,
                            units=eb_units,
                            purchase_date=eb_buy.isoformat(),
                            maturity_date=eb_mat.isoformat(),
                            first_rate=eb_rate,
                            margin=eb_margin,
                            early_redemption_fee=eb_fee,
                            status=eb_status,
                            notes=eb_notes,
                        )
                        clear_portfolio_caches()
                        st.toast("Seria obligacji zaktualizowana!", icon="✅")
                        st.rerun()

            with db_col:
                st.warning(f"Seria **{chosen_bond['series']}** zostanie trwale usunięta z bazy.")
                confirm_bond_del = st.checkbox(
                    "Potwierdzam trwałe usunięcie serii",
                    key=f"confirm_bond_del_{chosen_bond_id}",
                )
                if st.button("🗑️ Usuń serię", disabled=not confirm_bond_del, key=f"del_bond_{chosen_bond_id}"):
                    db.delete_bond(chosen_bond_id)
                    clear_portfolio_caches()
                    st.success("Seria usunięta!")
                    st.rerun()

# ==========================================
# ZAKŁADKA 3: KOSZYKI ETF I USTAWIENIA
# ==========================================
with tab_settings:
    st.markdown("#### 🧺 Własne Koszyki ETF")
    st.caption(
        "Koszyki zapisane tutaj są dostępne od razu w **🏦 Automat ETF** oraz jako gotowy cel w **🛠️ Narzędzia → Rebalancing (DCA)**."
    )

    all_baskets = db.get_baskets()
    basket_choices = ["➕ Nowy koszyk"] + [b["name"] for b in all_baskets]
    chosen_edit_name = st.selectbox(
        "Wybierz koszyk do edycji:",
        options=basket_choices,
        key="settings_basket_select",
    )

    if chosen_edit_name == "➕ Nowy koszyk":
        default_b_name = ""
        editor_df = pd.DataFrame([{"Ticker": "VWRA.L", "Waga (%)": 80.0}, {"Ticker": "IS3N.DE", "Waga (%)": 20.0}])
        is_existing = False
    else:
        existing_b = next((b for b in all_baskets if b["name"] == chosen_edit_name), {"name": "", "items": {}})
        default_b_name = existing_b["name"]
        editor_df = pd.DataFrame(
            [{"Ticker": t, "Waga (%)": round(float(w) * 100.0, 2)} for t, w in existing_b["items"].items()]
        )
        is_existing = True

    with st.container(border=True):
        b_name_input = st.text_input("Nazwa koszyka:", value=default_b_name, placeholder="np. Mój Globalny 80/20", key=f"b_name_{chosen_edit_name}")
        edited_df = st.data_editor(
            editor_df,
            num_rows="dynamic",
            use_container_width=True,
            key=f"b_editor_{chosen_edit_name}",
            column_config={
                "Ticker": st.column_config.TextColumn("Ticker (Yahoo Finance)", required=True),
                "Waga (%)": st.column_config.NumberColumn("Waga (%)", min_value=0.0, max_value=100.0, step=1.0, format="%.2f"),
            },
        )
        bc1, bc2 = st.columns([1, 1])
        with bc1:
            if st.button("💾 Zapisz koszyk", type="primary", key=f"b_save_{chosen_edit_name}"):
                items_dict = {}
                for _, er in edited_df.iterrows():
                    tk_val = er.get("Ticker")
                    wt_val = er.get("Waga (%)")
                    if pd.notna(tk_val) and str(tk_val).strip() and pd.notna(wt_val) and float(wt_val) > 0:
                        items_dict[str(tk_val).strip().upper()] = float(wt_val)
                try:
                    db.save_basket(b_name_input, items_dict)
                    st.success(f"Zapisano koszyk **{b_name_input}** (wagi automatycznie znormalizowane do 100%)!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Nie udało się zapisać koszyka: {exc}")
        with bc2:
            if is_existing:
                if st.button("🗑️ Usuń koszyk", key=f"b_del_{chosen_edit_name}"):
                    db.delete_basket(chosen_edit_name)
                    st.warning(f"Usunięto koszyk **{chosen_edit_name}**.")
                    st.rerun()

    st.markdown("---")
    st.markdown("#### 🧑‍💻 Profil Użytkownika")
    with st.container(border=True):
        cur_name = db.get_setting("user_name", DEFAULT_USER_NAME) or DEFAULT_USER_NAME
        cur_role = db.get_setting("user_role", DEFAULT_USER_ROLE) or DEFAULT_USER_ROLE
        pc1, pc2 = st.columns(2)
        with pc1:
            new_user_name = st.text_input("Twoje imię / nazwa:", value=cur_name, key="prof_name")
        with pc2:
            new_user_role = st.text_input("Podpis pod imieniem:", value=cur_role, key="prof_role")
        if st.button("💾 Zapisz profil", key="prof_save"):
            db.set_setting("user_name", new_user_name.strip() or DEFAULT_USER_NAME)
            db.set_setting("user_role", new_user_role.strip() or DEFAULT_USER_ROLE)
            st.toast("Profil zaktualizowany!", icon="✅")
            st.rerun()

    st.markdown("---")
    st.markdown("#### 🎯 Cel Finansowy (Dashboard)")
    with st.container(border=True):
        cur_goal_name = db.get_setting("portfolio_goal_name", "Cel majątkowy") or "Cel majątkowy"
        cur_goal_raw = db.get_setting("portfolio_goal_pln", "100000")
        try:
            cur_goal_val = float(str(cur_goal_raw).replace(",", ".").strip())
        except (ValueError, TypeError):
            cur_goal_val = 100000.0
        gc1, gc2 = st.columns(2)
        with gc1:
            new_goal_name = st.text_input("Nazwa celu:", value=cur_goal_name, key="goal_name_input")
        with gc2:
            new_goal_val = st.number_input(
                "Kwota docelowa (PLN, 0 = ukryj pasek):",
                min_value=0.0,
                value=max(0.0, cur_goal_val),
                step=5000.0,
                format="%.0f",
                key="goal_val_input",
            )
        if st.button("💾 Zapisz cel", key="goal_save"):
            db.set_setting("portfolio_goal_name", new_goal_name.strip() or "Cel majątkowy")
            db.set_setting("portfolio_goal_pln", f"{float(new_goal_val):.2f}")
            st.toast("Cel finansowy zapisany!", icon="🎯")
            st.rerun()

    st.markdown("---")
    st.markdown("#### 📄 Miesięczny Raport Inwestora (HTML / PDF)")
    with st.container(border=True):
        st.caption(
            "Generuje elegancki, samodzielny raport offline ze stanem portfela, XIRR/TWR, "
            "alokacją klas/walut/regionów oraz obligacjami. Otwórz pobrany plik w przeglądarce "
            "i użyj **Ctrl+P → Zapisz jako PDF**."
        )
        if not df.empty:
            rep_user_name = db.get_setting("user_name", DEFAULT_USER_NAME) or DEFAULT_USER_NAME
            rep_user_role = db.get_setting("user_role", DEFAULT_USER_ROLE) or DEFAULT_USER_ROLE
            report_html_tab = generate_investor_report_html(
                user_name=rep_user_name,
                user_role=rep_user_role,
                valued_df=df,
                perf=perf_for_report,
                bonds_eval_rows=bonds_eval_rows_for_report,
                events_df=events_for_report,
                geo_xray=geo_xray_res,
                privacy_mode=is_privacy_mode(),
            )
            st.download_button(
                label="📄 Pobierz Raport Inwestora (.html / do druku PDF)",
                data=report_html_tab.encode("utf-8"),
                file_name=f"raport_portfela_{datetime.now().strftime('%Y-%m-%d')}.html",
                mime="text/html",
                key="download_report_tab",
            )
        else:
            st.info("Dodaj pierwsze pozycje do portfela, aby wygenerować raport.")

    st.markdown("---")
    st.markdown("#### ♻️ Przywracanie kopii zapasowej (`portfolio.db`)")
    with st.container(border=True):
        st.caption(
            "Wgraj wcześniej pobrany plik kopii `portfolio.db`, aby odtworzyć portfel "
            "lub przenieść go na inny komputer. Przed nadpisaniem aplikacja automatycznie "
            "zapisze aktualny plik jako `portfolio.db.before_restore.bak`."
        )
        uploaded_bak = st.file_uploader(
            "Wgraj plik kopii bazy (.db)",
            type=["db", "sqlite", "sqlite3"],
            key="restore_db_uploader",
        )
        if uploaded_bak is not None:
            bak_bytes = uploaded_bak.getvalue()
            is_valid, val_msg = PortfolioDB.validate_backup_bytes(bak_bytes)
            if not is_valid:
                st.error(f"Nieprawidłowy plik kopii: {val_msg}")
            else:
                st.warning(
                    "Plik przeszedł walidację SQLite. Przywrócenie zastąpi bieżące dane "
                    "(dotychczasowa baza zostanie zachowana jako `.before_restore.bak`)."
                )
                confirm_restore = st.checkbox(
                    "Potwierdzam przywrócenie bazy z wgranego pliku",
                    key="confirm_restore_db_cb",
                )
                if st.button(
                    "♻️ Przywróć bazę z kopii",
                    disabled=not confirm_restore,
                    type="primary",
                    key="btn_restore_db",
                ):
                    ok_r, msg_r = db.restore_from_bytes(bak_bytes)
                    if ok_r:
                        clear_portfolio_caches()
                        st.success(msg_r)
                        st.rerun()
                    else:
                        st.error(msg_r)

# --- EXPORT I KOPIA BAZY ---
st.sidebar.markdown("---")
st.sidebar.header("💾 Bezpieczeństwo")

if not df.empty:
    try:
        rep_user_name = db.get_setting("user_name", DEFAULT_USER_NAME) or DEFAULT_USER_NAME
        rep_user_role = db.get_setting("user_role", DEFAULT_USER_ROLE) or DEFAULT_USER_ROLE
        report_html_sb = generate_investor_report_html(
            user_name=rep_user_name,
            user_role=rep_user_role,
            valued_df=df,
            perf=perf_for_report,
            bonds_eval_rows=bonds_eval_rows_for_report,
            events_df=events_for_report,
            geo_xray=geo_xray_res,
            privacy_mode=is_privacy_mode(),
        )
        st.sidebar.download_button(
            label="📄 Raport Inwestora (.html / PDF)",
            data=report_html_sb.encode("utf-8"),
            file_name=f"raport_portfela_{datetime.now().strftime('%Y-%m-%d')}.html",
            mime="text/html",
            key="download_report_sb",
        )
    except Exception:
        pass
    export_df = df[
        ["Nazwa", "ticker", "Kategoria", "quantity", "Waluta", "Koszt (PLN)", "Wartość (PLN)", "Wartość netto (PLN)", "Zysk (PLN)", "Zysk (%)"]
    ].copy()
    try:
        output = BytesIO()
        with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
            export_df.to_excel(writer, index=False, sheet_name="Portfel")
        excel_data = output.getvalue()
        st.sidebar.download_button(
            label="📥 Pobierz Portfel (.xlsx)",
            data=excel_data,
            file_name=f"portfel_backup_{datetime.now().strftime('%Y%m%d')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception:
        csv_data = export_df.to_csv(index=False).encode("utf-8")
        st.sidebar.download_button(
            label="📥 Pobierz Portfel (.csv)",
            data=csv_data,
            file_name=f"portfel_backup_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
        )

try:
    with open(db.db_name, "rb") as db_fh:
        db_bytes = db_fh.read()
    st.sidebar.download_button(
        label="🗄️ Kopia całej bazy (portfolio.db)",
        data=db_bytes,
        file_name=f"portfolio_backup_{datetime.now().strftime('%Y%m%d')}.db",
        mime="application/octet-stream",
    )
except Exception:
    pass
