import { useMemo } from "react";
import { highlightLua } from "../lib/lua/highlight";
import { CopyButton } from "./CopyButton";

export function CodeBlock({ code, language = "lua", title, maxHeight = 420, showCopy = true }: { code: string; language?: "lua" | "plain" | "json"; title?: string; maxHeight?: number; showCopy?: boolean }) {
  const html = useMemo(() => (language === "lua" ? highlightLua(code) : null), [code, language]);
  const lines = useMemo(() => code.split("\n").length, [code]);
  return (
    <div className="code-block">
      {(title || showCopy) && (
        <div className="code-bar">
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
            <span className="code-dots" aria-hidden="true"><i /><i /><i /></span>
            {title && <span className="code-title">{title}</span>}
          </div>
          <div className="code-meta">
            <span>{lines} lines</span>
            {showCopy && <CopyButton text={code} compact />}
          </div>
        </div>
      )}
      <div style={{ overflow: "auto", maxHeight }}>
        {html !== null ? (
          <pre className="code-pre lua-code" dangerouslySetInnerHTML={{ __html: html }} />
        ) : (
          <pre className="code-pre">{code}</pre>
        )}
      </div>
    </div>
  );
}
