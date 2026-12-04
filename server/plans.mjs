import { createHmac, createHash, randomBytes, scryptSync, timingSafeEqual } from 'node:crypto';

export const PLAN_LIMITS = Object.freeze({
  free: Object.freeze({ maxInputBytes: 1024 * 1024, genericCooldownSeconds: 300 }),
  pro: Object.freeze({ maxInputBytes: 3 * 1024 * 1024, genericCooldownSeconds: 180 }),
  vip: Object.freeze({ maxInputBytes: 10 * 1024 * 1024, genericCooldownSeconds: 5 }),
});

const TIER_RANK = Object.freeze({ free: 0, pro: 1, vip: 2 });
const freeCooldowns = new Map();

export function createPlanManager({ pool, ipHashSecret, ownerPasswordHash }) {
  let schemaPromise;

  async function ensureSchema() {
    if (!pool) throw new Error('Persistent plan storage is not configured.');
    if (!ipHashSecret || ipHashSecret.length < 32) throw new Error('IP_HASH_SECRET must be configured with at least 32 characters.');
    if (!schemaPromise) {
      schemaPromise = pool.query(`
        CREATE TABLE IF NOT EXISTS luauxom_plan_codes (
          code_hash TEXT PRIMARY KEY,
          tier TEXT NOT NULL CHECK (tier IN ('pro', 'vip')),
          uses_limit INTEGER NOT NULL CHECK (uses_limit > 0),
          uses_count INTEGER NOT NULL DEFAULT 0 CHECK (uses_count >= 0),
          expires_at TIMESTAMPTZ NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS luauxom_plan_redemptions (
          code_hash TEXT NOT NULL REFERENCES luauxom_plan_codes(code_hash) ON DELETE CASCADE,
          ip_hash TEXT NOT NULL,
          tier TEXT NOT NULL CHECK (tier IN ('pro', 'vip')),
          expires_at TIMESTAMPTZ NOT NULL,
          redeemed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY (code_hash, ip_hash)
        );
        CREATE INDEX IF NOT EXISTS luauxom_plan_redemptions_ip_expiry
          ON luauxom_plan_redemptions (ip_hash, expires_at DESC);
        CREATE TABLE IF NOT EXISTS luauxom_plan_cooldowns (
          ip_hash TEXT PRIMARY KEY,
          next_allowed_at TIMESTAMPTZ NOT NULL
        );
      `).catch((error) => {
        schemaPromise = null;
        throw error;
      });
    }
    await schemaPromise;
  }

  function ipHash(req) {
    if (!ipHashSecret || ipHashSecret.length < 32) throw new Error('IP_HASH_SECRET must be configured with at least 32 characters.');
    const ip = String(req.ip || req.socket?.remoteAddress || 'unknown');
    return createHmac('sha256', ipHashSecret).update(ip).digest('hex');
  }

  function planPayload(tier, expiresAt = null, persistent = Boolean(pool)) {
    const normalized = PLAN_LIMITS[tier] ? tier : 'free';
    return { tier: normalized, ...PLAN_LIMITS[normalized], expiresAt, persistent };
  }

  async function activePlan(client, key) {
    const result = await client.query(`
      SELECT tier, expires_at
      FROM luauxom_plan_redemptions
      WHERE ip_hash = $1 AND expires_at > NOW()
      ORDER BY CASE tier WHEN 'vip' THEN 2 ELSE 1 END DESC, expires_at DESC
      LIMIT 1
    `, [key]);
    if (!result.rowCount) return planPayload('free');
    return planPayload(result.rows[0].tier, new Date(result.rows[0].expires_at).toISOString());
  }

  async function getPlan(req) {
    if (!pool) return planPayload('free', null, false);
    await ensureSchema();
    return activePlan(pool, ipHash(req));
  }

  async function takeGenericCooldown(req, tier) {
    const seconds = PLAN_LIMITS[tier]?.genericCooldownSeconds || PLAN_LIMITS.free.genericCooldownSeconds;
    const key = pool ? (await ensureSchema(), ipHash(req)) : String(req.ip || req.socket?.remoteAddress || 'unknown');
    const now = Date.now();
    if (!pool) {
      const next = freeCooldowns.get(key) || 0;
      if (next > now) return { allowed: false, retryAfter: Math.max(1, Math.ceil((next - now) / 1000)), seconds };
      freeCooldowns.set(key, now + seconds * 1000);
      return { allowed: true, retryAfter: 0, seconds };
    }

    const reserved = await pool.query(`
      INSERT INTO luauxom_plan_cooldowns (ip_hash, next_allowed_at)
      VALUES ($1, NOW() + ($2 * INTERVAL '1 second'))
      ON CONFLICT (ip_hash) DO UPDATE
        SET next_allowed_at = NOW() + ($2 * INTERVAL '1 second')
        WHERE luauxom_plan_cooldowns.next_allowed_at <= NOW()
      RETURNING next_allowed_at
    `, [key, seconds]);
    if (reserved.rowCount) return { allowed: true, retryAfter: 0, seconds };
    const current = await pool.query('SELECT GREATEST(1, CEIL(EXTRACT(EPOCH FROM next_allowed_at - NOW())))::integer AS retry_after FROM luauxom_plan_cooldowns WHERE ip_hash = $1', [key]);
    return { allowed: false, retryAfter: current.rows[0]?.retry_after || seconds, seconds };
  }

  function verifyOwnerPassword(candidate) {
    if (!ownerPasswordHash) return false;
    const [scheme, saltText, digestText] = String(ownerPasswordHash).split('$');
    if (scheme !== 'scrypt' || !saltText || !digestText) return false;
    try {
      const expected = Buffer.from(digestText, 'base64url');
      const actual = scryptSync(String(candidate || ''), Buffer.from(saltText, 'base64url'), expected.length);
      return expected.length === actual.length && timingSafeEqual(expected, actual);
    } catch {
      return false;
    }
  }

  async function createCode({ tier, usesLimit, expiresAt }) {
    if (!pool) throw new Error('Configure DATABASE_URL before creating tier codes.');
    await ensureSchema();
    if (!['pro', 'vip'].includes(tier)) throw new Error('Choose Pro or VIP for a redeemable code.');
    const uses = Number(usesLimit);
    if (!Number.isInteger(uses) || uses < 1 || uses > 10000) throw new Error('Uses must be an integer from 1 to 10000.');
    const expiry = new Date(expiresAt);
    if (!Number.isFinite(expiry.getTime()) || expiry.getTime() <= Date.now()) throw new Error('Choose an expiry date in the future.');
    const code = `LUX-${tier.toUpperCase()}-${randomBytes(20).toString('hex').toUpperCase()}`;
    const codeHash = createHash('sha256').update(code).digest('hex');
    await pool.query('INSERT INTO luauxom_plan_codes (code_hash, tier, uses_limit, expires_at) VALUES ($1, $2, $3, $4)', [codeHash, tier, uses, expiry.toISOString()]);
    return { code, tier, usesLimit: uses, usesRemaining: uses, expiresAt: expiry.toISOString() };
  }

  async function redeemCode(req, rawCode) {
    if (!pool) throw new Error('Tier-code redemption is unavailable until DATABASE_URL is configured.');
    await ensureSchema();
    const code = String(rawCode || '').trim().toUpperCase();
    if (!/^LUX-(PRO|VIP)-[A-F0-9]{40}$/.test(code)) throw new Error('That tier code is not valid.');
    const key = ipHash(req);
    const codeHash = createHash('sha256').update(code).digest('hex');
    const client = await pool.connect();
    try {
      await client.query('BEGIN');
      const codeResult = await client.query('SELECT tier, uses_limit, uses_count, expires_at FROM luauxom_plan_codes WHERE code_hash = $1 FOR UPDATE', [codeHash]);
      if (!codeResult.rowCount) throw new Error('That tier code is not valid.');
      const record = codeResult.rows[0];
      const expiry = new Date(record.expires_at);
      if (expiry.getTime() <= Date.now()) throw new Error('That tier code has expired.');
      const prior = await client.query('SELECT tier, expires_at FROM luauxom_plan_redemptions WHERE code_hash = $1 AND ip_hash = $2', [codeHash, key]);
      if (prior.rowCount) {
        const plan = await activePlan(client, key);
        await client.query('COMMIT');
        return { plan, alreadyRedeemed: true };
      }
      if (record.uses_count >= record.uses_limit) throw new Error('That tier code has no uses remaining.');
      const current = await activePlan(client, key);
      if (TIER_RANK[current.tier] >= TIER_RANK[record.tier]) {
        await client.query('COMMIT');
        return { plan: current, alreadyOnTier: true };
      }
      await client.query('UPDATE luauxom_plan_codes SET uses_count = uses_count + 1 WHERE code_hash = $1', [codeHash]);
      await client.query('INSERT INTO luauxom_plan_redemptions (code_hash, ip_hash, tier, expires_at) VALUES ($1, $2, $3, $4)', [codeHash, key, record.tier, expiry.toISOString()]);
      await client.query('COMMIT');
      return { plan: planPayload(record.tier, expiry.toISOString()), alreadyRedeemed: false };
    } catch (error) {
      await client.query('ROLLBACK').catch(() => {});
      throw error;
    } finally {
      client.release();
    }
  }

  return { getPlan, takeGenericCooldown, verifyOwnerPassword, createCode, redeemCode, persistent: Boolean(pool) };
}
