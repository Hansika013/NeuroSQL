"""A ready-to-use sample SQLite database and a demo connection.

MySQL and PostgreSQL both need a running server, so a fresh install had no
database to actually try NeuroSQL against. This module ships a small,
self-contained SQLite store (customers, products, orders, order_items) and
wires up a demo connection, so a brand-new user can ask natural-language
questions the moment they sign in — no external database required.
"""
import os
import sqlite3

from flask import current_app

from app import db
from app.models import DatabaseConnection

DEMO_CONNECTION_NAME = 'Sample Store (SQLite)'
SAMPLE_DB_FILENAME = 'sample_store.db'


def sample_db_path() -> str:
    """Absolute path to the bundled sample SQLite file (inside instance/)."""
    return os.path.abspath(os.path.join(current_app.instance_path,
                                        SAMPLE_DB_FILENAME))


def ensure_sample_database() -> str:
    """Create the sample SQLite file if it is missing or empty. Idempotent."""
    path = sample_db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path) and _looks_populated(path):
        return path
    _build(path)
    return path


def ensure_demo_connection(user) -> DatabaseConnection:
    """Give ``user`` the demo connection if they don't already have one."""
    existing = DatabaseConnection.query.filter_by(
        user_id=user.id, name=DEMO_CONNECTION_NAME).first()
    if existing:
        return existing

    path = ensure_sample_database()
    conn = DatabaseConnection(
        user_id=user.id,
        name=DEMO_CONNECTION_NAME,
        db_type='sqlite',
        host='',
        port=0,
        database=path,
        username='',
        password='',      # setter encrypts; '' stays ''
        # A brand-new account has nothing else to query, so start on the demo
        # database instead of greeting the user with "no active connection".
        is_active=not DatabaseConnection.query.filter_by(
            user_id=user.id, is_active=True).first(),
    )
    db.session.add(conn)
    db.session.commit()
    return conn


# ─────────────────────────────────────────────
# Internals
# ─────────────────────────────────────────────
def _looks_populated(path: str) -> bool:
    try:
        con = sqlite3.connect(path)
        try:
            row = con.execute(
                "SELECT COUNT(*) FROM sqlite_master "
                "WHERE type='table' AND name='customers'").fetchone()
            if not row or not row[0]:
                return False
            count = con.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            return count > 0
        finally:
            con.close()
    except sqlite3.Error:
        return False


_SCHEMA = """
DROP TABLE IF EXISTS order_items;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS products;
DROP TABLE IF EXISTS customers;

CREATE TABLE customers (
    id         INTEGER PRIMARY KEY,
    name       TEXT    NOT NULL,
    email      TEXT    NOT NULL UNIQUE,
    city       TEXT,
    country    TEXT,
    created_at TEXT    NOT NULL
);

CREATE TABLE products (
    id       INTEGER PRIMARY KEY,
    name     TEXT    NOT NULL,
    category TEXT    NOT NULL,
    price    REAL    NOT NULL,
    stock    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    order_date  TEXT    NOT NULL,
    status      TEXT    NOT NULL,
    total       REAL    NOT NULL DEFAULT 0
);

CREATE TABLE order_items (
    id         INTEGER PRIMARY KEY,
    order_id   INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity   INTEGER NOT NULL,
    unit_price REAL    NOT NULL
);
"""

_CUSTOMERS = [
    (1, 'Amara Okafor',      'amara@example.com',   'Lagos',      'Nigeria',       '2024-01-12'),
    (2, 'Liam Nguyen',       'liam@example.com',    'Sydney',     'Australia',     '2024-02-03'),
    (3, 'Sofia Rossi',       'sofia@example.com',   'Milan',      'Italy',         '2024-02-19'),
    (4, 'Noah Johnson',      'noah@example.com',    'Chicago',    'United States', '2024-03-08'),
    (5, 'Priya Sharma',      'priya@example.com',   'Mumbai',     'India',         '2024-03-27'),
    (6, 'Lucas Silva',       'lucas@example.com',   'Sao Paulo',  'Brazil',        '2024-04-15'),
    (7, 'Emma Muller',       'emma@example.com',    'Berlin',     'Germany',       '2024-05-02'),
    (8, 'Kenji Tanaka',      'kenji@example.com',   'Osaka',      'Japan',         '2024-05-21'),
]

_PRODUCTS = [
    (1,  'Wireless Mouse',      'Accessories', 24.99,  120),
    (2,  'Mechanical Keyboard', 'Accessories', 89.00,  60),
    (3,  '27" 4K Monitor',      'Displays',    329.50, 34),
    (4,  'USB-C Hub',           'Accessories', 45.00,  200),
    (5,  'Laptop Stand',        'Accessories', 39.99,  85),
    (6,  'Noise-Cancel Headset','Audio',       149.00, 48),
    (7,  'Webcam 1080p',        'Video',       59.90,  73),
    (8,  'External SSD 1TB',    'Storage',     119.00, 40),
    (9,  'Desk Lamp',           'Office',      29.95,  150),
    (10, 'Ergonomic Chair',     'Office',      279.00, 15),
]

_ORDERS = [
    (1,  1, '2024-06-01', 'completed',  138.98),
    (2,  2, '2024-06-03', 'completed',  329.50),
    (3,  3, '2024-06-05', 'shipped',    208.00),
    (4,  1, '2024-06-11', 'completed',  45.00),
    (5,  4, '2024-06-14', 'cancelled',  89.00),
    (6,  5, '2024-06-18', 'completed',  448.00),
    (7,  6, '2024-06-21', 'shipped',    119.00),
    (8,  7, '2024-06-25', 'completed',  99.85),
    (9,  8, '2024-07-02', 'pending',    279.00),
    (10, 3, '2024-07-06', 'completed',  59.90),
    (11, 5, '2024-07-09', 'completed',  164.00),
    (12, 2, '2024-07-15', 'shipped',    24.99),
]

_ORDER_ITEMS = [
    (1,  1,  1, 2, 24.99),
    (2,  1,  2, 1, 89.00),
    (3,  2,  3, 1, 329.50),
    (4,  3,  6, 1, 149.00),
    (5,  3,  5, 1, 39.99),
    (6,  3,  9, 1, 29.95),
    (7,  4,  4, 1, 45.00),
    (8,  5,  2, 1, 89.00),
    (9,  6,  3, 1, 329.50),
    (10, 6,  8, 1, 119.00),
    (11, 7,  8, 1, 119.00),
    (12, 8,  1, 1, 24.99),
    (13, 8,  9, 1, 29.95),
    (14, 8,  5, 1, 39.99),
    (15, 9,  10, 1, 279.00),
    (16, 10, 7, 1, 59.90),
    (17, 11, 6, 1, 149.00),
    (18, 11, 9, 1, 29.95),
    (19, 12, 1, 1, 24.99),
    (20, 6,  4, 1, 45.00),
]


def _build(path: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.executescript(_SCHEMA)
        con.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", _CUSTOMERS)
        con.executemany("INSERT INTO products  VALUES (?,?,?,?,?)",   _PRODUCTS)
        con.executemany("INSERT INTO orders    VALUES (?,?,?,?,?)",   _ORDERS)
        con.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", _ORDER_ITEMS)
        con.commit()
    finally:
        con.close()
