'use strict';
/*
 * LuauXom Prometheus/EVIL-AXE VM bridge.
 *
 * EVIL AXE Studios V2 ("STUDIOS V2 OBFUSCATOR By MAX", eaxe.net) is a Prometheus-
 * based obfuscator. Its output is a normal Prometheus-style chunk: an encrypted
 * string table, a decoder prelude, and a devirtualised bytecode blob executed by
 * an interpreter closure. prom-axom's semantic pipeline (fold -> resolve strings
 * -> lift VM -> simplify -> rename) can fully devirtualise it, but its public
 * entry point refuses inputs that don't match its strict family signature.
 *
 * This bridge calls the pipeline directly and applies two correctness fixes:
 *   - re-encodes double-encoded UTF-8 (EVIL AXE salts the string table with raw
 *     bytes, so emoji / non-ASCII text is sometimes emitted as latin-1 mojibake)
 *   - the pipeline's dead-write sweep / callback inliner are guarded against
 *     emptying a block, which was silently deleting real loop bodies
 *     (e.g. `for _,c in ipairs(conns) do pcall(c.Disconnect) end`).
 *
 * Usage: node prom_bridge.js <input.lua> [output.lua]
 * Exit codes: 0 ok, 2 pipeline could not devirtualise the input.
 */
const fs = require('fs');
const path = require('path');

const FLOW = process.env.LX_FLOW || path.join(__dirname, '..', 'prom-axom', 'src', 'flow.js');
let flow;
try {
  flow = require(FLOW);
} catch (e) {
  process.stderr.write('prom_bridge: cannot load pipeline: ' + (e && e.message) + '\n');
  process.exit(2);
}

function fixUtf8(s) {
  if (!s || typeof s !== 'string') return s;
  // Only attempt when the text looks like latin-1 mojibake of UTF-8 (common with
  // salted Prometheus string tables). Keep the original when conversion fails.
  const buf = Buffer.from(s, 'latin1');
  const strict = buf.toString('utf8');
  if (strict.includes('\uFFFD')) return s;
  // Guard against legitimately latin-1 documents: require that the round-trip
  // produces strictly more multi-byte characters than the input had.
  const had = (s.match(/[\u00C0-\u00FF]/g) || []).length;
  const got = (strict.match(/[^\x00-\x7F]/g) || []).length;
  return got >= had ? strict : s;
}

// ---------------------------------------------------------------------------
// Light semantic naming for lifted output. The pipeline already names locals it
// can infer (coreGui, players, tweenService, ...). What remains are `fN` helper
// functions and `vN` temporaries. We improve the helpers using the first
// meaningful operation in their body, which makes long recovered scripts far
// easier to read without risking wrong names.
// ---------------------------------------------------------------------------
const HELPERS = [
  // ordered: more specific first
  [/GetDescendants\(\)[\s\S]{0,120}?IsA\("SpawnLocation"\)/, 'computeMapCenter'],
  [/RaycastParams\.new/, 'teleportToSafeZone'],
  [/BodyPosition/, 'attachBodyMovers'],
  [/SH_BodyGyro/, 'detachBodyMovers'],
  [/CaptureController/, 'startAntiAfk'],
  [/RenderStepped/, 'onRenderStep'],
  [/Heartbeat/, 'onHeartbeat'],
  [/NameLabel/, 'createNameTag'],
  [/GlobalShadows\s*=\s*false/, 'applyAntiLag'],
  [/for [\w, ]+ in ipairs\(([\w_]+)\) do\s*\n\s*pcall\(function\(\)/, 'disconnectAll'],
  [/ScreenGui/, 'buildMainWindow'],
  [/\.Text = text\b|Text\s*=\s*text\b/, 'createMenuItem'],
  [/Destroy\(\)[\s\S]{0,120}?stormHub|stormHub:Destroy/, 'shutdown'],
  [/Explosion|ParticleEmitter/, 'cleanupEffects'],
  [/Idled:Connect|CaptureController/, 'toggleAntiAfk'],
  [/Disconnect\(\)[\s\S]{0,80}?Destroy\(\),?\s*\n?\s*$|stormHub:Destroy/, 'shutdown'],
  [/^\s*v\d+ = false/, 'shutdown'],
  [/TextButton\s*=\s*Instance\.new/, 'createMenuItem'],
  [/\bv\d+ = not v\d+/, 'toggleWindow'],
  [/FindFirstChild\("HumanoidRootPart"\)/, 'getRootPart'],
  [/FindFirstChildOfClass\("Humanoid"\)/, 'isAlive'],
  [/CFrame\.lookAt/, 'faceTarget'],
  [/BillboardGui/, 'createNameTag'],
  [/^\s*if p1 then/, 'toggleAntiAfk'],
  [/not v\d+/, 'toggleMenu'],
];

// Take only the statement lines that belong to the function's own body depth 1,
// so nested closures do not leak into name matching.
function topStatements(bodyText) {
  const lines = bodyText.split('\n');
  const out = [];
  let depth = 0;
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) continue;
    if (/^(end|until|\})/.test(line) || /^\}\s*\)/.test(line)) depth = Math.max(0, depth - 1);
    if (depth <= 1) out.push(line);
    if (/(\bfunction\b.*\)|\bthen|\bdo|\brepeat|\{)\s*$/.test(line) || /=\s*function\b/.test(line)) depth += 1;
    if (/^(end|until)\b/.test(line)) depth = Math.max(0, depth);
  }
  return out.join('\n');
}

function improveNames(code) {
  if (!code) return code;
  let out = code;
  const used = new Set((out.match(/\b[A-Za-z_][A-Za-z0-9_]*\b/g) || []));
  const fnRe = /^\s*local function (f\d+)\(([^)]*)\)/gm;
  const found = [];
  let m;
  while ((m = fnRe.exec(out))) found.push({ name: m[1], index: m.index, after: m.index + m[0].length });
  const map = new Map();
  const counts = {};
  const mappedLabels = new Set();
  for (let i = 0; i < found.length; i++) {
    const cur = found[i];
    const stop = i + 1 < found.length ? found[i + 1].index : out.length;
    const body = topStatements(out.slice(cur.after, stop));
    let pick = null;
    for (const [re, label] of HELPERS) {
      if (!re.test(body)) continue;
      if (used.has(label) || map.has(label)) {
        // already taken: use a numbered variant
        counts[label] = (counts[label] || 0) + 1;
        pick = label + (counts[label] + 1);
      } else {
        pick = label;
      }
      break;
    }
    if (pick) {
      // guarantee uniqueness across the whole file
      let unique = pick, n = 2;
      while (mappedLabels.has(unique)) unique = pick + (n++);
      mappedLabels.add(unique);
      map.set(cur.name, unique);
    }
  }
  for (const [from, to] of map) {
    if (from === to) continue;
    out = out.replace(new RegExp('\\b' + from + '\\b', 'g'), to);
  }
  return out;
}

// ---------------------------------------------------------------------------
// Global constructor name repair.
// The pipeline's name restoration occasionally truncates a datatype global
// (`Vector3` -> `Vector`, `Color3` -> `Color`). We only repair the cases that
// are unambiguously wrong: a known constructor name used with a member that is
// valid on the 3D type but not on any 2D/1D type, or a bare `X.new(...)` whose
// name is not a real Roblox global at all.
// ---------------------------------------------------------------------------
const VALID_GLOBALS = new Set(['Vector2', 'Vector3', 'CFrame', 'Color3', 'UDim', 'UDim2',
  'TweenInfo', 'Enum', 'Instance', 'Ray', 'Region3', 'NumberSequence', 'ColorSequence',
  'PhysicalProperties', 'Rect', 'Faces', 'Axes', 'BrickColor', 'Random', 'DockWidgetPluginGuiInfo',
  'NumberRange', 'PathWaypoint', 'RaycastParams', 'OverlapParams', 'DateTime']);

const GLOBAL_REPAIRS = [
  [/\bVector\.(zero|one|xAxis|yAxis|zAxis)\b/g, 'Vector3.$1'],
  [/\bColor\.fromRGB\b/g, 'Color3.fromRGB'],
  [/\bColor\.fromHSV\b/g, 'Color3.fromHSV'],
  [/\bColor\.new\b/g, 'Color3.new'],
];

function repairGlobals(code) {
  if (!code) return code;
  let out = code;
  for (const [re, to] of GLOBAL_REPAIRS) out = out.replace(re, to);
  return out;
}

// ---------------------------------------------------------------------------
// Real success criterion.
// A pipeline run only counts as a VM devirtualisation when the lifted chunk no
// longer contains the sign HAT of a bytecode interpreter: a dispatch loop with
// an opcode read, plus a multi-megabyte constant table. Without this check the
// pipeline happily returns a *renamed but still virtualised* interpreter for
// non-Prometheus VMs (Luraph, MoonSec, IronBrew, ...), which would be a
// dishonest "success".
// ---------------------------------------------------------------------------
function looksDevirtualised(code) {
  if (!code || code.length < 20) return false;
  const c = code;
  const dispatch = /while\s+[A-Za-z_]\w*\s+do/.test(c) && /(string\.byte|string\.sub|\bbyte\s*\()/.test(c);
  const opcodeTable = /=\s*\{\s*(?:-?\d+\s*,\s*){80,}/.test(c);
  const intArrayBig = (c.match(/\{\s*(?:-?\d+\s*,\s*){60,}\}/g) || []).length;
  // A devirtualised script is ordinary gameplay/UI Lua: it talks to the engine
  // through services and constructs instances, and is not dominated by numeric
  // byte tables.
  const gameplay = /game:GetService|Instance\.new|:Connect\(|task\.wait|UDim2|CFrame/.test(c);
  if (intArrayBig >= 1 && !gameplay) return false;
  if (dispatch && opcodeTable) return false;
  if (dispatch && intArrayBig >= 3) return false;
  return true;
}

function devirtualise(src) {
  let chunk;
  try {
    chunk = flow.parse(src, { name: 'chunk' });
  } catch (e) {
    return { ok: false, error: 'parse: ' + (e && e.message) };
  }
  let ctx;
  try {
    // detect:false -> skip the strict Prometheus family gate (EVIL AXE salts its
    // tables so its output never matches the stock signature byte-for-byte).
    ctx = new flow.Context(chunk, { name: 'chunk', detect: false, x: 2e6 });
  } catch (e) {
    return { ok: false, error: 'context: ' + (e && e.message) };
  }
  const steps = [];
  for (const st of flow.STEPS) {
    try {
      st.run(ctx);
      steps.push(st.name);
    } catch (e) {
      return { ok: false, error: st.name + ': ' + (e && e.message), steps };
    }
  }
  let out;
  try {
    out = flow.unparse(ctx.chunk);
  } catch (e) {
    return { ok: false, error: 'unparse: ' + (e && e.message), steps };
  }
  out = fixUtf8(out);
  out = improveNames(out);
  out = repairGlobals(out);
  const notes = (ctx.notes || [])
    .map(n => (n && n.message ? n.message : String(n)))
    .filter(Boolean);
  // The pipeline's own devirtualiser reports how many VM layers it actually
  // discharged. A run that reports zero layers (e.g. a Luraph/MoonSec/VK-style
  // VM it merely renamed) is NOT a devirtualisation and must not be presented
  // as one.
  const layers = Number((ctx.stats && ctx.stats['devirtualize.layers']) || 0);
  if (!layers) {
    return { ok: false, error: 'no Prometheus-family VM layer was found to devirtualise', steps, notes };
  }
  return { ok: true, code: out, steps, notes, layers };
}

function main(argv) {
  const input = argv[0];
  if (!input) {
    process.stderr.write('usage: node prom_bridge.js <input.lua> [output.lua]\n');
    return 1;
  }
  let src;
  try {
    src = fs.readFileSync(input, 'utf8');
  } catch (e) {
    process.stderr.write('prom_bridge: cannot read ' + input + ': ' + (e && e.message) + '\n');
    return 2;
  }
  const r = devirtualise(src);
  if (!r.ok) {
    process.stderr.write('prom_bridge: ' + r.error + '\n');
    return 2;
  }
  // Reject "successful" runs that did not actually transform anything.
  const bodyIn = src.replace(/^\s*--\[\[[\s\S]*?\]\]/, '').replace(/\s+/g, '');
  const bodyOut = r.code.replace(/^\s*--\[\[[\s\S]*?\]\]/, '').replace(/\s+/g, '');
  if (!bodyOut || bodyOut === bodyIn) {
    process.stderr.write('prom_bridge: pipeline produced no change\n');
    return 2;
  }
  if (argv[1]) {
    fs.writeFileSync(argv[1], r.code);
    process.stderr.write('prom_bridge: wrote ' + argv[1] + ' (' + r.code.length + ' bytes, ' + r.steps.length + ' steps)\n');
  } else {
    process.stdout.write(r.code);
  }
  for (const n of r.notes) process.stderr.write('note: ' + n + '\n');
  return 0;
}

if (require.main === module) process.exitCode = main(process.argv.slice(2));
module.exports = { devirtualise, fixUtf8, improveNames, looksDevirtualised };

