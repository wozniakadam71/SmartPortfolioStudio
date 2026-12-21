import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.config import format_asset_name
from src.data import get_exchange_rate, get_ticker_currency, render_sidebar_profile
from src.database import PortfolioDB

st.set_page_config(page_title="Historia Transakcji", layout="wide")
st.title("📜 Historia Transakcji")
render_sidebar_profile()

db = PortfolioDB()
df = db.get_portfolio(include_matured=True)

if df.empty:
    st.info("Brak transakcji w bazie.")
    st.stop()

# --- CZYSZCZENIE I PRZELICZENIE NA PLN ---
df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
df["Nazwa"] = df["ticker"].apply(lambda t: format_asset_name(t, with_emoji=True))


def oblicz_pozycje_pln(row):
    t = str(row["ticker"])
    qty = float(row["quantity"])
    price = float(row["avg_price"])
    purchase_date = row["timestamp"].date() if pd.notna(row["timestamp"]) else None
    stored_curr = row.get("currency")
    stored_fx = row.get("fx_rate")

    if t.startswith("#OBLIGACJE"):
        return pd.Series(["PLN", qty * price])

    if pd.notna(stored_curr) and str(stored_curr).strip():
        currency = str(stored_curr).strip().upper()
    elif t == "GC=F" and price > 6000:
        # Zgodność wsteczna dla starszych wpisów złota w PLN/oz
        currency = "PLN"
    else:
        currency, _ = get_ticker_currency(t)

    if currency == "PLN":
        return pd.Series(["PLN", qty * price])

    if pd.notna(stored_fx) and float(stored_fx) > 0:
        fx = float(stored_fx)
    else:
        fx = get_exchange_rate(currency, "PLN", purchase_date)

    return pd.Series([currency, qty * price * fx])


df[["Waluta zakupu", "Wartość zakupu (PLN)"]] = df.apply(oblicz_pozycje_pln, axis=1)

# --- KPI ---
st.markdown("### 📊 Podsumowanie")
k1, k2, k3, k4 = st.columns(4)

with k1:
    with st.container(border=True):
        st.metric("Liczba transakcji", len(df))
with k2:
    with st.container(border=True):
        st.metric("Unikalne aktywa", df["ticker"].nunique())
with k3:
    with st.container(border=True):
        min_ts = df["timestamp"].min()
        pierwsza = min_ts.strftime("%d.%m.%Y") if pd.notna(min_ts) else "---"
        st.metric("Pierwsza transakcja", pierwsza)
with k4:
    with st.container(border=True):
        total_wplat = df["Wartość zakupu (PLN)"].sum()
        st.metric("Łączna kwota wpłat", f"{total_wplat:,.0f} PLN")

# --- WYKRES WPŁAT W CZASIE ---
st.markdown("---")
st.subheader("📈 Historia Wpłat w Czasie")

with st.container(border=True):
    df_sorted = df.dropna(subset=["timestamp"]).sort_values("timestamp").copy()
    df_sorted["Skumulowane wpłaty (PLN)"] = df_sorted["Wartość zakupu (PLN)"].cumsum()

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=df_sorted["timestamp"],
            y=df_sorted["Skumulowane wpłaty (PLN)"],
            mode="lines+markers",
            name="Skumulowane wpłaty",
            line=dict(color="#00CC96", width=3),
            marker=dict(size=6),
            hovertemplate="%{x|%d.%m.%Y}<br>Łącznie: %{y:,.0f} PLN<extra></extra>",
        )
    )
    fig.update_layout(
        height=350,
        hovermode="x unified",
        margin=dict(l=20, r=20, t=20, b=20),
        yaxis_title="PLN",
        xaxis_title="",
    )
    st.plotly_chart(fig, use_container_width=True)

# --- WYKRES WPŁAT PER AKTYWO ---
st.markdown("---")
st.subheader("🏦 Ile Wpłaciłeś w Każde Aktywo")

with st.container(border=True):
    df_per_asset = df.groupby("Nazwa")["Wartość zakupu (PLN)"].sum().sort_values(ascending=True).reset_index()

    fig2 = go.Figure(
        go.Bar(
            x=df_per_asset["Wartość zakupu (PLN)"],
            y=df_per_asset["Nazwa"],
            orientation="h",
            marker_color="#636EFA",
            text=df_per_asset["Wartość zakupu (PLN)"].apply(lambda x: f"{x:,.0f} PLN"),
            textposition="outside",
        )
    )
    fig2.update_layout(
        height=400,
        margin=dict(l=20, r=100, t=20, b=20),
        xaxis_title="Wpłacona kwota (PLN)",
        yaxis_title="",
    )
    st.plotly_chart(fig2, use_container_width=True)

# --- TABELA TRANSAKCJI ---
st.markdown("---")
st.subheader("📋 Wszystkie Transakcje")

with st.container(border=True):
    col_f1, col_f2 = st.columns(2)
    with col_f1:
        dostepne_nazwy = ["Wszystkie"] + sorted(df["Nazwa"].unique().tolist())
        filtr_aktywo = st.selectbox("Filtruj po aktywie:", dostepne_nazwy)
    with col_f2:
        min_date = df["timestamp"].dropna().min()
        default_from = min_date.date() if pd.notna(min_date) else pd.Timestamp.now().date()
        filtr_od = st.date_input("Od daty:", default_from)

    df_filtered = df.copy()
    if filtr_aktywo != "Wszystkie":
        df_filtered = df_filtered[df_filtered["Nazwa"] == filtr_aktywo]
    df_filtered = df_filtered[df_filtered["timestamp"].isna() | (df_filtered["timestamp"].dt.date >= filtr_od)]

    # Sortowanie po prawdziwej dacie (przed zamianą na tekst!)
    df_filtered = df_filtered.sort_values("timestamp", ascending=False, na_position="last")

    display = df_filtered[
        ["timestamp", "Nazwa", "quantity", "avg_price", "Waluta zakupu", "Wartość zakupu (PLN)"]
    ].copy()
    display.columns = ["Data", "Aktywo", "Ilość", "Cena zakupu", "Waluta", "Wartość (PLN)"]
    display["Data"] = display["Data"].dt.strftime("%d.%m.%Y %H:%M").fillna("---")

    st.dataframe(
        display.style.format(
            {
                "Ilość": "{:.6f}",
                "Cena zakupu": "{:,.4f}",
                "Wartość (PLN)": "{:,.2f} zł",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )
