import json
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('user', 'admin'))
);
CREATE TABLE IF NOT EXISTS ref_models (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    source     TEXT NOT NULL,
    path       TEXT NOT NULL,
    n_comp     INTEGER NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS terms (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analyses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id),
    title         TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    program_json  TEXT NOT NULL,
    ref_title     TEXT,
    ref_path      TEXT,
    overrides     TEXT NOT NULL DEFAULT '{}',
    result_json   TEXT,
    k             REAL,
    conclusion    TEXT
);
"""

DEFAULT_SETTINGS = {
    "method": "hybrid",
    "threshold": "0.6",
    "weights": "0.4;0.6",
    "levels": "30;60",
    "hybrid_threshold": "0.7",
}

DEFAULT_TERMS = ["искусствен интеллект", "машинн обучен", "нейросет", "нейронн сет", "глубок обучен"]


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def init_db(default_refs: list[tuple[str, str, Path, int]]):
    db = get_db()
    db.executescript(SCHEMA)
    for key, value in DEFAULT_SETTINGS.items():
        db.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))
    if db.execute("SELECT COUNT(*) FROM terms").fetchone()[0] == 0:
        db.executemany("INSERT INTO terms(term) VALUES (?)", [(t,) for t in DEFAULT_TERMS])
    if db.execute("SELECT COUNT(*) FROM ref_models").fetchone()[0] == 0:
        for i, (title, source, path, n) in enumerate(default_refs):
            db.execute("INSERT INTO ref_models(title, source, path, n_comp, is_default, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?)", (title, source, str(path), n, int(i == 0), now()))
    for title, source, path, n in default_refs:
        db.execute("UPDATE ref_models SET title = ?, n_comp = ? WHERE path = ?", (title, n, str(path)))
        db.execute("UPDATE analyses SET ref_title = ? WHERE ref_path = ?", (title, str(path)))
    if len(db.execute("SELECT value FROM settings WHERE key = 'weights'").fetchone()[0].split(";")) != 2:
        db.execute("UPDATE settings SET value = ? WHERE key = 'weights'", (DEFAULT_SETTINGS["weights"],))
    db.commit()


def _weights(value: str) -> tuple:
    w = tuple(float(x) for x in value.split(";"))
    return w if len(w) == 2 else tuple(float(x) for x in DEFAULT_SETTINGS["weights"].split(";"))


def get_settings() -> dict:
    rows = get_db().execute("SELECT key, value FROM settings").fetchall()
    s = {r["key"]: r["value"] for r in rows}
    return {
        "method": s["method"],
        "threshold": float(s["threshold"]),
        "weights": _weights(s["weights"]),
        "levels": tuple(float(x) for x in s["levels"].split(";")),
        "hybrid_threshold": float(s.get("hybrid_threshold", "0.7")),
    }


def save_settings(method: str, threshold: float, weights: tuple, levels: tuple, hybrid_threshold: float = 0.7):
    db = get_db()
    values = {"method": method, "threshold": str(threshold), "hybrid_threshold": str(hybrid_threshold),
              "weights": ";".join(str(w) for w in weights), "levels": ";".join(str(x) for x in levels)}
    for k, v in values.items():
        db.execute("UPDATE settings SET value = ? WHERE key = ?", (v, k))
    db.commit()


def get_terms() -> list[str]:
    return [r["term"] for r in get_db().execute("SELECT term FROM terms ORDER BY term")]


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
