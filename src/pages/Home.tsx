import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Radar, ShieldCheck, Cpu, FileCode2, Boxes, Github, Check, Lock, Download } from "lucide-react";
import { ToolCard } from "../components/ToolCard";
import { TOOLS } from "../lib/tools";

export function SectionHead({ eyebrow, title, body, align = "center" }: { eyebrow: string; title: string; body?: string; align?: "center" | "left" }) {
  return (
    <div className={`section-head ${align === "center" ? "center" : ""}`}>
      <span className="eyebrow">{eyebrow}</span>
      <h2>{title}</h2>
      {body && <p>{body}</p>}
    </div>
  );
}

function BeforeAfter() {
  const [side, setSide] = useState<"before" | "after">("after");
  const before = `return(function(...)
local IlIllIlIlIlIlIlIlIlIlIl=string.char
local t={72,101,108,108,111,44,32,119,111,114,108,100,33}
local function dec(t)local r={} for i=1,#t do
r[i]=IlIllIlIlIlIlIlIlIlIlIl(t[i]) end
return table.concat(r) end
print(dec(t))
end)(...)`;
  const after = `-- Deobfuscated with LuauXom Site
print("Hello, world!")`;
  return (
    <figure className="hero-panel">
      <figcaption className="hero-panel-head">
        <span>Real static recovery example</span>
        <span className="seg">
          <button type="button" className={side === "before" ? "active" : ""} onClick={() => setSide("before")}>before</button>
          <button type="button" className={side === "after" ? "active" : ""} onClick={() => setSide("after")}>after</button>
        </span>
      </figcaption>
      <pre>{side === "before" ? before : after}</pre>
      <figcaption className="hero-panel-foot">{side === "before" ? "Input: obfuscated string.char table pattern" : "Output: readable recovered script"}</figcaption>
    </figure>
  );
}

export function Home() {
  const stats = [
    { value: String(TOOLS.length), label: "tools available", icon: Check },
    { value: "Real", label: "static engines", icon: Cpu },
    { value: "0", label: "sign up required", icon: Lock },
    { value: "Browser", label: "local execution", icon: ShieldCheck },
  ];

  return (
    <>
      <section className="hero">
        <div className="shell hero-grid">
          <div>
            <span className="chip" style={{ borderColor: "rgba(138,43,35,0.4)", background: "var(--accent-wash)", color: "var(--accent)" }}>Lua and Luau deobfuscation toolkit</span>
            <h1>Read the script behind the script</h1>
            <p className="hero-lead">
              LuauXom Site is a classic deobfuscation workspace for Lua and Luau. Detect the obfuscator, run the matching tool, rename identifiers, beautify code, and fetch bootstrapped loaders with clear results.
            </p>
            <div className="hero-actions">
              <Link to="/tool/detect" className="btn btn-primary"><Radar size={14} /> Open Detector</Link>
              <Link to="/tools" className="btn btn-ghost">Browse all tools <ArrowRight size={14} /></Link>
            </div>
            <ul className="hero-bullets">
              <li>No sign up</li>
              <li>Classic theme</li>
              <li>Real tool actions</li>
              <li>API docs included</li>
            </ul>
          </div>
          <BeforeAfter />
        </div>
      </section>

      <section className="stats">
        <div className="shell stats-grid">
          {stats.map((s) => (
            <div key={s.label} className="stat">
              <s.icon size={16} />
              <div className="stat-value">{s.value}</div>
              <div className="stat-label">{s.label}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="section">
        <div className="shell">
          <SectionHead eyebrow="The toolkit" title="Tools with the right action" body="Deobfuscators deobfuscate, the renamer renames, the beautifier beautifies, the detector detects, and the fetcher fetches. No fake button labels." />
          <div className="card-grid">
            {TOOLS.map((tool, i) => <ToolCard key={tool.slug} tool={tool} index={i} />)}
          </div>
        </div>
      </section>

      <section className="section-sunken section-border">
        <div className="shell">
          <SectionHead eyebrow="How it works" title="Three steps from dump to source" body="A simple workflow with clear output." />
          <div className="steps-grid">
            <div className="step"><div className="step-num">01</div><div className="step-icon"><FileCode2 size={17} /></div><h3>Paste the script</h3><p>Paste Lua or Luau source, upload a file, or load a sample fixture.</p></div>
            <div className="step"><div className="step-num">02</div><div className="step-icon"><Radar size={17} /></div><h3>Detect the family</h3><p>The detector scores known obfuscator families and shows matched signals and confidence.</p></div>
            <div className="step"><div className="step-num">03</div><div className="step-icon"><Cpu size={17} /></div><h3>Run the right tool</h3><p>Open the matching tool and run its own action. The output, report, and metrics stay visible.</p></div>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="shell">
          <SectionHead eyebrow="Built for clarity" title="Classic interface, real results" body="No text gradients, no modern gimmicks, no fake terminal showcase. Just tools that work." />
          <div className="feature-grid">
            <div className="feature"><ShieldCheck size={18} /><h3>Local execution</h3><p>Tools run in your browser. Your script stays in your session.</p></div>
            <div className="feature"><Cpu size={18} /><h3>Per-tool engines</h3><p>Each tool uses its own engine configuration and action label.</p></div>
            <div className="feature"><Boxes size={18} /><h3>Detector source</h3><p>The detector includes a raw source page so the logic can be inspected.</p></div>
            <div className="feature"><Download size={18} /><h3>Authorized URL Fetcher</h3><p>Fetch public or user-authorized Lua/Luau URLs; no third-party auth bypass.</p></div>
            <div className="feature"><Github size={18} /><h3>Reference repos</h3><p>Tools are linked to their upstream reference repositories.</p></div>
            <div className="feature"><FileCode2 size={18} /><h3>Readable output</h3><p>Reports, metrics, and rename maps make changes visible.</p></div>
          </div>
        </div>
      </section>
    </>
  );
}
