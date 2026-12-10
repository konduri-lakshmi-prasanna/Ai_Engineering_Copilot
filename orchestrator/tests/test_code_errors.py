import json
import os
import sys
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agents.log_parser import (
    detect_error_type,
    extract_error_locations,
    extract_file_paths,
    extract_missing_modules,
)
from agents.logs_agent import logs_agent
from agents.github_agent import (
    _resolve_repo_path,
    extract_code_window,
    run_github_investigation,
)
from agents.verification_agent import verify_investigation
from agents.orchestrator_agent import plan_investigation, synthesize_final_report
from schemas import AgentExecutionStatus


@dataclass
class _StubTreeItem:
    path: str
    type: str = "blob"


@dataclass
class _StubTree:
    tree: list


@dataclass
class _StubContentFile:
    path: str
    _content: str

    @property
    def decoded_content(self):
        return self._content.encode("utf-8")


def test_extract_locations_typescript_and_windows_paths():
    log = (
        "src/components/Form.tsx(42,15): error TS2322: Type 'string' is not assignable to type 'number'.\n"
        '  File "C:\\Users\\alex\\my-app\\backend\\main.py", line 18, in calculate_total\n'
    )
    locs = extract_error_locations(log)
    assert any(l["file_path"] == "src/components/Form.tsx" and l["line"] == 42 for l in locs)
    assert any(l["file_path"] == "C:/Users/alex/my-app/backend/main.py" and l["line"] == 18 for l in locs)


def test_extract_locations_rust_java_cpp():
    log = (
        "--> src/main.rs:14:9\n"
        "src/Main.java:27: error: ';' expected\n"
        "src/calc.cpp:9:5: error: 'x' was not declared in this scope\n"
    )
    paths = extract_file_paths(log)
    assert "src/main.rs" in paths
    assert "src/Main.java" in paths
    assert "src/calc.cpp" in paths


def test_detect_error_type_categories():
    comp = detect_error_type("src/App.tsx(12,5): error TS2322: Type 'number' is not assignable to type 'string'.")
    assert comp["is_compile_error"] is True
    assert comp["primary_category"] == "compilation"

    dep = detect_error_type("ModuleNotFoundError: No module named 'flask'")
    assert dep["is_dependency_error"] is True
    assert dep["primary_category"] == "dependency"
    assert extract_missing_modules("ModuleNotFoundError: No module named 'flask'") == ["flask"]

    rt = detect_error_type('Traceback (most recent call last):\n  File "app.py", line 5\nTypeError: unsupported operand')
    assert rt["is_runtime_code_error"] is True
    assert rt["primary_category"] == "runtime_code"


def test_logs_agent_compilation_and_dependency():
    out = logs_agent("src/index.ts(10,3): error TS2304: Cannot find name 'userName'.")
    assert out.status == AgentExecutionStatus.COMPLETED
    categories = [f.category for f in out.findings]
    assert "Code Compilation / Syntax Error" in categories
    assert out.integration_status["locations"][0]["line"] == 10


def test_resolve_repo_path_strips_local_prefix():
    repo = MagicMock()
    repo.default_branch = "main"
    repo.get_git_tree.return_value = _StubTree(
        tree=[_StubTreeItem("backend/app.py"), _StubTreeItem("README.md")]
    )
    resolved = _resolve_repo_path(
        repo,
        "C:/Users/beginner/Desktop/my-project/backend/app.py",
        tree_paths=["backend/app.py", "README.md"],
    )
    assert resolved == "backend/app.py"


def test_extract_code_window_centers_on_target_line():
    lines = [f"x_{i} = {i}" for i in range(1, 80)]
    window = extract_code_window("\n".join(lines), target_line=55, radius=5)
    assert "->   55 | x_55 = 55" in window
    assert "x_50 = 50" in window
    assert "x_60 = 60" in window
    assert "x_1 = 1" not in window


def test_github_investigation_retrieves_failing_line_window():
    source_lines = "\n".join(f"line_{i} = {i}" for i in range(1, 70))
    mock_repo = MagicMock()
    mock_repo.default_branch = "main"
    mock_repo.get_git_tree.return_value = _StubTree(tree=[_StubTreeItem("src/app.py")])
    mock_repo.get_contents.side_effect = lambda p: (
        _StubContentFile(p, source_lines) if p == "src/app.py" else (_ for _ in ()).throw(Exception("404"))
    )
    mock_repo.get_commits.return_value = []

    with patch("agents.github_agent._get_repo", return_value=mock_repo):
        out = run_github_investigation(
            "beginner/app",
            file_paths=["C:/Users/dev/app/src/app.py"],
            error_locations=[{"file_path": "C:/Users/dev/app/src/app.py", "line": 55}],
            log_text='File "C:\\Users\\dev\\app\\src\\app.py", line 55',
        )

    assert out.status == AgentExecutionStatus.COMPLETED
    assert "src/app.py" in out.integration_status["resolved_paths"]
    code_ev = next(ev for ev in out.supporting_evidence if ev.reference == "src/app.py")
    assert "->   55 | line_55 = 55" in code_ev.snippet


def test_verification_agent_typescript_line_and_requirements():
    ts_code = "\n".join(f"const v{i} = {i};" for i in range(1, 35))
    agent_outputs = {
        "logs": {
            "findings": [{"category": "Code Compilation / Syntax Error", "description": "TS2322"}],
            "supporting_evidence": [{"source_type": "log_line", "reference": "log:1", "snippet": "error TS2322"}],
        },
        "github": {
            "supporting_evidence": [
                {"source_type": "github_code", "reference": "src/App.tsx", "snippet": ts_code},
                {"source_type": "github_code", "reference": "requirements.txt", "snippet": "fastapi\n"},
            ],
            "integration_status": {
                "files_content": {"src/App.tsx": ts_code, "requirements.txt": "fastapi\n"}
            },
        },
    }
    ver = verify_investigation(
        agent_outputs=agent_outputs,
        proposed_cause="Type mismatch in src/App.tsx",
        proposed_fix="Change type annotation",
        log_text="src/App.tsx(28,5): error TS2322: Type 'string' is not assignable to type 'number'.\nModuleNotFoundError: No module named 'flask'",
    )
    assert ver.code_verification is not None
    assert ver.code_verification["file"] == "src/App.tsx"
    assert ver.code_verification["line"] == 28
    assert "-> 28: const v28 = 28;" in ver.code_verification["context_code"]
    assert any("flask" in fact for fact in ver.confirmed_facts)


def test_orchestrator_plan_and_synthesis_preserves_code_context():
    plan = plan_investigation("beginner/proj", "SyntaxError: expected ':' at line 12")
    assert "compilation" in plan.incident_summary.lower()

    captured_prompts = []

    def fake_llm(prompt: str) -> str:
        captured_prompts.append(prompt)
        return json.dumps({
            "most_likely_root_cause": "Missing colon on line 12",
            "recommended_fix": "Add ':' at the end of def greet()",
            "why_it_works": "Python requires a colon before function blocks.",
            "preventive_measures": ["Use a linter"],
            "remaining_uncertainty": "None",
            "beginner_explanation": "In Python, colons start indented blocks.",
            "interview_questions": ["What causes a SyntaxError?"],
        })

    long_code = "def helper():\n    pass\n" * 20 + "->   42 | def greet()\n"
    agent_outputs = {
        "github": {
            "summary": "Retrieved app.py",
            "supporting_evidence": [
                {
                    "source_type": "github_code",
                    "reference": "app.py",
                    "snippet": long_code,
                    "relevance": "Implicated file",
                }
            ],
        },
        "logs": {
            "summary": "SyntaxError at line 42",
            "supporting_evidence": [
                {"source_type": "log_line", "reference": "log:line-1", "snippet": "SyntaxError: expected ':'", "relevance": "Error"}
            ],
        },
    }

    with patch("agents.orchestrator_agent.ask_groq_json", side_effect=fake_llm):
        report = synthesize_final_report("inc-1", "beginner/proj", "SyntaxError: expected ':'", agent_outputs, {})

    assert report.most_likely_root_cause == "Missing colon on line 12"
    assert captured_prompts
    assert "def greet()" in captured_prompts[0]
