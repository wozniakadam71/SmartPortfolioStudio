"""Silnik wyceny i harmonogramu polskich obligacji skarbowych (OTS, ROR, DOR, TOS, COI, EDO)."""

import calendar
import re
from datetime import date, datetime

import pandas as pd

FACE_VALUE = 100.0
BELKA_TAX_RATE = 0.19
DEFAULT_FORECAST_CPI = 3.5
DEFAULT_FORECAST_NBP = 4.5

BOND_SPECS: dict[str, dict] = {
    "OTS": {
        "name": "3-miesięczne stałoprocentowe (OTS)",
        "term_months": 3,
        "period_months": 3,
        "compounding": True,
        "rate_mode": "fixed",
        "default_first_rate": 3.00,
        "default_margin": 0.00,
        "default_early_fee": 0.00,
        "forfeit_interest_on_early": True,
    },
    "ROR": {
        "name": "1-roczne zmiennoprocentowe (ROR)",
        "term_months": 12,
        "period_months": 1,
        "compounding": False,
        "rate_mode": "nbp",
        "default_first_rate": 5.25,
        "default_margin": 0.00,
        "default_early_fee": 0.50,
        "forfeit_interest_on_early": False,
    },
    "DOR": {
        "name": "2-letnie zmiennoprocentowe (DOR)",
        "term_months": 24,
        "period_months": 1,
        "compounding": False,
        "rate_mode": "nbp",
        "default_first_rate": 5.40,
        "default_margin": 0.15,
        "default_early_fee": 0.70,
        "forfeit_interest_on_early": False,
    },
    "TOS": {
        "name": "3-letnie stałoprocentowe (TOS)",
        "term_months": 36,
        "period_months": 12,
        "compounding": True,
        "rate_mode": "fixed",
        "default_first_rate": 5.65,
        "default_margin": 0.00,
        "default_early_fee": 1.00,
        "forfeit_interest_on_early": False,
    },
    "COI": {
        "name": "4-letnie indeksowane inflacją (COI)",
        "term_months": 48,
        "period_months": 12,
        "compounding": False,
        "rate_mode": "cpi",
        "default_first_rate": 6.00,
        "default_margin": 1.50,
        "default_early_fee": 2.00,
        "forfeit_interest_on_early": False,
    },
    "EDO": {
        "name": "10-letnie indeksowane inflacją (EDO)",
        "term_months": 120,
        "period_months": 12,
        "compounding": True,
        "rate_mode": "cpi",
        "default_first_rate": 6.25,
        "default_margin": 2.00,
        "default_early_fee": 3.00,
        "forfeit_interest_on_early": False,
    },
}

# Przybliżone historyczne średnioroczne odczyty inflacji CPI GUS (% r/r)
HISTORICAL_CPI_ANNUAL: dict[int, float] = {
    2020: 3.4,
    2021: 5.1,
    2022: 14.4,
    2023: 11.4,
    2024: 3.6,
    2025: 3.8,
}

# Przybliżone historyczne poziomy stopy referencyjnej NBP (%)
HISTORICAL_NBP_ANNUAL: dict[int, float] = {
    2020: 0.10,
    2021: 1.75,
    2022: 6.75,
    2023: 5.75,
    2024: 5.75,
    2025: 5.00,
}


def _to_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None or pd.isna(value):
        return date.today()
    return pd.to_datetime(value).date()


def add_months(d: date, months: int) -> date:
    """Dodaje (lub odejmuje) określoną liczbę miesięcy z przycięciem dnia do końca miesiąca."""
    total_months = (d.year * 12 + (d.month - 1)) + months
    year = total_months // 12
    month = (total_months % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def calculate_maturity_date(purchase_date: date, bond_type: str) -> date:
    """Wylicza datę wykupu obligacji na podstawie typu i daty zakupu."""
    btype = str(bond_type).upper()
    spec = BOND_SPECS.get(btype, BOND_SPECS["EDO"])
    return add_months(_to_date(purchase_date), spec["term_months"])


def suggest_bond_series(bond_type: str, purchase_date: date) -> str:
    """Generuje oficjalny kod serii obligacji (np. EDO1236, TOS1229, COI1230)."""
    btype = str(bond_type).upper()
    maturity = calculate_maturity_date(purchase_date, btype)
    return f"{btype}{maturity.month:02d}{maturity.year % 100:02d}"


def lookup_cpi(ref_date: date, forecast_cpi: float = DEFAULT_FORECAST_CPI) -> tuple[float, bool]:
    """Zwraca (inflacja_CPI_pct, czy_historyczna) dla podanej daty referencyjnej."""
    if ref_date.year in HISTORICAL_CPI_ANNUAL:
        return float(HISTORICAL_CPI_ANNUAL[ref_date.year]), True
    return float(forecast_cpi), False


def lookup_nbp(ref_date: date, forecast_nbp: float = DEFAULT_FORECAST_NBP) -> tuple[float, bool]:
    """Zwraca (stopa_NBP_pct, czy_historyczna) dla podanej daty referencyjnej."""
    if ref_date.year in HISTORICAL_NBP_ANNUAL:
        return float(HISTORICAL_NBP_ANNUAL[ref_date.year]), True
    return float(forecast_nbp), False


def parse_legacy_bond_ticker(ticker: str, cost_pln: float, timestamp) -> dict:
    """
    Parsuje stary format tickera `#OBLIGACJE_<NAZWA>_<STAWKA>%_<WYKUP>`
    na ustrukturyzowany słownik zgodny z tabelą `bonds`.
    """
    raw = str(ticker or "")
    parts = raw.split("_")
    raw_name = parts[1].upper() if len(parts) >= 2 else "EDO"

    bond_type = "EDO"
    for candidate in BOND_SPECS:
        if raw_name.startswith(candidate):
            bond_type = candidate
            break
    spec = BOND_SPECS[bond_type]

    rate_match = re.search(r"_([\d\.]+)%", raw)
    first_rate = float(rate_match.group(1)) if rate_match else float(spec["default_first_rate"])

    purchase_dt = _to_date(timestamp)
    maturity_match = re.search(r"_(\d{4}-\d{2}-\d{2})$", raw)
    if maturity_match:
        maturity_dt = datetime.strptime(maturity_match.group(1), "%Y-%m-%d").date()
    else:
        maturity_dt = calculate_maturity_date(purchase_dt, bond_type)

    units = float(cost_pln) / FACE_VALUE if cost_pln > 0 else 1.0
    series = raw_name if len(raw_name) >= 5 else suggest_bond_series(bond_type, purchase_dt)

    return {
        "series": series,
        "bond_type": bond_type,
        "units": units,
        "purchase_date": purchase_dt.isoformat(),
        "maturity_date": maturity_dt.isoformat(),
        "first_rate": first_rate,
        "margin": float(spec["default_margin"]),
        "early_redemption_fee": float(spec["default_early_fee"]),
        "notes": f"Zmigrowano z {raw}",
    }


def build_bond_schedule(
    bond: dict,
    as_of_date: date | None = None,
    forecast_cpi: float = DEFAULT_FORECAST_CPI,
    forecast_nbp: float = DEFAULT_FORECAST_NBP,
) -> list[dict]:
    """Buduje pełny harmonogram okresów odsetkowych dla serii obligacji."""
    ref_today = _to_date(as_of_date) if as_of_date is not None else date.today()
    btype = str(bond.get("bond_type", "EDO")).upper()
    spec = BOND_SPECS.get(btype, BOND_SPECS["EDO"])

    purchase_dt = _to_date(bond["purchase_date"])
    maturity_dt = (
        _to_date(bond["maturity_date"])
        if bond.get("maturity_date")
        else calculate_maturity_date(purchase_dt, btype)
    )
    units = float(bond["units"])
    nominal = units * FACE_VALUE
    first_rate = float(bond["first_rate"])
    margin = float(bond.get("margin") or 0.0)
    period_months = spec["period_months"]
    compounding = spec["compounding"]
    rate_mode = spec["rate_mode"]

    schedule: list[dict] = []
    opening_principal = nominal
    p_start = purchase_dt
    period_no = 1

    while p_start < maturity_dt:
        p_end = min(add_months(p_start, period_months), maturity_dt)
        actual_months = period_months

        if period_no == 1:
            rate_pct = first_rate
            rate_source = "Stawka 1. okresu"
        elif rate_mode == "fixed":
            rate_pct = first_rate
            rate_source = "Stałe"
        elif rate_mode == "cpi":
            cpi_val, is_hist = lookup_cpi(add_months(p_start, -2), forecast_cpi)
            rate_pct = max(0.0, cpi_val) + margin
            rate_source = "CPI (hist.) + marża" if is_hist else "CPI (prognoza) + marża"
        else:  # nbp
            nbp_val, is_hist = lookup_nbp(p_start, forecast_nbp)
            rate_pct = max(0.0, nbp_val + margin)
            rate_source = "NBP (hist.) + marża" if is_hist else "NBP (prognoza) + marża"

        gross_interest = opening_principal * (rate_pct / 100.0) * (actual_months / 12.0)
        net_interest = gross_interest * (1.0 - BELKA_TAX_RATE)

        if compounding:
            payout_type = "Wykup" if p_end >= maturity_dt and period_no == 1 else "Kapitalizacja"
        else:
            payout_type = "Wypłata odsetek"

        if ref_today >= p_end:
            status = "Zakończony"
        elif ref_today >= p_start:
            status = "Bieżący"
        else:
            status = "Przyszły"

        schedule.append(
            {
                "period_no": period_no,
                "start_date": p_start,
                "end_date": p_end,
                "rate_pct": round(rate_pct, 4),
                "rate_source": rate_source,
                "opening_principal": opening_principal,
                "gross_interest": gross_interest,
                "net_interest": net_interest,
                "payout_type": payout_type,
                "status": status,
            }
        )

        if compounding:
            opening_principal += gross_interest
        else:
            opening_principal = nominal

        p_start = p_end
        period_no += 1

    return schedule


def evaluate_bond(
    bond: dict,
    as_of_date: date | None = None,
    forecast_cpi: float = DEFAULT_FORECAST_CPI,
    forecast_nbp: float = DEFAULT_FORECAST_NBP,
) -> dict:
    """
    Oblicza dokładną wycenę serii obligacji na dzień `as_of_date`:
    nominał, wartość brutto, opłatę za wcześniejszy wykup, podatek Belki (19%)
    oraz wartość netto „na rękę” (przy dzisiejszym wykupie).
    """
    ref_today = _to_date(as_of_date) if as_of_date is not None else date.today()
    btype = str(bond.get("bond_type", "EDO")).upper()
    spec = BOND_SPECS.get(btype, BOND_SPECS["EDO"])

    purchase_dt = _to_date(bond["purchase_date"])
    maturity_dt = (
        _to_date(bond["maturity_date"])
        if bond.get("maturity_date")
        else calculate_maturity_date(purchase_dt, btype)
    )
    units = float(bond["units"])
    nominal = units * FACE_VALUE
    early_fee_per_unit = float(bond.get("early_redemption_fee") or 0.0)
    compounding = spec["compounding"]
    forfeit_early = spec["forfeit_interest_on_early"]

    schedule = build_bond_schedule(
        bond,
        as_of_date=ref_today,
        forecast_cpi=forecast_cpi,
        forecast_nbp=forecast_nbp,
    )

    is_matured = ref_today >= maturity_dt
    days_to_maturity = (maturity_dt - ref_today).days

    if ref_today < purchase_dt:
        return {
            "nominal": nominal,
            "gross_value": nominal,
            "gross_profit": 0.0,
            "gross_profit_pct": 0.0,
            "net_redemption_value": nominal,
            "paid_interest_gross": 0.0,
            "paid_interest_net": 0.0,
            "accrued_current_gross": 0.0,
            "early_fee_pln": 0.0,
            "tax_pln": 0.0,
            "total_net_value": nominal,
            "net_profit": 0.0,
            "net_profit_pct": 0.0,
            "current_rate_pct": float(bond["first_rate"]),
            "is_matured": False,
            "days_to_maturity": days_to_maturity,
            "next_event_date": schedule[0]["end_date"] if schedule else maturity_dt,
            "next_event_type": schedule[0]["payout_type"] if schedule else "Wykup",
            "schedule": schedule,
        }

    capitalized_value = nominal
    paid_interest_gross = 0.0
    accrued_current_gross = 0.0
    current_rate_pct = float(bond["first_rate"])
    next_event_date = None
    next_event_type = None

    for p in schedule:
        p_start = p["start_date"]
        p_end = p["end_date"]
        if ref_today >= p_end:
            if compounding:
                capitalized_value += p["gross_interest"]
            else:
                paid_interest_gross += p["gross_interest"]
            current_rate_pct = p["rate_pct"]
        elif ref_today >= p_start:
            total_days = max(1, (p_end - p_start).days)
            elapsed_days = max(0, (ref_today - p_start).days)
            accrued_current_gross = p["gross_interest"] * (elapsed_days / total_days)
            current_rate_pct = p["rate_pct"]
            next_event_date = p_end
            next_event_type = "Wykup" if p_end >= maturity_dt else p["payout_type"]
            break
        else:
            if next_event_date is None:
                next_event_date = p_end
                next_event_type = "Wykup" if p_end >= maturity_dt else p["payout_type"]
            break

    paid_interest_net = paid_interest_gross * (1.0 - BELKA_TAX_RATE)

    if compounding:
        total_gross_interest = (capitalized_value - nominal) + accrued_current_gross
        gross_value = nominal + total_gross_interest

        if is_matured:
            early_fee_pln = 0.0
            tax_pln = total_gross_interest * BELKA_TAX_RATE
            net_redemption_value = nominal + total_gross_interest - tax_pln
        elif forfeit_early:
            early_fee_pln = total_gross_interest
            tax_pln = 0.0
            net_redemption_value = nominal
        else:
            raw_fee = early_fee_per_unit * units
            # Opłata za wcześniejszy wykup nigdy nie może obniżyć wypłaty poniżej nominału
            early_fee_pln = min(total_gross_interest, raw_fee)
            taxable = max(0.0, total_gross_interest - early_fee_pln)
            tax_pln = taxable * BELKA_TAX_RATE
            net_redemption_value = nominal + taxable - tax_pln

        total_net_value = net_redemption_value
    else:
        gross_value = nominal + paid_interest_gross + accrued_current_gross
        if is_matured:
            early_fee_pln = 0.0
            current_tax = accrued_current_gross * BELKA_TAX_RATE
            net_redemption_value = nominal + accrued_current_gross - current_tax
        else:
            raw_fee = early_fee_per_unit * units
            early_fee_pln = min(accrued_current_gross, raw_fee)
            taxable_current = max(0.0, accrued_current_gross - early_fee_pln)
            current_tax = taxable_current * BELKA_TAX_RATE
            net_redemption_value = nominal + taxable_current - current_tax

        tax_pln = (paid_interest_gross * BELKA_TAX_RATE) + current_tax
        total_net_value = net_redemption_value + paid_interest_net

    gross_profit = gross_value - nominal
    gross_profit_pct = (gross_profit / nominal * 100.0) if nominal > 0 else 0.0
    net_profit = total_net_value - nominal
    net_profit_pct = (net_profit / nominal * 100.0) if nominal > 0 else 0.0

    return {
        "nominal": float(nominal),
        "gross_value": float(gross_value),
        "gross_profit": float(gross_profit),
        "gross_profit_pct": float(gross_profit_pct),
        "net_redemption_value": float(net_redemption_value),
        "paid_interest_gross": float(paid_interest_gross),
        "paid_interest_net": float(paid_interest_net),
        "accrued_current_gross": float(accrued_current_gross),
        "early_fee_pln": float(early_fee_pln),
        "tax_pln": float(tax_pln),
        "total_net_value": float(total_net_value),
        "net_profit": float(net_profit),
        "net_profit_pct": float(net_profit_pct),
        "current_rate_pct": float(current_rate_pct),
        "is_matured": bool(is_matured),
        "days_to_maturity": int(days_to_maturity),
        "next_event_date": next_event_date,
        "next_event_type": next_event_type,
        "schedule": schedule,
    }


def get_upcoming_bond_events(
    bonds_df: pd.DataFrame,
    as_of_date: date | None = None,
    horizon_days: int | None = 365,
    forecast_cpi: float = DEFAULT_FORECAST_CPI,
    forecast_nbp: float = DEFAULT_FORECAST_NBP,
) -> pd.DataFrame:
    """Zwraca chronologiczny kalendarz nadchodzących odsetek, zmian okresu i wykupów obligacji."""
    columns = [
        "Data",
        "Za ile dni",
        "Seria",
        "Typ",
        "Zdarzenie",
        "Kwota brutto (PLN)",
        "Kwota netto (PLN)",
    ]
    if bonds_df is None or bonds_df.empty:
        return pd.DataFrame(columns=columns)

    ref_today = _to_date(as_of_date) if as_of_date is not None else date.today()
    events = []

    for _, row in bonds_df.iterrows():
        bond_dict = row.to_dict()
        maturity_dt = _to_date(bond_dict["maturity_date"])
        nominal = float(bond_dict["units"]) * FACE_VALUE
        schedule = build_bond_schedule(
            bond_dict,
            as_of_date=ref_today,
            forecast_cpi=forecast_cpi,
            forecast_nbp=forecast_nbp,
        )
        for p in schedule:
            event_dt = p["end_date"]
            days_left = (event_dt - ref_today).days
            if days_left < 0:
                continue
            if horizon_days is not None and days_left > horizon_days:
                continue

            is_final = event_dt >= maturity_dt
            if is_final:
                ev_label = "Wykup obligacji"
                gross_amt = p["opening_principal"] + p["gross_interest"]
                net_amt = p["opening_principal"] + p["net_interest"]
            elif p["payout_type"] == "Wypłata odsetek":
                ev_label = "Wypłata odsetek"
                gross_amt = p["gross_interest"]
                net_amt = p["net_interest"]
            else:
                ev_label = "Koniec okresu (kapitalizacja)"
                gross_amt = p["gross_interest"]
                net_amt = p["net_interest"]

            events.append(
                {
                    "Data": event_dt,
                    "Za ile dni": days_left,
                    "Seria": str(bond_dict["series"]),
                    "Typ": str(bond_dict["bond_type"]),
                    "Zdarzenie": ev_label,
                    "Kwota brutto (PLN)": float(gross_amt),
                    "Kwota netto (PLN)": float(net_amt),
                }
            )

    if not events:
        return pd.DataFrame(columns=columns)

    return pd.DataFrame(events, columns=columns).sort_values(["Data", "Seria"]).reset_index(drop=True)


def build_bond_ladder(
    bonds_df: pd.DataFrame,
    as_of_date: date | None = None,
    forecast_cpi: float = DEFAULT_FORECAST_CPI,
    forecast_nbp: float = DEFAULT_FORECAST_NBP,
) -> pd.DataFrame:
    """
    Buduje drabinę zapadalności obligacji — przyszłe przepływy pieniężne netto
    pogrupowane po roku kalendarzowym dla aktywnych serii.
    """
    columns = [
        "Rok",
        "Kapitał / Nominał (PLN)",
        "Odsetki netto (PLN)",
        "Łącznie netto (PLN)",
        "Liczba serii",
    ]
    if bonds_df is None or bonds_df.empty:
        return pd.DataFrame(columns=columns)

    ref_today = _to_date(as_of_date) if as_of_date is not None else date.today()
    yearly: dict[int, dict] = {}

    def _ensure_year(yr: int) -> dict:
        if yr not in yearly:
            yearly[yr] = {"principal": 0.0, "interest_net": 0.0, "series": set()}
        return yearly[yr]

    for _, row in bonds_df.iterrows():
        bond_dict = row.to_dict()
        status = str(bond_dict.get("status") or "ACTIVE").upper()
        if status != "ACTIVE":
            continue

        b_type = str(bond_dict.get("bond_type") or "").upper()
        spec = BOND_SPECS.get(b_type)
        if not spec:
            continue

        series_id = str(bond_dict.get("series") or b_type)
        maturity_dt = _to_date(bond_dict["maturity_date"])
        nominal = float(bond_dict["units"]) * FACE_VALUE
        schedule = build_bond_schedule(
            bond_dict,
            as_of_date=ref_today,
            forecast_cpi=forecast_cpi,
            forecast_nbp=forecast_nbp,
        )

        if spec["compounding"]:
            if maturity_dt > ref_today:
                total_gross_int = sum(float(p["gross_interest"]) for p in schedule)
                bucket = _ensure_year(maturity_dt.year)
                bucket["principal"] += nominal
                bucket["interest_net"] += total_gross_int * (1.0 - BELKA_TAX_RATE)
                bucket["series"].add(series_id)
        else:
            for p in schedule:
                end_dt = p["end_date"]
                if end_dt > ref_today:
                    bucket = _ensure_year(end_dt.year)
                    bucket["interest_net"] += float(p["net_interest"])
                    bucket["series"].add(series_id)
            if maturity_dt > ref_today:
                bucket = _ensure_year(maturity_dt.year)
                bucket["principal"] += nominal
                bucket["series"].add(series_id)

    if not yearly:
        return pd.DataFrame(columns=columns)

    rows = []
    for yr in sorted(yearly.keys()):
        data = yearly[yr]
        total_net = data["principal"] + data["interest_net"]
        rows.append(
            {
                "Rok": int(yr),
                "Kapitał / Nominał (PLN)": float(data["principal"]),
                "Odsetki netto (PLN)": float(data["interest_net"]),
                "Łącznie netto (PLN)": float(total_net),
                "Liczba serii": int(len(data["series"])),
            }
        )
    return pd.DataFrame(rows, columns=columns)


def compare_bond_early_switch(
    bond: dict,
    new_rate_pct: float,
    new_margin_pct: float | None = None,
    new_bond_type: str | None = None,
    as_of_date: date | None = None,
    forecast_cpi: float = DEFAULT_FORECAST_CPI,
    forecast_nbp: float = DEFAULT_FORECAST_NBP,
) -> dict:
    """
    Porównuje opłacalność wcześniejszego wykupu obecnej serii i zakupu nowej
    na wspólną datę końcową (termin wykupu starej serii).
    """
    ref_today = _to_date(as_of_date) if as_of_date is not None else date.today()
    old_maturity_dt = _to_date(bond["maturity_date"])
    target_type = str(new_bond_type or bond["bond_type"]).upper()
    if target_type not in BOND_SPECS:
        target_type = str(bond["bond_type"]).upper()
    spec = BOND_SPECS[target_type]

    ev_today = evaluate_bond(
        bond,
        as_of_date=ref_today,
        forecast_cpi=forecast_cpi,
        forecast_nbp=forecast_nbp,
    )
    days_remaining = (old_maturity_dt - ref_today).days
    reinvest_capital = float(ev_today["net_redemption_value"])
    early_exit_cost_pln = float(ev_today["early_fee_pln"])
    early_exit_tax_pln = float(ev_today["tax_pln"])

    if old_maturity_dt <= ref_today:
        return {
            "hold_future_net": reinvest_capital,
            "switch_final_net": reinvest_capital,
            "diff_pln": 0.0,
            "is_profitable": False,
            "reinvest_capital": reinvest_capital,
            "early_exit_cost_pln": early_exit_cost_pln,
            "early_exit_tax_pln": early_exit_tax_pln,
            "days_remaining": max(0, days_remaining),
            "target_type": target_type,
            "note": "Ta seria osiągnęła już termin wykupu — nie trzeba jej zrywać.",
        }

    ev_mat = evaluate_bond(
        bond,
        as_of_date=old_maturity_dt,
        forecast_cpi=forecast_cpi,
        forecast_nbp=forecast_nbp,
    )
    # Odejmujemy odsetki już wypłacone przed dniem dzisiejszym (są wspólne dla obu scenariuszy)
    hold_future_net = float(ev_mat["total_net_value"] - ev_today["paid_interest_net"])

    new_maturity_dt = calculate_maturity_date(ref_today, target_type)
    new_margin = float(spec["default_margin"] if new_margin_pct is None else new_margin_pct)
    new_bond = {
        "series": f"NOWA_{target_type}",
        "bond_type": target_type,
        "units": reinvest_capital / FACE_VALUE,
        "purchase_date": ref_today.isoformat(),
        "maturity_date": new_maturity_dt.isoformat(),
        "first_rate": float(new_rate_pct),
        "margin": new_margin,
        "early_redemption_fee": float(spec["default_early_fee"]),
    }

    ev_switch = evaluate_bond(
        new_bond,
        as_of_date=old_maturity_dt,
        forecast_cpi=forecast_cpi,
        forecast_nbp=forecast_nbp,
    )
    switch_final_net = float(ev_switch["total_net_value"])
    diff_pln = switch_final_net - hold_future_net

    note_parts = []
    if new_maturity_dt < old_maturity_dt:
        note_parts.append(
            f"Nowa seria ({target_type}) zapada wcześniej ({new_maturity_dt.strftime('%d.%m.%Y')}) "
            f"niż obecna ({old_maturity_dt.strftime('%d.%m.%Y')}) — kalkulator zatrzymuje naliczanie odsetek na dniu wykupu nowej serii."
        )
    elif new_maturity_dt > old_maturity_dt:
        note_parts.append(
            f"W dacie wykupu obecnej serii ({old_maturity_dt.strftime('%d.%m.%Y')}) nowa seria ({target_type}) "
            "uwzględnia koszt wcześniejszego wykupu, aby zachować uczciwe porównanie."
        )

    return {
        "hold_future_net": hold_future_net,
        "switch_final_net": switch_final_net,
        "diff_pln": float(diff_pln),
        "is_profitable": bool(diff_pln > 0.01),
        "reinvest_capital": reinvest_capital,
        "early_exit_cost_pln": early_exit_cost_pln,
        "early_exit_tax_pln": early_exit_tax_pln,
        "days_remaining": int(days_remaining),
        "target_type": target_type,
        "note": " ".join(note_parts),
    }
