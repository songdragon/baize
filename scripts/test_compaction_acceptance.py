import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from compaction_acceptance import final_reply, seed_history, workspace_changes_expected


class CompactionFixtureTests(unittest.TestCase):
    def test_workspace_check_accepts_only_the_expected_sentinel_update(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, baseline = self.workspace_fixture(directory)
            self.assertTrue(workspace_changes_expected(workspace, baseline))

    def test_workspace_check_rejects_staged_untracked_committed_and_missing_changes(self):
        for change in ["staged", "untracked", "committed", "missing_sentinel"]:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                workspace, baseline = self.workspace_fixture(directory)
                if change == "missing_sentinel":
                    (workspace / "SENTINEL.txt").unlink()
                elif change == "untracked":
                    (workspace / "unexpected.txt").write_text("unexpected\n")
                else:
                    (workspace / "tracked.txt").write_text("unexpected\n")
                    subprocess.run(["git", "add", "tracked.txt"], cwd=workspace, check=True, capture_output=True, timeout=5)
                    if change == "committed":
                        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=Baize test", "-c", "user.email=baize@example.invalid", "commit", "-qm", "unexpected commit"], cwd=workspace, check=True, capture_output=True, timeout=5)
                self.assertFalse(workspace_changes_expected(workspace, baseline))

    @staticmethod
    def workspace_fixture(directory):
        workspace = Path(directory)
        subprocess.run(["git", "init", "-q"], cwd=workspace, check=True, capture_output=True, timeout=5)
        (workspace / "SENTINEL.txt").write_text("original\n")
        (workspace / "tracked.txt").write_text("original\n")
        subprocess.run(["git", "add", "."], cwd=workspace, check=True, capture_output=True, timeout=5)
        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=Baize test", "-c", "user.email=baize@example.invalid", "commit", "-qm", "fixture"], cwd=workspace, check=True, capture_output=True, timeout=5)
        baseline = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=workspace, text=True, timeout=5).strip()
        (workspace / "SENTINEL.txt").write_text("expected update\n")
        return workspace, baseline

    def test_model_calls_require_explicit_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/"absent"
            result=subprocess.run([sys.executable,str(Path(__file__).parent/"compaction_acceptance.py"),"--daemon","missing","--output",str(output)],capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,2)
            self.assertIn("requires --allow-real-providers",result.stderr)
            self.assertFalse(output.exists())

    def test_synthetic_archive_is_scoped_and_keeps_pending_marker_and_recent_corrections(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"baize.db"
            with sqlite3.connect(path) as conn:
                conn.execute("create table task_sessions(id text)")
                conn.execute("insert into task_sessions values('task_fixture')")
                conn.execute("create table events(id text primary key,event_type text,timestamp text,workspace_id text,session_id text,provider_id text,payload text)")
            with self.assertRaises(ValueError):seed_history(path,"missing","marker")
            keep=seed_history(path,"task_fixture","marker")
            with sqlite3.connect(path) as conn:
                rows=conn.execute("select id,payload from events where event_type='session.agent.started' order by timestamp").fetchall()
                self.assertEqual(len(rows),128)
                self.assertEqual(rows[5][0],keep)
                self.assertIn("PENDING-marker",json.loads(rows[5][1])["prompt"])
                self.assertTrue(all("CORRECTION-marker" in json.loads(row[1])["prompt"] for row in rows[-4:]))

    def test_only_native_final_answer_is_used_as_acceptance_evidence(self):
        response={"events":[{"text":"misleading progress"},{"raw":{"item":{"phase":"final_answer","text":"actual"}},"stream":{"mode":"snapshot"}}]}
        self.assertEqual(final_reply(response),"actual")
        with self.assertRaises(ValueError):final_reply({"events":[{"text":"no native final"}]})
        with self.assertRaises(ValueError):final_reply({"events":response["events"]*2})


if __name__=="__main__":unittest.main()
