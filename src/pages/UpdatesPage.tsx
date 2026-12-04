export function UpdatesPage() {
  const releases = [
    { version: "1.0.0", date: "2026-11-23", title: "Initial LuauXom Site release", items: [
      "Launched LuauXom Site with classic light and dark themes.",
      "Added Obfuscator Detector with confidence scoring and detector source page.",
      "Added Prometheus, MoonSec, Luraph, IronBrew2, LuaObfuscator, 77fuscator, HideLat, GoofyScator, PSU, Hercules, and SnowVeil tools.",
      "Added Luau Renamer, Lua Beautifier, and Authorized Source Fetcher.",
      "Added Voltfuscator v8/v8.1 full-recovery CLI integration, wYnFuscate candidate-lift integration, and MoonVeil bounded candidate-analysis integration.",
      "Added engine health checks and runnable sample fixtures for Voltfuscator and MoonVeil.",
      "Whitelist/auth fetcher is listed as reference-only; third-party access-control bypass is not integrated.",
      "Added API documentation including MoonSec endpoint details."
    ]},
  ];
  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">Changelog</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>Updates</h1>
        <div style={{ marginTop: 32, display: "flex", flexDirection: "column", gap: 16 }}>
          {releases.map((r) => (
            <article key={r.version} className="panel" style={{ overflow: "hidden" }}>
              <div style={{ padding: "14px 20px", borderBottom: "1px solid var(--line)", background: "var(--bg-sunken)", display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
                <span className="mono" style={{ color: "var(--accent)", fontWeight: 600 }}>v{r.version}</span>
                <span style={{ fontFamily: "var(--font-display)", fontSize: 16, fontWeight: 600 }}>{r.title}</span>
                <span className="mono faint" style={{ marginLeft: "auto", fontSize: 10.5, textTransform: "uppercase", letterSpacing: "0.12em" }}>{r.date}</span>
              </div>
              <ul style={{ padding: 20, display: "flex", flexDirection: "column", gap: 10 }}>
                {r.items.map((item) => <li key={item} className="muted" style={{ fontSize: 13.5, lineHeight: 1.7, display: "flex", gap: 10 }}><span style={{ width: 4, height: 4, background: "var(--accent)", marginTop: 9, flexShrink: 0 }} />{item}</li>)}
              </ul>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
