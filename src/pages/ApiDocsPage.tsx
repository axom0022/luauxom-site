import { CodeBlock } from "../components/CodeBlock";
import { Panel } from "../components/DetectionReport";

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
const API_BASE = API_ORIGIN || "https://luauxom-api.onrender.com";
const requestExample = (path: string, payload?: object, method = "POST") => method === "GET"
  ? `curl -X GET "${API_BASE}${path}" -H "Accept: application/json"`
  : `curl -X ${method} "${API_BASE}${path}" -H "Content-Type: application/json" -H "Accept: application/json" --data-raw '${JSON.stringify(payload, null, 2)}'`;
const nodeExample = (path: string, payload?: object, method = "POST") => `// Save as api-example.mjs and run: node api-example.mjs (Node.js 18+)
const apiBase = process.env.LUAUXOM_API_BASE ?? "https://luauxom-api.onrender.com";
const response = await fetch(new URL(${JSON.stringify(path)}, apiBase), {
  method: ${JSON.stringify(method)},
  headers: { Accept: "application/json", ...( ${JSON.stringify(method)} === "GET" ? {} : { "Content-Type": "application/json" }) },
  ...( ${JSON.stringify(method)} === "GET" ? {} : { body: JSON.stringify(${payload ? JSON.stringify(payload, null, 2) : "{}"}) }),
});
const data = await response.json();
if (!response.ok) {
  console.error("API error " + response.status + ":", data);
  process.exitCode = 1;
} else {
  console.log(JSON.stringify(data, null, 2));
}`;

const ENDPOINTS = [
  {
    id: "detect",
    path: "/api/detect",
    summary: "Detect obfuscator family",
    desc: "Analyzes Lua or Luau source and returns a verdict, family matches, and source metrics. A clean source returns verdict \"clean\" and best: null.",
    req: requestExample("/api/detect", { source: 'print("hello")' }),
    node: nodeExample("/api/detect", { source: 'print("hello")' }),
    res: `HTTP/1.1 200 OK
Content-Type: application/json

{
  "ok": true,
  "verdict": "clean",
  "best": null,
  "hits": [],
  "summary": "No strong obfuscation signatures found.",
  "metrics": {
    "bytes": 14,
    "lines": 1,
    "longestLine": 14,
    "tokens": 4,
    "identifiers": 2,
    "uniqueIdentifiers": 2,
    "strings": 1,
    "escapes": 0,
    "comments": 0,
    "entropy": 0,
    "obfuscatedNames": 0,
    "obfuscatedRatio": 0
  }
}`,
  },
  {
    id: "deobfuscate",
    path: "/api/deobfuscate",
    summary: "Run a deobfuscator tool",
    desc: "Runs the selected tool (or generic recovery for tool: \"auto\"). Specialist tools are selected explicitly by tool slug. Generic options include maximum, dynamic, differential, and scriptKey; format and rename can also be set at the top level.",
    req: requestExample("/api/deobfuscate", { tool: "renamer", source: "local x=1\nprint(x)", format: false, rename: false }),
    node: nodeExample("/api/deobfuscate", { tool: "renamer", source: "local x=1\nprint(x)", format: false, rename: false }),
    res: `HTTP/1.1 200 OK
Content-Type: application/json

{
  "ok": true,
  "tool": "renamer",
  "engine": "axom0022/luau-renamer-by-axom",
  "ms": 646,
  "output": "--[[ deobfuscated by LuauXom Site Generic Deobfuscator\n\nour yt : https://youtube.com/@axos0022\n\nour discord (LuauXom server) : https://discord.gg/hX4sbTbXyM\n\n]]\n\nlocal x=1\nprint(x)",
  "log": "",
  "detection": {
    "verdict": "clean",
    "best": null,
    "hits": [],
    "summary": "No strong obfuscation signatures found.",
    "metrics": {
      "bytes": 18,
      "lines": 2,
      "longestLine": 9,
      "tokens": 8,
      "identifiers": 4,
      "uniqueIdentifiers": 3,
      "strings": 0,
      "escapes": 0,
      "comments": 0,
      "entropy": 0,
      "obfuscatedNames": 0,
      "obfuscatedRatio": 0
    }
  },
  "report": null,
  "sourceRecovered": null
}`,
    note: "The response includes the selected tool identifier, elapsed time (ms), output, logs, detection metadata, and recovery metadata. Results depend on the selected tool and input; a failed recovery can return HTTP 422.",
  },
  {
    id: "moonsec",
    path: "/api/deobfuscate/moonsec",
    summary: "MoonSec deobfuscator",
    desc: "Dedicated MoonSec route; it invokes the same specialist tool as tool: \"moonsec\" on /api/deobfuscate. Recovery can fail for a particular input; inspect the HTTP status, ok, error, and sourceRecovered fields rather than assuming success.",
    req: requestExample("/api/deobfuscate/moonsec", { source: "--[[ This file was protected with MoonSec V3 ]]\nreturn(function(...) ... end)(...)", format: false, rename: false }),
    node: nodeExample("/api/deobfuscate/moonsec", { source: "--[[ This file was protected with MoonSec V3 ]]\nreturn(function(...) ... end)(...)", format: false, rename: false }),
    res: `HTTP/1.1 422 Unprocessable Entity
Content-Type: application/json

{
  "ok": false,
  "tool": "moonsec",
  "engine": "axom0022/moonsec-deobfuscator-byaxom",
  "ms": 317,
  "error": "Selected upstream tool did not produce an output.",
  "log": "<diagnostic log; omitted here>",
  "report": null,
  "sourceRecovered": false,
  "detection": {
    "verdict": "identified",
    "best": {
      "id": "moonsec",
      "label": "MoonSec V2 V3",
      "confidence": 95,
      "score": 95,
      "signals": ["MoonSec header"],
      "blurb": ""
    },
    "hits": [
      {
        "id": "moonsec",
        "label": "MoonSec V2 V3",
        "confidence": 95,
        "score": 95,
        "signals": ["MoonSec header"],
        "blurb": ""
      }
    ],
    "summary": "MoonSec V2 V3 patterns detected.",
    "metrics": {
      "bytes": 82,
      "lines": 2,
      "longestLine": 47,
      "tokens": 25,
      "identifiers": 10,
      "uniqueIdentifiers": 10,
      "strings": 0,
      "escapes": 0,
      "comments": 1,
      "entropy": 0,
      "obfuscatedNames": 0,
      "obfuscatedRatio": 0
    }
  }
}`,
    note: "This is an example failure response from the specialist tool; successful recoveries return HTTP 200 with ok: true, output, and the same metadata fields. The diagnostic log above is abbreviated.",
  },
  {
    id: "rename",
    path: "/api/rename",
    summary: "Rename identifiers",
    desc: "Runs the identifier-renaming tool and returns its tool identifier, output, and log. The endpoint does not return a renameMap, and readable or unsupported identifiers may be left unchanged. Set format: false to skip its default formatting pass.",
    req: requestExample("/api/rename", { source: "local x=1\nprint(x)", format: false }),
    node: nodeExample("/api/rename", { source: "local x=1\nprint(x)", format: false }),
    res: `HTTP/1.1 200 OK
Content-Type: application/json

{
  "ok": true,
  "engine": "axom0022/luau-renamer-by-axom",
  "output": "local x=1\nprint(x)",
  "log": ""
}`,
  },
  {
    id: "beautify",
    path: "/api/beautify",
    summary: "Beautify Lua code",
    desc: "Formats the provided Lua or Luau source. The endpoint currently accepts source; additional request fields are ignored.",
    req: requestExample("/api/beautify", { source: "local a=1 print(a)" }),
    node: nodeExample("/api/beautify", { source: "local a=1 print(a)" }),
    res: `HTTP/1.1 200 OK
Content-Type: application/json

{
  "ok": true,
  "output": "local a=1 print(a)\n"
}`,
  },
  {
    id: "fetcher",
    path: "/api/fetcher",
    summary: "Fetch authorized source URL",
    desc: "Fetches a public URL or a source you are authorized to access. Provide url (or source). The response includes the normalized/final URL, fetch attempts, content metadata, and fetched output. It does not bypass third-party whitelist or authentication checks.",
    req: requestExample("/api/fetcher", { url: "https://raw.githubusercontent.com/axom0022/luauxom-site/main/README.md" }),
    node: nodeExample("/api/fetcher", { url: "https://raw.githubusercontent.com/axom0022/luauxom-site/main/README.md" }),
    res: `HTTP/1.1 200 OK
Content-Type: application/json

{
  "ok": true,
  "url": "https://raw.githubusercontent.com/axom0022/luauxom-site/main/README.md",
  "finalUrl": "https://raw.githubusercontent.com/axom0022/luauxom-site/main/README.md",
  "status": 200,
  "engine": "LuauXom Site Power Fetcher",
  "attempts": [
    { "strategy": "direct", "url": "https://raw.githubusercontent.com/axom0022/luauxom-site/main/README.md", "status": 200, "ok": true, "bytes": 882, "score": 36.764 }
  ],
  "embeddedUrls": [],
  "isLuarmor": false,
  "isJNKIE": false,
  "isFlowAuth": false,
  "bootstrapper": null,
  "recovery": null,
  "contentType": "text/plain; charset=utf-8",
  "bytes": 882,
  "extractedBytes": 882,
  "output": "<fetched response body; abbreviated>"
}`,
    note: "The live response can include more than one attempt. The output value above is abbreviated for readability; the API returns the fetched response body.",
  },
  {
    id: "plan",
    method: "GET",
    path: "/api/plan",
    summary: "Read IP-linked tier status",
    desc: "Returns the tier associated with the request's public IP, its source limit, cooldown, and whether persistent storage is active. Requests from devices sharing the same public IP share this entitlement.",
    req: requestExample("/api/plan", undefined, "GET"),
    node: nodeExample("/api/plan", undefined, "GET"),
    res: `HTTP/1.1 200 OK
Content-Type: application/json

{
  "ok": true,
  "tier": "free",
  "maxInputBytes": 1048576,
  "genericCooldownSeconds": 300,
  "expiresAt": null,
  "persistent": true,
  "plans": {
    "free": { "maxInputBytes": 1048576, "genericCooldownSeconds": 300 },
    "pro": { "maxInputBytes": 3145728, "genericCooldownSeconds": 180 },
    "vip": { "maxInputBytes": 10485760, "genericCooldownSeconds": 5 }
  }
}`,
  },
  {
    id: "redeem",
    method: "POST",
    path: "/api/plan/redeem",
    summary: "Redeem a tier code",
    desc: "Redeems a valid unexpired code for this public IP. Each successful redemption consumes one use; any device on the same public IP sees the resulting tier. The code is never returned by this endpoint.",
    req: requestExample("/api/plan/redeem", { code: "LUX-PRO-0123456789ABCDEF0123456789ABCDEF01234567" }),
    node: nodeExample("/api/plan/redeem", { code: "LUX-PRO-0123456789ABCDEF0123456789ABCDEF01234567" }),
    res: `HTTP/1.1 200 OK
Content-Type: application/json

{
  "ok": true,
  "plan": {
    "tier": "pro",
    "maxInputBytes": 3145728,
    "genericCooldownSeconds": 180,
    "expiresAt": "2027-01-31T23:59:00.000Z",
    "persistent": true
  },
  "alreadyRedeemed": false,
  "message": "Tier code redeemed for this public IP."
}`,
  },
];

export function ApiDocsPage() {
  const apiBase = API_ORIGIN || (typeof window !== "undefined" ? window.location.origin : "https://luauxom-api.onrender.com");
  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">API reference</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>LuauXom Site API</h1>
        <p className="muted" style={{ marginTop: 12, maxWidth: 820, fontSize: 14.5, lineHeight: 1.7 }}>
          Each example shows a complete curl request (method, URL, headers, and JSON body) followed by an example HTTP response. Replace the example source with your Lua/Luau input. No API key is required for these public endpoints; responses and timings can vary by input and selected tool.
        </p>

        <div style={{ marginTop: 24, display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))" }}>
          <Panel title="API base URL"><div className="mono" style={{ fontSize: 12.5, color: "var(--accent)", overflowWrap: "anywhere" }}>{apiBase}</div></Panel>
          <Panel title="Request content type"><div className="mono" style={{ fontSize: 12.5 }}>application/json</div></Panel>
          <Panel title="Authentication"><div className="mono" style={{ fontSize: 12.5 }}>No API key required</div></Panel>
        </div>

        <div style={{ marginTop: 32, display: "flex", flexDirection: "column", gap: 16 }}>
          {ENDPOINTS.map((ep) => (
            <article key={ep.id} id={ep.id} className="panel" style={{ overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: "1px solid var(--line)", background: "var(--bg-sunken)", display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
                <span className="chip" style={{ borderColor: "rgba(138,43,35,0.4)", color: "var(--accent)" }}>{(ep as { method?: string }).method || "POST"}</span>
                <span className="mono" style={{ fontSize: 13.5, color: "var(--fg)" }}>{ep.path}</span>
                <span className="mono faint" style={{ marginLeft: "auto", fontSize: 10.5, textTransform: "uppercase", letterSpacing: "0.12em" }}>{ep.summary}</span>
              </div>
              <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 16 }}>
                <p className="muted" style={{ fontSize: 13.5, lineHeight: 1.7 }}>{ep.desc}</p>
                <div style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
                  <div>
                    <div className="eyebrow" style={{ color: "var(--fg-3)", marginBottom: 8 }}>Full request</div>
                    <CodeBlock code={ep.req} language="plain" title="curl request" maxHeight={340} />
                  </div>
                  <div>
                    <div className="eyebrow" style={{ color: "var(--fg-3)", marginBottom: 8 }}>Example response</div>
                    <CodeBlock code={ep.res} language="json" title="HTTP response" maxHeight={400} />
                  </div>
                </div>
                <div>
                  <div className="eyebrow" style={{ color: "var(--fg-3)", marginBottom: 8 }}>Runnable Node.js example</div>
                  <CodeBlock code={ep.node} language="plain" title="api-example.mjs · Node.js 18+" maxHeight={360} />
                </div>
                {ep.note && <p className="muted" style={{ fontSize: 12.5, lineHeight: 1.6 }}>{ep.note}</p>}
              </div>
            </article>
          ))}
        </div>

        <div style={{ marginTop: 24 }}>
          <Panel title="Response and error notes">
            <ul className="signal-list">
              <li><span className="signal-dot" />All request bodies are JSON with Content-Type: application/json.</li>
              <li><span className="signal-dot" />Missing source or URL fields return HTTP 400 with an error message.</li>
              <li><span className="signal-dot" />The deobfuscation endpoints can return HTTP 422 when the selected tool cannot produce output; sourceRecovered: false is not a successful recovery.</li>
              <li><span className="signal-dot" />Oversized input returns HTTP 413; tier cooldowns return HTTP 429 with Retry-After; unavailable plan storage returns HTTP 503.</li>
              <li><span className="signal-dot" />The fetcher is for public or user-authorized URLs only; it does not bypass access controls.</li>
            </ul>
          </Panel>
          <Panel title="Owner-only code creation (Node.js CLI)">
            <p className="muted" style={{ marginBottom: 12, fontSize: 12.5, lineHeight: 1.7 }}>Do not put the owner password or its hash in frontend code, checked-in config, or command-line arguments. The Node CLI prompts with hidden input and sends the password only to the HTTPS API. It displays the generated code once.</p>
            <CodeBlock code={'node scripts/create-tier-code.mjs --tier pro --uses 5 --expires 2027-01-31T23:59:00Z'} language="plain" title="Run from the project directory" maxHeight={100} />
          </Panel>
        </div>
      </div>
    </section>
  );
}
