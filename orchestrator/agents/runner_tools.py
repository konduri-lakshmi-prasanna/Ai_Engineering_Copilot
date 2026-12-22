"""Safe local application/test execution tools for the autonomous engineering agent."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from agents.log_parser import detect_error_type
from agents.workspace_tools import resolve_workspace_path, select_relevant_commands_list
from schemas import CommandExecutionResult

_BLOCKED_COMMAND_PATTERNS = [
    re.compile(r"\brm\s+-rf\s+[/~]", re.IGNORECASE),
    re.compile(r"\bdel\s+/[sqf]", re.IGNORECASE),
    re.compile(r"\brmdir\s+/s", re.IGNORECASE),
    re.compile(r"\bformat\s+[a-z]:", re.IGNORECASE),
    re.compile(r"\b(?:shutdown|reboot|mkfs|dd\s+if=)\b", re.IGNORECASE),
    re.compile(r"\bgit\s+push\s+.*--force", re.IGNORECASE),
    re.compile(r"(?:curl|wget)[^|]*\|\s*(?:sh|bash|powershell)", re.IGNORECASE),
]

_LONG_RUNNING_SERVER_RE = re.compile(
    r"\b(?:uvicorn|gunicorn|flask\s+run|react-scripts\s+start|npm\s+(?:--prefix\s+\S+\s+)?start|next\s+dev|vite)\b",
    re.IGNORECASE,
)

_MAX_OUTPUT_CHARS = 12_000


def _validate_command(command: str) -> None:
    cmd = (command or "").strip()
    if not cmd:
        raise ValueError("Command must not be empty.")
    for pat in _BLOCKED_COMMAND_PATTERNS:
        if pat.search(cmd):
            raise ValueError(f"Blocked unsafe command pattern in '{cmd}'.")


def _discover_java_home() -> Optional[str]:
    """Finds an installed JDK directory when JAVA_HOME is not set (common on Windows)."""
    existing = os.environ.get("JAVA_HOME", "").strip()
    if existing and Path(existing).is_dir():
        return existing

    search_roots = []
    if os.name == "nt":
        for env_key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "USERPROFILE"):
            val = os.environ.get(env_key, "")
            if not val:
                continue
            base = Path(val)
            for sub in ("Java", "Eclipse Adoptium", "Microsoft", "Zulu", "Amazon Corretto", ".jdks"):
                candidate = base / sub
                if candidate.is_dir():
                    search_roots.append(candidate)
    else:
        for p in ("/usr/lib/jvm", "/Library/Java/JavaVirtualMachines", str(Path.home() / ".jdks")):
            if Path(p).is_dir():
                search_roots.append(Path(p))

    javac_name = "javac.exe" if os.name == "nt" else "javac"
    for parent in search_roots:
        try:
            for child in sorted(parent.iterdir(), reverse=True):
                if (child / "bin" / javac_name).exists():
                    return str(child)
                if (child / "Contents" / "Home" / "bin" / javac_name).exists():
                    return str(child / "Contents" / "Home")
        except OSError:
            continue
    return None


def is_toolchain_missing_output(output: str) -> bool:
    """Returns True when command failure is caused by a missing OS tool rather than source code."""
    if not output:
        return False
    return bool(
        re.search(
            r"is not recognized as an internal or external command"
            r"|The term ['\"][^'\"]+['\"] is not recognized"
            r"|command not found"
            r"|JAVA_HOME is not defined correctly"
            r"|JAVA_HOME environment variable is not defined",
            output,
            re.IGNORECASE,
        )
    )


def _tail_text(text: str, limit: int = _MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return "... [earlier output truncated]\n" + text[-limit:]


def run_workspace_command(
    workspace_path: str,
    command: str,
    timeout_seconds: int = 90,
    server_smoke_seconds: int = 8,
) -> CommandExecutionResult:
    """
    Runs a build, test, or application command inside `workspace_path`.
    If the command starts a foreground dev server, performs a bounded startup smoke check
    to verify it boots without crashing rather than hanging indefinitely.
    """
    _validate_command(command)
    root = resolve_workspace_path(workspace_path)
    cmd = command.strip()

    env = os.environ.copy()
    env.setdefault("CI", "true")
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("BROWSER", "none")

    if re.search(r"\b(?:mvnw|mvn|gradlew|gradle)\b", cmd, re.IGNORECASE):
        java_home = _discover_java_home()
        if java_home:
            env.setdefault("JAVA_HOME", java_home)
            jdk_bin = str(Path(java_home) / "bin")
            if jdk_bin not in env.get("PATH", ""):
                env["PATH"] = f"{jdk_bin}{os.pathsep}{env.get('PATH', '')}"

    is_server_cmd = bool(_LONG_RUNNING_SERVER_RE.search(cmd))
    effective_timeout = server_smoke_seconds if is_server_cmd else timeout_seconds

    start = time.monotonic()
    timed_out = False
    stdout = ""
    stderr = ""
    exit_code = 0

    proc = subprocess.Popen(
        cmd,
        shell=True,
        cwd=str(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )

    try:
        stdout, stderr = proc.communicate(timeout=effective_timeout)
        exit_code = proc.returncode or 0
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            stdout, stderr = proc.communicate(timeout=3)
        except Exception:
            stdout, stderr = stdout or "", stderr or ""
        if is_server_cmd:
            # Foreground server stayed up cleanly for the smoke window without crashing
            combined_probe = f"{stdout}\n{stderr}"
            has_fatal = bool(re.search(r"Traceback|SyntaxError|Error:|FATAL|EADDRINUSE", combined_probe))
            exit_code = 1 if has_fatal else 0
            timed_out = has_fatal
            if not has_fatal:
                stdout = (stdout or "") + f"\n[Copilot smoke check] Process stayed healthy for {server_smoke_seconds}s."
        else:
            timed_out = True
            exit_code = -1

    duration = round(time.monotonic() - start, 2)
    stdout_tail = _tail_text(stdout or "")
    stderr_tail = _tail_text(stderr or "")
    combined = "\n".join(part for part in [stdout_tail.strip(), stderr_tail.strip()] if part).strip()

    passed = (exit_code == 0) and (not timed_out)
    error_category = ""
    if not passed:
        err_info = detect_error_type(combined or f"Exit code {exit_code}")
        error_category = err_info.get("primary_category", "general")

    return CommandExecutionResult(
        command=cmd,
        working_dir=str(root),
        exit_code=exit_code,
        passed=passed,
        stdout=stdout_tail,
        stderr=stderr_tail,
        combined_output=combined,
        duration_seconds=duration,
        timed_out=timed_out,
        error_category=error_category,
    )


def run_verification_suite(
    workspace_path: str,
    run_command: Optional[str] = None,
    test_command: Optional[str] = None,
    detected_runtime: Optional[Dict[str, Any]] = None,
    error_text: str = "",
    modified_files: Optional[List[str]] = None,
    initial_error: str = "",
) -> List[CommandExecutionResult]:
    """
    Runs build/run and test commands scoped to every module affected by the error or
    modified files. Installs missing node_modules on fresh Node/Vite modules and compiles
    modified Python files before running tests.
    """
    rt = detected_runtime or {}
    selected_modules = select_relevant_commands_list(
        rt,
        error_text=error_text or initial_error,
        modified_files=modified_files,
        run_command=run_command,
        test_command=test_command,
    )

    commands: List[str] = []
    seen_cmds = set()

    def _enqueue(cmd: Optional[str]) -> None:
        c = (cmd or "").strip()
        if c and c not in seen_cmds:
            seen_cmds.add(c)
            commands.append(c)

    # Always compile-check modified Python source files directly if a Python module didn't
    # already target them in run_command.
    mod_py_files = [
        f for f in (modified_files or [])
        if str(f).lower().endswith(".py") and (Path(workspace_path) / f).is_file()
    ]

    for selected in selected_modules:
        if selected.get("needs_install") and selected.get("install_command"):
            _enqueue(selected["install_command"])
        if selected.get("module_kind") == "python" and mod_py_files and not (run_command or "").strip():
            # Ensure modified file syntax is checked directly even if entry file differs
            py_base_cmd = selected.get("run_command") or ""
            py_bin = py_base_cmd.split(" -m ")[0] if " -m " in py_base_cmd else "python"
            quoted_files = " ".join(f'"{f}"' for f in mod_py_files[:4])
            _enqueue(f"{py_bin} -m py_compile {quoted_files}")
        _enqueue(selected.get("run_command"))

        # For pure Java/Spring compile errors (when user didn't supply a custom test_command),
        # `mvnw test-compile` compiles all main + test classes cleanly without requiring a local DB.
        skip_heavy_integration_tests = False
        if not (test_command or "").strip() and selected.get("module_kind") == "java" and selected.get("run_command"):
            err_info = detect_error_type(initial_error or error_text)
            mentions_tests = bool(
                re.search(r"\b(?:junit|assertj|tests?\s+run:|failures?:|test\w*\(\))\b", initial_error or "", re.IGNORECASE)
            )
            if err_info.get("is_compile_error") and not mentions_tests:
                skip_heavy_integration_tests = True

        if not skip_heavy_integration_tests and selected.get("test_command"):
            _enqueue(selected["test_command"])

    results: List[CommandExecutionResult] = []
    for cmd in commands:
        timeout = 180 if ("mvnw" in cmd or "mvn " in cmd or "gradle" in cmd or "install" in cmd) else 90
        res = run_workspace_command(workspace_path, cmd, timeout_seconds=timeout)
        results.append(res)
        if not res.passed:
            break
    return results
