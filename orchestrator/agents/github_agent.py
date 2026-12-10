import os
import re
import json
from typing import Dict, Any, Optional, List
from github import Github, GithubException, Auth
from dotenv import load_dotenv

from schemas import (
    AgentOutput,
    AgentExecutionStatus,
    SpecialistFinding,
    EvidenceItem,
    EvidenceType,
    FindingSeverity,
)
from mcp_clients.github_mcp_client import GitHubMCPClient

load_dotenv()

_ENTRY_CANDIDATES = [
    "main.py", "app.py", "server.py", "run.py", "index.py",
    "src/main.py", "src/app.py",
    "index.js", "server.js", "app.js", "src/index.js", "src/App.js",
    "src/index.ts", "src/main.ts", "src/App.tsx", "src/App.ts",
    "Main.java", "src/Main.java", "main.go", "cmd/main.go", "src/main.rs",
]

_MANIFEST_CANDIDATES = [
    "requirements.txt",
    "pyproject.toml",
    "tsconfig.json",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
]


def _get_repo(repo_name: str, token: Optional[str] = None):
    token = token or os.getenv("GITHUB_TOKEN")
    if token:
        gh = Github(auth=Auth.Token(token))
    else:
        gh = Github()
    return gh.get_repo(repo_name)


def _get_repo_tree_paths(repo) -> List[str]:
    """Fetches all blob file paths in the repo's default branch (single API call)."""
    try:
        branch = getattr(repo, "default_branch", None) or "main"
        tree = repo.get_git_tree(branch, recursive=True)
        return [item.path for item in tree.tree if getattr(item, "type", "blob") == "blob"]
    except Exception:
        return []


def _resolve_repo_path(repo, raw_path: str, tree_paths: Optional[List[str]] = None) -> str:
    """
    Resolves a file path extracted from a local error/stack trace (which may be a
    Windows/macOS/Linux absolute path like C:/Users/dev/proj/src/app.py or a bare
    filename like app.py) to the actual path inside the GitHub repository.
    """
    norm = raw_path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]

    if tree_paths:
        tree_set = set(tree_paths)
        if norm in tree_set:
            return norm

        # Try stripping leading absolute/project prefixes (longest suffix match)
        parts = [p for p in norm.lstrip("/").split("/") if p]
        for idx in range(len(parts)):
            suffix = "/".join(parts[idx:])
            if suffix in tree_set:
                return suffix
            # Also handle monorepo/subfolder layout like backend/src/app.py
            if "/" in suffix or idx == len(parts) - 1:
                matches = [tp for tp in tree_paths if tp.endswith("/" + suffix)]
                if matches:
                    return matches[0]

    # Fallback when git tree is unavailable (e.g. unit tests with mocked get_contents)
    if re.match(r"^[A-Za-z]:/", norm) or norm.startswith("/"):
        parts = [p for p in norm.lstrip("/").split("/") if p]
        for idx in range(1, len(parts)):
            candidate = "/".join(parts[idx:])
            try:
                repo.get_contents(candidate)
                return candidate
            except Exception:
                continue

    return norm.lstrip("/")


def extract_code_window(
    content: str,
    target_line: Optional[int] = None,
    radius: int = 25,
    max_chars: int = 3500,
) -> str:
    """
    Formats a numbered code window around `target_line` (if known) so the LLM
    and Verification Agent can inspect the exact failing code even in longer files.
    """
    lines = content.splitlines()
    if not lines:
        return ""

    if target_line and 1 <= target_line <= len(lines):
        start_idx = max(0, target_line - 1 - radius)
        end_idx = min(len(lines), target_line + radius)
    else:
        start_idx = 0
        end_idx = min(len(lines), 100)

    formatted = []
    total_len = 0
    for idx in range(start_idx, end_idx):
        line_no = idx + 1
        marker = "->" if target_line and line_no == target_line else "  "
        formatted_line = f"{marker} {line_no:4d} | {lines[idx]}"
        if total_len + len(formatted_line) + 1 > max_chars:
            formatted.append("... [truncated]")
            break
        formatted.append(formatted_line)
        total_len += len(formatted_line) + 1

    return "\n".join(formatted)


def fetch_package_json(repo_name: str, token: Optional[str] = None) -> Optional[Dict[str, Any]]:
    token = token or os.getenv("GITHUB_TOKEN")
    candidate_paths = [
        "package.json",
        "frontend/package.json",
        "client/package.json",
        "web/package.json",
        "app/package.json",
    ]

    try:
        repo = _get_repo(repo_name, token)
        for path in candidate_paths:
            try:
                content_file = repo.get_contents(path)
                pkg = json.loads(content_file.decoded_content.decode("utf-8"))
                return {
                    "found_at": path,
                    "scripts": pkg.get("scripts", {}),
                    "dependencies": pkg.get("dependencies", {}),
                    "devDependencies": pkg.get("devDependencies", {}),
                    "name": pkg.get("name"),
                }
            except Exception:
                continue
    except Exception:
        pass

    return None


def _fetch_extra_manifests(repo, tree_paths: Optional[List[str]] = None) -> List[Dict[str, str]]:
    """Fetches Python/TS/Go/Rust/Java manifest files present in the repository."""
    manifests: List[Dict[str, str]] = []
    candidates = list(_MANIFEST_CANDIDATES)
    if tree_paths:
        candidates = [
            tp for tp in tree_paths
            if tp.split("/")[-1] in _MANIFEST_CANDIDATES
        ][:6]

    for path in candidates:
        try:
            cf = repo.get_contents(path)
            raw = cf.decoded_content.decode("utf-8", errors="replace")
            manifests.append({"path": path, "content": raw[:2500]})
        except Exception:
            continue
    return manifests


def inspect_repository(repo_name: str, token: Optional[str] = None) -> Dict[str, Any]:
    """
    Scans repository upon connection/selection.
    Inspects root files, detected languages, manifests, scripts, and recent commits.
    """
    token = token or os.getenv("GITHUB_TOKEN")
    result: Dict[str, Any] = {
        "repo": repo_name,
        "root_files": [],
        "manifests_detected": [],
        "scripts": {},
        "language": "Unknown",
        "recent_commits": [],
        "dockerfile_found": False,
        "workflows_found": [],
    }

    try:
        repo = _get_repo(repo_name, token)
        result["language"] = repo.language or "Unknown"

        contents = repo.get_contents("")
        for item in contents[:25]:
            result["root_files"].append(item.name)
            name_lower = item.name.lower()
            if name_lower in ["package.json", "requirements.txt", "pyproject.toml", "pom.xml", "go.mod", "tsconfig.json", "cargo.toml"]:
                result["manifests_detected"].append(item.name)
            if "dockerfile" in name_lower:
                result["dockerfile_found"] = True
                result["manifests_detected"].append(item.name)

        pkg_info = fetch_package_json(repo_name, token=token)
        if pkg_info:
            result["scripts"] = pkg_info.get("scripts", {})

        try:
            wf_contents = repo.get_contents(".github/workflows")
            for wf in wf_contents:
                if wf.name.endswith((".yml", ".yaml")):
                    result["workflows_found"].append(wf.name)
        except Exception:
            pass

        try:
            commits = repo.get_commits()[:5]
            for c in commits:
                result["recent_commits"].append({
                    "sha": c.sha[:7],
                    "message": c.commit.message[:120],
                    "author": c.commit.author.name if c.commit.author else "Unknown",
                    "date": str(c.commit.author.date) if c.commit.author else "",
                })
        except Exception:
            pass
    except Exception as e:
        result["error"] = str(e)

    return result


def github_agent_targeted(
    repo_name: str,
    file_paths: list,
    commits_per_file: int = 5,
    token: Optional[str] = None,
    line_map: Optional[Dict[str, int]] = None,
) -> dict:
    repo = _get_repo(repo_name, token)
    tree_paths = _get_repo_tree_paths(repo)
    result = {"repo": repo_name, "files": [], "tree_paths": tree_paths}

    seen_resolved = set()
    for raw_path in file_paths:
        resolved_path = _resolve_repo_path(repo, raw_path, tree_paths=tree_paths)
        if resolved_path in seen_resolved:
            continue
        seen_resolved.add(resolved_path)

        target_line = (line_map or {}).get(raw_path) or (line_map or {}).get(resolved_path)
        file_entry = {
            "path": resolved_path,
            "original_path": raw_path,
            "target_line": target_line,
            "current_content": None,
            "code_window": None,
            "commits": [],
            "found": False,
        }
        try:
            content_file = repo.get_contents(resolved_path)
            raw = content_file.decoded_content.decode("utf-8", errors="replace")
            file_entry["current_content"] = raw[:20000]
            file_entry["code_window"] = extract_code_window(raw, target_line=target_line)
            file_entry["found"] = True
        except Exception:
            file_entry["error"] = (
                f"File '{resolved_path}' not found in the repository — it may have "
                "moved or not yet been pushed to GitHub."
            )

        try:
            commits = repo.get_commits(path=resolved_path)[:commits_per_file]
            for c in commits:
                patch = None
                for f in c.files:
                    if f.filename == resolved_path:
                        patch = f.patch[:600] if f.patch else None
                        break
                file_entry["commits"].append({
                    "sha": c.sha[:7],
                    "message": c.commit.message[:200],
                    "date": str(c.commit.author.date),
                    "patch": patch,
                })
        except Exception:
            pass

        result["files"].append(file_entry)

    return result


def github_agent_recent(repo_name: str, limit: int = 8, token: Optional[str] = None) -> dict:
    repo = _get_repo(repo_name, token)
    commits = repo.get_commits()[:limit]

    result = {"repo": repo_name, "commits": []}
    for c in commits:
        files = []
        for f in c.files[:3]:
            files.append({
                "filename": f.filename,
                "status": f.status,
                "patch": f.patch[:250] if f.patch else None,
            })

        result["commits"].append({
            "sha": c.sha[:7],
            "message": c.commit.message,
            "author": c.commit.author.name,
            "date": str(c.commit.author.date),
            "files": files,
        })
    return result


# Alias for backward compatibility
github_agent = github_agent_recent


def _find_fallback_files(repo, tree_paths: List[str], log_text: str) -> List[str]:
    """
    When an error log doesn't explicitly mention a file path (e.g. a 1-line
    NameError or ImportError), locate entry-point files or files containing
    the quoted identifier from the error message.
    """
    candidates: List[str] = []
    tree_set = set(tree_paths)

    for entry in _ENTRY_CANDIDATES:
        if entry in tree_set:
            candidates.append(entry)

    # Also look for quoted identifiers in log_text (e.g. name 'foo' is not defined)
    identifiers = re.findall(r"['\"]([A-Za-z_][A-Za-z0-9_]{2,})['\"]", log_text)
    if identifiers and not candidates and tree_paths:
        # Pick up to 3 small source files from the root/src to inspect
        source_exts = (".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs")
        for tp in tree_paths:
            if tp.endswith(source_exts) and "/" not in tp:
                candidates.append(tp)
                if len(candidates) >= 3:
                    break

    return candidates[:3]


def run_github_investigation(
    repo_name: str,
    file_paths: Optional[List[str]] = None,
    token: Optional[str] = None,
    mcp_client: Optional[GitHubMCPClient] = None,
    error_locations: Optional[List[Dict[str, Any]]] = None,
    log_text: str = "",
) -> AgentOutput:
    """
    Main entry point for GitHub Code Investigation Agent returning standardized AgentOutput.
    Correlates stack trace / compiler error file paths with repository contents and commit history.
    Uses MCP Client if configured, or PyGithub API with graceful fallback.
    """
    evidence: List[EvidenceItem] = []
    findings: List[SpecialistFinding] = []
    token = token or os.getenv("GITHUB_TOKEN")
    client_mcp = mcp_client or GitHubMCPClient(token=token)

    integration_status = client_mcp.get_status()
    resolved_paths: List[str] = []
    files_content: Dict[str, str] = {}

    # Build line map from extracted error locations
    line_map: Dict[str, int] = {}
    for loc in (error_locations or []):
        fp = loc.get("file_path")
        ln = loc.get("line")
        if fp and ln and fp not in line_map:
            line_map[fp] = ln

    # 1. Check package.json scripts & dependencies (JS/TS projects)
    pkg_data = fetch_package_json(repo_name, token=token)
    if pkg_data:
        ev = EvidenceItem(
            source_type=EvidenceType.GITHUB_CODE,
            reference=f"{pkg_data['found_at']}:scripts",
            snippet=json.dumps(pkg_data.get("scripts", {}), indent=2),
            relevance=f"Package scripts defined in {pkg_data['found_at']}",
        )
        evidence.append(ev)
        findings.append(
            SpecialistFinding(
                category="Package Scripts Configuration",
                description=f"Repository defines scripts: {list(pkg_data.get('scripts', {}).keys())} in {pkg_data['found_at']}",
                severity=FindingSeverity.INFO,
                confidence=1.0,
                evidence_items=[ev],
            )
        )
        deps_obj = {
            "dependencies": pkg_data.get("dependencies", {}),
            "devDependencies": pkg_data.get("devDependencies", {}),
        }
        if deps_obj["dependencies"] or deps_obj["devDependencies"]:
            dep_ev = EvidenceItem(
                source_type=EvidenceType.GITHUB_CODE,
                reference=f"{pkg_data['found_at']}:dependencies",
                snippet=json.dumps(deps_obj, indent=2)[:2000],
                relevance=f"Declared Node/npm packages in {pkg_data['found_at']}",
            )
            evidence.append(dep_ev)

    # 2. Check other language manifests (requirements.txt, pyproject.toml, tsconfig.json, etc.)
    try:
        repo_obj = _get_repo(repo_name, token=token)
        tree_paths = _get_repo_tree_paths(repo_obj)
        extra_manifests = _fetch_extra_manifests(repo_obj, tree_paths=tree_paths)
        for m in extra_manifests:
            m_ev = EvidenceItem(
                source_type=EvidenceType.GITHUB_CODE,
                reference=m["path"],
                snippet=m["content"],
                relevance=f"Project manifest / configuration file {m['path']}",
            )
            evidence.append(m_ev)
            files_content[m["path"]] = m["content"]
    except Exception:
        repo_obj = None
        tree_paths = []

    # 3. If no explicit file paths were in the log, check fallback entry-point files
    effective_paths = list(file_paths or [])
    if not effective_paths and repo_obj is not None and tree_paths:
        effective_paths = _find_fallback_files(repo_obj, tree_paths, log_text)

    # 4. Inspect targeted source files and their recent commits
    if effective_paths:
        mode = "targeted" if file_paths else "entry_point"
        try:
            targeted_data = github_agent_targeted(
                repo_name,
                effective_paths,
                commits_per_file=3,
                token=token,
                line_map=line_map,
            )
            for f in targeted_data["files"]:
                if f["found"] and f["current_content"]:
                    resolved_paths.append(f["path"])
                    files_content[f["path"]] = f["current_content"]
                    line_note = f" (around line {f['target_line']})" if f.get("target_line") else ""
                    ev = EvidenceItem(
                        source_type=EvidenceType.GITHUB_CODE,
                        reference=f"{f['path']}",
                        snippet=f.get("code_window") or f["current_content"][:3500],
                        relevance=f"Source code of implicated file {f['path']}{line_note}",
                    )
                    evidence.append(ev)
                    findings.append(
                        SpecialistFinding(
                            category="Implicated Source File Inspected",
                            description=f"Retrieved source code for '{f['path']}'{line_note} from GitHub.",
                            severity=FindingSeverity.INFO,
                            confidence=0.95,
                            evidence_items=[ev],
                        )
                    )

                for c in f.get("commits", []):
                    c_ev = EvidenceItem(
                        source_type=EvidenceType.GITHUB_COMMIT,
                        reference=f"commit:{c['sha']} ({f['path']})",
                        snippet=f"Message: {c['message']}\nPatch: {c.get('patch', '') or 'N/A'}"[:800],
                        relevance=f"Recent commit modifying implicated file {f['path']}",
                    )
                    evidence.append(c_ev)
                    findings.append(
                        SpecialistFinding(
                            category="Recent File Modification",
                            description=f"Commit {c['sha']} modified {f['path']}: {c['message']}",
                            severity=FindingSeverity.HIGH,
                            confidence=0.85,
                            evidence_items=[c_ev],
                        )
                    )
        except Exception as e:
            integration_status["error"] = str(e)
    else:
        mode = "recent"
        try:
            recent_data = github_agent_recent(repo_name, limit=5, token=token)
            for c in recent_data["commits"]:
                ev = EvidenceItem(
                    source_type=EvidenceType.GITHUB_COMMIT,
                    reference=f"commit:{c['sha']}",
                    snippet=f"{c['message']} by {c['author']}"[:300],
                    relevance="Recent repository commit",
                )
                evidence.append(ev)
                findings.append(
                    SpecialistFinding(
                        category="Recent Repository Change",
                        description=f"Commit {c['sha']} by {c['author']}: {c['message']}",
                        severity=FindingSeverity.MEDIUM,
                        confidence=0.70,
                        evidence_items=[ev],
                    )
                )
        except Exception as e:
            integration_status["error"] = str(e)

    integration_status["resolved_paths"] = resolved_paths
    integration_status["files_content"] = files_content

    summary = (
        f"GitHub Code Investigation Agent inspected repository in {mode} mode. "
        f"Gathered {len(evidence)} evidence items across source files, manifests, and commits."
    )

    status = (
        AgentExecutionStatus.COMPLETED
        if evidence
        else (AgentExecutionStatus.FAILED if "error" in integration_status else AgentExecutionStatus.INSUFFICIENT_DATA)
    )

    return AgentOutput(
        agent_name="GitHub Code Investigation Agent",
        status=status,
        summary=summary,
        findings=findings,
        supporting_evidence=evidence,
        confidence_estimate=0.90 if evidence else 0.3,
        unresolved_questions=[] if evidence else ["Unable to retrieve repo data; verify token permissions."],
        recommended_next_steps=["Inspect the implicated lines in the source file and compare against the error trace."],
        integration_status=integration_status,
        error_message=integration_status.get("error"),
    )
