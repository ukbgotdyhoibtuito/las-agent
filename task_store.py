from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from engine import DATA


def _connect():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "agent.sqlite3", timeout=15)
    db.execute("""
        CREATE TABLE IF NOT EXISTS agent_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            prompt TEXT NOT NULL,
            history TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            result TEXT NOT NULL DEFAULT '',
            error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    db.commit()
    return db


def create_task(prompt: str, history: list) -> int:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    db = _connect()
    try:
        cursor = db.execute(
            "INSERT INTO agent_tasks(prompt,history,status,created_at,updated_at) VALUES(?,?, 'running',?,?)",
            (prompt, json.dumps(history, ensure_ascii=False), now, now),
        )
        db.commit()
        return int(cursor.lastrowid)
    finally:
        db.close()


def finish_task(task_id: int, result: str) -> None:
    _update(task_id, "completed", result=result)


def fail_task(task_id: int, error: str) -> None:
    _update(task_id, "failed", error=error)


def _update(task_id: int, status: str, *, result: str = "", error: str = "") -> None:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    db = _connect()
    try:
        db.execute(
            "UPDATE agent_tasks SET status=?, result=?, error=?, updated_at=? WHERE id=?",
            (status, result[:12000], error[:4000], now, int(task_id)),
        )
        db.commit()
    finally:
        db.close()


def recover_tasks() -> list[dict]:
    """Mark in-flight tasks interrupted; never replay actions that may already have run."""
    db = _connect()
    try:
        db.execute(
            "UPDATE agent_tasks SET status='interrupted', updated_at=? WHERE status='running'",
            (datetime.now().astimezone().isoformat(timespec="seconds"),),
        )
        rows = db.execute(
            "SELECT id,prompt,error,created_at,updated_at FROM agent_tasks "
            "WHERE status='interrupted' ORDER BY id DESC LIMIT 20"
        ).fetchall()
        db.commit()
        return [
            {"id": row[0], "prompt": row[1], "error": row[2],
             "created_at": row[3], "updated_at": row[4]}
            for row in rows
        ]
    finally:
        db.close()
