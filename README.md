# Smart Portfolio Studio

Aplikacja webowa do analizy fundamentalnej i technicznej oraz kompleksowego zarządzania prywatnym portfelem inwestycyjnym (akcje, ETF-y, krypto, złoto i polskie obligacje skarbowe), stworzona w języku Python (**Streamlit**) w nowoczesnym motywie **dark fintech (Obsidian & Gold)**.

## Autor
**Adam Woźniak**

## Moduły
1. **Dashboard Startowy (`0_Start.py`)** — Puls rynku na żywo (`S&P 500`, `DAX`, `Bitcoin`, `Złoto`, `USD/PLN`, `EUR/PLN`), KPI portfela (brutto i netto), **złoty pasek celu majątkowego**, ekran *„Pierwsze kroki”* dla nowej bazy, wykres alokacji, najbliższe zdarzenia obligacyjne, ostatnie operacje oraz klikalne karty nawigacji.
2. **Analiza (`pages/1_Analiza.py`)**:
   * **Analiza Spółki:** wykresy świecowe (z linią Twojej średniej ceny zakupu dla posiadanych pozycji), wyszukiwanie z katalogu `stocks_list.csv`, RSI Wildera (strefy wykupienia/wyprzedania), MACD z histogramem, EMA, sygnały techniczne, radar fundamentalny, Sharpe/Max Drawdown, benchmark, symulator **Lump Sum vs DCA** oraz **kalkulator uśredniania ceny**.
   * **Porównanie Aktywów (2–5):** wspólny wykres `Start = 100` oraz tabela metryk (zwrot, zmienność, Sharpe, Max Drawdown, P/E, dywidenda).
3. **Portfel (`pages/2_Portfel.py`)**:
   * **Przegląd Portfela:** zakupy (`BUY`), sprzedaże (`SELL`), dywidendy (`DIVIDEND`), złoto w gramach (również darowizny z kosztem `0 zł`), własne koszyki ETF, **prawdziwa krzywa kapitału** (`Wartość PLN` / `Zwrot TWR %` / `Drawdown %` + miesięczna tabela zwrotów, `XIRR`, `TWR`, `Max Drawdown`, benchmark `PME`), **Mapa Portfela (Treemap)**, **Ekspozycja Walutowa** oraz **Geograficzny „X-Ray” Portfela (Mapa Świata ISO-3 + look-through ETF-ów)**.
   * **Importer XTB (`.xlsx` i `.csv`):** obsługa polskich i angielskich raportów (w tym `Open time (UTC)` / `Close time (UTC)`, `Open Commission` i obejście błędu `<dimension ref="A1"/>`), podgląd nowych operacji, automatyczna deduplikacja oraz czyszczenie samych akcji/ETF pod czysty re-import.
   * **Obligacje Skarbowe:** silnik dla `OTS`, `ROR`, `DOR`, `TOS`, `COI`, `EDO` (indeksacja CPI/NBP + marża, podłoga deflacyjna 0%, kapitalizacja vs wypłaty okresowe, opłata za wcześniejszy wykup bez naruszania nominału, 19% podatek Belki, wycena *„na rękę dziś”*), **drabina zapadalności**, **kalkulator opłacalności zamiany serii**, kalendarz zdarzeń i harmonogram okresów.
   * **Koszyki, Ustawienia i Bezpieczeństwo:** własne koszyki ETF, profil użytkownika, cel finansowy, **Miesięczny Raport Inwestora (HTML / do druku PDF przez `Ctrl+P`)**, eksport `.xlsx`/`.csv`, **kopia oraz przywracanie `portfolio.db`** (z walidacją SQLite i automatycznym `.before_restore.bak`).
4. **Prognozy (`pages/3_Prognozy.py`)** — Kalkulator procentu składanego (*Rentier*) z **inflacją**, **podatkiem Belki (19%)** i **kalkulatorem FIRE** (liczba FIRE, czas osiągnięcia, pasywny dochód miesięczny) oraz symulator *Monte Carlo*.
5. **Narzędzia (`pages/4_Narzedzia.py`)** — Mapa korelacji, optymalizator *Markowitza* (*Max Sharpe / Min Volatility* w PLN z limitem wagi), **Rebalancing (DCA)** oraz **Stress-Test Portfela** (gotowe scenariusze krachu + własne suwaki).
6. **Operacje, Dywidendy i Podatki (`pages/5_Historia.py`)** — 3-zakładkowe centrum: dziennik operacji (`BUY`/`SELL`/`DIVIDEND`/`OBLIGACJE`), zarejestrowane dywidendy + kalendarz z Yahoo Finance oraz szacunkowy **kalkulator podatku Belki (PIT-38 / FIFO)** z obsługą **IKE/IKZE**, oficjalnych kursów **NBP (D-1)** i eksportu `.csv`.
7. **Tryb Prywatności (panel boczny)** — jednym przełącznikiem ukrywa wszystkie kwoty w PLN na ekranie i w raporcie HTML, zostawiając procenty i wagi.

## Technologie
* **Python 3.10+**
* **Streamlit**, **Pandas**, **NumPy**, **Plotly**
* **yfinance** (dane giełdowe, dywidendy i kursy FX)
* **NBP API (`api.nbp.pl`)** (oficjalne kursy średnie D-1 do PIT-38)
* **PyPortfolioOpt** (optymalizacja Markowitza)
* **OpenPyXL & XlsxWriter** (import/eksport Excela)
* **SQLite** (lokalne bazy `portfolio.db` i `watchlist.db` — tworzone automatycznie przy pierwszym uruchomieniu, z automatyczną migracją schematu)

## Instrukcja Uruchomienia

### Najszybszy sposób (Windows — 1 klik)
Kliknij dwukrotnie plik **`start_app.bat`** w głównym folderze projektu.
Przy pierwszym uruchomieniu skrypt automatycznie utworzy środowisko `.venv`, zainstaluje wszystkie biblioteki z `requirements.txt` i uruchomi aplikację w przeglądarce.

Jeśli chcesz mieć ładny **skrót z ikoną aplikacji na Pulpicie**, kliknij dwukrotnie **`utworz_skrot_na_pulpicie.bat`** — utworzy on skrót *Smart Portfolio Studio* z ikoną `assets/app_icon.ico`.

### Ręcznie (terminal — Windows / macOS / Linux)
```bash
# 1. Środowisko wirtualne
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # macOS / Linux

# 2. Instalacja bibliotek
pip install -r requirements.txt

# 3. Uruchomienie aplikacji
streamlit run 0_Start.py
```

### Testy jednostkowe
```bash
python -m unittest discover -s tests -v
```

---
**Aplikacji NIE NALEŻY traktować jako porady inwestycyjnej ani podatkowej. Prezentuje ona wyłącznie dane historyczne, symulacje i szacunkowe wyliczenia statystyczne.**
