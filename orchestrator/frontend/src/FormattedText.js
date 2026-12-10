import CodeViewer from "./CodeViewer";

function renderInline(line, keyPrefix) {
  // Split inline `code` and **bold** spans safely without dangerouslySetInnerHTML
  const parts = [];
  const tokenRe = /(`[^`]+`|\*\*[^*]+\*\*)/g;
  let lastIdx = 0;
  let match;
  let partIdx = 0;

  while ((match = tokenRe.exec(line)) !== null) {
    if (match.index > lastIdx) {
      parts.push(line.slice(lastIdx, match.index));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      parts.push(
        <code key={`${keyPrefix}-c-${partIdx++}`} className="fmt-inline-code">
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith("**") && token.endsWith("**")) {
      parts.push(
        <strong key={`${keyPrefix}-b-${partIdx++}`} className="fmt-bold">
          {token.slice(2, -2)}
        </strong>
      );
    }
    lastIdx = tokenRe.lastIndex;
  }

  if (lastIdx < line.length) {
    parts.push(line.slice(lastIdx));
  }
  return parts;
}

function splitTableCells(rowLine) {
  let trimmed = rowLine.trim();
  if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
  if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);

  const cells = [];
  let current = "";
  for (let i = 0; i < trimmed.length; i += 1) {
    if (trimmed[i] === "\\" && trimmed[i + 1] === "|") {
      current += "|";
      i += 1;
    } else if (trimmed[i] === "|") {
      cells.push(current.trim());
      current = "";
    } else {
      current += trimmed[i];
    }
  }
  cells.push(current.trim());
  return cells;
}

function isTableSeparatorLine(line) {
  const trimmed = line.trim();
  if (!trimmed.includes("|") || !trimmed.includes("-")) return false;
  const cells = splitTableCells(trimmed);
  return cells.length >= 2 && cells.every((c) => /^:?-{1,}:?$/.test(c));
}

function getColumnAlignments(separatorLine) {
  return splitTableCells(separatorLine).map((cell) => {
    const left = cell.startsWith(":");
    const right = cell.endsWith(":");
    if (left && right) return "center";
    if (right) return "right";
    return "left";
  });
}

function isTableRowLine(line) {
  const trimmed = line.trim();
  return trimmed.includes("|") && !/^(?:-{3,}|\*{3,}|_{3,})$/.test(trimmed);
}

export default function FormattedText({ text }) {
  if (!text) return null;

  const segments = String(text).split(/(```[\s\S]*?```)/g);

  return (
    <div className="fmt-root">
      {segments.map((seg, sIdx) => {
        if (seg.startsWith("```") && seg.endsWith("```")) {
          const rawInner = seg.slice(3, -3);
          const langMatch = rawInner.match(/^([a-zA-Z0-9+#-]+)\r?\n([\s\S]*)$/);
          const codeLang = langMatch ? langMatch[1] : "";
          const codeBody = langMatch ? langMatch[2] : rawInner;
          return (
            <div key={`code-${sIdx}`} className="fmt-code">
              <CodeViewer
                title={codeLang ? `${codeLang} Snippet` : "Code Snippet"}
                language={codeLang}
                code={codeBody.trim()}
              />
            </div>
          );
        }

        const lines = seg.split("\n");
        const blocks = [];
        let listItems = [];

        const flushList = (keySuffix) => {
          if (listItems.length > 0) {
            blocks.push(
              <ul key={`ul-${sIdx}-${keySuffix}`} className="fmt-list">
                {listItems.map((item, liIdx) => (
                  <li key={liIdx}>{renderInline(item, `li-${sIdx}-${keySuffix}-${liIdx}`)}</li>
                ))}
              </ul>
            );
            listItems = [];
          }
        };

        for (let lIdx = 0; lIdx < lines.length; lIdx += 1) {
          const rawLine = lines[lIdx];
          const trimmed = rawLine.trim();

          if (!trimmed) {
            flushList(lIdx);
            continue;
          }

          // Horizontal rule: ---, ***, ___
          if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
            flushList(lIdx);
            blocks.push(<hr key={`hr-${sIdx}-${lIdx}`} className="fmt-hr" />);
            continue;
          }

          // Markdown table: header row + separator row + 0+ body rows
          if (
            lIdx + 1 < lines.length &&
            trimmed.includes("|") &&
            isTableSeparatorLine(lines[lIdx + 1])
          ) {
            flushList(lIdx);
            const headers = splitTableCells(trimmed);
            const alignments = getColumnAlignments(lines[lIdx + 1]);
            const rows = [];
            let rIdx = lIdx + 2;

            while (rIdx < lines.length) {
              const rowTrimmed = lines[rIdx].trim();
              if (!rowTrimmed || !isTableRowLine(rowTrimmed)) {
                break;
              }
              rows.push(splitTableCells(rowTrimmed));
              rIdx += 1;
            }

            blocks.push(
              <div key={`tbl-${sIdx}-${lIdx}`} className="fmt-table-wrap">
                <table className="fmt-table">
                  <thead>
                    <tr>
                      {headers.map((h, hIdx) => (
                        <th
                          key={hIdx}
                          style={{ textAlign: alignments[hIdx] || "left" }}
                        >
                          {renderInline(h, `th-${sIdx}-${lIdx}-${hIdx}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row, rowIdx) => (
                      <tr key={rowIdx}>
                        {headers.map((_, colIdx) => (
                          <td
                            key={colIdx}
                            style={{ textAlign: alignments[colIdx] || "left" }}
                          >
                            {renderInline(
                              row[colIdx] !== undefined ? row[colIdx] : "",
                              `td-${sIdx}-${lIdx}-${rowIdx}-${colIdx}`
                            )}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );

            lIdx = rIdx - 1;
            continue;
          }

          const headingMatch = trimmed.match(/^#{1,4}\s+(.*)$/);
          if (headingMatch) {
            flushList(lIdx);
            blocks.push(
              <h4 key={`h-${sIdx}-${lIdx}`} className="fmt-heading">
                {renderInline(headingMatch[1], `h-${sIdx}-${lIdx}`)}
              </h4>
            );
            continue;
          }

          const bulletMatch = trimmed.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
          if (bulletMatch) {
            listItems.push(bulletMatch[1]);
            continue;
          }

          flushList(lIdx);
          blocks.push(
            <p key={`p-${sIdx}-${lIdx}`} className="fmt-para">
              {renderInline(trimmed, `p-${sIdx}-${lIdx}`)}
            </p>
          );
        }

        flushList("end");
        return <div key={`seg-${sIdx}`}>{blocks}</div>;
      })}
    </div>
  );
}
