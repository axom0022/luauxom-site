import { CodeBlock } from "../components/CodeBlock";
import { Panel } from "../components/DetectionReport";

const ENDPOINTS = [
  {
    id: "detect",
    method: "POST",
    path: "/api/detect",
    summary: "Detect obfuscator family",
    desc: "Analyzes Lua or Luau source and returns the best family match, confidence, matched signals, and metrics.",
    req: `{
  "source": "return(function(...) ... end)(...)"
}`,
    res: `{
  "ok": true,
  "verdict": "identified",
  "best": { "id": "moonsec", "label": "MoonSec V2 V3", "confidence": 92 },
  "hits": [
    { "id": "moonsec", "label": "MoonSec V2 V3", "confidence": 92, "score": 60 }
  ],
  "metrics": { "bytes": 1234, "lines": 12, "entropy": 5.12 }
}`,
  },
  {
    id: "deobfuscate",
    method: "POST",
    path: "/api/deobfuscate",
    summary: "Run a deobfuscator tool",
    desc: "Runs the selected deobfuscator on the input source. Set tool to the tool slug. For MoonSec, use tool \"moonsec\".",
    req: `{
  "tool": "moonsec",
  "source": "--[[ This file was protected with MoonSec V3 ]]\\nreturn(function(...) ... end)(...)",
  "options": {
    "rename": true,
    "format": true,
    "strings": true,
    "constants": true
  }
}`,
    res: `{
  "ok": true,
  "tool": "moonsec",
  "engine": "LuauXom Site MoonSec static recovery engine",
  "ms": 42,
  "output": "-- Deobfuscated with LuauXom Site\\nprint(\\"Hello\\")",
  "steps": [
    { "id": "strings", "label": "String decode", "count": 3, "detail": "Decoded 3 escaped string literals." }
  ],
  "detection": { "best": { "id": "moonsec", "confidence": 92 } }
}`,
  },
  {
    id: "moonsec",
    method: "POST",
    path: "/api/deobfuscate/moonsec",
    summary: "MoonSec deobfuscator",
    desc: "Dedicated MoonSec endpoint. Supports MoonSec V2 and V3 style scripts. This endpoint runs MoonSec recovery passes including string decode, wrapper cleanup, constant folding, beautify, and optional renaming.",
    req: `{
  "source": "--[[ This file was protected with MoonSec V3 ]]\\nreturn(function(...) ... end)(...)",
  "rename": true,
  "format": true
}`,
    res: `{
  "ok": true,
  "tool": "moonsec",
  "family": "MoonSec V2 V3",
  "output": "-- Deobfuscated with LuauXom Site\\n...",
  "report": {
    "steps": [
      { "label": "String decode", "count": 5 },
      { "label": "Family recovery", "count": 2 },
      { "label": "Beautifier", "count": 1 }
    ]
  }
}`,
  },
  {
    id: "rename",
    method: "POST",
    path: "/api/rename",
    summary: "Rename identifiers",
    desc: "Renames obfuscated identifiers to readable names and returns a rename map.",
    req: `{
  "source": "local IlIllIlI = 1; print(IlIllIlI)",
  "format": true
}`,
    res: `{
  "ok": true,
  "output": "local var_1 = 1\\nprint(var_1)\\n",
  "renameMap": [["IlIllIlI", "var_1"]]
}`,
  },
  {
    id: "beautify",
    method: "POST",
    path: "/api/beautify",
    summary: "Beautify Lua code",
    desc: "Formats Lua or Luau code with consistent indentation and spacing.",
    req: `{
  "source": "local a=1 print(a)",
  "keepComments": true
}`,
    res: `{
  "ok": true,
  "output": "local a = 1\\nprint(a)\\n"
}`,
  },
  {
    id: "fetcher",
    method: "POST",
    path: "/api/fetcher",
    summary: "Fetch authorized source URL",
    desc: "Fetches a public URL or a source you are authorized to access. It does not bypass third-party whitelist or authentication checks.",
    req: `{
  "url": "https://raw.githubusercontent.com/axom0022/moonveil-deobfuscator-byaxom/main/samples/v1.4.5/0083bfaa6011c3ba.lua"
}`,
    res: `{
  "ok": true,
  "url": "https://raw.githubusercontent.com/axom0022/moonveil-deobfuscator-byaxom/main/samples/v1.4.5/0083bfaa6011c3ba.lua",
  "status": 200,
  "output": "..."
}`,
  },
];

export function ApiDocsPage() {
  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">API reference</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>LuauXom Site API</h1>
        <p className="muted" style={{ marginTop: 12, maxWidth: 820, fontSize: 14.5, lineHeight: 1.7 }}>
          API reference for the local Express backend. Specialist tools are selected with the `tool` field on `/api/deobfuscate`; `voltfuscator` requires full source recovery, while `moonveil` may return an explicitly unverified candidate. The whitelist/auth fetcher is not integrated.
        </p>

        <div style={{ marginTop: 24, display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))" }}>
          <Panel title="Base URL"><div className="mono" style={{ fontSize: 12.5, color: "var(--accent)" }}>{typeof window !== "undefined" ? `${window.location.origin}/api` : "/api"}</div></Panel>
          <Panel title="Content type"><div className="mono" style={{ fontSize: 12.5 }}>application/json</div></Panel>
          <Panel title="Auth"><div className="mono" style={{ fontSize: 12.5 }}>No key required for public tools</div></Panel>
        </div>

        <div style={{ marginTop: 32, display: "flex", flexDirection: "column", gap: 16 }}>
          {ENDPOINTS.map((ep) => (
            <article key={ep.id} id={ep.id} className="panel" style={{ overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: "1px solid var(--line)", background: "var(--bg-sunken)", display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
                <span className="chip" style={{ borderColor: "rgba(138,43,35,0.4)", color: "var(--accent)" }}>{ep.method}</span>
                <span className="mono" style={{ fontSize: 13.5, color: "var(--fg)" }}>{ep.path}</span>
                <span className="mono faint" style={{ marginLeft: "auto", fontSize: 10.5, textTransform: "uppercase", letterSpacing: "0.12em" }}>{ep.summary}</span>
              </div>
              <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 16 }}>
                <p className="muted" style={{ fontSize: 13.5, lineHeight: 1.7 }}>{ep.desc}</p>
                <div style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
                  <div>
                    <div className="eyebrow" style={{ color: "var(--fg-3)", marginBottom: 8 }}>Request</div>
                    <CodeBlock code={ep.req} language="json" title="request.json" maxHeight={260} />
                  </div>
                  <div>
                    <div className="eyebrow" style={{ color: "var(--fg-3)", marginBottom: 8 }}>Response</div>
                    <CodeBlock code={ep.res} language="json" title="response.json" maxHeight={260} />
                  </div>
                </div>
              </div>
            </article>
          ))}
        </div>

        <div style={{ marginTop: 24 }}>
          <Panel title="MoonSec notes">
            <ul className="signal-list">
              <li><span className="signal-dot" />Use tool "moonsec" for MoonSec V2 and V3 scripts.</li>
              <li><span className="signal-dot" />The dedicated endpoint is POST /api/deobfuscate/moonsec.</li>
              <li><span className="signal-dot" />Optional fields: rename (boolean), format (boolean).</li>
              <li><span className="signal-dot" />Response includes output, steps, and detection metadata.</li>
            </ul>
          </Panel>
        </div>
      </div>
    </section>
  );
}
