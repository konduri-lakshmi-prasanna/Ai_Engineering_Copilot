"""Safe local workspace inspection, search, runtime detection, and code editing tools."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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

        for entry in ["main.py", "app.py", "server.py", "run.py", "backend/main.py", "orchestrator/main.py"]:
            if entry in file_set:
                runtime["entry_files"].append(entry)
        py_run_cmd = f'"{py_exec}" -m py_compile {runtime["entry_files"][0]}' if runtime["entry_files"] else None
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

            node_lang = "typescript" if "typescript" in deps or "tsconfig.json" in file_set else "javascript"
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
            node_run = f"{prefix}run build" if "build" in scripts else (f"{prefix}start" if "start" in scripts else None)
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


def select_relevant_commands(
    detected_runtime: Dict[str, Any],
    error_text: str = "",
    modified_files: Optional[List[str]] = None,
    run_command: Optional[str] = None,
    test_command: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Selects build/run/test commands scoped to the module actually involved in the
    error or modified files (so a backend Java fix verifies with Maven, not frontend Vite).
    """
    explicit_run = (run_command or "").strip() or None
    explicit_test = (test_command or "").strip() or None
    if explicit_run or explicit_test:
        return {
            "run_command": explicit_run,
            "test_command": explicit_test,
            "install_command": None,
            "needs_install": False,
            "module_kind": "custom",
        }

    modules = detected_runtime.get("modules") or []
    if not modules:
        return {
            "run_command": detected_runtime.get("suggested_run_command"),
            "test_command": detected_runtime.get("suggested_test_command"),
            "install_command": None,
            "needs_install": False,
            "module_kind": "default",
        }

    if len(modules) == 1:
        m = modules[0]
        return {
            "run_command": m.get("run_command"),
            "test_command": m.get("test_command"),
            "install_command": m.get("install_command"),
            "needs_install": bool(m.get("needs_install")),
            "module_kind": m.get("kind", "default"),
        }

    combined = f"{error_text}\n" + "\n".join(modified_files or [])
    lowered = combined.lower()

    # Score each module against error text and edited file paths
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
            if re.search(r"\.(?:js|jsx|ts|tsx)\b|vite|npm err!|package\.json|react|eslint|cannot find package|cannot find module", lowered):
                score += 8
        elif kind == "go":
            if re.search(r"\.go\b|go\.mod", lowered):
                score += 8
        elif kind == "rust":
            if re.search(r"\.rs\b|cargo", lowered):
                score += 8
        return score

    best = max(modules, key=_score_module)
    return {
        "run_command": best.get("run_command"),
        "test_command": best.get("test_command"),
        "install_command": best.get("install_command"),
        "needs_install": bool(best.get("needs_install")),
        "module_kind": best.get("kind", "default"),
    }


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
    """Replaces old_snippet with new_snippet, falling back to unique line-trimmed matching."""
    cleaned_old = _strip_line_prefixes(old_snippet)
    cleaned_new = _strip_line_prefixes(new_snippet)

    occurrences = content.count(cleaned_old)
    if occurrences == 1:
        return content.replace(cleaned_old, cleaned_new, 1)
    if occurrences > 1:
        raise ValueError(
            f"Target snippet matched {occurrences} places in '{rel_path}'. Include more surrounding context."
        )

    # Fallback: match block where each line matches after .strip() (handles indentation drift)
    content_lines = content.splitlines(keepends=True)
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
        return "".join(content_lines[:start]) + replacement + "".join(content_lines[start + window:])
    if len(match_indices) > 1:
        raise ValueError(
            f"Target snippet matched {len(match_indices)} places in '{rel_path}' after whitespace normalization."
        )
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
        }

    try:
        subprocess.Popen(
            [code_bin, "-r", str(root)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=(os.name == "nt" and code_bin.lower().endswith(".cmd")),
        )

        opened_diffs: List[str] = []
        mods = modifications or []
        if mods:
            time.sleep(0.4)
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
                subprocess.Popen(
                    [code_bin, "-r", "--diff", str(before_file), str(live_file)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=(os.name == "nt" and code_bin.lower().endswith(".cmd")),
                )
                opened_diffs.append(fp)

        msg = f"Opened workspace in VS Code"
        if opened_diffs:
            msg += f" with live Before/After diff for: {', '.join(opened_diffs)}"
        return {"opened": True, "message": msg, "diffs_opened": opened_diffs}
    except Exception as exc:
        return {"opened": False, "message": f"Could not launch VS Code automatically: {exc}"}
