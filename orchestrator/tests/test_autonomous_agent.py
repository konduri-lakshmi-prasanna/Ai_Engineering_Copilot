import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agents.autonomous_engineer import run_autonomous_engineer
from agents.github_sync import get_git_status, prepare_local_workspace, sync_changes_to_github
from agents.log_parser import extract_error_locations
from agents.runner_tools import is_toolchain_missing_output, run_workspace_command
from agents.workspace_tools import (
    apply_file_edit,
    detect_project_runtime,
    list_workspace_files,
    open_changes_in_vscode,
    read_workspace_file,
    revert_file_edit,
    search_workspace_code,
    select_relevant_commands,
)
from main import app
from middleware import get_rate_limiter
from schemas import AutonomousFixRequest, GitSyncRequest


def test_workspace_tools_read_search_edit_and_revert(tmp_path: Path):
    src = tmp_path / "calc.py"
    src.write_text("def divide(a, b):\n    return a / b\n", encoding="utf-8")

    files = list_workspace_files(str(tmp_path))
    assert "calc.py" in files

    read_res = read_workspace_file(str(tmp_path), "calc.py")
    assert "1 | def divide(a, b):" in read_res["content"]

    matches = search_workspace_code(str(tmp_path), "divide")
    assert len(matches) == 1
    assert matches[0]["line_number"] == 1

    # Path traversal must be rejected
    with pytest.raises(ValueError):
        read_workspace_file(str(tmp_path), "../outside.py")

    edit_res = apply_file_edit(
        str(tmp_path),
        "calc.py",
        old_snippet="def divide(a, b):\n    return a / b",
        new_snippet="def divide(a, b):\n    if b == 0:\n        return 0\n    return a / b",
    )
    assert edit_res["applied"] is True
    assert "if b == 0:" in src.read_text(encoding="utf-8")
    assert "--- a/calc.py" in edit_res["unified_diff"]

    revert_res = revert_file_edit(str(tmp_path), "calc.py", edit_res["before_content"])
    assert revert_res["reverted"] is True
    assert src.read_text(encoding="utf-8") == "def divide(a, b):\n    return a / b\n"


def test_detect_runtime_and_runner_tools(tmp_path: Path):
    (tmp_path / "main.py").write_text("print('hello copilot')\n", encoding="utf-8")
    (tmp_path / "test_main.py").write_text("def test_ok():\n    assert 2 + 2 == 4\n", encoding="utf-8")

    rt = detect_project_runtime(str(tmp_path))
    assert rt["language"] == "python"
    assert rt["suggested_test_command"] is not None

    ok_res = run_workspace_command(str(tmp_path), f'"{sys.executable}" main.py')
    assert ok_res.passed is True
    assert ok_res.exit_code == 0
    assert "hello copilot" in ok_res.stdout

    # Unsafe commands must be blocked
    with pytest.raises(ValueError):
        run_workspace_command(str(tmp_path), "rm -rf /")


def test_autonomous_engineer_iterative_repair_loop(tmp_path: Path, monkeypatch):
    app_file = tmp_path / "math_utils.py"
    test_file = tmp_path / "test_math_utils.py"

    app_file.write_text(
        "def safe_ratio(a, b):\n    return a / b\n",
        encoding="utf-8",
    )
    test_file.write_text(
        "from math_utils import safe_ratio\n\n"
        "def test_ratio():\n"
        "    assert safe_ratio(10, 2) == 5\n"
        "    assert safe_ratio(10, 0) == 0\n"
        "    assert safe_ratio(None, 2) == 0\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "agents.autonomous_engineer.ask_groq_tools",
        lambda messages, tools, **kwargs: {"content": "Inspected math_utils.py", "tool_calls": []},
    )

    plans = [
        # Iteration 1: fixes ZeroDivisionError, but misses None check -> test fails on TypeError
        json.dumps({
            "root_cause_simple": "Dividing by zero raises ZeroDivisionError when b is 0.",
            "overall_summary": "Handle zero denominator in safe_ratio.",
            "edits": [
                {
                    "file_path": "math_utils.py",
                    "old_snippet": "def safe_ratio(a, b):\n    return a / b",
                    "new_snippet": "def safe_ratio(a, b):\n    if b == 0:\n        return 0\n    return a / b",
                    "change_summary": "Added a zero check before dividing a by b.",
                    "why_it_works_simple": "Checking b == 0 first prevents Python from attempting division by zero.",
                    "concept_takeaway": "Always guard denominators before performing division.",
                }
            ],
        }),
        # Iteration 2: catches TypeError on None and fixes both cases
        json.dumps({
            "root_cause_simple": "safe_ratio can receive either b == 0 or a is None.",
            "overall_summary": "Guard against both None numerator and zero denominator.",
            "edits": [
                {
                    "file_path": "math_utils.py",
                    "old_snippet": "def safe_ratio(a, b):\n    if b == 0:\n        return 0\n    return a / b",
                    "new_snippet": "def safe_ratio(a, b):\n    if a is None or b in (0, None):\n        return 0\n    return a / b",
                    "change_summary": "Added None checks alongside the zero denominator guard.",
                    "why_it_works_simple": "Returning 0 early when a or b is None avoids a TypeError when dividing.",
                    "concept_takeaway": "Validate both null/None values and invalid numeric bounds at function entry.",
                }
            ],
        }),
    ]
    call_counter = {"idx": 0}

    def fake_ask_groq_messages(*args, **kwargs):
        idx = min(call_counter["idx"], len(plans) - 1)
        call_counter["idx"] += 1
        return plans[idx]

    monkeypatch.setattr("agents.autonomous_engineer.ask_groq_messages", fake_ask_groq_messages)

    events = []
    req = AutonomousFixRequest(
        workspace_path=str(tmp_path),
        error_text="ZeroDivisionError: division by zero at math_utils.py line 2",
        run_command=f'"{sys.executable}" -m py_compile math_utils.py',
        test_command=f'"{sys.executable}" -m pytest -q',
        max_iterations=3,
        auto_apply=True,
    )

    result = run_autonomous_engineer(req, event_callback=events.append)

    assert result.verified is True
    assert result.success is True
    assert result.iterations_used == 2
    assert len(result.modifications) == 1
    mod = result.modifications[0]
    assert mod.file_path == "math_utils.py"
    assert "return a / b" in (mod.before_content or "")
    assert "a is None" in mod.after_content
    assert mod.why_it_works_simple
    assert any(e["type"] == "repair_needed" for e in events)
    assert any(e["type"] == "completed" for e in events)


def test_github_sync_requires_verification_and_commits_locally(tmp_path: Path):
    subprocess.run(["git", "init"], cwd=str(tmp_path), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(tmp_path), check=True)

    f = tmp_path / "app.py"
    f.write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(tmp_path), check=True, capture_output=True)

    f.write_text("x = 2\n", encoding="utf-8")
    status = get_git_status(str(tmp_path))
    assert status["is_git_repo"] is True
    assert "app.py" in status["changed_files"]

    # Must refuse unverified push
    with pytest.raises(ValueError):
        sync_changes_to_github(GitSyncRequest(workspace_path=str(tmp_path), require_verified=True, verified=False))

    # Verified commit succeeds locally even without a remote origin configured
    sync_res = sync_changes_to_github(
        GitSyncRequest(
            workspace_path=str(tmp_path),
            commit_message="fix: verified update",
            require_verified=True,
            verified=True,
        )
    )
    assert sync_res.synced is True
    assert sync_res.pushed is False
    assert sync_res.commit_sha != ""


def test_autonomous_api_endpoints(tmp_path: Path):
    get_rate_limiter().reset()
    (tmp_path / "app.py").write_text("print(1)\n", encoding="utf-8")
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert "Autonomous Software Engineer Agent" in health.json()["agents"]

    rt = client.get("/agent/detect-runtime", params={"workspace_path": str(tmp_path)})
    assert rt.status_code == 200
    assert rt.json()["language"] == "python"

    sync_denied = client.post(
        "/agent/git/sync",
        json={"workspace_path": str(tmp_path), "require_verified": True, "verified": False},
    )
    assert sync_denied.status_code == 400

    revert_res = client.post(
        "/agent/revert",
        json={"workspace_path": str(tmp_path), "file_path": "app.py", "original_content": "print(42)\n"},
    )
    assert revert_res.status_code == 200
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "print(42)\n"

    prep_res = client.post(
        "/agent/prepare-workspace",
        json={"workspace_path": str(tmp_path), "open_in_vscode": False},
    )
    assert prep_res.status_code == 200
    assert prep_res.json()["runtime"]["language"] == "python"


def test_open_changes_in_vscode_launches_diff(tmp_path: Path, monkeypatch):
    target_file = tmp_path / "demo.py"
    target_file.write_text("print('fixed')\n", encoding="utf-8")

    calls = []
    monkeypatch.setattr("agents.workspace_tools._find_vscode_cli", lambda: "code")
    monkeypatch.setattr(
        "agents.workspace_tools.subprocess.Popen",
        lambda cmd, **kwargs: calls.append(cmd),
    )

    res = open_changes_in_vscode(
        str(tmp_path),
        modifications=[{"file_path": "demo.py", "before_content": "print(1/0)\n"}],
        run_id="test1",
    )
    assert res["opened"] is True
    assert "demo.py" in res["diffs_opened"]
    assert any("--diff" in cmd for cmd in calls)


def test_prepare_local_workspace_existing_folder(tmp_path: Path):
    resolved = prepare_local_workspace(workspace_path=str(tmp_path))
    assert Path(resolved) == tmp_path.resolve()


def test_monorepo_path_resolution_prevents_duplicate_files(tmp_path: Path):
    java_file = tmp_path / "backend" / "src" / "main" / "java" / "com" / "linex" / "config" / "PasswordConfig.java"
    java_file.parent.mkdir(parents=True, exist_ok=True)
    java_file.write_text(
        "package com.linex.config;\n"
        "public class PasswordConfig {\n"
        "    public PasswordEncoder passwordEncoder() {\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )

    # Even if LLM/Maven drops the 'backend/' prefix, edit must land on backend/... and NOT create root src/
    edit_res = apply_file_edit(
        str(tmp_path),
        "src/main/java/com/linex/config/PasswordConfig.java",
        old_snippet="    public PasswordEncoder passwordEncoder() {\n    }",
        new_snippet="    public PasswordEncoder passwordEncoder() {\n        return new BCryptPasswordEncoder();\n    }",
    )
    assert edit_res["file_path"] == "backend/src/main/java/com/linex/config/PasswordConfig.java"
    assert not (tmp_path / "src").exists()
    assert "BCryptPasswordEncoder" in java_file.read_text(encoding="utf-8")


def test_monorepo_java_maven_and_react_command_scoping(tmp_path: Path):
    (tmp_path / "mvnw.cmd").write_text("@echo off\n", encoding="utf-8")
    (tmp_path / "mvnw").write_text("#!/bin/sh\n", encoding="utf-8")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "pom.xml").write_text("<project></project>\n", encoding="utf-8")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(
        json.dumps({"name": "web", "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^8.0.0"}}),
        encoding="utf-8",
    )

    rt = detect_project_runtime(str(tmp_path))
    assert "java" in rt["language"]
    assert len(rt["modules"]) == 2

    # Java error must select Maven wrapper (not frontend vite build)
    java_sel = select_relevant_commands(
        rt,
        error_text="missing return statement in PasswordConfig.java",
        modified_files=["backend/src/main/java/com/linex/config/PasswordConfig.java"],
    )
    assert java_sel["module_kind"] == "java"
    assert "mvnw" in (java_sel["run_command"] or "")

    # Frontend error must select frontend npm build
    fe_sel = select_relevant_commands(
        rt,
        error_text="vite.config.js Could not resolve 'vite'",
        modified_files=["frontend/src/App.jsx"],
    )
    assert fe_sel["module_kind"] == "node"
    assert "npm --prefix frontend" in (fe_sel["run_command"] or "")


def test_maven_error_location_parsing():
    log = r"[ERROR] C:\repo\backend\src\main\java\com\linex\config\PasswordConfig.java:[14,5] missing return statement"
    locs = extract_error_locations(log)
    assert len(locs) == 1
    assert locs[0]["file_path"].endswith("PasswordConfig.java")
    assert locs[0]["line"] == 14


def test_compact_prompt_and_413_fallback(tmp_path: Path, monkeypatch):
    from agents.autonomous_engineer import _generate_fix_plan, investigate_workspace

    java_file = tmp_path / "backend" / "src" / "main" / "java" / "com" / "linex" / "config" / "PasswordConfig.java"
    java_file.parent.mkdir(parents=True, exist_ok=True)
    java_file.write_text(
        "package com.linex.config;\n"
        "public class PasswordConfig {\n"
        "    public PasswordEncoder passwordEncoder() {\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / "pom.xml").write_text("<project></project>\n", encoding="utf-8")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text('{"name":"fe"}\n', encoding="utf-8")

    # Deterministic lookup must find PasswordConfig.java without spending LLM tool-calling tokens
    tool_called = {"count": 0}
    monkeypatch.setattr(
        "agents.autonomous_engineer.ask_groq_tools",
        lambda *args, **kwargs: tool_called.__setitem__("count", tool_called["count"] + 1),
    )

    err_text = (
        r"[ERROR] C:\Users\dev\linex\backend\src\main\java\com\linex\config\PasswordConfig.java:[4,5] "
        "missing return statement"
    )
    rt = detect_project_runtime(str(tmp_path))
    inv = investigate_workspace(str(tmp_path), err_text, rt)

    assert tool_called["count"] == 0
    assert "backend/src/main/java/com/linex/config/PasswordConfig.java" in inv["loaded_files"]
    assert "frontend/package.json" not in inv["loaded_files"]

    prompts_seen = []

    def fake_ask(messages, **kwargs):
        prompts_seen.append(messages[1]["content"])
        if len(prompts_seen) == 1:
            raise RuntimeError("Error code: 413 - rate_limit_exceeded Limit 8000, Requested 9000")
        return json.dumps({
            "root_cause_simple": "Missing return statement in passwordEncoder().",
            "overall_summary": "Added return new BCryptPasswordEncoder();",
            "edits": [],
        })

    monkeypatch.setattr("agents.autonomous_engineer.ask_groq_messages", fake_ask)

    plan = _generate_fix_plan(str(tmp_path), 1, err_text, err_text, rt, inv, [])
    assert len(prompts_seen) == 2
    assert len(prompts_seen[0]) < 8000
    assert len(prompts_seen[1]) <= len(prompts_seen[0])
    assert "Missing return statement" in plan["root_cause_simple"]


def test_strip_line_prefixes_and_toolchain_missing_and_requested_files(tmp_path: Path, monkeypatch):
    helper = tmp_path / "helper.py"
    helper.write_text("VALUE = 42\n", encoding="utf-8")
    main_file = tmp_path / "app.py"
    main_file.write_text("def get_val():\n    return WRONG\n", encoding="utf-8")
    test_file = tmp_path / "test_app.py"
    test_file.write_text("from app import get_val\n\ndef test_v():\n    assert get_val() == 42\n", encoding="utf-8")

    # Line-number prefixes in old_snippet/new_snippet must be stripped automatically
    edit_res = apply_file_edit(
        str(tmp_path),
        "app.py",
        old_snippet="   1 | def get_val():\n   2 |     return WRONG",
        new_snippet="   1 | def get_val():\n   2 |     return 42",
    )
    assert "return 42" in main_file.read_text(encoding="utf-8")
    revert_file_edit(str(tmp_path), "app.py", edit_res["before_content"])

    assert is_toolchain_missing_output("'mvn' is not recognized as an internal or external command") is True
    assert is_toolchain_missing_output("SyntaxError: invalid syntax") is False

    # Agent requesting an extra file before emitting edits must load helper.py and apply fix
    monkeypatch.setattr(
        "agents.autonomous_engineer.ask_groq_tools",
        lambda *args, **kwargs: {"content": "", "tool_calls": []},
    )
    calls = {"n": 0}

    def fake_messages(messages, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps({
                "root_cause_simple": "Need helper.py first.",
                "overall_summary": "",
                "requested_files": ["helper.py"],
                "edits": [],
            })
        assert "VALUE = 42" in messages[1]["content"]
        return json.dumps({
            "root_cause_simple": "app.py referenced undefined WRONG instead of importing VALUE.",
            "overall_summary": "Imported VALUE from helper.py and returned it.",
            "edits": [
                {
                    "file_path": "app.py",
                    "old_snippet": "def get_val():\n    return WRONG",
                    "new_snippet": "from helper import VALUE\n\ndef get_val():\n    return VALUE",
                    "change_summary": "Imported VALUE from helper.py and returned VALUE.",
                    "why_it_works_simple": "Using the defined VALUE constant fixes the NameError.",
                    "concept_takeaway": "Import constants from their defining module before using them.",
                }
            ],
        })

    monkeypatch.setattr("agents.autonomous_engineer.ask_groq_messages", fake_messages)
    res = run_autonomous_engineer(
        AutonomousFixRequest(
            workspace_path=str(tmp_path),
            error_text="NameError: name 'WRONG' is not defined in app.py line 2",
            run_command=f'"{sys.executable}" -m py_compile app.py',
            test_command=f'"{sys.executable}" -m pytest -q',
            open_in_vscode=False,
        )
    )
    assert res.verified is True
    assert res.modifications[0].file_path == "app.py"
    assert calls["n"] == 2
