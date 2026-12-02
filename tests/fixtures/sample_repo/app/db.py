"""Database helpers."""

import sqlite3

DEFAULT_PATH = "app.db"


def open_connection(path: str = DEFAULT_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def run_migrations(conn: sqlite3.Connection) -> None:
    """Create the users table if it does not exist."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT, password_hash TEXT)"
    )
