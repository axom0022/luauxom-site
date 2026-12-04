import { useEffect, useState } from "react";
import { CodeBlock } from "../components/CodeBlock";

export function DetectorSourcePage() {
  const [code, setCode] = useState("Loading detector source...");
  useEffect(() => {
    fetch("/detector-source.ts").then((r) => r.text()).then(setCode).catch(() => setCode("Failed to load detector source."));
  }, []);
  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">Detector</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>Detector source</h1>
        <p className="muted" style={{ marginTop: 12, maxWidth: 760, fontSize: 14.5, lineHeight: 1.7 }}>
          This is the single-file source for the LuauXom Site obfuscator detector. It includes family signatures, weighted scoring, and metrics.
        </p>
        <p style={{ marginTop: 12 }}><a href="/detector-source.ts" className="link-underline mono" style={{ fontSize: 12, color: "var(--accent)" }}>Open raw detector source</a></p>
        <div style={{ marginTop: 24 }}>
          <CodeBlock code={code} language="plain" title="detector-source.ts" maxHeight={900} />
        </div>
      </div>
    </section>
  );
}
