import { useState } from "react";
import CodeViewer from "./CodeViewer";

export function toVsCodeUri(workspacePath, relativePath = "", lineNumber = null) {
  const base = String(workspacePath || "").trim().replace(/\\/g, "/").replace(/\/+$/, "");
  if (!base) return "#";
  const rel = String(relativePath || "").trim().replace(/\\/g, "/").replace(/^\/+/, "");
  const full = rel ? `${base}/${rel}` : base;
  const prefixed = full.startsWith("/") ? full : `/${full}`;
  const lineSuffix = lineNumber && Number(lineNumber) > 0 ? `:${Number(lineNumber)}` : "";
  return `vscode://file${encodeURI(prefixed)}${lineSuffix}`;
}

function getFirstChangedLine(linesChanged) {
  const match = String(linesChanged || "").match(/L(\d+)/i);
  return match ? Number(match[1]) : null;
}

export default function ProjectAgentResult({
  apiBase,
  result,
  oauthToken,
  onWorkspaceUpdated,
}) {
  const modifications = result.modifications || [];
  const wsPath = result.workspace_path || "";

  const [expandedDiffs, setExpandedDiffs] = useState(() => {
    const initial = {};
    if (modifications.length <= 2) {
      modifications.forEach((m) => {
        initial[m.file_path] = true;
      });
    }
    return initial;
  });
  const [showRemainingError, setShowRemainingError] = useState(false);
  const [showGitSync, setShowGitSync] = useState(false);

  const [revertedFiles, setRevertedFiles] = useState({});
  const [revertError, setRevertError] = useState("");

  const [commitMsg, setCommitMsg] = useState(
    result.overall_summary ? `fix: ${result.overall_summary.slice(0, 68)}` : "fix: resolve verified error"
  );
  const [branchName, setBranchName] = useState("");
  const [createPr, setCreatePr] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState(
    result.git_sync_result?.message || ""
  );

  const toggleDiff = (filePath) => {
    setExpandedDiffs((prev) => ({ ...prev, [filePath]: !prev[filePath] }));
  };

  const handleRevert = async (mod) => {
    setRevertError("");
    try {
      const res = await fetch(`${apiBase}/agent/revert`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_path: wsPath,
          file_path: mod.file_path,
          original_content: mod.before_content,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Revert failed");
      setRevertedFiles((prev) => ({ ...prev, [mod.file_path]: true }));
      if (onWorkspaceUpdated) onWorkspaceUpdated(wsPath);
    } catch (err) {
      setRevertError(err.message);
    }
  };

  const handleOpenInVsCode = async () => {
    try {
      await fetch(`${apiBase}/agent/prepare-workspace`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_path: wsPath,
          repo_name: wsPath ? null : result.repo_name || null,
          github_token: oauthToken || null,
          open_in_vscode: true,
          modifications: modifications.map((m) => ({
            file_path: m.file_path,
            before_content: m.before_content,
          })),
          run_id: result.run_id || "latest",
        }),
      });
    } catch {
      // Non-fatal fallback
    }
  };

  const handleSyncGitHub = async () => {
    if (!result.verified || syncing) return;
    setSyncing(true);
    setSyncStatus("");
    try {
      const res = await fetch(`${apiBase}/agent/git/sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_path: wsPath,
          commit_message: commitMsg.trim() || null,
          branch_name: branchName.trim() || null,
          create_pr: createPr,
          github_token: oauthToken || null,
          require_verified: true,
          verified: Boolean(result.verified),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "GitHub sync failed");
      setSyncStatus(data.message + (data.pr_url ? ` (${data.pr_url})` : ""));
      if (onWorkspaceUpdated) onWorkspaceUpdated(wsPath);
    } catch (err) {
      setSyncStatus(`Sync failed: ${err.message}`);
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="result">
      <div className="student-result-header">
        <div className="student-result-header__info">
          <span className={"status-pill " + (result.verified ? "status-pill--ok" : "status-pill--warn")}>
            {result.verified
              ? "Fixed & Verified"
              : modifications.length > 0
                ? "Fix Applied (Check Build)"
                : "Could Not Fix"}
          </span>
          <span className="student-result-header__meta">
            {wsPath || result.repo_name}
            {result.workspace_source === "matched_local_repo"
              ? " (Matched Local Folder)"
              : result.workspace_source === "local_folder"
                ? " (Local Folder)"
                : result.workspace_source === "fresh_github_clone" || result.workspace_source === "existing_local_clone"
                  ? " (Cloned Copy — not your open VS Code folder)"
                  : ""}{" "}
            · {modifications.length} file{modifications.length === 1 ? "" : "s"} updated
            {result.vscode_opened ? " · Opened in VS Code" : ""}
          </span>
        </div>
        <div className="student-result-header__actions">
          <button type="button" className="coding-copy-btn" onClick={handleOpenInVsCode}>
            Open Diff in VS Code
          </button>
          {result.git_ready && (
            <button
              type="button"
              className="coding-copy-btn"
              onClick={() => setShowGitSync((prev) => !prev)}
            >
              {showGitSync ? "Hide GitHub Push" : "Push to GitHub"}
            </button>
          )}
        </div>
      </div>

      {showGitSync && result.git_ready && (
        <div className="coding-section-box" style={{ marginBottom: "14px" }}>
          <div className="result__label result__label--success">
            Push Verified Fix to GitHub
          </div>
          <div style={{ display: "grid", gap: "8px", marginTop: "8px" }}>
            <input
              className="field__input"
              type="text"
              value={commitMsg}
              onChange={(e) => setCommitMsg(e.target.value)}
              placeholder="Commit message"
            />
            <input
              className="field__input field__input--mono"
              type="text"
              value={branchName}
              onChange={(e) => setBranchName(e.target.value)}
              placeholder="Optional branch (leave blank for current branch)"
            />
            <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "13px", color: "#b6c2d9" }}>
              <input type="checkbox" checked={createPr} onChange={(e) => setCreatePr(e.target.checked)} />
              Open Pull Request on GitHub
            </label>
            <button
              type="button"
              className="fetch-button fetch-button--full"
              onClick={handleSyncGitHub}
              disabled={syncing}
            >
              {syncing ? "Pushing to GitHub..." : "Commit & Push Verified Changes"}
            </button>
            {syncStatus && <div style={{ fontSize: "12.5px", color: "#5eead4" }}>{syncStatus}</div>}
          </div>
        </div>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
        <div className="coding-section-box">
          <div className="result__label result__label--success">
            What Went Wrong
          </div>
          <p style={{ margin: "6px 0 4px", color: "#f1f5f9", lineHeight: 1.6 }}>
            {result.root_cause_simple}
          </p>
          {result.overall_summary && (
            <p style={{ margin: 0, color: "#b6c2d9", fontSize: "13px" }}>
              <strong>Summary:</strong> {result.overall_summary}
            </p>
          )}
        </div>

        {revertError && (
          <div className="result result--error">
            <div className="result__body">{revertError}</div>
          </div>
        )}

        {modifications.length > 0 && !result.vscode_opened && result.vscode_message && (
          <div className="coding-section-box" style={{ borderColor: "rgba(251, 191, 36, 0.35)", fontSize: "12.5px", color: "#fde68a" }}>
            {result.vscode_message}
          </div>
        )}

        {modifications.length === 0 ? (
          <div className="coding-section-box" style={{ color: "#b6c2d9" }}>
            {result.remaining_errors
              ? "No files were modified because the proposed patch could not be applied. See error details below."
              : "No source files needed editing."}
          </div>
        ) : (
          modifications.map((mod) => (
            <div key={mod.file_path} className="coding-section-box">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <strong style={{ color: "#5eead4", fontFamily: "JetBrains Mono, monospace", fontSize: "13px" }}>
                  {mod.file_path} {mod.lines_changed ? `(${mod.lines_changed})` : ""}
                </strong>
                <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                  <a
                    href={toVsCodeUri(wsPath, mod.file_path, getFirstChangedLine(mod.lines_changed))}
                    className="coding-copy-btn"
                    style={{ textDecoration: "none", display: "inline-flex", alignItems: "center" }}
                  >
                    Open in VS Code
                  </a>
                  {mod.unified_diff && (
                    <button
                      type="button"
                      className="coding-copy-btn"
                      onClick={() => toggleDiff(mod.file_path)}
                    >
                      {expandedDiffs[mod.file_path] ? "Hide Diff" : "View Diff"}
                    </button>
                  )}
                  <button
                    type="button"
                    className="coding-copy-btn"
                    onClick={() => handleRevert(mod)}
                    disabled={Boolean(revertedFiles[mod.file_path])}
                  >
                    {revertedFiles[mod.file_path] ? "Reverted" : "Revert"}
                  </button>
                </div>
              </div>

              <div style={{ marginTop: "10px", display: "grid", gap: "8px", fontSize: "13.5px", lineHeight: 1.6 }}>
                <div>
                  <div className="result__label result__label--success" style={{ marginBottom: "2px" }}>
                    What Changed
                  </div>
                  <div>{mod.change_summary}</div>
                </div>
                <div>
                  <div className="result__label result__label--success" style={{ marginBottom: "2px" }}>
                    Why This Works
                  </div>
                  <div>{mod.why_it_works_simple}</div>
                </div>
                {mod.concept_takeaway && (
                  <div className="takeaway-box">
                    <strong>Key Takeaway:</strong> {mod.concept_takeaway}
                  </div>
                )}
              </div>

              {expandedDiffs[mod.file_path] && mod.unified_diff && (
                <div style={{ marginTop: "10px" }}>
                  <CodeViewer
                    title={`Changes in ${mod.file_path}`}
                    language="diff"
                    code={mod.unified_diff}
                    maxHeight="280px"
                  />
                </div>
              )}
            </div>
          ))
        )}

        {!result.verified && result.remaining_errors && (
          <div className="coding-section-box" style={{ borderColor: "rgba(253, 164, 175, 0.35)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
              <span style={{ fontSize: "13px", color: "#fda4af", fontWeight: 600 }}>
                Automated build check could not finish cleanly
              </span>
              <button
                type="button"
                className="coding-copy-btn"
                onClick={() => setShowRemainingError((prev) => !prev)}
              >
                {showRemainingError ? "Hide Details" : "View Details"}
              </button>
            </div>
            {showRemainingError && (
              <pre style={{ margin: "10px 0 0", fontSize: "12px", color: "#f1f5f9", whiteSpace: "pre-wrap", overflowX: "auto" }}>
                {result.remaining_errors}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
