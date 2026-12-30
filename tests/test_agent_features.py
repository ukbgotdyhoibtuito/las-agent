from __future__ import annotations

import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tools
import web
import task_store
from agent import parse_reply


class PersistentTaskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data_patch = patch.object(task_store, "DATA", Path(self.temp.name))
        self.data_patch.start()

    def tearDown(self):
        self.data_patch.stop()
        self.temp.cleanup()

    def test_running_task_is_preserved_as_interrupted_not_replayed(self):
        task_id = task_store.create_task("이어서 작업", [])
        recovered = task_store.recover_tasks()
        self.assertEqual([item["id"] for item in recovered], [task_id])
        self.assertEqual(recovered[0]["prompt"], "이어서 작업")
        self.assertEqual(task_store.recover_tasks()[0]["id"], task_id)

    def test_goals_persist_and_can_be_removed(self):
        goal_id = task_store.add_goal("개인 에이전트 만들기", "작업을 지속적으로 관리")
        goal = task_store.get_goal(goal_id)
        self.assertEqual(goal["title"], "개인 에이전트 만들기")
        self.assertEqual(task_store.list_goals()[0]["id"], goal_id)
        task_store.delete_goal(goal_id)
        self.assertIsNone(task_store.get_goal(goal_id))

    def test_completed_task_is_not_recovered(self):
        task_id = task_store.create_task("완료할 작업", [])
        task_store.finish_task(task_id, "완료")
        self.assertEqual(task_store.recover_tasks(), [])


class AgentProtocolTests(unittest.TestCase):
    def test_tool_json_is_parsed(self):
        call, answer = parse_reply('{"type":"tool","tool":"todo","arguments":{"action":"list"}}')
        self.assertEqual(call["tool"], "todo")
        self.assertEqual(call["arguments"]["action"], "list")
        self.assertEqual(answer, "")

    def test_answer_json_is_parsed(self):
        call, answer = parse_reply('{"type":"answer","content":"작업을 마쳤습니다."}')
        self.assertIsNone(call)
        self.assertEqual(answer, "작업을 마쳤습니다.")

    def test_thinking_block_is_not_exposed(self):
        call, answer = parse_reply("<think>내부 추론</think>{\"type\":\"answer\",\"content\":\"완료\"}")
        self.assertIsNone(call)
        self.assertEqual(answer, "완료")


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data_patch = patch.object(tools, "DATA", self.root / "data")
        self.workspace_patch = patch.object(tools, "WORKSPACE", self.root / "workspace")
        self.data_patch.start()
        self.workspace_patch.start()

    def tearDown(self):
        self.workspace_patch.stop()
        self.data_patch.stop()
        self.temp.cleanup()

    def _insert_due(self, repeat=""):
        due = (datetime.datetime.now() - datetime.timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M")
        db = tools._db()
        try:
            cursor = db.execute(
                "INSERT INTO reminders(content,due,repeat) VALUES(?,?,?)",
                ("테스트 예약", due, repeat),
            )
            db.commit()
            return cursor.lastrowid
        finally:
            db.close()

    def test_due_lookup_does_not_consume_reminder(self):
        reminder_id = self._insert_due()
        self.assertEqual(tools.due_reminders()[0]["id"], reminder_id)
        self.assertEqual(tools.due_reminders()[0]["id"], reminder_id)
        self.assertEqual(tools.take_due(), "테스트 예약")
        self.assertEqual(tools.due_reminders(), [])

    def test_daily_reminder_moves_to_future(self):
        self._insert_due("daily")
        self.assertEqual(tools.take_due(), "테스트 예약")
        db = tools._db()
        try:
            due, done = db.execute("SELECT due,done FROM reminders").fetchone()
        finally:
            db.close()
        self.assertEqual(done, 0)
        self.assertGreater(datetime.datetime.strptime(due, "%Y-%m-%d %H:%M"), datetime.datetime.now())

    def test_future_reminder_is_not_due(self):
        future = (datetime.datetime.now() + datetime.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        db = tools._db()
        try:
            db.execute("INSERT INTO reminders(content,due) VALUES(?,?)", ("나중 예약", future))
            db.commit()
        finally:
            db.close()
        self.assertEqual(tools.due_reminders(), [])


class WebValidationTests(unittest.TestCase):
    def test_non_web_scheme_is_rejected(self):
        with self.assertRaises(ValueError):
            web._check("file:///C:/Windows/win.ini")

    def test_search_requires_a_bounded_query(self):
        with self.assertRaises(ValueError):
            web.search("")
        with self.assertRaises(ValueError):
            web.search("x" * 501)

    def test_page_url_length_is_bounded(self):
        with self.assertRaises(ValueError):
            web.read("https://example.com/" + "x" * 2048)


if __name__ == "__main__":
    unittest.main()
