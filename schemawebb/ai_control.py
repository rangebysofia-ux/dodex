"""Persistent, global AI request quota and metadata only. No prompts or personal IDs."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

class QuotaExceeded(Exception):
    pass

def limit():
    value = int(os.environ.get("DODEX_AI_DAILY_REQUESTS", "100"))
    if value < 0:
        raise ValueError("Ogiltig AI-kvot")
    return value

def day():
    return datetime.now(timezone.utc).date().isoformat()

@contextmanager
def connection():
    path = Path(os.environ.get("SCHEMA_DATA", "data")) / "ai-control.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY, day TEXT NOT NULL, provider TEXT NOT NULL,
            model TEXT NOT NULL, state TEXT NOT NULL, input_tokens INTEGER,
            output_tokens INTEGER, duration_ms INTEGER)""")
        conn.execute("CREATE INDEX IF NOT EXISTS calls_day ON calls(day)")
        conn.commit()
        yield conn
        conn.commit()
    finally:
        conn.close()

def reserve(provider, model):
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        today = day()
        used = conn.execute("SELECT count(*) FROM calls WHERE day=?", (today,)).fetchone()[0]
        if used >= limit():
            raise QuotaExceeded()
        return conn.execute("INSERT INTO calls(day,provider,model,state) VALUES(?,?,?,'pending')",
                            (today, provider, model)).lastrowid

def finish(call_id, success, duration_ms, usage=None):
    usage = usage or {}
    with connection() as conn:
        conn.execute("""UPDATE calls SET state=?, duration_ms=?, input_tokens=?, output_tokens=?
                        WHERE id=? AND state='pending'""",
                     ("ok" if success else "error", duration_ms,
                      usage.get("input_tokens"), usage.get("output_tokens"), call_id))

def summary():
    with connection() as conn:
        rows = conn.execute("""SELECT provider, model, count(*) AS requests,
            sum(state='ok') AS successes, sum(state='error') AS errors,
            sum(state='pending') AS pending, sum(input_tokens) AS input_tokens,
            sum(output_tokens) AS output_tokens, avg(duration_ms) AS avg_ms,
            sum(input_tokens IS NOT NULL AND output_tokens IS NOT NULL) AS measured
            FROM calls WHERE day=? GROUP BY provider,model""", (day(),))
        keys = [x[0] for x in rows.description]
        groups = [dict(zip(keys, row)) for row in rows]
    return {"day": day(), "limit": limit(), "used": sum(g["requests"] for g in groups), "groups": groups}
