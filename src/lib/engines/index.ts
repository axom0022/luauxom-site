import { beautifyLua, renameIdentifiers, runPipeline, type PipelineOptions, type PipelineResult, type StepLog } from "../lua/pipeline";
import { computeMetrics, detectObfuscation } from "../lua/detect";
import type { Tool } from "../tools";
import { apiUrl } from "../api";

export interface EngineInfo { id: string; label: string; repo?: string; fellBack?: boolean; error?: string; progress: string[] }
export interface ToolResult extends PipelineResult {
  engine: EngineInfo;
  py?: { report: string; files: string[]; version: string; runMs: number; log: string };
  upstream?: { prometheus: boolean; weight: number; required: number; evidence: {label:string;weight:number}[]; shapes: Record<string,boolean>; reasons: string[] };
  report?: Record<string, any> | null;
  sourceRecovered?: boolean | null;
}

function mkResult(code: string, steps: StepLog[], beforeSrc: string, afterCode: string, ms: number, engine: EngineInfo, renameMap: [string,string][] = []): ToolResult {
  const before = computeMetrics(beforeSrc);
  const after = computeMetrics(afterCode);
  const detection = detectObfuscation(beforeSrc);
  return { code: afterCode, steps, before, after, detection, ms, renameMap, engine };
}

async function runFetcher(source: string, options?: any): Promise<ToolResult> {
  const t0 = performance.now();
  const urlMatch = source.match(/https?:\/\/[^\s"'<>]+/);
  const url = urlMatch ? urlMatch[0] : source.trim();
  const scriptKey = String(options?.scriptKey || options?.script_key || '').trim();
  const steps: StepLog[] = [];
  const engine: EngineInfo = { id: "fetcher", label: "LuauXom Site Fetcher", progress: [] };
  if (!/^https?:\/\//i.test(url)) {
    return mkResult(source, [{ id: "fetch", label: "Fetch", ms: 0, count: 0, detail: "No URL found in input.", error: "Provide a loader URL to fetch." }], source, source, performance.now()-t0, { ...engine, error: "No URL found" });
  }

  try {
    const r = await fetch(apiUrl('/api/fetcher'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url, script_key: scriptKey }) });
    const data = await r.json().catch(() => null);
    if (data) {
      const ok = !!data.ok;
      const text = String(data.output || '');
      const recovery = data.recovery || null;
      const detailParts = [`Fetched ${url} (HTTP ${data.status}).`];
      if (data.bootstrapper) detailParts.push(`Bootstrapper: ${data.bootstrapper}.`);
      if (recovery?.resolved) detailParts.push('Recovered final payload.');
      else if (recovery?.needsKey) detailParts.push('SCRIPT_KEY required for full recovery.');
      else if (recovery?.message) detailParts.push(String(recovery.message));
      steps.push({ id: "fetch", label: "Fetch loader", ms: performance.now()-t0, count: ok ? 1 : 0, detail: detailParts.join(' '), error: ok ? undefined : String(data.error || `HTTP ${data.status}`) });

      const header = [
        '-- LuauXom Site Fetcher',
        `-- Source URL: ${url}`,
        `-- HTTP status: ${data.status}`,
        data.finalUrl && data.finalUrl !== url ? `-- Final URL: ${data.finalUrl}` : null,
        data.bootstrapper ? `-- Bootstrapper: ${data.bootstrapper}` : null,
        recovery?.resolved ? '-- Recovery: resolved' : null,
        recovery?.needsKey ? '-- Recovery: SCRIPT_KEY required for full recovery' : null,
        recovery?.message && !recovery?.resolved ? `-- Note: ${String(recovery.message).replace(/\n/g,' ')}` : null,
        recovery?.error ? `-- Recovery error: ${String(recovery.error).replace(/\n/g,' ')}` : null,
        '',
      ].filter(Boolean).join('\n');
      const out = header + '\n' + text;
      return mkResult(source, steps, source, out, performance.now()-t0, { ...engine, label: String(data.engine || "LuauXom Site Backend Fetcher") });
    }
  } catch (e: any) {
    steps.push({ id: "fetch", label: "Fetch loader", ms: performance.now()-t0, count: 0, detail: String(e?.message || e), error: String(e?.message || e) });
  }

  // fallback direct fetch
  try {
    const res = await fetch(url, { method: "GET" });
    const text = await res.text();
    const ok = res.ok;
    steps.push({ id: "fetch", label: "Fetch loader", ms: performance.now()-t0, count: ok ? 1 : 0, detail: ok ? `Fetched ${url} (HTTP ${res.status}).` : `Request returned HTTP ${res.status}.`, error: ok ? undefined : `HTTP ${res.status}` });
    const out = `-- LuauXom Site Fetcher\n-- Source URL: ${url}\n-- HTTP status: ${res.status}\n\n${text}`;
    return mkResult(source, steps, source, out, performance.now()-t0, engine);
  } catch (e: any) {
    const msg = String(e?.message || e);
    steps.push({ id: "fetch", label: "Fetch loader", ms: performance.now()-t0, count: 0, detail: "Fetch failed.", error: msg });
    const fallback = `-- LuauXom Site Fetcher\n-- Source URL: ${url}\n-- Fetch failed: ${msg}\n`;
    return mkResult(source, steps, source, fallback, performance.now()-t0, { ...engine, error: msg });
  }
}

export async function runTool(tool: Tool, source: string, opts?: { options?: PipelineOptions; onProgress?: (s: string) => void }): Promise<ToolResult> {
  const options = opts?.options || tool.preset;
  opts?.onProgress?.(`Running ${tool.short}...`);

  if (tool.mode === "fetch") return runFetcher(source, options as any);

  if (tool.mode === "detect") {
    const t0 = performance.now();
    const detection = detectObfuscation(source);
    const before = computeMetrics(source);
    const steps: StepLog[] = [{
      id: "detect", label: "Detection", ms: performance.now()-t0, count: detection.hits.length,
      detail: detection.best ? `Best match: ${detection.best.label} (${detection.best.confidence}% confidence).` : "No strong family match."
    }];
    return { code: "", steps, before, after: before, detection, ms: performance.now()-t0, renameMap: [], engine: { id: "detect", label: "LuauXom Site Detector", progress: ["Analyzed signatures", "Scored families"] } };
  }

  if (tool.mode === "rename") {
    const t0 = performance.now();
    try {
      const resp = await fetch(apiUrl('/api/rename'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source, format: options.format }),
      });
      const data = await resp.json().catch(() => null);
      const steps: StepLog[] = [{ id: "rename", label: "Renamer", ms: performance.now()-t0, count: 1, detail: data?.ok ? `Ran ${data.engine || 'renamer'}.` : String(data?.error || 'Renamer failed') , error: data?.ok ? undefined : String(data?.error || 'Renamer failed') }];
      let code = data?.ok && data.output ? String(data.output) : source;
      if (data?.ok && options.banner) code = "-- Renamed with LuauXom Site\n" + code;
      return mkResult(source, steps, source, code, performance.now()-t0, { id: "renamer", label: data?.engine || "LuauXom Site Renamer", repo: tool.repoUrl, error: data?.ok ? undefined : String(data?.error || 'Renamer failed'), progress: [data?.ok ? "Renamed identifiers" : "Error"] });
    } catch (e: any) {
      const msg = e?.message || String(e);
      return mkResult(source, [{ id: "rename", label: "Renamer", ms: performance.now()-t0, count: 0, detail: msg, error: msg }], source, source, performance.now()-t0, { id: "renamer", label: "LuauXom Site Renamer", repo: tool.repoUrl, error: msg, progress: ["Error"] });
    }
  }

  if (tool.mode === "beautify") {
    const t0 = performance.now();
    const code = beautifyLua(source, options.comments);
    const steps: StepLog[] = [{ id: "format", label: "Beautifier", ms: performance.now()-t0, count: 1, detail: "Formatted Lua source." }];
    return mkResult(source, steps, source, code, performance.now()-t0, { id: "beautifier", label: "LuauXom Site Beautifier", progress: ["Formatted source"] });
  }

  const t0 = performance.now();
  // Backend real engine only - no browser fallback, no static pass
  try {
    const resp = await fetch(apiUrl('/api/deobfuscate'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, tool: tool.slug, script_key: (options as any).scriptKey || '', options: { rename: options.rename, format: options.format, dynamic: !!(options as any).dynamic, maximum: !!(options as any).maximum, differential: !!(options as any).differential, scriptKey: (options as any).scriptKey || '' } }),
    });
    const data = await resp.json().catch(() => null);
    if (data && data.ok && data.output && String(data.output).trim()) {
      const before = computeMetrics(source);
      const after = computeMetrics(data.output);
      const detection = data.detection || detectObfuscation(source);
      const report = data.report || null;
      const sourceRecovered = data.sourceRecovered ?? report?.recovery_complete ?? null;
      const detail = sourceRecovered === false
        ? `Ran ${data.engine || tool.engineNote}. Candidate exported; original-source recovery and equivalence are not verified.`
        : tool.engineId === 'wynfuscate'
          ? `Ran ${data.engine || tool.engineNote}. Lifted Lua candidate exported; equivalence is not verified.`
          : `Ran ${data.engine || tool.engineNote}.`;
      const steps: StepLog[] = [
        { id: 'backend', label: 'Engine', ms: data.ms || (performance.now()-t0), count: 1, detail },
      ];
      return { code: data.output, steps, before, after, detection, ms: performance.now()-t0, renameMap: [], report, sourceRecovered,
        engine: { id: tool.engineId, label: data.engine || tool.engineNote, repo: tool.repoUrl, progress: ['Real engine'] } };
    }
    const errMsg = String(data?.error || data?.log || `Engine failed (HTTP ${resp.status})`);
    const outCode = (data && data.output && String(data.output).trim()) ? String(data.output) : source;
    const before = computeMetrics(source);
    const after = computeMetrics(outCode);
    const detection = data?.detection || detectObfuscation(source);
    const steps: StepLog[] = [{ id: 'backend', label: 'Engine', ms: performance.now()-t0, count: 0, detail: errMsg, error: errMsg }];
    return { code: outCode, steps, before, after, detection, ms: performance.now()-t0, renameMap: [], engine: { id: tool.engineId, label: data?.engine || tool.engineNote, repo: tool.repoUrl, error: errMsg, progress: ['Error'] } };
  } catch (e: any) {
    const errMsg = e?.message || String(e);
    const before = computeMetrics(source);
    const detection = detectObfuscation(source);
    const steps: StepLog[] = [{ id: 'backend', label: 'Engine', ms: performance.now()-t0, count: 0, detail: errMsg, error: errMsg }];
    return { code: source, steps, before, after: before, detection, ms: performance.now()-t0, renameMap: [], engine: { id: tool.engineId, label: tool.engineNote, repo: tool.repoUrl, error: errMsg, progress: ['Error'] } };
  }
}
