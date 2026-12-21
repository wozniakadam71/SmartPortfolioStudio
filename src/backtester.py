import pandas as pd

class SimpleBacktester:
    """
    Służy do weryfikacji teoretycznego wyniku inwestycji na danych historycznych.
    W tej wersji implementuje strategię pasywną 'Buy & Hold' (Benchmark).
    """
    def __init__(self, data: pd.DataFrame, initial_capital: float = 10000.0):
        self.data = data
        self.initial_capital = initial_capital

    def run_strategy(self):
        """
        Symuluje zakup aktywów na początku dostępnego okresu i sprzedaż na końcu.
        Zwraca słownik z metrykami wydajności (ROI, Zysk, Wartość końcowa).
        """
        #Sprawdzenie posiadania danych
        if self.data is None or self.data.empty:
            return None

        #Test wystarczająco dużo danych
        if len(self.data) < 2:
            print(" Za mało danych do obliczenia zwrotu (wymagane min. 2 punkty w czasie).")
            return None

        #Cena zakupu (pierwszy dostępny dzień)
        start_price = self.data["Close"].iloc[0]
        #Cena sprzedaży (ostatni dostępny dzień)
        end_price = self.data["Close"].iloc[-1]

        #Zabezpieczenie przed zerową ceną
        if start_price == 0:
            return None

        #Ilosc akcji do kupienia za dostepny kapital
        shares = self.initial_capital / start_price
        #Wycena na koniec okresu
        final_value = shares * end_price
        #Zysk
        profit = final_value - self.initial_capital
        #ROI - stopa zwrotu w procentach
        roi = (profit / self.initial_capital) * 100

        #Zwracanie wyniku jako slownik
        return {
            "start_price": start_price,
            "end_price": end_price,
            "shares": shares,
            "initial_capital": self.initial_capital,
            "final_value": final_value,
            "profit": profit,
            "roi": roi,
            "start_date": self.data.index[0],
            "end_date": self.data.index[-1]
        }

    def run_dca_comparison(self):
        """
        Porównuje inwestycję jednorazową (Lump Sum) z regularnym uśrednianiem
        ceny zakupu raz w miesiącu (DCA) dla tego samego łącznego kapitału.
        """
        if self.data is None or self.data.empty or "Close" not in self.data.columns:
            return None

        close = self.data["Close"].squeeze().dropna()
        if len(close) < 2:
            return None

        start_price = float(close.iloc[0])
        if start_price <= 0:
            return None

        # Jednorazowo (Lump Sum)
        ls_shares = self.initial_capital / start_price
        lump_sum_curve = close * ls_shares
        ls_final = float(lump_sum_curve.iloc[-1])
        ls_profit = ls_final - self.initial_capital
        ls_roi = (ls_profit / self.initial_capital) * 100.0

        # Regularnie co miesiąc (pierwsza dostępna sesja w każdym miesiącu kalendarzowym)
        idx_dt = pd.to_datetime(close.index)
        month_keys = list(zip(idx_dt.year, idx_dt.month))
        buy_positions = []
        seen_months = set()
        for pos, mk in enumerate(month_keys):
            if mk not in seen_months:
                seen_months.add(mk)
                buy_positions.append(pos)

        months_count = max(1, len(buy_positions))
        monthly_chunk = self.initial_capital / months_count

        dca_shares_delta = pd.Series(0.0, index=close.index, dtype=float)
        dca_cash_delta = pd.Series(0.0, index=close.index, dtype=float)
        for pos in buy_positions:
            p = float(close.iloc[pos])
            if p > 0:
                dca_shares_delta.iloc[pos] = monthly_chunk / p
                dca_cash_delta.iloc[pos] = monthly_chunk

        dca_shares_cum = dca_shares_delta.cumsum()
        dca_invested = dca_cash_delta.cumsum()
        dca_curve = dca_shares_cum * close
        dca_final = float(dca_curve.iloc[-1])
        dca_profit = dca_final - self.initial_capital
        dca_roi = (dca_profit / self.initial_capital) * 100.0

        curves_df = pd.DataFrame(
            {
                "Jednorazowo (Lump Sum)": lump_sum_curve.astype(float),
                "Regularnie (DCA)": dca_curve.astype(float),
                "Wpłacony kapitał (DCA)": dca_invested.astype(float),
            },
            index=close.index,
        )

        return {
            "lump_sum_final": ls_final,
            "lump_sum_profit": ls_profit,
            "lump_sum_roi": ls_roi,
            "dca_final": dca_final,
            "dca_profit": dca_profit,
            "dca_roi": dca_roi,
            "months_count": months_count,
            "monthly_chunk": monthly_chunk,
            "curves_df": curves_df,
        }