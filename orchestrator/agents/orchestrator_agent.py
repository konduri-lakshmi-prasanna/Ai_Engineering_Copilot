import uuid
import json
from typing import Dict, Any, List
from schemas import (
    InvestigationPlan,
    IncidentReport,
    EvidenceItem,
    EvidenceType,
    VerificationResult,
)
from agents.log_parser import detect_error_type
from llm_client import ask_groq_json


def plan_investigation(repo_name: str, log_text: str) -> InvestigationPlan:
    """
    Orchestrator Agent - Planning Phase.
    Examines incident request and error signals to create a structured investigation plan.
    Supports both local code/compilation/runtime errors and deployment/infrastructure failures.
    """
    plan_id = str(uuid.uuid4())[:8]
    error_type = detect_error_type(log_text)
    primary_category = error_type.get("primary_category", "general")

    # Core specialists always inspect the repo code, error output, and docs
    specialists = ["github", "logs", "docs"]

    if any(k in log_text.lower() for k in ["workflow", "action", "exit code", "step", "ci", "build"]):
        specialists.append("cicd")

    if any(k in log_text.lower() for k in ["docker", "container", "crashloop", "oom", "port", "k8s", "pod"]):
        specialists.append("infra")

    initial_hypotheses = []
    if "missing script" in log_text.lower():
        initial_hypotheses.append("npm/yarn build command references a script not present in package.json")
    elif error_type.get("is_dependency_error"):
        mods = ", ".join(error_type.get("missing_modules") or []) or "a required package"
        initial_hypotheses.append(f"Project is missing or unable to resolve imported module/package ({mods})")
    elif error_type.get("is_compile_error"):
        initial_hypotheses.append("Source code has a syntax, type, or compilation error preventing build/startup")
    elif "database" in log_text.lower() or "connection" in log_text.lower():
        initial_hypotheses.append("Database or service connection failure due to missing environment variable or offline target")
    elif error_type.get("is_runtime_code_error"):
        initial_hypotheses.append("Application runtime exception triggered in project source code")
    else:
        initial_hypotheses.append("Execution or deployment failure detected in supplied error output")

    summary_map = {
        "compilation": f"Code compilation / syntax error investigation for repository {repo_name}",
        "dependency": f"Missing dependency / import error investigation for repository {repo_name}",
        "runtime_code": f"Runtime code exception investigation for repository {repo_name}",
        "deployment": f"Deployment failure investigation for repository {repo_name}",
        "general": f"Error investigation for repository {repo_name}",
    }

    return InvestigationPlan(
        plan_id=plan_id,
        incident_summary=summary_map.get(primary_category, f"Error investigation for repository {repo_name}"),
        required_specialists=specialists,
        initial_hypotheses=initial_hypotheses,
        focus_areas={
            "github": "Resolve implicated source files and read code around failing lines and project manifests",
            "logs": "Parse compiler/runtime error lines, stack trace locations, and primary exception",
            "docs": "Retrieve remediation documentation",
            "cicd": "Examine workflow definitions and pipeline steps",
            "infra": "Examine container environment and resource limits",
        },
    )


def synthesize_final_report(
    incident_id: str,
    repo_name: str,
    log_text: str,
    agent_outputs: Dict[str, Dict[str, Any]],
    verification_dict: Dict[str, Any],
    investigation_rounds: int = 1,
) -> IncidentReport:
    """
    Orchestrator Agent - Final Synthesis Phase.
    Combines verified facts, source code evidence, and specialist outputs into an
    actionable IncidentReport tailored for both code/compilation bugs and deployment incidents.
    """
    verification = VerificationResult(**verification_dict) if verification_dict else None
    error_type = detect_error_type(log_text)
    primary_category = error_type.get("primary_category", "general")

    # Collect all evidence items from all agents, prioritizing source code and error lines
    all_evidence: List[EvidenceItem] = []
    agent_summaries: Dict[str, str] = {}

    for agent_key, out in agent_outputs.items():
        summary = out.get("summary", "")
        agent_summaries[agent_key] = summary
        for ev in out.get("supporting_evidence", []):
            try:
                all_evidence.append(EvidenceItem(**ev) if isinstance(ev, dict) else ev)
            except Exception:
                pass

    # Prioritize GitHub source code & commits first so the LLM sees the actual user code
    prioritized_evidence = sorted(
        all_evidence,
        key=lambda ev: 0 if ev.source_type == EvidenceType.GITHUB_CODE else (1 if ev.source_type == EvidenceType.LOG_LINE else 2),
    )

    evidence_summary = []
    for ev in prioritized_evidence[:12]:
        limit = 1800 if ev.source_type == EvidenceType.GITHUB_CODE else 400
        evidence_summary.append({
            "source": ev.source_type.value,
            "reference": ev.reference,
            "snippet": ev.snippet[:limit],
            "relevance": ev.relevance,
        })

    code_verification_block = ""
    if verification and verification.code_verification:
        cv = verification.code_verification
        code_verification_block = (
            f"\nVerified Failing Code Location ({cv.get('file')} line {cv.get('line')}, in {cv.get('function')}):\n"
            f"{cv.get('context_code', '')}\n"
        )

    prompt = f"""
You are the AI Engineering Copilot synthesizing a verified diagnosis report for repository {repo_name}.
Detected error category: {primary_category}

Confirmed Facts:
{json.dumps(verification.confirmed_facts if verification else [], indent=2)}

Contradictions Found:
{json.dumps(verification.contradictions_found if verification else [], indent=2)}
{code_verification_block}
Specialist Agent Summaries:
{json.dumps(agent_summaries, indent=2)}

Retrieved Repository Code & Evidence (contains actual code from {repo_name}):
{json.dumps(evidence_summary, indent=2)}

User's Pasted Error / Log Output:
{log_text[:2500]}

Instructions:
- Handle BOTH local code/compilation/runtime errors (e.g., a beginner running or compiling their project) AND deployment/CI/CD/container failures.
- Ground your answer strictly in the retrieved repository code and the pasted error output.
- If repository source code was retrieved, reference the exact file path, line number, and code symbols you see in the evidence.
- If a file mentioned in the error was NOT found in GitHub (for example, unpushed local changes), state that honestly while still explaining the error and how to fix it.

Generate a structured report conforming strictly to the evidence:
1. most_likely_root_cause: Concrete, beginner-accessible explanation of what went wrong in the code, dependencies, or configuration (cite exact file and line if available).
2. recommended_fix: Clear, step-by-step fix. For code or compilation bugs, show the exact broken code vs. corrected code (Before -> After) or exact install/run commands.
3. why_it_works: Plain-English explanation of why this change fixes the underlying error.
4. preventive_measures: 2-3 practical habits or checks appropriate for this error type (e.g., IDE linting/type checking/virtualenvs for code errors, or CI/CD checks for deployment errors).
5. remaining_uncertainty: Any unverified details (e.g., local unpushed changes, local Python/Node version, environment variables).
6. beginner_explanation: 2-4 sentence friendly explanation of the programming or engineering concept behind this error so a beginner truly understands it.
7. interview_questions: 2 relevant technical questions related to this issue.

Respond ONLY with a JSON object in this exact schema:
{{
  "most_likely_root_cause": "...",
  "recommended_fix": "...",
  "why_it_works": "...",
  "preventive_measures": ["...", "..."],
  "remaining_uncertainty": "...",
  "beginner_explanation": "...",
  "interview_questions": ["...", "..."]
}}
"""
    try:
        raw_llm = ask_groq_json(prompt)
        parsed = json.loads(raw_llm)
    except Exception:
        logs_summary = agent_summaries.get("logs", "Error found in output.")
        is_code_issue = primary_category in ("compilation", "dependency", "runtime_code")
        parsed = {
            "most_likely_root_cause": logs_summary,
            "recommended_fix": (
                "Inspect the implicated file and line number shown in the Verification tab, fix the syntax/type/import issue, and re-run your project."
                if is_code_issue
                else "Check the primary error line and configuration files identified in the investigation."
            ),
            "why_it_works": (
                "Resolving the code, import, or syntax mismatch allows the compiler or runtime to execute your program cleanly."
                if is_code_issue
                else "Restores required environment configuration or source code compatibility."
            ),
            "preventive_measures": (
                [
                    "Enable syntax highlighting, linting, and type checking in your editor to catch errors before running.",
                    "Keep project dependencies documented in requirements.txt or package.json and use a virtual environment.",
                ]
                if is_code_issue
                else [
                    "Implement pre-commit validation and CI checks.",
                    "Ensure environment variables are checked during build time.",
                ]
            ),
            "remaining_uncertainty": "Local uncommitted changes or local runtime versions were not directly inspected.",
            "beginner_explanation": (
                "Compilation and runtime errors happen when the language parser or runtime encounters unexpected syntax, a missing import, or an invalid operation on a value."
                if is_code_issue
                else "Deployment failures typically occur when code changes introduce unmet expectations about runtime configurations or scripts."
            ),
            "interview_questions": [
                "What is the difference between a compile-time/syntax error and a runtime exception?",
                "How do you read a stack trace from top to bottom to locate the exact line in your own code?",
            ]
            if is_code_issue
            else [
                "How do you distinguish between primary and cascading deployment errors?",
                "How would you ensure database connection variables are validated before application startup?",
            ],
        }

    return IncidentReport(
        incident_id=incident_id,
        repo=repo_name,
        confirmed_facts=verification.confirmed_facts if verification else ["Error output logged."],
        most_likely_root_cause=parsed.get("most_likely_root_cause", "Root cause under review."),
        supporting_evidence=prioritized_evidence[:12],
        contradictory_or_missing_evidence=verification.contradictions_found if verification else [],
        recommended_fix=parsed.get("recommended_fix", "Consult the suggested fix instructions."),
        why_it_works=parsed.get("why_it_works", ""),
        validation_performed=verification.validation_performed if verification else "Automated evidence verification.",
        validation_result=verification.fix_validation_result if verification else "Completed.",
        preventive_measures=parsed.get("preventive_measures", []),
        remaining_uncertainty=parsed.get("remaining_uncertainty", "None reported."),
        beginner_explanation=parsed.get("beginner_explanation", ""),
        interview_questions=parsed.get("interview_questions", []),
        investigation_rounds=investigation_rounds,
        agent_summaries=agent_summaries,
    )
