export interface FileModificationExplanation {
  file_path: string;
  change_summary: string;
  why_it_works_simple: string;
  concept_takeaway: string;
  lines_changed: string;
  before_snippet: string;
  after_snippet: string;
  unified_diff: string;
  before_content: string | null;
  after_content: string;
  applied: boolean;
}

export interface CommandExecutionResult {
  command: string;
  working_dir: string;
  exit_code: number;
  passed: boolean;
  stdout: string;
  stderr: string;
  combined_output: string;
  duration_seconds: number;
  timed_out: boolean;
  error_category: string;
}

export interface AgentIterationLog {
  iteration: number;
  phase: string;
  status: string;
  message: string;
  files_inspected: string[];
  files_modified: string[];
  command_result?: CommandExecutionResult | null;
}

export interface DetectedRuntime {
  language: string;
  frameworks: string[];
  suggested_test_command: string | null;
  suggested_run_command: string | null;
  manifests: string[];
  entry_files: string[];
}

export interface GitStatusInfo {
  is_git_repo: boolean;
  current_branch: string;
  remote_url: string;
  repo_slug: string | null;
  changed_files: string[];
  diff_summary: string;
}

export interface GitSyncResult {
  synced: boolean;
  branch: string;
  commit_sha: string;
  pushed: boolean;
  pr_url?: string | null;
  changed_files: string[];
  message: string;
}

export interface AutonomousFixResult {
  run_id: string;
  workspace_path: string;
  success: boolean;
  verified: boolean;
  iterations_used: number;
  root_cause_simple: string;
  overall_summary: string;
  modifications: FileModificationExplanation[];
  command_runs: CommandExecutionResult[];
  iteration_logs: AgentIterationLog[];
  remaining_errors: string;
  detected_runtime: DetectedRuntime;
  git_ready: boolean;
  git_sync_result?: GitSyncResult | null;
}

export type StreamEvent =
  | { type: "start"; run_id: string; workspace_path: string; detected_runtime: DetectedRuntime; message: string }
  | { type: "agent_phase"; phase: string; iteration: number; message: string; files_inspected?: string[] }
  | { type: "file_modified"; iteration: number; modification: FileModificationExplanation }
  | { type: "command_result"; iteration: number; command_result: CommandExecutionResult }
  | { type: "repair_needed"; iteration: number; failed_command: string; error_output: string; message: string }
  | { type: "completed"; result: AutonomousFixResult }
  | { type: "error"; detail: string };
