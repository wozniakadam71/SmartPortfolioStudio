# Konfiguracja i stałe dla całej aplikacji

DEFAULT_USER_NAME = "Inwestor"
DEFAULT_USER_ROLE = "Inwestor Detaliczny"

PREDEFINED_TICKERS = [
    "AAPL",
    "NVDA",
    "MSFT",
    "TSLA",
    "BTC-USD",
    "ETH-USD",
    "CDR.WA",
    "KGH.WA",
    "DNP.WA",
    "XTB.WA",
]

# Ładne nazwy dla tickerów
PRETTY_NAMES = {
    # ETF Globalny
    "CSPX.L": "S&P 500 (ETF)",
    "IWDA.L": "Rynki Rozwinięte (ETF)",
    "VWRA.L": "Cały Świat (ETF)",
    "CNDX.L": "NASDAQ 100 (ETF)",
    # ETF Polska + EM
    "IBCJ.DE": "MSCI Poland (ETF)",
    "IS3N.DE": "Wschodzące EM (ETF)",
    # Polskie akcje
    "XTB.WA": "XTB",
    "SNT.WA": "SYNEKTIK",
    "CBF.WA": "CYBER_FOLKS",
    "TOA.WA": "TOYA",
    "LPP.WA": "LPP",
    "DNP.WA": "DINO POLSKA",
    "CDR.WA": "CD Projekt",
    "APM": "🇺🇸 Aptorum Group",
    # Surowce
    "GC=F": "Złoto (Fizyczne)",
    "GLD": "🥇 Złoto (ETF)",
    # Krypto
    "BTC-USD": "₿ Bitcoin",
    "ETH-USD": "Ξ Ethereum",
    "XRP-USD": "✕ XRP",
    # Indeksy
    "ES=F": "🇺🇸 S&P 500 (Fut)",
    "^GDAXI": "🇩🇪 DAX",
}

# Jawna mapa walut dla tickerów, gdzie sam sufiks giełdy bywa mylący (np. ETF-y USD na LSE)
TICKER_CURRENCIES = {
    "CSPX.L": "USD",
    "IWDA.L": "USD",
    "VWRA.L": "USD",
    "CNDX.L": "USD",
    "IBCJ.DE": "EUR",
    "IS3N.DE": "EUR",
    "GC=F": "USD",
    "GLD": "USD",
    "BTC-USD": "USD",
    "ETH-USD": "USD",
    "XRP-USD": "USD",
}

# Awaryjne przybliżone kursy względem PLN używane wyłącznie przy całkowitym braku dostępu do API FX
FALLBACK_FX_TO_PLN = {
    "PLN": 1.0,
    "USD": 4.0,
    "EUR": 4.3,
    "GBP": 5.0,
    "CHF": 4.5,
}

# Główne indeksy rynkowe i waluty (używane w 0_Start.py)
MARKET_INDICES = {
    "🇺🇸 S&P 500": "ES=F",
    "🇩🇪 DAX": "^GDAXI",
    "₿ Bitcoin": "BTC-USD",
    "🥇 Złoto": "GC=F",
    "💵 USD/PLN": "USDPLN=X",
    "💶 EUR/PLN": "EURPLN=X",
}

PORTFOLIO_BENCHMARKS = {
    "Brak": None,
    "S&P 500 (SPY w PLN)": "SPY",
    "MSCI World (IWDA.L w PLN)": "IWDA.L",
    "NASDAQ 100 (QQQ w PLN)": "QQQ",
    "WIG20 TR (ETF Beta)": "ETFBW20TR.WA",
    "Złoto (GLD w PLN)": "GLD",
}


# --- KATEGORIE I FORMATOWANIE ---
def assign_category(ticker):
    """Zwraca kategorię aktywa na podstawie symbolu."""
    t = (ticker or "").upper()
    if "OBLIGACJE" in t or t.startswith("#"):
        return "🏦 Obligacje / Bezpieczne"
    if "GC=F" in t or "GLD" in t or "GOLD" in t or "SI=F" in t:
        return "🥇 Surowce / Złoto"
    if "BTC" in t or "ETH" in t or "-USD" in t or "-EUR" in t or "CRYPTO" in t:
        return "🪙 Krypto"
    return "📈 Akcje / ETF"


def infer_currency_from_ticker(ticker: str, fallback: str = "USD") -> str:
    """Rozpoznaje walutę notowania aktywa na podstawie mapy lub sufiksu tickera."""
    t = (ticker or "").upper().strip()
    if not t:
        return fallback
    if t.startswith("#") or "OBLIGACJE" in t:
        return "PLN"
    if t in TICKER_CURRENCIES:
        return TICKER_CURRENCIES[t]
    if t.endswith(".WA"):
        return "PLN"
    if t.endswith((".DE", ".PA", ".AS", ".MI")) or "-EUR" in t:
        return "EUR"
    if "-USD" in t or t.endswith("=F"):
        return "USD"
    if t.endswith(".L"):
        return "GBP"
    return fallback


def format_asset_name(ticker: str, with_emoji: bool = False) -> str:
    """Zwraca czytelną nazwę aktywa (w tym dla obligacji skarbowych)."""
    t = str(ticker or "")
    if t.startswith("#OBLIGACJE"):
        parts = t.split("_")
        label = f"Obligacje {parts[1]} {parts[2]}" if len(parts) >= 3 else t.lstrip("#")
        return f"🏦 {label}" if with_emoji else label
    return PRETTY_NAMES.get(t, t)


BASKET_1_STRATEGY = {
    "CSPX.L": 0.25,
    "IWDA.L": 0.25,
    "VWRA.L": 0.25,
    "CNDX.L": 0.25,
}

BASKET_2_STRATEGY = {
    "IBCJ.DE": 0.30,
    "IS3N.DE": 0.70,
}