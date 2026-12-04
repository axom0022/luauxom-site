import { emitKeypressEvents } from 'node:readline';

const args = new Map();
for (let index = 2; index < process.argv.length; index += 1) {
  const key = process.argv[index];
  if (!key.startsWith('--') || !process.argv[index + 1] || process.argv[index + 1].startsWith('--')) {
    process.stderr.write('Usage: node scripts/create-tier-code.mjs --tier pro|vip --uses 1 --expires 2027-01-31T23:59:00Z\n');
    process.exit(2);
  }
  args.set(key.slice(2), process.argv[++index]);
}

const tier = String(args.get('tier') || '').toLowerCase();
const usesLimit = Number(args.get('uses'));
const expiresAt = new Date(args.get('expires') || '');
if (!['pro', 'vip'].includes(tier) || !Number.isInteger(usesLimit) || usesLimit < 1 || usesLimit > 10000 || !Number.isFinite(expiresAt.getTime()) || expiresAt.getTime() <= Date.now()) {
  process.stderr.write('Invalid tier/use/expiry. Use pro or vip, 1–10000 redemptions, and a future ISO date.\n');
  process.exit(2);
}
if (!process.stdin.isTTY || typeof process.stdin.setRawMode !== 'function') {
  process.stderr.write('Run this command from an interactive terminal so the owner password can be entered without echo.\n');
  process.exit(2);
}

function readHiddenPassword() {
  emitKeypressEvents(process.stdin);
  process.stdin.setRawMode(true);
  process.stdin.resume();
  process.stderr.write('Owner password (hidden): ');
  return new Promise((resolve, reject) => {
    let value = '';
    const finish = (error) => {
      process.stdin.removeListener('keypress', onKey);
      process.stdin.setRawMode(false);
      process.stdin.pause();
      process.stderr.write('\n');
      error ? reject(error) : resolve(value);
    };
    const onKey = (text, key = {}) => {
      if (key.ctrl && key.name === 'c') return finish(new Error('Cancelled.'));
      if (key.name === 'return' || key.name === 'enter') return finish();
      if (key.name === 'backspace') { value = value.slice(0, -1); return; }
      if (text && !key.ctrl && !key.meta) value += text;
    };
    process.stdin.on('keypress', onKey);
  });
}

const apiBase = (process.env.LUAUXOM_API_BASE || 'https://luauxom-api.onrender.com').replace(/\/$/, '');
let parsedBase;
try { parsedBase = new URL(apiBase); } catch {
  process.stderr.write('LUAUXOM_API_BASE must be an absolute HTTPS URL.\n');
  process.exit(2);
}
if (parsedBase.username || parsedBase.password || parsedBase.search || parsedBase.hash) {
  process.stderr.write('LUAUXOM_API_BASE must not contain credentials, query parameters, or fragments.\n');
  process.exit(2);
}
if (parsedBase.protocol !== 'https:' && !['localhost', '127.0.0.1'].includes(parsedBase.hostname)) {
  process.stderr.write('Refusing to send the owner password over non-HTTPS.\n');
  process.exit(2);
}

try {
  const password = await readHiddenPassword();
  if (!password) throw new Error('Owner password cannot be empty.');
  const response = await fetch(`${apiBase}/api/owner/codes`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
    body: JSON.stringify({ password, tier, usesLimit, expiresAt: expiresAt.toISOString() }),
    signal: AbortSignal.timeout(15_000),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || !result.ok) throw new Error(result.error || `Owner API returned HTTP ${response.status}.`);
  process.stdout.write(`Created ${result.tier.toUpperCase()} code (${result.usesLimit} redemption(s), expires ${result.expiresAt}):\n${result.code}\nStore and share this code privately; it is shown only once.\n`);
} catch (error) {
  process.stderr.write(`${String(error?.message || 'Could not create a tier code.')}\n`);
  process.exitCode = 1;
}
