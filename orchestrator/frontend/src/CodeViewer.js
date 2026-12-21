import { useState, useMemo } from "react";

const KEYWORDS = new Set([
  "public", "private", "protected", "class", "interface", "extends", "implements",
  "static", "final", "void", "return", "if", "else", "elif", "for", "while", "do",
  "switch", "case", "break", "continue", "default", "try", "catch", "except",
  "finally", "throw", "throws", "raise", "new", "this", "super", "self", "import",
  "from", "as", "package", "using", "namespace", "include", "struct", "enum",
  "def", "lambda", "pass", "yield", "with", "async", "await", "function", "const",
  "let", "var", "export", "type", "fn", "mut", "pub", "match", "impl", "func",
  "int", "long", "double", "float", "boolean", "bool", "char", "byte", "short",
  "string", "String", "auto", "true", "false", "null", "None", "True", "False",
  "nil", "undefined", "in", "not", "and", "or", "is",
]);

function stripCommentsForDisplay(code) {
  const out = [];
  let inBlockComment = false;

  for (const rawLine of String(code || "").split("\n")) {
    let line = rawLine;
    if (inBlockComment) {
      const endIdx = line.indexOf("*/");
      if (endIdx !== -1) {
        inBlockComment = false;
        line = line.slice(endIdx + 2);
      } else {
        continue;
      }
    }

    // Remove inline /* ... */ or open /*
    const blockStart = line.indexOf("/*");
    if (blockStart !== -1) {
      const blockEnd = line.indexOf("*/", blockStart + 2);
      if (blockEnd !== -1) {
        line = line.slice(0, blockStart) + line.slice(blockEnd + 2);
      } else {
        inBlockComment = true;
        line = line.slice(0, blockStart);
      }
    }

    // Remove // or # line/trailing comments outside quotes
    let inSingle = false;
    let inDouble = false;
    let cutIdx = -1;
    for (let i = 0; i < line.length; i += 1) {
      const ch = line[i];
      const prev = line[i - 1];
      if (ch === "'" && !inDouble && prev !== "\\") inSingle = !inSingle;
      else if (ch === '"' && !inSingle && prev !== "\\") inDouble = !inDouble;
      else if (!inSingle && !inDouble) {
        if (
          (ch === "/" && line[i + 1] === "/") ||
          (ch === "#" && !/^#\s*(?:include|define|ifdef|ifndef|if|else|elif|endif|pragma)\b/.test(line.slice(i)))
        ) {
          cutIdx = i;
          break;
        }
      }
    }
    if (cutIdx !== -1) {
      line = line.slice(0, cutIdx).replace(/\s+$/, "");
      if (!line.trim()) continue;
    }

    out.push(line);
  }

  // Collapse consecutive blank lines left behind
  const compact = [];
  for (const l of out) {
    if (!l.trim() && compact.length > 0 && !compact[compact.length - 1].trim()) continue;
    compact.push(l);
  }
  return compact.join("\n").trim();
}

function tokenizeLine(line, inBlockComment) {
  const tokens = [];
  let i = 0;
  let block = inBlockComment;

  if (block) {
    const endIdx = line.indexOf("*/");
    if (endIdx === -1) {
      return { tokens: [{ type: "comment", value: line }], inBlockComment: true };
    }
    tokens.push({ type: "comment", value: line.slice(0, endIdx + 2) });
    i = endIdx + 2;
    block = false;
  }

  while (i < line.length) {
    const ch = line[i];
    const next = line[i + 1];

    // Block comment /* ... */
    if (ch === "/" && next === "*") {
      const endIdx = line.indexOf("*/", i + 2);
      if (endIdx === -1) {
        tokens.push({ type: "comment", value: line.slice(i) });
        return { tokens, inBlockComment: true };
      }
      tokens.push({ type: "comment", value: line.slice(i, endIdx + 2) });
      i = endIdx + 2;
      continue;
    }

    // Line comment // or # (skip C/C++ preprocessor directives)
    if (
      (ch === "/" && next === "/") ||
      (ch === "#" && !/^#\s*(?:include|define|ifdef|ifndef|if|else|elif|endif|pragma)\b/.test(line.slice(i)))
    ) {
      tokens.push({ type: "comment", value: line.slice(i) });
      break;
    }

    // String literal "..." or '...'
    if (ch === '"' || ch === "'") {
      const quote = ch;
      let j = i + 1;
      while (j < line.length) {
        if (line[j] === quote && line[j - 1] !== "\\") {
          j += 1;
          break;
        }
        j += 1;
      }
      tokens.push({ type: "string", value: line.slice(i, j) });
      i = j;
      continue;
    }

    // Number
    if (/\d/.test(ch) && (i === 0 || !/[A-Za-z_]/.test(line[i - 1]))) {
      let j = i;
      while (j < line.length && /[\d.xXa-fA-FL]/.test(line[j])) j += 1;
      tokens.push({ type: "number", value: line.slice(i, j) });
      i = j;
      continue;
    }

    // Word / Keyword
    if (/[A-Za-z_]/.test(ch)) {
      let j = i;
      while (j < line.length && /[A-Za-z0-9_]/.test(line[j])) j += 1;
      const word = line.slice(i, j);
      tokens.push({
        type: KEYWORDS.has(word) ? "keyword" : "ident",
        value: word,
      });
      i = j;
      continue;
    }

    // Plain punctuation / whitespace
    let j = i + 1;
    while (
      j < line.length &&
      !/[A-Za-z0-9_"'/#]/.test(line[j])
    ) {
      j += 1;
    }
    tokens.push({ type: "plain", value: line.slice(i, j) });
    i = j;
  }

  return { tokens, inBlockComment: block };
}

function highlightLines(code) {
  const lines = String(code || "").split("\n");
  let inBlock = false;
  return lines.map((line) => {
    const res = tokenizeLine(line, inBlock);
    inBlock = res.inBlockComment;
    return res.tokens;
  });
}

export default function CodeViewer({ title, language, code, maxHeight }) {
  const [copied, setCopied] = useState(false);
  const [hideComments, setHideComments] = useState(false);

  const isDiff = String(language || "").toLowerCase() === "diff";

  const hasComments = useMemo(
    () => !isDiff && /(?:\/\/|\/\*|#\s)/.test(String(code || "")),
    [code, isDiff]
  );

  const displayedCode = useMemo(
    () => (hideComments && !isDiff ? stripCommentsForDisplay(code) : String(code || "")),
    [code, hideComments, isDiff]
  );

  const rawLines = useMemo(() => String(displayedCode || "").split("\n"), [displayedCode]);

  const tokenizedLines = useMemo(
    () => (isDiff ? [] : highlightLines(displayedCode)),
    [displayedCode, isDiff]
  );

  const getDiffLineClass = (line) => {
    if (line.startsWith("+++") || line.startsWith("---")) return " ide-line--diff-meta";
    if (line.startsWith("@@")) return " ide-line--diff-hunk";
    if (line.startsWith("+")) return " ide-line--diff-add";
    if (line.startsWith("-")) return " ide-line--diff-del";
    return "";
  };

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(displayedCode);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard unavailable
    }
  };

  return (
    <div className="ide-card">
      <div className="ide-card__header">
        <div className="ide-card__title-group">
          {language && <span className="ide-lang-badge">{language}</span>}
          <span className="ide-card__title">{title || "Code"}</span>
          <span className="ide-line-count">{rawLines.length} lines</span>
        </div>
        <div className="ide-card__actions">
          {hasComments && (
            <button
              type="button"
              className="ide-action-btn"
              onClick={() => setHideComments((prev) => !prev)}
            >
              {hideComments ? "Show comments" : "Hide comments"}
            </button>
          )}
          <button type="button" className="coding-copy-btn" onClick={handleCopy}>
            {copied ? "Copied!" : "Copy code"}
          </button>
        </div>
      </div>

      <div
        className="ide-code-scroll"
        style={maxHeight ? { maxHeight, overflowY: "auto" } : undefined}
      >
        {isDiff
          ? rawLines.map((line, idx) => (
              <div key={idx} className={"ide-line" + getDiffLineClass(line)}>
                <span className="ide-gutter" aria-hidden="true">
                  {idx + 1}
                </span>
                <span className="ide-line-code">{line || "\u00A0"}</span>
              </div>
            ))
          : tokenizedLines.map((tokens, idx) => (
              <div key={idx} className="ide-line">
                <span className="ide-gutter" aria-hidden="true">
                  {idx + 1}
                </span>
                <span className="ide-line-code">
                  {tokens.length === 0
                    ? "\u00A0"
                    : tokens.map((tok, tIdx) => (
                        <span key={tIdx} className={`tok-${tok.type}`}>
                          {tok.value}
                        </span>
                      ))}
                </span>
              </div>
            ))}
      </div>
    </div>
  );
}
