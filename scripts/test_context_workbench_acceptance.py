from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from context_workbench_acceptance import seed_fixture


class ContextWorkbenchFixtureTests(unittest.TestCase):
    def test_missing_database_is_rejected_without_creating_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.db"
            with self.assertRaises(ValueError):
                seed_fixture(path, "task_fixture")
            self.assertFalse(path.exists())

    def test_seed_keeps_pending_and_complete_source_and_never_overwrites_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.db"
            with sqlite3.connect(path) as conn:
                conn.execute("create table task_sessions(id text)")
                conn.execute("insert into task_sessions values('task_fixture')")
                conn.execute("create table events(id text primary key,event_type text,timestamp text,workspace_id text,session_id text,provider_id text,payload text)")
            with self.assertRaises(ValueError):
                seed_fixture(path, "other_session")
            keep = seed_fixture(path, "task_fixture")
            with sqlite3.connect(path) as conn:
                rows = conn.execute("select id,payload from events where event_type='session.agent.started' order by timestamp").fetchall()
            self.assertEqual(len(rows), 12)
            self.assertEqual(rows[1][0], keep)
            self.assertIn("UNFINISHED_KEEP", json.loads(rows[1][1])["prompt"])
            original = json.loads(rows[0][1])["prompt"]
            self.assertNotIn("END_ORIGINAL", original[:180])
            self.assertIn("END_ORIGINAL", original)
            self.assertTrue(all(json.loads(payload)["pty_fixture"] for _, payload in rows))
            with self.assertRaises(ValueError):
                seed_fixture(path, "task_fixture")
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute("select count(*) from events").fetchone()[0], 36)
