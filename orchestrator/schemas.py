from enum import Enum
from typing import List, Dict, Any, Optional, TypedDict
from pydantic import BaseModel, Field, model_validator


class EvidenceType(str, Enum):
    GITHUB_CODE = "github_code"
    GITHUB_COMMIT = "github_commit"
    LOG_LINE = "log_line"
    CICD_STEP = "cicd_step"
    INFRA_EVENT = "infra_event"
    DOCUMENTATION = "documentation"


class EvidenceItem(BaseModel):
    source_type: EvidenceType
    reference: str = Field(..., description="e.g. 'sample_app/db_config.py#L8', 'commit:3a8f1b', 'log:line 14', 'workflow:deploy.yml'")
    snippet: str = Field(..., description="Excerpt or code snippet demonstrating the evidence")
    relevance: str = Field(..., description="Explanation of how this item supports or refutes an hypothesis")


class FindingSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class SpecialistFinding(BaseModel):
    category: str = Field(..., description="e.g. 'Configuration Error', 'Dependency Missing', 'Database Failure'")
    description: str = Field(..., description="Detailed description of the finding")
    severity: FindingSeverity = FindingSeverity.MEDIUM
    confidence: float = Field(0.0, ge=0.0, le=1.0, description="Estimated confidence between 0.0 and 1.0")
    evidence_items: List[EvidenceItem] = Field(default_factory=list)


class AgentExecutionStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class AgentOutput(BaseModel):
    agent_name: str
    status: AgentExecutionStatus = AgentExecutionStatus.COMPLETED
    summary: str
    findings: List[SpecialistFinding] = Field(default_factory=list)
    supporting_evidence: List[EvidenceItem] = Field(default_factory=list)
    confidence_estimate: float = Field(0.0, ge=0.0, le=1.0)
    unresolved_questions: List[str] = Field(default_factory=list)
    recommended_next_steps: List[str] = Field(default_factory=list)
    integration_status: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None


class VerificationResult(BaseModel):
    is_sufficient: bool = Field(..., description="True if evidence sufficiently confirms or refutes root cause")
    needs_reinvestigation: bool = Field(False, description="True if more evidence is needed from specialists")
    reinvestigation_focus: List[str] = Field(default_factory=list, description="Specific questions or paths for specialists to investigate")
    confirmed_facts: List[str] = Field(default_factory=list, description="Facts verified against concrete code/log evidence")
    contradictions_found: List[str] = Field(default_factory=list, description="Conflicts discovered between specialist findings")
    unsupported_assumptions: List[str] = Field(default_factory=list, description="Hypotheses lacking tangible evidence")
    validation_performed: str = Field("", description="Safe bounded validation performed")
    fix_validation_result: str = Field("", description="Whether suggested fix matches root cause mechanism")
    code_verification: Optional[Dict[str, Any]] = Field(default=None, description="Detailed code verification against repository files")


class InvestigationPlan(BaseModel):
    plan_id: str
    incident_summary: str
    required_specialists: List[str] = Field(default_factory=list, description="Agents selected: 'github', 'logs', 'cicd', 'infra', 'docs'")
    initial_hypotheses: List[str] = Field(default_factory=list)
    focus_areas: Dict[str, str] = Field(default_factory=dict)


class IncidentReport(BaseModel):
    incident_id: str
    repo: str
    confirmed_facts: List[str]
    most_likely_root_cause: str
    supporting_evidence: List[EvidenceItem]
    contradictory_or_missing_evidence: List[str]
    recommended_fix: str
    why_it_works: str
    validation_performed: str
    validation_result: str
    preventive_measures: List[str]
    remaining_uncertainty: str
    beginner_explanation: str
    interview_questions: List[str]
    investigation_rounds: int = 1
    agent_summaries: Dict[str, str] = Field(default_factory=dict)


class CopilotState(TypedDict, total=False):
    incident_id: str
    repo_name: str
    log_text: str
    github_token: str
    active_plan: Dict[str, Any]
    investigation_round: int
    max_rounds: int
    github_output: Dict[str, Any]
    logs_output: Dict[str, Any]
    cicd_output: Dict[str, Any]
    infra_output: Dict[str, Any]
    docs_output: Dict[str, Any]
    agent_outputs: Dict[str, Dict[str, Any]]
    merged_findings: List[Dict[str, Any]]
    verification: Optional[Dict[str, Any]]
    final_report: Optional[Dict[str, Any]]
    events: List[Dict[str, Any]]
    # Backwards-compatibility fields for legacy callers
    github_data: dict
    logs_data: dict
    docs_data: dict
    implicated_commits: List[Dict[str, Any]]
    root_cause: str
    fix_suggestion: str
    why_it_works: str
    beginner_explanation: str
    interview_questions: List[str]
    documentation_links: List[str]


class CodingAnalyzeRequest(BaseModel):
    language: str = Field(..., min_length=1, max_length=40, description="Programming language, e.g. Python, Java, C++")
    question: str = Field("", max_length=20_000, description="Problem statement / DSA question")
    user_code: str = Field("", max_length=100_000, description="User's current code attempt")
    error_output: str = Field("", max_length=50_000, description="Optional compiler/runtime error or failed test case")
    question_image_data: Optional[str] = Field(None, max_length=8_000_000, description="Optional base64 data URL of a question screenshot")
    question_file_name: Optional[str] = Field(None, max_length=255, description="Optional uploaded file name")
    question_file_content: Optional[str] = Field(None, max_length=2_000_000, description="Optional uploaded text or base64 document content")


class CodingExtractQuestionRequest(BaseModel):
    image_data: Optional[str] = Field(None, max_length=8_000_000)
    file_name: Optional[str] = Field(None, max_length=255)
    file_content: Optional[str] = Field(None, max_length=2_000_000)


class ComplexityBreakdown(BaseModel):
    user_approach_time: str
    user_approach_space: str
    optimal_time: str
    optimal_space: str
    explanation: str = ""


class CodingAnalysisResult(BaseModel):
    language: str
    extracted_question: str = ""
    issues_in_your_code: List[str] = Field(default_factory=list)
    corrected_user_code: str
    approach_explanation: str
    is_user_approach_optimal: bool = False
    optimal_solution_code: str
    optimal_explanation: str
    complexity: ComplexityBreakdown
    edge_cases: List[str] = Field(default_factory=list)
    dry_run: str = ""


class CodingChatRequest(BaseModel):
    language: str = Field(..., min_length=1, max_length=40)
    question: str = Field(..., min_length=1, max_length=20_000)
    user_code: str = Field("", max_length=100_000)
    analysis_context: Dict[str, Any] = Field(default_factory=dict)
    follow_up_question: str = Field(..., min_length=1, max_length=10_000)


# ─────────────────────────────────────────────────────────────────────────────
# Autonomous AI Software Engineer Agent Schemas
# ─────────────────────────────────────────────────────────────────────────────


class AgentStepPhase(str, Enum):
    INVESTIGATE = "investigate"
    EDIT = "edit"
    RUN_AND_TEST = "run_and_test"
    REPAIR = "repair"
    SYNC_GITHUB = "sync_github"
    EXPLAIN = "explain"


class FileModificationExplanation(BaseModel):
    """Captures both the exact code diff and a student-friendly explanation of a single file change."""
    file_path: str
    change_summary: str = Field(..., description="Short, accurate description of what changed in this file")
    why_it_works_simple: str = Field(..., description="In-depth yet simple, human-understandable explanation of why this fix works")
    concept_takeaway: str = Field("", description="Core programming/engineering concept a student learns from this bug and fix")
    lines_changed: str = Field("", description="Line range or hunk summary, e.g. 'lines 14-19'")
    before_snippet: str = ""
    after_snippet: str = ""
    unified_diff: str = ""
    before_content: Optional[str] = Field(None, description="Original file content before edit (for VS Code diff & revert)")
    after_content: str = Field("", description="Updated file content after edit")
    applied: bool = True


class CommandExecutionResult(BaseModel):
    command: str
    working_dir: str
    exit_code: int
    passed: bool
    stdout: str = ""
    stderr: str = ""
    combined_output: str = ""
    duration_seconds: float = 0.0
    timed_out: bool = False
    error_category: str = ""


class AgentIterationLog(BaseModel):
    iteration: int
    phase: AgentStepPhase
    status: AgentExecutionStatus = AgentExecutionStatus.COMPLETED
    message: str
    files_inspected: List[str] = Field(default_factory=list)
    files_modified: List[str] = Field(default_factory=list)
    command_result: Optional[CommandExecutionResult] = None


class AutonomousFixRequest(BaseModel):
    workspace_path: Optional[str] = Field(None, description="Absolute path to the local project open in VS Code")
    repo_name: Optional[str] = Field(None, description="Optional GitHub repo 'owner/repo' (auto-cloned locally if workspace_path is omitted)")
    error_text: str = Field(..., min_length=1, max_length=500_000, description="Pasted error message, stack trace, or test failure")
    run_command: Optional[str] = Field(None, description="Optional command to run the app/build (auto-detected if omitted)")
    test_command: Optional[str] = Field(None, description="Optional command to run automated tests (auto-detected if omitted)")
    max_iterations: int = Field(4, ge=1, le=8, description="Maximum autonomous edit-test-repair cycles")
    auto_apply: bool = Field(True, description="Write edits directly to workspace files so VS Code shows live changes")
    open_in_vscode: bool = Field(True, description="Automatically open VS Code and Before/After diff tabs for modified files")
    auto_sync_github: bool = Field(False, description="Automatically commit and push verified changes to GitHub")
    github_branch: Optional[str] = Field(None, description="Optional branch name to create/push when syncing")
    github_token: Optional[str] = Field(None, description="Optional GitHub token for push/PR")

    @model_validator(mode="after")
    def _validate_target(self) -> "AutonomousFixRequest":
        if not (self.workspace_path and self.workspace_path.strip()) and not (self.repo_name and self.repo_name.strip()):
            raise ValueError("Provide either 'workspace_path' or 'repo_name'.")
        return self


class PrepareWorkspaceRequest(BaseModel):
    repo_name: Optional[str] = Field(None, description="GitHub repository in 'owner/repo' format")
    workspace_path: Optional[str] = Field(None, description="Optional local folder path")
    github_token: Optional[str] = None
    open_in_vscode: bool = True
    modifications: Optional[List[Dict[str, Any]]] = None
    run_id: str = "latest"


class AutonomousFixResponse(BaseModel):
    run_id: str
    workspace_path: str
    workspace_source: str = "local_folder"
    repo_name: Optional[str] = None
    success: bool
    verified: bool
    iterations_used: int
    root_cause_simple: str = ""
    overall_summary: str = ""
    modifications: List[FileModificationExplanation] = Field(default_factory=list)
    command_runs: List[CommandExecutionResult] = Field(default_factory=list)
    iteration_logs: List[AgentIterationLog] = Field(default_factory=list)
    remaining_errors: str = ""
    detected_runtime: Dict[str, Any] = Field(default_factory=dict)
    git_ready: bool = False
    git_sync_result: Optional[Dict[str, Any]] = None
    vscode_opened: bool = False
    vscode_message: str = ""


class RevertFileRequest(BaseModel):
    workspace_path: str = Field(..., min_length=1)
    file_path: str = Field(..., min_length=1)
    original_content: Optional[str] = Field(None, description="Original content to restore, or null to delete a newly created file")


class GitSyncRequest(BaseModel):
    workspace_path: str = Field(..., min_length=1)
    commit_message: Optional[str] = None
    branch_name: Optional[str] = None
    create_pr: bool = False
    pr_title: Optional[str] = None
    base_branch: Optional[str] = None
    github_token: Optional[str] = None
    require_verified: bool = True
    verified: bool = False


class GitSyncResponse(BaseModel):
    synced: bool
    branch: str = ""
    commit_sha: str = ""
    pushed: bool = False
    pr_url: Optional[str] = None
    changed_files: List[str] = Field(default_factory=list)
    message: str = ""
