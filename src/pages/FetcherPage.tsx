import { useState } from "react";
import { Download, KeyRound, Loader2, Play } from "lucide-react";
import { CodeEditor } from "../components/CodeEditor";
import { CodeBlock } from "../components/CodeBlock";
import { Panel } from "../components/DetectionReport";
import { runTool } from "../lib/engines";
import { getTool } from "../lib/tools";

const EXAMPLES = [
  "https://raw.githubusercontent.com/axom0022/moonveil-deobfuscator-byaxom/main/samples/v1.4.5/0083bfaa6011c3ba.lua",
];

export function FetcherPage() {
  const tool = getTool("fetcher")!;
  const [input, setInput] = useState("");
  const [scriptKey, setScriptKey] = useState("");
  const [output, setOutput] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (src: string, key?: string) => {
    setRunning(true); setError(null);
    try {
      const res = await runTool(tool, src, { options: { ...tool.preset, scriptKey: key ?? scriptKey } as any });
      setOutput(res.code);
      const err = res.steps.find((s) => s.error)?.error;
      if (err) setError(err);
    } catch (e: any) {
      setError(e?.message || "Fetch failed.");
    } finally { setRunning(false); }
  };

  return (
    <>
      <section className="section-sunken" style={{ padding: "40px 0" }}>
        <div className="shell">
          <span className="eyebrow">Fetcher</span>
          <h1 style={{ marginTop: 14, fontSize: "clamp(1.8rem,4vw,2.6rem)" }}>Authorized Source Fetcher</h1>
          <p className="muted" style={{ marginTop: 12, maxWidth: 760, fontSize: 14.5, lineHeight: 1.7 }}>
            Fetch a public URL or source you are authorized to access. This tool does not bypass third-party whitelist or authentication checks; provide a valid key only when you are authorized to use it.
          </p>
        </div>
      </section>
      <section className="workspace">
        <div className="shell" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="toolbar">
            <span className="mono faint" style={{ fontSize: 10.5, textTransform: "uppercase", letterSpacing: "0.1em" }}>Loader URL</span>
            <div className="toolbar-spacer">
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void run(input, scriptKey)} disabled={running}>
                {running ? <Loader2 size={12} className="spin" /> : <Play size={12} />} {running ? "Fetching" : "Fetch"}
              </button>
            </div>
          </div>
          {error && <div className="notice warn">Fetch issue: {error}</div>}
          <div className="work-grid">
            <div>
              <div className="pane-head"><span>Input URL</span></div>
              <CodeEditor value={input} onChange={setInput} minHeight={140} placeholder="https://..." ariaLabel="Fetcher URL input" />
              <div style={{ marginTop: 12 }}>
                <Panel title="Authorized script key (optional)">
                  <div style={{ display:'flex', gap:8, alignItems:'center' }}>
                    <KeyRound size={14} className="faint" />
                    <input value={scriptKey} onChange={(e)=>setScriptKey(e.target.value)} placeholder="Your authorized SCRIPT_KEY" style={{ flex:1, background:'var(--bg)', color:'var(--fg)', border:'1px solid var(--border)', padding:'8px 10px', fontFamily:'var(--mono)', fontSize:12 }} />
                  </div>
                  <div className="muted" style={{ fontSize:12, marginTop:8 }}>Only use credentials you are authorized to use. Requests without an authorized key will not unlock protected content.</div>
                </Panel>
              </div>
              <div style={{ marginTop: 12 }}>
                <Panel title="Public sample source">
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {EXAMPLES.map((u) => (
                      <button key={u} type="button" className="btn btn-ghost btn-sm" style={{ justifyContent: "flex-start", textTransform: "none", letterSpacing: 0, fontSize: 11.5, textAlign:'left', wordBreak:'break-all' }} onClick={() => { setInput(u); void run(u, scriptKey); }}>
                        <Download size={12} /> {u}
                      </button>
                    ))}
                  </div>
                </Panel>
              </div>
            </div>
            <div>
              <div className="pane-head"><span>Fetched payload</span></div>
              {output ? <CodeBlock code={output} title="fetcher output" maxHeight={560} /> : <div className="empty-pane">Fetched output will appear here.</div>}
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
