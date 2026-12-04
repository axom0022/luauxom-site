import { Link } from "react-router-dom";
import { Radar, Check } from "lucide-react";
import { ToolCard } from "../components/ToolCard";
import { TOOLS } from "../lib/tools";

export function ToolsPage() {
  return (
    <>
      <section className="section-sunken" style={{ padding: "56px 0" }}>
        <div className="shell">
          <span className="eyebrow">Toolkit</span>
          <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)", lineHeight: 1.08 }}>Every tool has a clear job</h1>
          <p className="muted" style={{ marginTop: 16, maxWidth: 760, fontSize: 15, lineHeight: 1.7 }}>
            LuauXom Site provides detector, deobfuscators, static sample and environment inspectors, renamer, beautifier, and fetcher tools. Each tool has a focused action. Not sure where to start? Run the detector first.
          </p>
          <div className="pill-row" style={{ marginTop: 24 }}>
            <Link to="/tool/detect" className="btn btn-primary"><Radar size={14} /> Run Detector</Link>
          </div>
        </div>
      </section>
      <section className="section">
        <div className="shell">
          <h2 style={{ fontSize: 21, display: "flex", alignItems: "center", gap: 10, color: "var(--ok)" }}><Check size={17} /> Available tools</h2>
          <div className="card-grid">
            {TOOLS.map((tool, i) => <ToolCard key={tool.slug} tool={tool} index={i} />)}
          </div>
        </div>
      </section>
    </>
  );
}
