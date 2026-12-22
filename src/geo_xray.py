"""Geograficzny X-Ray portfela (zero importów Streamlit) — look-through ETF-ów i mapa świata ISO-3."""

from __future__ import annotations

import pandas as pd

REGION_NA = "🇺🇸 Ameryka Północna"
REGION_PL = "🇵🇱 Polska"
REGION_EU = "🇪🇺 Europa (bez PL)"
REGION_APAC = "🌏 Azja i Pacyfik"
REGION_EM = "🌍 Rynki Wschodzące / Inne"
REGION_GLOBAL = "🌐 Globalne (Złoto / Krypto)"

COUNTRY_META: dict[str, dict[str, str]] = {
    "USA": {"name": "USA", "region": REGION_NA},
    "CAN": {"name": "Kanada", "region": REGION_NA},
    "POL": {"name": "Polska", "region": REGION_PL},
    "GBR": {"name": "Wielka Brytania", "region": REGION_EU},
    "DEU": {"name": "Niemcy", "region": REGION_EU},
    "FRA": {"name": "Francja", "region": REGION_EU},
    "CHE": {"name": "Szwajcaria", "region": REGION_EU},
    "NLD": {"name": "Holandia", "region": REGION_EU},
    "SWE": {"name": "Szwecja", "region": REGION_EU},
    "ESP": {"name": "Hiszpania", "region": REGION_EU},
    "ITA": {"name": "Włochy", "region": REGION_EU},
    "DNK": {"name": "Dania", "region": REGION_EU},
    "IRL": {"name": "Irlandia", "region": REGION_EU},
    "JPN": {"name": "Japonia", "region": REGION_APAC},
    "AUS": {"name": "Australia", "region": REGION_APAC},
    "HKG": {"name": "Hongkong", "region": REGION_APAC},
    "SGP": {"name": "Singapur", "region": REGION_APAC},
    "CHN": {"name": "Chiny", "region": REGION_EM},
    "TWN": {"name": "Tajwan", "region": REGION_EM},
    "IND": {"name": "Indie", "region": REGION_EM},
    "KOR": {"name": "Korea Płd.", "region": REGION_EM},
    "BRA": {"name": "Brazylia", "region": REGION_EM},
    "ZAF": {"name": "RPA", "region": REGION_EM},
    "MEX": {"name": "Meksyk", "region": REGION_EM},
    "SAU": {"name": "Arabia Saudyjska", "region": REGION_EM},
}

# Przybliżone wagi geograficzne (look-through) popularnych ETF-ów
_SP500_GEO = {"USA": 1.0}
_NASDAQ_GEO = {"USA": 0.96, "NLD": 0.02, "CHN": 0.02}
_MSCI_WORLD_GEO = {
    "USA": 0.71,
    "JPN": 0.06,
    "GBR": 0.04,
    "FRA": 0.03,
    "CAN": 0.03,
    "CHE": 0.025,
    "DEU": 0.025,
    "AUS": 0.02,
    "NLD": 0.015,
    "SWE": 0.01,
    "DNK": 0.01,
    "ITA": 0.01,
    "ESP": 0.01,
    "SGP": 0.005,
}
_FTSE_ALL_WORLD_GEO = {
    "USA": 0.63,
    "JPN": 0.055,
    "GBR": 0.035,
    "CHN": 0.03,
    "FRA": 0.028,
    "CAN": 0.028,
    "DEU": 0.022,
    "CHE": 0.022,
    "TWN": 0.02,
    "IND": 0.02,
    "AUS": 0.018,
    "NLD": 0.012,
    "KOR": 0.012,
    "SWE": 0.01,
    "BRA": 0.008,
    "ITA": 0.008,
    "ESP": 0.008,
    "DNK": 0.008,
    "HKG": 0.006,
    "SGP": 0.005,
    "ZAF": 0.004,
    "MEX": 0.004,
    "SAU": 0.004,
    "POL": 0.003,
}
_EM_GEO = {
    "CHN": 0.27,
    "IND": 0.20,
    "TWN": 0.19,
    "KOR": 0.11,
    "BRA": 0.05,
    "SAU": 0.04,
    "ZAF": 0.035,
    "MEX": 0.025,
    "POL": 0.01,
    "HKG": 0.07,
}
_EURO_GEO = {
    "FRA": 0.24,
    "DEU": 0.20,
    "CHE": 0.14,
    "GBR": 0.14,
    "NLD": 0.09,
    "SWE": 0.05,
    "ITA": 0.05,
    "ESP": 0.05,
    "DNK": 0.04,
}
_EUROSTOXX50_GEO = {
    "FRA": 0.38,
    "DEU": 0.28,
    "NLD": 0.14,
    "ITA": 0.08,
    "ESP": 0.08,
    "IRL": 0.04,
}
_POLAND_GEO = {"POL": 1.0}
_GERMANY_GEO = {"DEU": 1.0}

ETF_GEO_WEIGHTS: dict[str, dict[str, float]] = {
    # S&P 500
    "CSPX.L": _SP500_GEO,
    "SXR8.DE": _SP500_GEO,
    "VUAA.L": _SP500_GEO,
    "VUAA.DE": _SP500_GEO,
    "SPY": _SP500_GEO,
    "VOO": _SP500_GEO,
    "IVV": _SP500_GEO,
    "ETFBSPXPL.WA": _SP500_GEO,
    # NASDAQ 100
    "CNDX.L": _NASDAQ_GEO,
    "EQQQ.DE": _NASDAQ_GEO,
    "SXRV.DE": _NASDAQ_GEO,
    "QQQ": _NASDAQ_GEO,
    # MSCI World / Developed
    "IWDA.L": _MSCI_WORLD_GEO,
    "EUNL.DE": _MSCI_WORLD_GEO,
    "SWDA.L": _MSCI_WORLD_GEO,
    "URTH": _MSCI_WORLD_GEO,
    # All-World / ACWI
    "VWRA.L": _FTSE_ALL_WORLD_GEO,
    "VWCE.DE": _FTSE_ALL_WORLD_GEO,
    "VWRL.L": _FTSE_ALL_WORLD_GEO,
    "IUSQ.DE": _FTSE_ALL_WORLD_GEO,
    "ISAC.L": _FTSE_ALL_WORLD_GEO,
    "VT": _FTSE_ALL_WORLD_GEO,
    "ACWI": _FTSE_ALL_WORLD_GEO,
    # Emerging Markets
    "IS3N.DE": _EM_GEO,
    "EIMI.L": _EM_GEO,
    "EMIM.AS": _EM_GEO,
    "VWO": _EM_GEO,
    "IEMG": _EM_GEO,
    # Polska
    "IBCJ.DE": _POLAND_GEO,
    "EPOL": _POLAND_GEO,
    "ETFBW20TR.WA": _POLAND_GEO,
    "ETFBM40TR.WA": _POLAND_GEO,
    "ETFBS80TR.WA": _POLAND_GEO,
    # Niemcy / Europa
    "ETFBDAXPL.WA": _GERMANY_GEO,
    "EXS1.DE": _GERMANY_GEO,
    "SX5E.DE": _EUROSTOXX50_GEO,
    "CSSX5E.DE": _EUROSTOXX50_GEO,
    "MEUD.PA": _EURO_GEO,
    "SMEA.L": _EURO_GEO,
}

_SUFFIX_TO_ISO3 = {
    ".WA": "POL",
    ".DE": "DEU",
    ".F": "DEU",
    ".L": "GBR",
    ".PA": "FRA",
    ".AS": "NLD",
    ".MI": "ITA",
    ".SW": "CHE",
    ".TO": "CAN",
    ".T": "JPN",
    ".HK": "HKG",
    ".ST": "SWE",
    ".MC": "ESP",
    ".CO": "DNK",
}


def _normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    total = sum(float(v) for v in weights.values() if float(v) > 0)
    if total <= 0:
        return {}
    return {k: float(v) / total for k, v in weights.items() if float(v) > 0}


def infer_ticker_geo_weights(ticker: str, category: str = "") -> tuple[dict[str, float], str]:
    """
    Zwraca krotkę `(wagi_iso3, źródło)` gdzie `źródło` to jedno z:
    `'country'`, `'etf'`, `'global'`.
    """
    t = str(ticker or "").strip().upper()
    cat = str(category or "").strip().lower()

    if t.startswith("#") or "OBLIGACJE" in t or "obligac" in cat:
        return {"POL": 1.0}, "country"

    if (
        "krypto" in cat
        or "złot" in cat
        or "zlot" in cat
        or "surowc" in cat
        or t in ("GC=F", "GLD", "SI=F")
        or "-USD" in t
        or "-EUR" in t
        or t.startswith(("BTC", "ETH", "XRP"))
    ):
        return {}, "global"

    if t in ETF_GEO_WEIGHTS:
        return _normalize_weights(ETF_GEO_WEIGHTS[t]), "etf"

    for suffix, iso3 in _SUFFIX_TO_ISO3.items():
        if t.endswith(suffix):
            return {iso3: 1.0}, "country"

    if t and "." not in t:
        return {"USA": 1.0}, "country"

    return {}, "global"


def calculate_geo_xray(valued_df: pd.DataFrame) -> dict:
    """
    Agreguje wartość portfela (PLN) na kraje ISO-3 oraz regiony geograficzne
    z wykorzystaniem rozbicia look-through dla popularnych ETF-ów.
    """
    empty_countries = pd.DataFrame(
        columns=["ISO3", "Kraj", "Region", "Wartość (PLN)", "Udział (%)"]
    )
    empty_regions = pd.DataFrame(columns=["Region", "Wartość (PLN)", "Udział (%)"])

    if valued_df is None or valued_df.empty:
        return {
            "countries_df": empty_countries,
            "regions_df": empty_regions,
            "total_pln": 0.0,
            "global_unassigned_pln": 0.0,
            "global_unassigned_pct": 0.0,
            "top_country_name": "---",
            "top_country_pct": 0.0,
            "etf_lookthrough_count": 0,
        }

    country_totals: dict[str, float] = {}
    global_total = 0.0
    total_pln = 0.0
    etf_tickers_seen: set[str] = set()

    for _, row in valued_df.iterrows():
        val = float(row.get("Wartość (PLN)") or 0.0)
        if val <= 0:
            continue
        tk = str(row.get("ticker") or "").strip().upper()
        cat = str(row.get("Kategoria") or "")
        total_pln += val

        weights, src_kind = infer_ticker_geo_weights(tk, cat)
        if src_kind == "etf":
            etf_tickers_seen.add(tk)

        if not weights:
            global_total += val
        else:
            for iso3, w in weights.items():
                country_totals[iso3] = country_totals.get(iso3, 0.0) + (val * w)

    if total_pln <= 0:
        return {
            "countries_df": empty_countries,
            "regions_df": empty_regions,
            "total_pln": 0.0,
            "global_unassigned_pln": 0.0,
            "global_unassigned_pct": 0.0,
            "top_country_name": "---",
            "top_country_pct": 0.0,
            "etf_lookthrough_count": 0,
        }

    c_rows = []
    region_totals: dict[str, float] = {}
    for iso3, val in country_totals.items():
        meta = COUNTRY_META.get(iso3, {"name": iso3, "region": REGION_EM})
        c_rows.append(
            {
                "ISO3": iso3,
                "Kraj": meta["name"],
                "Region": meta["region"],
                "Wartość (PLN)": float(val),
                "Udział (%)": float(val / total_pln * 100.0),
            }
        )
        reg = meta["region"]
        region_totals[reg] = region_totals.get(reg, 0.0) + float(val)

    if global_total > 0:
        region_totals[REGION_GLOBAL] = region_totals.get(REGION_GLOBAL, 0.0) + float(global_total)

    countries_df = (
        pd.DataFrame(c_rows).sort_values("Wartość (PLN)", ascending=False).reset_index(drop=True)
        if c_rows
        else empty_countries
    )
    r_rows = [
        {
            "Region": reg,
            "Wartość (PLN)": float(val),
            "Udział (%)": float(val / total_pln * 100.0),
        }
        for reg, val in region_totals.items()
    ]
    regions_df = (
        pd.DataFrame(r_rows).sort_values("Wartość (PLN)", ascending=False).reset_index(drop=True)
        if r_rows
        else empty_regions
    )

    if not countries_df.empty:
        top_country_name = str(countries_df.iloc[0]["Kraj"])
        top_country_pct = float(countries_df.iloc[0]["Udział (%)"])
    else:
        top_country_name = "Globalne"
        top_country_pct = float(global_total / total_pln * 100.0)

    return {
        "countries_df": countries_df,
        "regions_df": regions_df,
        "total_pln": float(total_pln),
        "global_unassigned_pln": float(global_total),
        "global_unassigned_pct": float(global_total / total_pln * 100.0),
        "top_country_name": top_country_name,
        "top_country_pct": top_country_pct,
        "etf_lookthrough_count": int(len(etf_tickers_seen)),
    }
