from contextlib import contextmanager
import sqlite3
import pandas as pd


@contextmanager
def _sqlite_connection(db_name: str):
    """Otwiera połączenie SQLite, zatwierdza/cofa transakcję i zawsze je zamyka."""
    conn = sqlite3.connect(db_name)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


class PortfolioDB:
    def __init__(self, db_name="portfolio.db"):
        self.db_name = db_name
        self.create_table()

    def _connect(self):
        return _sqlite_connection(self.db_name)

    def create_table(self):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS portfolio (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    avg_price REAL NOT NULL,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    currency TEXT DEFAULT NULL,
                    fx_rate REAL DEFAULT NULL,
                    status TEXT DEFAULT 'ACTIVE'
                )
            """)
            self._migrate_schema(cursor)

    def _migrate_schema(self, cursor):
        """Bezpiecznie dodaje brakujące kolumny do starszych baz bez usuwania danych."""
        cursor.execute("PRAGMA table_info(portfolio)")
        existing_cols = {row[1] for row in cursor.fetchall()}

        migrations = {
            "timestamp": "DATETIME DEFAULT NULL",
            "currency": "TEXT DEFAULT NULL",
            "fx_rate": "REAL DEFAULT NULL",
            "status": "TEXT DEFAULT 'ACTIVE'",
        }
        for col, col_def in migrations.items():
            if col not in existing_cols:
                cursor.execute(f"ALTER TABLE portfolio ADD COLUMN {col} {col_def}")

    def add_position(
        self,
        ticker,
        quantity,
        price,
        timestamp=None,
        currency=None,
        fx_rate=None,
        status="ACTIVE",
    ):
        with self._connect() as conn:
            cursor = conn.cursor()
            if timestamp is not None:
                cursor.execute(
                    """
                    INSERT INTO portfolio (ticker, quantity, avg_price, timestamp, currency, fx_rate, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (ticker, quantity, price, timestamp, currency, fx_rate, status),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO portfolio (ticker, quantity, avg_price, timestamp, currency, fx_rate, status)
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?, ?, ?)
                    """,
                    (ticker, quantity, price, currency, fx_rate, status),
                )

    def get_portfolio(self, include_matured: bool = False):
        where_clause = "" if include_matured else "WHERE COALESCE(status, 'ACTIVE') != 'MATURED'"
        query = f"""
            SELECT id, ticker, quantity, avg_price, timestamp, currency, fx_rate,
                   COALESCE(status, 'ACTIVE') AS status
            FROM portfolio
            {where_clause}
        """
        with self._connect() as conn:
            return pd.read_sql(query, conn)

    def delete_position(self, position_id):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM portfolio WHERE id = ?", (position_id,))

    def mark_matured(self, position_id):
        """Oznacza pozycję (np. wykupione obligacje) jako archiwalną bez jej usuwania."""
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE portfolio SET status = 'MATURED' WHERE id = ?",
                (position_id,),
            )

    def get_tickers(self):
        df = self.get_portfolio()
        if not df.empty:
            return df["ticker"].unique().tolist()
        return []

    def update_timestamp(self, position_id, new_timestamp):
        """Aktualizuje datę zakupu dla wybranej pozycji."""
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE portfolio SET timestamp = ? WHERE id = ?",
                (new_timestamp, position_id),
            )


class WatchlistDB:
    def __init__(self, db_name="watchlist.db"):
        self.db_name = db_name
        self.create_table()

    def _connect(self):
        return _sqlite_connection(self.db_name)

    def create_table(self):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS watchlist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL UNIQUE,
                    added_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

    def add_ticker(self, ticker):
        with self._connect() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("INSERT INTO watchlist (ticker) VALUES (?)", (ticker,))
            except sqlite3.IntegrityError:
                pass  # Already exists

    def remove_ticker(self, ticker):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM watchlist WHERE ticker = ?", (ticker,))

    def get_tickers(self):
        query = "SELECT ticker FROM watchlist"
        with self._connect() as conn:
            try:
                df = pd.read_sql(query, conn)
                if not df.empty:
                    return df["ticker"].tolist()
            except Exception:
                pass
        return []
