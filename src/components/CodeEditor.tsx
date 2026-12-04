import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { highlightLua } from "../lib/lua/highlight";

const HIGHLIGHT_LIMIT = 180000;

export function CodeEditor({ value, onChange, readOnly = false, placeholder, minHeight = 340, ariaLabel = "Lua source editor" }: {
  value: string; onChange?: (next: string) => void; readOnly?: boolean; placeholder?: string; minHeight?: number; ariaLabel?: string;
}) {
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const highlightRef = useRef<HTMLPreElement>(null);
  const gutterRef = useRef<HTMLDivElement>(null);
  const [html, setHtml] = useState("");
  const tooBig = value.length > HIGHLIGHT_LIMIT;

  useEffect(() => {
    if (tooBig) { setHtml(""); return; }
    const t = window.setTimeout(() => setHtml(highlightLua(value)), 30);
    return () => window.clearTimeout(t);
  }, [value, tooBig]);

  const lineCount = useMemo(() => {
    let n = 1; for (let i = 0; i < value.length; i++) if (value[i] === "\n") n++; return Math.max(1, n);
  }, [value]);
  const gutter = useMemo(() => Array.from({ length: Math.min(lineCount, 20000) }, (_, i) => String(i + 1)).join("\n"), [lineCount]);

  const syncScroll = useCallback(() => {
    const el = inputRef.current; if (!el) return;
    if (highlightRef.current) { highlightRef.current.scrollTop = el.scrollTop; highlightRef.current.scrollLeft = el.scrollLeft; }
    if (gutterRef.current) gutterRef.current.scrollTop = el.scrollTop;
  }, []);
  useLayoutEffect(syncScroll, [syncScroll, value, html]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (readOnly || e.key !== "Tab") return;
    e.preventDefault();
    const el = e.currentTarget;
    const start = el.selectionStart; const end = el.selectionEnd;
    const next = el.value.slice(0, start) + "    " + el.value.slice(end);
    onChange?.(next);
    requestAnimationFrame(() => { el.selectionStart = el.selectionEnd = start + 4; });
  };

  const escapePlain = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  return (
    <div className="editor-wrap" style={{ minHeight }}>
      <div ref={gutterRef} className="editor-gutter" aria-hidden="true"><pre>{gutter}</pre></div>
      <div className="editor-surface" style={{ minHeight }}>
        {tooBig ? (
          <pre className="editor-highlight lua-code" style={{ color: "var(--tok-name)", whiteSpace: "pre-wrap", overflow: "auto" }} aria-hidden="true">{value}</pre>
        ) : (
          <pre ref={highlightRef} className="editor-highlight lua-code" aria-hidden="true" dangerouslySetInnerHTML={{ __html: html || escapePlain(value) }} />
        )}
        <textarea
          ref={inputRef}
          className="editor-input"
          value={value}
          onChange={(e) => onChange?.(e.target.value)}
          onScroll={syncScroll}
          onKeyDown={handleKeyDown}
          readOnly={readOnly}
          placeholder={placeholder}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          wrap="off"
          aria-label={ariaLabel}
          style={{ minHeight }}
        />
      </div>
    </div>
  );
}
