import { Link } from "react-router-dom";
import { CheckCircle2, CircleSlash, Fingerprint, ShieldAlert, ArrowRight } from "lucide-react";
import type { DetectionResult } from "../lib/lua/detect";
import { formatBytes, formatNumber } from "../lib/format";

const VERDICT_META = {
  identified: { label: "Identified", color: "var(--accent)", icon: CheckCircle2 },
  likely: { label: "Probable match", color: "var(--warn)", icon: ShieldAlert },
  unknown: { label: "Obfuscated, unknown family", color: "var(--violet)", icon: ShieldAlert },
  clean: { label: "Not obfuscated", color: "var(--cyan)", icon: CircleSlash },
} as const;

const FAMILY_EMBLEMS: Record<string, string> = {
  moonveil: "/tool-icons/moonveil.webp",
  luraph: "/tool-icons/luraph.webp",
  ironbrew: "/tool-icons/ironbrew2.webp",
  luaobfuscator: "/tool-icons/luaobfuscator.webp",
  goofyscator: "/tool-icons/goofyscator.webp",
  jayfuscator: "/tool-icons/jayfuscator.webp",
  boronide: "/tool-icons/boronide.webp",
  snowveil: "/tool-icons/snowveil.webp",
  voltfuscator: "/tool-icons/voltfuscator.jpeg",
  moonsec: "/tool-icons/moonsec.jpeg",
  wynfuscate: "/tool-icons/wynfuscate.png",
};

const FAMILY_TO_TOOL: Record<string, string> = {
  prometheus: "prometheus-byaxom",
  moonsec: "moonsec",
  moonveil: "moonveil",
  wynfuscate: "wynfuscate",
  voltfuscator: "voltfuscator",
  luraph: "luraph-v15-2-tweety",
  ironbrew: "ironbrew2",
  luaobfuscator: "luaobfuscator-byaxom",
  goofyscator: "goofyscator",
  hidelat: "hidelat-byaxom",
  fuscator77: "77fuscator-byaxom",
  psu: "psu",
  hercules: "hercules",
  luarmor: "fetcher",
};

export function Panel({ title, icon, children, right }: { title: string; icon?: React.ReactNode; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <section className="report-panel">
      <header className="report-head">
        <h4 className="report-head-title">{icon}{title}</h4>
        {right}
      </header>
      <div className="report-body">{children}</div>
    </section>
  );
}

export function Metric({ label, value, highlight = false }: { label: string; value: string; highlight?: boolean }) {
  return (
    <div className="kv">
      <div className="kv-label">{label}</div>
      <div className={`kv-value ${highlight ? "accent" : ""}`}>{value}</div>
    </div>
  );
}

function ConfidenceDial({ value, color }: { value: number; color: string }) {
  const r = 34;
  const c = 2 * Math.PI * r;
  return (
    <div className="det-dial">
      <svg viewBox="0 0 84 84">
        <circle cx="42" cy="42" r={r} fill="none" stroke="var(--line-strong)" strokeWidth="6" />
        <circle cx="42" cy="42" r={r} fill="none" stroke={color} strokeWidth="6" strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c - (c * value) / 100} />
      </svg>
      <div style={{ textAlign: "center" }}>
        <div className="det-dial-val" style={{ color }}>{value}%</div>
        <div className="det-dial-lbl">conf</div>
      </div>
    </div>
  );
}

export function DetectionReport({ result }: { result: DetectionResult }) {
  const meta = VERDICT_META[result.verdict];
  const Icon = meta.icon;
  const best = result.best;
  const recommended = best ? FAMILY_TO_TOOL[best.id] : undefined;

  return (
    <div className="stack">
      <div className="det-hero">
        <div className="det-hero-top">
          <div style={{ minWidth: 0 }}>
            <span className="det-verdict" style={{ color: meta.color }}><Icon size={13} /> {meta.label}</span>
            <h3 className="det-family" style={{ display: "flex", alignItems: "center", gap: 9 }}>
              {best && FAMILY_EMBLEMS[best.id] && <img src={FAMILY_EMBLEMS[best.id]} alt="" width={28} height={28} style={{ width: 28, height: 28, objectFit: "contain", flexShrink: 0 }} />}
              {best ? best.label : "No match"}
            </h3>
            <p className="det-summary">{result.summary}</p>
            {best?.blurb && <p className="det-summary" style={{ marginTop: 12, borderLeft: "2px solid var(--line-strong)", paddingLeft: 12 }}>{best.blurb}</p>}
          </div>
          {best && <ConfidenceDial value={best.confidence} color={meta.color} />}
        </div>
        <div className="pill-row">
          {recommended && <Link to={`/tool/${recommended}`} className="btn btn-primary btn-sm">Open the matching tool <ArrowRight size={13} /></Link>}
          <Link to="/detector-source" className="btn btn-ghost btn-sm">View detector source</Link>
        </div>
      </div>

      {best && best.signals.length > 0 && (
        <Panel title="Matched signals" icon={<Fingerprint size={13} />}>
          <ul className="signal-list">
            {best.signals.map((s) => <li key={s}><span className="signal-dot" />{s}</li>)}
          </ul>
        </Panel>
      )}

      <Panel title="All families scored">
        <ul className="bar-list">
          {result.hits.length === 0 && <li className="mono faint" style={{ fontSize: 12 }}>No family scored above zero.</li>}
          {result.hits.map((hit) => (
            <li key={hit.id}>
              <div className="bar-row-top">
                <span style={{ display: "flex", alignItems: "center", gap: 7 }}>
                  {FAMILY_EMBLEMS[hit.id] && <img src={FAMILY_EMBLEMS[hit.id]} alt="" width={18} height={18} style={{ width: 18, height: 18, objectFit: "contain", flexShrink: 0 }} />}
                  {hit.label}
                </span>
                <span>{hit.confidence}%, score {hit.score}</span>
              </div>
              <div className="bar-track"><div className="bar-fill" style={{ width: `${hit.confidence}%`, background: hit.accent }} /></div>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel title="Script metrics">
        <div className="kv-grid">
          <Metric label="Size" value={formatBytes(result.metrics.bytes)} />
          <Metric label="Lines" value={formatNumber(result.metrics.lines)} />
          <Metric label="Longest line" value={formatNumber(result.metrics.longestLine)} />
          <Metric label="Tokens" value={formatNumber(result.metrics.tokens)} />
          <Metric label="Identifiers" value={formatNumber(result.metrics.identifiers)} />
          <Metric label="Unique names" value={formatNumber(result.metrics.uniqueIdentifiers)} />
          <Metric label="String literals" value={formatNumber(result.metrics.strings)} />
          <Metric label="Escape seqs" value={formatNumber(result.metrics.escapes)} />
          <Metric label="Comments" value={formatNumber(result.metrics.comments)} />
          <Metric label="Entropy" value={`${result.metrics.entropy.toFixed(2)} b/c`} />
          <Metric label="Generated names" value={`${result.metrics.obfuscatedNames} (${result.metrics.obfuscatedRatio}%)`} highlight={result.metrics.obfuscatedRatio > 30} />
          <Metric label="Verdict" value={meta.label} highlight />
        </div>
      </Panel>
    </div>
  );
}
