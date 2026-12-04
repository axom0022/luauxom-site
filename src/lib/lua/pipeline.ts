import { computeMetrics, detectObfuscation, type DetectionResult, type Metrics } from "./detect";

export interface PipelineOptions {
  unwrap: boolean;
  strings: boolean;
  calls: boolean;
  constants: boolean;
  deadCode: boolean;
  rename: boolean;
  format: boolean;
  comments: boolean;
  banner: boolean;
  dynamic?: boolean;
  scriptKey?: string;
  maximum?: boolean;
  differential?: boolean;
}

export interface StepLog {
  id: string;
  label: string;
  ms: number;
  count: number;
  detail: string;
  error?: string;
  skipped?: boolean;
}

export interface PipelineResult {
  code: string;
  steps: StepLog[];
  before: Metrics;
  after: Metrics;
  detection: DetectionResult;
  ms: number;
  renameMap: [string, string][];
}

const BANNER = "-- Deobfuscated with LuauXom Site\n";

function step(id: string, label: string, src: string, fn: (s: string) => { code: string; count: number; detail: string } | string): { src: string; log: StepLog } {
  const t0 = performance.now();
  try {
    const r = fn(src);
    const out = typeof r === "string" ? { code: r, count: r !== src ? 1 : 0, detail: r !== src ? "Applied." : "No changes." } : r;
    return { src: out.code, log: { id, label, ms: performance.now() - t0, count: out.count, detail: out.detail } };
  } catch (e: any) {
    return { src, log: { id, label, ms: performance.now() - t0, count: 0, detail: "Step failed.", error: String(e?.message || e) } };
  }
}

function decodeLuaEscapes(s: string): string {
  // decode \ddd, \xHH, \u{...}, common escapes inside a Lua string body (no quotes)
  let out = "";
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch !== "\\") { out += ch; continue; }
    const n = s[i + 1];
    if (n === undefined) { out += "\\"; continue; }
    if (n === "a") { out += "\x07"; i++; continue; }
    if (n === "b") { out += "\b"; i++; continue; }
    if (n === "f") { out += "\f"; i++; continue; }
    if (n === "n") { out += "\n"; i++; continue; }
    if (n === "r") { out += "\r"; i++; continue; }
    if (n === "t") { out += "\t"; i++; continue; }
    if (n === "v") { out += "\v"; i++; continue; }
    if (n === "\\" || n === '"' || n === "'") { out += n; i++; continue; }
    if (n === "z") { i++; while (/\s/.test(s[i + 1] || "")) i++; continue; }
    if (/[0-9]/.test(n)) {
      let j = i + 1; let num = "";
      while (j < s.length && /[0-9]/.test(s[j]) && num.length < 3) { num += s[j]; j++; }
      const v = parseInt(num, 10);
      if (v >= 0 && v <= 255) { out += String.fromCharCode(v); i = j - 1; continue; }
    }
    if (n === "x") {
      const hex = s.slice(i + 2, i + 4);
      if (/^[0-9a-fA-F]{2}$/.test(hex)) { out += String.fromCharCode(parseInt(hex, 16)); i += 3; continue; }
    }
    if (n === "u" && s[i + 2] === "{") {
      let j = i + 3; let hex = "";
      while (j < s.length && /[0-9a-fA-F]/.test(s[j])) { hex += s[j]; j++; }
      if (s[j] === "}" && hex.length > 0) { try { out += String.fromCodePoint(parseInt(hex, 16)); i = j; continue; } catch {} }
    }
    out += n; i++;
  }
  return out;
}

function encodeLuaString(val: string): string {
  // prefer short quoted string; escape as needed
  let out = '"';
  for (let i = 0; i < val.length; i++) {
    const c = val[i];
    const code = val.charCodeAt(i);
    if (c === "\\") out += "\\\\";
    else if (c === '"') out += '\\"';
    else if (c === "\n") out += "\\n";
    else if (c === "\r") out += "\\r";
    else if (c === "\t") out += "\\t";
    else if (c === "\0") out += "\\0";
    else if (code < 32 || code === 127) out += "\\" + code;
    else out += c;
  }
  out += '"';
  return out;
}

export function unescapeStrings(src: string): { code: string; count: number; detail: string } {
  let count = 0;
  const code = src.replace(/"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'/g, (m, dq, sq) => {
    const body = dq ?? sq ?? "";
    if (!/\\(\d{1,3}|x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|[abfnrtv"'\\z])/.test(body)) return m;
    const decoded = decodeLuaEscapes(body);
    count++;
    return encodeLuaString(decoded);
  });
  return { code, count, detail: count ? `Decoded ${count} escaped string literals.` : "No escaped string literals needed decoding." };
}

function foldStringCharConcat(src: string): { code: string; count: number; detail: string } {
  let count = 0;
  // string.char(72,101,108,108,111)
  let code = src.replace(/string\.char\(\s*([0-9,\s]+)\s*\)/g, (_m, nums) => {
    const parts = nums.split(",").map((x: string) => x.trim()).filter(Boolean);
    if (!parts.length) return _m;
    const chars: number[] = [];
    for (const p of parts) {
      if (!/^\d+$/.test(p)) return _m;
      const v = parseInt(p, 10);
      if (v < 0 || v > 255) return _m;
      chars.push(v);
    }
    count++;
    return encodeLuaString(String.fromCharCode(...chars));
  });

  // table.concat({...}) where all elements are string literals
  code = code.replace(/table\.concat\(\s*\{([\s\S]*?)\}\s*(?:,\s*("[^"]*"|'[^']*'))?\s*\)/g, (_m, inner, sepLit) => {
    const sep = sepLit ? decodeLuaEscapes(sepLit.slice(1, -1)) : "";
    const items: string[] = [];
    const re = /"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|(\d+)/g;
    let mm: RegExpExecArray | null;
    let consumed = "";
    while ((mm = re.exec(inner))) {
      consumed += mm[0];
      if (mm[1] !== undefined) items.push(decodeLuaEscapes(mm[1]));
      else if (mm[2] !== undefined) items.push(decodeLuaEscapes(mm[2]));
      else return _m; // numbers in concat not safe to assume char
    }
    // ensure inner is mostly just those literals and commas/spaces
    const stripped = inner.replace(/"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|[\s,]/g, "");
    if (stripped.length !== 0) return _m;
    if (items.length === 0) return _m;
    count++;
    return encodeLuaString(items.join(sep));
  });
  return { code, count, detail: count ? `Folded ${count} string.char or table.concat expressions.` : "No foldable string.char or table.concat expressions found." };
}

function foldConstants(src: string): { code: string; count: number; detail: string } {
  let count = 0;
  let code = src;
  // simple numeric arithmetic in parentheses or standalone: (1 + 2), 10 - 3, 2 * 4
  const arith = /(\(\s*-?\d+(?:\.\d+)?\s*[+\-*\/%^]\s*-?\d+(?:\.\d+)?\s*\)|-?\b\d+(?:\.\d+)?\s*[+\-*]\s*-?\d+(?:\.\d+)?\b)/g;
  for (let pass = 0; pass < 3; pass++) {
    const next = code.replace(arith, (m) => {
      const expr = m.replace(/[()]/g, "").trim();
      const mm = expr.match(/^(-?\d+(?:\.\d+)?)\s*([+\-*\/%^])\s*(-?\d+(?:\.\d+)?)$/);
      if (!mm) return m;
      const a = parseFloat(mm[1]); const op = mm[2]; const b = parseFloat(mm[3]);
      let r: number | null = null;
      if (op === "+") r = a + b;
      else if (op === "-") r = a - b;
      else if (op === "*") r = a * b;
      else if (op === "/" && b !== 0) r = a / b;
      else if (op === "%") r = a % b;
      else if (op === "^") r = Math.pow(a, b);
      if (r === null || !Number.isFinite(r)) return m;
      const s = Number.isInteger(r) ? String(r) : String(r);
      if (s.length > 20) return m;
      count++;
      return s;
    });
    if (next === code) break;
    code = next;
  }
  // simple string concatenation "a".."b"
  for (let pass = 0; pass < 3; pass++) {
    const next = code.replace(/"((?:[^"\\]|\\.)*)"\s*\.\.\s*"((?:[^"\\]|\\.)*)"/g, (_m, a, b) => {
      count++;
      return encodeLuaString(decodeLuaEscapes(a) + decodeLuaEscapes(b));
    });
    if (next === code) break;
    code = next;
  }
  return { code, count, detail: count ? `Folded ${count} constant expressions.` : "No foldable constant expressions found." };
}

function unwrapLoadstring(src: string): { code: string; count: number; detail: string } {
  let count = 0;
  // loadstring("...")() or load("...")() with plain literal - only unwrap if it looks like source
  const code = src.replace(/\b(?:loadstring|load)\(\s*"((?:[^"\\]|\\.)*)"\s*\)\s*\(\s*\)/g, (_m, body) => {
    const decoded = decodeLuaEscapes(body);
    if (decoded.length < 4) return _m;
    if (!/[A-Za-z_]/.test(decoded)) return _m;
    count++;
    return "\n" + decoded + "\n";
  });
  return { code, count, detail: count ? `Unwrapped ${count} loadstring payloads.` : "No literal loadstring wrappers found." };
}

function stripComments(src: string): { code: string; count: number; detail: string } {
  let count = 0;
  const code = src.replace(/--\[(=*)\[[\s\S]*?\]\1\]|--[^\n\r]*/g, (m) => { count++; return ""; });
  return { code, count, detail: count ? `Removed ${count} comments.` : "No comments removed." };
}

function inlineSimpleAliases(src: string): { code: string; count: number; detail: string } {
  // inline `local a = string.char` style simple aliases where safe (limited)
  let count = 0;
  let code = src;
  const aliasRe = /^\s*local\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(string\.char|string\.byte|table\.concat|table\.insert|math\.floor|string\.sub|string\.gsub|bit32\.bxor|bit32\.band|bit32\.bor)\s*;?\s*$/gm;
  let m: RegExpExecArray | null;
  const aliases: {name: string; value: string}[] = [];
  while ((m = aliasRe.exec(src))) aliases.push({ name: m[1], value: m[2] });
  for (const a of aliases.slice(0, 30)) {
    const useRe = new RegExp(`\\b${a.name}\\b`, "g");
    const uses = (code.match(useRe) || []).length;
    if (uses > 1 && uses < 200) {
      // replace uses after definition, but simplest is replace all and remove def line
      code = code.replace(new RegExp(`^\\s*local\\s+${a.name}\\s*=\\s*${a.value.replace(/\./g, "\\.")}\\s*;?\\s*\\n?`, "m"), "");
      code = code.replace(useRe, a.value);
      count++;
    }
  }
  return { code, count, detail: count ? `Inlined ${count} simple aliases.` : "No safe simple aliases to inline." };
}

export function beautifyLua(src: string, keepComments = true): string {
  // lightweight formatter: normalizes indentation and spacing
  let s = src.replace(/\r\n/g, "\n").replace(/\t/g, "    ");
  if (!keepComments) s = stripComments(s).code;
  // split into lines, basic indent
  const rawLines = s.split("\n");
  const out: string[] = [];
  let indent = 0;
  const indentUnit = "    ";
  const decRe = /^\s*(end|else|elseif\b.*\bthen\b|until\b.*|elseif\b.*)\b/;
  const incRe = /\b(function\b.*\)\s*$|then\s*$|do\s*$|repeat\s*$|\belse\s*$|\belseif\b.*\bthen\s*$)\b/;
  const openMid = /^\s*(else\b|elseif\b)/;
  const closeStart = /^\s*(end\b|until\b|else\b|elseif\b)/;
  for (let raw of rawLines) {
    let line = raw.trim();
    if (!line) { if (out.length && out[out.length - 1] !== "") out.push(""); continue; }
    // normalize spaces
    line = line.replace(/\s+/g, " ");
    let dec = 0;
    if (closeStart.test(line)) dec = 1;
    indent = Math.max(0, indent - dec);
    out.push(indentUnit.repeat(indent) + line);
    // compute increase
    let inc = 0;
    // count block opens and closes on line roughly
    const opens = (line.match(/\b(function|if|for|while|repeat)\b/g) || []).length;
    const doOpens = (line.match(/\bdo\b/g) || []).length;
    const thenOpens = (line.match(/\bthen\b/g) || []).length;
    const ends = (line.match(/\bend\b/g) || []).length;
    const untils = (line.match(/\buntil\b/g) || []).length;
    const elses = (line.match(/\belse\b/g) || []).length;
    const elseifs = (line.match(/\belseif\b/g) || []).length;
    // simple heuristic
    if (/\b(function\b.*\)|then|do|repeat)\s*$/.test(line) || /^\s*else\s*$/.test(line) || /^\s*elseif\b.*\bthen\s*$/.test(line)) {
      // but not one-liners
      const oneLiner = /\b(function\b.*\).*\bend\b|\bif\b.*\bthen\b.*\bend\b|\bfor\b.*\bdo\b.*\bend\b|\bwhile\b.*\bdo\b.*\bend\b)/.test(line);
      if (!oneLiner) inc = 1;
    }
    // adjust for inline end
    const inlineEnds = (line.match(/\bend\b/g) || []).length;
    if (inlineEnds > 0 && !/^\s*end\b/.test(line)) {
      // could be one-liner; don't increase if it closes
      if (/\bthen\b.*\bend\b|\bdo\b.*\bend\b|\brepeat\b.*\buntil\b/.test(line)) inc = 0;
    }
    indent += inc;
  }
  // collapse multiple blank lines
  const collapsed: string[] = [];
  for (const l of out) {
    if (l === "" && collapsed[collapsed.length - 1] === "") continue;
    collapsed.push(l);
  }
  return collapsed.join("\n").trim() + "\n";
}

const LUA_KEYWORDS = new Set(["and","break","do","else","elseif","end","false","for","function","goto","if","in","local","nil","not","or","repeat","return","then","true","until","while","continue"]);

export function renameIdentifiers(src: string): { code: string; count: number; detail: string; map: [string, string][] } {
  // heuristic renamer: renames obfuscated-looking identifiers that aren't keywords/globals
  const GLOBALS = new Set(["_G","_VERSION","print","warn","error","type","typeof","tostring","tonumber","pcall","xpcall","pairs","ipairs","next","select","unpack","table","string","math","bit32","buffer","coroutine","task","game","workspace","script","Instance","Vector3","Vector2","CFrame","Color3","UDim2","Enum","require","loadstring","load","getfenv","setfenv","rawget","rawset","rawequal","setmetatable","getmetatable","newproxy","assert","collectgarbage","utf8","os","io","debug","shared"]);
  const identRe = /\b[A-Za-z_][A-Za-z0-9_]*\b/g;
  const ids = src.match(identRe) || [];
  const freq = new Map<string, number>();
  for (const id of ids) freq.set(id, (freq.get(id) || 0) + 1);
  const obf = (id: string) => /^(?:[Il1O0]{4,}|[A-Za-z_][A-Za-z0-9_]{22,}|_0x[0-9a-fA-F]+|[A-Za-z_]{1,2}\d{3,}|l+I+l+)$/.test(id) || (id.length >= 16 && /^[A-Za-z0-9_]+$/.test(id) && !/[aeiou]/i.test(id));
  const candidates = Array.from(freq.keys()).filter((id) => !LUA_KEYWORDS.has(id) && !GLOBALS.has(id) && obf(id));
  candidates.sort((a, b) => (freq.get(b)! - freq.get(a)!));
  const map = new Map<string, string>();
  let vi = 1, fi = 1;
  for (const id of candidates.slice(0, 400)) {
    // rough guess: if used as function call definition often? keep simple
    const isFunc = new RegExp(`\\bfunction\\s+${id}\\b|\\b${id}\\s*=\\s*function\\b`).test(src);
    map.set(id, isFunc ? `func_${fi++}` : `var_${vi++}`);
  }
  if (map.size === 0) return { code: src, count: 0, detail: "No obfuscated identifiers detected for renaming.", map: [] };
  const code = src.replace(identRe, (id) => map.get(id) || id);
  return { code, count: map.size, detail: `Renamed ${map.size} obfuscated identifiers.`, map: Array.from(map.entries()) };
}

function familySpecificPass(src: string, familyId?: string): { code: string; count: number; detail: string } {
  let code = src;
  let count = 0;
  // generic VM/protection header cleanup
  code = code.replace(/^\s*--\[\[[\s\S]*?(obfuscat|moonsec|luraph|prometheus|ironbrew|luaobfuscator|protected)[\s\S]*?\]\]\s*/i, (m) => { count++; return ""; });

  if (familyId === "moonsec") {
    // MoonSec string decode: detect char(byte(sub(s,i,i))-k) with literal or aliased names
    let offset: number | null = null;
    const direct = code.match(/string\.char\(string\.byte\(string\.sub\((\w+),(\w+),\w+\)\)\s*-\s*(\d+)\)/);
    if (direct) offset = parseInt(direct[3], 10);
    if (offset === null) {
      const aliased = code.match(/(\w+)\((\w+)\((\w+)\((\w+),(\w+),\w+\)\)\s*-\s*(\d+)\)/);
      if (aliased) {
        const n1 = aliased[1], n2 = aliased[2], n3 = aliased[3], off = parseInt(aliased[6], 10);
        const resolves = (name: string, target: string) => name === target || new RegExp(`\\blocal\\s+${name}\\s*=\\s*${target.replace('.', '\\.')}`).test(code);
        if (resolves(n1, "string.char") && resolves(n2, "string.byte") && resolves(n3, "string.sub")) offset = off;
      }
    }
    if (offset !== null) {
      const decRe = /(\w+)\(("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\)/g;
      code = code.replace(decRe, (m, _fn, lit) => {
        const body = lit.slice(1, -1);
        const hasEsc = /\\\d{2,3}/.test(body);
        const hasHigh = /[\x80-\xff]/.test(body);
        if (!hasEsc && !hasHigh) return m;
        try {
          const decoded = decodeLuaEscapes(body);
          let out = "";
          for (let i = 0; i < decoded.length; i++) out += String.fromCharCode((decoded.charCodeAt(i) - offset!) & 0xff);
          if (/^[\x20-\x7e\n\r\t]+$/.test(out) && out.length > 0) { count++; return encodeLuaString(out); }
        } catch {}
        return m;
      });
    }
  }

  if (familyId === "luaobfuscator") {
    // v7("...", key) pattern
    const bx = code.match(/function\s+\w+\(\w+,\w+\)[\s\S]*?v4\(v1\(v2\(\w+,\w+,\w+\)\),\w+\)/);
    if (bx) {
      const callRe = /(\w+)\(("(?:[^"\\]|\\.)*")\s*,\s*(\d+)\)/g;
      code = code.replace(callRe, (m, _fn, lit, keyStr) => {
        const key = parseInt(keyStr, 10);
        const body = lit.slice(1, -1);
        try {
          const decoded = decodeLuaEscapes(body);
          let out = "";
          for (let i = 0; i < decoded.length; i++) out += String.fromCharCode(decoded.charCodeAt(i) ^ key);
          if (/^[\x20-\x7e\n\r\t]+$/.test(out) && out.length > 0) { count++; return encodeLuaString(out); }
        } catch {}
        return m;
      });
    }
  }

  if (familyId === "luraph") {
    // LPH string decode with bxor key
    const bxorFn = code.match(/function\s+(\w+)\((\w+),(\w+)\)[\s\S]*?bit32_bxor\([\s\S]*?string\.byte\(\2,\w+\)\s*,\s*\3\)/);
    if (bxorFn) {
      const fn = bxorFn[1];
      const callRe = new RegExp(`\\b${fn}\\(\\s*"((?:[^"\\\\]|\\\\.)*)"\\s*,\\s*(\\d+)\\s*\\)`, "g");
      code = code.replace(callRe, (_m, body, keyStr) => {
        const key = parseInt(keyStr, 10);
        try {
          const decoded = decodeLuaEscapes(body);
          let out = "";
          for (let i = 0; i < decoded.length; i++) out += String.fromCharCode(decoded.charCodeAt(i) ^ key);
          if (out.length > 0) { count++; return encodeLuaString(out); }
        } catch {}
        return _m;
      });
    }
  }

  if (familyId === "prometheus") {
    // common Prometheus char table rebuild - only when table.concat(name) is used
    const arrRe = /local\s+(\w+)\s*=\s*\{(\s*\d{1,3}(?:\s*,\s*\d{1,3}){5,}\s*)\}/g;
    const arrays = new Map<string, number[]>();
    let am: RegExpExecArray | null;
    while ((am = arrRe.exec(code))) {
      const nums = am[2].split(",").map((x) => parseInt(x.trim(), 10)).filter((x) => Number.isFinite(x) && x >= 0 && x <= 255);
      if (nums.length > 5) arrays.set(am[1], nums);
    }
    for (const [name, nums] of arrays) {
      const str = String.fromCharCode(...nums);
      if (!/^[\x20-\x7e\n\r\t]+$/.test(str) || str.length < 3) continue;
      const concatRe = new RegExp(`table\\.concat\\(\\s*${name}\\s*\\)`, "g");
      if (concatRe.test(code)) {
        code = code.replace(concatRe, () => { count++; return encodeLuaString(str); });
        const remaining = (code.match(new RegExp(`\\b${name}\\b`, "g")) || []).length;
        // only remove definition if name is now unused (or only in its own def which we remove)
        if (remaining <= 1) {
          code = code.replace(new RegExp(`local\\s+${name}\\s*=\\s*\\{[^}]+\\}\s*;?\s*`, "g"), "");
        }
      }
    }
  }

  return { code, count, detail: count ? `Applied ${count} family-specific recovery passes.` : "No family-specific pass changes applied." };
}

export function runPipeline(source: string, opts: PipelineOptions, familyHint?: string): PipelineResult {
  const t0 = performance.now();
  const before = computeMetrics(source);
  const detection = detectObfuscation(source);
  const familyId = familyHint || detection.best?.id;
  let code = source;
  const steps: StepLog[] = [];
  let renameMap: [string, string][] = [];

  if (opts.unwrap) { const r = step("unwrap", "Loader unwrap", code, unwrapLoadstring); code = r.src; steps.push(r.log); }
  if (opts.strings) { const r = step("strings", "String decode", code, unescapeStrings); code = r.src; steps.push(r.log); }
  if (opts.calls) { const r = step("calls", "Call folding", code, (s) => { let c = s, n = 0, d=""; const a = foldStringCharConcat(c); c=a.code; n+=a.count; const b = inlineSimpleAliases(c); c=b.code; n+=b.count; return {code:c,count:n,detail:[a.detail,b.detail].filter(Boolean).join(" ")}; }); code = r.src; steps.push(r.log); }
  { const r = step("family", "Family recovery", code, (s) => familySpecificPass(s, familyId)); code = r.src; steps.push(r.log); }
  if (opts.constants) { const r = step("constants", "Constant folding", code, foldConstants); code = r.src; steps.push(r.log); }
  if (!opts.comments) { const r = step("comments", "Comment removal", code, stripComments); code = r.src; steps.push(r.log); }
  if (opts.rename) {
    const t1 = performance.now();
    try {
      const rr = renameIdentifiers(code);
      code = rr.code; renameMap = rr.map;
      steps.push({ id: "rename", label: "Renamer", ms: performance.now()-t1, count: rr.count, detail: rr.detail });
    } catch (e: any) {
      steps.push({ id: "rename", label: "Renamer", ms: performance.now()-t1, count: 0, detail: "Rename failed.", error: String(e?.message||e) });
    }
  }
  if (opts.format) { const r = step("format", "Beautifier", code, (s) => ({ code: beautifyLua(s, opts.comments), count: 1, detail: "Formatted output." })); code = r.src; steps.push(r.log); }
  if (opts.banner) { code = BANNER + code; steps.push({ id: "banner", label: "Header banner", ms: 0, count: 1, detail: "Added LuauXom Site banner." }); }

  const after = computeMetrics(code);
  return { code, steps, before, after, detection, ms: performance.now() - t0, renameMap };
}
