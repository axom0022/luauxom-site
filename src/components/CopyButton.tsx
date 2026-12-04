import { useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import { copyText } from "../lib/format";

export function CopyButton({ text, label = "Copy", compact = false }: { text: string; label?: string; compact?: boolean }) {
  const [done, setDone] = useState(false);
  useEffect(() => {
    if (!done) return;
    const t = window.setTimeout(() => setDone(false), 1600);
    return () => window.clearTimeout(t);
  }, [done]);
  return (
    <button
      type="button"
      className={`copy-btn ${done ? "done" : ""}`}
      aria-label={done ? "Copied" : label}
      onClick={async () => { const ok = await copyText(text); if (ok) setDone(true); }}
    >
      {done ? <Check size={12} /> : <Copy size={12} />}
      {!compact && (done ? "Copied" : label)}
    </button>
  );
}
