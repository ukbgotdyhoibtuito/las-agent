from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from engine import DATA


def _connect():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "agent.sqlite3", timeout=15)
    db.row_factory = sqlite3.Row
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
    db.execute("""
        CREATE TABLE IF NOT EXISTS agent_goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS agent_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER,
            kind TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    columns = [c[1] for c in db.execute("PRAGMA table_info(agent_goals)")]
    for name in ("progress", "last_run"):
        if name not in columns:
            db.execute(f"ALTER TABLE agent_goals ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    db.commit()
    return db


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _event(db, task_id, kind, summary):
    db.execute(
        "INSERT INTO agent_events(task_id,kind,summary,created_at) VALUES(?,?,?,?)",
        (task_id, kind, summary[:1000], _now()),
    )


def create_task(prompt: str, history: list) -> int:
    db = _connect()
    try:
        now = _now()
        cursor = db.execute(
            "INSERT INTO agent_tasks(prompt,history,status,created_at,updated_at) VALUES(?,?, 'running',?,?)",
            (prompt, json.dumps(history, ensure_ascii=False), now, now),
        )
        task_id = int(cursor.lastrowid)
        _event(db, task_id, "started", "작업 실행을 시작했습니다.")
        db.commit()
        return task_id
    finally:
        db.close()


def finish_task(task_id: int, result: str) -> None:
    _update(task_id, "completed", result=result, event="작업을 완료했습니다.")


def fail_task(task_id: int, error: str) -> None:
    _update(task_id, "failed", error=error, event="작업 중 오류가 발생했습니다.")


def _update(task_id: int, status: str, *, result: str = "", error: str = "", event: str = "") -> None:
    db = _connect()
    try:
        db.execute(
            "UPDATE agent_tasks SET status=?, result=?, error=?, updated_at=? WHERE id=?",
            (status, result[:12000], error[:4000], _now(), int(task_id)),
        )
        if event:
            _event(db, task_id, status, event)
        db.commit()
    finally:
        db.close()


def recover_tasks() -> list[dict]:
    """Mark in-flight tasks interrupted; never replay actions that may already have run."""
    db = _connect()
    try:
        db.execute(
            "UPDATE agent_tasks SET status='interrupted', updated_at=? WHERE status='running'",
            (_now(),),
        )
        db.execute(
            "INSERT INTO agent_events(task_id,kind,summary,created_at) "
            "SELECT id,'interrupted','앱 종료로 작업이 중단되었습니다.',? FROM agent_tasks WHERE status='interrupted' "
            "AND NOT EXISTS (SELECT 1 FROM agent_events WHERE task_id=agent_tasks.id AND kind='interrupted')",
            (_now(),),
        )
        rows = db.execute(
            "SELECT id,prompt,error,created_at,updated_at FROM agent_tasks "
            "WHERE status='interrupted' ORDER BY id DESC LIMIT 20"
        ).fetchall()
        db.commit()
        return [dict(row) for row in rows]
    finally:
        db.close()


def list_tasks(limit: int = 100) -> list[dict]:
    db = _connect()
    try:
        return [dict(row) for row in db.execute(
            "SELECT * FROM agent_tasks ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 500)),)
        ).fetchall()]
    finally:
        db.close()


def add_goal(title: str, details: str = "") -> int:
    title = title.strip()
    if not title or len(title) > 300 or len(details) > 4000:
        raise ValueError("목표 제목은 1~300자, 설명은 4000자 이하여야 합니다.")
    db = _connect()
    try:
        now = _now()
        cursor = db.execute(
            "INSERT INTO agent_goals(title,details,created_at,updated_at) VALUES(?,?,?,?)",
            (title, details, now, now),
        )
        db.commit()
        return int(cursor.lastrowid)
    finally:
        db.close()


def list_goals() -> list[dict]:
    db = _connect()
    try:
        return [dict(row) for row in db.execute(
            "SELECT * FROM agent_goals ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END,id DESC"
        ).fetchall()]
    finally:
        db.close()


def get_goal(goal_id: int) -> dict | None:
    db = _connect()
    try:
        row = db.execute("SELECT * FROM agent_goals WHERE id=?", (int(goal_id),)).fetchone()
        return dict(row) if row else None
    finally:
        db.close()


def delete_goal(goal_id: int) -> None:
    db = _connect()
    try:
        db.execute("DELETE FROM agent_goals WHERE id=?", (int(goal_id),))
        db.commit()
    finally:
        db.close()


def recent_events(limit: int = 100) -> list[dict]:
    db = _connect()
    try:
        return [dict(row) for row in db.execute(
            "SELECT * FROM agent_events ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 500)),)
        ).fetchall()]
    finally:
        db.close()


def _set_goal(goal_id: int, column: str, value: str) -> None:
    db = _connect()
    try:
        db.execute(f"UPDATE agent_goals SET {column}=?, updated_at=? WHERE id=?", (value, _now(), int(goal_id)))
        db.commit()
    finally:
        db.close()


def mark_goal_run(goal_id: int) -> None:
    _set_goal(goal_id, "last_run", _now())


def note_goal(goal_id: int, text: str) -> None:
    _set_goal(goal_id, "progress", " ".join(text.split())[:600])


def finish_goal(goal_id: int) -> None:
    _set_goal(goal_id, "status", "done")


def next_goal(hours: int = 3) -> dict | None:
    """마지막으로 진행한 지 hours 시간이 지난 목표 하나."""
    limit = (datetime.now().astimezone() - timedelta(hours=hours)).isoformat(timespec="seconds")
    for goal in list_goals():
        if goal["status"] == "active" and goal["last_run"] < limit:
            return goal
    return None
