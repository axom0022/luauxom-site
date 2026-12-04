import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const base = process.env.API_BASE || `http://127.0.0.1:${process.env.PORT || 4173}`;
async function post(path, payload) {
  const res = await fetch(`${base}${path}`, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload),
  });
  return { status: res.status, data: await res.json() };
}

const healthRes = await fetch(`${base}/api/tools/health`);
assert.equal(healthRes.status, 200, 'health endpoint responds');
const health = await healthRes.json();
assert.equal(health.ok, true);
for (const id of ['voltfuscator', 'moonsec', 'moonveil', 'ironbrew2', 'wynfuscate', 'luaobfuscator', '77fuscator', 'hidelat', 'prometheus', 'renamer']) {
  assert.equal(health.integrations.find((x) => x.id === id)?.available, true, `${id} entrypoint/runtime available`);
}
assert.equal(health.integrations.find((x) => x.id === 'whlist-fetcher')?.available, false, 'auth-bypass fetcher remains deliberately unintegrated');
assert.equal(health.integrations.find((x) => x.id === '77fuscator')?.sourceLift, false, '77fuscator stage-two source lift is not claimed');
console.log('health: listed engines present; 77fuscator source-lift gap and auth-gated fetcher are explicit');

const volt = await readFile(new URL('../public/samples/voltfuscator-v8-1-normal.lua', import.meta.url), 'utf8');
const voltResult = await post('/api/deobfuscate', { tool: 'voltfuscator', source: volt, format: false });
assert.equal(voltResult.status, 200);
assert.equal(voltResult.data.ok, true);
assert.equal(voltResult.data.sourceRecovered, true);
assert.ok(voltResult.data.output && voltResult.data.output !== volt);
console.log(`voltfuscator: full recovery gate passed (${voltResult.data.output.length} chars)`);

const moonveil = await readFile(new URL('../public/samples/moonveil-v1-4-5.lua', import.meta.url), 'utf8');
const moonveilResult = await post('/api/deobfuscate', { tool: 'moonveil', source: moonveil, format: false });
assert.equal(moonveilResult.status, 200);
assert.equal(moonveilResult.data.ok, true);
assert.equal(moonveilResult.data.sourceRecovered, false);
assert.equal(moonveilResult.data.report?.recovery_complete, false);
assert.ok(moonveilResult.data.output.includes('deobfuscated by Axomic moonveil'));
console.log(`moonveil: candidate surfaced with unverified status (${moonveilResult.data.output.length} chars)`);

const wyn = await readFile(new URL('../public/samples/wynfuscate-v15-sample.lua', import.meta.url), 'utf8');
const wynResult = await post('/api/deobfuscate', { tool: 'wynfuscate', source: wyn, format: false });
assert.equal(wynResult.status, 200);
assert.equal(wynResult.data.ok, true);
assert.notEqual(wynResult.data.sourceRecovered, true);
assert.equal(wynResult.data.report?.status, 'devirtualized_source_candidate');
assert.doesNotMatch(wynResult.data.output.slice(0, 100), /\\[0\\] unpack/);
console.log(`wynfuscate: selected lifted Lua candidate (not diagnostics; equivalence unverified, ${wynResult.data.output.length} chars)`);

const unsupported = await post('/api/deobfuscate', { tool: 'voltfuscator', source: 'local n = 42\nreturn n', format: false });
assert.equal(unsupported.status, 422, 'unsupported Volt input is not passed to generic fallback');
assert.equal(unsupported.data.ok, false);
console.log('voltfuscator negative path: unsupported input rejected without generic fallback');

const moonsec = await readFile(new URL('../public/samples/moonsec__31894a3d57a2e241.lua', import.meta.url), 'utf8');
const moonsecResult = await post('/api/deobfuscate', { tool: 'moonsec', source: moonsec, format: false });
assert.equal(moonsecResult.status, 422, 'unsupported MoonSec variant fails closed');
assert.match(String(moonsecResult.data.engine), /moonsec-deobfuscator-byaxom/i, 'dedicated MoonSec engine is actually selected');
console.log('moonsec: unsupported corpus variant reported by the dedicated engine (no generic pass-through)');

const f77 = await readFile(new URL('../public/samples/77fuscator__6ccb51ff80b8ca2c.lua', import.meta.url), 'utf8');
const f77Result = await post('/api/deobfuscate', { tool: '77fuscator-byaxom', source: f77, format: false });
assert.equal(f77Result.status, 422, '77fuscator diagnostics are not returned as source');
assert.match(String(f77Result.data.engine), /77fuscator-deobfuscator-byaxom/i);
console.log('77fuscator: no source lift for this variant; diagnostics are rejected as non-source output');
