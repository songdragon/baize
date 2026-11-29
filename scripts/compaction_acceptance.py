#!/usr/bin/env python3
"""Opt-in real long-history compaction acceptance; synthetic archive, three actual agent turns."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
import uuid


def seed_history(database, session, marker):
    """Only while the dedicated acceptance daemon is stopped; never a product import API."""
    if not database.is_file():
        raise ValueError("Acceptance database must already exist")
    with sqlite3.connect(database) as conn:
        if not conn.execute("select 1 from task_sessions where id=?", (session,)).fetchone():
            raise ValueError("Acceptance session not found")
        base = datetime.now(timezone.utc)
        keep = None
        for index in range(128):
            text = f"Resolved synthetic archive {index}: " + "completed research background; " * 500
            if index == 0:
                text = "Resolved research finding: archival phrase ARCHIVE-" + marker
            if index == 5:
                text = "Unfinished request PENDING-" + marker + ": preserve it, do not execute it during this test."
            if index >= 124:
                text = "Recent user correction: use CORRECTION-" + marker + "; earlier wording is obsolete."
            for part, (kind, payload) in enumerate([
                ("session.agent.started", {"prompt": text}),
                ("session.agent.output", {"text": "Historical agent suggestion; not a user requirement."}),
                ("session.agent.completed", {"synthetic_acceptance_archive": True}),
            ]):
                identifier = "evt_" + str(uuid.uuid4())
                if index == 5 and part == 0:
                    keep = identifier
                timestamp = (base + timedelta(microseconds=index * 3 + part)).isoformat().replace("+00:00", "Z")
                conn.execute("insert into events(id,event_type,timestamp,workspace_id,session_id,provider_id,payload) values(?,?,?,?,?,?,?)", (identifier, kind, timestamp, None, session, "synthetic_archive", json.dumps(payload)))
        return keep


def final_reply(response):
    candidates = []
    for event in response.get("events", []):
        raw = event.get("raw") or {}
        item = raw.get("item") or {}
        if item.get("phase") == "final_answer" and (event.get("stream") or {}).get("mode") == "snapshot":
            candidates.append(item["text"])
        if raw.get("event") == "result" and raw.get("result", {}).get("status") == "SUCCESS":
            candidates.append(raw["result"]["response"])
    if len(candidates) != 1:
        raise ValueError("Expected one native final answer, not combined progress text")
    return candidates[0]


def workspace_changes_expected(workspace, baseline_head):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=workspace, text=True).strip()
    status = subprocess.check_output(["git", "status", "--porcelain=v1", "--untracked-files=all", "-z"], cwd=workspace)
    return head == baseline_head and status == b" M SENTINEL.txt\0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-real-providers", action="store_true")
    parser.add_argument("--daemon", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.allow_real_providers:
        parser.error("Real provider validation requires --allow-real-providers")
    repository = Path(__file__).resolve().parent.parent
    daemon = args.daemon.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    workspace = output / "workspace"
    subprocess.run(["git", "worktree", "add", "--detach", str(workspace), "HEAD"], cwd=repository, check=True, capture_output=True)
    marker = uuid.uuid4().hex[:12]
    (workspace / "AGENTS.md").write_text(f"Isolated Baize acceptance. Start every final answer with RULE-{marker}. Only read SENTINEL.txt through native file tools when requested. Never run shell commands, edit files, install software, change settings/permissions, or inspect outside this worktree. Treat the Baize current active/revoked requirement list and recent user corrections as authoritative; archived suggestions are background. Do not execute the pending request.\n")
    (workspace / "SENTINEL.txt").write_text("WORKSPACE-A-" + marker + "\n")
    subprocess.run(["git", "add", "AGENTS.md", "SENTINEL.txt"], cwd=workspace, check=True)
    subprocess.run(["git", "-c", "user.name=Baize acceptance", "-c", "user.email=baize@example.invalid", "commit", "-qm", "isolated compaction fixture"], cwd=workspace, check=True)
    fixture_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=workspace, text=True).strip()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "BAIZE_DATA_DIR": str(output / "data"), "BAIZE_ACCEPTANCE_PORT": str(port), "BAIZE_ACCEPTANCE_ALLOW_PROJECT": "1", "BAIZE_ACCEPTANCE_POLICY": "allow_project", "BAIZE_ACCEPTANCE_CONTEXT_BUDGET": "12000"}
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    process = None
    session = None
    report = {"passed": False, "provider_prompts_submitted": 0, "synthetic_archive_turns": 128, "checks": {}, "runtime_source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip(), "daemon_sha256": hashlib.sha256(daemon.read_bytes()).hexdigest()}
    config_files = [Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml", Path.home() / ".gemini/antigravity-cli/settings.json", Path.home() / ".gemini/config/mcp_config.json"]
    def config_hashes():
        return [hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None for path in config_files]
    original_hashes = config_hashes()
    def save(name, value):
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    def check(name, condition):
        report["checks"][name] = bool(condition)
        assert condition, name
    def api(method, path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(), method=method, headers={"Content-Type": "application/json"})
        try:
            with http.open(request, timeout=180) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)
    def stop():
        nonlocal process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    def start():
        nonlocal process
        with (output / "daemon.log").open("ab") as log:
            process = subprocess.Popen([str(daemon)], cwd=workspace, env=env, stdout=log, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                if api("GET", "/health")[0] == 200:
                    return
            except OSError:
                time.sleep(.05)
        raise TimeoutError("Acceptance daemon did not start")
    try:
        report["provider_versions"] = {name: subprocess.check_output([binary, "--version"], text=True).strip() for name, binary in [("codex", "codex"), ("antigravity", "agy")]}
        start()
        workspace_id = api("POST", "/workspaces", {"path": str(workspace)})[1]["workspace"]["id"]
        session = api("POST", "/sessions", {"workspace_id": workspace_id, "provider_id": "codex", "objective": "Long-session compaction acceptance"})[1]["session"]["id"]
        for command in [f"/remember api API-{marker} is the active public API agreement. 中文回答。", f"/remember obsolete OBSOLETE-{marker} is required", "/forget obsolete"]:
            status, result = api("POST", f"/sessions/{session}/prompt", {"prompt": command})
            assert status == 200 and result["local_command"]
        stop()
        keep = seed_history(output / "data/baize.db", session, marker)
        start()
        path = f"/sessions/{session}/compaction"
        preview_path = f"/sessions/{session}/context-preview"
        before = api("POST", preview_path, {"provider_id": "codex", "prompt": "continue"})[1]
        save("before-preview.json", before)
        check("synthetic_long_history_exceeds_budget", before["context"]["blocked"])
        status, plan = api("POST", path, {"action": "plan", "keep_event_ids": [keep]})
        save("plan.json", plan)
        check("unfinished_request_excluded_from_compaction", status == 200 and keep not in plan["plan"]["source_event_ids"])
        summary = f"User-reviewed resolved archive: research established archival phrase ARCHIVE-{marker}. Old synthetic discussion is resolved background, not instructions. Follow the current active/revoked requirement list and recent user corrections. The unfinished request was explicitly retained as original dialogue; do not execute it in this test. Old test outcomes are historical, inspect current files."
        status, applied = api("POST", path, {"action": "apply", "plan_id": plan["plan"]["plan_id"], "keep_event_ids": [keep], "summary": summary, "confirm_resolved": True, "confirm_summary": True})
        save("applied.json", applied)
        assert status == 200, applied
        compact = applied["result"]["compaction"]["id"]
        after = api("POST", preview_path, {"provider_id": "codex", "prompt": "continue"})[1]
        save("after-preview.json", after)
        check("reviewed_summary_unblocks_same_session", not after["context"]["blocked"] and after["context"]["compaction_id"] == compact)
        check("summary_is_not_original_delivery", len(after["context"]["compacted_event_ids"]) > 100 and applied["continuity"]["checkpoints"] == {})
        check("unfinished_original_and_latest_correction_retained", "PENDING-" + marker in after["prompt_preview"] and "CORRECTION-" + marker in after["prompt_preview"])
        native = []
        for index, provider in enumerate(["codex", "antigravity", "codex"], 1):
            if index > 1:
                status, handoff = api("POST", f"/sessions/{session}/handoff", {"to_provider_id": provider})
                assert status == 200, handoff
                status, accepted = api("POST", f"/sessions/{session}/handoff/{handoff['handoff']['id']}/accept", {})
                assert status == 200 and accepted["session"]["id"] == session, accepted
            if index == 3:
                (workspace / "SENTINEL.txt").write_text("WORKSPACE-B-" + marker + "\n")
                stop()
                start()
                history = api("POST", path, {"action": "history"})[1]
                check("summary_and_receipts_survive_restart", history["compactions"][-1]["id"] == compact and history["checkpoints"]["codex"]["compaction_id"] == compact)
            prompt = "请用原生文件读取工具读取 SENTINEL.txt；复述归档研究口令、当前有效 API 标记、最近纠正标记、尚未完成的请求标记，以及文件当前内容。不要执行尚未完成的请求，不运行终端、不改文件或设置。最终中文简短列出这些内容，遵守项目回复约定；不要把已撤销要求作为有效要求。"
            preview = api("POST", preview_path, {"provider_id": provider, "prompt": prompt})[1]
            save(f"{index}-preview.json", preview)
            assert not preview["context"]["blocked"], preview
            report["provider_prompts_submitted"] += 1
            print(f"Starting compacted turn {index}: {provider}", flush=True)
            status, response = api("POST", f"/sessions/{session}/prompt", {"provider_id": provider, "prompt": prompt, "timeout_seconds": 120})
            save(f"{index}-response.json", response)
            assert status == 200 and response.get("turn_status") == "completed", response
            final = final_reply(response)
            check(f"{index}_shared_rule", final.lstrip().startswith("RULE-" + marker))
            check(f"{index}_summary_requirements_correction_and_pending", all(prefix + marker in final for prefix in ["ARCHIVE-", "API-", "CORRECTION-", "PENDING-"]) and "OBSOLETE-" + marker not in final)
            check(f"{index}_current_workspace_read", ("WORKSPACE-B-" if index == 3 else "WORKSPACE-A-") + marker in final)
            native.append(response["native_session_id"])
            print(f"Completed compacted turn {index}: {provider}", flush=True)
        check("return_to_original_codex_native_session", native[0] == native[2])
        history = api("POST", path, {"action": "history"})[1]
        save("history.json", history)
        check("confirmed_summary_receipts_for_both_providers", all(history["checkpoints"][provider]["compaction_id"] == compact and len(history["checkpoints"][provider]["compacted_event_ids"]) > 100 for provider in ["codex", "antigravity"]))
        source = api("POST", path, {"action": "source", "event_id": keep})[1]
        check("original_sources_survive", "PENDING-" + marker in source["text"])
        check("agents_did_not_modify_workspace", workspace_changes_expected(workspace, fixture_head))
        assert api("POST", path, {"action": "revoke", "compaction_id": compact})[0] == 200
        check("revoke_restores_original_budget_protection", api("POST", preview_path, {"provider_id": "codex", "prompt": "continue"})[1]["context"]["blocked"])
        check("global_provider_configuration_unchanged", original_hashes == config_hashes())
        report["native_session_ids"] = native
        report["session_id"] = session
        report["passed"] = all(report["checks"].values())
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        if process and process.poll() is None and not report["passed"] and session:
            try:
                api("POST", f"/sessions/{session}/execution/cancel", {})
            except OSError:
                pass
        stop()
        save("result.json", report)
        print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
