"""Local persistent catalog for external datasets (separate from claim signals).

GTFS route/stop/schedule rows are reference data, not observations, so they are
kept here rather than misrepresented as time-stamped claims in the intelligence
engine. Weather observations and CAP alerts are additionally normalized into
regular GHOST SIGNAL signals.
"""
from __future__ import annotations
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from app import store


def _connect():
    path = store.DB_PATH
    if str(path) != ":memory:" and Path(path).parent != Path("."):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def initialize():
    store.initialize()
    with _connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS external_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            source TEXT NOT NULL,
            record_key TEXT NOT NULL,
            payload TEXT NOT NULL,
            observed_at TEXT,
            imported_at TEXT NOT NULL,
            UNIQUE(category, source, record_key)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS dataset_syncs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dataset TEXT NOT NULL,
            status TEXT NOT NULL,
            records INTEGER NOT NULL DEFAULT 0,
            details TEXT,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS dataset_http_cache (
            cache_key TEXT PRIMARY KEY, etag TEXT, last_modified TEXT, body TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")


def upsert_record(category: str, source: str, record_key: str, payload: dict,
                  observed_at: str | None = None):
    initialize()
    imported_at = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute("""INSERT INTO external_records(category,source,record_key,payload,observed_at,imported_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(category,source,record_key) DO UPDATE SET
            payload=excluded.payload, observed_at=excluded.observed_at, imported_at=excluded.imported_at""",
            (category, source, record_key, json.dumps(payload, ensure_ascii=False, sort_keys=True),
             observed_at, imported_at))


def upsert_many(category: str, source: str, rows: list[dict], key_field: str,
                observed_field: str | None = None):
    if not rows:
        return 0
    initialize()
    imported_at = datetime.now(timezone.utc).isoformat()
    values = []
    for row in rows:
        key = str(row.get(key_field, ""))
        if not key:
            continue
        observed = str(row.get(observed_field)) if observed_field and row.get(observed_field) else None
        values.append((category, source, key, json.dumps(row, ensure_ascii=False, sort_keys=True), observed, imported_at))
    with _connect() as conn:
        conn.executemany("""INSERT INTO external_records(category,source,record_key,payload,observed_at,imported_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(category,source,record_key) DO UPDATE SET
            payload=excluded.payload, observed_at=excluded.observed_at, imported_at=excluded.imported_at""", values)
    return len(values)


def list_records(category: str | None = None, source: str | None = None, limit: int = 500):
    initialize()
    query = "SELECT * FROM external_records WHERE 1=1"
    args = []
    if category:
        query += " AND category=?"; args.append(category)
    if source:
        query += " AND source=?"; args.append(source)
    query += " ORDER BY imported_at DESC LIMIT ?"; args.append(limit)
    with _connect() as conn:
        rows = conn.execute(query, args).fetchall()
    return [{"category": r["category"], "source": r["source"], "record_key": r["record_key"],
             "payload": json.loads(r["payload"]), "observed_at": r["observed_at"],
             "imported_at": r["imported_at"]} for r in rows]


def counts():
    initialize()
    with _connect() as conn:
        rows = conn.execute("SELECT category, COUNT(*) AS n, MAX(imported_at) AS latest FROM external_records GROUP BY category").fetchall()
        syncs = conn.execute("SELECT * FROM dataset_syncs ORDER BY id DESC LIMIT 20").fetchall()
    return {"categories": {r["category"]: {"records": r["n"], "last_imported_at": r["latest"]} for r in rows},
            "recent_syncs": [{"dataset": r["dataset"], "status": r["status"], "records": r["records"],
                              "details": json.loads(r["details"] or "{}"), "started_at": r["started_at"],
                              "finished_at": r["finished_at"]} for r in syncs]}


def record_sync(dataset: str, status: str, records: int, details: dict | None = None,
                started_at: str | None = None):
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute("INSERT INTO dataset_syncs(dataset,status,records,details,started_at,finished_at) VALUES(?,?,?,?,?,?)",
                     (dataset, status, records, json.dumps(details or {}, sort_keys=True), started_at or now, now))


def get_http_cache(cache_key: str):
    initialize()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM dataset_http_cache WHERE cache_key=?", (cache_key,)).fetchone()
    return dict(row) if row else None


def set_http_cache(cache_key: str, body: str, etag: str | None = None, last_modified: str | None = None):
    initialize()
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute("""INSERT INTO dataset_http_cache(cache_key,etag,last_modified,body,updated_at)
            VALUES(?,?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET etag=excluded.etag,
            last_modified=excluded.last_modified,body=excluded.body,updated_at=excluded.updated_at""",
            (cache_key, etag, last_modified, body, now))
