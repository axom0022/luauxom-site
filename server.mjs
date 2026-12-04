import express from 'express';
import cors from 'cors';
import { spawn, spawnSync } from 'child_process';
import fs from 'fs/promises';
import fsSync from 'fs';
import path from 'path';
import os from 'os';
import { fileURLToPath } from 'url';
import { Pool } from 'pg';
import { createPlanManager, PLAN_LIMITS } from './server/plans.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const app = express();
app.set('trust proxy', 1);
const planPool = process.env.DATABASE_URL ? new Pool({ connectionString: process.env.DATABASE_URL, max: 5, connectionTimeoutMillis: 5000, idleTimeoutMillis: 30000 }) : null;
planPool?.on('error', error => console.error('Plan database connection error:', error.message));
const planManager = createPlanManager({ pool: planPool, ipHashSecret: process.env.IP_HASH_SECRET || '', ownerPasswordHash: process.env.OWNER_PASSWORD_HASH || '' });
const allowedOrigins = (process.env.ALLOWED_ORIGINS || '').split(',').map(x => x.trim()).filter(Boolean);
app.use(cors({
  origin(origin, callback) {
    if (!origin || allowedOrigins.includes('*') || allowedOrigins.includes(origin) || /^https:\/\/([a-z0-9-]+\.)*vercel\.app$/i.test(origin) || /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i.test(origin)) return callback(null, true);
    return callback(null, false);
  },
}));
app.use(express.json({ limit: '20mb' }));

const buckets = new Map();
function ipRateLimit({ limit, windowMs }) {
  return (req, res, next) => {
    const now = Date.now();
    const key = req.ip || req.socket.remoteAddress || 'unknown';
    let bucket = buckets.get(key);
    if (!bucket || now >= bucket.resetAt) bucket = { count: 0, resetAt: now + windowMs };
    bucket.count += 1;
    buckets.set(key, bucket);
    res.setHeader('RateLimit-Limit', String(limit));
    res.setHeader('RateLimit-Remaining', String(Math.max(0, limit - bucket.count)));
    if (bucket.count > limit) return res.status(429).json({ ok: false, error: 'Rate limit exceeded. Please retry later.' });
    next();
  };
}
setInterval(() => { const now = Date.now(); for (const [key, value] of buckets) if (now >= value.resetAt) buckets.delete(key); for (const [key, value] of ownerCreateAttempts) if (now >= value.resetAt) ownerCreateAttempts.delete(key); }, 60_000).unref();
app.use('/api', (req, res, next) => req.method === 'POST' ? ipRateLimit({ limit: 40, windowMs: 60_000 })(req, res, next) : next());
app.use('/api', async (req, res, next) => {
  if (req.method !== 'POST' || typeof req.body?.source !== 'string') return next();
  try {
    const plan = await planManager.getPlan(req);
    req.planInfo = plan;
    const inputBytes = Buffer.byteLength(req.body.source, 'utf8');
    if (inputBytes > plan.maxInputBytes) {
      return res.status(413).json({ ok: false, error: `Input exceeds the ${plan.tier} tier limit.`, tier: plan.tier, inputBytes, maxInputBytes: plan.maxInputBytes });
    }
    next();
  } catch (error) {
    if (!planManager.persistent) return next();
    return res.status(503).json({ ok: false, error: 'Plan storage is temporarily unavailable; retry shortly.' });
  }
});
app.use('/api/deobfuscate', async (req, res, next) => {
  if (req.method !== 'POST') return next();
  const requestedTool = String(req.body?.tool || 'auto').toLowerCase();
  if (!['auto', 'generic', 'universal', 'any'].includes(requestedTool)) return next();
  try {
    const plan = req.planInfo || await planManager.getPlan(req);
    const cooldown = await planManager.takeGenericCooldown(req, plan.tier);
    if (!cooldown.allowed) {
      res.setHeader('Retry-After', String(cooldown.retryAfter));
      return res.status(429).json({ ok: false, error: `Generic recovery is cooling down for ${cooldown.retryAfter} more seconds.`, retryAfterSeconds: cooldown.retryAfter, tier: plan.tier });
    }
    next();
  } catch (error) {
    return res.status(503).json({ ok: false, error: 'Plan service is temporarily unavailable; retry shortly.' });
  }
});
const ownerCreateAttempts = new Map();

app.get('/api/plan', async (req, res) => {
  try {
    const plan = await planManager.getPlan(req);
    res.json({ ok: true, ...plan, plans: PLAN_LIMITS });
  } catch (error) {
    res.status(503).json({ ok: false, error: 'Plan status is temporarily unavailable.' });
  }
});

app.post('/api/plan/redeem', async (req, res) => {
  try {
    const result = await planManager.redeemCode(req, req.body?.code);
    res.json({ ok: true, ...result, message: result.alreadyOnTier ? 'This IP already has an equal or higher active tier.' : 'Tier code redeemed for this public IP.' });
  } catch (error) {
    const unavailable = !planManager.persistent || /DATABASE_URL|IP_HASH_SECRET|storage/i.test(String(error?.message || error));
    res.status(unavailable ? 503 : 400).json({ ok: false, error: unavailable ? 'Tier-code service is unavailable until secure plan storage is configured.' : String(error?.message || 'Could not redeem that code.') });
  }
});

app.post('/api/owner/codes', async (req, res) => {
  const now = Date.now();
  const ip = String(req.ip || req.socket.remoteAddress || 'unknown');
  const bucket = ownerCreateAttempts.get(ip);
  if (bucket && now < bucket.resetAt && bucket.count >= 5) {
    res.setHeader('Retry-After', String(Math.ceil((bucket.resetAt - now) / 1000)));
    return res.status(429).json({ ok: false, error: 'Owner action limit reached. Try again later.' });
  }
  const nextBucket = !bucket || now >= bucket.resetAt ? { count: 0, resetAt: now + 15 * 60_000 } : bucket;
  nextBucket.count += 1;
  ownerCreateAttempts.set(ip, nextBucket);
  if (!planManager.persistent || !process.env.OWNER_PASSWORD_HASH || (process.env.IP_HASH_SECRET || '').length < 32) return res.status(503).json({ ok: false, error: 'Owner code creation requires DATABASE_URL, IP_HASH_SECRET (32+ characters), and OWNER_PASSWORD_HASH configuration.' });
  if (!planManager.verifyOwnerPassword(req.body?.password)) return res.status(401).json({ ok: false, error: 'Owner password was not accepted.' });
  try {
    const created = await planManager.createCode({ tier: req.body?.tier, usesLimit: req.body?.usesLimit, expiresAt: req.body?.expiresAt });
    res.status(201).json({ ok: true, ...created });
  } catch (error) {
    res.status(400).json({ ok: false, error: String(error?.message || 'Could not create tier code.') });
  }
});

app.get('/healthz', (_req, res) => res.json({ ok: true, service: 'luauxom-api' }));

const bundledToolsDir = path.join(__dirname, 'vendor', 'tools');
const TOOLS_DIR = process.env.LUAUXOM_TOOLS_DIR || (fsSync.existsSync('/home/user/tools') ? '/home/user/tools' : bundledToolsDir);
const MOONVEIL_ROOT = path.join(TOOLS_DIR, 'moonveil-axom', 'moonveil-deobfuscator');
const VOLTFUSCATOR_CLI = path.join(TOOLS_DIR, 'voltfuscator-axom', 'source', 'voltfuscatordeobfuscate.py');
const PROM_AXOM = path.join(TOOLS_DIR, 'prom-axom', 'deobfuscator.js');
const PROM_PROSTONE = path.join(TOOLS_DIR, 'prom-prostone', 'bin', 'pdeobf.js');

function tmpFile(ext='.lua') { return path.join(os.tmpdir(), `luauxom-${Date.now()}-${Math.random().toString(16).slice(2)}${ext}`); }
function tmpdir() { return fsSync.mkdtempSync(path.join(os.tmpdir(), 'luauxom-')); }

function runCmd(cmd, args, { cwd, timeout=120000, input } = {}) {
  return new Promise((resolve) => {
    const p = spawn(cmd, args, { cwd, stdio: ['pipe','pipe','pipe'] });
    let stdout='', stderr='';
    const t = setTimeout(() => { p.kill('SIGKILL'); resolve({ ok:false, stdout, stderr: stderr+'\nTimeout', code: -1 }); }, timeout);
    p.stdout.on('data', d => stdout += d.toString());
    p.stderr.on('data', d => stderr += d.toString());
    p.on('close', code => { clearTimeout(t); resolve({ ok: code===0, stdout, stderr, code }); });
    p.on('error', err => { clearTimeout(t); resolve({ ok:false, stdout, stderr: String(err), code:-1 }); });
    if (input) p.stdin.write(input);
    p.stdin.end();
  });
}

function computeMetrics(src) {
  const lines = src.split(/\r?\n/);
  const idents = src.match(/\b[A-Za-z_][A-Za-z0-9_]*\b/g) || [];
  const unique = new Set(idents).size;
  return { bytes: Buffer.byteLength(src), lines: lines.length, longestLine: lines.reduce((m,l)=>Math.max(m,l.length),0), tokens: (src.match(/[A-Za-z_][A-Za-z0-9_]*|0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?|"([^"\\]|\\.)*"|'([^'\\]|\\.)*'|==|~=|<=|>=|\.\.\.?|::|[^\s]/g)||[]).length, identifiers: idents.length, uniqueIdentifiers: unique, strings: (src.match(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g)||[]).length, escapes: (src.match(/\\x[0-9a-fA-F]{2}|\\\d{1,3}|\\[abfnrtv"'\\]/g)||[]).length, comments: (src.match(/--\[(=*)\[[\s\S]*?\]\1\]|--[^\n\r]*/g)||[]).length, entropy: 0, obfuscatedNames: 0, obfuscatedRatio: 0 };
}

function detect(src) {
  const m = (re) => re.test(src);
  const hits = [];
  const add = (id,label,confidence,signals) => hits.push({id,label,confidence,score:confidence,signals,blurb:''});
  const head = src.slice(0, 4000);
  const body = src.slice(0, 400000);


  if (m(/This file was generated using Luraph/i)) add('luraph','Luraph',95,['Luraph generator header']);
  if (m(/PSU Obfuscator|psu\.dev|discord\.gg\/psu/i)) add('psu','PSU 4.0',95,['PSU banner string']);
  if (m(/MoonSec|protected with MoonSec/i)) add('moonsec','MoonSec V2 V3',95,['MoonSec header']);
  if (m(/MoonVeil(?:\s+Obfuscator)?\s+v?\d+(?:\.\d+)+/i)) add('moonveil','MoonVeil',95,['MoonVeil version banner']);
  if (m(/Voltfuscator(?:\s+v?8(?:\.1)?)?/i) || m(/__voltfuscator_[A-Za-z0-9_]+/)) add('voltfuscator','Voltfuscator',95,['Voltfuscator marker']);
  else if (m(/LPH[-_!]|LuraphObfuscator|Luraph Obfuscator/i)) add('luraph','Luraph',93,['LPH marker']);
  if (m(/prometheus|PROMETHEUS/i)) add('prometheus','Prometheus',90,['Prometheus marker']);
  if (m(/Obfuscated with LuaObfuscator|luaobfuscator\.com/i)) add('luaobfuscator','LuaObfuscator.com',95,['LuaObfuscator header']);
  if (m(/IronBrew|IB2|\bironbrew\b/i)) add('ironbrew','IronBrew',90,['IronBrew marker']);
  if (m(/77fuscator/i)) add('fuscator77','77fuscator',90,['77fuscator marker']);
  if (m(/hidelat/i)) add('hidelat','HideLat',85,['HideLat marker']);
  if (m(/hercules/i)) add('hercules','Hercules',85,['Hercules marker']);
  if (m(/Boronide/i)) add('boronide','Boronide',85,['Boronide marker']);
  if (m(/STUDIOS V2 OBFUSCATOR|eaxe\.net|EVIL AXE/i)) add('evilkaxe','EVIL AXE Studios V2 (Prometheus)',92,['EVIL AXE header']);
  if (m(/MoonVeil|moonveil/i)) add('moonveil','MoonVeil',85,['MoonVeil marker']);
  if (m(/wYnFuscate|wynfuscate/i)) add('wynfuscate','wYnFuscate',85,['wYnFuscate marker']);



  const promTable = /return\s*\(?\s*function\s*\(\.\.\.\)\s*local\s+\w+\s*=\s*\{\s*"[^"]{4,}"\s*[,;]/.test(head)
    || /^\s*return\s*\(?function\s*\(\.\.\.\)\s*local\s+\w+\s*=\s*\{/.test(head);
  const promMarkers = [
    /\\\d{2,3}\\\d{2,3}/.test(body),
    /while\s+\w+\s+do/.test(body),
    /\([^)]*%\s*\d+\s*\)\s*\^/.test(body),
    /newproxy/.test(body) || /getfenv/.test(body),
    /\{\s*"[A-Za-z0-9+/=]{8,}"/.test(head),
    /table\.concat/.test(body),
  ].filter(Boolean).length;
  if (!hits.length && (promTable || promMarkers >= 5) && promMarkers >= 4) {
    add('prometheus','Prometheus-family VM (salted/modified)',promTable ? 84 : 76,
        [promTable ? 'Prometheus string-table wrapper' : 'Prometheus VM structure']);
  }

  if (!hits.length) {
    if (m(/local\s+\w+=string\.char;local\s+\w+=string\.byte;local\s+\w+=string\.sub;local\s+\w+=bit32\s+or\s+bit/) && m(/math\.ldexp/) && m(/getfenv\s+or\s+function/)) add('luaobfuscator','LuaObfuscator.com',88,['LuaObfuscator VM structure']);
    else if (m(/\b(byte|char|sub|gsub|rep|find|match|gmatch)\b/) && m(/bit32\.bxor|bit\.bxor/) && m(/\\x[0-9a-fA-F]{2}/) && m(/table\.concat/)) add('psu','PSU',75,['PSU/VM bytecode pattern']);
    else if (m(/local\s+\w+=string\.byte;local\s+\w+=string\.char;/) && m(/string\.sub/) && m(/table\.concat/) && m(/math\.floor/) && m(/unpack\s+or\s+table\.unpack/)) add('ironbrew','IronBrew2',75,['IronBrew-style VM pattern']);
    else if (m(/getfenv\s+and\s+getfenv\(\)\s*or\s*_ENV/) && m(/setmetatable/) && m(/string\.byte/) && m(/table\.unpack\s+or\s+unpack/) && m(/while\s+true\s+do/)) add('luraph','Luraph/VM',65,['Generic Luraph-like VM pattern']);
    else if (m(/return\s*\(\s*function\s*\(\s*\.\.\.\s*\)\s*local\s+\w+\s*=\s*\{/) && m(/while\s+true\s+do/) && m(/if\s+\w+\s*<=?\s*\d+/) && m(/bit32/)) add('moonsec','MoonSec-like',60,['MoonSec-like VM pattern']);
  }
  if (!hits.length && m(/string\.char/) && m(/table\.concat/)) add('unknown','Obfuscated',40,['Encoded string patterns']);
  hits.sort((a,b)=>b.confidence-a.confidence);
  const best = hits[0] || null;
  return { verdict: best ? (best.confidence>=70?'identified':'likely') : 'clean', best, hits, summary: best ? `${best.label} patterns detected.` : 'No strong obfuscation signatures found.', metrics: computeMetrics(src) };
}

async function deobfPromAxom(source) {
  const inFile = tmpFile('.lua');
  const outFile = tmpFile('.lua');
  await fs.writeFile(inFile, source);
  try {



    const br = deobfPromBridge(source);
    if (br.ok) return { ...br, engine: 'axom0022/prometheus-deobfuscator-byaxom' };
    const r = await runCmd('node', [PROM_AXOM, inFile, '-o', outFile], { cwd: path.dirname(PROM_AXOM), timeout: 120000 });
    let out = '';
    try { out = await fs.readFile(outFile, 'utf8'); } catch {}
    if (!out && r.stdout) out = r.stdout;
    if (out.trim()) {
      return { ok: true, output: out, log: (r.stdout+'\n'+r.stderr).trim(), engine: 'axom0022/prometheus-deobfuscator-byaxom' };
    }
    return { ok: false, output: '', log: (r.stdout+'\n'+r.stderr+'\n') + br.log, engine: 'axom0022/prometheus-deobfuscator-byaxom', error: br.error || 'Prometheus pipeline produced no output' };
  } finally {
    await fs.unlink(inFile).catch(()=>{}); await fs.unlink(outFile).catch(()=>{});
  }
}

async function deobfPromProstone(source) {
  const inFile = tmpFile('.lua');
  await fs.writeFile(inFile, source);
  try {
    const r = await runCmd('node', [PROM_PROSTONE, inFile], { cwd: path.dirname(PROM_PROSTONE), timeout: 120000 });
    const out = r.stdout || '';
    return { ok: !!out.trim(), output: out, log: (r.stdout+'\n'+r.stderr).trim(), engine: 'prostone4/Prometheus-Deobfuscator' };
  } finally {
    await fs.unlink(inFile).catch(()=>{});
  }
}

async function deobfMoonSec(source) {

  const inFile = tmpFile('.lua');
  const outDir = await fs.mkdtemp(path.join(os.tmpdir(), 'moonsec-'));
  const outFile = path.join(outDir, 'out.lua');
  await fs.writeFile(inFile, source);
  try {
    const r = await runCmd('python3', [path.join(TOOLS_DIR,'moonsec-axom','rundevirtv2static.py'), inFile, outDir, outFile], { cwd: path.join(TOOLS_DIR,'moonsec-axom'), timeout: 120000 });
    let out = '';
    try { out = await fs.readFile(outFile, 'utf8'); } catch {}

    if (!out) {
      try {
        const files = await fs.readdir(outDir);
        for (const f of files) if (f.endsWith('.lua')) { out = await fs.readFile(path.join(outDir,f),'utf8'); break; }
      } catch {}
    }
    return { ok: !!out.trim(), output: out, log: (r.stdout+'\n'+r.stderr).trim(), engine: 'axom0022/moonsec-deobfuscator-byaxom' };
  } finally {
    await fs.unlink(inFile).catch(()=>{});
    await fs.rm(outDir, {recursive:true, force:true}).catch(()=>{});
  }
}




function isAlreadyFormatted(src) {
  const lines = src.split('\n');
  if (lines.length < 12) return false;
  const indented = lines.filter(l => /^\s{2,}\S/.test(l)).length;
  const avg = src.length / Math.max(1, lines.length);
  return indented / lines.length > 0.12 && avg < 120;
}

function beautifyLua(src) {
  if (isAlreadyFormatted(src)) {
    return src.split('\n').map(l => l.replace(/[ \t]+$/, '')).join('\n').replace(/\n{3,}/g, '\n\n').trim() + '\n';
  }
  let s = src.replace(/\r\n/g, '\n').replace(/\t/g, '    ');
  const lines = s.split('\n');
  const out = []; let indent = 0;
  for (let raw of lines) {
    let line = raw.trim();
    if (!line) { if (out.length && out[out.length-1] !== '') out.push(''); continue; }
    line = line.replace(/[ \t]+/g, ' ');
    if (/^(end\b|until\b|else\b|elseif\b)/.test(line)) indent = Math.max(0, indent-1);
    out.push('    '.repeat(indent) + line);
    const oneLiner = /\b(function\b.*\).*\bend\b|\bif\b.*\bthen\b.*\bend\b|\bfor\b.*\bdo\b.*\bend\b|\bwhile\b.*\bdo\b.*\bend\b)/.test(line);
    if (!oneLiner && (/(\bfunction\b.*\)|\bthen|\bdo|\brepeat)\s*$/.test(line) || /^else\s*$/.test(line) || /^elseif\b.*\bthen\s*$/.test(line))) indent++;
  }
  return out.join('\n').trim() + '\n';
}

function renameLua(src) {
  const KW = new Set(["and","break","do","else","elseif","end","false","for","function","goto","if","in","local","nil","not","or","repeat","return","then","true","until","while","continue"]);
  const G = new Set(["_G","_VERSION","print","warn","error","type","typeof","tostring","tonumber","pcall","xpcall","pairs","ipairs","next","select","unpack","table","string","math","bit32","buffer","coroutine","task","game","workspace","script","Instance","Vector3","CFrame","Color3","UDim2","Enum","require","loadstring","load","getfenv","setfenv","rawget","rawset","rawequal","setmetatable","getmetatable","assert","utf8"]);
  const ids = src.match(/\b[A-Za-z_][A-Za-z0-9_]*\b/g) || [];
  const freq = new Map(); for (const id of ids) freq.set(id,(freq.get(id)||0)+1);
  const obf = (id) => /^(?:[Il1O0]{4,}|[A-Za-z_][A-Za-z0-9_]{22,}|[A-Za-z_]{1,2}\d{3,})$/.test(id) || (id.length>=16 && !/[aeiou]/i.test(id));
  const cand = Array.from(freq.keys()).filter(id => !KW.has(id) && !G.has(id) && obf(id)).sort((a,b)=>(freq.get(b)-freq.get(a)));
  const map = new Map(); let vi=1, fi=1;
  for (const id of cand.slice(0,400)) { const isF = new RegExp(`\\bfunction\\s+${id}\\b|\\b${id}\\s*=\\s*function\\b`).test(src); map.set(id, isF?`func_${fi++}`:`var_${vi++}`); }
  const code = src.replace(/\b[A-Za-z_][A-Za-z0-9_]*\b/g, (id)=>map.get(id)||id);
  return { code, map: Array.from(map.entries()) };
}

app.get('/api/tools/health', (req, res) => {
  const entries = [
    ['voltfuscator', VOLTFUSCATOR_CLI],
    ['moonsec', path.join(TOOLS_DIR, 'moonsec-axom', 'rundevirtv2static.py')],
    ['moonveil', path.join(MOONVEIL_ROOT, 'moonveil', 'core.py')],
    ['ironbrew2', path.join(TOOLS_DIR, 'ironbrew2-axom', 'processor.py')],
    ['wynfuscate', path.join(TOOLS_DIR, 'wynfuscate-axom', 'wynfuscate_deobfuscator.py')],
    ['luaobfuscator', path.join(TOOLS_DIR, 'luaobf-axom', 'cli.py')],
    ['77fuscator', path.join(TOOLS_DIR, '77fuscator-axom', 'src', 'run.py')],
    ['hidelat', path.join(TOOLS_DIR, 'hidelat-axom', 'main.lua')],
    ['prometheus', path.join(TOOLS_DIR, 'prom-axom', 'deobfuscator.js')],
    ['renamer', path.join(TOOLS_DIR, 'renamer-axom', 'luaurenamer.py')],
  ].map(([id, file]) => ({ id, available: fsSync.existsSync(file), entrypoint: path.relative(TOOLS_DIR, file) }));
  const moonveilImport = spawnSync('python3', ['-c', 'import moonveil.core'], {
    cwd: MOONVEIL_ROOT, env: { ...process.env, PYTHONPATH: [MOONVEIL_ROOT, process.env.PYTHONPATH || ''].filter(Boolean).join(path.delimiter) },
    encoding: 'utf8', timeout: 10000,
  });
  const mv = entries.find(x => x.id === 'moonveil');
  if (mv) { mv.available = mv.available && moonveilImport.status === 0; if (!mv.available) mv.reason = String(moonveilImport.stderr || 'MoonVeil Python dependencies are not installed.').slice(-500); }
  const f77 = entries.find(x => x.id === '77fuscator');
  if (f77) { f77.sourceLift = false; f77.reason = 'Upstream src/run.py reports that stage-two source lifting is not implemented.'; }
  const wyn = entries.find(x => x.id === 'wynfuscate');
  if (wyn) { wyn.mode = 'candidate-lift'; wyn.sourceEquivalenceVerified = false; }
  const lua53 = ['lua5.3', 'lua53', 'lua5.4', 'lua'].find(bin => spawnSync('which', [bin]).status === 0);
  const hide = entries.find(x => x.id === 'hidelat');
  if (hide) { hide.available = hide.available && !!lua53; if (!hide.available) hide.reason = 'HideLat requires a Lua 5.3-compatible interpreter.'; else hide.runtime = lua53; }
  entries.push({ id: 'whlist-fetcher', available: false, mode: 'not-integrated', safeAlternative: '/tool/fetcher', reason: 'The linked project targets whitelist/auth-gated scripts; the site does not bypass third-party access controls. Use the existing fetcher only for public or user-authorized source URLs.' });
  res.json({ ok: true, toolsRoot: TOOLS_DIR, integrations: entries });
});

app.post('/api/detect', (req,res) => {
  const src = String(req.body?.source || '');
  if (!src) return res.status(400).json({ok:false,error:'source required'});
  res.json({ ok:true, ...detect(src) });
});

app.post('/api/beautify', (req,res) => {
  const src = String(req.body?.source || '');
  if (!src) return res.status(400).json({ok:false,error:'source required'});
  res.json({ ok:true, output: beautifyLua(src) });
});

app.post('/api/rename', (req,res) => {
  const src = String(req.body?.source || '');
  if (!src) return res.status(400).json({ok:false,error:'source required'});
  try {
    const r = renameAxom(src);
    if (r.ok && r.output && r.output.trim()) {
      const output = req.body?.format !== false ? beautifyLua(r.output) : r.output;
      return res.json({ ok:true, engine: r.engine, output, log: r.log });
    }
    return res.status(422).json({ ok:false, engine: r.engine, error: r.error || 'Renamer failed', log: r.log || '' });
  } catch(e) {
    return res.status(500).json({ ok:false, error: String(e?.message || e) });
  }
});

const UA_POOL = [
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
  'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0 Safari/537.36',
  'LuauXom-Fetcher/1.0',
  'Roblox/WinInet',
];

function normalizeTarget(input) {
  let t = String(input||'').trim();

  const m = t.match(/https?:\/\/[^\s"'<>]+/);
  if (m) t = m[0];

  t = t.replace(/^https:\/\/github\.com\/([^\/]+)\/([^\/]+)\/blob\/(.+)$/,'https://raw.githubusercontent.com/$1/$2/$3');

  t = t.replace(/^https:\/\/gist\.github\.com\/([^\/]+)\/([a-f0-9]+)\/?$/,'https://gist.githubusercontent.com/$1/$2/raw');

  t = t.replace(/^https:\/\/pastebin\.com\/([A-Za-z0-9]+)$/,'https://pastebin.com/raw/$1');

  t = t.replace(/^https:\/\/hastebin\.com\/([A-Za-z0-9]+)$/,'https://hastebin.com/raw/$1');
  return t;
}

async function tryFetchOnce(url, {method='GET', headers={}, timeout=20000, body}={}) {
  const ctrl = new AbortController();
  const timer = setTimeout(()=>ctrl.abort(), timeout);
  try {
    const r = await fetch(url, { method, headers, redirect:'follow', signal: ctrl.signal, body });
    const buf = await r.arrayBuffer();
    const text = Buffer.from(buf).toString('utf8');
    return { ok: r.ok, status: r.status, url: r.url || url, headers: Object.fromEntries(r.headers.entries()), text };
  } finally { clearTimeout(timer); }
}

function extractEmbeddedUrls(text) {
  const urls = new Set();
  const patterns = [
    /https?:\/\/[^\s"'<>]+/g,
    /game:HttpGet\(\s*["']([^"']+)["']/gi,
    /HttpGetAsync\(\s*["']([^"']+)["']/gi,
    /http\.request\(\s*["']([^"']+)["']/gi,
  ];
  for (const p of patterns) {
    let m; while ((m=p.exec(text))) urls.add(m[1] || m[0]);
  }
  return Array.from(urls);
}

function extractLuarmorInfo(text) {
  const info = {};
  const key = text.match(/script_key\s*=\s*["']([^"']+)["']/); if (key) info.script_key = key[1];
  const id = text.match(/api\.luarmor\.net\/files\/v\d+\/loaders\/([a-f0-9]+)/i); if (id) info.loader_id = id[1];
  return info;
}

function luaStringLiteral(s) {
  return JSON.stringify(String(s ?? ''));
}

function runRobloxSandbox(source, scriptKey='', httpResponses=[]) {
  const dir = tmpdir();
  const target = path.join(dir, 'target.lua');
  const wrapper = path.join(dir, 'wrapper.lua');
  const respFile = path.join(dir, 'responses.lua');
  fsSync.writeFileSync(target, source, 'utf8');

  const respLua = 'return {\n' + (httpResponses||[]).map(r => `  {url=${luaStringLiteral(r.url)}, method=${luaStringLiteral(r.method||'GET')}, status=${Number(r.status||200)}, body=${luaStringLiteral(r.body||'')}},`).join('\n') + '\n}\n';
  fsSync.writeFileSync(respFile, respLua, 'utf8');
  const mock = fsSync.readFileSync(path.join(TOOLS_DIR, 'roblox-mock.lua'), 'utf8');
  const pre = `local SANDBOX_TARGET = ${JSON.stringify(target)}\nlocal SCRIPT_KEY = ${JSON.stringify(String(scriptKey||''))}\n_G.SCRIPT_KEY = SCRIPT_KEY\n_G.SANDBOX_HTTP_RESPONSES = ${JSON.stringify(respFile)}\n`;
  fsSync.writeFileSync(wrapper, pre + '\n' + mock, 'utf8');
  const r = spawnSync(path.join(TOOLS_DIR, 'tools', 'luau'), [wrapper], { cwd: dir, encoding: 'utf8', maxBuffer: 20*1024*1024, timeout: 25000 });
  const out = (r.stdout||'') + (r.stderr||'');
  const m = out.match(/__LUAUXOM_CAPTURE__([\s\S]*?)__END__/);
  let capture = null;
  if (m) { try { capture = JSON.parse(m[1]); } catch {} }
  return { capture, log: out.slice(0,4000) };
}

async function runSandboxWithReplay(source, scriptKey='', attempts=[]) {
  const responses = [];
  let lastCapture = null;
  for (let pass=0; pass<3; pass++) {
    const sb = runRobloxSandbox(source, scriptKey, responses);
    lastCapture = sb.capture;
    const cap = sb.capture || {};
    const http = Array.isArray(cap.http) ? cap.http : [];
    attempts.push({ strategy:'roblox-sandbox', pass, ok:true, capturedHttp: http.length, capturedLoads: Array.isArray(cap.loads)?cap.loads.length:cap.loads });

    let added = false;
    for (const h of http) {
      const u = String(h.url||'');
      if (!/^https?:\/\//i.test(u)) continue;
      if (responses.some(r => r.url === u && r.method === (h.method||'GET'))) continue;
      try {
        const r = await tryFetchOnce(u, { method: h.method||'GET', headers: { 'User-Agent': UA_POOL[3], 'Accept':'*/*' }, body: h.body || undefined, timeout: 20000 });
        responses.push({ url:u, method:h.method||'GET', status:r.status, body:r.text });
        attempts.push({ strategy:'sandbox-replay-fetch', pass, url:u, status:r.status, ok:r.ok, bytes:Buffer.byteLength(r.text||'') });
        added = true;
      } catch(e) {
        attempts.push({ strategy:'sandbox-replay-fetch', pass, url:u, ok:false, error:String(e) });
      }
    }

    if (cap.loads && Array.isArray(cap.loads) && cap.loads.some(s=>String(s).trim().length>30)) break;
    if (!added) break;
  }
  return { capture: lastCapture, responses };
}

async function resolveJNKIE(text, scriptKey, attempts) {
  const info = {};
  const delivery = text.match(/https:\/\/api\.jnkie\.com\/api\/v1\/luascripts\/delivery\/[a-f0-9]+[^\s"'`]*/i);
  if (delivery) info.deliveryUrl = delivery[0].replace(/&amp;/g,'&');
  const idm = text.match(/\/luascripts\/(?:public|delivery)\/([a-f0-9]{32,})/i);
  if (idm) info.scriptId = idm[1];
  const keyInCode = text.match(/script_key\s*=\s*["']([^"']+)["']/i);
  if (keyInCode) info.scriptKeyInCode = keyInCode[1];
  if (!info.deliveryUrl) return { resolved: false, info };

  const key = String(scriptKey || info.scriptKeyInCode || '').trim();
  if (!key) {
    return { resolved: false, info, needsKey: true, message: 'JNKIE loader detected. A valid SCRIPT_KEY is required to recover the protected script. Provide script_key in the request.' };
  }


  try {
    const r = await tryFetchOnce(info.deliveryUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain', 'User-Agent': UA_POOL[3], 'Accept': '*/*' },
      body: key,
      timeout: 20000,
    });
    attempts.push({ strategy:'jnkie-delivery-post', url: info.deliveryUrl, status:r.status, ok:r.ok, bytes:Buffer.byteLength(r.text) });
    const body = (r.text || '').trim();


    if ([400,401,403].includes(r.status)) {
      return { resolved: false, info, error: `JNKIE delivery denied (HTTP ${r.status}): ${body.slice(0,300)}` };
    }


    if (r.status === 200 && body && !/^https?:\/\//i.test(body) && !body.startsWith('LDR-')) {
      return { resolved: true, info, output: r.text, finalUrl: info.deliveryUrl };
    }


    if (r.status === 200 && /^https?:\/\//i.test(body)) {
      const r2 = await tryFetchOnce(body, { headers: { 'User-Agent': UA_POOL[3], 'Accept': '*/*' }, timeout: 20000 });
      attempts.push({ strategy:'jnkie-delivery-url', url: body, status:r2.status, ok:r2.ok, bytes:Buffer.byteLength(r2.text) });
      if (r2.ok && r2.text.trim()) return { resolved: true, info, output: r2.text, finalUrl: r2.url || body };
    }


    if ([301,302,303,307,308].includes(r.status)) {
      const loc = r.headers['location'] || r.headers['Location'];
      if (loc && /^https?:\/\//i.test(loc)) {
        const r2 = await tryFetchOnce(loc, { headers: { 'User-Agent': UA_POOL[3], 'Accept': '*/*' }, timeout: 20000 });
        attempts.push({ strategy:'jnkie-redirect', url: loc, status:r2.status, ok:r2.ok, bytes:Buffer.byteLength(r2.text) });
        if (r2.ok && r2.text.trim()) return { resolved: true, info, output: r2.text, finalUrl: r2.url || loc };
      }
    }


    const m = body.match(/https?:\/\/[^\s"'<>]+/);
    if (m) {
      const r2 = await tryFetchOnce(m[0], { headers: { 'User-Agent': UA_POOL[3], 'Accept': '*/*' }, timeout: 20000 });
      attempts.push({ strategy:'jnkie-body-url', url: m[0], status:r2.status, ok:r2.ok, bytes:Buffer.byteLength(r2.text) });
      if (r2.ok && r2.text.trim()) return { resolved: true, info, output: r2.text, finalUrl: r2.url || m[0] };
    }

    return { resolved: false, info, error: `JNKIE delivery returned HTTP ${r.status} but no recoverable script was found.`, bodyPreview: body.slice(0,300) };
  } catch (e) {
    return { resolved: false, info, error: `JNKIE delivery failed: ${String(e)}` };
  }
}

async function resolveLuarmor(text, scriptKey, attempts) {
  const info = extractLuarmorInfo(text);
  const loaderId = info.loader_id || (text.match(/luarmor\.net\/files\/v\d+\/loaders\/([a-f0-9]+)/i)||[])[1];
  if (loaderId) info.loader_id = loaderId;
  const key = String(scriptKey || info.script_key || '').trim();
  return { resolved: false, info, needsKey: !key || key === 'KEY', message: 'Luarmor loader detected. Loader payload fetched. Full runtime recovery requires a valid script_key and Roblox execution; sandbox capture was attempted.' };
}

function extractFlowAuthUrls(text) {
  const urls = new Set();

  const strRe = /"((?:\\[0-9]{1,3}){20,})"/g;
  let m;
  while ((m = strRe.exec(text))) {
    try {
      const dec = decodeLuaEscapes(m[1]);
      if (/^https?:\/\//i.test(dec)) urls.add(dec);
    } catch {}
  }

  const plain = text.match(/https?:\/\/[^\s"'<>]+/g) || [];
  for (const u of plain) if (/flowauth/i.test(u)) urls.add(u);
  return Array.from(urls);
}

async function resolveFlowAuth(text, scriptKey, attempts) {
  const info = {};
  const urls = extractFlowAuthUrls(text);
  info.decodedUrls = urls.slice(0,10);
  const key = String(scriptKey || '').trim();


  let runtimeCode = null;
  for (const u of urls) {
    try {
      const r = await tryFetchOnce(u, { headers: { 'User-Agent': UA_POOL[3], 'Accept':'*/*' }, timeout: 25000 });
      attempts.push({ strategy:'flowauth-runtime-fetch', url:u, status:r.status, ok:r.ok, bytes:Buffer.byteLength(r.text||'') });
      if (r.ok && r.text && r.text.length > 1000) {
        runtimeCode = r.text;
        info.runtimeUrl = u;
        info.runtimeBytes = Buffer.byteLength(r.text);
        break;
      }
    } catch(e) {
      attempts.push({ strategy:'flowauth-runtime-fetch', url:u, ok:false, error:String(e) });
    }
  }


  if (runtimeCode && key) {
    try {
      const sb = await runSandboxWithReplay(runtimeCode, key, attempts);
      const cap = sb.capture || {};
      const loads = Array.isArray(cap.loads) ? cap.loads : [];
      if (loads.length) {
        const best = loads.map(s=>String(s)).filter(s=>s.trim().length>30).sort((a,b)=>b.length-a.length)[0];
        if (best) {
          return { resolved: true, info, output: best, message: 'FlowAuth runtime executed in sandbox; recovered loadstring payload.' };
        }
      }
      const http = Array.isArray(cap.http) ? cap.http : [];
      if (http.length) {
        info.sandboxCapturedHttp = http.slice(0,10);
        return { resolved: false, info, needsKey: false, message: 'FlowAuth runtime fetched and executed in sandbox; HTTP requests captured but no final loadstring payload recovered. Key or runtime behavior may require fuller Roblox environment.' };
      }
    } catch(e) {
      attempts.push({ strategy:'flowauth-sandbox', ok:false, error:String(e) });
    }
  }

  if (runtimeCode && !key) {
    return { resolved: false, info, needsKey: true, message: 'FlowAuth loader detected. Runtime URL fetched, but a valid script key is required for full delivery recovery. Provide script_key and retry.' , runtimeCode };
  }

  return { resolved: false, info, needsKey: !key, message: key ? 'FlowAuth loader detected. Key provided, but runtime recovery did not yield a final payload.' : 'FlowAuth loader detected. Provide a valid script key for full delivery recovery.' };
}

app.post('/api/fetcher', async (req,res) => {
  const raw = String(req.body?.url || req.body?.source || '');
  const scriptKey = String(req.body?.script_key || req.body?.scriptKey || req.body?.key || '').trim();
  const target = normalizeTarget(raw);
  if (!/^https?:\/\//i.test(target)) return res.status(400).json({ok:false,error:'url required'});
  const attempts = [];
  const strategies = [
    { name:'direct', headers:{ 'User-Agent': UA_POOL[0], 'Accept':'*/*' } },
    { name:'roblox-ua', headers:{ 'User-Agent': UA_POOL[3], 'Accept':'*/*' } },
    { name:'minimal', headers:{ 'User-Agent': UA_POOL[2] } },
    { name:'browser-like', headers:{ 'User-Agent': UA_POOL[1], 'Accept':'text/plain,text/html,*/*', 'Accept-Language':'en-US,en;q=0.9' } },
  ];
  const targets = [target];
  if (target.startsWith('https://')) targets.push('http://' + target.slice(8));

  function scoreResponse(r) {
    const t = r.text || '';
    let score = 0;
    if (r.ok) score += 10;
    if (t.trim()) score += 5;
    const looksHtml = /<html|<!doctype/i.test(t);
    const looksLua = /(--[^\n]*\n|local\s+\w+|function\s+\w+|return\s*\(?function|script_key|loadstring|game:HttpGet|SCRIPT_KEY|getgenv)/i.test(t);
    const looksLuarmorPayload = /_bsdata|LRM_|loadstring\(game:HttpGet/i.test(t);
    const looksJNKIE = /JNKIE|jnkie\.com/i.test(t);
    if (looksLua) score += 20;
    if (looksLuarmorPayload) score += 30;
    if (looksJNKIE) score += 25;
    if (looksHtml) score -= 15;
    score += Math.min(Buffer.byteLength(t) / 500, 10);
    return score;
  }

  function extractFromHtml(html) {
    const luaSource = html.match(/(?:const|let|var)\s+luaSource\s*=\s*`([\s\S]*?)`\s*;/);
    if (luaSource && luaSource[1].trim().length > 10) return luaSource[1];
    const luaSourceQ = html.match(/(?:const|let|var)\s+luaSource\s*=\s*(["'])([\s\S]*?)\1\s*;/);
    if (luaSourceQ && luaSourceQ[2].trim().length > 10) return luaSourceQ[2];
    const pres = Array.from(html.matchAll(/<pre[^>]*>([\s\S]*?)<\/pre>/gi)).map(m => m[1].replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&').replace(/&quot;/g,'"').trim());
    const goodPre = pres.filter(p => p.length > 20 && !/^<code[^>]*><\/code>$/.test(p) && !/^<[^>]+>$/.test(p)).sort((a,b)=>b.length-a.length)[0];
    if (goodPre) return goodPre;
    const codes = Array.from(html.matchAll(/<code[^>]*>([\s\S]*?)<\/code>/gi)).map(m => m[1].replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&').trim());
    const goodCode = codes.filter(p => p.length > 20).sort((a,b)=>b.length-a.length)[0];
    if (goodCode) return goodCode;
    const ta = html.match(/<textarea[^>]*>([\s\S]*?)<\/textarea>/i);
    if (ta && ta[1].trim().length > 20) return ta[1].replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&').trim();
    return null;
  }

  let best = null;
  let bestScore = -Infinity;
  for (const t of targets) {
    for (const s of strategies) {
      try {
        const r = await tryFetchOnce(t, { headers: s.headers, timeout: 20000 });
        const sc = scoreResponse(r);
        attempts.push({ strategy:s.name, url:t, status:r.status, ok:r.ok, bytes:Buffer.byteLength(r.text), score:sc });
        if (sc > bestScore) { bestScore = sc; best = r; }
      } catch(e) {
        attempts.push({ strategy:s.name, url:t, ok:false, error:String(e) });
      }
    }
  }

  if (!best) {
    return res.json({ ok:false, url:target, error:'All fetch strategies failed', attempts });
  }

  const text = best.text;
  let extracted = text;
  if (/<html|<!doctype/i.test(text)) {
    const fromHtml = extractFromHtml(text);
    if (fromHtml) extracted = fromHtml;
  }

  const embedded = extractEmbeddedUrls(extracted).slice(0,30);
  const luarmor = extractLuarmorInfo(extracted);
  const isLuarmor = /luarmor|LRM_|script_key|_bsdata/i.test(text) || /luarmor/i.test(target) || /luarmor|LRM_|script_key|_bsdata/i.test(extracted);
  const isJNKIE = /jnkie\.com|JNKIE Loader/i.test(extracted) || /jnkie\.com/i.test(target);
  const isFlowAuth = /flowauth\.net|FlowAuth/i.test(extracted) || /flowauth\.net/i.test(target);

  let resolved = null;
  let finalOutput = extracted;
  let finalUrl = best.url;
  let recoveryNote = null;


  if (isJNKIE) {
    resolved = await resolveJNKIE(extracted, scriptKey, attempts);
    if (resolved.resolved && resolved.output) {
      finalOutput = resolved.output;
      finalUrl = resolved.finalUrl || finalUrl;
      recoveryNote = 'JNKIE delivery resolved successfully.';
    } else {
      recoveryNote = resolved.message || resolved.error || 'JNKIE loader detected but could not be fully recovered without a valid SCRIPT_KEY.';
    }
  } else if (isFlowAuth) {
    resolved = await resolveFlowAuth(extracted, scriptKey, attempts);
    recoveryNote = resolved.message || 'FlowAuth loader detected.';
  } else if (isLuarmor) {
    resolved = await resolveLuarmor(extracted, scriptKey, attempts);
    recoveryNote = resolved.message || 'Luarmor loader detected.';
  }


  if (!resolved?.resolved) {
    try {
      const looksExecutableLoader = /loadstring|game:HttpGet|HttpGetAsync|request\s*\(|syn\.request|http\.request|getgenv|SCRIPT_KEY|script_key|credential/i.test(finalOutput);
      if (looksExecutableLoader && Buffer.byteLength(finalOutput) < 500000) {
        const sb = await runSandboxWithReplay(finalOutput, scriptKey, attempts);
        const cap = sb.capture || {};
        const capHttp = Array.isArray(cap.http) ? cap.http : [];
        const capLoads = Array.isArray(cap.loads) ? cap.loads : [];
        if (capLoads.length) {
          const bestLoad = capLoads.map(s=>String(s)).filter(s=>s.trim().length>30).sort((a,b)=>b.length-a.length)[0];
          if (bestLoad) {
            finalOutput = bestLoad;
            recoveryNote = (recoveryNote ? recoveryNote + ' ' : '') + 'Recovered payload from sandbox loadstring capture.';
            resolved = { ...(resolved||{}), resolved: true, info: { ...(resolved?.info||{}), sandbox: 'loadstring-capture' } };
          }
        }
        if (!resolved?.resolved && capHttp.length) {
          recoveryNote = (recoveryNote ? recoveryNote + ' ' : '') + `Sandbox captured ${capHttp.length} HTTP request(s); key/runtime may be required for full recovery.`;
          resolved = { ...(resolved||{}), info: { ...(resolved?.info||{}), sandboxCapturedHttp: capHttp.slice(0,10) } };
        }
      }
    } catch(e) {
      attempts.push({ strategy:'roblox-sandbox', ok:false, error:String(e) });
    }
  }


  if (!resolved?.resolved) {
    const loaderUrls = Array.from(new Set((finalOutput.match(/https?:\/\/[^\s"'<>]+/g)||[]))).filter(u => !/luarmor\.net\/files\/v\d+\/loaders/i.test(u));
    const isSmallLoader = Buffer.byteLength(finalOutput) < 8000;
    const looksLikeLoader = /loadstring\s*\(|game:HttpGet|HttpGetAsync|http\.request|syn\.request|request\s*\(/i.test(finalOutput);
    if (isSmallLoader && looksLikeLoader && loaderUrls.length > 0) {
      for (const u of loaderUrls.slice(0,3)) {
        try {
          const r2 = await tryFetchOnce(u, { headers: { 'User-Agent': UA_POOL[3], 'Accept':'*/*' }, timeout: 20000 });
          attempts.push({ strategy:'auto-follow', url:u, status:r2.status, ok:r2.ok, bytes:Buffer.byteLength(r2.text) });
          if (r2.ok && r2.text && r2.text.trim().length > 20 && !/<html|<!doctype/i.test(r2.text.slice(0,200))) {
            finalOutput = r2.text;
            finalUrl = r2.url || u;
            recoveryNote = (recoveryNote ? recoveryNote + ' ' : '') + `Auto-followed loader URL: ${u}`;
            resolved = { ...(resolved||{}), resolved: true, info: { ...(resolved?.info||{}), followedUrl: u } };
            break;
          }
        } catch(e) { attempts.push({ strategy:'auto-follow', url:u, ok:false, error:String(e) }); }
      }
    }
  }

  const finalLuarmor = Object.keys(luarmor).length ? luarmor : (resolved?.info?.loader_id ? { loader_id: resolved.info.loader_id } : {});
  const outEmbedded = extractEmbeddedUrls(finalOutput).slice(0,30);

  return res.json({
    ok: best.ok,
    url: target,
    finalUrl,
    status: best.status,
    engine: 'LuauXom Site Power Fetcher',
    attempts,
    embeddedUrls: outEmbedded,
    luarmor: Object.keys(finalLuarmor).length ? finalLuarmor : undefined,
    isLuarmor,
    isJNKIE,
    isFlowAuth,
    bootstrapper: isJNKIE ? 'jnkie' : isFlowAuth ? 'flowauth' : isLuarmor ? 'luarmor' : null,
    recovery: resolved ? { resolved: !!resolved.resolved, needsKey: !!resolved.needsKey, message: recoveryNote, info: resolved.info, error: resolved.error, bodyPreview: resolved.bodyPreview } : null,
    contentType: best.headers['content-type'] || null,
    bytes: Buffer.byteLength(text),
    extractedBytes: Buffer.byteLength(finalOutput),
    output: finalOutput,
  });
});

function decodeLuaEscapes(s) {
  let out = '';
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch !== '\\') { out += ch; continue; }
    const n = s[i+1];
    if (n === undefined) { out += '\\'; continue; }
    if (n==='n'){out+='\n';i++;continue;} if(n==='r'){out+='\r';i++;continue;} if(n==='t'){out+='\t';i++;continue;}
    if (n==='\\' || n==='"' || n==="'") { out+=n; i++; continue; }
    if (/[0-9]/.test(n)) {
      let j=i+1, num=''; while(j<s.length && /[0-9]/.test(s[j]) && num.length<3){num+=s[j];j++;}
      const v=parseInt(num,10); if(v>=0&&v<=255){out+=String.fromCharCode(v); i=j-1; continue;}
    }
    if (n==='x'){ const hex=s.slice(i+2,i+4); if(/^[0-9a-fA-F]{2}$/.test(hex)){out+=String.fromCharCode(parseInt(hex,16)); i+=3; continue;} }
    out+=n; i++;
  }
  return out;
}
function encodeLuaString(val) {
  let out='"';
  for (let i=0;i<val.length;i++){
    const c=val[i], code=val.charCodeAt(i);
    if(c==='\\') out+='\\\\'; else if(c==='"') out+='\\"'; else if(c==='\n') out+='\\n'; else if(c==='\r') out+='\\r'; else if(c==='\t') out+='\\t';
    else if(code<32||code===127) out+='\\'+code; else out+=c;
  }
  return out+'"';
}


function deobfVoltfuscator(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'recovered.lua');
  fsSync.writeFileSync(inFile, src, 'utf8');
  const r = spawnSync('python3', [VOLTFUSCATOR_CLI, inFile, '-o', outFile], {
    cwd: path.dirname(VOLTFUSCATOR_CLI), encoding: 'utf8', maxBuffer: 20*1024*1024, timeout: 180000,
  });
  const log = (r.stdout || '') + (r.stderr || '');
  if (r.status === 0 && fsSync.existsSync(outFile)) {
    const output = fsSync.readFileSync(outFile, 'utf8');
    if (output.trim() && output.trim() !== src.trim()) {
      return { ok: true, engine: 'axom0022/voltfuscator-deobfuscator-byaxom', output, log, preserveFormat: true,
        sourceRecovered: true, report: { recovery_complete: true, original_source_recovered: true, input_executed: false } };
    }
  }
  return { ok: false, engine: 'axom0022/voltfuscator-deobfuscator-byaxom', error: 'Voltfuscator did not complete full source recovery for this input.', log: log.slice(-12000) };
}



function deobfMoonveil(src) {
  if (Buffer.byteLength(src) > 3_000_000) return { ok: false, engine: 'axom0022/moonveil-deobfuscator-byaxom', error: 'MoonVeil tool limit is 3 MB per input.', log: '' };
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outDir = path.join(dir, 'out');
  fsSync.mkdirSync(outDir, { recursive: true });
  fsSync.writeFileSync(inFile, src, 'utf8');
  const py = 'import json,sys; from pathlib import Path; from moonveil.core import analyze; r=analyze(Path(sys.argv[1]),Path(sys.argv[2]),max_bytes=3000000); print(json.dumps(r))';
  const env = { ...process.env, PYTHONPATH: [MOONVEIL_ROOT, process.env.PYTHONPATH || ''].filter(Boolean).join(path.delimiter) };
  const r = spawnSync('python3', ['-c', py, inFile, outDir], {
    cwd: MOONVEIL_ROOT, env, encoding: 'utf8', maxBuffer: 20*1024*1024, timeout: 90000,
  });
  const log = (r.stdout || '') + (r.stderr || '');
  let report = null;
  try { report = JSON.parse((r.stdout || '').trim().split(/\r?\n/).at(-1)); } catch {}
  if (!report) return { ok: false, engine: 'axom0022/moonveil-deobfuscator-byaxom', error: 'MoonVeil analysis did not return a usable report.', log: log.slice(-12000) };
  const exported = report.deobfuscated_output || {};
  const outFile = path.join(outDir, path.basename(String(exported.filename || '')));
  if (['exported_candidate', 'exported_noop'].includes(exported.status) && fsSync.existsSync(outFile)) {
    const output = fsSync.readFileSync(outFile, 'utf8');
    if (output.trim()) return { ok: true, engine: 'axom0022/moonveil-deobfuscator-byaxom', output, log,
      report, sourceRecovered: report.recovery_complete === true, preserveFormat: true };
  }
  return { ok: false, engine: 'axom0022/moonveil-deobfuscator-byaxom', error: String(exported.blocked_by || report.limitation || report.error || 'No readable candidate was exported.'), log: log.slice(-12000), report };
}


function deobfLuaObfMemcpython(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('node', ['src/cli.js', inFile, '--stdout'], { cwd:path.join(TOOLS_DIR, 'memcpython', 'luaobfuscator'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:120000 });
  const log = (r.stdout||'') + (r.stderr||'');
  const out = (r.stdout||'').trim();
  if (out && !/Usage:|error/i.test(out.slice(0,80))) return { ok:true, engine:'memcpython/lua-deobfuscators (luaobfuscator)', output: r.stdout, log };
  return { ok:false, engine:'memcpython/lua-deobfuscators (luaobfuscator)', error:'memcpython luaobfuscator deobfuscator failed to produce output', log };
}

function deobfLuaObfAxom(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['cli.py', inFile, outFile], { cwd:path.join(TOOLS_DIR, 'luaobf-axom'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:120000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'axom0022/luaobfuscator-deobf-byaxom', output: out, log };
  }

  const r2 = deobfLuaObfMemcpython(src);
  if (r2.ok) return r2;
  return { ok:false, engine:'axom0022/luaobfuscator-deobf-byaxom', error:'luaobfuscator-deobf-byaxom failed to produce output', log: log + '\n' + (r2.log||'') };
}

function deobf77fuscator(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['src/run.py', inFile, outFile], { cwd:path.join(TOOLS_DIR, '77fuscator-axom'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:120000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'axom0022/77fuscator-deobfuscator-byaxom', output: out, log };
  }

  return { ok:false, engine:'axom0022/77fuscator-deobfuscator-byaxom', error:'77fuscator did not write a source output file for this input.', log }; 
}

function deobfHidelat(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const luaBin = ['lua5.3','lua53','lua5.4','lua'].find(b => spawnSync('which',[b]).status===0);
  if (!luaBin) return { ok:false, engine:'axom0022/hidelat-deobfuscator-byaxom', error:'HideLat requires a Lua 5.3-compatible interpreter.', log:'' };
  const r = spawnSync(luaBin, ['main.lua', inFile, outFile], { cwd:path.join(TOOLS_DIR, 'hidelat-axom'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:120000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'axom0022/hidelat-deobfuscator-byaxom', output: out, log };
  }
  return { ok:false, engine:'axom0022/hidelat-deobfuscator-byaxom', error:'HideLat ran but did not produce source output for this input.', log };
}

function deobfIronBrew2Bytecoded(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['DecompileIronBrew2.py', inFile, '-o', outFile], { cwd:path.join(TOOLS_DIR, 'bytecoded', 'IronBrew2'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:180000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'Bytecoded1337/Deobfuscators-and-Dumpers (IronBrew2)', output: out, log };
  }
  return { ok:false, engine:'Bytecoded1337/Deobfuscators-and-Dumpers (IronBrew2)', error:'Bytecoded IronBrew2 deobfuscator failed to produce output', log };
}

function deobfIronBrew2Axom(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'restored.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['processor.py', inFile, outFile], { cwd:path.join(TOOLS_DIR, 'ironbrew2-axom'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:180000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'axom0022/ironbrew2-deobfuscator', output: out, log };
  }
  for (const c of ['restored.lua','output.lua','deobfuscated.lua','out.lua'].map(f=>path.join(path.join(TOOLS_DIR, 'ironbrew2-axom'),f))) {
    if (fsSync.existsSync(c)) { const out=fsSync.readFileSync(c,'utf8'); if(out.trim() && out!==src) { try{fsSync.unlinkSync(c);}catch{} return { ok:true, engine:'axom0022/ironbrew2-deobfuscator', output: out, log }; } }
  }
  const r2 = deobfIronBrew2Bytecoded(src);
  if (r2.ok) return r2;
  return { ok:false, engine:'axom0022/ironbrew2-deobfuscator', error:'IronBrew2 deobfuscator failed to produce output', log: log + '\n' + (r2.log||'') };
}

function deobfLarpLuraph(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['deobfuscate.py', inFile, '-o', outFile], { cwd:path.join(TOOLS_DIR, 'larp-luraph'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:180000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'larpcorrupt/luraph-v15-v14.x-deobfuscator', output: out, log };
  }
  return { ok:false, engine:'larpcorrupt/luraph-v15-v14.x-deobfuscator', error:'larp luraph deobfuscator failed to produce output', log };
}

function deobfCaoMod(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('node', ['deob.js', inFile, '-o', outFile], { cwd:path.join(TOOLS_DIR, 'caomod-luraph'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:240000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'caomod2077/Deobfuscator-Luraph-V15', output: out, log };
  }

  const alt = inFile.replace(/\.lua$/, '.deobf.lua');
  if (fsSync.existsSync(alt)) { const out=fsSync.readFileSync(alt,'utf8'); if(out.trim()) return { ok:true, engine:'caomod2077/Deobfuscator-Luraph-V15', output: out, log }; }
  return { ok:false, engine:'caomod2077/Deobfuscator-Luraph-V15', error:'CaoMod Luraph deobfuscator failed to produce output', log };
}

function renameAxom(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['luaurenamer.py', inFile, outFile], { cwd:path.join(TOOLS_DIR, 'renamer-axom'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:120000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'axom0022/luau-renamer-by-axom', output: out, log };
  }
  return { ok:false, engine:'axom0022/luau-renamer-by-axom', error:'Renamer failed to produce output', log };
}

function deobfGoofyscator(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('node', ['src/cli.js', inFile, '-o', outFile], { cwd:path.join(TOOLS_DIR, 'memcpython', 'goofyscator'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:180000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'memcpython/lua-deobfuscators (goofyscator)', output: out, log };
  }
  return { ok:false, engine:'memcpython/lua-deobfuscators (goofyscator)', error:'Goofyscator deobfuscator failed to produce output', log };
}

function deobfTweetyLuraph(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['deobf/deob.py', inFile, '-o', outFile, '--no-devirt', '--timeout', '60'], { cwd:path.join(TOOLS_DIR, 'tweety-luraph2'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:240000 });
  const log = (r.stdout||'') + (r.stderr||'');
  const candidates = [outFile, inFile.replace(/\.lua$/, '.deobf.luau'), inFile.replace(/\.lua$/, '.deobf.lua'), path.join(dir,'output','input.lua'), path.join(dir,'output','input.deobf.luau')];
  for (const c of candidates) {
    if (fsSync.existsSync(c)) {
      const out = fsSync.readFileSync(c,'utf8');
      if (out.trim() && out.trim() !== src.trim()) return { ok:true, engine:'Tweety0ff/luraph-v15-deobf', output: out, log };
    }
  }
  try {
    for (const f of fsSync.readdirSync(dir)) {
      if (f.endsWith('.lua') || f.endsWith('.luau')) {
        const c = path.join(dir,f);
        if (c===inFile) continue;
        const out = fsSync.readFileSync(c,'utf8');
        if (out.trim() && out.trim() !== src.trim()) return { ok:true, engine:'Tweety0ff/luraph-v15-deobf', output: out, log };
      }
    }
  } catch {}
  return { ok:false, engine:'Tweety0ff/luraph-v15-deobf', error:'Tweety Luraph deobfuscator failed to produce output', log };
}

function deobfSnowVeil(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'recovered.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['snowveil_deobfuscator.py', inFile, '-o', outFile], { cwd:path.join(TOOLS_DIR, 'snowveil'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:180000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'Mazsigiit/SnowLarpVeil-deobf', output: out, log };
  }
  return { ok:false, engine:'Mazsigiit/SnowLarpVeil-deobf', error:'SnowVeil deobfuscator failed to produce output', log };
}

function deobfWynfuscate(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outDir = path.join(dir, 'out');
  fsSync.mkdirSync(outDir, { recursive: true });
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('python3', ['wynfuscate_deobfuscator.py', inFile, '-o', outDir], { cwd:path.join(TOOLS_DIR, 'wynfuscate-axom'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:180000 });
  const log = (r.stdout||'') + (r.stderr||'');
  try {


    const candidates = fsSync.readdirSync(outDir).filter(f => /\.deobf\.(?:lua|luau)$/i.test(f));
    for (const f of candidates) {
      const out = fsSync.readFileSync(path.join(outDir, f), 'utf8');
      if (out.trim() && out.trim() !== src.trim()) return { ok: true, engine: 'axom0022/wynfuscate-deobf-byaxom', output: out, log, preserveFormat: true,
        sourceRecovered: false, report: { status: 'devirtualized_source_candidate', recovery_complete: false, equivalence_proven: false, artifact: f } };
    }
  } catch {}
  return { ok:false, engine:'axom0022/wynfuscate-deobf-byaxom', error:'wYnFuscate did not emit a devirtualized Lua source file for this input.', log };
}

function deobfPSU(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('node', ['src/cli.js', inFile, '-o', outFile], { cwd:path.join(TOOLS_DIR, 'psu-memcpython'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:240000, env:{...process.env, UNLUAC_JAR:path.join(TOOLS_DIR, 'psu-memcpython', 'tools', 'unluac.jar')} });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'memcpython/PSU-Deobfuscator', output: out, log };
  }
  return { ok:false, engine:'memcpython/PSU-Deobfuscator', error:'PSU deobfuscator failed to produce output', log };
}

function deobfJayfuscator(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const r = spawnSync('node', ['src/index.js', inFile, outFile], { cwd:path.join(TOOLS_DIR, 'jayfuscator', 'jayfuscator 1.2.1'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:180000 });
  const log = (r.stdout||'') + (r.stderr||'');
  const defOut = inFile.replace(/\.lua$/, '.deobf.lua');
  const cand = [outFile, defOut];
  for (const c of cand) {
    if (fsSync.existsSync(c)) { const out=fsSync.readFileSync(c,'utf8'); if(out.trim()) return { ok:true, engine:'qkaspqq/jayfuscator-deobf', output: out, log }; }
  }
  return { ok:false, engine:'qkaspqq/jayfuscator-deobf', error:'Jayfuscator deobfuscator failed to produce output', log };
}



function deobfPromBridge(src) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  fsSync.writeFileSync(inFile, src);
  const bridge = path.join(TOOLS_DIR, 'generic-deobf', 'prom_bridge.js');
  const r = spawnSync('node', [bridge, inFile, outFile], { encoding:'utf8', maxBuffer:20*1024*1024, timeout:240000 });
  const log = (r.stdout||'') + (r.stderr||'');
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'prom-axom semantic pipeline (VM devirtualizer)', output: out, log };
  }
  return { ok:false, engine:'prom-axom semantic pipeline (VM devirtualizer)', error:'VM bridge could not devirtualise this input', log };
}

function deobfGeneric(src, opts={}) {
  const dir = tmpdir();
  const inFile = path.join(dir, 'input.lua');
  const outFile = path.join(dir, 'output.lua');
  const reportFile = path.join(dir, 'report.json');
  fsSync.writeFileSync(inFile, src);
  const args = [path.join(TOOLS_DIR, 'generic-deobf', 'deobf.py'), inFile, '-o', outFile, '--report', reportFile];
  if (opts.dynamic) args.push('--dynamic'); else args.push('--no-dynamic');
  if (opts.differential) args.push('--differential'); else args.push('--no-differential');
  if (opts.maximum) args.push('--maximum'); else args.push('--no-maximum');
  if (opts.scriptKey) args.push('--script-key', String(opts.scriptKey));
  const r = spawnSync('python3', args, { cwd:path.join(TOOLS_DIR, 'generic-deobf'), encoding:'utf8', maxBuffer:20*1024*1024, timeout:240000 });
  const log = (r.stdout||'') + (r.stderr||'');
  let report = null;
  try { if (fsSync.existsSync(reportFile)) report = JSON.parse(fsSync.readFileSync(reportFile,'utf8')); } catch {}
  if (fsSync.existsSync(outFile)) {
    const out = fsSync.readFileSync(outFile,'utf8');
    if (out.trim()) return { ok:true, engine:'LuauXom Site Generic Deobfuscator', output: out, log, report };
  }
  return { ok:false, engine:'LuauXom Site Generic Deobfuscator', error:'Generic deobfuscator failed to produce output', log };
}



app.post('/api/regression', async (req,res) => {
  try {
    const r = spawnSync('python3', [path.join(TOOLS_DIR, 'generic-deobf', 'regression_test.py')], { cwd:__dirname, encoding:'utf8', maxBuffer:20*1024*1024, timeout:300000 });
    const out=(r.stdout||'').trim();
    let data=null; try{ data=JSON.parse(out); }catch{}
    if(!data) return res.status(500).json({ok:false,error:'Regression test failed',log:((r.stdout||'')+(r.stderr||'')).slice(-4000)});
    res.json({ok:true, ...data});
  } catch(e) { res.status(500).json({ok:false,error:String(e.message||e)}); }
});
app.post('/api/deobfuscate', async (req,res) => {
  const src = String(req.body?.source || '');
  const tool = String(req.body?.tool || 'auto');
  if (!src) return res.status(400).json({ok:false,error:'source required'});
  const t0 = Date.now();
  try {
    let r = null;
    const tl = tool.toLowerCase();
    const det = detect(src);
    const fam = det.best?.id;

    const runByTool = async () => {
      if (tl.includes('prometheus-byaxom') || tl === 'prometheus-axom') { req.__noGenericFallback = true; return deobfPromAxom(src); }
      if (tl.includes('prometheus-prostone')) { req.__noGenericFallback = true; return deobfPromProstone(src); }
      if (tl.includes('prometheus')) { req.__noGenericFallback = true; return deobfPromAxom(src); }
      if (tl.includes('voltfuscator')) { req.__noGenericFallback = true; return deobfVoltfuscator(src); }
      if (tl.includes('moonveil')) { req.__noGenericFallback = true; return deobfMoonveil(src); }
      if (tl.includes('moonsec')) { req.__noGenericFallback = true; return deobfMoonSec(src); }
      if (tl.includes('luaobfuscator')) { req.__noGenericFallback = true; return deobfLuaObfAxom(src); }
      if (tl.includes('77fuscator')) { req.__noGenericFallback = true; return deobf77fuscator(src); }
      if (tl.includes('hidelat')) { req.__noGenericFallback = true; return deobfHidelat(src); }
      if (tl.includes('ironbrew')) { req.__noGenericFallback = true; return deobfIronBrew2Axom(src); }
      if (tl.includes('goofyscator')) { req.__noGenericFallback = true; return deobfGoofyscator(src); }
      if (tl.includes('snowveil')) { req.__noGenericFallback = true; return deobfSnowVeil(src); }
      if (tl.includes('wynfuscate') || tl.includes('wyn')) { req.__noGenericFallback = true; return deobfWynfuscate(src); }
      if (tl.includes('psu')) { req.__noGenericFallback = true; return deobfPSU(src); }
      if (tl.includes('jayfuscator')) return deobfJayfuscator(src);
      if (tl.includes('generic') || tl.includes('universal') || tl.includes('any')) { req.__genericTool = true; req.__maxMode = !!(req.body?.options?.maximum || req.body?.options?.max); return null; }
      if (tl.includes('luraph') && tl.includes('tweety')) return deobfTweetyLuraph(src);
      if (tl.includes('larp')) return deobfLarpLuraph(src);
      if (tl.includes('luraph') && (tl.includes('caomod') || tl.includes('v15-2-luaughidra') || tl.includes('luaughidra'))) return deobfCaoMod(src);
      if (tl.includes('luraph') && tl.includes('v15-1')) return deobfCaoMod(src);
      if (tl.includes('luraph') && tl.includes('v15-2')) return deobfCaoMod(src);
      if (tl.includes('luraph')) return deobfCaoMod(src);
      if (tl.includes('renamer')) return renameAxom(src);
      return null;
    };

    r = await runByTool();





    if (r && r.ok && r.output && r.output.trim()) {
      let output = r.output;
      if (!r.preserveFormat) {


        const luauxomHeader = `--[[ deobfuscated by LuauXom Site Generic Deobfuscator\n\nour yt : https://youtube.com/@axos0022\n\nour discord (LuauXom server) : https://discord.gg/hX4sbTbXyM\n\n]]\n\n`;
        output = output.replace(/^\s*(--\[\[[\s\S]*?\]\]\s*)/,'').replace(/^\s*(--.*\n)+/,'');
        output = luauxomHeader + output.trimStart();
        if (req.body?.format !== false) output = beautifyLua(output);
        if (!output.startsWith('--[[ deobfuscated by LuauXom')) output = luauxomHeader + output;
      }
      if (req.body?.rename) {
        const rr = renameLua(output);
        output = rr.code;
      }
      return res.json({ ok:true, tool, engine: r.engine, ms: Date.now()-t0, output, log: r.log, detection: det, report: r.report || null, sourceRecovered: r.sourceRecovered ?? r.report?.recovery_complete ?? null });
    }

    if (req.__noGenericFallback && r && !r.ok) {
      return res.status(422).json({ ok: false, tool, engine: r.engine, ms: Date.now()-t0,
        error: r.error || 'Selected upstream tool did not produce an output.', log: r.log || '', report: r.report || null,
        sourceRecovered: false, detection: det });
    }


    const isGeneric = !!req.__genericTool || ['auto','generic','universal','any'].includes(String(tool||'').toLowerCase());
    const gMax = !!(req.__maxMode || req.body?.options?.maximum || req.body?.options?.max) || isGeneric;
    const optDyn = req.body?.options?.dynamic;
    const optDiff = req.body?.options?.differential;
    const useDynamic = (optDyn === undefined ? true : !!optDyn) || gMax;
    const useDiff = (optDiff === undefined ? true : !!optDiff) || gMax;
    const g = await deobfGeneric(src, { dynamic: useDynamic, differential: useDiff, maximum: gMax, scriptKey: req.body?.script_key || req.body?.options?.scriptKey || "" });
    if (g && g.ok && g.output && g.output.trim()) {
      let output = g.output;


      const alreadyFormatted = !!g.report?.vm_devirtualized || isAlreadyFormatted(output);
      if (req.body?.format !== false && !alreadyFormatted) output = beautifyLua(output);
      if (req.body?.rename) { const rr = renameLua(output); output = rr.code; }
      return res.json({ ok:true, tool, engine: g.engine, ms: Date.now()-t0, output, log: (r?.log||'') + '\n' + (g.log||''), detection: det, report: g.report || null, note: g.report?.vm_devirtualized ? 'VM devirtualised to source by the Prometheus semantic pipeline.' : 'Processed by real generic multi-pass recovery.' });
    }

    if (!(req.body?.options?.dynamic || gMax)) {
      const g2 = await deobfGeneric(src, { dynamic: true, differential: true, maximum: true, scriptKey: req.body?.script_key || req.body?.options?.scriptKey || "" });
      if (g2 && g2.ok && g2.output && g2.output.trim()) {
        let output = g2.output;
        if (req.body?.format !== false && !g2.report?.vm_devirtualized && !isAlreadyFormatted(output)) output = beautifyLua(output);
        if (req.body?.rename) { const rr = renameLua(output); output = rr.code; }
        return res.json({ ok:true, tool, engine: g2.engine, ms: Date.now()-t0, output, log: (r?.log||'') + '\n' + (g?.log||'') + '\n' + (g2.log||''), detection: det, report: g2.report || null, note: g2.report?.vm_devirtualized ? 'VM devirtualised to source by the Prometheus semantic pipeline.' : 'Processed by real generic multi-pass recovery with dynamic fallback.' });
      }
    }

    const errMsg = r?.error || r?.log || g?.error || `No recovery tool could process "${tool}".`;
    const errFooter = [
      '',
      '--[[ LuauXom Deobfuscation Error Report',
      `Tool: ${tool}`,
      `Tool: ${r?.engine || g?.engine || 'none'}`,
      `Error: ${String(errMsg).slice(0,2000)}`,
      'Missing/Unresolved:',
      ' - No recovery tool produced a verified deobfuscated output for this input.',
      ' - The input may be VM-protected, key-gated, runtime-gated, or require a specialized devirtualizer.',
      ' - Try Generic with Dynamic/Maximum options, provide script key if required, or select the appropriate specialized tool.',
      'Notes:',
      ` - ${(r?.log||'').slice(0,500).replace(/\n/g,' ')}`,
      ` - ${(g?.log||'').slice(0,500).replace(/\n/g,' ')}`,
      ']]',
      ''
    ].join('\n');
    const errOutput = `--[[ deobfuscated by LuauXom Site Generic Deobfuscator\n\nour yt : https://youtube.com/@axos0022\n\nour discord (LuauXom server) : https://discord.gg/hX4sbTbXyM\n\n]]\n\n-- Original input preserved below because deobfuscation failed.\n${src}\n${errFooter}`;
    return res.status(422).json({ ok:false, tool, engine: r?.engine || g?.engine || null, ms: Date.now()-t0, error: errMsg, output: errOutput, log: (r?.log||'') + '\n' + (g?.log||''), detection: det });
  } catch(e) {
    const em = String(e?.message || e);
    const errOutput = `--[[ deobfuscated by LuauXom Site Generic Deobfuscator\n\nour yt : https://youtube.com/@axos0022\n\nour discord (LuauXom server) : https://discord.gg/hX4sbTbXyM\n\n]]\n\n--[[ LuauXom Deobfuscation Error Report\nError: ${em.slice(0,2000)}\nMissing/Unresolved:\n - Internal server error during deobfuscation.\n]]\n`;
    return res.status(500).json({ ok:false, tool, engine: null, ms: Date.now()-t0, error: em, output: errOutput, detection: detect(src) });
  }
});

app.post('/api/deobfuscate/moonsec', async (req,res) => {
  req.body = { ...req.body, tool: 'moonsec' };
  req.url = '/api/deobfuscate';
  app.handle(req, res);
});

app.use(express.static(path.join(__dirname, 'dist')));
app.get('/{*splat}', (req,res) => res.sendFile(path.join(__dirname, 'dist', 'index.html')));

const port = process.env.PORT || 4173;
app.listen(port, '0.0.0.0', () => console.log(`LuauXom Site server on http://0.0.0.0:${port}`));
