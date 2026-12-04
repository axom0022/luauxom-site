import { useMemo, useState } from "react";
import { Download, FileSearch, Plus, Trash2 } from "lucide-react";
import { CopyButton } from "../components/CopyButton";
import { Panel } from "../components/DetectionReport";
import { download } from "../lib/format";

type SampleInput = { id: number; label: string; source: string };
type Finding = { sample: string; category: string; lines: number[]; signals: string[] };
type Difference = { sample: string; line: number; category: string; text: string };

const SIGNALS: { category: string; pattern: RegExp; signal: string }[] = [
  { category: "Integrity or tamper checks", pattern: /anti.?tamper|tamper(?:ed|ing)?|integrity|checksum|check.?sum|signature.?check|verify.?signature/i, signal: "integrity/tamper terminology" },
  { category: "Debug or instrumentation checks", pattern: /debug\.(?:getinfo|getupvalue|traceback)|hookfunction|hookmetamethod|newcclosure|iscclosure|isreadonly|setreadonly|rawmetatable/i, signal: "debug, hook, or metatable reference" },
  { category: "Runtime fingerprint checks", pattern: /identifyexecutor|getexecutorname|checkcaller|isexecutorclosure|getgenv|getrenv|getfenv|setfenv/i, signal: "runtime fingerprint reference" },
  { category: "Environment state checks", pattern: /workspace|Players\.LocalPlayer|RunService|UserInputService|script\.Parent|game:GetService/i, signal: "runtime environment reference" },
  { category: "Integrity primitives", pattern: /sha\d*|md5|crc32|hash|constant.?time|bytecode|prototype|upvalue/i, signal: "integrity or runtime-inspection primitive" },
];

function inspectSamples(samples: SampleInput[]): Finding[] {
  const findings: Finding[] = [];
  for (const sample of samples) {
    const grouped = new Map<string, { lines: number[]; signals: Set<string> }>();
    sample.source.split(/\r?\n/).forEach((line, index) => {
      for (const signal of SIGNALS) {
        if (!signal.pattern.test(line)) continue;
        const item = grouped.get(signal.category) || { lines: [], signals: new Set<string>() };
        item.lines.push(index + 1);
        item.signals.add(signal.signal);
        grouped.set(signal.category, item);
      }
    });
    for (const [category, item] of grouped) findings.push({ sample: sample.label, category, lines: item.lines, signals: [...item.signals] });
  }
  return findings;
}

function compareLikelyRegions(samples: SampleInput[]): Difference[] {
  const populated = samples.filter((sample) => sample.source.trim());
  const normalizedLines = populated.map((sample) => new Set(sample.source.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)));
  const differences: Difference[] = [];
  populated.forEach((sample, sampleIndex) => {
    sample.source.split(/\r?\n/).forEach((line, lineIndex) => {
      const text = line.trim();
      if (!text || !SIGNALS.some((signal) => signal.pattern.test(text))) return;
      const peers = normalizedLines.filter((_, index) => index !== sampleIndex);
      if (peers.length && peers.some((lines) => !lines.has(text))) {
        const categories = SIGNALS.filter((signal) => signal.pattern.test(text)).map((signal) => signal.category);
        differences.push({ sample: sample.label, line: lineIndex + 1, category: [...new Set(categories)].join(", "), text: text.slice(0, 240) });
      }
    });
  });
  return differences;
}

function makeReport(samples: SampleInput[], findings: Finding[], differences: Difference[]) {
  const output = [
    "Anti-tamper static inspection",
    "No sample code was executed. This report is heuristic and is not a bypass or a complete source reconstruction.",
    "",
    ...samples.map((sample) => `Sample: ${sample.label} (${sample.source.split(/\r?\n/).length} lines, ${new TextEncoder().encode(sample.source).length} bytes)`),
    "",
    "Likely indicator differences (exact trimmed-line comparison):",
    ...(differences.length ? differences.map((difference) => `${difference.sample} — ${difference.category}, line ${difference.line}: ${difference.text}`) : ["No differing lines containing known indicator patterns were found."]),
    "",
    "Indicator matches by sample:",
    ...(findings.length ? findings.map((finding) => `${finding.sample} — ${finding.category}: lines ${finding.lines.join(", ")}; signals: ${finding.signals.join(", ")}`) : ["No known static indicators matched."]),
  ];
  return output.join("\n");
}

export function AntiTamperInspectorPage() {
  const [samples, setSamples] = useState<SampleInput[]>([
    { id: 1, label: "Sample 1", source: "" },
    { id: 2, label: "Sample 2", source: "" },
  ]);
  const [nextId, setNextId] = useState(3);
  const [inspected, setInspected] = useState(false);
  const [error, setError] = useState("");
  const findings = useMemo(() => inspected ? inspectSamples(samples) : [], [inspected, samples]);
  const differences = useMemo(() => inspected ? compareLikelyRegions(samples) : [], [inspected, samples]);
  const reportText = useMemo(() => makeReport(samples, findings, differences), [samples, findings, differences]);
  const inputBytes = samples.reduce((sum, sample) => sum + new TextEncoder().encode(sample.source).length, 0);

  function updateSample(id: number, patch: Partial<SampleInput>) {
    setSamples((current) => current.map((sample) => sample.id === id ? { ...sample, ...patch } : sample));
    setInspected(false);
  }

  function loadFile(id: number, file?: File) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => updateSample(id, { label: file.name, source: String(reader.result ?? "") });
    reader.readAsText(file);
  }

  function inspect() {
    setError("");
    if (samples.filter((sample) => sample.source.trim()).length < 2) {
      setError("Add at least two non-empty samples before inspecting.");
      setInspected(false);
      return;
    }
    setInspected(true);
  }

  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">Static analysis</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>Anti-tamper Inspector</h1>
        <p className="muted" style={{ marginTop: 12, maxWidth: 850, lineHeight: 1.7 }}>
          Compare two or more Lua/Luau samples you are authorized to analyze. This tool only scans text for likely integrity, runtime, and instrumentation checks; it does not execute scripts, impersonate a Roblox executor, remove checks, or produce a bypass.
        </p>
        <div className="stack" style={{ marginTop: 22, gap: 12 }}>
          {samples.map((sample, index) => (
            <Panel key={sample.id} title={sample.label || `Sample ${index + 1}`} right={<span className="mono faint" style={{ fontSize: 10.5 }}>{new TextEncoder().encode(sample.source).length.toLocaleString()} bytes</span>}>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 8 }}>
                <input aria-label={`Sample ${index + 1} name`} value={sample.label} onChange={(event) => updateSample(sample.id, { label: event.target.value || `Sample ${index + 1}` })} style={{ flex: "1 1 180px", background: "var(--bg-sunken)", color: "var(--fg)", border: "1px solid var(--line)", padding: "7px 9px", fontFamily: "var(--mono)", fontSize: 11.5 }} />
                <label className="btn btn-ghost btn-sm">Load file<input type="file" accept=".lua,.luau,.txt,text/plain" hidden onChange={(event) => loadFile(sample.id, event.target.files?.[0])} /></label>
                {samples.length > 2 && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Remove ${sample.label}`} onClick={() => { setSamples((current) => current.filter((item) => item.id !== sample.id)); setInspected(false); }}><Trash2 size={12} /> Remove</button>}
              </div>
              <textarea value={sample.source} onChange={(event) => updateSample(sample.id, { source: event.target.value })} spellCheck={false} aria-label={`${sample.label} source`} placeholder="Paste an authorized Lua/Luau sample" style={{ display: "block", width: "100%", minHeight: 180, resize: "vertical", background: "var(--code-bg)", color: "var(--fg)", border: "1px solid var(--line)", padding: 12, fontFamily: "var(--mono)", fontSize: 12, lineHeight: 1.6 }} />
            </Panel>
          ))}
          <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
            <button type="button" className="btn btn-ghost" disabled={samples.length >= 8} onClick={() => { setSamples((current) => [...current, { id: nextId, label: `Sample ${current.length + 1}`, source: "" }]); setNextId((id) => id + 1); setInspected(false); }}><Plus size={13} /> Add sample</button>
            <button type="button" className="btn btn-primary" onClick={inspect} disabled={inputBytes > 10 * 1024 * 1024}><FileSearch size={13} /> Inspect samples</button>
            <span className="mono faint" style={{ fontSize: 10.5 }}>{inputBytes.toLocaleString()} / 10,485,760 bytes total</span>
          </div>
          {inputBytes > 10 * 1024 * 1024 && <div className="notice err">Keep the combined sample size under 10 MiB.</div>}
          {error && <div role="alert" className="notice err">{error}</div>}

          {inspected && (
            <>
            <Panel title="Likely differences across samples" icon={<FileSearch size={13} />} right={<div style={{ display: "flex", gap: 6 }}><CopyButton text={reportText} label="Copy report" compact /><button type="button" className="copy-btn" title="Download report" aria-label="Download report" onClick={() => download("antitamper-static-report.txt", reportText)}><Download size={12} /></button></div>}>
              <p className="muted" style={{ fontSize: 12, lineHeight: 1.6, marginBottom: 12 }}>Exact trimmed-line comparison of lines containing known indicators. Similar-but-reformatted code may not match. Review these regions manually.</p>
              {differences.length ? <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {differences.map((difference, index) => <div key={`${difference.sample}-${difference.line}-${index}`} style={{ padding: "10px 12px", border: "1px solid var(--line)", background: "var(--bg-sunken)" }}>
                  <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}><strong>{difference.category}</strong><span className="mono faint" style={{ fontSize: 10.5 }}>{difference.sample} · line {difference.line}</span></div>
                  <code className="mono" style={{ display: "block", marginTop: 6, overflowWrap: "anywhere", fontSize: 11.5 }}>{difference.text}</code>
                </div>)}
              </div> : <div className="empty-pane" style={{ minHeight: 80 }}>No differing lines containing known indicator patterns were found.</div>}
            </Panel>
            <Panel title="Static indicator matches" icon={<FileSearch size={13} />}>
              <p className="muted" style={{ fontSize: 12, lineHeight: 1.6, marginBottom: 12 }}>Findings identify possible review locations only. They do not confirm that a check is protective, active, or safe to alter.</p>
              {findings.length ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {findings.map((finding, index) => (
                    <div key={`${finding.sample}-${finding.category}-${index}`} style={{ padding: "10px 12px", border: "1px solid var(--line)", background: "var(--bg-sunken)" }}>
                      <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}><strong>{finding.category}</strong><span className="mono faint" style={{ fontSize: 10.5 }}>{finding.sample} · line{finding.lines.length === 1 ? "" : "s"} {finding.lines.join(", ")}</span></div>
                      <p className="muted" style={{ marginTop: 4, fontSize: 11.5 }}>Indicators: {finding.signals.join("; ")}</p>
                    </div>
                  ))}
                </div>
              ) : <div className="empty-pane" style={{ minHeight: 100 }}>No known static anti-tamper indicators matched. This does not prove that none are present.</div>}
            </Panel>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
