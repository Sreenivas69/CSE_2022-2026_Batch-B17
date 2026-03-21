import sqlite3
from flask import g
import config


def get_db():
    conn = getattr(g, "_db_conn", None)
    if conn is None:
        conn = sqlite3.connect(config.DATABASE_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        g._db_conn = conn
    return conn


def close_db(e=None):
    conn = getattr(g, "_db_conn", None)
    if conn is not None:
        conn.close()
        g._db_conn = None


def init_db():
    conn = get_db()
    with open("schema.sql", "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()


def query_one(sql, params=None):
    if params is None:
        params = ()
    cur = get_db().execute(sql, params)
    row = cur.fetchone()
    cur.close()
    return row


def query_all(sql, params=None):
    if params is None:
        params = ()
    cur = get_db().execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    return rows


def execute(sql, params=None):
    if params is None:
        params = ()
    conn = get_db()
    cur = conn.execute(sql, params)
    conn.commit()
    return cur.lastrowid






