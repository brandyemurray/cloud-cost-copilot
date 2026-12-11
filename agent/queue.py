"""Review queue (SQLite). Only a person, through approve.py, can change a proposal's status."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path(os.environ.get("COPILOT_QUEUE_DB", Path(__file__).resolve().parents[1] / "out" / "proposals.db"))


def _conn():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS proposals (
        id INTEGER PRIMARY KEY, created TEXT, title TEXT, finding_ids TEXT, claimed REAL,
        rationale TEXT, needs_owner_review INTEGER, status TEXT, decided_by TEXT, decided_at TEXT)""")
    return c


def add(title, finding_ids, claimed, rationale, needs_owner_review) -> int:
    with _conn() as c:
        cur = c.execute("INSERT INTO proposals (created,title,finding_ids,claimed,rationale,needs_owner_review,status)"
                        " VALUES (?,?,?,?,?,?, 'PENDING')",
                        (datetime.now(timezone.utc).isoformat(), title, json.dumps(finding_ids), claimed,
                         rationale, int(needs_owner_review)))
        return cur.lastrowid


def list_all(status=None):
    with _conn() as c:
        q = "SELECT id,title,claimed,needs_owner_review,status,decided_by FROM proposals"
        rows = c.execute(q + (" WHERE status=?" if status else ""), (status,) if status else ()).fetchall()
    return [dict(zip(["id", "title", "claimed", "needs_owner_review", "status", "decided_by"], r)) for r in rows]


def decide(pid: int, status: str, by: str):
    if status not in ("APPROVED", "REJECTED"):
        raise ValueError(status)
    if not by:
        raise ValueError("a named person must decide")
    with _conn() as c:
        n = c.execute("UPDATE proposals SET status=?, decided_by=?, decided_at=? WHERE id=? AND status='PENDING'",
                      (status, by, datetime.now(timezone.utc).isoformat(), pid)).rowcount
    if n == 0:
        raise ValueError(f"proposal {pid} is not pending")


def reset():
    if DB.exists():
        DB.unlink()
