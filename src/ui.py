"""Centralny motyw wizualny (Obsidian & Gold) oraz helpery UI/Plotly dla Smart Portfolio Studio."""

from __future__ import annotations

import html
from typing import Callable

THEME = {
    "bg": "#0B0F17",
    "card": "#131926",
    "card_glass": "rgba(19, 25, 38, 0.88)",
    "border": "rgba(255, 255, 255, 0.08)",
    "border_gold": "rgba(212, 175, 55, 0.32)",
    "text": "#EDF2F7",
    "muted": "#94A3B8",
    "gold": "#D4AF37",
    "gold_soft": "#F5C542",
    "green": "#10B981",
    "red": "#F43F5E",
    "blue": "#3B82F6",
    "purple": "#A78BFA",
    "amber": "#F59E0B",
    "cyan": "#06B6D4",
    "grid": "rgba(148, 163, 184, 0.12)",
}

ASSET_COLOR_MAP = {
    "📈 Akcje / ETF": "#3B82F6",
    "🏦 Obligacje / Bezpieczne": "#10B981",
    "🥇 Surowce / Złoto": "#D4AF37",
    "🪙 Krypto": "#F59E0B",
}

CURRENCY_COLOR_MAP = {
    "PLN": "#10B981",
    "USD": "#3B82F6",
    "EUR": "#D4AF37",
    "GBP": "#A78BFA",
    "CHF": "#06B6D4",
}

CHART_COLORS = [
    "#3B82F6",
    "#10B981",
    "#D4AF37",
    "#A78BFA",
    "#F59E0B",
    "#06B6D4",
    "#EC4899",
    "#F43F5E",
]

_TX_TYPE_COLORS = {
    "BUY": "#10B981",
    "SELL": "#F43F5E",
    "DIVIDEND": "#D4AF37",
    "OBLIGACJE": "#38BDF8",
}

_APP_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

.stApp {
    background-color: #0B0F17;
    background-image:
        radial-gradient(ellipse 80% 40% at 50% -10%, rgba(212, 175, 55, 0.09), transparent 70%),
        radial-gradient(ellipse 50% 35% at 100% 0%, rgba(59, 130, 246, 0.05), transparent 60%);
    color: #EDF2F7;
}

.block-container {
    padding-top: 4.25rem !important;
    padding-bottom: 2.5rem !important;
}

/* Ukrycie zbędnych elementów chrome Streamlita */
footer, .stDeployButton, [data-testid="stDecoration"] {
    display: none !important;
}

header[data-testid="stHeader"] {
    background: transparent !important;
    backdrop-filter: none !important;
}

/* Panel boczny */
section[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0E1420 0%, #0A0E16 100%) !important;
    border-right: 1px solid rgba(255, 255, 255, 0.06);
}

[data-testid="stSidebarNavLink"] {
    border-radius: 10px !important;
    margin: 2px 6px !important;
    padding: 0.45rem 0.75rem !important;
    transition: background-color 0.2s ease, border-color 0.2s ease;
    border: 1px solid transparent;
}

[data-testid="stSidebarNavLink"]:hover {
    background-color: rgba(212, 175, 55, 0.09) !important;
    border-color: rgba(212, 175, 55, 0.20);
}

[data-testid="stSidebarNavLink"][aria-current="page"] {
    background: linear-gradient(90deg, rgba(212, 175, 55, 0.18), rgba(212, 175, 55, 0.04)) !important;
    border: 1px solid rgba(212, 175, 55, 0.35) !important;
    color: #F8FAFC !important;
    font-weight: 600;
}

/* Karty z obramowaniem */
[data-testid="stVerticalBlockBorderWrapper"] {
    background: rgba(19, 25, 38, 0.88);
    border: 1px solid rgba(255, 255, 255, 0.08) !important;
    border-radius: 14px !important;
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.25);
    transition: border-color 0.2s ease, box-shadow 0.2s ease, transform 0.2s ease;
}

[data-testid="stVerticalBlockBorderWrapper"]:hover {
    border-color: rgba(212, 175, 55, 0.28) !important;
    box-shadow: 0 10px 26px rgba(0, 0, 0, 0.34);
}

/* Metryki KPI */
[data-testid="stMetricLabel"] {
    color: #94A3B8 !important;
    font-size: 0.78rem !important;
    font-weight: 500 !important;
    letter-spacing: 0.03em;
    text-transform: uppercase;
}

[data-testid="stMetricValue"] {
    font-variant-numeric: tabular-nums;
    font-weight: 700 !important;
    color: #F8FAFC !important;
    letter-spacing: -0.015em;
}

[data-testid="stMetricDelta"] {
    font-variant-numeric: tabular-nums;
    font-weight: 600 !important;
    background: rgba(255, 255, 255, 0.04);
    border-radius: 999px;
    padding: 2px 9px;
    display: inline-flex;
    align-items: center;
    width: fit-content;
    margin-top: 2px;
}

/* Zakładki jako segmented pills */
[data-testid="stTabs"] [data-baseweb="tab-list"] {
    gap: 6px;
    background: rgba(15, 21, 33, 0.9);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 12px;
    padding: 5px;
    margin-bottom: 0.85rem;
}

[data-testid="stTabs"] button[data-baseweb="tab"] {
    background: transparent !important;
    border-radius: 9px !important;
    border: 1px solid transparent !important;
    padding: 0.45rem 0.95rem !important;
    color: #94A3B8 !important;
    font-weight: 500 !important;
    transition: all 0.18s ease;
    height: auto !important;
}

[data-testid="stTabs"] button[data-baseweb="tab"]:hover {
    color: #F8FAFC !important;
    background: rgba(255, 255, 255, 0.05) !important;
}

[data-testid="stTabs"] button[data-baseweb="tab"][aria-selected="true"] {
    background: rgba(212, 175, 55, 0.16) !important;
    border: 1px solid rgba(212, 175, 55, 0.45) !important;
    color: #F8FAFC !important;
    font-weight: 600 !important;
}

[data-baseweb="tab-highlight"],
[data-baseweb="tab-border"] {
    display: none !important;
}

/* Przyciski */
button[kind="primary"] {
    background: linear-gradient(135deg, #D4AF37 0%, #F5C542 100%) !important;
    color: #0B0F17 !important;
    border: none !important;
    border-radius: 10px !important;
    font-weight: 600 !important;
    box-shadow: 0 4px 14px rgba(212, 175, 55, 0.28);
    transition: filter 0.18s ease, transform 0.18s ease;
}

button[kind="primary"]:hover {
    filter: brightness(1.06);
    transform: translateY(-1px);
}

button[kind="secondary"] {
    background: rgba(19, 25, 38, 0.9) !important;
    color: #EDF2F7 !important;
    border: 1px solid rgba(255, 255, 255, 0.12) !important;
    border-radius: 10px !important;
    font-weight: 500 !important;
    transition: border-color 0.18s ease, background-color 0.18s ease;
}

button[kind="secondary"]:hover {
    border-color: rgba(212, 175, 55, 0.5) !important;
    background: rgba(212, 175, 55, 0.10) !important;
    color: #F8FAFC !important;
}

/* Expandery, tabele, separatory */
[data-testid="stExpander"] {
    background: rgba(19, 25, 38, 0.72) !important;
    border: 1px solid rgba(255, 255, 255, 0.08) !important;
    border-radius: 12px !important;
}

[data-testid="stDataFrame"] {
    border-radius: 10px !important;
    overflow: hidden;
    font-variant-numeric: tabular-nums;
}

hr {
    border: none !important;
    height: 1px !important;
    background: linear-gradient(90deg, rgba(255, 255, 255, 0.02), rgba(255, 255, 255, 0.10), rgba(255, 255, 255, 0.02)) !important;
    margin: 1.25rem 0 !important;
}

/* Klasy pomocnicze nagłówka, nawigacji i cytatu */
.sps-hero {
    margin: 0.25rem 0 1.1rem 0;
    padding-bottom: 0.95rem;
    position: relative;
}

.sps-hero::after {
    content: "";
    position: absolute;
    left: 0;
    bottom: 0;
    width: 100%;
    height: 1px;
    background: linear-gradient(90deg, rgba(212, 175, 55, 0.65) 0%, rgba(212, 175, 55, 0.12) 45%, rgba(255, 255, 255, 0.02) 100%);
}

.sps-badge {
    display: inline-block;
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #F5C542;
    background: rgba(212, 175, 55, 0.12);
    border: 1px solid rgba(212, 175, 55, 0.34);
    border-radius: 999px;
    padding: 3px 10px;
    margin-bottom: 0.45rem;
}

.sps-title {
    margin: 0 !important;
    padding: 0 !important;
    font-size: 2.05rem !important;
    font-weight: 700 !important;
    letter-spacing: -0.025em;
    line-height: 1.2 !important;
    color: #F8FAFC !important;
}

.sps-subtitle {
    margin: 0.35rem 0 0 0 !important;
    font-size: 0.95rem !important;
    color: #94A3B8 !important;
    line-height: 1.45;
}

.sps-nav-desc {
    color: #94A3B8;
    font-size: 0.84rem;
    line-height: 1.45;
    margin-top: 0.25rem;
}

.sps-quote-box {
    border-left: 3px solid #D4AF37;
    padding: 0.35rem 0 0.35rem 1rem;
    margin: 0.3rem 0;
}

.sps-quote-text {
    color: #E2E8F0;
    font-style: italic;
    font-size: 0.98rem;
    line-height: 1.55;
    margin: 0 0 0.45rem 0;
}

.sps-quote-author {
    color: #D4AF37;
    font-size: 0.82rem;
    font-weight: 600;
    margin: 0;
}

.sps-profile-card {
    display: flex;
    align-items: center;
    gap: 12px;
    background: linear-gradient(135deg, rgba(19, 25, 38, 0.95), rgba(15, 20, 31, 0.92));
    border: 1px solid rgba(212, 175, 55, 0.22);
    border-radius: 14px;
    padding: 12px;
    margin-bottom: 14px;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.28);
}

.sps-profile-avatar {
    background: linear-gradient(135deg, #D4AF37 0%, #F5C542 100%);
    width: 44px;
    height: 44px;
    min-width: 44px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
    box-shadow: 0 0 16px rgba(212, 175, 55, 0.32);
}

.sps-profile-name {
    margin: 0;
    padding: 0;
    font-size: 16px;
    font-weight: 700;
    color: #F8FAFC;
    line-height: 1.25;
}

.sps-profile-role {
    margin: 2px 0 0 0;
    padding: 0;
    font-size: 12px;
    color: #94A3B8;
    line-height: 1.25;
}

/* Pasek celu finansowego na Dashboardzie */
.sps-goal-header {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
}

.sps-goal-title {
    font-size: 0.98rem;
    font-weight: 600;
    color: #F8FAFC;
    margin: 0;
}

.sps-goal-stats {
    font-size: 0.88rem;
    color: #CBD5E1;
    font-variant-numeric: tabular-nums;
}

.sps-goal-stats strong {
    color: #F5C542;
}

.sps-goal-track {
    width: 100%;
    height: 12px;
    background: #0B0F17;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 999px;
    overflow: hidden;
}

.sps-goal-fill {
    height: 100%;
    background: linear-gradient(90deg, #B8860B 0%, #D4AF37 55%, #F5C542 100%);
    border-radius: 999px;
    box-shadow: 0 0 12px rgba(212, 175, 55, 0.35);
    transition: width 0.35s ease;
}

.sps-goal-foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 8px;
    font-size: 0.8rem;
    color: #94A3B8;
    font-variant-numeric: tabular-nums;
}
</style>
"""


def apply_app_theme() -> None:
    """Wstrzykuje globalny motyw CSS (Obsidian & Gold) do bieżącej strony Streamlita."""
    import streamlit as st

    st.markdown(_APP_CSS, unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str = "", badge: str = "") -> None:
    """Renderuje spójny nagłówek strony z opcjonalną etykietą i podtytułem."""
    import streamlit as st

    badge_html = (
        f'<div class="sps-badge">{html.escape(str(badge))}</div>' if badge else ""
    )
    subtitle_html = (
        f'<p class="sps-subtitle">{html.escape(str(subtitle))}</p>' if subtitle else ""
    )
    st.markdown(
        f"""
        <div class="sps-hero">
            {badge_html}
            <h1 class="sps-title">{html.escape(str(title))}</h1>
            {subtitle_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def style_plotly_chart(
    fig,
    *,
    height: int | None = None,
    title: str | None = None,
    showlegend: bool | None = None,
    hovermode: str | None = None,
    is_pie: bool = False,
    is_polar: bool = False,
    is_heatmap: bool = False,
):
    """Nakłada spójny styl dark-fintech na wykres Plotly."""
    layout_kwargs: dict = {
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": dict(
            family="Inter, -apple-system, BlinkMacSystemFont, sans-serif",
            color="#CBD5E1",
            size=12,
        ),
        "colorway": list(CHART_COLORS),
        "hoverlabel": dict(
            bgcolor="#0F172A",
            bordercolor="rgba(212, 175, 55, 0.45)",
            font=dict(color="#F8FAFC", size=12),
        ),
    }

    if height is not None:
        layout_kwargs["height"] = height
    if title is not None:
        layout_kwargs["title"] = dict(
            text=title,
            font=dict(color="#F8FAFC", size=15),
            x=0.0,
            xanchor="left",
        )
    if showlegend is not None:
        layout_kwargs["showlegend"] = showlegend
    if hovermode is not None:
        layout_kwargs["hovermode"] = hovermode

    if is_polar:
        layout_kwargs["polar"] = dict(
            bgcolor="rgba(0,0,0,0)",
            radialaxis=dict(
                gridcolor="rgba(148,163,184,0.18)",
                linecolor="rgba(148,163,184,0.18)",
                tickfont=dict(color="#94A3B8"),
            ),
            angularaxis=dict(
                gridcolor="rgba(148,163,184,0.18)",
                linecolor="rgba(148,163,184,0.18)",
                tickfont=dict(color="#E2E8F0"),
            ),
        )

    fig.update_layout(**layout_kwargs)

    if not is_pie and not is_polar and not is_heatmap:
        fig.update_xaxes(
            showgrid=False,
            linecolor="rgba(148,163,184,0.18)",
            tickfont=dict(color="#94A3B8"),
            automargin=True,
        )
        fig.update_yaxes(
            showgrid=True,
            gridcolor="rgba(148,163,184,0.12)",
            zerolinecolor="rgba(148,163,184,0.22)",
            tickfont=dict(color="#94A3B8"),
            automargin=True,
        )
    elif is_heatmap:
        fig.update_xaxes(showgrid=False, tickfont=dict(color="#E2E8F0"), automargin=True)
        fig.update_yaxes(showgrid=False, tickfont=dict(color="#E2E8F0"), automargin=True)

    if is_pie:
        fig.update_traces(
            textfont=dict(color="#F8FAFC"),
            marker=dict(line=dict(color="#0B0F17", width=2)),
        )

    return fig


def style_signed_pnl(val) -> str:
    """Koloruje wartości dodatnie na szmaragdowo, ujemne na różowo-czerwono, zero neutralnie."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if val > 0:
            return "color: #10B981; font-weight: 600;"
        if val < 0:
            return "color: #F43F5E; font-weight: 600;"
    return "color: #94A3B8;"


def style_tx_type(val) -> str:
    """Koloruje etykietę typu operacji (BUY, SELL, DIVIDEND, OBLIGACJE)."""
    key = str(val or "").strip().upper()
    color = _TX_TYPE_COLORS.get(key)
    if color:
        return f"color: {color}; font-weight: 600;"
    return "color: #CBD5E1;"


def apply_column_style(styler, func: Callable, subset):
    """Bezpiecznie nakłada funkcję stylującą na kolumny DataFrame Styler (kompatybilność pandas)."""
    if hasattr(styler, "map"):
        return styler.map(func, subset=subset)
    return styler.applymap(func, subset=subset)


def compute_goal_progress(current_pln: float, target_pln: float) -> dict:
    """Wylicza statystyki postępu realizacji celu finansowego."""
    cur = float(current_pln or 0.0)
    tgt = float(target_pln or 0.0)
    if tgt <= 0:
        return {
            "pct": 0.0,
            "clamped_pct": 0.0,
            "remaining_pln": 0.0,
            "excess_pln": 0.0,
            "reached": False,
        }
    pct = (cur / tgt) * 100.0
    clamped = max(0.0, min(100.0, pct))
    return {
        "pct": pct,
        "clamped_pct": clamped,
        "remaining_pln": max(0.0, tgt - cur),
        "excess_pln": max(0.0, cur - tgt),
        "reached": bool(cur >= tgt),
    }


def mask_value(text: str, hidden: bool, placeholder: str = "•••• zł") -> str:
    """Maskuje kwotę tekstową, gdy włączony jest tryb prywatności."""
    return placeholder if hidden else str(text)


def is_privacy_mode() -> bool:
    """Zwraca True, gdy użytkownik włączył tryb prywatności w panelu bocznym."""
    import streamlit as st

    return bool(st.session_state.get("_privacy_mode", False))
