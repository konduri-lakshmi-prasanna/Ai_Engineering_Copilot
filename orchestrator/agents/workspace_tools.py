"""Safe local workspace inspection, search, runtime detection, and code editing tools."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

_IGNORED_DIRS = {
    ".git",
    "node_modules",
    "venv",
    ".venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    ".next",
    "target",
    "coverage",
    ".vscode-test",
}

_BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".webp",
    ".pdf", ".zip", ".tar", ".gz", ".exe", ".dll", ".so", ".dylib",
    ".pyc", ".pyo", ".class", ".jar", ".woff", ".woff2", ".ttf", ".lock",
}

_SOURCE_EXTENSIONS = (
    ".py", ".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs",
    ".java", ".go", ".rs", ".rb", ".php", ".cs", ".c", ".cpp", ".h", ".hpp",
    ".json", ".yml", ".yaml", ".toml", ".md", ".txt", ".html", ".css",
)


def resolve_workspace_path(workspace_path: str) -> Path:
    """Validates and resolves the local project directory path."""
    if not workspace_path or not workspace_path.strip():
        raise ValueError("workspace_path must not be empty.")
    root = Path(workspace_path.strip()).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Workspace directory not found: '{workspace_path}'")
    return root


def _find_existing_by_suffix(workspace_root: Path, norm_path: str) -> Optional[Path]:
    """
    Matches a relative or foreign path (e.g. 'src/main/java/.../PasswordConfig.java'
    or 'PasswordConfig.java') against existing files inside `workspace_root`.
    """
    clean = norm_path.replace("\\", "/").strip("/")
    if not clean:
        return None
    parts = [p for p in clean.split("/") if p]
    all_files = list_workspace_files(str(workspace_root), max_files=600)

    # 1. Exact suffix match from longest suffix down to 2 segments (or full relative path)
    for idx in range(len(parts)):
        suffix = "/".join(parts[idx:])
        if "/" not in suffix and len(parts) > 1:
            continue
        matches = [f for f in all_files if f == suffix or f.endswith("/" + suffix)]
        if len(matches) == 1:
            return (workspace_root / matches[0]).resolve()
        if len(matches) > 1:
            # Prefer shortest path if unique
            matches.sort(key=len)
            return (workspace_root / matches[0]).resolve()

    # 2. Unique basename match (e.g., bare 'PasswordConfig.java')
    basename = parts[-1]
    base_matches = [f for f in all_files if f.split("/")[-1] == basename]
    if len(base_matches) == 1:
        return (workspace_root / base_matches[0]).resolve()
    return None


def resolve_safe_file(workspace_root: Path, file_path: str) -> Path:
    """
    Resolves a file path (relative or absolute from a traceback) strictly inside
    `workspace_root`, rejecting path traversal attempts and resolving monorepo
    relative suffixes (like 'src/main/...' -> 'backend/src/main/...') automatically.
    """
    raw = (file_path or "").strip()
    if not raw:
        raise ValueError("file_path must not be empty.")

    candidate = Path(raw)
    if candidate.is_absolute():
        resolved = candidate.resolve()
        try:
            resolved.relative_to(workspace_root)
            if resolved.exists():
                return resolved
        except ValueError:
            pass
        matched = _find_existing_by_suffix(workspace_root, raw)
        if matched is not None:
            return matched
        try:
            resolved.relative_to(workspace_root)
            return resolved
        except ValueError as exc:
            raise ValueError(f"Access denied: '{file_path}' is outside workspace '{workspace_root}'.") from exc

    norm_rel = raw.replace("\\", "/").lstrip("./")
    resolved = (workspace_root / norm_rel).resolve()
    try:
        resolved.relative_to(workspace_root)
    except ValueError as exc:
        raise ValueError(f"Path traversal blocked: '{file_path}' escapes workspace.") from exc

    if resolved.exists() and resolved.is_file():
        return resolved

    # Avoid creating duplicate files at root when the real file lives in backend/ or frontend/
    matched = _find_existing_by_suffix(workspace_root, norm_rel)
    if matched is not None:
        return matched

    return resolved


def list_workspace_files(workspace_path: str, max_files: int = 300) -> List[str]:
    """Lists relative paths of source/config files inside the workspace."""
    root = resolve_workspace_path(workspace_path)
    results: List[str] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_DIRS and not d.startswith("."))
        for fname in sorted(filenames):
            ext = os.path.splitext(fname)[1].lower()
            if ext in _BINARY_EXTENSIONS:
                continue
            full = Path(dirpath) / fname
            rel = full.relative_to(root).as_posix()
            results.append(rel)
            if len(results) >= max_files:
                return results
    return results


def read_workspace_file(
    workspace_path: str,
    file_path: str,
    start_line: int = 1,
    end_line: Optional[int] = None,
    with_line_numbers: bool = True,
    max_chars: int = 24_000,
) -> Dict[str, Any]:
    """Reads a workspace file safely with optional line slicing and line numbers."""
    root = resolve_workspace_path(workspace_path)
    target = resolve_safe_file(root, file_path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found in workspace: '{file_path}'")

    raw_text = target.read_text(encoding="utf-8", errors="replace")
    lines = raw_text.splitlines()
    total_lines = len(lines)

    s_idx = max(0, start_line - 1)
    e_idx = total_lines if end_line is None else min(total_lines, end_line)
    sliced = lines[s_idx:e_idx]

    if with_line_numbers:
        rendered_lines = [f"{s_idx + idx + 1:4d} | {line}" for idx, line in enumerate(sliced)]
        content = "\n".join(rendered_lines)
    else:
        content = "\n".join(sliced)

    truncated = len(content) > max_chars
    if truncated:
        content = content[:max_chars] + "\n... [truncated]"

    rel_path = target.relative_to(root).as_posix()
    return {
        "file_path": rel_path,
        "total_lines": total_lines,
        "start_line": s_idx + 1,
        "end_line": e_idx,
        "content": content,
        "raw_content": raw_text,
        "truncated": truncated,
    }


def search_workspace_code(
    workspace_path: str,
    query: str,
    use_regex: bool = False,
    max_results: int = 40,
) -> List[Dict[str, Any]]:
    """Searches workspace source files for a literal string or regular expression."""
    if not query or not query.strip():
        return []
    root = resolve_workspace_path(workspace_path)
    pattern = re.compile(query if use_regex else re.escape(query), re.IGNORECASE)

    matches: List[Dict[str, Any]] = []
    for rel_path in list_workspace_files(workspace_path, max_files=400):
        if not rel_path.lower().endswith(_SOURCE_EXTENSIONS) and os.path.basename(rel_path).lower() != "dockerfile":
            continue
        target = root / rel_path
        try:
            if target.stat().st_size > 500_000:
                continue
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue

        for idx, line in enumerate(lines):
            if pattern.search(line):
                ctx_start = max(0, idx - 2)
                ctx_end = min(len(lines), idx + 3)
                matches.append({
                    "file_path": rel_path,
                    "line_number": idx + 1,
                    "line_content": line.strip(),
                    "context": "\n".join(f"{j + 1:4d} | {lines[j]}" for j in range(ctx_start, ctx_end)),
                })
                if len(matches) >= max_results:
                    return matches
    return matches


def _detect_python_executable(root: Path) -> str:
    """Returns a local venv python executable if one exists in the workspace, else 'python'."""
    candidates = [
        root / ".venv" / "Scripts" / "python.exe",
        root / "venv" / "Scripts" / "python.exe",
        root / ".venv" / "bin" / "python",
        root / "venv" / "bin" / "python",
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return "python"


def _find_maven_command(root: Path, pom_rel: str) -> Tuple[str, Optional[str]]:
    """
    Returns (run_cmd, test_cmd) for a Maven project, preferring mvnw.cmd / ./mvnw
    over a global `mvn` install.
    """
    pom_path = (root / pom_rel).resolve()
    pom_dir = pom_path.parent
    is_windows = os.name == "nt"
    wrapper_name = "mvnw.cmd" if is_windows else "mvnw"

    if (pom_dir / wrapper_name).exists():
        prefix = "" if pom_dir == root else f'cd /d "{pom_dir}" && ' if is_windows else f'cd "{pom_dir}" && '
        exe = wrapper_name if is_windows else "./mvnw"
        return f"{prefix}{exe} test-compile", f"{prefix}{exe} test"

    if (root / wrapper_name).exists():
        exe = f".\\{wrapper_name}" if is_windows else "./mvnw"
        f_flag = "" if pom_dir == root else f" -f {pom_rel}"
        return f"{exe}{f_flag} test-compile", f"{exe}{f_flag} test"

    f_flag = "" if pom_dir == root else f" -f {pom_rel}"
    return f"mvn{f_flag} test-compile", f"mvn{f_flag} test"


def _find_gradle_command(root: Path, gradle_rel: str) -> Tuple[str, Optional[str]]:
    gradle_dir = (root / gradle_rel).resolve().parent
    is_windows = os.name == "nt"
    wrapper_name = "gradlew.bat" if is_windows else "gradlew"
    if (gradle_dir / wrapper_name).exists():
        prefix = "" if gradle_dir == root else f'cd /d "{gradle_dir}" && ' if is_windows else f'cd "{gradle_dir}" && '
        exe = wrapper_name if is_windows else "./gradlew"
        return f"{prefix}{exe} compileJava testClasses", f"{prefix}{exe} test"
    if (root / wrapper_name).exists():
        exe = f".\\{wrapper_name}" if is_windows else "./gradlew"
        return f"{exe} compileJava testClasses", f"{exe} test"
    return "gradle compileJava testClasses", "gradle test"


def detect_project_runtime(workspace_path: str) -> Dict[str, Any]:
    """
    Inspects the workspace files to determine all sub-project modules (Java, Python,
    Node/Vite/React, Go, Rust), frameworks, and module-scoped run/test commands.
    """
    root = resolve_workspace_path(workspace_path)
    files = list_workspace_files(workspace_path, max_files=600)
    file_set = set(files)

    runtime: Dict[str, Any] = {
        "language": "unknown",
        "frameworks": [],
        "suggested_test_command": None,
        "suggested_run_command": None,
        "manifests": [],
        "entry_files": [],
        "modules": [],
    }
    languages_seen: List[str] = []

    # 1. Java / Spring Boot (Maven or Gradle — prefer shallowest manifest first)
    pom_files = sorted(
        (f for f in files if f == "pom.xml" or f.endswith("/pom.xml")),
        key=lambda p: (p.count("/"), p),
    )
    gradle_files = sorted(
        (f for f in files if os.path.basename(f) in ("build.gradle", "build.gradle.kts")),
        key=lambda p: (p.count("/"), p),
    )
    if pom_files:
        pom_rel = pom_files[0]
        run_cmd, test_cmd = _find_maven_command(root, pom_rel)
        runtime["manifests"].extend(pom_files[:3])
        languages_seen.append("java")
        if any("spring" in f.lower() or "application.properties" in f.lower() or "application.yml" in f.lower() for f in files):
            runtime["frameworks"].append("spring-boot")
        mod_root = Path(pom_rel).parent.as_posix()
        runtime["modules"].append({
            "kind": "java",
            "root": "" if mod_root == "." else mod_root,
            "manifest": pom_rel,
            "run_command": run_cmd,
            "test_command": test_cmd,
            "install_command": None,
            "needs_install": False,
        })
    elif gradle_files:
        g_rel = gradle_files[0]
        run_cmd, test_cmd = _find_gradle_command(root, g_rel)
        runtime["manifests"].extend(gradle_files[:3])
        languages_seen.append("java")
        mod_root = Path(g_rel).parent.as_posix()
        runtime["modules"].append({
            "kind": "java",
            "root": "" if mod_root == "." else mod_root,
            "manifest": g_rel,
            "run_command": run_cmd,
            "test_command": test_cmd,
            "install_command": None,
            "needs_install": False,
        })

    # 2. Python manifests & tests
    py_manifests = [p for p in ["requirements.txt", "pyproject.toml", "backend/requirements.txt", "orchestrator/requirements.txt"] if p in file_set]
    py_files = [f for f in files if f.endswith(".py")]
    if py_manifests or py_files:
        runtime["manifests"].extend(py_manifests)
        languages_seen.append("python")
        py_exec = _detect_python_executable(root)
        has_tests = any("test" in f.lower() for f in py_files)
        py_test_cmd = None
        if has_tests:
            if any(f.startswith("orchestrator/tests/") for f in py_files):
                py_test_cmd = f'"{py_exec}" -m pytest orchestrator/tests -v'
            else:
                py_test_cmd = f'"{py_exec}" -m pytest -v'

        for entry in ["main.py", "app.py", "server.py", "run.py", "manage.py", "backend/main.py", "orchestrator/main.py"]:
            if entry in file_set:
                runtime["entry_files"].append(entry)
        if not runtime["entry_files"]:
            non_test_py = [f for f in py_files if "test" not in os.path.basename(f).lower()]
            runtime["entry_files"].extend(non_test_py[:3])
        if runtime["entry_files"] and runtime["entry_files"][0] in ("main.py", "app.py", "server.py", "run.py", "backend/main.py", "orchestrator/main.py"):
            py_run_cmd = f'"{py_exec}" -m py_compile {runtime["entry_files"][0]}'
        else:
            py_run_cmd = f'"{py_exec}" -m compileall -q -x "(^|[\\\\/])(\\.venv|venv|node_modules|\\.git|dist|build)([\\\\/]|$)" .'
        runtime["modules"].append({
            "kind": "python",
            "root": "",
            "manifest": py_manifests[0] if py_manifests else "",
            "run_command": py_run_cmd,
            "test_command": py_test_cmd,
            "install_command": None,
            "needs_install": False,
        })

    # 3. Node / JS / TS manifests (root or nested frontend, shallowest first)
    pkg_candidates = sorted(
        (
            f for f in files
            if os.path.basename(f) == "package.json" and "node_modules" not in f
        ),
        key=lambda p: (p.count("/"), p),
    )
    for pkg_rel in pkg_candidates[:2]:
        runtime["manifests"].append(pkg_rel)
        try:
            pkg_path = root / pkg_rel
            pkg_dir = pkg_path.parent
            pkg_data = json.loads(pkg_path.read_text(encoding="utf-8", errors="replace"))
            scripts = pkg_data.get("scripts", {})
            deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}
            mod_root = Path(pkg_rel).parent.as_posix()
            prefix = f"npm --prefix {mod_root} " if mod_root not in ("", ".") else "npm "

            has_tsconfig = (pkg_dir / "tsconfig.json").exists() or "tsconfig.json" in file_set
            node_lang = "typescript" if "typescript" in deps or has_tsconfig else "javascript"
            languages_seen.append(node_lang)
            if "react" in deps and "react" not in runtime["frameworks"]:
                runtime["frameworks"].append("react")
            if "vite" in deps and "vite" not in runtime["frameworks"]:
                runtime["frameworks"].append("vite")
            if "next" in deps and "nextjs" not in runtime["frameworks"]:
                runtime["frameworks"].append("nextjs")

            node_test = None
            if "test" in scripts and "no test specified" not in str(scripts["test"]).lower():
                node_test = f"{prefix}test -- --watchAll=false" if "react-scripts" in deps else f"{prefix}test"
            if "build" in scripts:
                node_run = f"{prefix}run build"
            elif has_tsconfig and "typescript" in deps:
                node_run = f"{prefix}exec tsc -- --noEmit"
            elif "start" in scripts:
                node_run = f"{prefix}start"
            elif "dev" in scripts:
                node_run = f"{prefix}run dev"
            else:
                node_run = None
            needs_install = not (pkg_dir / "node_modules").exists()

            runtime["modules"].append({
                "kind": "node",
                "root": "" if mod_root == "." else mod_root,
                "manifest": pkg_rel,
                "run_command": node_run,
                "test_command": node_test,
                "install_command": f"{prefix}install",
                "needs_install": needs_install,
            })
        except Exception:
            continue

    # 4. Go / Rust fallbacks
    if "go.mod" in file_set:
        languages_seen.append("go")
        runtime["manifests"].append("go.mod")
        runtime["modules"].append({
            "kind": "go",
            "root": "",
            "manifest": "go.mod",
            "run_command": "go build ./...",
            "test_command": "go test ./...",
            "install_command": None,
            "needs_install": False,
        })
    if "Cargo.toml" in file_set:
        languages_seen.append("rust")
        runtime["manifests"].append("Cargo.toml")
        runtime["modules"].append({
            "kind": "rust",
            "root": "",
            "manifest": "Cargo.toml",
            "run_command": "cargo check",
            "test_command": "cargo test",
            "install_command": None,
            "needs_install": False,
        })

    # Deduplicate language summary & pick primary defaults
    unique_langs = list(dict.fromkeys(languages_seen))
    if len(unique_langs) > 1:
        runtime["language"] = " + ".join(unique_langs)
    elif unique_langs:
        runtime["language"] = unique_langs[0]

    if runtime["modules"]:
        primary = runtime["modules"][0]
        runtime["suggested_run_command"] = primary.get("run_command")
        runtime["suggested_test_command"] = primary.get("test_command")

    return runtime


def select_relevant_commands_list(
    detected_runtime: Dict[str, Any],
    error_text: str = "",
    modified_files: Optional[List[str]] = None,
    run_command: Optional[str] = None,
    test_command: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Returns ordered command configurations for ALL modules affected by the error or
    edited files so monorepo/multi-error fixes verify every touched module.
    """
    explicit_run = (run_command or "").strip() or None
    explicit_test = (test_command or "").strip() or None
    if explicit_run or explicit_test:
        return [{
            "run_command": explicit_run,
            "test_command": explicit_test,
            "install_command": None,
            "needs_install": False,
            "module_kind": "custom",
        }]

    modules = detected_runtime.get("modules") or []
    if not modules:
        return [{
            "run_command": detected_runtime.get("suggested_run_command"),
            "test_command": detected_runtime.get("suggested_test_command"),
            "install_command": None,
            "needs_install": False,
            "module_kind": "default",
        }]

    if len(modules) == 1:
        m = modules[0]
        return [{
            "run_command": m.get("run_command"),
            "test_command": m.get("test_command"),
            "install_command": m.get("install_command"),
            "needs_install": bool(m.get("needs_install")),
            "module_kind": m.get("kind", "default"),
        }]

    combined = f"{error_text}\n" + "\n".join(modified_files or [])
    lowered = combined.lower()

    def _score_module(mod: Dict[str, Any]) -> int:
        score = 0
        kind = mod.get("kind", "")
        mod_root = (mod.get("root") or "").lower()
        if mod_root and any((fp or "").lower().startswith(mod_root + "/") for fp in (modified_files or [])):
            score += 10
        if mod_root and mod_root in lowered:
            score += 3
        if kind == "java":
            if re.search(r"\.java\b|pom\.xml|mvnw|gradle|spring|bcrypt|passwordencoder|compilation failure|missing return statement", lowered):
                score += 8
        elif kind == "python":
            if re.search(r"\.py\b|traceback|pytest|modulenotfounderror|syntaxerror|indentationerror", lowered):
                score += 8
        elif kind == "node":
            if re.search(r"\.(?:js|jsx|ts|tsx|mjs|cjs)\b|vite|npm err!|package\.json|react|eslint|cannot find package|cannot find module", lowered):
                score += 8
        elif kind == "go":
            if re.search(r"\.go\b|go\.mod", lowered):
                score += 8
        elif kind == "rust":
            if re.search(r"\.rs\b|cargo", lowered):
                score += 8
        return score

    scored = sorted(((mod, _score_module(mod)) for mod in modules), key=lambda pair: pair[1], reverse=True)
    positive = [pair[0] for pair in scored if pair[1] > 0]
    chosen_mods = positive if positive else [scored[0][0]]
    return [
        {
            "run_command": m.get("run_command"),
            "test_command": m.get("test_command"),
            "install_command": m.get("install_command"),
            "needs_install": bool(m.get("needs_install")),
            "module_kind": m.get("kind", "default"),
        }
        for m in chosen_mods
    ]


def select_relevant_commands(
    detected_runtime: Dict[str, Any],
    error_text: str = "",
    modified_files: Optional[List[str]] = None,
    run_command: Optional[str] = None,
    test_command: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Selects primary build/run/test commands scoped to the highest-priority affected module.
    """
    return select_relevant_commands_list(
        detected_runtime,
        error_text=error_text,
        modified_files=modified_files,
        run_command=run_command,
        test_command=test_command,
    )[0]


def _compute_change_snippets(before_text: str, after_text: str, max_context: int = 4) -> Tuple[str, str, str]:
    """Extracts changed line range, focused before snippet, and focused after snippet."""
    before_lines = before_text.splitlines()
    after_lines = after_text.splitlines()
    matcher = difflib.SequenceMatcher(None, before_lines, after_lines)

    changed_before: List[str] = []
    changed_after: List[str] = []
    ranges: List[str] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        ranges.append(f"L{j1 + 1}-L{max(j1 + 1, j2)}")
        b_start, b_end = max(0, i1 - max_context), min(len(before_lines), i2 + max_context)
        a_start, a_end = max(0, j1 - max_context), min(len(after_lines), j2 + max_context)
        changed_before.extend(f"{idx + 1:4d} | {before_lines[idx]}" for idx in range(b_start, b_end))
        changed_after.extend(f"{idx + 1:4d} | {after_lines[idx]}" for idx in range(a_start, a_end))

    lines_summary = ", ".join(ranges[:4]) if ranges else "file updated"
    return lines_summary, "\n".join(changed_before[:40]), "\n".join(changed_after[:40])


def _strip_line_prefixes(snippet: str) -> str:
    """Removes accidental `  14 | ` line-number prefixes copied by an LLM from numbered source views."""
    lines = snippet.splitlines()
    if not lines:
        return snippet
    prefix_re = re.compile(r"^\s*\d+\s*\|\s?")
    non_empty = [ln for ln in lines if ln.strip()]
    if non_empty and all(prefix_re.match(ln) for ln in non_empty):
        return "\n".join(prefix_re.sub("", ln, count=1) for ln in lines)
    return snippet


def _replace_snippet_with_fallback(content: str, old_snippet: str, new_snippet: str, rel_path: str) -> str:
    """Replaces old_snippet with new_snippet, handling CRLF, indentation drift, and blank-line variance."""
    uses_crlf = "\r\n" in content
    norm_content = content.replace("\r\n", "\n")
    cleaned_old = _strip_line_prefixes(old_snippet).replace("\r\n", "\n")
    cleaned_new = _strip_line_prefixes(new_snippet).replace("\r\n", "\n")

    occurrences = norm_content.count(cleaned_old)
    if occurrences == 1:
        updated = norm_content.replace(cleaned_old, cleaned_new, 1)
        return updated.replace("\n", "\r\n") if uses_crlf else updated
    if occurrences > 1:
        raise ValueError(
            f"Target snippet matched {occurrences} places in '{rel_path}'. Include more surrounding context."
        )

    # Fallback 1: match block where each line matches after .strip() (handles indentation drift)
    content_lines = norm_content.splitlines(keepends=True)
    target_lines = [ln.strip() for ln in cleaned_old.splitlines()]
    if not target_lines:
        raise ValueError(f"Target snippet not found in '{rel_path}'.")

    match_indices: List[int] = []
    window = len(target_lines)
    for idx in range(0, len(content_lines) - window + 1):
        if all(content_lines[idx + j].strip() == target_lines[j] for j in range(window)):
            match_indices.append(idx)

    if len(match_indices) == 1:
        start = match_indices[0]
        replacement = cleaned_new
        if content_lines[start + window - 1].endswith("\n") and not replacement.endswith("\n"):
            replacement += "\n"
        updated = "".join(content_lines[:start]) + replacement + "".join(content_lines[start + window:])
        return updated.replace("\n", "\r\n") if uses_crlf else updated
    if len(match_indices) > 1:
        raise ValueError(
            f"Target snippet matched {len(match_indices)} places in '{rel_path}' after whitespace normalization."
        )

    # Fallback 2: match unique sequence of non-empty trimmed lines (handles blank-line differences)
    target_non_empty = [ln.strip() for ln in cleaned_old.splitlines() if ln.strip()]
    if target_non_empty:
        non_empty_positions = [(i, ln.strip()) for i, ln in enumerate(content_lines) if ln.strip()]
        span_matches: List[Tuple[int, int]] = []
        nw = len(target_non_empty)
        for p_idx in range(0, len(non_empty_positions) - nw + 1):
            if all(non_empty_positions[p_idx + j][1] == target_non_empty[j] for j in range(nw)):
                span_matches.append((non_empty_positions[p_idx][0], non_empty_positions[p_idx + nw - 1][0]))

        if len(span_matches) == 1:
            start_i, end_i = span_matches[0]
            replacement = cleaned_new
            if content_lines[end_i].endswith("\n") and not replacement.endswith("\n"):
                replacement += "\n"
            updated = "".join(content_lines[:start_i]) + replacement + "".join(content_lines[end_i + 1:])
            return updated.replace("\n", "\r\n") if uses_crlf else updated

    raise ValueError(f"Target snippet not found in '{rel_path}'. Re-read the file before editing.")


def apply_file_edit(
    workspace_path: str,
    file_path: str,
    new_content: Optional[str] = None,
    old_snippet: Optional[str] = None,
    new_snippet: Optional[str] = None,
    write_to_disk: bool = True,
) -> Dict[str, Any]:
    """
    Applies a targeted search-and-replace or full-file edit inside `workspace_path`.
    Returns original content, updated content, unified diff, and line-level snippets.
    """
    root = resolve_workspace_path(workspace_path)
    target = resolve_safe_file(root, file_path)
    rel_path = target.relative_to(root).as_posix()

    existed = target.exists() and target.is_file()
    before_content = target.read_text(encoding="utf-8", errors="replace") if existed else None

    if old_snippet is not None and old_snippet != "" and new_snippet is not None:
        if not existed or before_content is None:
            raise FileNotFoundError(f"Cannot replace snippet because '{rel_path}' does not exist.")
        after_content = _replace_snippet_with_fallback(before_content, old_snippet, new_snippet, rel_path)
    elif new_content is not None:
        after_content = new_content
    else:
        raise ValueError("Provide either (old_snippet and new_snippet) or new_content.")

    if existed and after_content == (before_content or ""):
        raise ValueError(f"Proposed edit made no changes to '{rel_path}'.")

    if write_to_disk:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(after_content, encoding="utf-8")

    before_str = before_content or ""
    diff_lines = list(
        difflib.unified_diff(
            before_str.splitlines(),
            after_content.splitlines(),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            lineterm="",
        )
    )
    unified_diff = "\n".join(diff_lines)
    lines_changed, before_snip, after_snip = _compute_change_snippets(before_str, after_content)

    return {
        "file_path": rel_path,
        "existed": existed,
        "applied": write_to_disk,
        "before_content": before_content,
        "after_content": after_content,
        "unified_diff": unified_diff,
        "lines_changed": lines_changed,
        "before_snippet": before_snip,
        "after_snippet": after_snip,
    }


def revert_file_edit(
    workspace_path: str,
    file_path: str,
    original_content: Optional[str],
) -> Dict[str, Any]:
    """Restores a modified workspace file to its original content (or deletes it if newly created)."""
    root = resolve_workspace_path(workspace_path)
    target = resolve_safe_file(root, file_path)
    rel_path = target.relative_to(root).as_posix()

    if original_content is None:
        if target.exists():
            target.unlink()
        return {"file_path": rel_path, "reverted": True, "action": "deleted_new_file"}

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(original_content, encoding="utf-8")
    return {"file_path": rel_path, "reverted": True, "action": "restored_original"}


def _find_vscode_cli() -> Optional[str]:
    """Locates the VS Code `code` CLI executable on PATH or standard install directories."""
    for name in ("code", "code.cmd"):
        found = shutil.which(name)
        if found:
            return found

    if os.name == "nt":
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd",
            Path(os.environ.get("ProgramFiles", "")) / "Microsoft VS Code" / "bin" / "code.cmd",
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft VS Code" / "bin" / "code.cmd",
        ]
        for cand in candidates:
            if cand.exists():
                return str(cand)
    else:
        for mac_linux in (
            Path("/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"),
            Path("/usr/local/bin/code"),
            Path("/usr/bin/code"),
        ):
            if mac_linux.exists():
                return str(mac_linux)
    return None


def _launch_vscode(code_bin: str, args: List[str]) -> Optional[str]:
    """
    Launches the VS Code CLI with proper path quoting on Windows (including .cmd wrappers
    and paths containing spaces such as `Program Files` or `OneDrive\\Desktop`).
    Returns an error string if spawning fails, or None on success.
    """
    cmd = [code_bin, *args]
    use_cmd_wrapper = os.name == "nt" and code_bin.lower().endswith(".cmd")
    try:
        if use_cmd_wrapper:
            # cmd.exe /d /s /c ""path with spaces\code.cmd" "arg with spaces""
            # Passing a raw string via list2cmdline wrapped in outer quotes preserves
            # exact quoting for both the .cmd executable and file paths with spaces.
            inner = subprocess.list2cmdline(cmd)
            proc = subprocess.Popen(
                f'cmd.exe /d /s /c "{inner}"',
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
            )
        else:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
            )
        # Brief check to catch immediate launcher failure (e.g. bad executable/quoting)
        time.sleep(0.15)
        rc = proc.poll()
        if rc is not None and rc != 0:
            return f"VS Code CLI exited with code {rc}."
        return None
    except Exception as exc:
        return str(exc)


def open_changes_in_vscode(
    workspace_path: str,
    modifications: Optional[List[Any]] = None,
    run_id: str = "latest",
) -> Dict[str, Any]:
    """
    Opens the local workspace in VS Code and launches side-by-side Before vs After diff tabs
    for modified files so students immediately see every edit inside VS Code.
    """
    root = resolve_workspace_path(workspace_path)
    code_bin = _find_vscode_cli()
    if not code_bin:
        return {
            "opened": False,
            "message": "VS Code CLI ('code') was not found on PATH. Open the folder manually in VS Code.",
            "diffs_opened": [],
        }

    root_arg = os.path.normpath(str(root))
    launch_err = _launch_vscode(code_bin, ["-r", root_arg])
    if launch_err:
        return {
            "opened": False,
            "message": f"Could not launch VS Code automatically: {launch_err}",
            "diffs_opened": [],
        }

    opened_diffs: List[str] = []
    diff_errors: List[str] = []
    mods = modifications or []
    if mods:
        time.sleep(0.35)
        snapshot_dir = Path(tempfile.gettempdir()) / "ai_copilot_before" / re.sub(r"[^A-Za-z0-9_-]", "_", run_id)
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        for mod in mods[:3]:
            fp = mod.file_path if hasattr(mod, "file_path") else mod.get("file_path", "")
            before_text = mod.before_content if hasattr(mod, "before_content") else mod.get("before_content")
            if not fp:
                continue
            live_file = resolve_safe_file(root, fp)
            if not live_file.exists():
                continue
            safe_name = fp.replace("/", "__").replace("\\", "__")
            before_file = snapshot_dir / f"BEFORE__{safe_name}"
            before_file.write_text(before_text or "", encoding="utf-8")
            err = _launch_vscode(
                code_bin,
                ["-r", "--diff", os.path.normpath(str(before_file)), os.path.normpath(str(live_file))],
            )
            if err:
                diff_errors.append(f"{fp}: {err}")
            else:
                opened_diffs.append(fp)

    msg = "Opened workspace in VS Code"
    if opened_diffs:
        msg += f" with live Before/After diff for: {', '.join(opened_diffs)}"
    if diff_errors:
        msg += f" (diff warning: {'; '.join(diff_errors)})"
    return {"opened": True, "message": msg, "diffs_opened": opened_diffs}


_PROJECT_ROOT_MARKERS = {
    ".git",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "manage.py",
    "go.mod",
    "Cargo.toml",
}

_MONOREPO_SUBDIRS = ("backend", "frontend", "server", "client", "app", "api", "web")

_SCAN_SKIP_DIRS = _IGNORED_DIRS | {
    "appdata",
    "AppData",
    ".gemini",
    ".vscode",
    "Program Files",
    "Program Files (x86)",
    "Windows",
    "Library",
}

_GIT_ORIGIN_SLUG_RE = re.compile(
    r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)


def _managed_clones_dir() -> Path:
    return Path(
        os.getenv("COPILOT_WORKSPACES_DIR") or (Path.home() / "ai_copilot_workspaces")
    ).expanduser().resolve()


def is_managed_clone_path(path: Path) -> bool:
    """Returns True if `path` lives inside the auto-managed `ai_copilot_workspaces` cache."""
    try:
        resolved = Path(path).expanduser().resolve()
        managed = _managed_clones_dir()
        resolved.relative_to(managed)
        return True
    except Exception:
        return False


def _read_git_origin_slug(project_dir: Path) -> Optional[str]:
    """Reads `owner/repo` from `.git/config` origin URL without spawning a git subprocess."""
    cfg_path = project_dir / ".git" / "config"
    if not cfg_path.is_file():
        return None
    try:
        content = cfg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    in_origin = False
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line.startswith("["):
            in_origin = line.lower() == '[remote "origin"]'
            continue
        if in_origin and line.lower().startswith("url"):
            _, _, val = line.partition("=")
            match = _GIT_ORIGIN_SLUG_RE.search(val.strip())
            if match:
                return match.group(1)
    return None


def _light_detect_project_language(project_dir: Path) -> str:
    """Fast marker-based language detection for workspace listing without deep file walks."""
    langs: List[str] = []
    check_dirs = [project_dir] + [
        project_dir / sub for sub in _MONOREPO_SUBDIRS if (project_dir / sub).is_dir()
    ]

    def _add(lang: str) -> None:
        if lang not in langs:
            langs.append(lang)

    for d in check_dirs:
        if (d / "pom.xml").exists() or (d / "build.gradle").exists() or (d / "build.gradle.kts").exists():
            _add("java")
        if (d / "tsconfig.json").exists():
            _add("typescript")
        elif (d / "package.json").exists():
            _add("javascript")
        if any((d / m).exists() for m in ("requirements.txt", "pyproject.toml", "setup.py", "manage.py")):
            _add("python")
        if (d / "go.mod").exists():
            _add("go")
        if (d / "Cargo.toml").exists():
            _add("rust")

    if not langs:
        try:
            with os.scandir(project_dir) as it:
                for entry in it:
                    if not entry.is_file():
                        continue
                    ext = Path(entry.name).suffix.lower()
                    if ext == ".py":
                        _add("python")
                    elif ext == ".java":
                        _add("java")
                    elif ext in (".ts", ".tsx"):
                        _add("typescript")
                    elif ext in (".js", ".jsx"):
                        _add("javascript")
                    elif ext == ".go":
                        _add("go")
                    elif ext == ".rs":
                        _add("rust")
                    if len(langs) >= 2:
                        break
        except OSError:
            pass

    return " + ".join(langs[:2]) if langs else "project"


def _is_project_dir(path: Path, check_subdirs: bool = False) -> bool:
    try:
        for marker in _PROJECT_ROOT_MARKERS:
            if (path / marker).exists():
                return True
        if check_subdirs:
            for sub in _MONOREPO_SUBDIRS:
                sub_dir = path / sub
                if sub_dir.is_dir():
                    for marker in _PROJECT_ROOT_MARKERS - {".git"}:
                        if (sub_dir / marker).exists():
                            return True
    except OSError:
        return False
    return False


def _uri_to_local_dir(uri_str: str) -> Optional[Path]:
    text = (uri_str or "").strip()
    if not text.lower().startswith("file://"):
        return None
    parsed = urlparse(text)
    raw_path = unquote(parsed.path or "")
    if os.name == "nt" and len(raw_path) >= 3 and raw_path[0] == "/" and raw_path[2] == ":":
        raw_path = raw_path[1:]
    try:
        cand = Path(raw_path).expanduser().resolve()
        if cand.exists() and cand.is_dir():
            return cand
    except OSError:
        return None
    return None


def _get_vscode_recent_folders() -> List[Path]:
    """Reads recently opened project folders from VS Code's standard local storage.json."""
    cfg_candidates: List[Path] = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            for brand in ("Code", "Code - Insiders", "Cursor"):
                cfg_candidates.append(Path(appdata) / brand / "User" / "globalStorage" / "storage.json")
    elif sys.platform == "darwin":
        for brand in ("Code", "Code - Insiders", "Cursor"):
            cfg_candidates.append(
                Path.home() / "Library" / "Application Support" / brand / "User" / "globalStorage" / "storage.json"
            )
    else:
        for brand in ("Code", "Code - Insiders", "Cursor"):
            cfg_candidates.append(Path.home() / ".config" / brand / "User" / "globalStorage" / "storage.json")

    uris: List[str] = []
    for cfg in cfg_candidates:
        if not cfg.is_file():
            continue
        try:
            data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue

        opened = data.get("openedPathsList") or {}
        for entry in opened.get("entries") or []:
            if isinstance(entry, dict) and entry.get("folderUri"):
                uris.append(str(entry["folderUri"]))
        for ws_uri in opened.get("workspaces3") or []:
            if isinstance(ws_uri, str):
                uris.append(ws_uri)
        prof = (data.get("profileAssociations") or {}).get("workspaces") or {}
        if isinstance(prof, dict):
            for ws_uri in prof.keys():
                if isinstance(ws_uri, str):
                    uris.append(ws_uri)

    results: List[Path] = []
    seen: set[str] = set()
    home_resolved = Path.home().resolve()
    for uri in uris:
        folder = _uri_to_local_dir(uri)
        if folder is None:
            continue
        if folder == home_resolved or folder.parent == folder:
            continue
        norm_key = os.path.normcase(str(folder))
        if norm_key in seen:
            continue
        seen.add(norm_key)
        results.append(folder)
    return results


def _count_uncommitted_changes(project_dir: Path) -> int:
    if not (project_dir / ".git").exists():
        return 0
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1.5,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        if res.returncode == 0:
            return len([ln for ln in res.stdout.splitlines() if ln.strip()])
    except Exception:
        pass
    return 0


def _short_parent_label(project_dir: Path) -> str:
    try:
        home = Path.home().resolve()
        rel_parent = project_dir.parent.relative_to(home).as_posix()
        return "~/" + rel_parent if rel_parent != "." else "~"
    except Exception:
        return str(project_dir.parent)


def discover_local_workspaces(
    max_results: int = 30,
    extra_roots: Optional[List[str]] = None,
    include_git_dirty: bool = True,
) -> List[Dict[str, Any]]:
    """
    Discovers local project folders on the user's machine (VS Code recent folders,
    Desktop, OneDrive/Desktop, Documents, Projects, etc.) so users work directly
    on their local unpushed VS Code files rather than stale remote GitHub copies.
    """
    candidates: List[Tuple[Path, str]] = []
    seen: set[str] = set()
    home = Path.home().resolve()
    managed_root = _managed_clones_dir()

    def _add_candidate(path: Path, source: str) -> None:
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            return
        if not resolved.is_dir() or resolved == home or resolved.parent == resolved:
            return
        key = os.path.normcase(str(resolved))
        if key in seen:
            return
        seen.add(key)
        candidates.append((resolved, source))

    # 1. Recently opened folders in VS Code (excluding bare container directories)
    for recent_dir in _get_vscode_recent_folders():
        src = "copilot_clone" if is_managed_clone_path(recent_dir) else "vscode_recent"
        if _is_project_dir(recent_dir, check_subdirs=True):
            _add_candidate(recent_dir, src)

    # 2. Explicit extra roots and common local development folders
    scan_roots: List[Tuple[Path, int, str]] = []
    if extra_roots:
        for r in extra_roots:
            if r and str(r).strip():
                scan_roots.append((Path(r).expanduser(), 2, "local_folder"))

    env_roots = os.getenv("COPILOT_WORKSPACE_ROOTS", "").strip()
    if env_roots:
        for r in env_roots.split(os.pathsep):
            if r.strip():
                scan_roots.append((Path(r.strip()).expanduser(), 2, "local_folder"))

    standard_roots = [
        (home / "OneDrive" / "Desktop", 2, "local_folder"),
        (home / "Desktop", 2, "local_folder"),
        (home / "OneDrive" / "Documents", 2, "local_folder"),
        (home / "Documents", 2, "local_folder"),
        (home / "Projects", 2, "local_folder"),
        (home / "projects", 2, "local_folder"),
        (home / "repos", 2, "local_folder"),
        (home / "workspace", 2, "local_folder"),
        (home / "src", 2, "local_folder"),
        (home / "code", 2, "local_folder"),
        (home / "Downloads", 1, "local_folder"),
        (managed_root, 1, "copilot_clone"),
    ]
    scan_roots.extend(standard_roots)

    for root_dir, max_depth, src_tag in scan_roots:
        try:
            root_resolved = root_dir.resolve()
        except OSError:
            continue
        if not root_resolved.is_dir():
            continue

        # Walk depth 1..max_depth without crossing into project internals
        queue: List[Tuple[Path, int]] = [(root_resolved, 0)]
        while queue:
            cur_dir, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            try:
                children = sorted(
                    (p for p in cur_dir.iterdir() if p.is_dir()),
                    key=lambda p: p.name.lower(),
                )
            except OSError:
                continue

            for child in children:
                name_low = child.name.lower()
                if child.name.startswith(".") or name_low in {s.lower() for s in _SCAN_SKIP_DIRS}:
                    continue
                if _is_project_dir(child, check_subdirs=(child.name.lower() not in _MONOREPO_SUBDIRS)):
                    actual_src = "copilot_clone" if is_managed_clone_path(child) else src_tag
                    _add_candidate(child, actual_src)
                elif depth + 1 < max_depth:
                    queue.append((child, depth + 1))

    entries: List[Dict[str, Any]] = []
    for folder, src in candidates[: max_results * 2]:
        managed = is_managed_clone_path(folder)
        is_git = (folder / ".git").exists()
        uncommitted = _count_uncommitted_changes(folder) if (include_git_dirty and is_git) else 0
        entries.append(
            {
                "path": str(folder),
                "name": folder.name,
                "parent_label": _short_parent_label(folder),
                "language": _light_detect_project_language(folder),
                "is_git_repo": is_git,
                "repo_slug": _read_git_origin_slug(folder),
                "source": src,
                "is_managed_clone": managed,
                "uncommitted_count": uncommitted,
                "has_uncommitted_changes": uncommitted > 0,
            }
        )

    entries.sort(
        key=lambda item: (
            1 if item["is_managed_clone"] else 0,
            0 if item["source"] == "vscode_recent" else 1,
            0 if item["has_uncommitted_changes"] else 1,
            0 if item["is_git_repo"] else 1,
            item["name"].lower(),
        )
    )
    return entries[:max_results]


def find_project_root_from_path(file_or_dir_path: str) -> Optional[Path]:
    """
    Given a file or folder path that exists locally, walks up parent directories
    to find its enclosing project root (preferring `.git` root so monorepos stay intact).
    """
    raw = (file_or_dir_path or "").strip().strip('"').strip("'")
    if not raw:
        return None
    try:
        cand = Path(raw).expanduser().resolve()
    except OSError:
        return None
    if not cand.exists():
        return None

    cur = cand if cand.is_dir() else cand.parent
    home = Path.home().resolve()
    stop_dirs = {
        home,
        home / "Desktop",
        home / "OneDrive" / "Desktop",
        home / "Documents",
        home / "OneDrive" / "Documents",
        home / "Downloads",
    }

    manifest_root: Optional[Path] = None
    for _ in range(10):
        if cur in stop_dirs or cur.parent == cur:
            break
        if (cur / ".git").exists():
            return cur
        if any((cur / m).exists() for m in _PROJECT_ROOT_MARKERS - {".git"}):
            manifest_root = cur
        cur = cur.parent
    return manifest_root


_ABS_WIN_PATH_RE = re.compile(
    r'([A-Za-z]:\\[^:\[\]\r\n"\'<>|]+?\.[A-Za-z0-9]{1,8})(?=[\s:\[\]("\',]|$)'
)
_ABS_POSIX_PATH_RE = re.compile(
    r'(/(?:[^:\[\]\r\n"\'\s<>]+/)*[^:\[\]\r\n"\'\s<>]+?\.[A-Za-z0-9]{1,8})(?=[\s:\[\]("\',]|$)'
)
_ERR_NOISE_PARTS = ("node_modules", "site-packages", "dist-packages", "\\windows\\", "/usr/", "/program files")


def infer_workspace_from_error(error_text: str) -> Optional[str]:
    """
    Extracts an existing local workspace root from an absolute file path inside a
    pasted error message (e.g., `C:\\Users\\...\\Desktop\\my-app\\src\\App.js`).
    """
    text = error_text or ""
    candidates: List[str] = []
    for regex in (_ABS_WIN_PATH_RE, _ABS_POSIX_PATH_RE):
        for match in regex.finditer(text):
            p = match.group(1).strip()
            low = p.lower()
            if any(noise in low for noise in _ERR_NOISE_PARTS):
                continue
            if p not in candidates:
                candidates.append(p)

    for cand in candidates:
        p = Path(cand)
        if not p.exists():
            continue
        root = find_project_root_from_path(str(p))
        if root is not None:
            return str(root)
    return None


def pick_local_folder_dialog() -> Dict[str, Any]:
    """
    Opens a native OS folder selection dialog in an isolated subprocess and returns
    the selected local project folder path.
    """
    tk_script = (
        "import tkinter as tk; from tkinter import filedialog; "
        "r = tk.Tk(); r.withdraw(); "
        "r.attributes('-topmost', True); "
        "p = filedialog.askdirectory(title='Select your local VS Code project folder', mustexist=True); "
        "r.destroy(); print(p or '')"
    )
    try:
        res = subprocess.run(
            [sys.executable, "-c", tk_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if res.returncode == 0:
            chosen = res.stdout.strip()
            if not chosen:
                return {"cancelled": True, "workspace_path": ""}
            return {"cancelled": False, "workspace_path": str(Path(chosen).expanduser().resolve())}
    except Exception:
        pass

    if os.name == "nt":
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$d.Description = 'Select your local VS Code project folder'; "
            "$d.ShowNewFolderButton = $false; "
            "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }"
        )
        try:
            ps_res = subprocess.run(
                ["powershell", "-STA", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            if ps_res.returncode == 0:
                chosen = ps_res.stdout.strip()
                if not chosen:
                    return {"cancelled": True, "workspace_path": ""}
                return {"cancelled": False, "workspace_path": str(Path(chosen).expanduser().resolve())}
        except Exception:
            pass

    raise RuntimeError(
        "Native folder picker is unavailable on this environment. Paste your folder path directly instead."
    )
