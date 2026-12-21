import os

import streamlit as st

from src.bonds import evaluate_bond
from src.data import get_macro_assumptions, get_valued_portfolio, render_sidebar_profile
from src.database import PortfolioDB

# Obsługa nowego SDK google-genai z płynnym fallbackiem do starszego google-generativeai
SDK_MODE = None
try:
    from google import genai as google_genai
    from google.genai import types as google_genai_types

    SDK_MODE = "new"
except ImportError:
    try:
        import google.generativeai as legacy_genai

        SDK_MODE = "legacy"
    except ImportError:
        SDK_MODE = None

AVAILABLE_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
]

st.set_page_config(page_title="Asystent AI", layout="wide")
st.title("🤖 Twój Prywatny Analityk AI (Gemini)")
render_sidebar_profile()

st.info(
    "Ten moduł analizuje Twój portfel przy pomocy sztucznej inteligencji. "
    "Pamiętaj: AI nie jest licencjonowanym doradcą finansowym i może się mylić. Decyzje podejmujesz Ty."
)

if SDK_MODE is None:
    st.error(
        "Brak zainstalowanego pakietu Google Gemini SDK. Zainstaluj: `pip install google-genai`"
    )
    st.stop()


def get_default_api_key() -> str:
    env_key = os.environ.get("GEMINI_API_KEY", "")
    if env_key:
        return env_key
    try:
        return str(st.secrets.get("GEMINI_API_KEY", ""))
    except Exception:
        return ""


def build_portfolio_context() -> str:
    """Buduje szczegółowy kontekst portfela (udziały %, zysk/strata w PLN, waluty) dla AI."""
    try:
        df = get_valued_portfolio()
        if df.empty:
            return "Użytkownik nie ma obecnie żadnych aktywów w portfelu."

        grouped = (
            df.groupby("ticker")
            .agg(
                Nazwa=("Nazwa", "first"),
                Kategoria=("Kategoria", "first"),
                Waluta=("Waluta", "first"),
                quantity=("quantity", "sum"),
                cost_pln=("Koszt (PLN)", "sum"),
                value_pln=("Wartość (PLN)", "sum"),
            )
            .reset_index()
        )
        total_value = float(grouped["value_pln"].sum())
        total_cost = float(grouped["cost_pln"].sum())
        total_profit = total_value - total_cost
        total_pct = (total_profit / total_cost * 100.0) if total_cost > 0 else 0.0

        lines = [
            f"Łączna wartość portfela (brutto): {total_value:,.2f} PLN",
            f"Łączny koszt zakupu: {total_cost:,.2f} PLN",
            f"Łączny wynik niezrealizowany (brutto): {total_profit:+,.2f} PLN ({total_pct:+.2f}%)",
            "",
            "Skład portfela:",
        ]
        for _, r in grouped.sort_values("value_pln", ascending=False).iterrows():
            share = (r["value_pln"] / total_value * 100.0) if total_value > 0 else 0.0
            pnl = r["value_pln"] - r["cost_pln"]
            pnl_pct = (pnl / r["cost_pln"] * 100.0) if r["cost_pln"] > 0 else 0.0
            lines.append(
                f"- {r['Nazwa']} ({r['ticker']}, {r['Kategoria']}, waluta: {r['Waluta']}): "
                f"ilość={r['quantity']:.6f}, wartość={r['value_pln']:,.2f} PLN ({share:.1f}% portfela), "
                f"koszt={r['cost_pln']:,.2f} PLN, wynik={pnl:+,.2f} PLN ({pnl_pct:+.2f}%)"
            )

        bonds_df = PortfolioDB().get_bonds(include_inactive=False)
        if not bonds_df.empty:
            f_cpi, f_nbp = get_macro_assumptions()
            lines.append("")
            lines.append(
                f"Szczegóły obligacji skarbowych (założenia: CPI={f_cpi:.1f}%, NBP={f_nbp:.2f}%):"
            )
            for _, b in bonds_df.iterrows():
                ev = evaluate_bond(b.to_dict(), forecast_cpi=f_cpi, forecast_nbp=f_nbp)
                lines.append(
                    f"- {b['series']} ({b['bond_type']}): {float(b['units']):.0f} szt., "
                    f"nominał={ev['nominal']:,.2f} PLN, oproc. bieżące={ev['current_rate_pct']:.2f}%, "
                    f"brutto={ev['gross_value']:,.2f} PLN, na rękę dziś netto={ev['total_net_value']:,.2f} PLN "
                    f"(opłata={ev['early_fee_pln']:.2f} PLN, Belka={ev['tax_pln']:.2f} PLN), "
                    f"wykup={b['maturity_date']}"
                )
        return "\n".join(lines)
    except Exception as exc:
        return f"Błąd odczytu portfela: {exc}"


# --- KONFIGURACJA W PANELU BOCZNYM ---
st.sidebar.markdown("### ⚙️ Konfiguracja")
default_key = get_default_api_key()
api_key = st.sidebar.text_input(
    "🔑 Klucz API (Google Gemini):",
    value=default_key,
    type="password",
)
st.sidebar.caption("Klucz wygenerujesz za darmo na: aistudio.google.com (lub ustaw GEMINI_API_KEY).")
chosen_model_name = st.sidebar.selectbox("Model Gemini:", options=AVAILABLE_MODELS, index=0)
st.sidebar.caption(f"Tryb SDK: `{'google-genai' if SDK_MODE == 'new' else 'google-generativeai (legacy)'}`")

if "ai_messages" not in st.session_state:
    st.session_state.ai_messages = []

if st.sidebar.button("🗑️ Wyczyść rozmowę"):
    st.session_state.ai_messages = []
    st.rerun()

if not api_key:
    st.warning("👈 Wklej swój klucz API w panelu bocznym, aby rozpocząć analizę.")
    st.stop()

portfolio_context = build_portfolio_context()
system_instruction = f"""
Jesteś chłodno kalkulującym, zaawansowanym analitykiem finansowym. Twoim celem jest pomoc użytkownikowi w zarządzaniu portfelem.

{portfolio_context}

Odpowiadaj konkretnie, podawaj ryzyka, posługuj się liczbami z portfela użytkownika.
Na końcu każdej odpowiedzi inwestycyjnej dodaj krótką informację, że nie jesteś licencjonowanym doradcą i decyzja należy do użytkownika.
""".strip()

st.sidebar.success(f"✅ Gotowy: {chosen_model_name}")

# --- HISTORIA CZATU ---
for msg in st.session_state.ai_messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# --- NOWE PYTANIE ---
if prompt := st.chat_input("O co chcesz zapytać? (np. 'Jakie są ryzyka mojego portfela?')"):
    st.session_state.ai_messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        message_placeholder = st.empty()
        try:
            full_response = ""

            if SDK_MODE == "new":
                client = google_genai.Client(api_key=api_key)
                contents = []
                for m in st.session_state.ai_messages:
                    role = "user" if m["role"] == "user" else "model"
                    contents.append(
                        google_genai_types.Content(
                            role=role,
                            parts=[google_genai_types.Part.from_text(text=m["content"])],
                        )
                    )
                config = google_genai_types.GenerateContentConfig(
                    system_instruction=system_instruction,
                )
                for chunk in client.models.generate_content_stream(
                    model=chosen_model_name,
                    contents=contents,
                    config=config,
                ):
                    if getattr(chunk, "text", None):
                        full_response += chunk.text
                        message_placeholder.markdown(full_response + "▌")
            else:
                legacy_genai.configure(api_key=api_key)
                model = legacy_genai.GenerativeModel(
                    model_name=chosen_model_name,
                    system_instruction=system_instruction,
                )
                chat_history = [
                    {
                        "role": "user" if m["role"] == "user" else "model",
                        "parts": [m["content"]],
                    }
                    for m in st.session_state.ai_messages[:-1]
                ]
                chat = model.start_chat(history=chat_history)
                for chunk in chat.send_message(prompt, stream=True):
                    if getattr(chunk, "text", None):
                        full_response += chunk.text
                        message_placeholder.markdown(full_response + "▌")

            message_placeholder.markdown(full_response)
            st.session_state.ai_messages.append({"role": "assistant", "content": full_response})
        except Exception as e:
            st.error(f"Wystąpił błąd komunikacji z API: {e}")
