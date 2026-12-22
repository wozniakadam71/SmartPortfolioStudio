from contextlib import contextmanager
import json
import os
import shutil
import sqlite3
import tempfile
import pandas as pd

from src.bonds import parse_legacy_bond_ticker
from src.config import BASKET_1_STRATEGY, BASKET_2_STRATEGY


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
                    status TEXT DEFAULT 'ACTIVE',
                    tx_type TEXT DEFAULT 'BUY',
                    fee REAL DEFAULT 0.0,
                    tax_withheld REAL DEFAULT 0.0,
                    account TEXT DEFAULT 'XTB',
                    notes TEXT DEFAULT ''
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS bonds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    series TEXT NOT NULL,
                    bond_type TEXT NOT NULL,
                    units REAL NOT NULL,
                    purchase_date TEXT NOT NULL,
                    maturity_date TEXT NOT NULL,
                    first_rate REAL NOT NULL,
                    margin REAL DEFAULT 0.0,
                    early_redemption_fee REAL DEFAULT 0.0,
                    status TEXT DEFAULT 'ACTIVE',
                    notes TEXT DEFAULT '',
                    legacy_portfolio_id INTEGER UNIQUE DEFAULT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS baskets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    items_json TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            self._migrate_schema(cursor)
            self._migrate_legacy_bonds(cursor)
            self._seed_default_baskets(cursor)

    def _seed_default_baskets(self, cursor):
        """Jednorazowo dodaje domyślne koszyki ETF (nie przywraca ich po usunięciu)."""
        cursor.execute("SELECT value FROM app_settings WHERE key = 'baskets_seeded'")
        if cursor.fetchone() is not None:
            return
        defaults = [
            ("Koszyk 1 (Globalny)", BASKET_1_STRATEGY),
            ("Koszyk 2 (Polska + EM)", BASKET_2_STRATEGY),
        ]
        for b_name, b_items in defaults:
            cursor.execute(
                "INSERT OR IGNORE INTO baskets (name, items_json) VALUES (?, ?)",
                (b_name, json.dumps(b_items)),
            )
        cursor.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('baskets_seeded', '1')"
        )

    def _migrate_schema(self, cursor):
        """Bezpiecznie dodaje brakujące kolumny do starszych baz bez usuwania danych."""
        cursor.execute("PRAGMA table_info(portfolio)")
        existing_cols = {row[1] for row in cursor.fetchall()}

        migrations = {
            "timestamp": "DATETIME DEFAULT NULL",
            "currency": "TEXT DEFAULT NULL",
            "fx_rate": "REAL DEFAULT NULL",
            "status": "TEXT DEFAULT 'ACTIVE'",
            "tx_type": "TEXT DEFAULT 'BUY'",
            "fee": "REAL DEFAULT 0.0",
            "tax_withheld": "REAL DEFAULT 0.0",
            "account": "TEXT DEFAULT 'XTB'",
            "notes": "TEXT DEFAULT ''",
        }
        for col, col_def in migrations.items():
            if col not in existing_cols:
                cursor.execute(f"ALTER TABLE portfolio ADD COLUMN {col} {col_def}")

    def _migrate_legacy_bonds(self, cursor):
        """Jednorazowo i niedestrukcyjnie przenosi stare wpisy `#OBLIGACJE_*` do tabeli `bonds`."""
        cursor.execute(
            """
            SELECT id, ticker, quantity, avg_price, timestamp, COALESCE(status, 'ACTIVE')
            FROM portfolio
            WHERE ticker LIKE '#OBLIGACJE%' AND COALESCE(status, 'ACTIVE') != 'MIGRATED'
            """
        )
        legacy_rows = cursor.fetchall()
        for row_id, ticker, qty, avg_price, timestamp, status in legacy_rows:
            cost_pln = float(qty) * float(avg_price)
            parsed = parse_legacy_bond_ticker(ticker, cost_pln, timestamp)
            target_status = "MATURED" if status == "MATURED" else "ACTIVE"
            cursor.execute(
                """
                INSERT OR IGNORE INTO bonds (
                    series, bond_type, units, purchase_date, maturity_date,
                    first_rate, margin, early_redemption_fee, status, notes, legacy_portfolio_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    parsed["series"],
                    parsed["bond_type"],
                    parsed["units"],
                    parsed["purchase_date"],
                    parsed["maturity_date"],
                    parsed["first_rate"],
                    parsed["margin"],
                    parsed["early_redemption_fee"],
                    target_status,
                    parsed["notes"],
                    row_id,
                ),
            )
            cursor.execute(
                "UPDATE portfolio SET status = 'MIGRATED' WHERE id = ?",
                (row_id,),
            )

    def add_position(
        self,
        ticker,
        quantity,
        price,
        timestamp=None,
        currency=None,
        fx_rate=None,
        status="ACTIVE",
        tx_type="BUY",
        fee=0.0,
        tax_withheld=0.0,
        account="XTB",
        notes="",
    ):
        with self._connect() as conn:
            cursor = conn.cursor()
            if timestamp is not None:
                cursor.execute(
                    """
                    INSERT INTO portfolio (
                        ticker, quantity, avg_price, timestamp, currency, fx_rate,
                        status, tx_type, fee, tax_withheld, account, notes
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ticker,
                        quantity,
                        price,
                        timestamp,
                        currency,
                        fx_rate,
                        status,
                        str(tx_type or "BUY").upper(),
                        float(fee or 0.0),
                        float(tax_withheld or 0.0),
                        str(account or "XTB"),
                        notes or "",
                    ),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO portfolio (
                        ticker, quantity, avg_price, timestamp, currency, fx_rate,
                        status, tx_type, fee, tax_withheld, account, notes
                    )
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ticker,
                        quantity,
                        price,
                        currency,
                        fx_rate,
                        status,
                        str(tx_type or "BUY").upper(),
                        float(fee or 0.0),
                        float(tax_withheld or 0.0),
                        str(account or "XTB"),
                        notes or "",
                    ),
                )

    def add_sell(
        self,
        ticker,
        quantity,
        price,
        timestamp=None,
        currency=None,
        fx_rate=None,
        fee=0.0,
        account="XTB",
        notes="",
    ):
        """Rejestruje sprzedaż pozycji rynkowej (rozliczaną metodą FIFO)."""
        self.add_position(
            ticker=ticker,
            quantity=quantity,
            price=price,
            timestamp=timestamp,
            currency=currency,
            fx_rate=fx_rate,
            status="ACTIVE",
            tx_type="SELL",
            fee=fee,
            tax_withheld=0.0,
            account=account,
            notes=notes,
        )

    def add_dividend(
        self,
        ticker,
        gross_amount,
        timestamp=None,
        currency="USD",
        fx_rate=None,
        tax_withheld=0.0,
        account="XTB",
        notes="",
    ):
        """Rejestruje wypłatę dywidendy (kwota brutto i pobrany podatek u źródła WHT)."""
        self.add_position(
            ticker=ticker,
            quantity=1.0,
            price=gross_amount,
            timestamp=timestamp,
            currency=currency,
            fx_rate=fx_rate,
            status="ACTIVE",
            tx_type="DIVIDEND",
            fee=0.0,
            tax_withheld=tax_withheld,
            account=account,
            notes=notes,
        )

    def get_portfolio(self, include_matured: bool = False):
        if include_matured:
            where_clause = "WHERE COALESCE(status, 'ACTIVE') != 'MIGRATED'"
        else:
            where_clause = "WHERE COALESCE(status, 'ACTIVE') NOT IN ('MATURED', 'MIGRATED')"
        query = f"""
            SELECT id, ticker, quantity, avg_price, timestamp, currency, fx_rate,
                   COALESCE(status, 'ACTIVE') AS status,
                   COALESCE(tx_type, 'BUY') AS tx_type,
                   COALESCE(fee, 0.0) AS fee,
                   COALESCE(tax_withheld, 0.0) AS tax_withheld,
                   COALESCE(account, 'XTB') AS account,
                   COALESCE(notes, '') AS notes
            FROM portfolio
            {where_clause}
        """
        with self._connect() as conn:
            return pd.read_sql(query, conn)

    def delete_position(self, position_id):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM portfolio WHERE id = ?", (position_id,))

    def delete_positions_by_ids(self, position_ids: list[int]) -> int:
        """Bezpiecznie usuwa wskazane rekordy z tabeli portfolio (nie rusza obligacji)."""
        ids = [int(i) for i in position_ids]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(f"DELETE FROM portfolio WHERE id IN ({placeholders})", ids)
            return int(cursor.rowcount or 0)

    @staticmethod
    def validate_backup_bytes(db_bytes: bytes) -> tuple[bool, str]:
        """Sprawdza, czy przesłane bajty są poprawną bazą SQLite portfela."""
        if not db_bytes or len(db_bytes) < 100 or not db_bytes.startswith(b"SQLite format 3\x00"):
            return False, "Plik nie jest poprawną bazą danych SQLite."
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_path = os.path.join(tmpdir, "check.db")
                with open(tmp_path, "wb") as fh:
                    fh.write(db_bytes)
                with _sqlite_connection(tmp_path) as conn:
                    cur = conn.cursor()
                    cur.execute("PRAGMA integrity_check")
                    row = cur.fetchone()
                    if not row or str(row[0]).lower() != "ok":
                        return False, "Baza danych jest uszkodzona (nie przeszła integrity_check)."
                    cur.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='portfolio'"
                    )
                    if cur.fetchone() is None:
                        return False, "Wskazana baza nie zawiera tabeli `portfolio`."
        except Exception as exc:
            return False, f"Nie udało się zweryfikować pliku kopii: {exc}"
        return True, "OK"

    def restore_from_bytes(self, db_bytes: bytes) -> tuple[bool, str]:
        """Waliduje i przywraca bazę z kopii zapasowej (tworzy automatyczny plik .before_restore.bak)."""
        ok, msg = self.validate_backup_bytes(db_bytes)
        if not ok:
            return False, msg
        if os.path.exists(self.db_name):
            bak_path = f"{self.db_name}.before_restore.bak"
            shutil.copy2(self.db_name, bak_path)
        with open(self.db_name, "wb") as fh:
            fh.write(db_bytes)
        self.create_table()
        return True, "Baza portfela została przywrócona z kopii zapasowej."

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

    def update_position(
        self,
        position_id,
        quantity,
        avg_price,
        timestamp,
        fee=None,
        account=None,
        notes=None,
    ):
        """Aktualizuje dane wybranej pozycji/transakcji."""
        with self._connect() as conn:
            cursor = conn.cursor()
            fields = ["quantity = ?", "avg_price = ?", "timestamp = ?"]
            params = [quantity, avg_price, timestamp]
            if fee is not None:
                fields.append("fee = ?")
                params.append(float(fee))
            if account is not None:
                fields.append("account = ?")
                params.append(str(account))
            if notes is not None:
                fields.append("notes = ?")
                params.append(str(notes))
            params.append(position_id)
            cursor.execute(
                f"UPDATE portfolio SET {', '.join(fields)} WHERE id = ?",
                tuple(params),
            )

    # --- OBLIGACJE SKARBOWE ---
    def add_bond(
        self,
        series,
        bond_type,
        units,
        purchase_date,
        maturity_date,
        first_rate,
        margin=0.0,
        early_redemption_fee=0.0,
        status="ACTIVE",
        notes="",
    ):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO bonds (
                    series, bond_type, units, purchase_date, maturity_date,
                    first_rate, margin, early_redemption_fee, status, notes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(series).upper().strip(),
                    str(bond_type).upper().strip(),
                    float(units),
                    str(purchase_date),
                    str(maturity_date),
                    float(first_rate),
                    float(margin),
                    float(early_redemption_fee),
                    status,
                    notes or "",
                ),
            )

    def get_bonds(self, include_inactive: bool = False):
        where_clause = "" if include_inactive else "WHERE COALESCE(status, 'ACTIVE') = 'ACTIVE'"
        query = f"""
            SELECT id, series, bond_type, units, purchase_date, maturity_date,
                   first_rate, margin, early_redemption_fee,
                   COALESCE(status, 'ACTIVE') AS status, notes, created_at
            FROM bonds
            {where_clause}
            ORDER BY purchase_date DESC, id DESC
        """
        with self._connect() as conn:
            return pd.read_sql(query, conn)

    def update_bond(
        self,
        bond_id,
        series,
        bond_type,
        units,
        purchase_date,
        maturity_date,
        first_rate,
        margin,
        early_redemption_fee,
        status="ACTIVE",
        notes="",
    ):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE bonds
                SET series = ?, bond_type = ?, units = ?, purchase_date = ?,
                    maturity_date = ?, first_rate = ?, margin = ?,
                    early_redemption_fee = ?, status = ?, notes = ?
                WHERE id = ?
                """,
                (
                    str(series).upper().strip(),
                    str(bond_type).upper().strip(),
                    float(units),
                    str(purchase_date),
                    str(maturity_date),
                    float(first_rate),
                    float(margin),
                    float(early_redemption_fee),
                    status,
                    notes or "",
                    int(bond_id),
                ),
            )

    def mark_bond_status(self, bond_id, status: str):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE bonds SET status = ? WHERE id = ?",
                (status, int(bond_id)),
            )

    def delete_bond(self, bond_id):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM bonds WHERE id = ?", (int(bond_id),))

    # --- USTAWIENIA APLIKACJI ---
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT value FROM app_settings WHERE key = ?", (key,))
            row = cursor.fetchone()
            return row[0] if row else default

    def set_setting(self, key: str, value: str):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO app_settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )

    # --- WŁASNE KOSZYKI ETF ---
    def get_baskets(self) -> list[dict]:
        """Zwraca listę własnych koszyków ETF zapisanych w bazie."""
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, name, items_json FROM baskets ORDER BY id ASC")
            rows = cursor.fetchall()
        baskets = []
        for b_id, name, raw_json in rows:
            try:
                items = json.loads(raw_json)
                if isinstance(items, dict):
                    baskets.append({"id": int(b_id), "name": str(name), "items": items})
            except Exception:
                continue
        return baskets

    def save_basket(self, name: str, items: dict[str, float]):
        """Zapisuje lub aktualizuje koszyk ETF (automatycznie normalizuje wagi do 1.0)."""
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Nazwa koszyka nie może być pusta.")
        cleaned: dict[str, float] = {}
        for ticker, weight in items.items():
            t = str(ticker or "").strip().upper()
            w = float(weight or 0.0)
            if t and w > 0:
                cleaned[t] = cleaned.get(t, 0.0) + w
        if not cleaned:
            raise ValueError("Koszyk musi zawierać co najmniej 1 ticker z dodatnią wagą.")
        total_w = sum(cleaned.values())
        normalized = {t: round(w / total_w, 6) for t, w in cleaned.items()}

        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO baskets (name, items_json)
                VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET items_json = excluded.items_json
                """,
                (clean_name, json.dumps(normalized)),
            )

    def delete_basket(self, name: str):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM baskets WHERE name = ?", (str(name).strip(),))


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
