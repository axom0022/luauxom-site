import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeftRight, ChevronDown, Cpu, Download, Github, Loader2, Play, RotateCcw, SlidersHorizontal, Trash2, Upload, Check, Ban, Link2 } from "lucide-react";
import { CodeEditor } from "../components/CodeEditor";
import { CodeBlock } from "../components/CodeBlock";
import { CopyButton } from "../components/CopyButton";
import { DetectionReport, Panel, Metric } from "../components/DetectionReport";
import { StepReport } from "../components/StepReport";
import { MetricsCompare } from "../components/MetricsCompare";
import { ToolCard, toolIcon } from "../components/ToolCard";
import { TOOLS, getTool, type Tool } from "../lib/tools";
import { getSamples, getSample, loadSampleCode, type Sample } from "../lib/lua/samples";
import { runTool, type ToolResult } from "../lib/engines";
import type { PipelineOptions } from "../lib/lua/pipeline";
import { download, formatBytes, formatNumber } from "../lib/format";
import { NotFound } from "./NotFound";
import { takeHandoff } from "../lib/handoff";
import { apiUrl } from "../lib/api";

type TabId = "output" | "report" | "detection" | "renames";

const OPTION_DEFS: { key: keyof PipelineOptions; label: string; hint: string }[] = [
  { key: "unwrap", label: "Loader unwrap", hint: "Inline literal loadstring and load payloads" },
  { key: "strings", label: "String decode", hint: "Decode escaped Lua string literals" },
  { key: "calls", label: "Call folding", hint: "Fold string.char and table.concat patterns" },
  { key: "constants", label: "Constant folding", hint: "Reduce simple constant expressions" },
  { key: "deadCode", label: "Cleanup pass", hint: "Apply family cleanup and header removal" },
  { key: "rename", label: "Renamer", hint: "Rename obfuscated identifiers" },
  { key: "format", label: "Beautifier", hint: "Format output for readability" },
  { key: "comments", label: "Keep comments", hint: "Preserve comments in output" },
  { key: "banner", label: "Header banner", hint: "Add LuauXom Site banner" },
  { key: "dynamic", label: "Dynamic execution/hooks", hint: "Run in Luau sandbox with hooks to capture loadstring/HTTP/custom encryption behavior" },
  { key: "maximum", label: "Maximum recovery", hint: "Enable strongest recovery: dynamic hooks, differential check, and deeper multi-pass analysis" },
];

type FoundUrl = { url: string; sources: string[]; webhook: boolean };

function findUrls(input: string, result: ToolResult | null): FoundUrl[] {
  const texts: [string, string][] = [
    ["Input", input],
    ["Output", result?.code || ""],
    ["Report", result?.report ? JSON.stringify(result.report) : ""],
    ["Processing details", result?.steps.map((step) => `${step.detail} ${step.error || ""}`).join("\n") || ""],
  ];
  const found = new Map<string, FoundUrl>();
  for (const [source, text] of texts) {
    for (const match of text.matchAll(/https?:\/\/[^\s"'<>`]+/gi)) {
      let url = match[0].replace(/[.,;:!?]+$/, "");
      while (url.endsWith(")") && (url.match(/\(/g)?.length || 0) < (url.match(/\)/g)?.length || 0)) url = url.slice(0, -1);
      if (!url) continue;
      const webhook = /(?:discord(?:app)?\.com\/api\/webhooks?\/|hooks\.slack\.com\/services\/|\/webhooks?(?:\/|[?#]|$))/i.test(url);
      const entry = found.get(url) || { url, sources: [], webhook };
      if (!entry.sources.includes(source)) entry.sources.push(source);
      found.set(url, entry);
    }
  }
  return [...found.values()];
}

export function ToolPage() {
  const { slug } = useParams();
  const tool = getTool(slug);
  if (!tool) return <NotFound />;
  return <ToolWorkspace key={tool.slug} tool={tool} />;
}

function ToolWorkspace({ tool }: { tool: Tool }) {
  const [input, setInput] = useState("");
  const [planLimit, setPlanLimit] = useState({ tier: "free", maxInputBytes: 1024 * 1024 });
  const [options, setOptions] = useState<PipelineOptions>(tool.preset);
  const [result, setResult] = useState<ToolResult | null>(null);
  const [running, setRunning] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>(tool.mode === "detect" ? "detection" : "output");
  const [showOptions, setShowOptions] = useState(false);
  const [sampleOpen, setSampleOpen] = useState(false);
  const [samples, setSamples] = useState<Sample[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  const sampleRef = useRef<HTMLDivElement>(null);

  const run = useCallback(async (source: string) => {
    const text = source ?? input;
    if (!text.trim()) { setError("Paste a script or load a sample first."); setResult(null); setRunning(false); return; }
    const inputBytes = new TextEncoder().encode(text).byteLength;
    if (inputBytes > planLimit.maxInputBytes) { setError(`Input is ${inputBytes.toLocaleString()} bytes; your ${planLimit.tier.toUpperCase()} tier limit is ${planLimit.maxInputBytes.toLocaleString()} bytes.`); setResult(null); setRunning(false); return; }
    setError(null);
    setRunning(true);
    await new Promise((r) => window.setTimeout(r, 16));
    try {
      const out = await runTool(tool, text, { options });
      setResult(out);
      setTab(tool.mode === "detect" ? "detection" : out.code.trim() ? "output" : "report");
    } catch (err: any) {
      setError(err?.message || "The selected tool failed unexpectedly.");
    } finally {
      setRunning(false);
    }
  }, [input, options, tool, planLimit]);

  useEffect(() => {
    let cancelled = false;
    fetch(apiUrl("/api/plan")).then((response) => response.json()).then((data) => {
      if (!cancelled && data?.ok && Number.isFinite(data.maxInputBytes)) setPlanLimit({ tier: String(data.tier || "free"), maxInputBytes: data.maxInputBytes });
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const handed = takeHandoff();
    if (handed && handed.trim()) { setInput(handed); void run(handed); return; }
    void getSamples().then(async (allSamples) => {
      if (cancelled) return;
      setSamples(allSamples);
      const sample = allSamples.find((s) => s.id === tool.sample) || getSample(tool.sample);
      const code = await loadSampleCode(sample);
      if (!cancelled) { setInput(code); void run(code); }
    }).catch(() => { if (!cancelled) setRunning(false); });
    return () => { cancelled = true; };
    // Workspace is keyed by tool.slug: don't reload sample when options/input changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tool.slug]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); void run(input); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [run, input]);

  useEffect(() => {
    if (!sampleOpen) return;
    const onDown = (e: MouseEvent) => { if (sampleRef.current && !sampleRef.current.contains(e.target as Node)) setSampleOpen(false); };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [sampleOpen]);

  const loadFile = useCallback((file: File) => {
    const reader = new FileReader();
    reader.onload = () => { const text = String(reader.result ?? ""); setInput(text); setError(null); setResult(null); };
    reader.readAsText(file);
  }, []);

  const inputLines = useMemo(() => input.split("\n").length, [input]);
  const urlEntries = useMemo(() => findUrls(input, result), [input, result]);
  const Icon = toolIcon(tool.icon);
  const others = TOOLS.filter((t) => t.slug !== tool.slug).slice(0, 3);

  const tabs: { id: TabId; label: string }[] = tool.mode === "detect"
    ? [{ id: "detection", label: "Detection" }, { id: "report", label: "Report" }]
    : [
        { id: "output", label: "Output" },
        { id: "report", label: "Report" },
        { id: "detection", label: "Detection" },
        ...(result && result.renameMap.length > 0 ? [{ id: "renames" as TabId, label: `Renames (${result.renameMap.length})` }] : []),
      ];

  const optionsRelevant = tool.mode === "deobfuscate";

  return (
    <>
      <section className="section-sunken" style={{ padding: "40px 0" }}>
        <div className="shell">
          <nav className="mono faint" style={{ fontSize: 10.5, textTransform: "uppercase", letterSpacing: "0.12em", display: "flex", gap: 8, alignItems: "center" }}>
            <Link to="/tools" style={{ color: "var(--fg-3)" }}>Tools</Link><span>&gt;</span><span style={{ color: "var(--fg-2)" }}>{tool.slug}</span>
          </nav>
          <div style={{ marginTop: 20, display: "flex", flexWrap: "wrap", gap: 24, alignItems: "flex-start" }}>
            <div className="tool-icon" style={{ width: 80, height: 80 }}>
              {tool.emblem ? <img src={tool.emblem} alt="" width={52} height={52} style={{ width: 52, height: 52 }} /> : <Icon size={34} style={{ color: tool.accent }} />}
            </div>
            <div style={{ minWidth: 0, flex: 1 }}>
              <h1 style={{ fontSize: "clamp(1.7rem,4vw,2.4rem)", lineHeight: 1.1 }}>{tool.name}</h1>
              <p className="muted" style={{ marginTop: 12, maxWidth: 800, fontSize: 14.5, lineHeight: 1.7 }}>{tool.description}</p>
              <div className="pill-row">
                <span className="chip" style={{ borderColor: "rgba(138,43,35,0.4)", background: "var(--accent-wash)", color: "var(--accent)" }}>{tool.runtime}</span>
                <span className="chip">{tool.actionLabel}</span>
                {tool.tags.map((t) => <span key={t} className="chip">{t}</span>)}
                {tool.repoUrl && <a href={tool.repoUrl} target="_blank" rel="noreferrer noopener" className="chip"><Github size={11} /> {tool.repoLabel || "Repository"}</a>}
              </div>
              <p className="mono faint" style={{ marginTop: 12, fontSize: 11, lineHeight: 1.6 }}><Cpu size={12} style={{ verticalAlign: "middle", marginRight: 6, color: "var(--accent)" }} />{tool.engineNote}</p>
              {tool.slug === "detect" && <p style={{ marginTop: 8 }}><Link to="/detector-source" className="link-underline mono" style={{ fontSize: 11.5, color: "var(--accent)" }}>Read the complete detector source</Link></p>}
            </div>
          </div>
        </div>
      </section>

      <section className="workspace">
        <div className="shell" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="toolbar">
            <div ref={sampleRef} style={{ position: "relative" }}>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSampleOpen((o) => !o)}>Samples <ChevronDown size={12} /></button>
              {sampleOpen && (
                <div style={{ position: "absolute", left: 0, top: "calc(100% + 6px)", zIndex: 30, width: 280, maxHeight: 320, overflow: "auto", border: "1px solid var(--line-strong)", background: "var(--bg-raised)", boxShadow: "var(--shadow)" }}>
                  {(samples.length ? samples : []).map((s) => (
                    <button key={s.id} type="button" style={{ width: "100%", textAlign: "left", padding: "10px 12px", borderBottom: "1px solid var(--line)", background: "transparent" }}
                      onClick={() => { setSampleOpen(false); void loadSampleCode(s).then((code) => { setInput(code); void run(code); }); }}>
                      <div style={{ fontSize: 13, color: "var(--fg)" }}>{s.label}{s.real && <span className="mono" style={{ marginLeft: 8, fontSize: 9.5, color: "var(--ok)", textTransform: "uppercase" }}>real</span>}</div>
                      <div className="mono faint" style={{ fontSize: 10, textTransform: "uppercase", letterSpacing: "0.1em" }}>{s.family}</div>
                    </button>
                  ))}
                </div>
              )}
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => fileRef.current?.click()}><Upload size={12} /> Upload</button>
            <input ref={fileRef} type="file" accept=".lua,.luau,.txt,text/plain" style={{ display: "none" }} onChange={(e) => { const f = e.target.files?.[0]; if (f) loadFile(f); e.target.value = ""; }} />
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { const s = getSample(tool.sample); void loadSampleCode(s).then((code) => { setInput(code); void run(code); }); }}><RotateCcw size={12} /> Reset</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setInput(""); setResult(null); setError(null); }}><Trash2 size={12} /> Clear</button>
            {optionsRelevant && <button type="button" className={`btn btn-sm ${showOptions ? "btn-primary" : "btn-ghost"}`} onClick={() => setShowOptions((o) => !o)}><SlidersHorizontal size={12} /> Options</button>}
            <div className="toolbar-spacer">
              <span className="toolbar-meta">{formatBytes(input.length)}, {formatNumber(inputLines)} lines, Ctrl+Enter</span>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void run(input)} disabled={running}>
                {running ? <Loader2 size={12} className="spin" /> : <Play size={12} />} {running ? "Running" : tool.actionLabel}
              </button>
            </div>
          </div>

          {showOptions && optionsRelevant && (
            <div className="panel" style={{ padding: 16 }}>
              <div className="eyebrow" style={{ color: "var(--fg-3)" }}>Options</div>
              <div style={{ marginTop: 14, display: "grid", gap: 10, gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
                {OPTION_DEFS.map((def) => (
                  <label key={String(def.key)} style={{ display: "flex", gap: 10, alignItems: "flex-start", border: "1px solid var(--line)", background: (options as any)[def.key] ? "var(--accent-wash)" : "var(--bg-sunken)", padding: "10px 12px", cursor: "pointer" }}>
                    <input type="checkbox" checked={!!(options as any)[def.key]} onChange={(e) => setOptions((o) => ({ ...o, [def.key]: e.target.checked }))} style={{ marginTop: 3 }} />
                    <span>
                      <span style={{ display: "block", fontSize: 12.5, fontWeight: 500, color: (options as any)[def.key] ? "var(--accent)" : "var(--fg)" }}>{def.label}</span>
                      <span className="mono faint" style={{ display: "block", marginTop: 2, fontSize: 10.5, lineHeight: 1.5 }}>{def.hint}</span>
                    </span>
                  </label>
                ))}
              </div>
              <div style={{ marginTop: 12 }}>
                <label style={{ display: "block", fontSize: 12.5, fontWeight: 500, marginBottom: 6 }}>Script key (optional, for dynamic/bootstrapper recovery)</label>
                <input value={(options as any).scriptKey || ''} onChange={(e) => setOptions((o) => ({ ...o, scriptKey: e.target.value }))} placeholder="SCRIPT_KEY / credential" style={{ width: "100%", background: "var(--bg-sunken)", color: "var(--fg)", border: "1px solid var(--line)", padding: "8px 10px", fontFamily: "var(--mono)", fontSize: 12 }} />
              </div>
            </div>
          )}

          {error && <div className="notice err">{error}</div>}
          {result && (result.sourceRecovered === false || tool.engineId === 'wynfuscate') ? (
            <div role="status" style={{ border: "1px solid var(--warn)", background: "rgba(170,120,30,0.10)", color: "var(--fg)", padding: "10px 12px", fontSize: 12.5, lineHeight: 1.6 }}>
              <Cpu size={12} style={{ verticalAlign: "middle", marginRight: 6, color: "var(--warn)" }} />
              {tool.name} produced a candidate in {Math.round(result.ms)} ms. This is not verified as original source or equivalent behavior; review the report before using it.
            </div>
          ) : result ? <div className="notice ok"><Cpu size={12} style={{ verticalAlign: "middle", marginRight: 6 }} />Completed {tool.actionLabel.toLowerCase()} with {tool.name} in {Math.round(result.ms)} ms</div> : null}

          <div className="work-grid">
            <div>
              <div className="pane-head"><span>Input, source script</span><span className="pane-head-meta">{planLimit.tier.toUpperCase()} · {new TextEncoder().encode(input).byteLength.toLocaleString()} / {planLimit.maxInputBytes.toLocaleString()} bytes</span></div>
              <CodeEditor value={input} onChange={setInput} placeholder="Paste your Lua or Luau script here" minHeight={420} ariaLabel={`${tool.name} input`} />
            </div>
            <div>
              <div className="tab-row">
                {tabs.map((t) => <button key={t.id} type="button" className={`tab-btn ${tab === t.id ? "active" : ""}`} onClick={() => setTab(t.id)}>{t.label}</button>)}
                {tab === "output" && result?.code && (
                  <div style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
                    <CopyButton text={result.code} compact />
                    <button type="button" className="copy-btn" onClick={() => download(`luauxom-${tool.slug}.lua`, result.code)} aria-label="Download output"><Download size={12} /></button>
                    <button type="button" className="copy-btn" onClick={() => setInput(result.code)} aria-label="Use output as input" title="Use output as input"><ArrowLeftRight size={12} /></button>
                  </div>
                )}
              </div>
              {!result ? (
                <div className="empty-pane">{running ? <><Loader2 size={24} className="spin" /><div>Running {tool.actionLabel.toLowerCase()}</div></> : <><Play size={24} /><div>Press {tool.actionLabel} to see results</div></>}</div>
              ) : tab === "output" ? (
                tool.mode === "detect" ? <DetectionReport result={result.detection} /> : result.code.trim() ? <CodeBlock code={result.code} title={`${tool.slug} output`} maxHeight={560} /> : <div className="empty-pane">No output produced. See the report tab.</div>
              ) : tab === "report" ? (
                <div className="stack"><StepReport steps={result.steps} totalMs={result.ms} /><MetricsCompare before={result.before} after={result.after} /></div>
              ) : tab === "detection" ? (
                <DetectionReport result={result.detection} />
              ) : (
                <Panel title="Rename map" right={<span className="mono faint" style={{ fontSize: 10.5 }}>{result.renameMap.length} symbols</span>}>
                  <div style={{ overflow: "auto", maxHeight: 420, border: "1px solid var(--line)" }}>
                    <table className="data-table" style={{ minWidth: 420 }}>
                      <thead><tr><th>Original</th><th>Renamed</th></tr></thead>
                      <tbody>
                        {result.renameMap.map(([from, to]) => (
                          <tr key={from}><td className="mono" style={{ color: "var(--danger)", textDecoration: "line-through" }}>{from}</td><td className="mono" style={{ color: "var(--accent)" }}>{to}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Panel>
              )}
            </div>
          </div>

          {tool.mode === "deobfuscate" && result && (
            <Panel
              title="URLs"
              icon={<Link2 size={13} />}
              right={urlEntries.length > 0 ? (
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <span className="mono faint" style={{ fontSize: 10.5 }}>{urlEntries.length} found</span>
                  <CopyButton text={urlEntries.map((entry) => entry.url).join("\n")} label="Copy all URLs" compact />
                  <button type="button" className="copy-btn" onClick={() => download(`${tool.slug}-urls.txt`, `${urlEntries.map((entry) => entry.url).join("\n")}\n`)} title="Download all URLs" aria-label="Download all URLs"><Download size={12} /></button>
                </div>
              ) : undefined}
            >
              <p className="muted" style={{ fontSize: 12.5, lineHeight: 1.6, marginBottom: 12 }}>
                Links found in the input, output, report, and processing details. Webhook URLs are highlighted; open external links only if you trust their destination.
              </p>
              {urlEntries.length ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {urlEntries.map((entry, index) => (
                    <div key={entry.url} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, padding: "9px 10px", border: `1px solid ${entry.webhook ? "rgba(177,73,205,0.55)" : "var(--line)"}`, background: entry.webhook ? "rgba(177,73,205,0.09)" : "var(--bg-sunken)" }}>
                      <span className="chip mono" style={{ fontSize: 9.5, color: entry.webhook ? "#a23cbd" : "var(--fg-3)", borderColor: entry.webhook ? "rgba(177,73,205,0.55)" : "var(--line)" }}>{entry.webhook ? "WEBHOOK" : "URL"}</span>
                      <a href={entry.url} target="_blank" rel="noreferrer noopener" className="mono" style={{ flex: "1 1 280px", minWidth: 0, overflowWrap: "anywhere", fontSize: 11.5, lineHeight: 1.5, color: entry.webhook ? "#a23cbd" : "var(--accent)" }}>{entry.url}</a>
                      <span className="mono faint" style={{ fontSize: 9.5 }}>{entry.sources.join(" · ")}</span>
                      <CopyButton text={entry.url} label="Copy URL" compact />
                      <button type="button" className="copy-btn" onClick={() => download(`${tool.slug}-url-${index + 1}.txt`, `${entry.url}\n`)} title="Download this URL" aria-label={`Download URL ${index + 1}`}><Download size={12} /></button>
                    </div>
                  ))}
                </div>
              ) : <div className="empty-pane" style={{ minHeight: 90 }}>No URLs found in the input, output, or report.</div>}
            </Panel>
          )}

          <div style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", paddingTop: 8 }}>
            <Panel title="What this tool does">
              <ul className="signal-list">
                {tool.highlights.map((h) => <li key={h}><span className="signal-dot" />{h}</li>)}
              </ul>
            </Panel>
            <Panel title="Tool details">
              <div className="kv-grid" style={{ gridTemplateColumns: "repeat(2, 1fr)" }}>
                <Metric label="Action" value={tool.actionLabel} highlight />
                <Metric label="Runtime" value={tool.runtime} />
                <Metric label="Tool identifier" value={tool.engineId} />
                <Metric label="Availability" value="Available" highlight />
              </div>
              {tool.repoUrl && <p style={{ marginTop: 14 }}><a href={tool.repoUrl} target="_blank" rel="noreferrer noopener" className="btn btn-ghost btn-sm"><Github size={13} /> View reference</a></p>}
            </Panel>
          </div>
        </div>
      </section>

      <section className="section-sunken section-border" style={{ padding: "56px 0" }}>
        <div className="shell">
          <div className="eyebrow">Keep going</div>
          <h2 style={{ marginTop: 12, fontSize: "clamp(1.5rem,3.4vw,2rem)" }}>Other tools</h2>
          <div className="card-grid" style={{ marginTop: 24 }}>
            {others.map((t, i) => <ToolCard key={t.slug} tool={t} index={TOOLS.indexOf(t)} />)}
          </div>
        </div>
      </section>
    </>
  );
}
