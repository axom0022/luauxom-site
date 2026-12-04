import { useCallback, useEffect, useState } from "react";
import { Check, Clock3, Database, KeyRound } from "lucide-react";
import { apiUrl } from "../lib/api";
import { PLAN_TIERS, type PlanTier } from "../lib/plans";
import { Panel } from "../components/DetectionReport";

async function readPlanResponse(response: Response) {
  const text = await response.text();
  let data: any;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error(`Plan API returned a non-JSON response (HTTP ${response.status}). The API service needs its tier routes deployed before plans can be used.`);
  }
  if (!response.ok || !data?.ok) throw new Error(data?.error || `Plan API request failed (HTTP ${response.status}).`);
  return data;
}

interface PlanStatus {
  tier: PlanTier;
  maxInputBytes: number;
  genericCooldownSeconds: number;
  expiresAt: string | null;
  persistent: boolean;
}

export function PlansPage() {
  const [plan, setPlan] = useState<PlanStatus | null>(null);
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const loadPlan = useCallback(async () => {
    try {
      const response = await fetch(apiUrl("/api/plan"));
      const data = await readPlanResponse(response);
      setPlan(data);
      setError("");
    } catch (err: any) {
      setError(err?.message || "Could not load plan status.");
    }
  }, []);

  useEffect(() => { void loadPlan(); }, [loadPlan]);

  async function redeem(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    setError("");
    try {
      const response = await fetch(apiUrl("/api/plan/redeem"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: code.trim() }),
      });
      const data = await readPlanResponse(response);
      setPlan(data.plan);
      setCode("");
      setMessage(data.message || "Tier code redeemed for this public IP.");
    } catch (err: any) {
      setError(err?.message || "Could not redeem that code.");
    } finally {
      setBusy(false);
    }
  }

  const current = plan?.tier || "free";
  return (
    <section className="section">
      <div className="shell">
        <span className="eyebrow">Plans</span>
        <h1 style={{ marginTop: 14, fontSize: "clamp(2rem,5vw,3rem)" }}>Choose your recovery limits</h1>
        <p className="muted" style={{ marginTop: 12, maxWidth: 760, lineHeight: 1.7 }}>
          The tier is assigned to your public IP. Devices using the same home router usually share that public IP and tier. The server enforces input size and Generic cooldowns.
        </p>

        <div className="card-grid" style={{ marginTop: 26 }}>
          {PLAN_TIERS.map((tier) => (
            <article key={tier.id} className="panel" style={{ padding: 20, borderColor: current === tier.id ? "var(--accent)" : "var(--line)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <h2 style={{ fontSize: 21 }}>{tier.name}</h2>
                {current === tier.id && <span className="chip" style={{ color: "var(--ok)" }}>Current</span>}
              </div>
              <ul className="signal-list" style={{ marginTop: 16 }}>
                <li><span className="signal-dot" /><span><strong>{tier.inputLabel}</strong> maximum source input</span></li>
                <li><span className="signal-dot" /><span><strong>{tier.cooldownLabel}</strong> between Generic recoveries</span></li>
              </ul>
            </article>
          ))}
        </div>

        <div style={{ marginTop: 24, display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
          <Panel title="Your current tier" icon={<Check size={13} />}>
            <div className="mono" style={{ fontSize: 14, color: "var(--accent)" }}>{plan ? current.toUpperCase() : error ? "STATUS UNAVAILABLE" : "Checking…"}</div>
            {plan?.expiresAt && <p className="muted" style={{ marginTop: 8, fontSize: 12 }}>Expires {new Date(plan.expiresAt).toLocaleString()}</p>}
            {!plan?.persistent && <p className="muted" style={{ marginTop: 10, fontSize: 12, lineHeight: 1.6 }}><Database size={12} style={{ verticalAlign: "middle", marginRight: 5 }} />Persistent code redemption is awaiting PostgreSQL configuration; Free limits still apply.</p>}
          </Panel>
          <Panel title="Redeem a tier code" icon={<KeyRound size={13} />}>
            <form onSubmit={redeem} style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              <input value={code} onChange={(event) => setCode(event.target.value)} autoComplete="off" spellCheck={false} placeholder="LUX-PRO-… or LUX-VIP-…" aria-label="Tier code" style={{ flex: "1 1 220px", minWidth: 0, background: "var(--bg-sunken)", color: "var(--fg)", border: "1px solid var(--line)", padding: "9px 10px", fontFamily: "var(--mono)", fontSize: 12 }} />
              <button className="btn btn-primary btn-sm" type="submit" disabled={busy || !code.trim()}>{busy ? "Checking…" : "Redeem"}</button>
            </form>
            {message && <p role="status" className="muted" style={{ marginTop: 10, color: "var(--ok)", fontSize: 12 }}>{message}</p>}
            {error && <p role="alert" className="muted" style={{ marginTop: 10, color: "var(--danger)", fontSize: 12 }}>{error}</p>}
          </Panel>
        </div>
        <p className="muted" style={{ marginTop: 18, fontSize: 12, lineHeight: 1.6 }}><Clock3 size={12} style={{ verticalAlign: "middle", marginRight: 5 }} />Cooldowns are checked server-side; the client timer is not used as the access control.</p>
      </div>
    </section>
  );
}
