import pandas as pd
import numpy as np


class StockAnalyzer:
    """
    Klasa analityczna przetwarzająca dane giełdowe na wskaźniki techniczne i metryki ryzyka.
    Wykorzystuje biblioteki Pandas (operacje wektorowe) i NumPy (operacje matematyczne).
    """

    def __init__(self, df):
        clean_df = df.copy()
        if isinstance(clean_df.columns, pd.MultiIndex):
            clean_df.columns = clean_df.columns.get_level_values(0)
        clean_df = clean_df.loc[:, ~clean_df.columns.duplicated()]
        self.df = clean_df
        self.rsi = None
        self.volatility = None

    def calculate_returns(self):
        """Oblicza dzienne procentowe stopy zwrotu potrzebne przy dalszych obliczeniach."""
        self.df["Returns"] = self.df["Close"].pct_change()
        return self.df

    def calculate_volatility(self):
        """Oblicza zmienność jako odchylenie standardowe dziennych zwrotów."""
        if "Returns" not in self.df.columns:
            self.calculate_returns()
        vol = self.df["Returns"].std()
        self.volatility = float(vol) if pd.notna(vol) else 0.0
        return self.volatility

    def calculate_ema(self, short_window=12, long_window=26):
        """Oblicza Wykładnicze Średnie Kroczące (EMA)."""
        self.df["EMA_short"] = self.df["Close"].ewm(span=short_window, adjust=False).mean()
        self.df["EMA_long"] = self.df["Close"].ewm(span=long_window, adjust=False).mean()

    def calculate_macd(self):
        """Oblicza wskaźnik MACD (Moving Average Convergence Divergence)."""
        if "EMA_short" not in self.df.columns or "EMA_long" not in self.df.columns:
            self.calculate_ema()
        self.df["MACD"] = self.df["EMA_short"] - self.df["EMA_long"]
        self.df["MACD_signal"] = self.df["MACD"].ewm(span=9, adjust=False).mean()

    def calculate_rsi(self, window=14):
        """
        Oblicza RSI (Relative Strength Index) metodą wygładzania Wildera (RMA),
        zabezpieczając przypadki graniczne (brak spadków lub płaska cena).
        """
        delta = self.df["Close"].diff()
        gain = delta.clip(lower=0)
        loss = (-delta).clip(lower=0)

        avg_gain = gain.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()

        rsi = pd.Series(index=self.df.index, dtype=float)
        zero_loss = avg_loss == 0
        both_zero = zero_loss & (avg_gain == 0)
        normal = ~zero_loss & avg_gain.notna() & avg_loss.notna()

        rsi.loc[zero_loss & (avg_gain > 0)] = 100.0
        rsi.loc[both_zero] = 50.0
        rsi.loc[normal] = 100.0 - (100.0 / (1.0 + (avg_gain.loc[normal] / avg_loss.loc[normal])))

        self.df["RSI"] = rsi
        self.rsi = self.df["RSI"]
        return self.df["RSI"]

    def get_risk_metrics(self, risk_free_rate: float = 0.0):
        """Oblicza wskaźniki efektywności inwestycji: Sharpe Ratio i Max Drawdown."""
        if "Returns" not in self.df.columns:
            self.calculate_returns()

        returns = self.df["Returns"].dropna()
        if returns.empty:
            return {"sharpe_ratio": 0.0, "max_drawdown": 0.0}

        daily_rf = risk_free_rate / 252.0
        mean_return = returns.mean()
        std_return = returns.std()

        if pd.isna(std_return) or std_return == 0:
            sharpe_ratio = 0.0
        else:
            sharpe_ratio = float(((mean_return - daily_rf) / std_return) * np.sqrt(252))

        cumulative_returns = (1 + returns).cumprod()
        running_max = cumulative_returns.cummax()
        drawdown = (cumulative_returns / running_max) - 1
        max_drawdown = drawdown.min()

        return {
            "sharpe_ratio": sharpe_ratio,
            "max_drawdown": float(max_drawdown) if pd.notna(max_drawdown) else 0.0,
        }

    def basic_stats(self):
        """Zwraca podstawowe statystyki opisowe dla szeregu czasowego cen."""
        close = self.df["Close"].dropna()
        if close.empty:
            return {
                "średnia cena": 0.0,
                "mediana ceny": 0.0,
                "min cena": 0.0,
                "max cena": 0.0,
            }
        return {
            "średnia cena": float(close.mean()),
            "mediana ceny": float(close.median()),
            "min cena": float(close.min()),
            "max cena": float(close.max()),
        }