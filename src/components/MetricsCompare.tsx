import type { Metrics } from "../lib/lua/detect";
import { formatBytes, formatNumber } from "../lib/format";
import { Panel } from "./DetectionReport";

interface Row { label: string; get: (m: Metrics) => number; fmt: (n: number) => string; lowerIsBetter: boolean; }
const ROWS: Row[] = [
  { label: "Size", get: (m) => m.bytes, fmt: formatBytes, lowerIsBetter: true },
  { label: "Lines", get: (m) => m.lines, fmt: formatNumber, lowerIsBetter: false },
  { label: "Longest line", get: (m) => m.longestLine, fmt: formatNumber, lowerIsBetter: true },
  { label: "Tokens", get: (m) => m.tokens, fmt: formatNumber, lowerIsBetter: true },
  { label: "String literals", get: (m) => m.strings, fmt: formatNumber, lowerIsBetter: false },
  { label: "Escape sequences", get: (m) => m.escapes, fmt: formatNumber, lowerIsBetter: true },
  { label: "Generated names", get: (m) => m.obfuscatedNames, fmt: formatNumber, lowerIsBetter: true },
  { label: "Entropy (bits/char)", get: (m) => Math.round(m.entropy * 100), fmt: (n) => (n / 100).toFixed(2), lowerIsBetter: true },
];

export function MetricsCompare({ before, after }: { before: Metrics; after: Metrics }) {
  return (
    <Panel title="Before and after">
      <div style={{ overflowX: "auto", border: "1px solid var(--line)" }}>
        <table className="data-table" style={{ minWidth: 520 }}>
          <thead><tr><th>Metric</th><th style={{ textAlign: "right" }}>Input</th><th style={{ textAlign: "right" }}>Output</th><th style={{ textAlign: "right" }}>Delta</th></tr></thead>
          <tbody>
            {ROWS.map((row) => {
              const b = row.get(before); const a = row.get(after);
              const delta = b === 0 ? 0 : ((a - b) / b) * 100;
              const improved = row.lowerIsBetter ? a < b : a > b;
              const flat = a === b;
              return (
                <tr key={row.label}>
                  <td>{row.label}</td>
                  <td className="mono" style={{ textAlign: "right", color: "var(--fg-3)" }}>{row.fmt(b)}</td>
                  <td className="mono" style={{ textAlign: "right", color: "var(--fg)" }}>{row.fmt(a)}</td>
                  <td className="mono" style={{ textAlign: "right", color: flat ? "var(--fg-3)" : improved ? "var(--ok)" : "var(--warn)" }}>
                    {flat ? "same" : `${a > b ? "up" : "down"} ${Math.abs(delta).toFixed(0)}%`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
