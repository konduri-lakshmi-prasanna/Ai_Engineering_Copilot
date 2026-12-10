import { useState, useRef, useEffect } from "react";
import "./App.css";
import CodingWorkspace from "./CodingWorkspace";
import FormattedText from "./FormattedText";
import CodeViewer from "./CodeViewer";

const AGENTS = [
  { id: "orchestrator", label: "Orchestrator Agent", icon: "🧠" },
  { id: "github", label: "GitHub Code Agent", icon: "🐙" },
  { id: "logs", label: "Log Analysis Agent", icon: "📋" },
  { id: "cicd", label: "CI/CD Investigation Agent", icon: "⚙️" },
  { id: "infra", label: "Infrastructure Agent", icon: "🐳" },
  { id: "docs", label: "Knowledge & Docs Agent", icon: "📚" },
  { id: "verification", label: "Verification Agent", icon: "🛡️" },
];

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
  // Mode: null (initial choice) | "project" | "coding"
  const [appMode, setAppMode] = useState(null);

  const [username, setUsername] = useState("");
  const [resolvedUsername, setResolvedUsername] = useState("");
  const [repos, setRepos] = useState([]);
  const [repoName, setRepoName] = useState("");
  const [repoLoading, setRepoLoading] = useState(false);
  const [repoError, setRepoError] = useState("");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [agentStatuses, setAgentStatuses] = useState({});
  const [activeTab, setActiveTab] = useState("report");

  // OAuth state
  const [oauthToken, setOauthToken] = useState(null);
  const [oauthLoading, setOauthLoading] = useState(false);
  const [oauthError, setOauthError] = useState("");

  // Context memory for follow-up chat
  const [lastAnalysis, setLastAnalysis] = useState(null);

  // Connected repository code snapshot
  const [repoSnapshot, setRepoSnapshot] = useState(null);
  const [snapshotLoading, setSnapshotLoading] = useState(false);

  // Code Viewer state
  const [codeFile, setCodeFile] = useState(null);        // { path, content, language, truncated }
  const [codeLoading, setCodeLoading] = useState(false);
  const [codeError, setCodeError] = useState("");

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

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading, agentStatuses]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get("token");
    if (token) {
      setOauthToken(token);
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
        if (data.length > 0) {
          setRepoName(data[0].full_name);
        } else {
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

  useEffect(() => {
    if (!repoName) {
      setRepoSnapshot(null);
      return;
    }
    const fetchRepoSnapshot = async () => {
      setSnapshotLoading(true);
      try {
        const tokenQuery = oauthToken ? `&token=${encodeURIComponent(oauthToken)}` : "";
        const res = await fetch(`${API_BASE}/github/repo/inspect?repo_name=${encodeURIComponent(repoName)}${tokenQuery}`);
        if (res.ok) {
          const data = await res.json();
          setRepoSnapshot(data);
        }
      } catch (e) {
        console.warn("Could not inspect repo code:", e);
      } finally {
        setSnapshotLoading(false);
      }
    };
    fetchRepoSnapshot();
  }, [repoName, oauthToken]);

  const handleGitHubLogin = () => {
    window.location.href = `${API_BASE}/auth/login`;
  };

  const handleLogout = () => {
    setOauthToken(null);
    setOauthError("");
    setUsername("");
    setResolvedUsername("");
    setRepos([]);
    setRepoName("");
    setRepoError("");
  };

  const handleFetchRepos = async () => {
    const trimmed = username.trim();
    if (!trimmed) return;

    setRepoLoading(true);
    setRepoError("");
    setRepos([]);
    setRepoName("");
    setResolvedUsername("");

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
      if (data.repos.length > 0) {
        setRepoName(data.repos[0].full_name);
      } else {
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

  const looksLikeNewLog = (text) => {
    const trimmed = text.trim();
    const lineCount = trimmed.split("\n").length;
    const isQuestion = lineCount === 1 && (/^(how|why|what|where|can|could|explain|show|please)\b/i.test(trimmed) || trimmed.endsWith("?"));
    if (isQuestion) return false;

    if (lineCount >= 2 && ERROR_SIGNAL_RE.test(trimmed)) return true;

    // Also allow pasting a single-line compiler/runtime error to start a new analysis
    return /(?:Traceback \(most recent call last\)|File ".+", line \d+|(?:Syntax|Type|Reference|Name|Value|Import|ModuleNotFound|Attribute|Key|Index|Indentation|Runtime)Error:|error\s+TS\d+|error\[E\d+\]|Cannot find (?:module|package)|Can't resolve|npm ERR!)/i.test(trimmed);
  };

  const handleNewAnalysis = () => {
    setLastAnalysis(null);
    setMessages([]);
    setAgentStatuses({});
    setCodeFile(null);
    setCodeError("");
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

  const fetchFileCode = async (filePath) => {
    if (!repoName || !filePath) return;
    setCodeLoading(true);
    setCodeError("");
    setCodeFile(null);
    setActiveTab("code");
    try {
      const tokenQuery = oauthToken ? `&token=${encodeURIComponent(oauthToken)}` : "";
      const res = await fetch(
        `${API_BASE}/github/repo/code?repo_name=${encodeURIComponent(repoName)}&file_path=${encodeURIComponent(filePath)}${tokenQuery}`
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
      setCodeFile({ path: data.file_path, content: data.content, language: data.language, truncated: data.truncated });
    } catch (err) {
      setCodeError(err.message);
    } finally {
      setCodeLoading(false);
    }
  };

  const handleSend = async () => {
    const text = input.trim();
    if (!text || !repoName || loading) return;

    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setInput("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    if (!lastAnalysis && !ERROR_SIGNAL_RE.test(text)) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          type: "error",
          content: "Paste a compilation error, runtime stack trace, or deployment log first. Once analyzed, you can ask follow-up questions about your code.",
        },
      ]);
      return;
    }

    setLoading(true);

    const isFollowUp = lastAnalysis && !looksLikeNewLog(text);

    if (isFollowUp) {
      try {
        const response = await fetch(`${API_BASE}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            repo_name: repoName,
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

    // Initialize agent statuses
    const initialStatuses = {};
    AGENTS.forEach((a) => {
      initialStatuses[a.id] = "RUNNING";
    });
    setAgentStatuses(initialStatuses);

    try {
      const response = await fetch(`${API_BASE}/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          repo_name: repoName,
          log_text: text,
          github_token: oauthToken || null,
        }),
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || `Server error: ${response.status}`);
      }

      setLastAnalysis(data);

      const finalStatuses = {};
      AGENTS.forEach((a) => {
        finalStatuses[a.id] = "COMPLETED";
      });
      setAgentStatuses(finalStatuses);

      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          type: "multi_agent_result",
          repo: data.repo,
          incidentId: data.incident_id,
          rounds: data.investigation_rounds,
          rootCause: data.root_cause,
          fixSuggestion: data.fix_suggestion,
          whyItWorks: data.why_it_works,
          beginnerExplanation: data.beginner_explanation,
          interviewQuestions: data.interview_questions,
          documentationLinks: data.documentation_links,
          implicatedCommits: data.implicated_commits,
          errorsFound: data.errors_found,
          agentOutputs: data.agent_outputs || {},
          verification: data.verification || {},
          finalReport: data.final_report || {},
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", type: "error", content: err.message },
      ]);
      setAgentStatuses({});
    } finally {
      setLoading(false);
    }
  };

  const handleComposerKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const isConnected = Boolean(oauthToken || resolvedUsername);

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
            <p className="sidebar__subtitle">Multi-Agent Investigation System</p>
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
                <span className="field__index">01</span> Connect a repo
              </label>

              {isConnected ? (
                <div className="field__connected">
                  <span className="field__connected-status">
                    <span className="field__connected-dot" />
                    {oauthToken ? "Connected via GitHub" : <>Matched: <strong>{resolvedUsername}</strong></>}
                  </span>
                  <button type="button" className="logout-button" onClick={handleLogout}>
                    Log out
                  </button>
                </div>
              ) : (
                <>
                  <button
                    type="button"
                    className="fetch-button fetch-button--full"
                    onClick={handleGitHubLogin}
                  >
                    Login with GitHub
                  </button>

                  <div style={{ margin: "12px 0", opacity: 0.6, fontSize: 12, textAlign: "center" }}>
                    or browse public repos by username
                  </div>

                  <input
                    className="field__input field__input--mono"
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    onKeyDown={handleUsernameKeyDown}
                    placeholder="e.g. octocat or you@email.com"
                    spellCheck={false}
                  />
                  <button
                    type="button"
                    className="fetch-button fetch-button--full"
                    onClick={handleFetchRepos}
                    disabled={repoLoading || !username.trim()}
                  >
                    {repoLoading ? "Loading..." : "Fetch repos"}
                  </button>
                  {repoError && <div className="field__error">{repoError}</div>}
                </>
              )}

              {oauthLoading && <div className="field__resolved">Loading your repos...</div>}
              {oauthError && <div className="field__error">{oauthError}</div>}
            </div>

            {repos.length > 0 && (
              <div className="field field--grow">
                <label className="field__label">
                  <span className="field__index">02</span> Repository
                </label>
                <div className="repo-list">
                  {repos.map((r) => (
                    <button
                      key={r.full_name}
                      type="button"
                      className={
                        "repo-list__item" +
                        (r.full_name === repoName ? " repo-list__item--active" : "")
                      }
                      onClick={() => setRepoName(r.full_name)}
                    >
                      <span className="repo-list__name-wrap">
                        <span className="repo-list__name">{r.full_name}</span>
                      </span>
                      {r.private && <span className="repo-list__badge">private</span>}
                    </button>
                  ))}
                </div>

                {snapshotLoading && (
                  <div style={{ fontSize: "11px", color: "#8b93ab", marginTop: "8px" }}>
                    Scanning repository code &amp; structure...
                  </div>
                )}

                {repoSnapshot && !snapshotLoading && (
                  <div style={{
                    marginTop: "10px",
                    padding: "8px 10px",
                    borderRadius: "6px",
                    background: "rgba(255,255,255,0.03)",
                    border: "1px solid rgba(255,255,255,0.06)",
                    fontSize: "11px",
                  }}>
                    <div style={{ color: "#6ffbe0", fontWeight: 600, marginBottom: "4px" }}>
                      Repository Code Overview
                    </div>
                    <div style={{ color: "#eef1f8" }}>
                      Language: <strong>{repoSnapshot.language}</strong>
                    </div>
                    {repoSnapshot.manifests_detected?.length > 0 && (
                      <div style={{ color: "#8b93ab", marginTop: "2px" }}>
                        Manifests: {repoSnapshot.manifests_detected.join(", ")}
                      </div>
                    )}
                    {Object.keys(repoSnapshot.scripts || {}).length > 0 && (
                      <div style={{ color: "#8b93ab", marginTop: "2px" }}>
                        Scripts: {Object.keys(repoSnapshot.scripts).join(", ")}
                      </div>
                    )}
                    {repoSnapshot.recent_commits?.length > 0 && (
                      <div style={{ color: "#8b93ab", marginTop: "4px", borderTop: "1px solid rgba(255,255,255,0.05)", paddingTop: "4px" }}>
                        Latest: <code style={{ color: "#9b8cff" }}>{repoSnapshot.recent_commits[0].sha}</code> {repoSnapshot.recent_commits[0].message}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            <div className="field" style={{ marginTop: "auto" }}>
              <label className="field__label">
                <span className="field__index">03</span> Specialist Agents
              </label>
              <div style={{ display: "flex", flexDirection: "column", gap: "6px", fontSize: "12px" }}>
                {AGENTS.map((agent) => (
                  <div
                    key={agent.id}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "5px 8px",
                      borderRadius: "4px",
                      background: "rgba(255,255,255,0.03)",
                    }}
                  >
                    <span>{agent.icon} {agent.label}</span>
                    <span
                      style={{
                        fontSize: "10px",
                        fontWeight: 600,
                        padding: "2px 6px",
                        borderRadius: "3px",
                        color:
                          agentStatuses[agent.id] === "RUNNING"
                            ? "#6ffbe0"
                            : agentStatuses[agent.id] === "COMPLETED"
                            ? "#9b8cff"
                            : "#8b93ab",
                      }}
                    >
                      {agentStatuses[agent.id] || "IDLE"}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {messages.length > 0 && (
              <button
                type="button"
                className="fetch-button fetch-button--full"
                onClick={handleNewAnalysis}
                style={{ marginTop: 12 }}
              >
                New analysis
              </button>
            )}
          </>
        ) : (
          <div style={{ fontSize: "12.5px", color: "#8b93ab", lineHeight: 1.6 }}>
            Choose <strong style={{ color: "#eef1f8" }}>Project Error</strong> to debug GitHub repositories, or <strong style={{ color: "#eef1f8" }}>Coding / DSA</strong> to solve coding problems and optimize your code.
          </div>
        )}
      </aside>

      {appMode === null ? (
        <main className="chat">
          <div className="mode-landing">
            <h2 className="mode-landing__title">What would you like help with today?</h2>
            <p className="mode-landing__subtitle">
              Pick a mode to start — you can switch between Project debugging and Coding / DSA solving anytime from the sidebar.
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
                  Connect a GitHub repository and paste compilation errors, runtime stack traces, or deployment logs for multi-agent code investigation.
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
              {repoName
                ? `Paste a code compilation error, runtime traceback, or deployment log for ${repoName} below. We'll inspect your GitHub code and explain how to fix it.`
                : "Step 1: Connect your GitHub account or enter a GitHub username on the left. Step 2: Pick a repository, then paste your error below."}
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
                  <div className="result__label">Could Not Analyze</div>
                  <div className="result__body">{m.content}</div>
                </div>
              </div>
            ) : (
              <div key={i} className="bubble bubble--assistant">
                <div className="result">
                  <div className="result__meta">
                    <span>{m.repo}</span>
                    <span className="result__dot">·</span>
                    <span>Round {m.rounds || 1}</span>
                    <span className="result__dot">·</span>
                    <span>{m.errorsFound} error signals</span>
                  </div>

                  {/* Tabs */}
                  <div className="coding-tabs">
                    {["report", "verification", "agents", "code"].map((tab) => (
                      <button
                        key={tab}
                        type="button"
                        className={"coding-tab-btn" + (activeTab === tab ? " coding-tab-btn--active" : "")}
                        onClick={() => setActiveTab(tab)}
                      >
                        {tab === "report" && "1. Summary & Fix"}
                        {tab === "verification" && "2. Code & Proof"}
                        {tab === "agents" && `3. Agent Details (${Object.keys(m.agentOutputs || {}).length})`}
                        {tab === "code" && (codeLoading ? "4. Loading Code..." : codeFile ? `4. ${codeFile.path.split("/").pop()}` : "4. View Source Code")}
                      </button>
                    ))}
                  </div>

                  {activeTab === "report" && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                      <div className="coding-section-box">
                        <div className="result__label result__label--success">
                          What Went Wrong
                        </div>
                        <FormattedText text={m.rootCause} />
                      </div>

                      {m.fixSuggestion && (
                        <div className="coding-section-box">
                          <div className="result__label result__label--success">
                            How to Fix It
                          </div>
                          <FormattedText text={m.fixSuggestion} />
                        </div>
                      )}

                      {m.whyItWorks && (
                        <div className="coding-section-box">
                          <div className="result__label result__label--success">
                            Why This Fix Works
                          </div>
                          <FormattedText text={m.whyItWorks} />
                        </div>
                      )}

                      {m.beginnerExplanation && (
                        <div className="coding-section-box">
                          <div className="result__label result__label--success">
                            Simple Explanation
                          </div>
                          <FormattedText text={m.beginnerExplanation} />
                        </div>
                      )}

                      {m.finalReport?.preventive_measures?.length > 0 && (
                        <div className="coding-section-box">
                          <div className="result__label result__label--success">
                            Tips to Avoid This Next Time
                          </div>
                          <ul className="fmt-list" style={{ marginBottom: 0 }}>
                            {m.finalReport.preventive_measures.map((p, pi) => (
                              <li key={pi}>{p}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {m.interviewQuestions?.length > 0 && (
                        <div className="coding-section-box">
                          <div className="result__label result__label--success">
                            Practice Questions
                          </div>
                          <ul className="fmt-list" style={{ marginBottom: 0 }}>
                            {m.interviewQuestions.map((q, qi) => (
                              <li key={qi}>{q}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* Implicated files — clickable to open Code Viewer */}
                      {(() => {
                        const resolved = m.agentOutputs?.github?.integration_status?.resolved_paths || [];
                        const extracted = m.agentOutputs?.logs?.integration_status?.paths_extracted || [];
                        const paths = resolved.length > 0 ? resolved : extracted;
                        if (!paths.length) return null;
                        return (
                          <div className="coding-section-box">
                            <div className="result__label result__label--success">
                              Files Found in Error — Click to View Code
                            </div>
                            <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", marginTop: "6px" }}>
                              {paths.map((p, pi) => (
                                <button
                                  key={pi}
                                  type="button"
                                  onClick={() => fetchFileCode(p)}
                                  className="coding-copy-btn"
                                  style={{ fontFamily: "JetBrains Mono, monospace", padding: "5px 11px" }}
                                >
                                  {p}
                                </button>
                              ))}
                            </div>
                          </div>
                        );
                      })()}
                    </div>
                  )}

                  {activeTab === "verification" && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                      <div>
                        <div className="result__label result__label--success">Confirmed Facts</div>
                        <ul className="result__body" style={{ margin: 0, paddingLeft: 18 }}>
                          {(m.verification?.confirmed_facts || ["Log error line identified."]).map((f, fi) => (
                            <li key={fi}>{f}</li>
                          ))}
                        </ul>
                      </div>

                      {m.verification?.contradictions_found?.length > 0 && (
                        <div>
                          <div className="result__label" style={{ color: "#ff7a90" }}>Contradictions & Gaps Found</div>
                          <ul className="result__body" style={{ margin: 0, paddingLeft: 18 }}>
                            {m.verification.contradictions_found.map((c, ci) => (
                              <li key={ci}>{c}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {m.verification?.code_verification && (
                        <div style={{
                          background: "rgba(111, 251, 224, 0.04)",
                          border: "1px solid rgba(111, 251, 224, 0.3)",
                          borderRadius: "6px",
                          padding: "10px",
                        }}>
                          <div className="result__label result__label--success" style={{ marginBottom: "4px" }}>
                            Repository Source Code Verified
                          </div>
                          <div style={{ fontSize: "11px", color: "#6ffbe0", fontFamily: "JetBrains Mono" }}>
                            {m.verification.code_verification.file} (Line {m.verification.code_verification.line}, in {m.verification.code_verification.function})
                          </div>
                          <pre style={{
                            margin: "8px 0 0 0",
                            background: "rgba(0, 0, 0, 0.5)",
                            padding: "8px 10px",
                            borderRadius: "4px",
                            fontSize: "11px",
                            fontFamily: "JetBrains Mono",
                            color: "#eef1f8",
                            overflowX: "auto",
                            whiteSpace: "pre",
                          }}>
                            {m.verification.code_verification.context_code}
                          </pre>
                        </div>
                      )}

                      <div>
                        <div className="result__label result__label--success">Validation Performed</div>
                        <div className="result__body">{m.verification?.validation_performed || "Automated cross-agent verification"}</div>
                      </div>

                      {m.finalReport?.supporting_evidence?.length > 0 && (
                        <div>
                          <div className="result__label result__label--success">Supporting Evidence Items</div>
                          <div style={{ display: "flex", flexDirection: "column", gap: "8px", marginTop: "8px" }}>
                            {m.finalReport.supporting_evidence.map((ev, evi) => (
                              <div
                                key={evi}
                                style={{
                                  background: "rgba(255,255,255,0.03)",
                                  padding: "8px 12px",
                                  borderRadius: "6px",
                                  borderLeft: "3px solid #6ffbe0",
                                }}
                              >
                                <div style={{ fontSize: "11px", color: "#6ffbe0", fontFamily: "JetBrains Mono" }}>
                                  [{ev.source_type}] {ev.reference}
                                </div>
                                <div style={{ fontSize: "12px", color: "#eef1f8", marginTop: "4px" }}>
                                  {ev.snippet}
                                </div>
                                <div style={{ fontSize: "11px", color: "#8b93ab", marginTop: "2px" }}>
                                  {ev.relevance}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {activeTab === "agents" && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                      {Object.entries(m.agentOutputs || {}).map(([key, out]) => (
                        <div
                          key={key}
                          style={{
                            background: "rgba(255,255,255,0.02)",
                            padding: "10px 14px",
                            borderRadius: "6px",
                            border: "1px solid rgba(255,255,255,0.06)",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                            <strong style={{ color: "#6ffbe0" }}>{out.agent_name || key}</strong>
                            <span
                              style={{
                                fontSize: "10px",
                                padding: "2px 6px",
                                borderRadius: "3px",
                                background: out.status === "COMPLETED" ? "rgba(111,251,224,0.1)" : "rgba(255,122,144,0.1)",
                                color: out.status === "COMPLETED" ? "#6ffbe0" : "#ff7a90",
                              }}
                            >
                              {out.status}
                            </span>
                          </div>
                          <p style={{ fontSize: "12px", color: "#eef1f8", margin: "6px 0" }}>{out.summary}</p>
                          {out.findings?.length > 0 && (
                            <div style={{ fontSize: "11px", color: "#8b93ab" }}>
                              <strong>Findings ({out.findings.length}):</strong>
                              {out.findings.map((f, fi) => (
                                <div key={fi} style={{ marginTop: "2px" }}>• [{f.severity}] {f.description}</div>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  {/* ── Code Viewer Tab ── */}
                  {activeTab === "code" && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                      {codeLoading && (
                        <div style={{ color: "#6ffbe0", fontSize: "13px", display: "flex", alignItems: "center", gap: "8px" }}>
                          <span className="composer__spinner" /> Fetching file from GitHub...
                        </div>
                      )}
                      {codeError && (
                        <div style={{ color: "#ff7a90", fontSize: "13px", padding: "8px", borderRadius: "6px", background: "rgba(255,122,144,0.08)", border: "1px solid rgba(255,122,144,0.3)" }}>
                          {codeError}
                        </div>
                      )}
                      {!codeLoading && !codeFile && !codeError && (
                        <div style={{ color: "#8b93ab", fontSize: "13px" }}>
                          Click a file from the <strong style={{ color: "#eef1f8" }}>Implicated Files</strong> list in the Root Cause tab to view its source code.
                        </div>
                      )}
                      {codeFile && (
                        <CodeViewer
                          title={`${codeFile.path}${codeFile.truncated ? " (truncated to 50 KB)" : ""}`}
                          language={codeFile.language}
                          code={codeFile.content}
                          maxHeight="480px"
                        />
                      )}
                    </div>
                  )}
                </div>
              </div>
            )
          )}

          {loading && (
            <div className="bubble bubble--assistant">
              <div style={{ padding: "12px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "10px" }}>
                  <span className="composer__spinner" />
                  <span style={{ fontSize: "13px", fontWeight: 600, color: "#6ffbe0" }}>
                    Multi-Agent Orchestrator Dispatching Specialists...
                  </span>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "8px" }}>
                  {AGENTS.map((agent) => (
                    <div
                      key={agent.id}
                      style={{
                        padding: "8px",
                        borderRadius: "4px",
                        background: "rgba(255,255,255,0.03)",
                        fontSize: "12px",
                        display: "flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      <span>{agent.icon}</span>
                      <span>{agent.label}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          <div ref={threadEndRef} />
        </div>

        <div className="composer">
          <div className="composer__field-glow" />
          <div className={"composer__box" + (!repoName ? " composer__box--disabled" : "")}>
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
                repoName
                  ? "Paste compilation error, runtime traceback, or deployment log..."
                  : "Pick a repo on the left first..."
              }
              rows={1}
              disabled={!repoName}
              spellCheck={false}
            />
            <button
              type="button"
              className="composer__send"
              onClick={handleSend}
              disabled={loading || !input.trim() || !repoName}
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