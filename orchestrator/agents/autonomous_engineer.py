"""Autonomous AI Software Engineer agent implementing investigate -> edit -> run/test -> repair -> explain."""

from __future__ import annotations

import difflib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from agents.github_sync import (
    get_git_status,
    prepare_local_workspace,
    prepare_local_workspace_with_source,
    sync_changes_to_github,
)
from agents.log_parser import detect_error_type, extract_error_locations, extract_file_paths
from agents.runner_tools import is_toolchain_missing_output, run_verification_suite
from agents.workspace_tools import (
    _compute_change_snippets,
    apply_file_edit,
    detect_project_runtime,
    infer_workspace_from_error,
    is_managed_clone_path,
    list_workspace_files,
    open_changes_in_vscode,
    read_workspace_file,
    resolve_safe_file,
    resolve_workspace_path,
    search_workspace_code,
    select_relevant_commands,
)
from llm_client import ask_groq_messages, ask_groq_tools, parse_json_response
from schemas import (
    AgentExecutionStatus,
    AgentIterationLog,
    AgentStepPhase,
    AutonomousFixRequest,
    AutonomousFixResponse,
    CommandExecutionResult,
    FileModificationExplanation,
    GitSyncRequest,
)

EventCallback = Optional[Callable[[Dict[str, Any]], None]]

_INVESTIGATION_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files inside the local workspace directory.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read source code from a file in the workspace with line numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Relative path inside the workspace"},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)"},
                    "end_line": {"type": "integer", "description": "Optional 1-based end line"},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "Search workspace source files for a symbol, function name, import, or string.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Text or regex to search for"},
                    "use_regex": {"type": "boolean", "description": "Whether query is regex"},
                },
                "required": ["query"],
            },
        },
    },
]


def _emit(callback: EventCallback, event_type: str, **payload: Any) -> None:
    if callback is None:
        return
    callback({"type": event_type, **payload})


def _execute_investigation_tool(workspace_path: str, name: str, args: Dict[str, Any]) -> str:
    try:
        if name == "list_files":
            files = list_workspace_files(workspace_path, max_files=200)
            return json.dumps({"files": files})
        if name == "read_file":
            data = read_workspace_file(
                workspace_path,
                file_path=str(args.get("file_path", "")),
                start_line=int(args.get("start_line") or 1),
                end_line=int(args["end_line"]) if args.get("end_line") else None,
                max_chars=12_000,
            )
            return json.dumps({
                "file_path": data["file_path"],
                "total_lines": data["total_lines"],
                "content": data["content"],
            })
        if name == "search_code":
            matches = search_workspace_code(
                workspace_path,
                query=str(args.get("query", "")),
                use_regex=bool(args.get("use_regex", False)),
                max_results=20,
            )
            return json.dumps({"matches": matches})
        return json.dumps({"error": f"Unknown tool: {name}"})
    except Exception as exc:
        return json.dumps({"error": str(exc)})


def _extract_search_symbols(error_text: str) -> List[str]:
    """Extracts class, function, symbol, and identifier names from errors or tracebacks."""
    symbols: List[str] = []
    seen = set()

    patterns = [
        re.compile(r"['\"]([A-Za-z_][A-Za-z0-9_.-]{2,})['\"]"),
        re.compile(r"\bsymbol:\s*(?:class|method|variable|location)\s+([A-Za-z_][A-Za-z0-9_]{2,})"),
        re.compile(r"\b([A-Z][a-zA-Z0-9_]{2,})\b"),
        re.compile(r"\b([a-z_][a-z0-9_]{3,})\s*\("),
    ]
    ignore_words = {
        "Error", "Exception", "Traceback", "TypeError", "ValueError", "SyntaxError",
        "NullPointerException", "RuntimeError", "NameError", "ImportError",
        "ModuleNotFoundError", "AssertionError", "AssertionFailedError",
        "Line", "File", "True", "False", "None", "String", "Object", "Integer",
        "Boolean", "Missing", "Failed", "Warning", "Build", "Compilation",
        "Cannot", "Could", "Request", "Output", "Round", "Live", "Test",
    }
    for pat in patterns:
        for m in pat.finditer(error_text):
            sym = m.group(1).strip()
            if sym in ignore_words or len(sym) < 3 or sym in seen:
                continue
            seen.add(sym)
            symbols.append(sym)
            if len(symbols) >= 8:
                return symbols
    return symbols


def _window_file_content(content: str, target_line: Optional[int] = None, max_chars: int = 3800) -> str:
    """
    Trims long numbered file content while preserving imports/declarations at the top
    and a focused window around `target_line` so edits always see exact imports + context.
    """
    if len(content) <= max_chars:
        return content
    lines = content.splitlines()
    if target_line and 1 <= target_line <= len(lines):
        for hdr_cap, radius in ((18, 38), (12, 22), (6, 12)):
            header_end = min(len(lines), hdr_cap)
            start = max(0, target_line - radius)
            end = min(len(lines), target_line + radius)
            if start <= header_end + 3:
                sliced = "\n".join(lines[:end])
            else:
                header_part = "\n".join(lines[:header_end])
                body_part = "\n".join(lines[start:end])
                sliced = f"{header_part}\n... [lines {header_end + 1}-{start} omitted] ...\n{body_part}"
            if len(sliced) <= max_chars:
                return sliced
    return content[:max_chars] + "\n... [truncated]"


_CROSS_FILE_SYMBOL_RE = re.compile(
    r"cannot find symbol|cannot import name|ImportError|NoSuchMethod|is not a function|"
    r"missing \d+ required positional argument|got an unexpected keyword argument|"
    r"Property ['\"][^'\"]+['\"] does not exist|does not contain a definition",
    re.IGNORECASE,
)


def investigate_workspace(
    workspace_path: str,
    error_text: str,
    detected_runtime: Dict[str, Any],
    event_callback: EventCallback = None,
) -> Dict[str, Any]:
    """
    Investigates the pasted error against the local workspace by parsing tracebacks,
    searching referenced symbols/classes, reading implicated files, and running
    bounded tool-calling exploration only when no implicated source file was found yet.
    """
    root = resolve_workspace_path(workspace_path)
    all_files = list_workspace_files(workspace_path, max_files=600)
    error_info = detect_error_type(error_text)
    implicated_paths = extract_file_paths(error_text, max_files=5)
    error_locations = extract_error_locations(error_text, max_locations=8)
    line_map = {loc["file_path"]: loc.get("line") for loc in error_locations if loc.get("file_path")}

    loaded_files: Dict[str, str] = {}
    files_inspected: List[str] = []
    source_loaded = False

    def _load_candidate(rel_or_abs: str, is_source: bool = True, explicit_line: Optional[int] = None) -> None:
        nonlocal source_loaded
        if len(loaded_files) >= 6:
            return
        try:
            resolved = resolve_safe_file(root, rel_or_abs)
            if not resolved.exists() or not resolved.is_file():
                return
            rel = resolved.relative_to(root).as_posix()
            if rel in loaded_files:
                return
            data = read_workspace_file(workspace_path, rel, max_chars=8_500)
            target_line = explicit_line or line_map.get(rel_or_abs) or line_map.get(rel)
            loaded_files[rel] = _window_file_content(data["content"], target_line=target_line, max_chars=4_000)
            files_inspected.append(rel)
            if is_source:
                source_loaded = True
        except Exception:
            pass

    # Prefer Java package-qualified hints (e.g. com.linex.UserService -> com/linex/UserService.java)
    for loc in error_locations:
        fp = loc.get("file_path") or ""
        fn = loc.get("function") or ""
        if fp.endswith(".java") and "/" not in fp and "." in fn:
            pkg_parts = fn.split(".")[:-2]
            if pkg_parts:
                _load_candidate("/".join(pkg_parts) + "/" + fp, is_source=True, explicit_line=loc.get("line"))

    for path in implicated_paths:
        _load_candidate(path, is_source=True)

    # Search workspace for symbols/classes mentioned in the error (both when no file matched
    # yet AND when cross-file symbol/signature mismatches require seeing the defining module).
    needs_symbol_defs = (not source_loaded) or (bool(_CROSS_FILE_SYMBOL_RE.search(error_text)) and len(loaded_files) < 5)
    if needs_symbol_defs:
        for sym in _extract_search_symbols(error_text):
            if len(loaded_files) >= 5:
                break
            for match in search_workspace_code(workspace_path, sym, max_results=2):
                _load_candidate(match["file_path"], is_source=True, explicit_line=match.get("line_number"))

    # Also inspect locally modified / unpushed source files inside the local workspace
    if len(loaded_files) < 4:
        try:
            git_info = get_git_status(workspace_path)
            for changed_fp in git_info.get("changed_files", []):
                if len(loaded_files) >= 4:
                    break
                if re.search(
                    r"\.(?:py|java|js|jsx|ts|tsx|go|rs|rb|php|cs|cpp|c|json|yml|yaml|xml)$",
                    changed_fp,
                    re.IGNORECASE,
                ):
                    _load_candidate(changed_fp, is_source=True)
        except Exception:
            pass

    if not source_loaded:
        for entry in detected_runtime.get("entry_files", [])[:2]:
            _load_candidate(entry, is_source=True)

    # Load manifests only if no source file was found OR the error mentions dependency/build manifests
    needs_manifest = (not source_loaded) or bool(
        re.search(r"pom\.xml|package\.json|requirements\.txt|pyproject\.toml|go\.mod|cargo\.toml|dependency|module not found", error_text, re.IGNORECASE)
    )
    if needs_manifest:
        for manifest in detected_runtime.get("manifests", [])[:2]:
            _load_candidate(manifest, is_source=False)

    if not loaded_files:
        for fallback in all_files[:3]:
            _load_candidate(fallback, is_source=True)

    _emit(
        event_callback,
        "agent_phase",
        phase=AgentStepPhase.INVESTIGATE.value,
        iteration=1,
        message=f"Inspected {len(files_inspected)} local file(s): {', '.join(files_inspected[:3])}",
        files_inspected=files_inspected,
    )

    investigation_notes = ""
    # Only spend LLM tool-calling tokens if deterministic lookup did not already locate source files
    if not source_loaded:
        messages: List[Dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are an autonomous AI Software Engineer investigating a local codebase. "
                    "Use read_file or search_code to locate the file causing the error, using exact "
                    "relative paths (e.g. 'backend/...' or 'frontend/...'). Summarize the root cause concisely."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Workspace files (sample): {json.dumps(all_files[:40])}\n"
                    f"Language: {detected_runtime.get('language', 'unknown')}\n"
                    f"Loaded files:\n"
                    + "\n\n".join(f"=== {fp} ===\n{txt[:2000]}" for fp, txt in list(loaded_files.items())[:2])
                    + f"\n\nPasted Error:\n{error_text[:2000]}"
                ),
            },
        ]

        for _ in range(2):
            try:
                turn = ask_groq_tools(messages, tools=_INVESTIGATION_TOOLS, max_tokens=1024)
            except Exception:
                break

            tool_calls = turn.get("tool_calls") or []
            if not tool_calls:
                investigation_notes = turn.get("content", "")
                break

            messages.append({
                "role": "assistant",
                "content": turn.get("content") or "",
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["raw_arguments"]},
                    }
                    for tc in tool_calls
                ],
            })

            for tc in tool_calls:
                tool_out = _execute_investigation_tool(workspace_path, tc["name"], tc["arguments"])
                if tc["name"] == "read_file":
                    try:
                        parsed = json.loads(tool_out)
                        fp = parsed.get("file_path")
                        if fp and "content" in parsed:
                            loaded_files[fp] = parsed["content"][:4000]
                            if fp not in files_inspected:
                                files_inspected.append(fp)
                    except Exception:
                        pass
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": tool_out[:3000],
                })

    return {
        "all_files": all_files,
        "error_info": error_info,
        "error_locations": error_locations,
        "loaded_files": loaded_files,
        "files_inspected": files_inspected,
        "investigation_notes": investigation_notes,
    }


def _focus_error_excerpt(text: str, limit: int = 2000) -> str:
    """
    Extracts the most diagnostic failure lines (keeping trailing compiler/test errors
    instead of chopping after noisy build startup headers).
    """
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw

    lines = raw.splitlines()
    sig_re = re.compile(
        r"\[ERROR\]|ERROR|FAIL|Traceback|Exception|Error:|Assertion|cannot find|missing return|UNRESOLVED|TS\d+|error\[E",
        re.IGNORECASE,
    )
    selected_idx = set()
    for idx, line in enumerate(lines):
        if sig_re.search(line):
            for near in range(max(0, idx - 1), min(len(lines), idx + 3)):
                selected_idx.add(near)

    if selected_idx:
        excerpt = "\n".join(lines[i] for i in sorted(selected_idx))
        if len(excerpt) <= limit:
            return excerpt
        return "... [earlier error lines trimmed]\n" + excerpt[-(limit - 40):]

    return "... [earlier output truncated]\n" + raw[-(limit - 35):]


def _reload_files_context(
    workspace_path: str,
    file_paths: List[str],
    line_map: Optional[Dict[str, Optional[int]]] = None,
) -> Dict[str, str]:
    context: Dict[str, str] = {}
    lmap = line_map or {}
    for fp in file_paths[:6]:
        try:
            data = read_workspace_file(workspace_path, fp, max_chars=8_500)
            rel = data["file_path"]
            t_line = lmap.get(fp) or lmap.get(rel)
            context[rel] = _window_file_content(data["content"], target_line=t_line, max_chars=3_800)
        except Exception:
            continue
    return context


def _select_compact_file_list(all_files: List[str], loaded_files: Dict[str, str], limit: int = 25) -> List[str]:
    """Keeps the workspace file list compact (~300 tokens) while always including loaded/implicated files."""
    selected: List[str] = []
    seen = set()
    for fp in loaded_files:
        if fp not in seen:
            seen.add(fp)
            selected.append(fp)
    # Prioritize sibling files from the same top-level folder as loaded files
    prefixes = tuple({fp.split("/")[0] + "/" for fp in loaded_files if "/" in fp})
    for fp in all_files:
        if len(selected) >= limit:
            break
        if fp not in seen and (not prefixes or fp.startswith(prefixes)):
            seen.add(fp)
            selected.append(fp)
    for fp in all_files:
        if len(selected) >= limit:
            break
        if fp not in seen:
            seen.add(fp)
            selected.append(fp)
    return selected


def _generate_fix_plan(
    workspace_path: str,
    iteration: int,
    initial_error: str,
    current_error: str,
    detected_runtime: Dict[str, Any],
    investigation: Dict[str, Any],
    previous_runs: List[CommandExecutionResult],
) -> Dict[str, Any]:
    """Asks the LLM for exact code edits and student-friendly explanations within compact token limits."""
    loaded_files = dict(investigation.get("loaded_files", {}))
    current_locs = extract_error_locations(current_error, max_locations=8)
    line_map = {loc["file_path"]: loc.get("line") for loc in current_locs if loc.get("file_path")}

    if iteration > 1 and loaded_files:
        refreshed = _reload_files_context(workspace_path, list(loaded_files.keys()), line_map=line_map)
        loaded_files.update(refreshed)

    priority_paths: List[str] = []
    root = resolve_workspace_path(workspace_path)
    for extra_fp in extract_file_paths(current_error, max_files=4):
        try:
            resolved = resolve_safe_file(root, extra_fp)
            if not resolved.exists() or not resolved.is_file():
                continue
            rel = resolved.relative_to(root).as_posix()
            if rel not in loaded_files or iteration > 1:
                data = read_workspace_file(workspace_path, rel, max_chars=8_500)
                t_line = line_map.get(extra_fp) or line_map.get(rel)
                loaded_files[rel] = _window_file_content(data["content"], target_line=t_line, max_chars=3_800)
            if rel not in priority_paths:
                priority_paths.append(rel)
        except Exception:
            pass

    if iteration > 1 and _CROSS_FILE_SYMBOL_RE.search(current_error):
        for sym in _extract_search_symbols(current_error)[:4]:
            for match in search_workspace_code(workspace_path, sym, max_results=2):
                fp = match["file_path"]
                if fp not in loaded_files:
                    try:
                        data = read_workspace_file(workspace_path, fp, max_chars=8_500)
                        loaded_files[fp] = _window_file_content(
                            data["content"], target_line=match.get("line_number"), max_chars=3_500
                        )
                    except Exception:
                        continue
                if fp in loaded_files and fp not in priority_paths:
                    priority_paths.append(fp)
                if len(priority_paths) >= 4:
                    break

    for fp in loaded_files:
        if fp not in priority_paths:
            priority_paths.append(fp)

    # Cap total source context (~5,000 chars) and keep up to 4 prioritized files so TPM stays well under 8,000
    selected_blocks: List[str] = []
    chosen_file_contents: List[tuple[str, str]] = []
    budget = 5_000
    for fp in priority_paths[:4]:
        if budget <= 400:
            break
        content = loaded_files.get(fp, "")
        chunk = content[:budget]
        selected_blocks.append(f"=== FILE: {fp} ===\n{chunk}")
        chosen_file_contents.append((fp, chunk))
        budget -= len(chunk)
    files_block = "\n\n".join(selected_blocks)

    prev_runs_block = ""
    if previous_runs:
        last_run = previous_runs[-1]
        prev_runs_block = (
            f"Last command `{last_run.command}` -> exit_code={last_run.exit_code}, passed={last_run.passed}\n"
            f"Output:\n{_focus_error_excerpt(last_run.combined_output, limit=1200)}"
        )

    compact_files = _select_compact_file_list(investigation.get("all_files", []), loaded_files, limit=25)
    focused_current = _focus_error_excerpt(current_error, limit=2000)
    error_section = (
        f"Error to Resolve:\n{focused_current}"
        if iteration == 1 or current_error.strip() == initial_error.strip()
        else f"Initial Error:\n{_focus_error_excerpt(initial_error, limit=800)}\n\nCurrent Error (Round {iteration}):\n{focused_current}"
    )
    notes_line = (
        f"Notes: {investigation.get('investigation_notes', '')[:500]}\n"
        if investigation.get("investigation_notes")
        else ""
    )

    def _build_prompt(files_txt: str, err_txt: str, runs_txt: str) -> str:
        return f"""
You are an Autonomous AI Software Engineer and Computer Science Mentor.
1. Fix the bug(s) in the local workspace files with minimal, clean, accurate edits.
2. Explain every modification clearly for students:
   - `change_summary`: short, exact 1-2 sentence summary of WHAT changed.
   - `why_it_works_simple`: clear, human-understandable explanation of WHY the fix works.
   - `concept_takeaway`: 1 concise sentence teaching the underlying concept.

Iteration: {iteration} | Language: {detected_runtime.get("language", "unknown")}
Workspace Files: {json.dumps(compact_files)}
{notes_line}
Source Files (line numbers are shown as `12 | ` — omit them in old_snippet/new_snippet):
{files_txt}

{err_txt}

{runs_txt}

Rules:
- ALWAYS use the exact relative file path from `Workspace Files` / `=== FILE: ... ===` (keep prefixes like `backend/` or `frontend/`).
- If an error requires updating multiple files (for example caller and helper, or multiple broken lines), include ALL needed file changes in `edits`.
- If a file needed to fix the bug is not shown in `Source Files` yet, list it in `requested_files` and keep `edits` empty so we fetch it next.
- ONLY edit files directly related to the error. Never modify unrelated files like `package.json`.
- Keep code clean without injecting long explanatory comments into the file itself.
- Prefer `old_snippet` + `new_snippet` matching exact lines (without line-number prefixes) plus 2 unchanged context lines.
- Leave `suggested_run_command` and `suggested_test_command` as null unless none could be detected.

Respond ONLY with valid JSON:
{{
  "root_cause_simple": "Clear explanation of what went wrong and why.",
  "overall_summary": "Short 1-2 sentence summary of repairs applied.",
  "suggested_run_command": null,
  "suggested_test_command": null,
  "requested_files": [],
  "edits": [
    {{
      "file_path": "exact/relative/path.ext",
      "old_snippet": "exact lines to replace (omit if using new_content)",
      "new_snippet": "replacement lines (omit if using new_content)",
      "new_content": null,
      "change_summary": "Short exact description of what changed.",
      "why_it_works_simple": "Simple explanation of why this correction works.",
      "concept_takeaway": "Key programming takeaway."
    }}
  ]
}}
"""

    prompt = _build_prompt(files_block, error_section, prev_runs_block)
    system_msg = {
        "role": "system",
        "content": "You output strictly valid JSON with minimal code patches and clear student-friendly explanations.",
    }
    try:
        raw = ask_groq_messages(
            [system_msg, {"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=2048,
            reasoning_effort="low",
        )
        return parse_json_response(raw)
    except Exception as exc:
        err_msg = str(exc)
        should_retry_compact = (
            isinstance(exc, json.JSONDecodeError)
            or "413" in err_msg
            or "429" in err_msg
            or "rate_limit" in err_msg.lower()
            or "too large" in err_msg.lower()
            or "json" in err_msg.lower()
        )
        if should_retry_compact:
            slim_blocks: List[str] = []
            slim_budget = 2_200
            for fp, chunk in chosen_file_contents[:2]:
                if slim_budget <= 250:
                    break
                take = chunk[:slim_budget]
                slim_blocks.append(f"=== FILE: {fp} ===\n{take}")
                slim_budget -= len(take)
            slim_files = "\n\n".join(slim_blocks)
            slim_prompt = _build_prompt(
                slim_files,
                f"Error:\n{_focus_error_excerpt(current_error, limit=1000)}",
                "",
            )
            raw = ask_groq_messages(
                [system_msg, {"role": "user", "content": slim_prompt}],
                json_mode=True,
                max_tokens=1200,
                reasoning_effort="low",
            )
            return parse_json_response(raw)
        raise


def _merge_modification(
    existing: Optional[FileModificationExplanation],
    edit_result: Dict[str, Any],
    meta: Dict[str, Any],
) -> FileModificationExplanation:
    """
    Combines cumulative edits to the same file across repair iterations so the student
    always sees Original (before run) -> Final Verified Code, with a clean unified diff.
    """
    rel_path = edit_result["file_path"]
    if existing is None:
        return FileModificationExplanation(
            file_path=rel_path,
            change_summary=meta.get("change_summary") or f"Updated {rel_path}",
            why_it_works_simple=meta.get("why_it_works_simple") or "Corrected the failing logic identified in the error output.",
            concept_takeaway=meta.get("concept_takeaway") or "",
            lines_changed=edit_result["lines_changed"],
            before_snippet=edit_result["before_snippet"],
            after_snippet=edit_result["after_snippet"],
            unified_diff=edit_result["unified_diff"],
            before_content=edit_result["before_content"],
            after_content=edit_result["after_content"],
            applied=edit_result["applied"],
        )

    orig_before = existing.before_content
    orig_str = orig_before or ""
    final_after = edit_result["after_content"]
    unified_diff = "\n".join(
        difflib.unified_diff(
            orig_str.splitlines(),
            final_after.splitlines(),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            lineterm="",
        )
    )
    lines_changed, before_snip, after_snip = _compute_change_snippets(orig_str, final_after)
    return FileModificationExplanation(
        file_path=rel_path,
        change_summary=meta.get("change_summary") or existing.change_summary,
        why_it_works_simple=meta.get("why_it_works_simple") or existing.why_it_works_simple,
        concept_takeaway=meta.get("concept_takeaway") or existing.concept_takeaway,
        lines_changed=lines_changed,
        before_snippet=before_snip,
        after_snippet=after_snip,
        unified_diff=unified_diff,
        before_content=orig_before,
        after_content=final_after,
        applied=edit_result["applied"],
    )


def run_autonomous_engineer(
    request: AutonomousFixRequest,
    event_callback: EventCallback = None,
) -> AutonomousFixResponse:
    """
    Executes the full autonomous engineering loop:
    1. Understand & investigate error in local workspace
    2. Modify actual source files on disk (visible immediately in VS Code)
    3. Run application and tests
    4. Detect any further errors and repair iteratively (up to max_iterations)
    5. Explain every modification clearly for student learning
    """
    run_id = str(uuid.uuid4())[:8]
    workspace_path, workspace_source = prepare_local_workspace_with_source(
        repo_name=request.repo_name,
        workspace_path=request.workspace_path,
        github_token=request.github_token,
    )
    inferred_root = infer_workspace_from_error(request.error_text)
    if inferred_root:
        inferred_resolved = Path(inferred_root).resolve()
        current_resolved = Path(workspace_path).resolve()
        if inferred_resolved != current_resolved and (
            is_managed_clone_path(current_resolved)
            or not (request.workspace_path and request.workspace_path.strip())
        ):
            workspace_path = str(inferred_resolved)
            workspace_source = "local_folder"

    detected_runtime = detect_project_runtime(workspace_path)

    _emit(
        event_callback,
        "start",
        run_id=run_id,
        workspace_path=workspace_path,
        workspace_source=workspace_source,
        repo_name=request.repo_name,
        detected_runtime=detected_runtime,
        message="Autonomous AI Software Engineer started.",
    )

    iteration_logs: List[AgentIterationLog] = []
    modifications_by_file: Dict[str, FileModificationExplanation] = {}
    all_command_runs: List[CommandExecutionResult] = []

    investigation = investigate_workspace(
        workspace_path=workspace_path,
        error_text=request.error_text,
        detected_runtime=detected_runtime,
        event_callback=event_callback,
    )
    iteration_logs.append(
        AgentIterationLog(
            iteration=1,
            phase=AgentStepPhase.INVESTIGATE,
            status=AgentExecutionStatus.COMPLETED,
            message=f"Inspected {len(investigation['files_inspected'])} workspace file(s).",
            files_inspected=investigation["files_inspected"],
        )
    )

    current_error = request.error_text
    verified = False
    root_cause_simple = ""
    overall_summary = ""
    iterations_used = 0
    remaining_errors = ""
    extra_files_fetched = False
    vscode_opened = False
    vscode_message = ""
    vscode_opened_files = set()

    effective_run_cmd = (request.run_command or "").strip() or None
    effective_test_cmd = (request.test_command or "").strip() or None

    # If the user gave a broad description without a file path or stack trace, run the local
    # build/test once first so the agent captures the real compiler/test failure automatically.
    has_explicit_source_hint = bool(
        investigation["error_locations"]
        or re.search(r"\.(?:py|java|js|jsx|ts|tsx|go|rs|rb|php|cs|cpp|c)\b", request.error_text, re.IGNORECASE)
    )
    if not has_explicit_source_hint and len(request.error_text.splitlines()) <= 3:
        _emit(
            event_callback,
            "agent_phase",
            phase=AgentStepPhase.INVESTIGATE.value,
            iteration=1,
            message="Running project build/tests to capture the exact compiler or runtime error...",
        )
        pre_runs = run_verification_suite(
            workspace_path=workspace_path,
            run_command=effective_run_cmd,
            test_command=effective_test_cmd,
            detected_runtime=detected_runtime,
            error_text=request.error_text,
            initial_error=request.error_text,
        )
        if pre_runs:
            all_command_runs.extend(pre_runs)
            failed_pre = next((r for r in pre_runs if not r.passed), None)
            if failed_pre and not is_toolchain_missing_output(failed_pre.combined_output):
                current_error = (
                    f"User Request:\n{request.error_text}\n\n"
                    f"Live Build/Test Output ({failed_pre.command}):\n{failed_pre.combined_output}"
                )
                pre_locs = extract_error_locations(failed_pre.combined_output, max_locations=8)
                pre_lmap = {loc["file_path"]: loc.get("line") for loc in pre_locs if loc.get("file_path")}
                front_loaded: Dict[str, str] = {}
                for extra_fp in extract_file_paths(failed_pre.combined_output, max_files=4):
                    try:
                        data = read_workspace_file(workspace_path, extra_fp, max_chars=8_500)
                        rel = data["file_path"]
                        t_line = pre_lmap.get(extra_fp) or pre_lmap.get(rel)
                        front_loaded[rel] = _window_file_content(data["content"], target_line=t_line, max_chars=4_000)
                        if rel not in investigation["files_inspected"]:
                            investigation["files_inspected"].append(rel)
                    except Exception:
                        pass
                if front_loaded:
                    investigation["loaded_files"] = {**front_loaded, **investigation["loaded_files"]}

    for iteration in range(1, request.max_iterations + 1):
        iterations_used = iteration
        extra_files_fetched = False
        phase = AgentStepPhase.EDIT if iteration == 1 else AgentStepPhase.REPAIR

        _emit(
            event_callback,
            "agent_phase",
            phase=phase.value,
            iteration=iteration,
            message=(
                "Planning and applying initial code fix..."
                if iteration == 1
                else f"Repair round {iteration}: diagnosing remaining error and updating code..."
            ),
        )

        try:
            plan = _generate_fix_plan(
                workspace_path=workspace_path,
                iteration=iteration,
                initial_error=request.error_text,
                current_error=current_error,
                detected_runtime=detected_runtime,
                investigation=investigation,
                previous_runs=all_command_runs,
            )
            # If the agent requested additional files before editing, load them first in priority order and re-plan
            requested_files = plan.get("requested_files") or []
            if not (plan.get("edits") or []) and requested_files and not extra_files_fetched:
                extra_files_fetched = True
                req_loaded: Dict[str, str] = {}
                for req_fp in requested_files[:3]:
                    try:
                        data = read_workspace_file(workspace_path, str(req_fp), max_chars=8_500)
                        rel = data["file_path"]
                        req_loaded[rel] = _window_file_content(data["content"], max_chars=4_000)
                        if rel not in investigation["files_inspected"]:
                            investigation["files_inspected"].append(rel)
                    except Exception:
                        pass
                if req_loaded:
                    investigation["loaded_files"] = {**req_loaded, **investigation["loaded_files"]}
                    plan = _generate_fix_plan(
                        workspace_path=workspace_path,
                        iteration=iteration,
                        initial_error=request.error_text,
                        current_error=current_error,
                        detected_runtime=detected_runtime,
                        investigation=investigation,
                        previous_runs=all_command_runs,
                    )
        except Exception as exc:
            remaining_errors = f"Failed to generate fix plan: {exc}"
            iteration_logs.append(
                AgentIterationLog(
                    iteration=iteration,
                    phase=phase,
                    status=AgentExecutionStatus.FAILED,
                    message=remaining_errors,
                )
            )
            break

        if plan.get("root_cause_simple"):
            root_cause_simple = plan["root_cause_simple"]
        if plan.get("overall_summary"):
            overall_summary = plan["overall_summary"]
        detected_sel = select_relevant_commands(
            detected_runtime,
            error_text=current_error,
            modified_files=[str(e.get("file_path") or "") for e in (plan.get("edits") or [])],
        )
        if not effective_run_cmd and not detected_sel.get("run_command") and plan.get("suggested_run_command"):
            effective_run_cmd = str(plan["suggested_run_command"]).strip() or None
        if not effective_test_cmd and not detected_sel.get("test_command") and plan.get("suggested_test_command"):
            effective_test_cmd = str(plan["suggested_test_command"]).strip() or None

        edits = plan.get("edits") or []
        files_modified_this_round: List[str] = []
        edit_errors: List[str] = []

        for edit_item in edits:
            fp = str(edit_item.get("file_path") or "").strip()
            if not fp:
                continue
            try:
                edit_res = apply_file_edit(
                    workspace_path=workspace_path,
                    file_path=fp,
                    new_content=edit_item.get("new_content"),
                    old_snippet=edit_item.get("old_snippet"),
                    new_snippet=edit_item.get("new_snippet"),
                    write_to_disk=request.auto_apply,
                )
                merged = _merge_modification(
                    modifications_by_file.get(edit_res["file_path"]),
                    edit_res,
                    edit_item,
                )
                modifications_by_file[edit_res["file_path"]] = merged
                files_modified_this_round.append(edit_res["file_path"])

                _emit(
                    event_callback,
                    "file_modified",
                    iteration=iteration,
                    modification=merged.model_dump(),
                )
            except Exception as exc:
                edit_errors.append(f"{fp}: {exc}")

        # Open newly modified files in VS Code immediately so changes appear live as the agent works
        if request.open_in_vscode and request.auto_apply and files_modified_this_round:
            new_to_open = [
                modifications_by_file[fp]
                for fp in files_modified_this_round
                if fp not in vscode_opened_files
            ]
            if new_to_open:
                vs_res = open_changes_in_vscode(workspace_path, new_to_open, run_id=run_id)
                vscode_opened = vscode_opened or bool(vs_res.get("opened"))
                if vs_res.get("message"):
                    vscode_message = vs_res["message"]
                for fp in vs_res.get("diffs_opened", []):
                    vscode_opened_files.add(fp)
                _emit(
                    event_callback,
                    "vscode_opened",
                    opened=vscode_opened,
                    message=vscode_message,
                    diffs_opened=list(vscode_opened_files),
                )

        iteration_logs.append(
            AgentIterationLog(
                iteration=iteration,
                phase=phase,
                status=AgentExecutionStatus.COMPLETED if files_modified_this_round else AgentExecutionStatus.FAILED,
                message=(
                    f"Modified {len(files_modified_this_round)} file(s): {', '.join(files_modified_this_round)}"
                    if files_modified_this_round
                    else f"No edits applied ({'; '.join(edit_errors) or 'empty patch'})"
                ),
                files_modified=files_modified_this_round,
            )
        )

        if edit_errors and not files_modified_this_round:
            remaining_errors = "Edit patch failed to apply to workspace files:\n" + "\n".join(edit_errors)
            current_error = f"Previous edit patch failed to apply cleanly:\n" + "\n".join(edit_errors) + f"\n\nOriginal error:\n{current_error}"
            continue

        # Step 4: Run application & tests
        _emit(
            event_callback,
            "agent_phase",
            phase=AgentStepPhase.RUN_AND_TEST.value,
            iteration=iteration,
            message="Running application and tests to verify the changes...",
        )

        run_results = run_verification_suite(
            workspace_path=workspace_path,
            run_command=effective_run_cmd,
            test_command=effective_test_cmd,
            detected_runtime=detected_runtime,
            error_text=current_error,
            modified_files=list(modifications_by_file.keys()),
            initial_error=request.error_text,
        )

        if not run_results:
            remaining_errors = (
                "No runnable build or test command was provided or auto-detected for this workspace. "
                "Specify a Run or Test command to verify automatically."
            )
            iteration_logs.append(
                AgentIterationLog(
                    iteration=iteration,
                    phase=AgentStepPhase.RUN_AND_TEST,
                    status=AgentExecutionStatus.INSUFFICIENT_DATA,
                    message=remaining_errors,
                )
            )
            break

        all_command_runs.extend(run_results)
        for cmd_res in run_results:
            _emit(
                event_callback,
                "command_result",
                iteration=iteration,
                command_result=cmd_res.model_dump(),
            )
            iteration_logs.append(
                AgentIterationLog(
                    iteration=iteration,
                    phase=AgentStepPhase.RUN_AND_TEST,
                    status=AgentExecutionStatus.COMPLETED if cmd_res.passed else AgentExecutionStatus.FAILED,
                    message=f"`{cmd_res.command}` {'passed' if cmd_res.passed else 'failed'} (exit code {cmd_res.exit_code}).",
                    command_result=cmd_res,
                )
            )

        if all(r.passed for r in run_results):
            verified = True
            remaining_errors = ""
            break

        failed = next(r for r in run_results if not r.passed)
        fail_out = failed.combined_output or f"Command `{failed.command}` exited with code {failed.exit_code}."
        if edit_errors:
            current_error = (
                "Some edits failed to apply cleanly:\n"
                + "\n".join(edit_errors)
                + f"\n\nVerification Output ({failed.command}):\n{fail_out}"
            )
        else:
            current_error = fail_out
        remaining_errors = current_error

        # Stop immediately if failure is due to missing local CLI/SDK rather than broken source code
        if is_toolchain_missing_output(current_error):
            remaining_errors = (
                f"Code edit was applied in VS Code, but local build verification could not execute `{failed.command}` "
                f"because the required SDK/CLI is missing from PATH:\n{current_error[:1000]}"
            )
            break

        if iteration < request.max_iterations:
            _emit(
                event_callback,
                "repair_needed",
                iteration=iteration,
                failed_command=failed.command,
                error_output=current_error[:2000],
                message=f"Detected failure in `{failed.command}`; launching repair round {iteration + 1}.",
            )

    modifications = list(modifications_by_file.values())

    _emit(
        event_callback,
        "agent_phase",
        phase=AgentStepPhase.EXPLAIN.value,
        iteration=iterations_used,
        message=f"Prepared student-friendly explanations for {len(modifications)} modified file(s).",
    )
    iteration_logs.append(
        AgentIterationLog(
            iteration=iterations_used,
            phase=AgentStepPhase.EXPLAIN,
            status=AgentExecutionStatus.COMPLETED,
            message=f"Generated explanations for {len(modifications)} modified file(s).",
            files_modified=[m.file_path for m in modifications],
        )
    )

    git_status = get_git_status(workspace_path)
    git_ready = bool(git_status.get("is_git_repo")) and verified and bool(modifications)
    git_sync_result: Optional[Dict[str, Any]] = None

    if request.auto_sync_github and git_ready:
        _emit(
            event_callback,
            "agent_phase",
            phase=AgentStepPhase.SYNC_GITHUB.value,
            iteration=iterations_used,
            message="Synchronising verified changes to GitHub...",
        )
        try:
            sync_res = sync_changes_to_github(
                GitSyncRequest(
                    workspace_path=workspace_path,
                    branch_name=request.github_branch,
                    github_token=request.github_token,
                    require_verified=True,
                    verified=verified,
                    commit_message=f"fix: {overall_summary[:65]}" if overall_summary else None,
                )
            )
            git_sync_result = sync_res.model_dump()
            iteration_logs.append(
                AgentIterationLog(
                    iteration=iterations_used,
                    phase=AgentStepPhase.SYNC_GITHUB,
                    status=AgentExecutionStatus.COMPLETED if sync_res.pushed else AgentExecutionStatus.INSUFFICIENT_DATA,
                    message=sync_res.message,
                    files_modified=sync_res.changed_files,
                )
            )
        except Exception as exc:
            git_sync_result = {"synced": False, "pushed": False, "message": str(exc)}
            iteration_logs.append(
                AgentIterationLog(
                    iteration=iterations_used,
                    phase=AgentStepPhase.SYNC_GITHUB,
                    status=AgentExecutionStatus.FAILED,
                    message=f"GitHub sync failed: {exc}",
                )
            )

    if request.open_in_vscode and request.auto_apply and modifications:
        unopened = [m for m in modifications if m.file_path not in vscode_opened_files]
        if unopened:
            vs_res = open_changes_in_vscode(workspace_path, unopened, run_id=run_id)
            vscode_opened = vscode_opened or bool(vs_res.get("opened"))
            if vs_res.get("message"):
                vscode_message = vs_res["message"]
            for fp in vs_res.get("diffs_opened", []):
                vscode_opened_files.add(fp)
            _emit(
                event_callback,
                "vscode_opened",
                opened=vscode_opened,
                message=vscode_message,
                diffs_opened=list(vscode_opened_files),
            )
        elif vscode_opened_files:
            vscode_message = f"Opened workspace in VS Code with live Before/After diff for: {', '.join(sorted(vscode_opened_files))}"

    response = AutonomousFixResponse(
        run_id=run_id,
        workspace_path=workspace_path,
        workspace_source=workspace_source,
        repo_name=request.repo_name,
        success=bool(modifications) and (verified or not remaining_errors),
        verified=verified,
        iterations_used=iterations_used,
        root_cause_simple=root_cause_simple or "Analyzed error output and inspected workspace files.",
        overall_summary=overall_summary or (
            "Changes applied and verified with passing application/test checks."
            if verified
            else "Changes applied; review verification output below."
        ),
        modifications=modifications,
        command_runs=all_command_runs,
        iteration_logs=iteration_logs,
        remaining_errors=remaining_errors,
        detected_runtime=detected_runtime,
        git_ready=git_ready,
        git_sync_result=git_sync_result,
        vscode_opened=vscode_opened,
        vscode_message=vscode_message,
    )

    _emit(event_callback, "completed", result=response.model_dump())
    return response
