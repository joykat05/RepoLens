"""SQLite access layer for TinyShop."""
import sqlite3

DB_PATH = "tinyshop.sqlite3"


def get_connection(path: str = DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with row access by column name."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create the users, products, carts and orders tables if they do not exist."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT);
        CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY, name TEXT, price_cents INTEGER, stock INTEGER);
        CREATE TABLE IF NOT EXISTS cart_items (user_id INTEGER, product_id INTEGER, quantity INTEGER);
        CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, user_id INTEGER, total_cents INTEGER, status TEXT);
        """
    )
    conn.commit()
