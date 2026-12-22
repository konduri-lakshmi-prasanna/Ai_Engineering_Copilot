import { useState, useRef, useEffect } from "react";
import "./App.css";
import ProjectAgentResult from "./ProjectAgentResult";
import CodingWorkspace from "./CodingWorkspace";
import FormattedText from "./FormattedText";

const DEFAULT_LANGUAGES = [
  "Python",
  "Java",
  "C++",
  "C",
  "JavaScript",
  "TypeScript",
  "Go",
  "Rust",
  "C#",
  "Other",
];

const API_BASE = "http://127.0.0.1:8000";

function App() {
  // Mode: null (initial choice) | "project" (Autonomous Agent) | "coding"
  const [appMode, setAppMode] = useState(null);
  const [projectSource, setProjectSource] = useState("local"); // "local" | "github"
  const [localWorkspacePath, setLocalWorkspacePath] = useState("");
  const [localWorkspaces, setLocalWorkspaces] = useState([]);
  const [localFilter, setLocalFilter] = useState("");
  const [localDiscoverLoading, setLocalDiscoverLoading] = useState(false);
  const [pickingFolder, setPickingFolder] = useState(false);
  const [workspaceSource, setWorkspaceSource] = useState("local_folder");
  const [workspaceGitStatus, setWorkspaceGitStatus] = useState(null);
  const [runCommandOverride, setRunCommandOverride] = useState("");
  const [testCommandOverride, setTestCommandOverride] = useState("");
  const [openInVsCode, setOpenInVsCode] = useState(true);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [workspaceRuntime, setWorkspaceRuntime] = useState(null);
  const [workspacePreparing, setWorkspacePreparing] = useState(false);
  const [liveStatus, setLiveStatus] = useState("");
  const [liveSteps, setLiveSteps] = useState([]);

  const [username, setUsername] = useState("");
  const [resolvedUsername, setResolvedUsername] = useState("");
  const [repos, setRepos] = useState([]);
  const [repoFilter, setRepoFilter] = useState("");
  const [repoName, setRepoName] = useState("");
  const [repoLoading, setRepoLoading] = useState(false);
  const [repoError, setRepoError] = useState("");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);

  // OAuth state
  const [oauthToken, setOauthToken] = useState(null);
  const [oauthLoading, setOauthLoading] = useState(false);
  const [oauthError, setOauthError] = useState("");

  // Context memory for follow-up chat
  const [lastAnalysis, setLastAnalysis] = useState(null);

  // Coding / DSA mode state
  const [codingLanguages, setCodingLanguages] = useState(DEFAULT_LANGUAGES);
  const [codingLanguage, setCodingLanguage] = useState("Python");
  const [codingQuestion, setCodingQuestion] = useState("");
  const [codingUserCode, setCodingUserCode] = useState("");
  const [codingErrorOutput, setCodingErrorOutput] = useState("");
  const [codingQuestionImageData, setCodingQuestionImageData] = useState(null);
  const [codingQuestionFileName, setCodingQuestionFileName] = useState("");
  const [codingQuestionFileContent, setCodingQuestionFileContent] = useState(null);
  const [codingResult, setCodingResult] = useState(null);
  const [codingLoading, setCodingLoading] = useState(false);
  const [codingError, setCodingError] = useState("");
  const [codingMessages, setCodingMessages] = useState([]);
  const [codingFollowUp, setCodingFollowUp] = useState("");

  const textareaRef = useRef(null);
  const threadEndRef = useRef(null);
  const manualWorkspaceRef = useRef(false);
  const activeRepoRef = useRef("");

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading, liveStatus, liveSteps]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get("token");
    if (token) {
      setOauthToken(token);
      setProjectSource("github");
      setAppMode("project");
      window.history.replaceState({}, document.title, window.location.pathname);
    }
  }, []);

  useEffect(() => {
    const fetchLanguages = async () => {
      try {
        const res = await fetch(`${API_BASE}/coding/languages`);
        if (res.ok) {
          const data = await res.json();
          if (Array.isArray(data.languages) && data.languages.length > 0) {
            setCodingLanguages(data.languages);
          }
        }
      } catch {
        // Keep built-in DEFAULT_LANGUAGES fallback
      }
    };
    fetchLanguages();
  }, []);

  useEffect(() => {
    if (!oauthToken) return;

    const fetchOwnRepos = async () => {
      setOauthLoading(true);
      setOauthError("");
      setRepos([]);
      setRepoName("");
      setResolvedUsername("");

      try {
        const response = await fetch(
          `${API_BASE}/auth/repos?token=${encodeURIComponent(oauthToken)}`
        );
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.detail || `Server error: ${response.status}`);
        }
        setRepos(data);
        setResolvedUsername("your GitHub account");
        if (data.length === 1) {
          manualWorkspaceRef.current = false;
          setRepoName(data[0].full_name);
        } else if (data.length === 0) {
          setOauthError("No repositories found on your account");
        }
      } catch (err) {
        setOauthError(err.message);
      } finally {
        setOauthLoading(false);
      }
    };

    fetchOwnRepos();
  }, [oauthToken]);

  const fetchLocalWorkspaces = async () => {
    setLocalDiscoverLoading(true);
    try {
      const res = await fetch(`${API_BASE}/agent/local-workspaces`);
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.workspaces)) {
          setLocalWorkspaces(data.workspaces);
        }
      }
    } catch {
      // Non-fatal; user can still browse or type a folder path
    } finally {
      setLocalDiscoverLoading(false);
    }
  };

  useEffect(() => {
    if (appMode === "project") {
      fetchLocalWorkspaces();
    }
  }, [appMode]);

  useEffect(() => {
    activeRepoRef.current = repoName;
    if (!repoName || projectSource !== "github") {
      return;
    }
    const targetRepo = repoName;
    const autoPrepareSelectedRepo = async () => {
      if (manualWorkspaceRef.current) return;
      setWorkspacePreparing(true);
      setRepoError("");
      try {
        const res = await fetch(`${API_BASE}/agent/prepare-workspace`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            repo_name: targetRepo,
            workspace_path: null,
            github_token: oauthToken || null,
            open_in_vscode: false,
          }),
        });
        const data = await res.json();
        if (activeRepoRef.current !== targetRepo) return;
        if (res.ok) {
          if (data.workspace_path) setLocalWorkspacePath(data.workspace_path);
          if (data.workspace_source) setWorkspaceSource(data.workspace_source);
          if (data.runtime) setWorkspaceRuntime(data.runtime);
          if (data.git_status) setWorkspaceGitStatus(data.git_status);
        } else {
          setRepoError(data.detail || "Could not prepare workspace.");
        }
      } catch (err) {
        if (activeRepoRef.current === targetRepo) {
          setRepoError(err.message);
        }
      } finally {
        if (activeRepoRef.current === targetRepo) {
          setWorkspacePreparing(false);
        }
      }
    };
    autoPrepareSelectedRepo();
  }, [repoName, oauthToken, projectSource]);

  const prepareWorkspace = async (openVsCodeNow = false, overrideWsPath = null, overrideRepo = null) => {
    const ws = (overrideWsPath !== null ? overrideWsPath : localWorkspacePath).trim();
    const targetRepo =
      overrideRepo !== null ? overrideRepo : projectSource === "github" ? repoName : "";
    if (!ws && !targetRepo) return;
    setWorkspacePreparing(true);
    setRepoError("");
    try {
      const res = await fetch(`${API_BASE}/agent/prepare-workspace`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          repo_name: targetRepo || null,
          workspace_path: ws || null,
          github_token: oauthToken || null,
          open_in_vscode: openVsCodeNow,
        }),
      });
      const data = await res.json();
      if (res.ok) {
        if (data.workspace_path) setLocalWorkspacePath(data.workspace_path);
        if (data.workspace_source) setWorkspaceSource(data.workspace_source);
        if (data.runtime) setWorkspaceRuntime(data.runtime);
        if (data.git_status) setWorkspaceGitStatus(data.git_status);
      } else {
        setRepoError(data.detail || "Could not prepare workspace.");
      }
    } catch (err) {
      setRepoError(err.message);
    } finally {
      setWorkspacePreparing(false);
    }
  };

  const handleSelectLocalWorkspace = (wsPath) => {
    manualWorkspaceRef.current = true;
    activeRepoRef.current = "";
    setRepoName("");
    setRepoError("");
    setLocalWorkspacePath(wsPath);
    setWorkspaceSource("local_folder");
    setWorkspaceRuntime(null);
    setWorkspaceGitStatus(null);
    prepareWorkspace(false, wsPath, "");
  };

  const handlePickLocalFolder = async () => {
    if (pickingFolder) return;
    setPickingFolder(true);
    setRepoError("");
    try {
      const res = await fetch(`${API_BASE}/agent/pick-folder`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Could not open folder picker.");
      }
      if (!data.cancelled && data.workspace_path) {
        manualWorkspaceRef.current = true;
        activeRepoRef.current = "";
        setRepoName("");
        setLocalWorkspacePath(data.workspace_path);
        setWorkspaceSource("local_folder");
        setWorkspaceRuntime(data.runtime || null);
        setWorkspaceGitStatus(data.git_status || null);
        fetchLocalWorkspaces();
      }
    } catch (err) {
      setRepoError(err.message);
    } finally {
      setPickingFolder(false);
    }
  };

  const handleSwitchProjectSource = (source) => {
    setProjectSource(source);
    setRepoError("");
    if (source === "local") {
      activeRepoRef.current = "";
      setRepoName("");
      if (workspaceSource !== "local_folder" && workspaceSource !== "matched_local_repo") {
        manualWorkspaceRef.current = false;
        setLocalWorkspacePath("");
        setWorkspaceRuntime(null);
        setWorkspaceGitStatus(null);
      }
      fetchLocalWorkspaces();
    }
  };

  const handleSelectRepo = (selectedFullName) => {
    manualWorkspaceRef.current = false;
    setLocalWorkspacePath("");
    setWorkspaceRuntime(null);
    setWorkspaceGitStatus(null);
    setRepoName(selectedFullName);
  };

  const handleGitHubLogin = () => {
    window.location.href = `${API_BASE}/auth/login`;
  };

  const handleLogout = () => {
    manualWorkspaceRef.current = false;
    setOauthToken(null);
    setOauthError("");
    setUsername("");
    setResolvedUsername("");
    setRepos([]);
    setRepoFilter("");
    setRepoName("");
    setRepoError("");
    setLocalWorkspacePath("");
    setWorkspaceRuntime(null);
    setWorkspaceGitStatus(null);
    setRunCommandOverride("");
    setTestCommandOverride("");
  };

  const handleFetchRepos = async () => {
    const trimmed = username.trim();
    if (!trimmed) return;

    setRepoLoading(true);
    setRepoError("");
    setRepos([]);
    setRepoFilter("");
    setRepoName("");
    setResolvedUsername("");
    setLocalWorkspacePath("");
    setWorkspaceRuntime(null);

    try {
      const response = await fetch(
        `${API_BASE}/github/repos?username=${encodeURIComponent(trimmed)}`
      );
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || `Server error: ${response.status}`);
      }
      setResolvedUsername(data.username);
      setRepos(data.repos);
      if (data.repos.length === 1) {
        handleSelectRepo(data.repos[0].full_name);
      } else if (data.repos.length === 0) {
        setRepoError("No public repositories found for this user");
      }
    } catch (err) {
      setResolvedUsername("");
      setRepoError(err.message);
    } finally {
      setRepoLoading(false);
    }
  };

  const handleUsernameKeyDown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      handleFetchRepos();
    }
  };

  const autoGrow = (el) => {
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 200) + "px";
  };

  const ERROR_SIGNAL_RE = /error|exception|traceback|fail|stack trace|npm err|crashloop|oom|syntaxerror|typeerror|referenceerror|nameerror|valueerror|importerror|modulenotfounderror|attributeerror|keyerror|indexerror|indentationerror|cannot find|can't resolve|is not defined|undefined is not|unexpected token|segmentation fault|panic:|fatal:|ts\d{4}|error\[e\d+\]|exit code|enoent|econnrefused|unhandled|file ".+", line \d+|\bat .+:\d+|\.\w+\(\d+,\d+\)/i;

  const ACTION_INTENT_RE = /\b(?:fix|repair|modify|edit|update|change|add|remove|delete|refactor|create|implement|resolve|solve|build|compile|run|test)\b/i;
  const FILE_REF_RE = /\b[\w./\\-]+\.(?:py|js|jsx|ts|tsx|java|go|rs|rb|php|cs|cpp|c|json|yml|yaml|xml)\b/i;

  const looksLikeNewLog = (text) => {
    const trimmed = text.trim();
    const lineCount = trimmed.split("\n").length;
    if (lineCount >= 2 && ERROR_SIGNAL_RE.test(trimmed)) return true;

    const isPureQuestion =
      lineCount === 1 &&
      (/^(how|why|what|where|when|which|who|can|could|would|explain|clarify|summarize|describe|tell)\b/i.test(trimmed) ||
        trimmed.endsWith("?")) &&
      !ACTION_INTENT_RE.test(trimmed) &&
      !ERROR_SIGNAL_RE.test(trimmed);
    if (isPureQuestion) return false;

    if (ACTION_INTENT_RE.test(trimmed) || FILE_REF_RE.test(trimmed)) return true;

    // Also allow pasting a single-line compiler/runtime error to start a new analysis
    return /(?:Traceback \(most recent call last\)|File ".+", line \d+|(?:Syntax|Type|Reference|Name|Value|Import|ModuleNotFound|Attribute|Key|Index|Indentation|Runtime)Error:|error\s+TS\d+|error\[E\d+\]|Cannot find (?:module|package)|Can't resolve|npm ERR!)/i.test(trimmed);
  };

  const handleNewAnalysis = () => {
    setLastAnalysis(null);
    setMessages([]);
    setLiveStatus("");
    setLiveSteps([]);
  };

  const handleResetCoding = () => {
    setCodingQuestion("");
    setCodingUserCode("");
    setCodingErrorOutput("");
    setCodingQuestionImageData(null);
    setCodingQuestionFileName("");
    setCodingQuestionFileContent(null);
    setCodingResult(null);
    setCodingError("");
    setCodingMessages([]);
    setCodingFollowUp("");
  };

  const handleAnalyzeCoding = async () => {
    const hasQuestionInput = Boolean(
      codingQuestion.trim() || codingQuestionImageData || codingQuestionFileContent
    );
    if (!hasQuestionInput || codingLoading) return;
    setCodingLoading(true);
    setCodingError("");
    setCodingMessages([]);

    try {
      const response = await fetch(`${API_BASE}/coding/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          language: codingLanguage,
          question: codingQuestion,
          user_code: codingUserCode,
          error_output: codingErrorOutput,
          question_image_data: codingQuestionImageData,
          question_file_name: codingQuestionFileName || null,
          question_file_content: codingQuestionFileContent,
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || `Server error: ${response.status}`);
      }
      if (!codingQuestion.trim() && data.extracted_question) {
        setCodingQuestion(data.extracted_question);
      }
      setCodingResult(data);
    } catch (err) {
      setCodingError(err.message);
    } finally {
      setCodingLoading(false);
    }
  };

  const handleSendCodingFollowUp = async () => {
    const q = codingFollowUp.trim();
    if (!q || !codingResult || codingLoading) return;

    setCodingMessages((prev) => [...prev, { role: "user", content: q }]);
    setCodingFollowUp("");
    setCodingLoading(true);

    try {
      const response = await fetch(`${API_BASE}/coding/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          language: codingLanguage,
          question: codingQuestion,
          user_code: codingUserCode,
          analysis_context: codingResult,
          follow_up_question: q,
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || `Server error: ${response.status}`);
      }
      setCodingMessages((prev) => [
        ...prev,
        { role: "assistant", type: "chat", content: data.answer },
      ]);
    } catch (err) {
      setCodingMessages((prev) => [
        ...prev,
        { role: "assistant", type: "error", content: err.message },
      ]);
    } finally {
      setCodingLoading(false);
    }
  };

  const hasTargetProject =
    projectSource === "local"
      ? Boolean(localWorkspacePath.trim())
      : Boolean(localWorkspacePath.trim() || repoName);

  const handleSend = async () => {
    const text = input.trim();
    if (!text || !hasTargetProject || loading) return;

    const effectiveRepoName = projectSource === "github" ? repoName || null : null;

    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setInput("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    setLoading(true);

    const isFollowUp = lastAnalysis && !looksLikeNewLog(text);

    if (isFollowUp) {
      try {
        const response = await fetch(`${API_BASE}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            repo_name: effectiveRepoName || "",
            context: lastAnalysis,
            question: text,
          }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || `Server error: ${response.status}`);

        setMessages((prev) => [
          ...prev,
          { role: "assistant", type: "chat", content: data.answer },
        ]);
      } catch (err) {
        setMessages((prev) => [
          ...prev,
          { role: "assistant", type: "error", content: err.message },
        ]);
      } finally {
        setLoading(false);
      }
      return;
    }

    setLiveStatus("Reading your local project files and diagnosing the error...");
    setLiveSteps([{ tag: "READ", text: "Scanning local workspace files and error trace..." }]);

    const pushStep = (tag, textValue) => {
      setLiveSteps((prev) => {
        const last = prev[prev.length - 1];
        if (last && last.tag === tag && last.text === textValue) return prev;
        return [...prev.slice(-6), { tag, text: textValue }];
      });
    };

    try {
      const response = await fetch(`${API_BASE}/agent/run/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_path: localWorkspacePath.trim() || null,
          repo_name: effectiveRepoName,
          error_text: text,
          run_command: runCommandOverride.trim() || null,
          test_command: testCommandOverride.trim() || null,
          max_iterations: 4,
          auto_apply: true,
          open_in_vscode: openInVsCode,
          github_token: oauthToken || null,
        }),
      });

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.detail || `Server error: ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let completedResult = null;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";

        for (const frame of frames) {
          for (const line of frame.split("\n")) {
            if (!line.startsWith("data: ")) continue;
            const raw = line.slice(6).trim();
            if (!raw) continue;
            const evt = JSON.parse(raw);

            if (evt.type === "start") {
              if (evt.workspace_path) setLocalWorkspacePath(evt.workspace_path);
              if (evt.workspace_source) setWorkspaceSource(evt.workspace_source);
              if (evt.detected_runtime) setWorkspaceRuntime(evt.detected_runtime);
              setLiveStatus("Investigating your local project files...");
              pushStep("INIT", `Using local ${evt.detected_runtime?.language || "project"} folder`);
            } else if (evt.type === "agent_phase") {
              if (evt.phase === "investigate") {
                setLiveStatus("Investigating where the error happens...");
                pushStep("READ", evt.message || "Inspecting implicated source files...");
              } else if (evt.phase === "edit" || evt.phase === "repair") {
                setLiveStatus("Editing the source code to fix the error...");
              } else if (evt.phase === "run_and_test") {
                setLiveStatus("Verifying the fix compiles and passes checks...");
              } else if (evt.phase === "explain") {
                setLiveStatus("Preparing simple explanations for every change...");
              }
            } else if (evt.type === "file_modified") {
              const mod = evt.modification;
              setLiveStatus(`Updated ${mod.file_path} — opening in VS Code...`);
              pushStep("EDIT", `${mod.file_path} (${mod.lines_changed || "updated"})`);
            } else if (evt.type === "command_result") {
              const cr = evt.command_result;
              pushStep(cr.passed ? "PASS" : "FAIL", `${cr.command} (exit ${cr.exit_code})`);
            } else if (evt.type === "vscode_opened") {
              if (evt.opened) {
                pushStep("VSCODE", evt.message || "Opened live diff in VS Code");
              }
            } else if (evt.type === "repair_needed") {
              setLiveStatus("Found another error during verification — fixing it automatically...");
              pushStep("REPAIR", `Retrying fix (Round ${Number(evt.iteration || 1) + 1})`);
            } else if (evt.type === "completed") {
              completedResult = evt.result;
            } else if (evt.type === "error") {
              throw new Error(evt.detail || "Autonomous agent stream failed.");
            }
          }
        }
      }

      if (!completedResult) {
        throw new Error("Autonomous agent stream ended without a completed result.");
      }

      setLastAnalysis(completedResult);
      if (completedResult.workspace_path) {
        setLocalWorkspacePath(completedResult.workspace_path);
      }

      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          type: "autonomous_agent_result",
          result: completedResult,
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", type: "error", content: err.message },
      ]);
    } finally {
      setLoading(false);
      setLiveStatus("");
      setLiveSteps([]);
    }
  };

  const handleComposerKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const isConnected = Boolean(oauthToken || resolvedUsername);
  const filteredRepos = repos.filter((r) =>
    r.full_name.toLowerCase().includes(repoFilter.trim().toLowerCase())
  );
  const filteredLocalWorkspaces = localWorkspaces.filter((w) => {
    const q = localFilter.trim().toLowerCase();
    if (!q) return true;
    return (
      w.name.toLowerCase().includes(q) ||
      w.path.toLowerCase().includes(q) ||
      (w.language || "").toLowerCase().includes(q)
    );
  });

  return (
    <div className="app">
      <div className="particles" aria-hidden="true">
        {Array.from({ length: 16 }).map((_, i) => (
          <span key={i} className="particle" />
        ))}
      </div>

      <aside className="sidebar">
        <div className="sidebar__brand">
          <div className="header__mark">
            <span className="header__mark-ring" />
            <span className="header__mark-core" />
            <span className="header__mark-satellite" />
          </div>
          <div>
            <h1 className="sidebar__title">AI Engineering Copilot</h1>
            <p className="sidebar__subtitle">Autonomous AI Software Engineer</p>
          </div>
        </div>

        <div className="field">
          <label className="field__label">
            <span className="field__index">00</span> Workspace Mode
          </label>
          <div className="mode-switch">
            <button
              type="button"
              className={"mode-switch__btn" + (appMode === "project" ? " mode-switch__btn--active" : "")}
              onClick={() => setAppMode("project")}
            >
              Project Error
            </button>
            <button
              type="button"
              className={"mode-switch__btn" + (appMode === "coding" ? " mode-switch__btn--active" : "")}
              onClick={() => setAppMode("coding")}
            >
              Coding / DSA
            </button>
          </div>
        </div>

        {appMode === "coding" ? (
          <>
            <div className="field">
              <label className="field__label">
                <span className="field__index">01</span> Programming Language
              </label>
              <select
                className="coding-select"
                style={{ width: "100%" }}
                value={codingLanguage}
                onChange={(e) => setCodingLanguage(e.target.value)}
              >
                {codingLanguages.map((lang) => (
                  <option key={lang} value={lang}>
                    {lang}
                  </option>
                ))}
              </select>
            </div>

            <div className="field" style={{ marginTop: "auto" }}>
              <label className="field__label">
                <span className="field__index">02</span> What You Get
              </label>
              <div style={{
                padding: "10px 12px",
                borderRadius: "8px",
                background: "rgba(255,255,255,0.03)",
                border: "1px solid rgba(255,255,255,0.06)",
                fontSize: "12px",
                color: "#8b93ab",
                lineHeight: 1.6,
              }}>
                <div>• Bug &amp; edge-case check on your code</div>
                <div>• Corrected version of your approach</div>
                <div>• Optimal solution in {codingLanguage}</div>
                <div>• Time &amp; space complexity breakdown</div>
                <div>• Follow-up Q&amp;A in chat</div>
              </div>
            </div>

            {codingResult && (
              <button
                type="button"
                className="fetch-button fetch-button--full"
                onClick={handleResetCoding}
                style={{ marginTop: 12 }}
              >
                New problem
              </button>
            )}
          </>
        ) : appMode === "project" ? (
          <>
            <div className="field">
              <label className="field__label">
                <span className="field__index">01</span> Project Source
              </label>
              <div className="mode-switch">
                <button
                  type="button"
                  className={"mode-switch__btn" + (projectSource === "local" ? " mode-switch__btn--active" : "")}
                  onClick={() => handleSwitchProjectSource("local")}
                >
                  Local Folder
                </button>
                <button
                  type="button"
                  className={"mode-switch__btn" + (projectSource === "github" ? " mode-switch__btn--active" : "")}
                  onClick={() => handleSwitchProjectSource("github")}
                >
                  GitHub Repo
                </button>
              </div>
            </div>

            {projectSource === "local" ? (
              <div className="field field--grow">
                <div className="local-folder-header">
                  <label className="field__label" style={{ marginBottom: 0 }}>
                    <span className="field__index">02</span> Local VS Code Folder
                  </label>
                  <button
                    type="button"
                    className="local-refresh-btn"
                    onClick={fetchLocalWorkspaces}
                    disabled={localDiscoverLoading}
                  >
                    {localDiscoverLoading ? "Scanning..." : "Refresh"}
                  </button>
                </div>

                <button
                  type="button"
                  className="fetch-button fetch-button--full"
                  style={{ marginTop: 8, marginBottom: 8 }}
                  onClick={handlePickLocalFolder}
                  disabled={pickingFolder}
                >
                  {pickingFolder ? "Opening folder picker..." : "Browse Folder from Computer"}
                </button>

                {localWorkspaces.length > 0 && (
                  <>
                    {localWorkspaces.length > 4 && (
                      <input
                        className="field__input repo-search"
                        type="text"
                        value={localFilter}
                        onChange={(e) => setLocalFilter(e.target.value)}
                        placeholder="Search local projects..."
                        spellCheck={false}
                      />
                    )}
                    <div className="repo-list" style={{ marginBottom: 8 }}>
                      {filteredLocalWorkspaces.map((w) => {
                        const isActive =
                          localWorkspacePath.trim().toLowerCase() === w.path.toLowerCase();
                        return (
                          <button
                            key={w.path}
                            type="button"
                            className={
                              "repo-list__item" + (isActive ? " repo-list__item--active" : "")
                            }
                            onClick={() => handleSelectLocalWorkspace(w.path)}
                            title={w.path}
                          >
                            <span className="repo-list__name-wrap">
                              <span className="repo-list__name">{w.name}</span>
                              <span className="repo-list__sub">
                                {w.parent_label}
                                {w.language ? ` · ${w.language}` : ""}
                              </span>
                            </span>
                            {w.has_uncommitted_changes ? (
                              <span className="repo-list__badge repo-list__badge--dirty">
                                {w.uncommitted_count} unpushed
                              </span>
                            ) : w.source === "vscode_recent" ? (
                              <span className="repo-list__badge repo-list__badge--vscode">
                                VS Code
                              </span>
                            ) : null}
                          </button>
                        );
                      })}
                      {filteredLocalWorkspaces.length === 0 && (
                        <div style={{ fontSize: "12px", color: "#8fa0be", padding: "6px" }}>
                          No local folder matches "{localFilter}".
                        </div>
                      )}
                    </div>
                  </>
                )}

                <input
                  className="field__input field__input--mono"
                  type="text"
                  value={localWorkspacePath}
                  onChange={(e) => {
                    manualWorkspaceRef.current = Boolean(e.target.value.trim());
                    activeRepoRef.current = "";
                    setRepoName("");
                    setWorkspaceSource("local_folder");
                    setLocalWorkspacePath(e.target.value);
                  }}
                  placeholder="Or paste folder path, e.g. C:\Users\you\Desktop\my-project"
                  spellCheck={false}
                />

                {localWorkspacePath.trim() && (
                  <div className="repo-status-card">
                    {workspacePreparing ? (
                      <div style={{ display: "flex", alignItems: "center", gap: "8px", color: "#5eead4" }}>
                        <span className="composer__spinner" /> Loading local folder...
                      </div>
                    ) : (
                      <>
                        <div style={{ color: "#5eead4", fontWeight: 600 }}>
                          Using Local Folder{workspaceRuntime?.language ? ` · ${workspaceRuntime.language}` : ""}
                        </div>
                        <div className="repo-status-path" title={localWorkspacePath}>
                          {localWorkspacePath}
                        </div>
                        {workspaceGitStatus?.changed_files?.length > 0 && (
                          <div style={{ color: "#fde68a", fontSize: "11px" }}>
                            Reads {workspaceGitStatus.changed_files.length} unpushed local edit(s) directly from disk
                          </div>
                        )}
                        <button
                          type="button"
                          className="coding-copy-btn"
                          style={{ justifySelf: "start" }}
                          onClick={() => prepareWorkspace(true, localWorkspacePath, "")}
                        >
                          Open Folder in VS Code
                        </button>
                      </>
                    )}
                  </div>
                )}

                {!localWorkspacePath.trim() && (
                  <button
                    type="button"
                    className="fetch-button fetch-button--full"
                    onClick={() => prepareWorkspace(true, localWorkspacePath, "")}
                    disabled={workspacePreparing || !localWorkspacePath.trim()}
                  >
                    Open Folder in VS Code
                  </button>
                )}

                {repoError && <div className="field__error">{repoError}</div>}
              </div>
            ) : (
              <>
                <div className="field">
                  {isConnected ? (
                    <div className="field__connected">
                      <span className="field__connected-status">
                        <span className="field__connected-dot" />
                        {oauthToken ? "Connected via GitHub" : <strong>{resolvedUsername}</strong>}
                      </span>
                      <button type="button" className="logout-button" onClick={handleLogout}>
                        Switch
                      </button>
                    </div>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="fetch-button fetch-button--full"
                        style={{ marginTop: 0 }}
                        onClick={handleGitHubLogin}
                      >
                        Login with GitHub
                      </button>

                      <div style={{ margin: "10px 0", opacity: 0.65, fontSize: 12, textAlign: "center" }}>
                        or enter GitHub username
                      </div>

                      <input
                        className="field__input field__input--mono"
                        type="text"
                        value={username}
                        onChange={(e) => setUsername(e.target.value)}
                        onKeyDown={handleUsernameKeyDown}
                        placeholder="e.g. octocat"
                        spellCheck={false}
                      />
                      <button
                        type="button"
                        className="fetch-button fetch-button--full"
                        onClick={handleFetchRepos}
                        disabled={repoLoading || !username.trim()}
                      >
                        {repoLoading ? "Loading repositories..." : "Load Repositories"}
                      </button>
                    </>
                  )}

                  {oauthLoading && (
                    <div className="field__resolved" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                      <span className="composer__spinner" /> Loading your repositories...
                    </div>
                  )}
                  {(oauthError || repoError) && <div className="field__error">{oauthError || repoError}</div>}
                </div>

                {repos.length > 0 && (
                  <div className="field field--grow">
                    <label className="field__label">
                      <span className="field__index">02</span> Pick Repository ({repos.length})
                    </label>
                    {repos.length > 5 && (
                      <input
                        className="field__input repo-search"
                        type="text"
                        value={repoFilter}
                        onChange={(e) => setRepoFilter(e.target.value)}
                        placeholder="Search repositories..."
                        spellCheck={false}
                      />
                    )}
                    <div className="repo-list">
                      {filteredRepos.map((r) => (
                        <button
                          key={r.full_name}
                          type="button"
                          className={
                            "repo-list__item" +
                            (r.full_name === repoName ? " repo-list__item--active" : "")
                          }
                          onClick={() => handleSelectRepo(r.full_name)}
                        >
                          <span className="repo-list__name-wrap">
                            <span className="repo-list__name">{r.full_name}</span>
                          </span>
                          {r.private && <span className="repo-list__badge">private</span>}
                        </button>
                      ))}
                      {filteredRepos.length === 0 && (
                        <div style={{ fontSize: "12px", color: "#8fa0be", padding: "6px" }}>
                          No repository matches "{repoFilter}".
                        </div>
                      )}
                    </div>

                    {(repoName || workspacePreparing) && (
                      <div className="repo-status-card">
                        {workspacePreparing ? (
                          <div style={{ display: "flex", alignItems: "center", gap: "8px", color: "#5eead4" }}>
                            <span className="composer__spinner" /> Preparing local VS Code workspace...
                          </div>
                        ) : (
                          <>
                            <div style={{ color: "#5eead4", fontWeight: 600 }}>
                              {workspaceSource === "matched_local_repo"
                                ? "Matched Local Folder"
                                : "Ready for VS Code"}
                              {workspaceRuntime?.language ? ` · ${workspaceRuntime.language}` : ""}
                            </div>
                            {localWorkspacePath && (
                              <div className="repo-status-path" title={localWorkspacePath}>
                                {localWorkspacePath}
                              </div>
                            )}
                            <button
                              type="button"
                              className="coding-copy-btn"
                              style={{ justifySelf: "start" }}
                              onClick={() => prepareWorkspace(true)}
                            >
                              Open in VS Code
                            </button>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}

            <div className="field" style={{ marginTop: "auto", marginBottom: 8 }}>
              <button
                type="button"
                className="advanced-toggle"
                onClick={() => setShowAdvanced((prev) => !prev)}
              >
                {showAdvanced ? "▾ Hide custom commands" : "▸ Custom run/test commands (optional)"}
              </button>

              {showAdvanced && (
                <div style={{ display: "grid", gap: "8px", marginTop: "8px" }}>
                  <input
                    className="field__input field__input--mono"
                    type="text"
                    value={runCommandOverride}
                    onChange={(e) => setRunCommandOverride(e.target.value)}
                    placeholder={workspaceRuntime?.suggested_run_command || "Run command (auto-detected)"}
                    spellCheck={false}
                  />
                  <input
                    className="field__input field__input--mono"
                    type="text"
                    value={testCommandOverride}
                    onChange={(e) => setTestCommandOverride(e.target.value)}
                    placeholder={workspaceRuntime?.suggested_test_command || "Test command (auto-detected)"}
                    spellCheck={false}
                  />
                  <label style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "12px", color: "#b6c2d9" }}>
                    <input
                      type="checkbox"
                      checked={openInVsCode}
                      onChange={(e) => setOpenInVsCode(e.target.checked)}
                    />
                    Auto-open VS Code diff on fix
                  </label>
                </div>
              )}
            </div>

            {messages.length > 0 && (
              <button
                type="button"
                className="fetch-button fetch-button--full"
                onClick={handleNewAnalysis}
                style={{ marginTop: 4 }}
              >
                Start New Fix
              </button>
            )}
          </>
        ) : (
          <div style={{ fontSize: "12.5px", color: "#8b93ab", lineHeight: 1.6 }}>
            Choose <strong style={{ color: "#eef1f8" }}>Project Error</strong> to auto-fix and run your VS Code project without errors, or <strong style={{ color: "#eef1f8" }}>Coding / DSA</strong> to solve coding problems.
          </div>
        )}
      </aside>

      {appMode === null ? (
        <main className="chat">
          <div className="mode-landing">
            <h2 className="mode-landing__title">What would you like help with today?</h2>
            <p className="mode-landing__subtitle">
              Pick a mode to start — you can switch between Project Error (Autonomous Agent) and Coding / DSA anytime from the sidebar.
            </p>
            <div className="mode-landing__grid">
              <button
                type="button"
                className="mode-card"
                onClick={() => setAppMode("project")}
              >
                <div className="mode-card__icon">🛠️</div>
                <div className="mode-card__title">Project Doubt / Error</div>
                <p className="mode-card__desc">
                  Select your local VS Code folder (with your unpushed code) or connect a GitHub repo, paste an error, and let the autonomous agent edit your local files, run &amp; verify tests, auto-repair errors, push verified fixes to GitHub, and explain every change clearly.
                </p>
              </button>

              <button
                type="button"
                className="mode-card"
                onClick={() => setAppMode("coding")}
              >
                <div className="mode-card__icon">🧩</div>
                <div className="mode-card__title">Coding / DSA Doubt</div>
                <p className="mode-card__desc">
                  Select your language, paste a coding question &amp; your solution, fix errors in your approach for all test cases, get the optimal answer, and learn time &amp; space complexity.
                </p>
              </button>
            </div>
          </div>
        </main>
      ) : appMode === "coding" ? (
        <CodingWorkspace
          apiBase={API_BASE}
          languages={codingLanguages}
          language={codingLanguage}
          onLanguageChange={setCodingLanguage}
          question={codingQuestion}
          onQuestionChange={setCodingQuestion}
          userCode={codingUserCode}
          onUserCodeChange={setCodingUserCode}
          errorOutput={codingErrorOutput}
          onErrorOutputChange={setCodingErrorOutput}
          questionImageData={codingQuestionImageData}
          onQuestionImageDataChange={setCodingQuestionImageData}
          questionFileName={codingQuestionFileName}
          onQuestionFileNameChange={setCodingQuestionFileName}
          questionFileContent={codingQuestionFileContent}
          onQuestionFileContentChange={setCodingQuestionFileContent}
          codingResult={codingResult}
          codingLoading={codingLoading}
          codingError={codingError}
          codingMessages={codingMessages}
          followUpInput={codingFollowUp}
          onFollowUpInputChange={setCodingFollowUp}
          onAnalyzeCoding={handleAnalyzeCoding}
          onSendCodingFollowUp={handleSendCodingFollowUp}
          onEditProblem={() => {
            setCodingResult(null);
            setCodingMessages([]);
          }}
        />
      ) : (
      <main className="chat">
        <div className="chat__thread">
          {messages.length === 0 && (
            <div className="chat__empty">
              {hasTargetProject ? (
                <>
                  <div style={{ color: "#5eead4", fontWeight: 700, fontSize: "16px", marginBottom: "6px" }}>
                    Ready to fix ({projectSource === "local" ? "Local Folder" : "GitHub Repo"}):{" "}
                    {projectSource === "local" ? localWorkspacePath.trim() : repoName || localWorkspacePath.trim()}
                  </div>
                  <div>
                    Paste your error message, compiler output, or describe what went wrong below. We'll read your local files directly (including unpushed VS Code edits), fix the issue, verify the build, and explain every change simply.
                  </div>
                </>
              ) : (
                <>
                  <div style={{ color: "#5eead4", fontWeight: 700, fontSize: "16px", marginBottom: "4px" }}>
                    Fix Project Errors &amp; Learn Step-by-Step
                  </div>
                  <div className="empty-steps">
                    <div className="empty-step">
                      <span className="empty-step__num">1</span>
                      <span>Choose your <strong>Local VS Code Folder</strong> (or connect a <strong>GitHub Repo</strong>) on the left.</span>
                    </div>
                    <div className="empty-step">
                      <span className="empty-step__num">2</span>
                      <span>Paste any error message or failing test below.</span>
                    </div>
                    <div className="empty-step">
                      <span className="empty-step__num">3</span>
                      <span>Review the live fix in VS Code with simple explanations of what changed &amp; why.</span>
                    </div>
                  </div>
                </>
              )}
            </div>
          )}

          {messages.map((m, i) =>
            m.role === "user" ? (
              <div key={i} className="bubble bubble--user">
                <div className="bubble__content">{m.content}</div>
              </div>
            ) : m.type === "chat" ? (
              <div key={i} className="bubble bubble--assistant">
                <div className="result">
                  <FormattedText text={m.content} />
                </div>
              </div>
            ) : m.type === "error" ? (
              <div key={i} className="bubble bubble--assistant">
                <div className="result result--error">
                  <div className="result__label">Could Not Repair</div>
                  <div className="result__body">{m.content}</div>
                </div>
              </div>
            ) : (
              <div key={i} className="bubble bubble--assistant">
                <ProjectAgentResult
                  apiBase={API_BASE}
                  result={m.result}
                  oauthToken={oauthToken}
                  onWorkspaceUpdated={(ws) => prepareWorkspace(false, ws)}
                />
              </div>
            )
          )}

          {loading && (
            <div className="bubble bubble--assistant">
              <div className="result live-agent-card" style={{ padding: "14px 18px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                  <span className="composer__spinner" />
                  <span style={{ fontSize: "13.5px", fontWeight: 600, color: "#5eead4" }}>
                    {liveStatus || "Investigating and fixing your project..."}
                  </span>
                </div>
                {liveSteps.length > 0 && (
                  <div className="live-agent-steps">
                    {liveSteps.map((st, idx) => (
                      <div key={idx} className="live-agent-step">
                        <span className="live-agent-step__tag">{st.tag}</span>
                        <span>{st.text}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          <div ref={threadEndRef} />
        </div>

        <div className="composer">
          <div className="composer__field-glow" />
          <div className={"composer__box" + (!hasTargetProject ? " composer__box--disabled" : "")}>
            <textarea
              ref={textareaRef}
              className="composer__input"
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                autoGrow(e.target);
              }}
              onKeyDown={handleComposerKeyDown}
              placeholder={
                hasTargetProject
                  ? lastAnalysis
                    ? "Ask a follow-up question about any modified file, or paste a new error..."
                    : "Paste an error, stack trace, or failing test output to fix in VS Code..."
                  : "Browse or choose a local VS Code folder on the left first..."
              }
              rows={1}
              disabled={!hasTargetProject}
              spellCheck={false}
            />
            <button
              type="button"
              className="composer__send"
              onClick={handleSend}
              disabled={loading || !input.trim() || !hasTargetProject}
              aria-label="Send"
            >
              {loading ? (
                <span className="composer__spinner" />
              ) : (
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none">
                  <path d="M4 12L20 4L13 20L11 13L4 12Z" fill="currentColor" />
                </svg>
              )}
            </button>
          </div>
          <div className="composer__hint">Enter to send · Shift + Enter for a new line</div>
        </div>
      </main>
      )}
    </div>
  );
}

export default App;