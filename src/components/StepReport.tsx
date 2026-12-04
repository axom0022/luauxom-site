import { AlertTriangle, Check, CircleSlash, ListChecks } from "lucide-react";
import type { StepLog } from "../lib/lua/pipeline";
import { formatMs } from "../lib/format";
import { Panel } from "./DetectionReport";

function cleanLabel(text: string) {
  return text.replace(/\bengines?\b/gi, (word) => {
    const replacement = /s$/i.test(word) ? "tools" : "tool";
    return word[0] === word[0].toUpperCase() ? replacement[0].toUpperCase() + replacement.slice(1) : replacement;
  });
}

function StepIcon({ state }: { state: "changed" | "noop" | "skipped" | "error" }) {
  const styles: Record<string, { border: string; color: string; node: React.ReactNode }> = {
    changed: { border: "var(--accent)", color: "var(--accent)", node: <Check size={12} /> },
    noop: { border: "var(--line-strong)", color: "var(--fg-3)", node: <span style={{ width: 4, height: 4, borderRadius: "50%", background: "currentColor", display: "block" }} /> },
    skipped: { border: "var(--line-strong)", color: "var(--fg-3)", node: <CircleSlash size={11} /> },
    error: { border: "var(--danger)", color: "var(--danger)", node: <AlertTriangle size={11} /> },
  };
  const s = styles[state];
  return <span style={{ position: "relative", zIndex: 1, marginTop: 2, width: 23, height: 23, flexShrink: 0, display: "grid", placeItems: "center", borderRadius: "50%", border: `1px solid ${s.border}`, background: "var(--bg-raised)", color: s.color }}>{s.node}</span>;
}

export function StepReport({ steps, totalMs }: { steps: StepLog[]; totalMs: number }) {
  const changed = steps.filter((s) => s.count > 0).length;
  return (
    <Panel title="Pipeline report" icon={<ListChecks size={13} />} right={<span className="mono faint" style={{ fontSize: 10.5, textTransform: "uppercase", letterSpacing: "0.12em" }}>{changed} of {steps.length} steps changed, {formatMs(totalMs)}</span>}>
      <ol style={{ display: "flex", flexDirection: "column", gap: 0 }}>
        {steps.map((step, i) => {
          const state = step.error ? "error" : step.skipped ? "skipped" : step.count > 0 ? "changed" : "noop";
          return (
            <li key={step.id} style={{ position: "relative", display: "flex", gap: 14, paddingBottom: i < steps.length - 1 ? 16 : 0 }}>
              {i < steps.length - 1 && <span style={{ position: "absolute", left: 11, top: 24, bottom: 0, width: 1, background: "var(--line)" }} aria-hidden="true" />}
              <StepIcon state={state} />
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "4px 12px", alignItems: "baseline" }}>
                  <span style={{ fontFamily: "var(--font-display)", fontSize: 13.5, fontWeight: 600, color: "var(--fg)" }}>{cleanLabel(step.label)}</span>
                  <span className="mono faint" style={{ fontSize: 10.5 }}>
                    {step.skipped ? "skipped" : formatMs(step.ms)}
                    {step.count > 0 && <span style={{ marginLeft: 8, color: "var(--accent)" }}>Δ {step.count.toLocaleString()}</span>}
                  </span>
                </div>
                <p className="mono" style={{ marginTop: 2, fontSize: 11.5, lineHeight: 1.6, color: step.error ? "var(--danger)" : "var(--fg-2)" }}>
                  {step.error ? `error: ${cleanLabel(step.error)}` : cleanLabel(step.detail)}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}
