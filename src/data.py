import logging
import re
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st
import yfinance as yf

from src.config import (
    DEFAULT_USER_NAME,
    DEFAULT_USER_ROLE,
    FALLBACK_FX_TO_PLN,
    MARKET_INDICES,
    TICKER_CURRENCIES,
    assign_category,
    format_asset_name,
    infer_currency_from_ticker,
)
from src.database import PortfolioDB

logger = logging.getLogger(__name__)


def flatten_ohlcv_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Normalizuje DataFrame z yfinance (usuwa MultiIndex i duplikaty kolumn)."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = out.columns.get_level_values(0)
    out = out.loc[:, ~out.columns.duplicated()]
    for col in list(out.columns):
        if isinstance(out[col], pd.DataFrame):
            out[col] = out[col].iloc[:, 0]
    return out


def calculate_bond_value(
    ticker: str,
    cost_pln: float,
    timestamp,
    as_of_date: datetime | None = None,
) -> tuple[float, float, bool]:
    """
    Wylicza bieżącą wartość obligacji skarbowej na podstawie oprocentowania i daty zakupu.
    Zwraca krotkę: (wartość_pln, oprocentowanie_dziesiętne, czy_zapadła).
    """
    rate_match = re.search(r"_([\d\.]+)%", str(ticker))
    interest_rate = float(rate_match.group(1)) / 100.0 if rate_match else 0.0

    maturity_match = re.search(r"_(\d{4}-\d{2}-\d{2})$", str(ticker))
    maturity_dt = (
        datetime.strptime(maturity_match.group(1), "%Y-%m-%d")
        if maturity_match
        else None
    )

    now_dt = as_of_date or datetime.now()
    if getattr(now_dt, "tzinfo", None) is not None:
        now_dt = now_dt.replace(tzinfo=None)

    is_matured = bool(maturity_dt and now_dt.date() >= maturity_dt.date())
    effective_end = min(now_dt, maturity_dt) if maturity_dt else now_dt

    if timestamp is None or pd.isna(timestamp):
        return float(cost_pln), float(interest_rate), is_matured

    try:
        buy_dt = pd.to_datetime(timestamp).to_pydatetime()
        if getattr(buy_dt, "tzinfo", None) is not None:
            buy_dt = buy_dt.replace(tzinfo=None)
        years_held = max(0.0, (effective_end - buy_dt).days / 365.25)
    except Exception as exc:
        logger.warning("Nieprawidłowy timestamp obligacji %s: %s", ticker, exc)
        return float(cost_pln), float(interest_rate), is_matured

    if years_held > 0:
        val = cost_pln * ((1.0 + interest_rate) ** years_held)
    else:
        val = cost_pln
    return float(val), float(interest_rate), is_matured


@st.cache_data(ttl=300)
def _download_ohlcv(ticker: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
    try:
        data = yf.download(ticker, period=period, interval=interval, progress=False)
        return flatten_ohlcv_dataframe(data)
    except Exception as exc:
        logger.warning("Błąd pobierania danych OHLCV dla %s: %s", ticker, exc)
        return pd.DataFrame()


@st.cache_data(ttl=600)
def _fetch_ticker_info(ticker: str) -> dict:
    try:
        return dict(yf.Ticker(ticker).info or {})
    except Exception as exc:
        logger.warning("Błąd pobierania metadanych dla %s: %s", ticker, exc)
        return {}


class StockData:
    """Klasa pobierająca i cache'ująca dane rynkowe z Yahoo Finance."""

    def get_data(self, ticker, period="1y", interval="1d"):
        return _download_ohlcv(ticker, period=period, interval=interval).copy()

    def get_ticker_info(self, ticker):
        return dict(_fetch_ticker_info(ticker))


@st.cache_data(ttl=3600)
def get_ticker_currency(ticker: str) -> tuple[str, float]:
    """
    Zwraca (kod_waluty, mnożnik_ceny) dla podanego tickera.
    Dla kwotowań w pensach brytyjskich (GBp/GBX) zwraca ("GBP", 0.01).
    """
    t = (ticker or "").upper().strip()
    if not t:
        return "USD", 1.0
    if t.startswith("#") or "OBLIGACJE" in t:
        return "PLN", 1.0
    if t in TICKER_CURRENCIES:
        return TICKER_CURRENCIES[t], 1.0
    if t.endswith(".WA"):
        return "PLN", 1.0
    if t.endswith((".DE", ".PA", ".AS", ".MI")) or "-EUR" in t:
        return "EUR", 1.0
    if "-USD" in t:
        return "USD", 1.0

    try:
        raw_curr = yf.Ticker(t).fast_info.currency
        if raw_curr:
            if raw_curr in ("GBp", "GBX"):
                return "GBP", 0.01
            return str(raw_curr).upper(), 1.0
    except Exception as exc:
        logger.warning("Nie udało się odczytać waluty z API dla %s: %s", t, exc)

    return infer_currency_from_ticker(t), 1.0


@st.cache_data(ttl=3600)
def get_exchange_rate(from_currency, to_currency="PLN", date_obj=None) -> float:
    """Zunifikowana funkcja pobierania kursów walutowych (historycznych i bieżących)."""
    src = str(from_currency or "PLN").strip()
    dst = str(to_currency or "PLN").strip()

    if src in ("GBp", "GBX"):
        src = "GBP"
    if dst in ("GBp", "GBX"):
        dst = "GBP"
    src = src.upper()
    dst = dst.upper()

    if src == dst:
        return 1.0

    if isinstance(date_obj, datetime):
        target_date = date_obj.date()
    else:
        target_date = date_obj

    pair_ticker = f"{src}{dst}=X"
    try:
        if target_date and target_date < datetime.now().date():
            start_dt = target_date - timedelta(days=5)
            end_dt = target_date + timedelta(days=5)
            hist = yf.Ticker(pair_ticker).history(start=start_dt, end=end_dt)
            if not hist.empty and "Close" in hist.columns:
                closes = hist["Close"].squeeze().dropna()
                if not closes.empty:
                    idx_dates = pd.to_datetime(closes.index).tz_localize(None).date
                    before = [i for i, d in enumerate(idx_dates) if d <= target_date]
                    pos = before[-1] if before else 0
                    rate = float(closes.iloc[pos])
                    if rate > 0:
                        return rate

        fast_rate = yf.Ticker(pair_ticker).fast_info.last_price
        if fast_rate and float(fast_rate) > 0:
            return float(fast_rate)

        hist_live = yf.Ticker(pair_ticker).history(period="5d")
        if not hist_live.empty and "Close" in hist_live.columns:
            closes = hist_live["Close"].squeeze().dropna()
            if not closes.empty and float(closes.iloc[-1]) > 0:
                return float(closes.iloc[-1])
    except Exception as exc:
        logger.warning("Błąd pobierania kursu %s/%s (%s): %s", src, dst, target_date, exc)

    if src in FALLBACK_FX_TO_PLN and dst in FALLBACK_FX_TO_PLN:
        fallback_rate = FALLBACK_FX_TO_PLN[src] / FALLBACK_FX_TO_PLN[dst]
        logger.warning(
            "Użyto awaryjnego kursu FX %s/%s = %.4f", src, dst, fallback_rate
        )
        return fallback_rate

    logger.error("Brak kursu FX dla pary %s/%s — zwrócono 1.0", src, dst)
    return 1.0


@st.cache_data(ttl=3600)
def get_historical_price(ticker, date_obj):
    """Pobiera historyczną cenę zamknięcia aktywa z podanego dnia (lub najbliższej sesji)."""
    try:
        target_date = date_obj.date() if isinstance(date_obj, datetime) else date_obj
        end_date = target_date + timedelta(days=7)
        hist = flatten_ohlcv_dataframe(
            yf.Ticker(ticker).history(start=target_date, end=end_date)
        )
        if not hist.empty and "Close" in hist.columns:
            closes = hist["Close"].dropna()
            if not closes.empty:
                return float(closes.iloc[0])
        return None
    except Exception as exc:
        logger.warning("Błąd pobierania historycznej ceny dla %s (%s): %s", ticker, date_obj, exc)
        return None


@st.cache_data(ttl=300)
def get_batch_prices(tickers: tuple) -> dict:
    """Pobiera ostatnie ceny zamknięcia dla listy tickerów jednym zapytaniem zbiorczym."""
    unique_tickers = list(dict.fromkeys([t for t in tickers if t]))
    if not unique_tickers:
        return {}
    try:
        data = yf.download(unique_tickers, period="5d", progress=False)
        if data is None or data.empty:
            return {}

        prices: dict[str, float] = {}
        if isinstance(data.columns, pd.MultiIndex):
            if "Close" not in data.columns.get_level_values(0):
                return {}
            close_df = data["Close"]
            for t in unique_tickers:
                if t in close_df.columns:
                    series = close_df[t].dropna()
                    if not series.empty:
                        prices[t] = float(series.iloc[-1])
        else:
            if "Close" in data.columns:
                series = data["Close"].dropna()
                if not series.empty:
                    prices[unique_tickers[0]] = float(series.iloc[-1])
        return prices
    except Exception as exc:
        logger.warning("Błąd pobierania cen zbiorczych: %s", exc)
        return {}


@st.cache_data(ttl=300)
def get_valued_portfolio(
    db_name: str = "portfolio.db", include_matured: bool = False
) -> pd.DataFrame:
    """
    Jedno źródło prawdy do wyceny portfela w PLN (używane przez Portfel, pasek boczny,
    Prognozy, Narzędzia i Asystenta AI).
    """
    expected_cols = [
        "id",
        "ticker",
        "quantity",
        "avg_price",
        "timestamp",
        "status",
        "Nazwa",
        "Kategoria",
        "Waluta",
        "Obecna Cena",
        "Wartość (PLN)",
        "Koszt (PLN)",
        "Zysk (PLN)",
        "Zysk (%)",
        "Kurs zakupu FX",
        "Kurs obecny FX",
        "is_matured",
        "wycena_ok",
    ]

    db = PortfolioDB(db_name)
    raw_df = db.get_portfolio(include_matured=include_matured)
    if raw_df.empty:
        return pd.DataFrame(columns=expected_cols)

    equity_tickers = tuple(
        sorted({str(t) for t in raw_df["ticker"].dropna() if not str(t).startswith("#")})
    )
    batch_prices = get_batch_prices(equity_tickers)

    rows = []
    for _, row in raw_df.iterrows():
        t = str(row["ticker"])
        qty = float(row["quantity"])
        avg_price = float(row["avg_price"])
        timestamp = row.get("timestamp")
        stored_currency = row.get("currency")
        stored_fx = row.get("fx_rate")
        status = row.get("status", "ACTIVE") or "ACTIVE"

        cat = assign_category(t)
        name = format_asset_name(t)
        is_matured = False
        wycena_ok = True

        try:
            if t.startswith("#OBLIGACJE"):
                market_currency = "PLN"
                fx_buy = 1.0
                fx_now = 1.0
                cost_pln = avg_price * qty
                val_pln, _, is_matured = calculate_bond_value(t, cost_pln, timestamp)
                cur_price = (val_pln / qty) if qty > 0 else 0.0
            else:
                market_currency, price_scale = get_ticker_currency(t)
                raw_last = batch_prices.get(t)
                if raw_last is None or raw_last <= 0:
                    try:
                        fi_price = yf.Ticker(t).fast_info.last_price
                        raw_last = float(fi_price) if fi_price and fi_price > 0 else None
                    except Exception:
                        raw_last = None

                if raw_last is not None and raw_last > 0:
                    cur_price = float(raw_last) * price_scale
                else:
                    cur_price = avg_price
                    wycena_ok = False

                fx_now = get_exchange_rate(market_currency, "PLN")
                val_pln = qty * cur_price * fx_now

                if pd.notna(stored_currency) and str(stored_currency).strip():
                    buy_currency = str(stored_currency).strip().upper()
                elif t == "GC=F" and avg_price > 6000:
                    # Zgodność wsteczna dla starszych wpisów złota w PLN/oz bez zapisanej waluty
                    buy_currency = "PLN"
                else:
                    buy_currency = market_currency

                if buy_currency == "PLN":
                    fx_buy = 1.0
                    cost_pln = avg_price * qty
                else:
                    if pd.notna(stored_fx) and float(stored_fx) > 0:
                        fx_buy = float(stored_fx)
                    else:
                        purchase_date = (
                            pd.to_datetime(timestamp).date()
                            if pd.notna(timestamp)
                            else None
                        )
                        fx_buy = get_exchange_rate(buy_currency, "PLN", purchase_date)
                    cost_pln = avg_price * qty * fx_buy

            profit_pln = val_pln - cost_pln
            profit_pct = (profit_pln / cost_pln * 100.0) if cost_pln > 0 else 0.0
        except Exception as exc:
            logger.warning("Błąd wyceny pozycji %s (ID %s): %s", t, row.get("id"), exc)
            market_currency = infer_currency_from_ticker(t)
            cur_price = 0.0
            val_pln = 0.0
            cost_pln = avg_price * qty
            profit_pln = val_pln - cost_pln
            profit_pct = (profit_pln / cost_pln * 100.0) if cost_pln > 0 else 0.0
            fx_buy = 1.0
            fx_now = 1.0
            wycena_ok = False

        rows.append(
            {
                "id": row["id"],
                "ticker": t,
                "quantity": qty,
                "avg_price": avg_price,
                "timestamp": timestamp,
                "status": status,
                "Nazwa": name,
                "Kategoria": cat,
                "Waluta": market_currency,
                "Obecna Cena": cur_price,
                "Wartość (PLN)": val_pln,
                "Koszt (PLN)": cost_pln,
                "Zysk (PLN)": profit_pln,
                "Zysk (%)": profit_pct,
                "Kurs zakupu FX": fx_buy,
                "Kurs obecny FX": fx_now,
                "is_matured": is_matured,
                "wycena_ok": wycena_ok,
            }
        )

    return pd.DataFrame(rows, columns=expected_cols)


@st.cache_data(ttl=300)
def get_portfolio_snapshot(db_name: str = "portfolio.db") -> tuple[float, float]:
    """Zwraca (łączna_wartość_PLN, łączny_zysk_PLN) na podstawie wspólnej wyceny portfela."""
    df = get_valued_portfolio(db_name=db_name)
    if df.empty:
        return 0.0, 0.0
    total_value = float(df["Wartość (PLN)"].sum())
    total_cost = float(df["Koszt (PLN)"].sum())
    return total_value, (total_value - total_cost)


@st.cache_data(ttl=300)
def get_market_indices_snapshot() -> list[dict]:
    """Pobiera bieżące notowania i dzienne zmiany indeksów z MARKET_INDICES."""
    results = []
    for name, ticker in MARKET_INDICES.items():
        price = 0.0
        change = 0.0
        try:
            fi = yf.Ticker(ticker).fast_info
            last = fi.last_price
            prev = fi.previous_close
            if last is not None and prev is not None and prev != 0:
                price = float(last)
                change = ((price - float(prev)) / float(prev)) * 100.0
        except Exception as exc:
            logger.warning("Błąd pobierania indeksu %s (%s): %s", name, ticker, exc)
        results.append({"name": name, "ticker": ticker, "price": price, "change": change})
    return results


@st.cache_data(ttl=600)
def get_portfolio_history_6m(equities_tuple: tuple, bonds_tuple: tuple) -> pd.Series:
    """
    Oblicza 6-miesięczną historię wartości obecnego składu portfela w PLN
    przy użyciu jednego zapytania zbiorczego dla akcji/ETF/krypto.
    """
    end_date = datetime.now()
    start_date = end_date - timedelta(days=180)
    history_series = []

    if equities_tuple:
        eq_map = {t: float(q) for t, q in equities_tuple}
        eq_tickers = list(eq_map.keys())
        try:
            raw = yf.download(eq_tickers, start=start_date, progress=False)
            if raw is not None and not raw.empty:
                if isinstance(raw.columns, pd.MultiIndex):
                    price_col = "Adj Close" if "Adj Close" in raw.columns.get_level_values(0) else "Close"
                    close_df = raw[price_col] if price_col in raw.columns.get_level_values(0) else pd.DataFrame()
                else:
                    price_col = "Adj Close" if "Adj Close" in raw.columns else "Close"
                    close_df = raw[[price_col]].rename(columns={price_col: eq_tickers[0]}) if price_col in raw.columns else pd.DataFrame()

                for t, qty in eq_map.items():
                    if t in close_df.columns:
                        prices = close_df[t].dropna()
                        if prices.empty:
                            continue
                        curr, scale = get_ticker_currency(t)
                        fx = get_exchange_rate(curr, "PLN")
                        series = prices * scale * qty * fx
                        series.index = pd.to_datetime(series.index).tz_localize(None)
                        series.name = t
                        history_series.append(series)
        except Exception as exc:
            logger.warning("Błąd pobierania historii portfela: %s", exc)

    if history_series:
        combined_df = pd.concat(history_series, axis=1).sort_index().ffill().bfill()
        date_index = combined_df.index
        history_series = [combined_df[col] for col in combined_df.columns]
    else:
        date_index = pd.date_range(start=start_date.date(), end=end_date.date(), freq="D")

    for idx, (bond_ticker, cost_pln, timestamp_iso) in enumerate(bonds_tuple):
        bond_values = []
        for d in date_index:
            d_naive = d.to_pydatetime().replace(tzinfo=None)
            val, _, _ = calculate_bond_value(bond_ticker, float(cost_pln), timestamp_iso, as_of_date=d_naive)
            bond_values.append(val)
        history_series.append(pd.Series(bond_values, index=date_index, name=f"BOND_{idx}"))

    if not history_series:
        return pd.Series(dtype=float)

    final_df = pd.concat(history_series, axis=1)
    return final_df.sum(axis=1)


def clear_portfolio_caches():
    """Czyści cache wyceny portfela po dodaniu, edycji lub usunięciu pozycji."""
    for fn in (
        get_valued_portfolio,
        get_portfolio_snapshot,
        get_batch_prices,
        get_portfolio_history_6m,
    ):
        try:
            fn.clear()
        except Exception:
            pass


def render_sidebar_profile():
    """Rysuje globalny profil użytkownika na pasku bocznym."""
    st.sidebar.markdown(
        f"""
        <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 20px;">
            <div style="background-color: #D4AF37; width: 45px; height: 45px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 20px;">
                🧑‍💻
            </div>
            <div>
                <h3 style="margin: 0; padding: 0; font-size: 18px; color: #F0F2F6;">Witaj, {DEFAULT_USER_NAME}!</h3>
                <p style="margin: 0; padding: 0; font-size: 12px; color: #8C9BB0;">{DEFAULT_USER_ROLE}</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar.container(border=True):
        with st.spinner("Aktualizowanie..."):
            try:
                total_value, profit = get_portfolio_snapshot()
                st.metric(
                    label="Twój Majątek (PLN)",
                    value=f"{total_value:,.0f} zł",
                    delta=f"{profit:+,.0f} zł (Całkowity)",
                )
            except Exception as e:
                st.metric("Twój Majątek", "Błąd", str(e))

    st.sidebar.markdown("---")
