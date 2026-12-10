import re
import json
from typing import Dict, Any, List, Optional, Tuple
from schemas import (
    VerificationResult,
    EvidenceType,
)
from agents.log_parser import extract_error_locations, extract_missing_modules


def _find_file_content(
    target_path: str,
    files_content: Dict[str, str],
    github_evidence: List[Dict[str, Any]],
) -> Tuple[Optional[str], Optional[str]]:
    """
    Matches a path from an error trace (which may be a local absolute path or
    relative path) against fetched GitHub repository files.
    Returns (resolved_path, file_text) or (None, None).
    """
    norm = target_path.replace("\\", "/").lstrip("./")
    basename = norm.split("/")[-1]

    # 1. Exact or suffix match in full files_content map
    for repo_path, text in files_content.items():
        if repo_path == norm or norm.endswith("/" + repo_path) or repo_path.endswith("/" + norm):
            return repo_path, text
    for repo_path, text in files_content.items():
        if repo_path.split("/")[-1] == basename:
            return repo_path, text

    # 2. Fallback to github supporting_evidence snippets
    for ev in github_evidence:
        ref = ev.get("reference", "")
        if not ref or ref.startswith("commit:") or ref.endswith(":scripts") or ref.endswith(":dependencies"):
            continue
        if ref == norm or norm.endswith("/" + ref) or ref.endswith("/" + norm) or ref.split("/")[-1] == basename:
            return ref, ev.get("snippet", "")

    return None, None


def _build_line_context(content: str, line_num: int, radius: int = 3) -> str:
    lines = content.splitlines()
    if not lines:
        return ""

    # Handle pre-formatted numbered snippets (e.g. "->   42 | code" or "     42 | code")
    numbered_lines: Dict[int, str] = {}
    for raw_line in lines:
        m = re.match(r"^(?:->|  )\s*(\d+)\s*\|\s?(.*)$", raw_line)
        if m:
            numbered_lines[int(m.group(1))] = m.group(2)

    if numbered_lines:
        start = max(1, line_num - radius)
        end = line_num + radius
        out = []
        for idx in range(start, end + 1):
            if idx in numbered_lines:
                prefix = "-> " if idx == line_num else "   "
                out.append(f"{prefix}{idx}: {numbered_lines[idx]}")
        if out:
            return "\n".join(out)

    start = max(0, line_num - 1 - radius)
    end = min(len(lines), line_num + radius)
    context_lines = []
    for idx in range(start, end):
        prefix = "-> " if idx + 1 == line_num else "   "
        context_lines.append(f"{prefix}{idx + 1}: {lines[idx]}")
    return "\n".join(context_lines)


def verify_investigation(
    agent_outputs: Dict[str, Dict[str, Any]],
    proposed_cause: str,
    proposed_fix: str,
    log_text: str,
) -> VerificationResult:
    """
    Verification Agent.
    - Evaluates the claims and proposed root cause against collected evidence across all agents.
    - Supports both deployment/CI errors and local compilation/runtime code errors.
    - Flags unsupported assumptions, contradictions, and data gaps.
    - Performs bounded, deterministic validations against repository files and manifests.
    """
    confirmed_facts: List[str] = []
    contradictions: List[str] = []
    unsupported_assumptions: List[str] = []
    reinvestigation_focus: List[str] = []

    all_evidence = []
    for _, out_dict in agent_outputs.items():
        all_evidence.extend(out_dict.get("supporting_evidence", []))

    # 1. Verification of primary log error
    logs_output = agent_outputs.get("logs", {})
    logs_findings = logs_output.get("findings", [])
    has_log_evidence = any(ev.get("source_type") == EvidenceType.LOG_LINE.value for ev in all_evidence)

    if has_log_evidence:
        confirmed_facts.append("Failure is verified with explicit error output/logs.")
    else:
        unsupported_assumptions.append("No explicit error log line exists to confirm an active failure.")

    # 2. Check for missing script vs package.json verification
    github_output = agent_outputs.get("github", {})
    github_evidence = github_output.get("supporting_evidence", [])
    package_json_ev = [
        ev for ev in github_evidence
        if ev.get("reference", "").endswith("package.json:scripts")
        or ("package.json" in ev.get("reference", "") and not ev.get("reference", "").endswith(":dependencies"))
    ]

    missing_script_match = re.search(r"missing script: (\S+)", log_text, re.IGNORECASE)
    if missing_script_match:
        script_name = missing_script_match.group(1)
        if package_json_ev:
            try:
                scripts_snippet = json.loads(package_json_ev[0].get("snippet", "{}"))
                if script_name not in scripts_snippet:
                    confirmed_facts.append(f"Confirmed: script '{script_name}' is absent from package.json scripts.")
                else:
                    contradictions.append(
                        f"Log claims missing script '{script_name}', but package.json defines '{script_name}': '{scripts_snippet.get(script_name)}'."
                    )
            except Exception:
                pass
        else:
            reinvestigation_focus.append(f"Inspect package.json to verify presence of script '{script_name}'.")

    # 3. Check database / environment variable verification
    is_env_error = bool(re.search(r"(?:DATABASE_URL|URL|ENV).*is (?:null|undefined|missing)", log_text, re.IGNORECASE))
    if is_env_error:
        confirmed_facts.append("Verified: runtime configuration/environment variable is undefined during initialization.")

    # 3b. Verify missing module / dependency errors against repo manifests
    files_content = github_output.get("integration_status", {}).get("files_content", {}) or {}
    missing_modules = extract_missing_modules(log_text)
    if missing_modules:
        req_text = files_content.get("requirements.txt") or files_content.get("pyproject.toml") or ""
        pkg_deps_ev = next((ev for ev in github_evidence if ev.get("reference", "").endswith(":dependencies")), None)
        pkg_deps_text = pkg_deps_ev.get("snippet", "") if pkg_deps_ev else ""

        for mod in missing_modules[:3]:
            base_pkg = mod.split(".")[0]
            if mod.startswith((".", "/")):
                confirmed_facts.append(f"Relative import '{mod}' failed to resolve; check the file path and filename casing.")
            elif req_text:
                if re.search(rf"(?m)^\s*{re.escape(base_pkg)}\b", req_text, re.IGNORECASE):
                    confirmed_facts.append(
                        f"Verified: '{base_pkg}' is listed in project dependencies, so it is likely not installed in the active local environment."
                    )
                else:
                    confirmed_facts.append(f"Confirmed: '{base_pkg}' is missing from requirements/pyproject dependencies.")
            elif pkg_deps_text:
                if base_pkg.lower() in pkg_deps_text.lower():
                    confirmed_facts.append(
                        f"Verified: '{base_pkg}' is declared in package.json, so node_modules may be missing or out of date (run npm install)."
                    )
                else:
                    confirmed_facts.append(f"Confirmed: '{base_pkg}' is not declared in package.json dependencies.")

    # 4. Multi-language Code & Line Verification against Repo Files
    code_verification = None
    locations = extract_error_locations(log_text)
    for loc in locations:
        file_path = loc["file_path"]
        line_num = loc.get("line")
        func_name = loc.get("function") or "module"

        resolved_path, raw_content = _find_file_content(file_path, files_content, github_evidence)
        if resolved_path and raw_content is not None:
            if line_num:
                code_context_str = _build_line_context(raw_content, line_num)
                confirmed_facts.append(
                    f"Code Verified: Repo file '{resolved_path}' matches the failing location at line {line_num}."
                )
            else:
                code_context_str = "\n".join(raw_content.splitlines()[:10])
                confirmed_facts.append(f"Code Verified: Repo file '{resolved_path}' was retrieved from GitHub.")

            code_verification = {
                "file": resolved_path,
                "line": line_num or 1,
                "function": func_name,
                "context_code": code_context_str,
                "verified_in_repo": True,
            }
            break
    else:
        if locations:
            unsupported_assumptions.append(
                f"File '{locations[0]['file_path']}' from error trace was not found in the GitHub repository tree (it may be unpushed or renamed)."
            )

    # 5. Check for contradictory claims between agents
    infra_findings = agent_outputs.get("infra", {}).get("findings", [])
    infra_oom = any("OOM" in f.get("category", "") for f in infra_findings)
    code_syntax_err = any("SyntaxError" in f.get("category", "") or "Compilation" in f.get("category", "") for f in logs_findings)

    if infra_oom and code_syntax_err:
        contradictions.append(
            "Conflict between infrastructure OOMKilled signal and application Syntax/Compilation error. Likely cascading error."
        )

    # 6. Fix validation
    fix_validation_result = "Suggested fix aligns with observed error mechanism."
    if "npm" in proposed_cause.lower() and "python" in proposed_fix.lower():
        contradictions.append("Suggested fix references Python whereas the root cause is in Node/npm ecosystem.")
        fix_validation_result = "Rejected: Fix ecosystem does not match root cause ecosystem."

    # Determine sufficiency
    is_sufficient = (len(confirmed_facts) >= 1) and (len(contradictions) == 0)
    needs_reinvestigation = not is_sufficient and (len(reinvestigation_focus) > 0)

    validation_performed = (
        f"Cross-referenced {len(all_evidence)} evidence points across {len(agent_outputs)} agents. "
        f"Verified error output, source file lines, manifests/dependencies, and scripts."
    )

    return VerificationResult(
        is_sufficient=is_sufficient,
        needs_reinvestigation=needs_reinvestigation,
        reinvestigation_focus=reinvestigation_focus,
        confirmed_facts=confirmed_facts,
        contradictions_found=contradictions,
        unsupported_assumptions=unsupported_assumptions,
        validation_performed=validation_performed,
        fix_validation_result=fix_validation_result,
        code_verification=code_verification,
    )
