"""Storage facade: SQLite by default, optional DynamoDB when explicitly configured."""
import os
import sqlite3
import hashlib
import json
from pathlib import Path
from threading import RLock
from app.models import Signal

DB_PATH = os.getenv("GHOST_SIGNAL_DB", "datasets/kolkata_data.db")
_lock = RLock()


def _use_dynamodb():
    return os.getenv("GHOST_SIGNAL_STORAGE", "sqlite").casefold() == "dynamodb"


def _connect():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def initialize():
    if _use_dynamodb():
        from app import dynamodb_store
        dynamodb_store.initialize()
        if os.path.dirname(DB_PATH):
            Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        with _lock, _connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, actor TEXT, resource_type TEXT, resource_id TEXT, details TEXT, created_at TEXT NOT NULL, prev_hash TEXT, event_hash TEXT)")
            _migrate_audit_hash_columns(c)
            c.execute("CREATE TABLE IF NOT EXISTS alert_acknowledgements (alert_id TEXT PRIMARY KEY, actor TEXT NOT NULL, note TEXT, acknowledged_at TEXT NOT NULL)")
        return
    if os.path.dirname(DB_PATH):
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    with _lock, _connect() as c:
        c.execute("CREATE TABLE IF NOT EXISTS signals (id TEXT PRIMARY KEY,payload TEXT NOT NULL,observed_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS reliability_feedback (id INTEGER PRIMARY KEY AUTOINCREMENT,source_name TEXT NOT NULL,source_type TEXT NOT NULL,correct INTEGER NOT NULL,weight REAL NOT NULL,created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS signal_reviews (id INTEGER PRIMARY KEY AUTOINCREMENT,signal_id TEXT NOT NULL,reviewer TEXT NOT NULL,verdict TEXT NOT NULL,notes TEXT,created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, actor TEXT, resource_type TEXT, resource_id TEXT, details TEXT, created_at TEXT NOT NULL, prev_hash TEXT, event_hash TEXT)")
        _migrate_audit_hash_columns(c)
        c.execute("CREATE TABLE IF NOT EXISTS alert_acknowledgements (alert_id TEXT PRIMARY KEY, actor TEXT NOT NULL, note TEXT, acknowledged_at TEXT NOT NULL)")


def add_signal(s: Signal) -> Signal:
    if _use_dynamodb():
        from app.dynamodb_store import add_signal as fn
        return fn(s)
    initialize()
    with _lock, _connect() as c:
        c.execute("INSERT OR REPLACE INTO signals VALUES(?,?,?)", (s.id, s.model_dump_json(), s.observed_at.isoformat()))
    return s


def list_signals(entity=None, topic=None) -> list[Signal]:
    if _use_dynamodb():
        from app.dynamodb_store import list_signals as fn
        return fn(entity, topic)
    initialize()
    with _lock, _connect() as c:
        rows = c.execute("SELECT payload FROM signals ORDER BY observed_at").fetchall()
    result = [Signal.model_validate_json(r["payload"]) for r in rows]
    if entity:
        result = [s for s in result if s.entity.casefold() == entity.casefold()]
    if topic:
        result = [s for s in result if s.topic.casefold() == topic.casefold()]
    return result


def add_feedback(name, kind, correct, weight=1.0):
    if _use_dynamodb():
        from app.dynamodb_store import add_feedback as fn
        return fn(name, kind, correct, weight)
    from datetime import datetime, timezone
    initialize()
    with _lock, _connect() as c:
        c.execute("INSERT INTO reliability_feedback(source_name,source_type,correct,weight,created_at) VALUES(?,?,?,?,?)", (name, kind, int(correct), weight, datetime.now(timezone.utc).isoformat()))


def feedback_counts():
    if _use_dynamodb():
        from app.dynamodb_store import feedback_counts as fn
        return fn()
    initialize()
    with _lock, _connect() as c:
        rows = c.execute("SELECT source_name,source_type,SUM(CASE WHEN correct=1 THEN weight ELSE 0 END) successes,SUM(CASE WHEN correct=0 THEN weight ELSE 0 END) failures FROM reliability_feedback GROUP BY source_name,source_type").fetchall()
    return [dict(r) for r in rows]


def clear_signals():
    if _use_dynamodb():
        from app.dynamodb_store import clear_signals as fn
        return fn()
    initialize()
    with _lock, _connect() as c:
        c.execute("DELETE FROM signals")
        c.execute("DELETE FROM reliability_feedback")


def add_signal_review(signal_id, reviewer, verdict, notes=None):
    if _use_dynamodb():
        from app.dynamodb_store import add_signal_review as fn
        return fn(signal_id, reviewer, verdict, notes)
    from datetime import datetime, timezone
    initialize()
    with _lock, _connect() as c:
        c.execute("INSERT INTO signal_reviews(signal_id,reviewer,verdict,notes,created_at) VALUES(?,?,?,?,?)",
                  (signal_id, reviewer, verdict, notes, datetime.now(timezone.utc).isoformat()))
    return list_signal_reviews(signal_id)


def list_signal_reviews(signal_id=None):
    if _use_dynamodb():
        from app.dynamodb_store import list_signal_reviews as fn
        return fn(signal_id)
    initialize()
    with _lock, _connect() as c:
        if signal_id:
            rows = c.execute("SELECT * FROM signal_reviews WHERE signal_id=? ORDER BY created_at", (signal_id,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM signal_reviews ORDER BY created_at DESC LIMIT 500").fetchall()
    return [dict(r) for r in rows]


def _event_digest(event, previous_hash):
    canonical = json.dumps({"id": event["id"], "action": event["action"], "actor": event["actor"],
        "resource_type": event["resource_type"], "resource_id": event["resource_id"],
        "details": event["details"], "created_at": event["created_at"],
        "prev_hash": previous_hash}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _migrate_audit_hash_columns(c):
    columns = {row[1] for row in c.execute("PRAGMA table_info(audit_events)").fetchall()}
    if "prev_hash" not in columns:
        c.execute("ALTER TABLE audit_events ADD COLUMN prev_hash TEXT")
    if "event_hash" not in columns:
        c.execute("ALTER TABLE audit_events ADD COLUMN event_hash TEXT")
    # Backfill legacy records in order, preserving their original content.
    previous = "0" * 64
    rows = c.execute("SELECT * FROM audit_events ORDER BY id").fetchall()
    for row in rows:
        if row["event_hash"]:
            previous = row["event_hash"]
            continue
        event = dict(row)
        digest = _event_digest(event, previous)
        c.execute("UPDATE audit_events SET prev_hash=?, event_hash=? WHERE id=?", (previous, digest, row["id"]))
        previous = digest


def add_audit_event(action, actor=None, resource_type=None, resource_id=None, details=None):
    """Append an audit event to a SHA-256 hash chain (tamper-evident, not signed)."""
    from datetime import datetime, timezone
    initialize()
    created_at = datetime.now(timezone.utc).isoformat()
    details_json = json.dumps(details or {}, sort_keys=True, separators=(",", ":"))
    with _lock, _connect() as c:
        last = c.execute("SELECT event_hash FROM audit_events ORDER BY id DESC LIMIT 1").fetchone()
        previous = last["event_hash"] if last and last["event_hash"] else "0" * 64
        c.execute("INSERT INTO audit_events(action,actor,resource_type,resource_id,details,created_at,prev_hash,event_hash) VALUES(?,?,?,?,?,?,?,?)",
                  (action, actor, resource_type, resource_id, details_json, created_at, previous, "pending"))
        event_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        event = {"id": event_id, "action": action, "actor": actor, "resource_type": resource_type,
                 "resource_id": resource_id, "details": details_json, "created_at": created_at}
        digest = _event_digest(event, previous)
        c.execute("UPDATE audit_events SET event_hash=? WHERE id=?", (digest, event_id))
    return {"id": event_id, "event_hash": digest}


def verify_audit_chain():
    initialize()
    expected_previous = "0" * 64
    checked = 0
    with _lock, _connect() as c:
        rows = c.execute("SELECT * FROM audit_events ORDER BY id").fetchall()
    for row in rows:
        event = dict(row)
        actual_previous = event.get("prev_hash") or ""
        actual_hash = event.get("event_hash") or ""
        expected_hash = _event_digest(event, expected_previous)
        if actual_previous != expected_previous or actual_hash != expected_hash:
            return {"valid": False, "checked_events": checked, "broken_event_id": event["id"],
                    "reason": "hash_or_link_mismatch"}
        expected_previous = actual_hash
        checked += 1
    return {"valid": True, "checked_events": checked, "head_hash": expected_previous}


def acknowledge_alert(alert_id, actor, note=None):
    from datetime import datetime, timezone
    initialize()
    stamp = datetime.now(timezone.utc).isoformat()
    with _lock, _connect() as c:
        c.execute("INSERT INTO alert_acknowledgements(alert_id,actor,note,acknowledged_at) VALUES(?,?,?,?) "
                  "ON CONFLICT(alert_id) DO UPDATE SET actor=excluded.actor,note=excluded.note,acknowledged_at=excluded.acknowledged_at",
                  (alert_id, actor, note, stamp))
    return {"alert_id": alert_id, "actor": actor, "note": note, "acknowledged_at": stamp}


def list_alert_acknowledgements():
    initialize()
    with _lock, _connect() as c:
        rows = c.execute("SELECT * FROM alert_acknowledgements ORDER BY acknowledged_at DESC").fetchall()
    return [dict(row) for row in rows]


def list_audit_events(limit=200):
    initialize()
    with _lock, _connect() as c:
        rows = c.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]
