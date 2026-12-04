import { Github } from "lucide-react";

const REPOS = [
  { name: "axom0022/voltfuscator-deobfuscator-byaxom", url: "https://github.com/axom0022/voltfuscator-deobfuscator-byaxom", desc: "Integrated Voltfuscator v8/v8.1 CLI; output is returned only when its full-source recovery gate passes.", lang: "Python", status: "Integrated" },
  { name: "axom0022/moonsec-deobfuscator-byaxom", url: "https://github.com/axom0022/moonsec-deobfuscator-byaxom", desc: "Dedicated backend route; variant support is incomplete, and unsupported inputs fail closed rather than using generic fallback.", lang: "Python", status: "Variant-limited" },
  { name: "axom0022/moonveil-deobfuscator-byaxom", url: "https://github.com/axom0022/moonveil-deobfuscator-byaxom", desc: "Integrated bounded MoonVeil analyzer. Candidate outputs are explicitly marked unverified; the upstream tool does not certify source equivalence.", lang: "Python", status: "Candidate analysis" },
  { name: "axom0022/luau-whlist-fetcher-byaxom", url: "https://github.com/axom0022/luau-whlist-fetcher-byaxom", desc: "Reference only. The site does not bypass third-party whitelist/auth access controls. Use the existing Fetcher only for public or user-authorized source URLs.", lang: "Python/Luau", status: "Not integrated" },
  { name: "axom0022/ironbrew2-deobfuscator", url: "https://github.com/axom0022/ironbrew2-deobfuscator", desc: "Integrated IronBrew2/AztupBrew recovery engine.", lang: "Python", status: "Integrated" },
  { name: "axom0022/wynfuscate-deobf-byaxom", url: "https://github.com/axom0022/wynfuscate-deobf-byaxom", desc: "Integrated WPT3 candidate-lift path. The site reads only the explicit .deobf.lua output and labels it unverified.", lang: "Python", status: "Candidate lift" },
  { name: "axom0022/luaobfuscator-deobf-byaxom", url: "https://github.com/axom0022/luaobfuscator-deobf-byaxom", desc: "Integrated LuaObfuscator.com deobfuscation engine.", lang: "Python", status: "Integrated" },
  { name: "axom0022/77fuscator-deobfuscator-byaxom", url: "https://github.com/axom0022/77fuscator-deobfuscator-byaxom", desc: "Upstream unpack stage is present, but its CLI reports that stage-two source lifting is not implemented. Site fails closed instead of labeling chunks or diagnostics as recovered Lua.", lang: "Python", status: "Partial upstream" },
  { name: "axom0022/hidelat-deobfuscator-byaxom", url: "https://github.com/axom0022/hidelat-deobfuscator-byaxom", desc: "Integrated HideLat engine.", lang: "Lua/Python", status: "Integrated" },
  { name: "axom0022/prometheus-deobfuscator-byaxom", url: "https://github.com/axom0022/prometheus-deobfuscator-byaxom", desc: "Integrated Prometheus and WeAreDevs recovery.", lang: "JavaScript", status: "Integrated" },
  { name: "axom0022/luau-renamer-by-axom", url: "https://github.com/axom0022/luau-renamer-by-axom", desc: "Integrated Luau identifier renamer.", lang: "Python", status: "Integrated" },
  { name: "prostone4/Prometheus-Deobfuscator", url: "https://github.com/prostone4/Prometheus-Deobfuscator", desc: "Additional Prometheus/WeAreDevs engine reference.", lang: "JavaScript", status: "Reference" },
  { name: "Tweety0ff/luraph-v15.2-deobf", url: "https://github.com/Tweety0ff/luraph-v15.2-deobf", desc: "Luraph V15.2 deobfuscator reference.", lang: "Lua", status: "Reference" },
  { name: "LuauGhidra/LuauGhidra", url: "https://github.com/LuauGhidra/LuauGhidra", desc: "LuauGhidra engines including Luraph-focused tools.", lang: "Mixed", status: "Reference" },
  { name: "larpcorrupt/luraph-v15-v14.x-deobfuscator", url: "https://github.com/larpcorrupt/luraph-v15-v14.x-deobfuscator", desc: "Luraph v14.x/v15.x deobfuscator reference.", lang: "Mixed", status: "Reference" },
];

export function ReposPage() {
  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">References</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>Repositories and references</h1>
        <p className="muted" style={{ marginTop: 12, maxWidth: 760, fontSize: 14.5, lineHeight: 1.7 }}>
          Each card distinguishes an executable site integration from a reference or candidate-only analyzer. “Integrated” means the site has an explicit backend route; individual inputs can still be unsupported.
        </p>
        <div style={{ marginTop: 32, display: "grid", gap: 12 }}>
          {REPOS.map((r) => (
            <article key={r.url} className="panel" style={{ padding: 20, display: "flex", flexWrap: "wrap", gap: 12, alignItems: "flex-start", justifyContent: "space-between" }}>
              <div style={{ minWidth: 0, flex: 1 }}>
                <a href={r.url} target="_blank" rel="noreferrer noopener" style={{ fontFamily: "var(--font-display)", fontSize: 20, fontWeight: 600, color: "var(--fg)" }}>{r.name}</a>
                <p className="muted" style={{ marginTop: 6, fontSize: 13.5, lineHeight: 1.7 }}>{r.desc}</p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <span className="chip">{r.lang}</span>
                <span className="chip">{r.status}</span>
                <a href={r.url} target="_blank" rel="noreferrer noopener" className="btn btn-ghost btn-sm"><Github size={13} /> Open</a>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
