#!/usr/bin/env python3
"""Release production TUI in a real PTY against an isolated, provider-rejecting daemon."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import struct
import subprocess
import termios
import time
import urllib.error
import urllib.request
import uuid
from tui_interaction_smoke import Client


def seed_fixture(database, session):
    if not database.is_file():
        raise ValueError("Existing isolated database required")
    with sqlite3.connect(database) as conn:
        if not conn.execute("select 1 from task_sessions where id=?", (session,)).fetchone():
            raise ValueError("Acceptance session not found")
        if conn.execute("select 1 from events where session_id=? and event_type='session.agent.started'", (session,)).fetchone():
            raise ValueError("Refusing to overwrite an existing conversation")
        base = datetime.now(timezone.utc)
        keep = None
        for index in range(12):
            prompt = "resolved archive " * 2000 if index < 8 else f"recent correction {index}"
            if index == 0:
                prompt = "BEGIN_ORIGINAL " + "historical detail " * 35 + " END_ORIGINAL"
            if index == 1:
                prompt = "UNFINISHED_KEEP: preserve this unresolved user request"
            for part, (kind, payload) in enumerate([
                ("session.agent.started", {"prompt": prompt, "pty_fixture": True}),
                ("session.agent.output", {"text": f"historical assistant suggestion {index}"}),
                ("session.agent.completed", {"pty_fixture": True}),
            ]):
                identifier = "evt_" + str(uuid.uuid4())
                if index == 1 and part == 0:
                    keep = identifier
                timestamp = (base + timedelta(microseconds=index * 3 + part)).isoformat().replace("+00:00", "Z")
                conn.execute("insert into events(id,event_type,timestamp,workspace_id,session_id,provider_id,payload) values(?,?,?,?,?,?,?)", (identifier, kind, timestamp, None, session, "pty_fixture", json.dumps(payload)))
        return keep


def wait_text(client, text, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if text in client.screen():
            return
        client.drain(.1)
    raise AssertionError(f"Screen missing {text!r}:\n{client.screen()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tui", type=Path, required=True)
    parser.add_argument("--daemon", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    tui, daemon = args.tui.resolve(strict=True), args.daemon.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    workspace = output / "workspace"
    workspace.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=workspace, check=True, capture_output=True)
    (workspace / "AGENTS.md").write_text("Isolated PTY fixture. Never call a provider.\n")
    attachment = workspace / "fixture.png"
    attachment.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z1xkAAAAASUVORK5CYII="))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "BAIZE_ACCEPTANCE_PORT": str(port), "BAIZE_DATA_DIR": str(output / "daemon-data")}
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    process = client = None
    report = {"passed": False, "provider_prompts_submitted": 0, "checks": {}, "tui_sha256": hashlib.sha256(tui.read_bytes()).hexdigest(), "daemon_sha256": hashlib.sha256(daemon.read_bytes()).hexdigest(), "scope": "Production Ratatui/Crossterm code with injected isolated configuration; real PTY and real HTTP/storage. The acceptance executor rejects every provider call."}
    def check(name, condition):
        report["checks"][name] = bool(condition)
        assert condition, name
    def api(method, path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(), method=method, headers={"Content-Type": "application/json"})
        with http.open(request, timeout=8) as response:
            return json.load(response)
    def stop():
        nonlocal process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
    def start():
        nonlocal process
        with (output / "daemon.log").open("ab") as log:
            process = subprocess.Popen([daemon], cwd=workspace, env=env, stdout=log, stderr=subprocess.STDOUT)
        for _ in range(80):
            try:
                if api("GET", "/health")["status"] == "ok":
                    return
            except (OSError, urllib.error.URLError):
                time.sleep(.05)
        raise TimeoutError("Isolated daemon did not start")
    def launch():
        c = Client(tui, output / "client-data", environment={"BAIZE_ACCEPTANCE_PORT": str(port)}, workspace=workspace)
        c.send(b"\x0c", 1)
        wait_text(c, "COMPOSER_DRAFT_NOT_SENT")
        return c
    def open_review(c):
        c.send(b"\x0b")
        wait_text(c, "Commands")
        c.send(b"workbench")
        wait_text(c, "Context workbench")
        c.send(b"\r")
        wait_text(c, "Fresh scope loaded")
    def snapshot(name):
        (output / f"{name}.ansi").write_bytes(client.output)
        (output / f"{name}.txt").write_text(client.screen())
    def cache():
        return json.loads((output / "client-data/tui-drafts.json").read_text())["workspaces"][str(workspace)]
    try:
        start()
        workspace_id = api("POST", "/workspaces", {"path": str(workspace)})["workspace"]["id"]
        session = api("POST", "/sessions", {"workspace_id": workspace_id, "provider_id": "codex", "objective": "Context workbench PTY acceptance"})["session"]["id"]
        stop()
        keep = seed_fixture(output / "daemon-data/baize.db", session)
        client_data = output / "client-data"
        client_data.mkdir()
        (client_data / "tui-drafts.json").write_text(json.dumps({"version": 2, "workspaces": {str(workspace): {"drafts": {session: ["COMPOSER_DRAFT_NOT_SENT", 24, [str(attachment)]]}, "submissions": {}}}}))
        start()
        path = f"/sessions/{session}/compaction"
        client = launch()
        open_review(client)
        client.send(b"\r")
        wait_text(client, "END_ORIGINAL")
        check("full_original_beyond_excerpt_is_visible", "Original user" in client.screen())
        snapshot("01-full-original")
        client.send(b"\x1b[B ", .6)
        wait_text(client, "Fresh scope loaded")
        check("unfinished_turn_selected_without_typing_id", cache()["context_reviews"][session]["keep"] == [keep])
        client.send(b"\t\x01")  # Summary; Ctrl-A selects summary only.
        summary = "Reviewed resolved archive. 中文摘要。\nUnfinished request remains original."
        client.send(b"\x1b[200~" + summary.encode() + b"\x1b[201~", .6)
        check("summary_and_composer_checkpointed_separately", cache()["context_reviews"][session]["summary"] == summary and cache()["drafts"][session][0] == "COMPOSER_DRAFT_NOT_SENT" and cache()["drafts"][session][2] == [str(attachment)])
        snapshot("02-edited-draft")
        client.process.kill()
        client.process.wait(timeout=3)
        client.close()
        client = launch()
        open_review(client)
        client.send(b"\t")
        wait_text(client, "中文摘要")
        check("review_draft_and_retained_scope_survive_client_crash", cache()["context_reviews"][session]["summary"] == summary and cache()["context_reviews"][session]["keep"] == [keep])
        snapshot("03-restored-summary")
        client.send(b"\t")
        api("POST", f"/sessions/{session}/prompt", {"prompt": "/remember pty_changed Requirement changed during review"})
        client.send(b"\r")
        wait_text(client, "Compaction plan changed")
        check("stale_plan_rejected_and_draft_preserved", cache()["context_reviews"][session]["summary"] == summary and not api("POST", path, {"action": "history"})["compactions"])
        snapshot("04-stale-plan")
        client.send(b"\x12")
        wait_text(client, "Fresh scope loaded")
        client.send(b"\r")
        wait_text(client, "Before:")
        check("before_after_budget_is_visible_without_applying", "After:" in client.screen() and not api("POST", path, {"action": "history"})["compactions"])
        client.send(b"\x10")
        wait_text(client, "Target: antigravity")
        check("target_change_invalidates_preview", "Before:" not in client.screen())
        client.send(b"\r")
        wait_text(client, "Before:")
        snapshot("05-budget")
        fcntl.ioctl(client.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 15, 48, 0, 0))
        client.process.send_signal(signal.SIGWINCH)
        client.drain(.3)
        wait_text(client, "Resize to at least")
        client.send(b"\r")
        check("small_terminal_cannot_apply", not api("POST", path, {"action": "history"})["compactions"])
        fcntl.ioctl(client.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 38, 112, 0, 0))
        client.process.send_signal(signal.SIGWINCH)
        client.drain(.3)
        wait_text(client, "Before:")
        client.send(b"\r")
        wait_text(client, "APPLY REVIEWED SUMMARY")
        client.send(b"\r")
        check("enter_alone_never_confirms_application", not api("POST", path, {"action": "history"})["compactions"])
        snapshot("06-confirmation")
        client.send(b" \x1b[B \r", .6)
        wait_text(client, "Recorded versions loaded")
        history = api("POST", path, {"action": "history"})["compactions"]
        check("exact_reviewed_summary_applied_once", len(history) == 1 and history[0]["active"] and history[0]["summary"] == summary and keep not in history[0]["source_event_ids"])
        snapshot("07-applied-version")
        client.send(b"\x04")
        wait_text(client, "REVOKE ACTIVE SUMMARY")
        client.send(b" \r", .6)
        wait_text(client, "Recorded versions loaded")
        check("explicit_revocation_restores_budget_protection", not api("POST", path, {"action": "history"})["compactions"][0]["active"] and api("POST", f"/sessions/{session}/context-preview", {"provider_id": "antigravity", "prompt": "continue"})["context"]["blocked"])
        snapshot("08-revoked-version")
        client.send(b"\x11")
        wait_text(client, "Leave Baize?")
        client.send(b"\x03\x03")
        check("repeated_exit_shortcuts_require_confirmation", client.process.poll() is None)
        client.send(b"\x1b")
        wait_text(client, "Context workbench")
        client.send(b"\x1b")
        wait_text(client, "COMPOSER_DRAFT_NOT_SENT")
        check("composer_and_attachment_survive_full_review", cache()["drafts"][session][0] == "COMPOSER_DRAFT_NOT_SENT" and cache()["drafts"][session][2] == [str(attachment)])
        client.send(b"\x11\r")
        check("terminal_restored_after_normal_exit", client.process.wait(timeout=3) == 0 and termios.tcgetattr(client.slave) == client.original and b"\x1b[?1049l" in client.output)
        snapshot("09-exited")
        with sqlite3.connect(output / "daemon-data/baize.db") as conn:
            starts = conn.execute("select payload from events where event_type='session.agent.started'").fetchall()
        check("no_provider_prompt_dispatched", len(starts) == 12 and all(json.loads(row[0]).get("pty_fixture") for row in starts))
        report["passed"] = all(report["checks"].values())
        report["session_id"] = session
    except Exception as error:
        report["error"] = str(error)
        if client:
            snapshot("failure")
        raise
    finally:
        if client:
            client.close()
        stop()
        (output / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
