import os
import re
from typing import Dict, Any, List
from schemas import (
    AgentOutput,
    AgentExecutionStatus,
    SpecialistFinding,
    EvidenceItem,
    EvidenceType,
    FindingSeverity,
)
from agents.log_parser import extract_file_paths, detect_error_type


def logs_agent(log_text: str) -> AgentOutput:
    """
    Log Analysis Agent.
    - Parses deployment logs and application stack traces deterministically.
    - Extracts error lines, exception types, and file locations.
    - Distinguishes primary root errors from cascading/secondary errors.
    - Detects Kubernetes OOMKilled, CrashLoopBackOff, and npm build failures.
    - Generates evidence-backed hypotheses without treating every warning as a root cause.
    """
    lines = log_text.splitlines()
    error_lines = [
        (idx + 1, line)
        for idx, line in enumerate(lines)
        if re.search(
            r"(error|exception|fail|traceback|fatal|panic|err:|oomkilled|crashloop|"
            r"syntaxerror|indentationerror|typeerror|referenceerror|nameerror|"
            r"cannot find|can't resolve|unexpected token|error\s+ts\d+|error\[e\d+\])",
            line,
            re.IGNORECASE,
        )
    ]

    evidence: List[EvidenceItem] = []
    findings: List[SpecialistFinding] = []

    # 1. Deterministic extraction of stack traces and file paths
    extracted_paths = extract_file_paths(log_text, max_files=8)

    # 2. High-level error type detection (OOM, CrashLoop, npm, exit codes)
    error_type = detect_error_type(log_text)

    # 3. OOMKilled / CrashLoopBackOff findings
    if error_type["is_oom"]:
        exit_code_note = ""
        if 137 in error_type["exit_codes"]:
            exit_code_note = " (exit code 137 confirms OOM kill signal)"
        oom_ev = EvidenceItem(
            source_type=EvidenceType.LOG_LINE,
            reference="log:oom_signal",
            snippet=f"OOMKilled detected{exit_code_note}. Pod(s): {', '.join(error_type['pod_names']) or 'unknown'}",
            relevance="Kernel killed the container process due to memory limit breach",
        )
        evidence.append(oom_ev)
        findings.append(
            SpecialistFinding(
                category="OOMKilled — Memory Limit Exceeded",
                description=(
                    f"Container was killed by the OOM killer{exit_code_note}. "
                    "Root cause is likely a memory leak or insufficient resources.limits.memory."
                ),
                severity=FindingSeverity.CRITICAL,
                confidence=0.97,
                evidence_items=[oom_ev],
            )
        )

    if error_type["is_crashloop"]:
        cl_ev = EvidenceItem(
            source_type=EvidenceType.LOG_LINE,
            reference="log:crashloop_signal",
            snippet=f"CrashLoopBackOff detected. Pod(s): {', '.join(error_type['pod_names']) or 'unknown'}",
            relevance="Kubernetes keeps restarting the container because it exits repeatedly",
        )
        evidence.append(cl_ev)
        findings.append(
            SpecialistFinding(
                category="CrashLoopBackOff",
                description=(
                    "Pod is in CrashLoopBackOff. Container exits on every restart. "
                    "Check container exit code and logs from previous container instance."
                ),
                severity=FindingSeverity.CRITICAL,
                confidence=0.97,
                evidence_items=[cl_ev],
            )
        )

    if error_type["is_npm_failure"]:
        npm_ev = EvidenceItem(
            source_type=EvidenceType.LOG_LINE,
            reference="log:npm_failure",
            snippet="npm ERR! / ELIFECYCLE / Exit status detected — npm script failed.",
            relevance="CI/CD npm build or script step exited with non-zero status",
        )
        evidence.append(npm_ev)
        findings.append(
            SpecialistFinding(
                category="npm Build / Script Failure",
                description=(
                    "npm run script exited with error. Likely cause: TypeScript compile error, "
                    "missing env variable, or node version mismatch."
                ),
                severity=FindingSeverity.HIGH,
                confidence=0.93,
                evidence_items=[npm_ev],
            )
        )

    if error_type.get("is_compile_error"):
        comp_ev = EvidenceItem(
            source_type=EvidenceType.LOG_LINE,
            reference="log:compile_error",
            snippet="\n".join(line for _, line in error_lines[:3])[:300] or log_text[:300],
            relevance="Source code compilation or syntax error detected before/during execution",
        )
        evidence.append(comp_ev)
        findings.append(
            SpecialistFinding(
                category="Code Compilation / Syntax Error",
                description=(
                    "Source code failed to parse or compile. Check syntax, types, brackets, "
                    "or indentation at the implicated file and line number."
                ),
                severity=FindingSeverity.CRITICAL,
                confidence=0.94,
                evidence_items=[comp_ev],
            )
        )

    if error_type.get("is_dependency_error"):
        missing_mods = error_type.get("missing_modules") or []
        mods_text = ", ".join(missing_mods) if missing_mods else "unspecified module"
        dep_ev = EvidenceItem(
            source_type=EvidenceType.LOG_LINE,
            reference="log:dependency_error",
            snippet=f"Missing module(s)/package(s): {mods_text}",
            relevance="Application failed to resolve an imported module or installed package",
        )
        evidence.append(dep_ev)
        findings.append(
            SpecialistFinding(
                category="Missing Dependency / Import Error",
                description=(
                    f"Code imports or requires '{mods_text}', which could not be resolved. "
                    "Either the package is not installed/listed in dependencies, or the relative import path is wrong."
                ),
                severity=FindingSeverity.HIGH,
                confidence=0.93,
                evidence_items=[dep_ev],
            )
        )

    # 4. Extract top error lines as concrete evidence
    primary_error_line = None
    cascading_error_lines = []

    for line_no, line_content in error_lines[:15]:
        ev = EvidenceItem(
            source_type=EvidenceType.LOG_LINE,
            reference=f"log:line-{line_no}",
            snippet=line_content.strip()[:300],
            relevance="Deployment log error signature",
        )
        evidence.append(ev)

        # Distinguish primary error: usually the first explicit Exception, compiler error, or fatal error
        if not primary_error_line and re.search(
            r"(exception|fatal|panic|error:|error\s+ts\d+|cannot find|can't resolve|unexpected token)",
            line_content,
            re.IGNORECASE,
        ):
            primary_error_line = (line_no, line_content)
        else:
            cascading_error_lines.append((line_no, line_content))

    # 5. Create structured findings for stack trace errors
    if primary_error_line:
        line_no, line_content = primary_error_line
        # Detect exception type
        exc_match = re.search(r"([A-Za-z0-9_]+(?:Error|Exception)):(.*)", line_content)
        category = exc_match.group(1) if exc_match else "Application Runtime Error"
        desc = exc_match.group(2).strip() if exc_match else line_content.strip()

        findings.append(
            SpecialistFinding(
                category=category,
                description=f"Primary error identified at line {line_no}: {desc}",
                severity=FindingSeverity.CRITICAL,
                confidence=0.92,
                evidence_items=[item for item in evidence if f"line-{line_no}" in item.reference],
            )
        )

    if cascading_error_lines:
        findings.append(
            SpecialistFinding(
                category="Cascading / Secondary Failures",
                description=f"Identified {len(cascading_error_lines)} subsequent downstream errors or rollback notifications triggered after the primary failure.",
                severity=FindingSeverity.MEDIUM,
                confidence=0.75,
                evidence_items=[
                    item for item in evidence
                    if any(f"line-{lno}" in item.reference for lno, _ in cascading_error_lines[:3])
                ],
            )
        )

    if extracted_paths:
        locations = error_type.get("locations") or []
        loc_desc = ", ".join(
            f"{loc['file_path']}:{loc['line']}" if loc.get("line") else loc["file_path"]
            for loc in locations
        ) or ", ".join(extracted_paths)
        findings.append(
            SpecialistFinding(
                category="Implicated Code Locations",
                description=f"Error trace directly implicates source files: {loc_desc}",
                severity=FindingSeverity.HIGH,
                confidence=0.95,
                evidence_items=[
                    EvidenceItem(
                        source_type=EvidenceType.LOG_LINE,
                        reference="stack_trace:paths",
                        snippet=loc_desc,
                        relevance="Files and line numbers referenced directly in error output",
                    )
                ],
            )
        )

    summary = (
        f"Log Analysis Agent processed {len(lines)} lines, isolating {len(error_lines)} error signals "
        f"(category: {error_type.get('primary_category', 'general')}). "
        f"Identified {len(extracted_paths)} implicated source file(s)."
        if error_lines
        else "Log Analysis Agent processed log text but found no explicit error keywords or stack traces."
    )

    # Enrich summary with detected category tags
    tags = []
    if error_type["is_oom"]:
        tags.append("OOMKilled")
    if error_type["is_crashloop"]:
        tags.append("CrashLoopBackOff")
    if error_type["is_npm_failure"]:
        tags.append("npm build failure")
    if error_type.get("is_compile_error"):
        tags.append("Compilation/Syntax error")
    if error_type.get("is_dependency_error"):
        tags.append("Missing dependency")
    if error_type.get("is_runtime_code_error"):
        tags.append("Runtime code exception")
    if tags:
        summary += f" Detected signals: {', '.join(tags)}."

    status = AgentExecutionStatus.COMPLETED if (error_lines or findings) else AgentExecutionStatus.INSUFFICIENT_DATA

    return AgentOutput(
        agent_name="Log Analysis Agent",
        status=status,
        summary=summary,
        findings=findings,
        supporting_evidence=evidence,
        confidence_estimate=0.9 if primary_error_line or findings else 0.2,
        unresolved_questions=(
            ["Some log lines truncated in snippet; full context may contain earlier warnings."]
            if len(lines) > 500
            else []
        ),
        recommended_next_steps=[
            f"Inspect implicated files ({', '.join(extracted_paths)}) in the GitHub repository around the failing lines."
        ] if extracted_paths else [],
        integration_status={
            "total_lines": len(lines),
            "errors_found": len(error_lines),
            "paths_extracted": extracted_paths,
            "locations": error_type.get("locations", []),
            "missing_modules": error_type.get("missing_modules", []),
            "error_type": error_type,
        },
    )