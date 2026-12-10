import { useState, useRef, useEffect } from "react";
import FormattedText from "./FormattedText";
import CodeViewer from "./CodeViewer";

const IMAGE_TYPES = ["image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"];
const BINARY_DOC_EXTS = [".pdf", ".docx"];

export default function CodingWorkspace({
  apiBase,
  languages,
  language,
  onLanguageChange,
  question,
  onQuestionChange,
  userCode,
  onUserCodeChange,
  errorOutput,
  onErrorOutputChange,
  questionImageData,
  onQuestionImageDataChange,
  questionFileName,
  onQuestionFileNameChange,
  questionFileContent,
  onQuestionFileContentChange,
  codingResult,
  codingLoading,
  codingError,
  codingMessages,
  followUpInput,
  onFollowUpInputChange,
  onAnalyzeCoding,
  onSendCodingFollowUp,
  onEditProblem,
}) {
  const [activeTab, setActiveTab] = useState("fix");
  const [extracting, setExtracting] = useState(false);
  const [extractMsg, setExtractMsg] = useState("");
  const [showErrorBox, setShowErrorBox] = useState(Boolean(errorOutput));

  const fileInputRef = useRef(null);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [codingResult, codingMessages, codingLoading]);

  const extractViaBackend = async ({ imageData = null, fileName = null, fileContent = null }) => {
    setExtracting(true);
    setExtractMsg("");
    try {
      const res = await fetch(`${apiBase}/coding/extract-question`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          image_data: imageData,
          file_name: fileName,
          file_content: fileContent,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `Failed to read ${fileName || "image"}`);
      }
      if (data.extracted_question) {
        const merged = question.trim()
          ? `${question.trim()}\n\n${data.extracted_question}`
          : data.extracted_question;
        onQuestionChange(merged);
        setExtractMsg(`Extracted question text from ${fileName || "pasted screenshot"}. You can edit it below if needed.`);
      }
    } catch (err) {
      setExtractMsg(err.message);
    } finally {
      setExtracting(false);
    }
  };

  const handleFileSelected = (file) => {
    if (!file) return;
    const lowerName = (file.name || "").toLowerCase();
    const isImage = IMAGE_TYPES.includes(file.type) || /\.(png|jpe?g|webp|gif)$/i.test(lowerName);
    const isBinaryDoc = BINARY_DOC_EXTS.some((ext) => lowerName.endsWith(ext));

    if (isImage) {
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = String(reader.result || "");
        onQuestionImageDataChange(dataUrl);
        onQuestionFileNameChange(file.name);
        onQuestionFileContentChange(null);
        extractViaBackend({ imageData: dataUrl, fileName: file.name });
      };
      reader.readAsDataURL(file);
      return;
    }

    if (isBinaryDoc) {
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = String(reader.result || "");
        onQuestionImageDataChange(null);
        onQuestionFileNameChange(file.name);
        onQuestionFileContentChange(dataUrl);
        extractViaBackend({ fileName: file.name, fileContent: dataUrl });
      };
      reader.readAsDataURL(file);
      return;
    }

    // Plain text, markdown, code, json, csv, etc.
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result || "").trim();
      onQuestionImageDataChange(null);
      onQuestionFileNameChange(file.name);
      onQuestionFileContentChange(text);
      if (text) {
        const merged = question.trim() ? `${question.trim()}\n\n${text}` : text;
        onQuestionChange(merged);
        setExtractMsg(`Loaded question text from ${file.name}.`);
      }
    };
    reader.readAsText(file);
  };

  const handlePasteInQuestion = (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (let i = 0; i < items.length; i += 1) {
      if (items[i].type && items[i].type.startsWith("image/")) {
        e.preventDefault();
        const blob = items[i].getAsFile();
        if (blob) {
          const file = new File([blob], "pasted-screenshot.png", { type: blob.type });
          handleFileSelected(file);
        }
        return;
      }
    }
  };

  const clearAttachment = () => {
    onQuestionImageDataChange(null);
    onQuestionFileNameChange("");
    onQuestionFileContentChange(null);
    setExtractMsg("");
  };

  const canSubmit = Boolean(
    question.trim() || questionImageData || questionFileContent
  );

  const handleFormSubmit = (e) => {
    e.preventDefault();
    if (!canSubmit || codingLoading) return;
    setActiveTab("fix");
    onAnalyzeCoding();
  };

  const handleFollowUpKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSendCodingFollowUp();
    }
  };

  if (!codingResult) {
    return (
      <main className="chat">
        <div className="chat__thread">
          <form className="coding-form" onSubmit={handleFormSubmit}>
            <div className="coding-form__header">
              <div>
                <h2 className="coding-form__title">Coding &amp; DSA Doubt Solver</h2>
                <div className="coding-form__sub">
                  Follow the 3 simple steps below. You can type the question, upload a file (<code>.txt</code>, <code>.md</code>, <code>.pdf</code>, <code>.docx</code>), or paste/upload a screenshot photo.
                </div>
              </div>
              <div>
                <label className="field__label" style={{ marginBottom: "4px" }}>
                  Step 1 · Language
                </label>
                <select
                  className="coding-select"
                  value={language}
                  onChange={(e) => onLanguageChange(e.target.value)}
                >
                  {languages.map((lang) => (
                    <option key={lang} value={lang}>
                      {lang}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <div className="coding-question-toolbar">
                <label className="field__label" style={{ marginBottom: 0 }}>
                  <span className="field__index">Step 2</span> Problem / Question (Text, File, or Screenshot)
                </label>
                <div>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="image/*,.txt,.md,.pdf,.docx,.py,.java,.cpp,.c,.js,.ts,.go,.rs,.csv,.json"
                    style={{ display: "none" }}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) handleFileSelected(f);
                      e.target.value = "";
                    }}
                  />
                  <button
                    type="button"
                    className="coding-upload-btn"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={extracting}
                  >
                    {extracting ? "Reading file..." : "📷 Upload Photo or File"}
                  </button>
                </div>
              </div>

              {(questionImageData || questionFileName) && (
                <div className="coding-attachment">
                  <div className="coding-attachment__preview">
                    {questionImageData && (
                      <img
                        src={questionImageData}
                        alt="Question screenshot preview"
                        className="coding-attachment__thumb"
                      />
                    )}
                    <div style={{ fontSize: "13px", color: "#f1f5f9" }}>
                      <strong>{questionFileName || "Attached question"}</strong>
                      <div style={{ fontSize: "12px", color: "#b6c2d9", marginTop: "2px" }}>
                        {extracting ? "Reading text from your upload..." : extractMsg || "Attached to your request."}
                      </div>
                    </div>
                  </div>
                  <button type="button" className="logout-button" onClick={clearAttachment}>
                    Remove
                  </button>
                </div>
              )}

              {!questionImageData && !questionFileName && extractMsg && (
                <div style={{ fontSize: "12.5px", color: "#fda4af", marginBottom: "8px" }}>
                  {extractMsg}
                </div>
              )}

              <textarea
                className="coding-textarea"
                rows={5}
                value={question}
                onChange={(e) => onQuestionChange(e.target.value)}
                onPaste={handlePasteInQuestion}
                placeholder="Paste your coding question here — OR press Ctrl+V to paste a screenshot photo directly, OR click 'Upload Photo or File' above..."
              />
            </div>

            <div>
              <label className="field__label">
                <span className="field__index">Step 3</span> Your Code ({language})
              </label>
              <textarea
                className="coding-textarea coding-textarea--mono"
                rows={8}
                value={userCode}
                onChange={(e) => onUserCodeChange(e.target.value)}
                placeholder={`Paste the ${language} code you wrote (your current approach)...`}
                spellCheck={false}
              />
            </div>

            <div>
              <button
                type="button"
                className="logout-button"
                onClick={() => setShowErrorBox((prev) => !prev)}
              >
                {showErrorBox ? "Hide error / failed test case box" : "+ Add error or failed test case (optional)"}
              </button>

              {showErrorBox && (
                <div style={{ marginTop: "10px" }}>
                  <textarea
                    className="coding-textarea coding-textarea--mono"
                    rows={3}
                    value={errorOutput}
                    onChange={(e) => onErrorOutputChange(e.target.value)}
                    placeholder="Paste any compiler error, runtime exception, TLE, or failed test case..."
                    spellCheck={false}
                  />
                </div>
              )}
            </div>

            {codingError && <div className="field__error">{codingError}</div>}

            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <button
                type="submit"
                className="deploy-button"
                style={{ width: "auto", marginTop: 0, padding: "12px 24px" }}
                disabled={codingLoading || extracting || !canSubmit}
              >
                {codingLoading ? "Analyzing Your Code..." : "Check My Code & Get Optimal Answer"}
              </button>
            </div>
          </form>
        </div>
      </main>
    );
  }

  const questionPreview = (question.trim() || codingResult.extracted_question || "Uploaded question").slice(0, 320);

  return (
    <main className="chat">
      <div className="chat__thread">
        {/* Submitted problem summary */}
        <div className="bubble bubble--user">
          <div className="bubble__content">
            <strong>[{codingResult.language}]</strong> {questionPreview}
            {questionPreview.length >= 320 ? "..." : ""}
          </div>
        </div>

        {/* Structured Coding / DSA solution card */}
        <div className="bubble bubble--assistant">
          <div className="result">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
              <div className="result__meta" style={{ marginBottom: 0 }}>
                <span>Language: {codingResult.language}</span>
                <span className="result__dot">·</span>
                <span>
                  {codingResult.is_user_approach_optimal
                    ? "Your fixed approach is already optimal!"
                    : "Fixed your approach + Optimal solution ready"}
                </span>
              </div>
              <button
                type="button"
                className="logout-button"
                onClick={onEditProblem}
              >
                Edit question / code
              </button>
            </div>

            {/* Tabs */}
            <div className="coding-tabs">
              {[
                { id: "fix", label: "1. Fix for Your Code" },
                { id: "optimal", label: "2. Optimal Solution" },
                { id: "complexity", label: "3. Time & Space Complexity" },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  className={"coding-tab-btn" + (activeTab === tab.id ? " coding-tab-btn--active" : "")}
                  onClick={() => setActiveTab(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {activeTab === "fix" && (
              <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
                <div className="coding-section-box">
                  <div className="result__label">What Needed Fixing in Your Code</div>
                  <ul className="fmt-list" style={{ marginBottom: 0 }}>
                    {(codingResult.issues_in_your_code || []).map((issue, idx) => (
                      <li key={idx}>{issue}</li>
                    ))}
                  </ul>
                </div>

                <CodeViewer
                  title="Corrected Version of Your Approach"
                  language={codingResult.language}
                  code={codingResult.corrected_user_code}
                />

                {codingResult.approach_explanation && (
                  <div className="coding-section-box">
                    <div className="result__label result__label--success">Why This Passes All Test Cases</div>
                    <FormattedText text={codingResult.approach_explanation} />
                  </div>
                )}
              </div>
            )}

            {activeTab === "optimal" && (
              <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
                <CodeViewer
                  title="Optimal Solution"
                  language={codingResult.language}
                  code={codingResult.optimal_solution_code}
                />

                {codingResult.optimal_explanation && (
                  <div className="coding-section-box">
                    <div className="result__label result__label--success">How the Optimal Solution Works</div>
                    <FormattedText text={codingResult.optimal_explanation} />
                  </div>
                )}
              </div>
            )}

            {activeTab === "complexity" && (
              <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
                <div className="complexity-grid">
                  <div className="complexity-card">
                    <div className="result__label" style={{ color: "#a5b4fc" }}>Your Approach</div>
                    <div className="result__body" style={{ fontSize: "14px" }}>
                      <strong>Time:</strong> {codingResult.complexity?.user_approach_time}
                    </div>
                    <div className="result__body" style={{ fontSize: "14px", marginTop: "6px" }}>
                      <strong>Space:</strong> {codingResult.complexity?.user_approach_space}
                    </div>
                  </div>

                  <div className="complexity-card complexity-card--optimal">
                    <div className="result__label result__label--success">Optimal Solution</div>
                    <div className="result__body" style={{ fontSize: "14px" }}>
                      <strong>Time:</strong> {codingResult.complexity?.optimal_time}
                    </div>
                    <div className="result__body" style={{ fontSize: "14px", marginTop: "6px" }}>
                      <strong>Space:</strong> {codingResult.complexity?.optimal_space}
                    </div>
                  </div>
                </div>

                {codingResult.complexity?.explanation && (
                  <div className="coding-section-box">
                    <div className="result__label result__label--success">Complexity Explained Simply</div>
                    <FormattedText text={codingResult.complexity.explanation} />
                  </div>
                )}

                {codingResult.edge_cases?.length > 0 && (
                  <div className="coding-section-box">
                    <div className="result__label result__label--success">Edge Cases Covered</div>
                    <ul className="fmt-list" style={{ marginBottom: 0 }}>
                      {codingResult.edge_cases.map((ec, idx) => (
                        <li key={idx}>{ec}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {codingResult.dry_run && (
                  <div className="coding-section-box">
                    <div className="result__label result__label--success">Step-by-Step Dry Run</div>
                    <FormattedText text={codingResult.dry_run} />
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Follow-up Q&A thread */}
        {codingMessages.map((msg, idx) =>
          msg.role === "user" ? (
            <div key={idx} className="bubble bubble--user">
              <div className="bubble__content">{msg.content}</div>
            </div>
          ) : msg.type === "error" ? (
            <div key={idx} className="bubble bubble--assistant">
              <div className="result result--error">
                <div className="result__label">Could Not Answer Follow-up</div>
                <div className="result__body">{msg.content}</div>
              </div>
            </div>
          ) : (
            <div key={idx} className="bubble bubble--assistant">
              <div className="result">
                <FormattedText text={msg.content} />
              </div>
            </div>
          )
        )}

        {codingLoading && (
          <div className="bubble bubble--assistant">
            <div className="result" style={{ display: "flex", alignItems: "center", gap: "10px" }}>
              <span className="composer__spinner" />
              <span style={{ fontSize: "14px", color: "#5eead4" }}>Thinking through your question...</span>
            </div>
          </div>
        )}

        <div ref={endRef} />
      </div>

      {/* Follow-up composer */}
      <div className="composer">
        <div className="composer__box">
          <textarea
            className="composer__input"
            value={followUpInput}
            onChange={(e) => onFollowUpInputChange(e.target.value)}
            onKeyDown={handleFollowUpKeyDown}
            placeholder="Ask any follow-up question (e.g. walk me through an example, why did my loop fail, explain O(n) space)..."
            rows={1}
            spellCheck={false}
          />
          <button
            type="button"
            className="composer__send"
            onClick={onSendCodingFollowUp}
            disabled={codingLoading || !followUpInput.trim()}
            aria-label="Send follow-up question"
          >
            {codingLoading ? (
              <span className="composer__spinner" />
            ) : (
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none">
                <path d="M4 12L20 4L13 20L11 13L4 12Z" fill="currentColor" />
              </svg>
            )}
          </button>
        </div>
        <div className="composer__hint">Press Enter to send · Shift + Enter for a new line</div>
      </div>
    </main>
  );
}
