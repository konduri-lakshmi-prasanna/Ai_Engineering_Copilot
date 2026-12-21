"""Verified Git and GitHub synchronization tools for the Autonomous AI Software Engineer."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from github import Auth, Github

from agents.workspace_tools import resolve_workspace_path
from schemas import GitSyncRequest, GitSyncResponse

_GITHUB_HTTPS_RE = re.compile(r"^https://(?:[^@]+@)?github\.com/([^/]+/[^/]+?)(?:\.git)?/?$", re.IGNORECASE)
_GITHUB_SSH_RE = re.compile(r"^git@github\.com:([^/]+/[^/]+?)(?:\.git)?$", re.IGNORECASE)
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def prepare_local_workspace(
    repo_name: Optional[str] = None,
    workspace_path: Optional[str] = None,
    github_token: Optional[str] = None,
) -> str:
    """
    Ensures a local working directory exists for either:
    - an existing local VS Code project folder (`workspace_path`), OR
    - a connected GitHub repository (`repo_name`), cloning it into `~/ai_copilot_workspaces/<owner>__<repo>`
      if not already present locally (without ever storing auth tokens in `.git/config`).
    """
    ws = (workspace_path or "").strip()
    if ws:
        target = Path(ws).expanduser().resolve()
        if target.exists() and target.is_dir():
            return str(target)
        if not repo_name:
            raise FileNotFoundError(f"Workspace directory not found: '{workspace_path}'")
    else:
        if not repo_name or not repo_name.strip():
            raise ValueError("Provide either a local workspace_path or a GitHub repo_name.")
        slug = repo_name.strip()
        if not _REPO_SLUG_RE.match(slug):
            raise ValueError("repo_name must be in 'owner/repo' format.")
        base_dir = Path(os.getenv("COPILOT_WORKSPACES_DIR") or (Path.home() / "ai_copilot_workspaces")).expanduser().resolve()
        base_dir.mkdir(parents=True, exist_ok=True)
        target = base_dir / slug.replace("/", "__")

    slug = (repo_name or "").strip()
    if not _REPO_SLUG_RE.match(slug):
        raise ValueError("repo_name must be in 'owner/repo' format.")

    clean_url = f"https://github.com/{slug}.git"
    token = (github_token or "").strip() or os.getenv("GITHUB_TOKEN", "").strip()
    clone_url = f"https://x-access-token:{token}@github.com/{slug}.git" if token else clean_url

    if (target / ".git").exists():
        # Reuse existing local clone; pull only if clean
        status = _run_git(target, ["status", "--porcelain"])
        if status.returncode == 0 and not status.stdout.strip():
            _run_git(target, ["pull", "--ff-only"], timeout=45)
        return str(target)

    if target.exists() and any(target.iterdir()):
        return str(target)

    target.parent.mkdir(parents=True, exist_ok=True)
    clone_res = subprocess.run(
        ["git", "clone", clone_url, str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if clone_res.returncode != 0:
        err_msg = clone_res.stderr.replace(token, "***") if token else clone_res.stderr
        raise RuntimeError(f"Failed to clone '{slug}' locally: {err_msg.strip()}")

    # Scrub token from .git/config remote origin immediately
    _run_git(target, ["remote", "set-url", "origin", clean_url])
    return str(target)


def _run_git(root: Path, args: List[str], timeout: int = 30) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


def _extract_repo_slug(remote_url: str) -> Optional[str]:
    url = (remote_url or "").strip()
    m = _GITHUB_HTTPS_RE.match(url) or _GITHUB_SSH_RE.match(url)
    return m.group(1) if m else None


def get_git_status(workspace_path: str) -> Dict[str, Any]:
    """Inspects local git repository status, branch, remote origin, and modified files."""
    root = resolve_workspace_path(workspace_path)
    inside = _run_git(root, ["rev-parse", "--is-inside-work-tree"])
    if inside.returncode != 0 or inside.stdout.strip().lower() != "true":
        return {
            "is_git_repo": False,
            "current_branch": "",
            "remote_url": "",
            "repo_slug": None,
            "changed_files": [],
            "diff_summary": "",
        }

    branch_res = _run_git(root, ["rev-parse", "--abbrev-ref", "HEAD"])
    current_branch = branch_res.stdout.strip() if branch_res.returncode == 0 else ""

    remote_res = _run_git(root, ["remote", "get-url", "origin"])
    remote_url = remote_res.stdout.strip() if remote_res.returncode == 0 else ""
    repo_slug = _extract_repo_slug(remote_url)

    status_res = _run_git(root, ["status", "--porcelain"])
    changed_files: List[str] = []
    if status_res.returncode == 0:
        for line in status_res.stdout.splitlines():
            if len(line) >= 4:
                changed_files.append(line[3:].strip())

    diff_stat = _run_git(root, ["diff", "--stat"])
    return {
        "is_git_repo": True,
        "current_branch": current_branch,
        "remote_url": remote_url,
        "repo_slug": repo_slug,
        "changed_files": changed_files,
        "diff_summary": diff_stat.stdout.strip() if diff_stat.returncode == 0 else "",
    }


def sync_changes_to_github(request: GitSyncRequest) -> GitSyncResponse:
    """
    Stages, commits, pushes verified local changes to GitHub, and optionally opens a Pull Request.
    Refuses to sync when `require_verified=True` and `verified=False`.
    """
    if request.require_verified and not request.verified:
        raise ValueError(
            "Refusing to sync unverified changes to GitHub. Ensure tests/checks pass before pushing."
        )

    root = resolve_workspace_path(request.workspace_path)
    status = get_git_status(str(root))
    if not status["is_git_repo"]:
        raise ValueError(f"'{root}' is not a Git repository (run 'git init' and add an origin remote first).")

    changed_files = status["changed_files"]
    if not changed_files:
        return GitSyncResponse(
            synced=False,
            branch=status["current_branch"],
            changed_files=[],
            message="Working tree is clean; there are no modified files to commit or push.",
        )

    target_branch = (request.branch_name or "").strip() or status["current_branch"] or "main"
    if target_branch != status["current_branch"]:
        checkout_res = _run_git(root, ["checkout", "-B", target_branch])
        if checkout_res.returncode != 0:
            raise RuntimeError(f"Failed to switch to branch '{target_branch}': {checkout_res.stderr.strip()}")

    add_res = _run_git(root, ["add", "-A"])
    if add_res.returncode != 0:
        raise RuntimeError(f"git add failed: {add_res.stderr.strip()}")

    # Never accidentally stage .env secrets if untracked
    _run_git(root, ["reset", "-q", "--", ".env"])
    _run_git(root, ["reset", "-q", "--", "orchestrator/.env"])

    commit_msg = (request.commit_message or "").strip() or "fix: resolve verified error via AI Engineering Copilot"
    commit_res = _run_git(root, ["commit", "-m", commit_msg])
    if commit_res.returncode != 0:
        err_msg = commit_res.stderr.strip() or commit_res.stdout.strip()
        raise RuntimeError(f"git commit failed: {err_msg}")

    sha_res = _run_git(root, ["rev-parse", "--short", "HEAD"])
    commit_sha = sha_res.stdout.strip() if sha_res.returncode == 0 else ""

    token = (request.github_token or "").strip() or os.getenv("GITHUB_TOKEN", "").strip()
    remote_url = status["remote_url"]
    repo_slug = status["repo_slug"]

    if not remote_url:
        return GitSyncResponse(
            synced=True,
            branch=target_branch,
            commit_sha=commit_sha,
            pushed=False,
            changed_files=changed_files,
            message=f"Committed locally ({commit_sha}) on branch '{target_branch}', but no 'origin' remote is configured.",
        )

    push_target = "origin"
    if token and repo_slug and remote_url.lower().startswith("https://"):
        # Pass ephemeral authenticated URL without mutating .git/config
        push_target = f"https://x-access-token:{token}@github.com/{repo_slug}.git"

    push_res = _run_git(root, ["push", "-u", push_target, target_branch], timeout=45)
    if push_res.returncode != 0:
        sanitized_err = push_res.stderr.replace(token, "***") if token else push_res.stderr
        raise RuntimeError(f"Committed ({commit_sha}), but git push failed: {sanitized_err.strip()}")

    pr_url: Optional[str] = None
    if request.create_pr and token and repo_slug:
        try:
            gh = Github(auth=Auth.Token(token))
            gh_repo = gh.get_repo(repo_slug)
            base = (request.base_branch or "").strip() or gh_repo.default_branch or "main"
            if base != target_branch:
                pr = gh_repo.create_pull(
                    title=(request.pr_title or "").strip() or commit_msg,
                    body=(
                        "Automated verified fix generated by **AI Engineering Copilot**.\n\n"
                        f"Modified files:\n" + "\n".join(f"- `{f}`" for f in changed_files)
                    ),
                    head=target_branch,
                    base=base,
                )
                pr_url = pr.html_url
        except Exception:
            pr_url = None

    msg = f"Verified commit {commit_sha} pushed to '{target_branch}'."
    if pr_url:
        msg += f" Pull Request opened: {pr_url}"

    return GitSyncResponse(
        synced=True,
        branch=target_branch,
        commit_sha=commit_sha,
        pushed=True,
        pr_url=pr_url,
        changed_files=changed_files,
        message=msg,
    )
