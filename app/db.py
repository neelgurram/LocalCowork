# SQLite storage: settings, sessions, messages, memories, memory log, self-edit proposals.
import json
import sqlite3
import threading
import time
import uuid

from .config import DATA, DEFAULTS

_conn = sqlite3.connect(DATA / "cowork.db", check_same_thread=False)
_conn.row_factory = sqlite3.Row
_lock = threading.Lock()

_conn.executescript(
    """
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, title TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, data TEXT, created REAL);
CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, kind TEXT, embedder TEXT,
    vec BLOB, session_id TEXT, created REAL, hits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS memory_log(id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT, text TEXT, session_id TEXT, created REAL);
CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, data TEXT, status TEXT, created REAL);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
"""
)


def q(sql: str, args=()) -> list[dict]:
    with _lock:
        return [dict(r) for r in _conn.execute(sql, args).fetchall()]


def x(sql: str, args=()) -> int:
    with _lock:
        cur = _conn.execute(sql, args)
        _conn.commit()
        return cur.lastrowid


# ---- settings ----
def get_settings() -> dict:
    rows = q("SELECT v FROM kv WHERE k='settings'")
    saved = json.loads(rows[0]["v"]) if rows else {}
    return {**DEFAULTS, **saved}


def set_settings(patch: dict) -> dict:
    s = {**get_settings(), **{k: v for k, v in patch.items() if k in DEFAULTS}}
    x("INSERT INTO kv(k, v) VALUES('settings', ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (json.dumps(s),))
    return s


# ---- sessions & messages ----
def create_session(title: str = "New session") -> dict:
    sid, now = uuid.uuid4().hex[:12], time.time()
    x("INSERT INTO sessions VALUES(?,?,?,?)", (sid, title, now, now))
    return {"id": sid, "title": title, "created": now, "updated": now}


def list_sessions() -> list[dict]:
    return q("SELECT * FROM sessions ORDER BY updated DESC")


def get_session(sid: str) -> dict | None:
    rows = q("SELECT * FROM sessions WHERE id=?", (sid,))
    return rows[0] if rows else None


def rename_session(sid: str, title: str) -> None:
    x("UPDATE sessions SET title=? WHERE id=?", (title, sid))


def delete_session(sid: str) -> None:
    x("DELETE FROM messages WHERE session_id=?", (sid,))
    x("DELETE FROM sessions WHERE id=?", (sid,))


def add_message(sid: str, msg: dict) -> None:
    now = time.time()
    x("INSERT INTO messages(session_id, data, created) VALUES(?,?,?)", (sid, json.dumps(msg), now))
    x("UPDATE sessions SET updated=? WHERE id=?", (now, sid))


def get_messages(sid: str) -> list[dict]:
    return [json.loads(r["data"]) for r in q("SELECT data FROM messages WHERE session_id=? ORDER BY id", (sid,))]


# ---- proposals ----
def save_proposal(p: dict) -> None:
    x(
        "INSERT INTO proposals VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data, status=excluded.status",
        (p["id"], json.dumps(p), p["status"], time.time()),
    )


def get_proposal(pid: str) -> dict | None:
    rows = q("SELECT data FROM proposals WHERE id=?", (pid,))
    return json.loads(rows[0]["data"]) if rows else None
