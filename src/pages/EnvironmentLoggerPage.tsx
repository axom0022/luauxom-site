import { useMemo, useState } from "react";
import { Download, FileSearch, ShieldAlert } from "lucide-react";
import { CopyButton } from "../components/CopyButton";
import { Panel } from "../components/DetectionReport";
import { download } from "../lib/format";

type Rule = { category: string; name: string; pattern: RegExp };
type Finding = { category: string; name: string; count: number; lines: number[] };

const RULES: Rule[] = [
  { category: "Roblox services", name: "GetService calls", pattern: /\bGetService\s*\(/i },
  { category: "Roblox services", name: "Players", pattern: /\bPlayers\b/i },
  { category: "Roblox services", name: "RunService", pattern: /\bRunService\b/i },
  { category: "Roblox services", name: "UserInputService", pattern: /\bUserInputService\b/i },
  { category: "Roblox services", name: "HttpService", pattern: /\bHttpService\b/i },
  { category: "Roblox services", name: "ReplicatedStorage", pattern: /\bReplicatedStorage\b/i },
  { category: "Roblox services", name: "ServerStorage", pattern: /\bServerStorage\b/i },
  { category: "Roblox services", name: "TweenService", pattern: /\bTweenService\b/i },
  { category: "Roblox services", name: "Workspace service", pattern: /\bWorkspace\b/i },
  { category: "Roblox globals and types", name: "game", pattern: /\bgame\b/i },
  { category: "Roblox globals and types", name: "workspace", pattern: /\bworkspace\b/i },
  { category: "Roblox globals and types", name: "script", pattern: /\bscript\b/i },
  { category: "Roblox globals and types", name: "Instance", pattern: /\bInstance\s*\./i },
  { category: "Roblox globals and types", name: "Enum", pattern: /\bEnum\s*\./i },
  { category: "Roblox globals and types", name: "Vector3 / CFrame", pattern: /\b(?:Vector3|CFrame)\s*\./i },
  { category: "Roblox globals and types", name: "task scheduler", pattern: /\btask\s*\.\s*(?:spawn|defer|delay|wait)/i },
  { category: "Executor API references", name: "Executor identity and environment", pattern: /\b(?:identifyexecutor|getexecutorname|getgenv|getrenv|checkcaller)\b/i },
  { category: "Executor API references", name: "Hooking and metatable APIs", pattern: /\b(?:hookfunction|hookmetamethod|newcclosure|getrawmetatable|setreadonly|isreadonly)\b/i },
  { category: "Executor API references", name: "Executor HTTP APIs", pattern: /\b(?:request|http_request|syn\.request|http\.request)\b/i },
  { category: "Executor API references", name: "Executor UI / clipboard APIs", pattern: /\b(?:gethui|setclipboard|toclipboard|queue_on_teleport)\b/i },
  { category: "Likely environment or integrity checks", name: "Debug / environment inspection", pattern: /\b(?:debug\s*\.\s*(?:getinfo|getupvalue|traceback|sethook)|getfenv|setfenv)\b/i },
  { category: "Likely environment or integrity checks", name: "Executor or hook detection", pattern: /\b(?:identifyexecutor|getexecutorname|checkcaller|iscclosure|isexecutorclosure)\b/i },
  { category: "Likely environment or integrity checks", name: "Integrity terminology", pattern: /\b(?:anti.?tamper|anti.?cheat|integrity|checksum|signature.?check|verify.?environment)\b/i },
];

function scanSource(source: string): Finding[] {
  const grouped = new Map<string, { category: string; name: string; count: number; lines: Set<number> }>();
  source.split(/\r?\n/).forEach((line, index) => {
    for (const rule of RULES) {
      if (!rule.pattern.test(line)) continue;
      const key = `${rule.category}\u0000${rule.name}`;
      const finding = grouped.get(key) || { category: rule.category, name: rule.name, count: 0, lines: new Set<number>() };
      const matches = line.match(new RegExp(rule.pattern.source, "gi"));
      finding.count += Math.max(1, matches?.length || 0);
      finding.lines.add(index + 1);
      grouped.set(key, finding);
    }
    const serviceCalls = line.matchAll(/\bGetService\s*\(\s*["']([^"']+)["']\s*\)/gi);
    for (const match of serviceCalls) {
      const name = `Service: ${match[1]}`;
      const key = `Roblox services\u0000${name}`;
      const finding = grouped.get(key) || { category: "Roblox services", name, count: 0, lines: new Set<number>() };
      finding.count += 1;
      finding.lines.add(index + 1);
      grouped.set(key, finding);
    }
  });
  return [...grouped.values()]
    .map(({ category, name, count, lines }) => ({ category, name, count, lines: [...lines] }))
    .sort((a, b) => a.category.localeCompare(b.category) || a.name.localeCompare(b.name));
}

function reportText(source: string, findings: Finding[]) {
  const rows = [
    "Static Roblox environment reference report",
    "Text-only scan. Source was not executed, no Roblox or executor environment was created, and no checks were altered or bypassed.",
    `Input size: ${new TextEncoder().encode(source).length} bytes; ${source.split(/\r?\n/).length} lines.`,
    "",
    ...(findings.length
      ? findings.map((finding) => `${finding.category} — ${finding.name}: ${finding.count} match(es), line${finding.lines.length === 1 ? "" : "s"} ${finding.lines.join(", ")}`)
      : ["No known references matched. This does not prove the source has no runtime requirements or environment checks."]),
  ];
  return rows.join("\n");
}

export function EnvironmentLoggerPage() {
  const [source, setSource] = useState("");
  const [fileName, setFileName] = useState("Pasted source");
  const [scanned, setScanned] = useState(false);
  const [error, setError] = useState("");
  const findings = useMemo(() => scanned ? scanSource(source) : [], [scanned, source]);
  const report = useMemo(() => reportText(source, findings), [source, findings]);
  const bytes = new TextEncoder().encode(source).length;

  function loadFile(file?: File) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => { setSource(String(reader.result ?? "")); setFileName(file.name); setScanned(false); setError(""); };
    reader.onerror = () => setError("Could not read that file as text.");
    reader.readAsText(file);
  }

  function inspect() {
    if (!source.trim()) { setError("Paste or load Lua/Luau source first."); setScanned(false); return; }
    setError("");
    setScanned(true);
  }

  const categories = [...new Set(findings.map((finding) => finding.category))];
  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">Static environment analysis</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>Environment Logger</h1>
        <p className="muted" style={{ marginTop: 12, maxWidth: 860, lineHeight: 1.7 }}>
          Inventories Roblox services, globals, executor-API references, and likely environment or integrity checks from source text. This is a static scan only: it never runs the script, impersonates an executor, fabricates workspace contents, or bypasses protections.
        </p>

        <div className="stack" style={{ marginTop: 22, gap: 14 }}>
          <Panel title={fileName} icon={<FileSearch size={13} />} right={<span className="mono faint" style={{ fontSize: 10.5 }}>{bytes.toLocaleString()} bytes</span>}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 8 }}>
              <label className="btn btn-ghost btn-sm">Load file<input type="file" accept=".lua,.luau,.txt,text/plain" hidden onChange={(event) => loadFile(event.target.files?.[0])} /></label>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setSource(""); setFileName("Pasted source"); setScanned(false); setError(""); }}>Clear</button>
            </div>
            <textarea value={source} onChange={(event) => { setSource(event.target.value); setScanned(false); }} spellCheck={false} aria-label="Lua or Luau source" placeholder="Paste authorized Lua/Luau source for static environment-reference analysis" style={{ display: "block", width: "100%", minHeight: 260, resize: "vertical", background: "var(--code-bg)", color: "var(--fg)", border: "1px solid var(--line)", padding: 12, fontFamily: "var(--mono)", fontSize: 12, lineHeight: 1.6 }} />
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, marginTop: 12 }}>
              <button type="button" className="btn btn-primary" onClick={inspect}><FileSearch size={13} /> Log references</button>
              <span className="mono faint" style={{ fontSize: 10.5 }}>Scans text locally in this browser</span>
            </div>
            {error && <div role="alert" className="notice err" style={{ marginTop: 12 }}>{error}</div>}
          </Panel>

          {scanned && (
            <Panel title="Static findings" icon={<ShieldAlert size={13} />} right={<div style={{ display: "flex", gap: 6 }}><CopyButton text={report} label="Copy report" compact /><button type="button" className="copy-btn" title="Download report" aria-label="Download report" onClick={() => download("environment-reference-report.txt", report)}><Download size={12} /></button></div>}>
              <p className="muted" style={{ marginBottom: 12, fontSize: 12, lineHeight: 1.6 }}>Heuristic matches are pointers for manual review, not proof that a call succeeds, that a specific runtime is present, or that a check is malicious.</p>
              {findings.length ? categories.map((category) => (
                <div key={category} style={{ marginTop: 12 }}>
                  <div className="eyebrow" style={{ marginBottom: 7 }}>{category}</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {findings.filter((finding) => finding.category === category).map((finding) => (
                      <div key={`${category}-${finding.name}`} style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8, padding: "9px 11px", border: "1px solid var(--line)", background: "var(--bg-sunken)" }}>
                        <strong>{finding.name}</strong>
                        <span className="mono faint" style={{ fontSize: 10.5 }}>{finding.count} match(es) · line{finding.lines.length === 1 ? "" : "s"} {finding.lines.join(", ")}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )) : <div className="empty-pane" style={{ minHeight: 100 }}>No known environment references or check patterns matched this source.</div>}
              <p className="muted" style={{ marginTop: 14, fontSize: 11.5 }}>No code was executed. This report does not create a Roblox workspace or simulate executor behavior.</p>
            </Panel>
          )}
        </div>
      </div>
    </section>
  );
}
