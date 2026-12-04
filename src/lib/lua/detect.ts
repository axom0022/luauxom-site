export interface Signal { label: string; weight: number; }
export interface FamilyHit {
  id: string; label: string; accent: string; confidence: number; score: number; signals: string[]; blurb: string;
}
export interface Metrics {
  bytes: number; lines: number; longestLine: number; tokens: number; identifiers: number;
  uniqueIdentifiers: number; strings: number; escapes: number; comments: number; entropy: number;
  obfuscatedNames: number; obfuscatedRatio: number;
}
export interface DetectionResult {
  verdict: "identified" | "likely" | "unknown" | "clean";
  best: FamilyHit | null;
  hits: FamilyHit[];
  summary: string;
  metrics: Metrics;
  upstream?: { prometheus: boolean; weight: number; required: number; evidence: {label:string;weight:number}[]; shapes: Record<string, boolean>; reasons: string[] };
}

export interface FamilyDef {
  id: string; label: string; accent: string; blurb: string;
  signals: { label: string; weight: number; test: (src: string, m: Metrics) => boolean }[];
}

function shannon(s: string): number {
  if (!s.length) return 0;
  const freq = new Map<string, number>();
  for (let i = 0; i < s.length; i++) freq.set(s[i], (freq.get(s[i]) || 0) + 1);
  let e = 0;
  for (const c of freq.values()) { const p = c / s.length; e -= p * Math.log2(p); }
  return e;
}

export function computeMetrics(src: string): Metrics {
  const bytes = new TextEncoder().encode(src).length;
  const linesArr = src.split(/\r?\n/);
  const lines = linesArr.length;
  const longestLine = linesArr.reduce((m, l) => Math.max(m, l.length), 0);
  const tokens = (src.match(/[A-Za-z_][A-Za-z0-9_]*|0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|"([^"\\]|\\.)*"|'([^'\\]|\\.)*'|==|~=|<=|>=|\.\.\.?|::|[^\s]/g) || []).length;
  const idents = src.match(/\b[A-Za-z_][A-Za-z0-9_]*\b/g) || [];
  const uniqueIdentifiers = new Set(idents).size;
  const strings = (src.match(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\[(=*)\[[\s\S]*?\]\1\]/g) || []).length;
  const escapes = (src.match(/\\x[0-9a-fA-F]{2}|\\u\{[0-9a-fA-F]+\}|\\\d{1,3}|\\[abfnrtv"'\\]/g) || []).length;
  const comments = (src.match(/--\[(=*)\[[\s\S]*?\]\1\]|--[^\n\r]*/g) || []).length;
  const obfPattern = /\b(?:[Il1O0]{5,}|[A-Za-z_]{1,2}\d{2,}|_[0-9A-Fa-f]{8,}|[A-Za-z_][A-Za-z0-9_]{24,})\b/g;
  const obfuscatedNames = (idents.filter((x) => obfPattern.test(x)).length);
  const obfuscatedRatio = idents.length ? Math.round((obfuscatedNames / idents.length) * 100) : 0;
  return { bytes, lines, longestLine, tokens, identifiers: idents.length, uniqueIdentifiers, strings, escapes, comments, entropy: shannon(src), obfuscatedNames, obfuscatedRatio };
}

export const FAMILIES: FamilyDef[] = [
  {
    id: "prometheus", label: "Prometheus", accent: "#8a2b23",
    blurb: "Prometheus obfuscator and forks like WeAreDevs. Common patterns include string arrays, split wrappers, VM blocks, and heavy identifier mangling.",
    signals: [
      { label: "Prometheus marker or header", weight: 35, test: (s) => /prometheus|PROMETHEUS|This file was protected with Prometheus/i.test(s) },
      { label: "Large numeric char table with string.char", weight: 20, test: (s) => /string\.char/.test(s) && /\{\s*\d{1,3}(?:\s*,\s*\d{1,3}){20,}/.test(s) },
      { label: "Bit32 bxor and byte decode loop", weight: 15, test: (s) => /bit32|bxor/.test(s) && /string\.byte/.test(s) && /for\s+\w+\s*=/.test(s) },
      { label: "Table concat rebuild pattern", weight: 10, test: (s) => /table\.concat/.test(s) && /string\.char/.test(s) },
      { label: "Very long single line or packed dump", weight: 8, test: (_s, m) => m.longestLine > 2000 || m.obfuscatedRatio > 35 },
      { label: "WeAreDevs fork marker", weight: 18, test: (s) => /wearedevs|WRD/i.test(s) },
    ],
  },
  {
    id: "moonsec", label: "MoonSec V2 V3", accent: "#3d4a7a",
    blurb: "MoonSec VM obfuscator. Scripts often include MoonSec headers, bytecode tables, and a custom VM dispatcher.",
    signals: [
      { label: "MoonSec header", weight: 40, test: (s) => /MoonSec|This file was protected with MoonSec/i.test(s) },
      { label: "Byte table with escaped decimal bytes", weight: 18, test: (s) => /\\\d{2,3}(?:\\\d{2,3}){20,}/.test(s) },
      { label: "VM style dispatcher and opcode table", weight: 14, test: (s) => /while\s+true\s+do/.test(s) && /if\s+\w+\s*[<=>]/.test(s) && /\b\d{1,4}\b/.test(s) },
      { label: "String byte and char decode loop", weight: 10, test: (s) => /string\.byte/.test(s) && /string\.char/.test(s) && /table\.concat/.test(s) },
      { label: "Luraph like not present but heavy mangling", weight: 6, test: (_s, m) => m.obfuscatedRatio > 30 },
    ],
  },
  {
    id: "luraph", label: "Luraph", accent: "#23606b",
    blurb: "Luraph commercial VM obfuscator. Known markers include LPH identifiers, init functions, and VM payloads.",
    signals: [
      { label: "LPH marker", weight: 45, test: (s) => /LPH[-_!]|Luraph|luraph/i.test(s) },
      { label: "LPH_NO_VIRTUALIZE or similar macro names", weight: 20, test: (s) => /LPH_NO_VIRTUALIZE|LPH_JIT|LPH_ENCFUNC/i.test(s) },
      { label: "VM style numeric opcode dispatch", weight: 12, test: (s) => /while\s+true\s+do/.test(s) && /local\s+\w+\s*=\s*\w+\[\w+\]/.test(s) },
      { label: "Bit xor decode helper", weight: 8, test: (s) => /bit32\.bxor|bxor|\bxor\b/.test(s) },
      { label: "High entropy packed source", weight: 6, test: (_s, m) => m.entropy > 5.4 && m.longestLine > 500 },
    ],
  },
  {
    id: "ironbrew", label: "IronBrew", accent: "#8a6412",
    blurb: "IronBrew and forked VM obfuscators. Often contain VM loops, large constant pools, and deserialize stubs.",
    signals: [
      { label: "IronBrew marker", weight: 40, test: (s) => /IronBrew|IB2|AztupBrew/i.test(s) },
      { label: "Bytecode deserialize pattern", weight: 15, test: (s) => /string\.byte/.test(s) && /bit32/.test(s) && /while/.test(s) },
      { label: "Large instruction table constants", weight: 12, test: (s) => /\{\s*\{[^{}]*\d+[^{}]*\}(?:\s*,\s*\{[^{}]*\d+[^{}]*\}){10,}/.test(s) },
      { label: "VM interpreter loop", weight: 10, test: (s) => /while\s+true\s+do[\s\S]*?local\s+\w+\s*=\s*\w+\[\w+\]/.test(s) },
    ],
  },
  {
    id: "luaobfuscator", label: "LuaObfuscator.com", accent: "#2f6b3a",
    blurb: "LuaObfuscator.com output. Typically uses v0, v1, v2 style locals, string.byte/char loops, and bit32 bxor.",
    signals: [
      { label: "LuaObfuscator header", weight: 45, test: (s) => /luaobfuscator\.com|Obfuscated with LuaObfuscator/i.test(s) },
      { label: "v0 v1 v2 local alias chain", weight: 18, test: (s) => /local\s+v0\s*=/.test(s) && /local\s+v1\s*=/.test(s) },
      { label: "BXOR char decode loop", weight: 12, test: (s) => /bxor/.test(s) && /string\.char/.test(s) && /string\.byte/.test(s) },
      { label: "Table insert concat pattern", weight: 8, test: (s) => /table\.insert/.test(s) && /table\.concat/.test(s) },
    ],
  },
  {
    id: "wynfuscate", label: "wYnFuscate", accent: "#417a8a",
    blurb: "wYnFuscate WPT-family VM obfuscation. The specialized recovery tool selects only its lifted Lua candidate, not diagnostic artifacts, and does not certify equivalence.",
    signals: [
      { label: "wYnFuscate marker/version", weight: 50, test: (s) => /wYnFuscate|wynfuscate/i.test(s) },
      { label: "WPT serialized VM structure", weight: 14, test: (s) => /WPT[34]/.test(s) && /prototype|dispatch/i.test(s) },
    ],
  },
  {
    id: "voltfuscator", label: "Voltfuscator", accent: "#c07a27",
    blurb: "Voltfuscator v8/v8.1 uses version banners, encrypted string pools, and a custom VM wrapper. The dedicated tool requires complete source recovery before exporting.",
    signals: [
      { label: "Voltfuscator banner/version", weight: 50, test: (s) => /Voltfuscator(?:\s+v?8(?:\.1)?)?/i.test(s) },
      { label: "Voltfuscator global wrapper", weight: 15, test: (s) => /__voltfuscator_[A-Za-z0-9_]+/.test(s) },
      { label: "Encoded VM string pools", weight: 10, test: (s) => /string\\.gsub/.test(s) && /string\\.byte/.test(s) && /string\\.char/.test(s) },
    ],
  },
  {
    id: "moonveil", label: "MoonVeil", accent: "#526b9d",
    blurb: "MoonVeil versioned VM wrappers. The dedicated profile tool exports static candidates only when it can identify one; candidates are not equivalence-certified.",
    signals: [
      { label: "MoonVeil banner/version", weight: 50, test: (s) => /MoonVeil(?:\s+Obfuscator)?\s+v?\d+(?:\.\d+)+/i.test(s) },
      { label: "MoonVeil VM wrapper structure", weight: 14, test: (s) => /MoonVeil/i.test(s) && /table\.unpack/.test(s) && /getmetatable/.test(s) },
    ],
  },
  {
    id: "goofyscator", label: "GoofyScator", accent: "#7a4a2b",
    blurb: "GoofyScator Lua obfuscation with table-driven indirection and encoded strings.",
    signals: [
      { label: "GoofyScator marker", weight: 45, test: (s) => /goofyscator|GoofyScator/i.test(s) },
      { label: "Encoded string table and char rebuild", weight: 15, test: (s) => /string\.char/.test(s) && /table\.concat/.test(s) },
      { label: "Heavy numeric table payload", weight: 10, test: (s) => /\{\s*-?\d+(?:\s*,\s*-?\d+){40,}\s*\}/.test(s) },
    ],
  },
  {
    id: "hidelat", label: "HideLat", accent: "#5a4b8a",
    blurb: "HideLat obfuscation patterns with encoded payloads and wrapper functions.",
    signals: [
      { label: "HideLat marker", weight: 45, test: (s) => /hidelat|HideLat/i.test(s) },
      { label: "Loadstring wrapper", weight: 15, test: (s) => /loadstring|load\(/.test(s) && /string\.char|bit32/.test(s) },
      { label: "Long encoded payload", weight: 10, test: (_s, m) => m.longestLine > 1500 },
    ],
  },
  {
    id: "fuscator77", label: "77fuscator", accent: "#6b5b2f",
    blurb: "77fuscator patterns with obfuscated identifiers and encoded strings.",
    signals: [
      { label: "77fuscator marker", weight: 45, test: (s) => /77fuscator|77FUSCATOR/i.test(s) },
      { label: "Encoded char array", weight: 15, test: (s) => /string\.char/.test(s) && /\{\s*\d+(?:\s*,\s*\d+){20,}/.test(s) },
      { label: "High obfuscation ratio", weight: 8, test: (_s, m) => m.obfuscatedRatio > 30 },
    ],
  },
  {
    id: "psu", label: "PSU", accent: "#4a6a7a",
    blurb: "PSU obfuscation family. Often has PSU markers, VM-like dispatch, and encoded constants.",
    signals: [
      { label: "PSU marker", weight: 45, test: (s) => /PSU|psu obfuscator|Obfuscated by PSU/i.test(s) },
      { label: "VM dispatch loop", weight: 12, test: (s) => /while\s+true\s+do/.test(s) && /break/.test(s) },
      { label: "Encoded strings", weight: 10, test: (s) => /string\.char/.test(s) && /string\.byte/.test(s) },
    ],
  },
  {
    id: "hercules", label: "Hercules", accent: "#7a3d3d",
    blurb: "Hercules obfuscator patterns including control flow flattening and encoded constants.",
    signals: [
      { label: "Hercules marker", weight: 45, test: (s) => /hercules|HERCULES/i.test(s) },
      { label: "State machine dispatch", weight: 12, test: (s) => /while\s+true\s+do/.test(s) && /local\s+\w+\s*=\s*\d+/.test(s) },
      { label: "String decode routine", weight: 10, test: (s) => /string\.char/.test(s) && /table\.concat/.test(s) },
    ],
  },
  {
    id: "luarmor", label: "Luarmor bootstrapper", accent: "#2b5a7a",
    blurb: "Luarmor loader scripts that fetch and execute remote protected payloads.",
    signals: [
      { label: "Luarmor API URL", weight: 50, test: (s) => /api\.luarmor\.net\/files\/v\d+\/loaders\//i.test(s) },
      { label: "loadstring game HttpGet pattern", weight: 20, test: (s) => /loadstring/.test(s) && /HttpGet|httpget/i.test(s) },
      { label: "script_key or Luarmor globals", weight: 15, test: (s) => /script_key|LRM_|luarmor/i.test(s) },
    ],
  },
];

export function detectObfuscation(src: string): DetectionResult {
  const metrics = computeMetrics(src);
  const hits: FamilyHit[] = [];
  for (const fam of FAMILIES) {
    const matched: string[] = [];
    let score = 0;
    for (const sig of fam.signals) {
      try {
        if (sig.test(src, metrics)) { score += sig.weight; matched.push(sig.label); }
      } catch {}
    }
    if (score > 0) {
      const confidence = Math.max(5, Math.min(99, Math.round(100 * (1 - Math.exp(-score / 45)))));
      hits.push({ id: fam.id, label: fam.label, accent: fam.accent, confidence, score, signals: matched, blurb: fam.blurb });
    }
  }
  hits.sort((a, b) => b.score - a.score || b.confidence - a.confidence);

  const best = hits[0] || null;
  let verdict: DetectionResult["verdict"] = "clean";
  let summary = "No strong obfuscation signatures were found. The script looks mostly readable.";
  if (best) {
    if (best.confidence >= 70) { verdict = "identified"; summary = `${best.label} patterns were detected with high confidence.`; }
    else if (best.confidence >= 40) { verdict = "likely"; summary = `${best.label} patterns were detected, but confidence is moderate.`; }
    else { verdict = "unknown"; summary = "Some obfuscation signals were found, but no family matched strongly."; }
  } else if (metrics.obfuscatedRatio > 25 || metrics.entropy > 5.3) {
    verdict = "unknown";
    summary = "The script has obfuscation-like characteristics, but no known family signature matched strongly.";
  }

  return { verdict, best, hits, summary, metrics };
}
