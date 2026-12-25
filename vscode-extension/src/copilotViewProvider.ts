import * as crypto from "crypto";
import * as path from "path";
import * as vscode from "vscode";
import { CopilotBackendClient } from "./backendClient";
import { BeforeContentProvider } from "./beforeContentProvider";
import { AutonomousFixResult, FileModificationExplanation, StreamEvent } from "./types";

export class CopilotViewProvider implements vscode.WebviewViewProvider {
  public static readonly viewType = "aiCopilot.sidebarView";

  private view?: vscode.WebviewView;
  private lastModifications = new Map<string, FileModificationExplanation>();
  private lastResult: AutonomousFixResult | null = null;
  private readonly diffDecoration: vscode.TextEditorDecorationType;

  constructor(
    private readonly extensionUri: vscode.Uri,
    private readonly backendClient: CopilotBackendClient,
    private readonly beforeProvider: BeforeContentProvider,
    private readonly outputChannel: vscode.OutputChannel
  ) {
    this.diffDecoration = vscode.window.createTextEditorDecorationType({
      backgroundColor: new vscode.ThemeColor("diffEditor.insertedLineBackground"),
      isWholeLine: true,
      after: {
        contentText: "  ← AI Copilot fix",
        color: new vscode.ThemeColor("editorCodeLens.foreground"),
      },
    });
  }

  public dispose(): void {
    this.diffDecoration.dispose();
  }

  public resolveWebviewView(webviewView: vscode.WebviewView): void {
    this.view = webviewView;
    webviewView.webview.options = {
      enableScripts: true,
      localResourceRoots: [this.extensionUri],
    };
    webviewView.webview.html = this.renderHtml(webviewView.webview);

    webviewView.webview.onDidReceiveMessage(async (msg) => {
      switch (msg.command) {
        case "init":
        case "refreshContext":
          await this.sendWorkspaceContext();
          break;
        case "startBackend":
          await vscode.commands.executeCommand("aiCopilot.startBackend");
          setTimeout(() => void this.sendWorkspaceContext(), 2500);
          break;
        case "runFix":
          await this.handleRunFix(msg.payload);
          break;
        case "openDiff":
          await this.openDiffForFile(msg.filePath);
          break;
        case "openFile":
          await this.openLiveFile(msg.filePath);
          break;
        case "revertFile":
          await this.handleRevertFile(msg.filePath);
          break;
        case "syncGitHub":
          await this.handleGitHubSync(msg.payload);
          break;
      }
    });
  }

  public prefillError(errorText: string): void {
    this.view?.show?.(true);
    this.postMessage({ command: "prefillError", errorText });
  }

  private getWorkspacePath(): string {
    const folders = vscode.workspace.workspaceFolders;
    if (!folders || folders.length === 0) {
      throw new Error("Open a project folder in VS Code first (File -> Open Folder).");
    }
    return folders[0].uri.fsPath;
  }

  private postMessage(message: unknown): void {
    void this.view?.webview.postMessage(message);
  }

  public async sendWorkspaceContext(): Promise<void> {
    let workspacePath = "";
    try {
      workspacePath = this.getWorkspacePath();
    } catch {
      this.postMessage({
        command: "context",
        workspacePath: "",
        backendOnline: false,
        runtime: null,
        gitStatus: null,
      });
      return;
    }

    let backendOnline = false;
    let runtime = null;
    let gitStatus = null;
    try {
      await this.backendClient.checkHealth();
      backendOnline = true;
      [runtime, gitStatus] = await Promise.all([
        this.backendClient.detectRuntime(workspacePath).catch(() => null),
        this.backendClient.getGitStatus(workspacePath).catch(() => null),
      ]);
    } catch {
      backendOnline = false;
    }

    this.postMessage({
      command: "context",
      workspacePath,
      backendOnline,
      runtime,
      gitStatus,
    });
  }

  private async handleRunFix(payload: {
    errorText: string;
    runCommand?: string;
    testCommand?: string;
  }): Promise<void> {
    let workspacePath = "";
    try {
      workspacePath = this.getWorkspacePath();
    } catch (err) {
      this.postMessage({ command: "runError", detail: (err as Error).message });
      return;
    }

    const config = vscode.workspace.getConfiguration("aiCopilot");
    const maxIterations = config.get<number>("maxIterations", 4);
    const autoOpenDiff = config.get<boolean>("autoOpenDiff", true);

    this.lastModifications.clear();
    this.lastResult = null;
    this.outputChannel.clear();
    this.outputChannel.show(true);
    // Flush any unsaved VS Code editor buffers to disk so the agent sees the user's latest code
    await vscode.workspace.saveAll(false);
    this.outputChannel.appendLine(`[AI Copilot] Starting autonomous run for: ${workspacePath}`);

    try {
      const result = await this.backendClient.streamAutonomousFix(
        {
          workspace_path: workspacePath,
          error_text: payload.errorText,
          run_command: payload.runCommand?.trim() || undefined,
          test_command: payload.testCommand?.trim() || undefined,
          max_iterations: maxIterations,
          auto_apply: true,
          open_in_vscode: false,
        },
        (evt: StreamEvent) => {
          this.postMessage({ command: "streamEvent", event: evt });
          void this.handleSideEffectsForEvent(evt, workspacePath, autoOpenDiff);
        }
      );

      this.lastResult = result;
      this.outputChannel.appendLine(
        `[AI Copilot] Completed in ${result.iterations_used} iteration(s). Verified=${result.verified}`
      );
      await this.sendWorkspaceContext();
    } catch (err) {
      const detail = (err as Error).message;
      this.outputChannel.appendLine(`[AI Copilot] Error: ${detail}`);
      this.postMessage({ command: "runError", detail });
    }
  }

  private async handleSideEffectsForEvent(
    evt: StreamEvent,
    workspacePath: string,
    autoOpenDiff: boolean
  ): Promise<void> {
    if (evt.type === "agent_phase") {
      this.outputChannel.appendLine(`[Round ${evt.iteration} · ${evt.phase}] ${evt.message}`);
    } else if (evt.type === "file_modified") {
      const mod = evt.modification;
      this.lastModifications.set(mod.file_path, mod);
      this.beforeProvider.setContent(mod.file_path, mod.before_content ?? "");
      this.outputChannel.appendLine(`[Edited] ${mod.file_path} (${mod.lines_changed}): ${mod.change_summary}`);

      if (autoOpenDiff) {
        await this.openDiffForFile(mod.file_path, workspacePath);
      }
      await this.highlightChangedLines(mod, workspacePath);
    } else if (evt.type === "command_result") {
      const cr = evt.command_result;
      this.outputChannel.appendLine(`\n$ ${cr.command}  ->  exit ${cr.exit_code} (${cr.duration_seconds}s)`);
      if (cr.combined_output) {
        this.outputChannel.appendLine(cr.combined_output);
      }
    } else if (evt.type === "repair_needed") {
      this.outputChannel.appendLine(`[Repair Needed] ${evt.message}`);
    }
  }

  private async openDiffForFile(filePath: string, workspaceOverride?: string): Promise<void> {
    const workspacePath = workspaceOverride || this.getWorkspacePath();
    const mod = this.lastModifications.get(filePath);
    const absPath = path.join(workspacePath, filePath);
    const afterUri = vscode.Uri.file(absPath);

    if (mod) {
      const beforeUri = this.beforeProvider.setContent(mod.file_path, mod.before_content ?? "");
      const title = `${path.basename(filePath)}: Before (Broken) ↔ After (AI Fix)`;
      await vscode.commands.executeCommand("vscode.diff", beforeUri, afterUri, title, {
        preview: false,
        preserveFocus: true,
      });
    } else {
      await this.openLiveFile(filePath, workspacePath);
    }
  }

  private async openLiveFile(filePath: string, workspaceOverride?: string): Promise<void> {
    const workspacePath = workspaceOverride || this.getWorkspacePath();
    const absPath = path.join(workspacePath, filePath);
    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(absPath));
    await vscode.window.showTextDocument(doc, { preview: false, preserveFocus: true });
  }

  private async highlightChangedLines(
    mod: FileModificationExplanation,
    workspacePath: string
  ): Promise<void> {
    const absPath = path.join(workspacePath, mod.file_path);
    const targetUri = vscode.Uri.file(absPath);
    const ranges: vscode.Range[] = [];
    const matches = mod.lines_changed.matchAll(/L(\d+)-L(\d+)/g);
    for (const m of matches) {
      const start = Math.max(0, Number(m[1]) - 1);
      const end = Math.max(start, Number(m[2]) - 1);
      ranges.push(new vscode.Range(start, 0, end, 0));
    }
    if (ranges.length === 0) {
      return;
    }
    const normalizeFsPath = (p: string): string =>
      process.platform === "win32" ? path.resolve(p).toLowerCase() : path.resolve(p);
    const targetNorm = normalizeFsPath(targetUri.fsPath);
    for (const editor of vscode.window.visibleTextEditors) {
      if (normalizeFsPath(editor.document.uri.fsPath) === targetNorm) {
        editor.setDecorations(this.diffDecoration, ranges);
      }
    }
  }

  private async handleRevertFile(filePath: string): Promise<void> {
    const workspacePath = this.getWorkspacePath();
    const mod = this.lastModifications.get(filePath);
    if (!mod) {
      return;
    }
    try {
      await this.backendClient.revertFile(workspacePath, filePath, mod.before_content);
      this.outputChannel.appendLine(`[Reverted] ${filePath}`);
      this.postMessage({ command: "fileReverted", filePath });
      void vscode.window.showInformationMessage(`Reverted ${filePath} to its original state.`);
    } catch (err) {
      void vscode.window.showErrorMessage(`Could not revert ${filePath}: ${(err as Error).message}`);
    }
  }

  private async handleGitHubSync(payload: {
    commitMessage?: string;
    branchName?: string;
    createPr?: boolean;
  }): Promise<void> {
    try {
      const workspacePath = this.getWorkspacePath();
      const verified = Boolean(this.lastResult?.verified);
      const syncResult = await this.backendClient.syncToGitHub({
        workspace_path: workspacePath,
        commit_message: payload.commitMessage?.trim() || undefined,
        branch_name: payload.branchName?.trim() || undefined,
        create_pr: Boolean(payload.createPr),
        require_verified: true,
        verified,
      });
      this.postMessage({ command: "gitSyncDone", result: syncResult });
      await this.sendWorkspaceContext();
      void vscode.window.showInformationMessage(syncResult.message);
    } catch (err) {
      const detail = (err as Error).message;
      this.postMessage({ command: "gitSyncError", detail });
      void vscode.window.showErrorMessage(`GitHub sync failed: ${detail}`);
    }
  }

  private renderHtml(webview: vscode.Webview): string {
    const nonce = crypto.randomBytes(16).toString("hex");
    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';" />
  <title>AI Engineering Copilot</title>
  <style>
    :root { color-scheme: light dark; }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 12px;
      font-family: var(--vscode-font-family);
      font-size: var(--vscode-font-size);
      color: var(--vscode-foreground);
      background: var(--vscode-sideBar-background);
      line-height: 1.45;
    }
    h2, h3, p { margin: 0 0 8px 0; }
    .card {
      background: var(--vscode-editor-background);
      border: 1px solid var(--vscode-panel-border);
      border-radius: 6px;
      padding: 10px;
      margin-bottom: 10px;
    }
    .row { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
    .badge {
      display: inline-block;
      padding: 2px 7px;
      border-radius: 10px;
      font-size: 11px;
      font-weight: 600;
      background: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
    }
    .badge--ok { background: #1e7e34; color: #fff; }
    .badge--warn { background: #b26a00; color: #fff; }
    .badge--err { background: #b71c1c; color: #fff; }
    .muted { opacity: 0.78; font-size: 11.5px; }
    label { display: block; font-size: 11.5px; font-weight: 600; margin: 6px 0 4px; }
    textarea, input[type="text"] {
      width: 100%;
      padding: 7px 8px;
      border-radius: 4px;
      border: 1px solid var(--vscode-input-border);
      background: var(--vscode-input-background);
      color: var(--vscode-input-foreground);
      font-family: var(--vscode-editor-font-family);
      font-size: 12px;
      resize: vertical;
    }
    button {
      border: none;
      border-radius: 4px;
      padding: 6px 10px;
      cursor: pointer;
      font-size: 12px;
      font-weight: 600;
      background: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
    }
    button:hover:not(:disabled) { background: var(--vscode-button-hoverBackground); }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    button.secondary {
      background: var(--vscode-button-secondaryBackground);
      color: var(--vscode-button-secondaryForeground);
    }
    button.secondary:hover:not(:disabled) { background: var(--vscode-button-secondaryHoverBackground); }
    .steps { display: grid; gap: 4px; margin-top: 6px; font-size: 11.5px; }
    .step-item { display: flex; align-items: center; gap: 6px; }
    .learn-box {
      border-left: 3px solid var(--vscode-textLink-foreground);
      padding-left: 8px;
      margin: 6px 0;
    }
    .learn-title { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; opacity: 0.8; font-weight: 700; }
    pre {
      margin: 6px 0;
      padding: 7px;
      border-radius: 4px;
      background: var(--vscode-textCodeBlock-background);
      font-family: var(--vscode-editor-font-family);
      font-size: 11px;
      overflow-x: auto;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .actions { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="card">
    <div class="row">
      <strong>AI Engineering Copilot</strong>
      <span id="backendBadge" class="badge badge--warn">Checking...</span>
    </div>
    <div id="workspaceLabel" class="muted" style="margin-top:4px;">Detecting VS Code folder...</div>
    <div id="runtimeLabel" class="muted"></div>
    <div id="backendActions" class="actions hidden">
      <button id="startBackendBtn" type="button">Start Agent Backend</button>
      <button id="refreshBtn" type="button" class="secondary">Refresh</button>
    </div>
  </div>

  <div class="card">
    <label for="errorInput">1. Paste Error, Traceback, or Failing Test Output</label>
    <textarea id="errorInput" rows="5" placeholder="Paste the error here (e.g. TypeError, SyntaxError, failed pytest/npm output)..."></textarea>

    <label for="runCmd">App / Build Command (auto-detected if blank)</label>
    <input id="runCmd" type="text" placeholder="e.g. python main.py or npm run build" />

    <label for="testCmd">Test Command (auto-detected if blank)</label>
    <input id="testCmd" type="text" placeholder="e.g. pytest -v or npm test" />

    <div class="actions">
      <button id="runBtn" type="button" style="flex:1;">Fix &amp; Verify Automatically</button>
    </div>
  </div>

  <div id="progressCard" class="card hidden">
    <div class="row">
      <strong id="statusTitle">Working on fix...</strong>
      <span id="statusBadge" class="badge">Running</span>
    </div>
    <div id="statusText" class="muted" style="margin-top:4px;"></div>
  </div>

  <div id="rootCauseCard" class="card hidden">
    <div class="learn-title">What Went Wrong (Simple Explanation)</div>
    <p id="rootCauseText" style="margin-top:4px;"></p>
    <p id="overallSummaryText" class="muted"></p>
  </div>

  <div id="modsSection" class="hidden"></div>

  <div id="gitSection" class="card hidden">
    <div class="row">
      <strong>Sync Verified Fix to GitHub</strong>
      <span id="gitBranchBadge" class="badge">git</span>
    </div>
    <div id="gitRepoInfo" class="muted" style="margin-top:4px;"></div>
    <label for="commitMsg">Commit Message</label>
    <input id="commitMsg" type="text" placeholder="fix: resolve error verified by tests" />
    <label for="branchName">Branch (leave blank for current branch)</label>
    <input id="branchName" type="text" placeholder="e.g. fix/copilot-repair" />
    <label style="display:flex;align-items:center;gap:6px;font-weight:400;margin-top:6px;">
      <input id="createPrCheck" type="checkbox" /> Open Pull Request on GitHub
    </label>
    <div class="actions">
      <button id="syncBtn" type="button" style="flex:1;">Commit &amp; Push Verified Fix</button>
    </div>
    <div id="gitStatusMsg" class="muted" style="margin-top:6px;"></div>
  </div>

  <script nonce="${nonce}">
    const vscode = acquireVsCodeApi();
    const el = (id) => document.getElementById(id);

    const state = {
      modifications: {},
      verified: false,
      running: false,
    };

    function escapeHtml(str) {
      return String(str ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function setStatus(title, text, badgeClass, badgeText) {
      el("progressCard").classList.remove("hidden");
      el("statusTitle").textContent = title;
      el("statusText").textContent = text || "";
      if (badgeClass) el("statusBadge").className = badgeClass;
      if (badgeText) el("statusBadge").textContent = badgeText;
    }

    function renderModifications() {
      const container = el("modsSection");
      const items = Object.values(state.modifications);
      if (!items.length) {
        container.classList.add("hidden");
        container.innerHTML = "";
        return;
      }
      container.classList.remove("hidden");
      container.innerHTML = items.map((mod) => {
        const fp = escapeHtml(mod.file_path);
        return \`
          <div class="card">
            <div class="row">
              <strong>\${fp}</strong>
              <span class="badge">\${escapeHtml(mod.lines_changed || "edited")}</span>
            </div>
            <div class="learn-box">
              <div class="learn-title">What Changed (Short &amp; Exact)</div>
              <p>\${escapeHtml(mod.change_summary)}</p>
              <div class="learn-title">Why This Fix Works (Simple Explanation)</div>
              <p>\${escapeHtml(mod.why_it_works_simple)}</p>
              \${mod.concept_takeaway ? \`<div class="learn-title">Key Learning Takeaway</div><p class="muted">\${escapeHtml(mod.concept_takeaway)}</p>\` : ""}
            </div>
            \${mod.before_snippet ? \`<div class="learn-title">Before</div><pre>\${escapeHtml(mod.before_snippet)}</pre>\` : ""}
            \${mod.after_snippet ? \`<div class="learn-title">After</div><pre>\${escapeHtml(mod.after_snippet)}</pre>\` : ""}
            <div class="actions">
              <button type="button" data-action="diff" data-file="\${fp}">Open VS Code Diff</button>
              <button type="button" class="secondary" data-action="open" data-file="\${fp}">Open File</button>
              <button type="button" class="secondary" data-action="revert" data-file="\${fp}">Revert</button>
            </div>
          </div>
        \`;
      }).join("");
    }

    el("modsSection").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-action]");
      if (!btn) return;
      const action = btn.getAttribute("data-action");
      const filePath = btn.getAttribute("data-file");
      if (action === "diff") vscode.postMessage({ command: "openDiff", filePath });
      if (action === "open") vscode.postMessage({ command: "openFile", filePath });
      if (action === "revert") vscode.postMessage({ command: "revertFile", filePath });
    });

    el("startBackendBtn").addEventListener("click", () => vscode.postMessage({ command: "startBackend" }));
    el("refreshBtn").addEventListener("click", () => vscode.postMessage({ command: "refreshContext" }));

    el("runBtn").addEventListener("click", () => {
      const errorText = el("errorInput").value.trim();
      if (!errorText || state.running) return;
      state.running = true;
      state.verified = false;
      state.modifications = {};
      el("runBtn").disabled = true;
      el("modsSection").innerHTML = "";
      el("rootCauseCard").classList.add("hidden");
      el("gitSection").classList.add("hidden");
      setStatus("Fixing your project...", "Reading your files and locating the exact error.", "badge", "Running");

      vscode.postMessage({
        command: "runFix",
        payload: {
          errorText,
          runCommand: el("runCmd").value,
          testCommand: el("testCmd").value,
        },
      });
    });

    el("syncBtn").addEventListener("click", () => {
      el("syncBtn").disabled = true;
      el("gitStatusMsg").textContent = "Committing and pushing verified fix to GitHub...";
      vscode.postMessage({
        command: "syncGitHub",
        payload: {
          commitMessage: el("commitMsg").value,
          branchName: el("branchName").value,
          createPr: el("createPrCheck").checked,
        },
      });
    });

    window.addEventListener("message", (event) => {
      const msg = event.data;
      if (msg.command === "context") {
        const badge = el("backendBadge");
        if (msg.backendOnline) {
          badge.className = "badge badge--ok";
          badge.textContent = "Agent Ready";
          el("backendActions").classList.add("hidden");
        } else {
          badge.className = "badge badge--err";
          badge.textContent = "Backend Offline";
          el("backendActions").classList.remove("hidden");
        }
        el("workspaceLabel").textContent = msg.workspacePath
          ? "Workspace: " + msg.workspacePath
          : "No folder open in VS Code. Open a project folder first.";
        if (msg.runtime) {
          el("runtimeLabel").textContent = "Detected: " + msg.runtime.language;
          if (!el("runCmd").value && msg.runtime.suggested_run_command) {
            el("runCmd").placeholder = "Auto: " + msg.runtime.suggested_run_command;
          }
          if (!el("testCmd").value && msg.runtime.suggested_test_command) {
            el("testCmd").placeholder = "Auto: " + msg.runtime.suggested_test_command;
          }
        }
        if (msg.gitStatus && msg.gitStatus.is_git_repo) {
          el("gitBranchBadge").textContent = msg.gitStatus.current_branch || "git";
          el("gitRepoInfo").textContent = msg.gitStatus.repo_slug
            ? "GitHub repo: " + msg.gitStatus.repo_slug
            : "Local git repository (no GitHub remote detected)";
        }
      } else if (msg.command === "prefillError") {
        el("errorInput").value = msg.errorText || "";
      } else if (msg.command === "streamEvent") {
        const evt = msg.event;
        if (evt.type === "agent_phase") {
          setStatus("Fixing your project...", evt.message, "badge", "Running");
        } else if (evt.type === "file_modified") {
          const mod = evt.modification;
          state.modifications[mod.file_path] = mod;
          setStatus("Applied code fix", "Updated " + mod.file_path + " — diff opened in VS Code.", "badge", "Running");
          renderModifications();
        } else if (evt.type === "repair_needed") {
          setStatus("Repairing follow-up error...", "Detected another issue during verification and fixing it.", "badge", "Running");
        } else if (evt.type === "completed") {
          const res = evt.result;
          state.running = false;
          state.verified = Boolean(res.verified);
          el("runBtn").disabled = false;
          setStatus(
            res.verified ? "Fixed & Verified" : "Fix Applied",
            res.verified ? "Build/tests passed without errors." : "Review the changes below.",
            "badge " + (res.verified ? "badge--ok" : "badge--warn"),
            res.verified ? "Verified" : "Review"
          );

          el("rootCauseCard").classList.remove("hidden");
          el("rootCauseText").textContent = res.root_cause_simple || "";
          el("overallSummaryText").textContent = res.overall_summary || "";

          for (const mod of res.modifications || []) {
            state.modifications[mod.file_path] = mod;
          }
          renderModifications();

          if (res.git_ready) {
            el("gitSection").classList.remove("hidden");
            if (!el("commitMsg").value && res.overall_summary) {
              el("commitMsg").value = "fix: " + res.overall_summary.slice(0, 68);
            }
          }
        }
      } else if (msg.command === "runError") {
        state.running = false;
        el("runBtn").disabled = false;
        setStatus("Could not fix", msg.detail, "badge badge--err", "Failed");
      } else if (msg.command === "fileReverted") {
        delete state.modifications[msg.filePath];
        renderModifications();
        setStatus("Reverted file", "Restored " + msg.filePath + " to original code.", "badge", "Reverted");
      } else if (msg.command === "gitSyncDone") {
        el("syncBtn").disabled = false;
        el("gitStatusMsg").textContent = msg.result.message + (msg.result.pr_url ? " PR: " + msg.result.pr_url : "");
      } else if (msg.command === "gitSyncError") {
        el("syncBtn").disabled = false;
        el("gitStatusMsg").textContent = "Sync failed: " + msg.detail;
      }
    });

    vscode.postMessage({ command: "init" });
  </script>
</body>
</html>`;
  }
}
