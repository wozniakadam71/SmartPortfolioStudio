# Smart Portfolio Studio

Aplikacja webowa do analizy fundamentalnej, technicznej oraz zarządzania prywatnym portfelem inwestycyjnym, stworzona w języku Python (Streamlit).

## Autor
**Adam Woźniak**

## Moduły
1. **Start** (`0_Start.py`) — Puls rynku na żywo (S&P 500, DAX, Bitcoin, Złoto) i nawigacja.
2. **Analiza** (`pages/1_Analiza.py`) — Wykresy świecowe, wskaźniki (RSI Wildera, MACD, EMA), fundamenty, radar fundamentalny, metryki ryzyka (Sharpe Ratio, Max Drawdown), benchmark oraz symulator *Kup i Trzymaj*.
3. **Portfel** (`pages/2_Portfel.py`) — Rejestr inwestycji z obsługą walut, obligacji skarbowych (z archiwizacją po wykupie), złota fizycznego, koszyków ETF oraz importu z XTB CSV.
4. **Prognozy** (`pages/3_Prognozy.py`) — Kalkulator procentu składanego (*Rentier*) i symulator *Monte Carlo*.
5. **Narzędzia** (`pages/4_Narzedzia.py`) — Mapa korelacji oraz optymalizator portfela (*Markowitz Max Sharpe* w PLN).
6. **Historia** (`pages/5_Historia.py`) — Dziennik wszystkich transakcji i wpłat (włącznie z archiwalnymi obligacjami).
7. **Asystent AI** (`pages/6_AsystentAI.py`) — Czat z analitykiem Google Gemini z bieżącym kontekstem portfela.

## Technologie
* **Python 3.10+**
* **Streamlit** (interfejs użytkownika)
* **Pandas & NumPy** (obliczenia finansowe)
* **Plotly** (interaktywne wykresy)
* **yfinance** (pobieranie danych giełdowych i kursów FX)
* **PyPortfolioOpt** (optymalizacja Markowitza)
* **SQLite** (lokalna baza transakcji i listy obserwowanych)
* **Google Gemini SDK (`google-genai`)** (moduł Asystenta AI)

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

**Aplikacji NIE NALEŻY traktować jako porady inwestycyjnej. Prezentuje ona wyłącznie dane historyczne oraz wskaźniki statystyczne.**
