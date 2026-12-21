# Smart Portfolio Studio

Aplikacja webowa do analizy fundamentalnej i technicznej oraz kompleksowego zarządzania prywatnym portfelem inwestycyjnym (akcje, ETF-y, krypto, złoto i polskie obligacje skarbowe), stworzona w języku Python (**Streamlit**).

## Autor
**Adam Woźniak**

## Moduły
1. **Dashboard Startowy (`0_Start.py`)** — Puls rynku na żywo (S&P 500, DAX, Bitcoin, Złoto), KPI portfela (brutto i netto), wykres alokacji wg klas aktywów, najbliższe zdarzenia obligacyjne oraz ostatnie operacje.
2. **Analiza (`pages/1_Analiza.py`)** — Wykresy świecowe, wyszukiwanie spółek z katalogu `stocks_list.csv`, wskaźniki (RSI Wildera, MACD, EMA), panel sygnałów technicznych, fundamenty, radar fundamentalny, metryki ryzyka (Sharpe Ratio, Max Drawdown), benchmark oraz symulator **Jednorazowo (Lump Sum) vs Regularnie (DCA)**.
3. **Portfel (`pages/2_Portfel.py`)**:
   * **Przegląd Portfela:** obsługa zakupów (`BUY`), sprzedaży (`SELL`), dywidend (`DIVIDEND`), złota w gramach, dynamicznych koszyków ETF oraz pełnego importera **XTB (`.xlsx` i `.csv`)** z podglądem i deduplikacją; **prawdziwa krzywa kapitału** od pierwszej transakcji z **XIRR**, **TWR**, **Max Drawdown** i benchmarkiem **PME** w PLN; eksport `.xlsx`/`.csv` oraz kopia całej bazy `portfolio.db`.
   * **Obligacje Skarbowe:** pełny silnik dla `OTS`, `ROR`, `DOR`, `TOS`, `COI`, `EDO` — indeksacja CPI/NBP + marża, podłoga deflacyjna 0%, kapitalizacja vs wypłaty okresowe, opłata za wcześniejszy wykup (bez naruszania nominału), 19% podatek Belki, wycena *„na rękę dziś”*, kalendarz zdarzeń i harmonogram okresów.
   * **Koszyki i Ustawienia:** edycja własnych koszyków ETF (wykorzystywanych w *Automacie ETF* i *Rebalancingu DCA*) oraz profilu użytkownika.
4. **Prognozy (`pages/3_Prognozy.py`)** — Kalkulator procentu składanego (*Rentier*) z uwzględnieniem **inflacji** i **podatku Belki (19%)** oraz symulator *Monte Carlo*.
5. **Narzędzia (`pages/4_Narzedzia.py`)** — Mapa korelacji, optymalizator portfela (*Markowitz Max Sharpe / Min Volatility* w PLN z limitem wagi) oraz **Rebalancing (DCA)** metodą samych dokupów (z możliwością wczytania własnego koszyka ETF).
6. **Operacje, Dywidendy i Podatki (`pages/5_Historia.py`)** — 3-zakładkowe centrum: dziennik operacji (`BUY`/`SELL`/`DIVIDEND`/`OBLIGACJE`), zarejestrowane dywidendy + kalendarz z Yahoo Finance oraz szacunkowy **kalkulator podatku Belki (PIT-38 / FIFO)** z obsługą **IKE/IKZE**, oficjalnych kursów **NBP (D-1)** i eksportu `.csv`.

## Technologie
* **Python 3.10+**
* **Streamlit** (interfejs użytkownika)
* **Pandas & NumPy** (obliczenia finansowe)
* **Plotly** (interaktywne wykresy)
* **yfinance** (dane giełdowe, dywidendy i kursy FX)
* **NBP API (`api.nbp.pl`)** (oficjalne kursy średnie D-1 do PIT-38)
* **PyPortfolioOpt** (optymalizacja Markowitza)
* **OpenPyXL & XlsxWriter** (import/eksport plików Excel)
* **SQLite** (lokalna baza z automatyczną migracją schematu)

## Instrukcja Uruchomienia

### Krok 1: Przygotowanie środowiska
```bash
# Windows
python -m venv .venv
.venv\Scripts\activate

# Mac/Linux
python3 -m venv .venv
source .venv/bin/activate
```

### Krok 2: Instalacja bibliotek
```bash
pip install -r requirements.txt
```

### Krok 3: Uruchomienie aplikacji
```bash
streamlit run 0_Start.py
```

### Krok 4: Testy jednostkowe
```bash
python -m unittest discover -s tests -v
```

---
*Projekt zrealizowany przy wsparciu sztucznej inteligencji (Google Gemini).*

**Aplikacji NIE NALEŻY traktować jako porady inwestycyjnej ani podatkowej. Prezentuje ona wyłącznie dane historyczne, symulacje i szacunkowe wyliczenia statystyczne.**
