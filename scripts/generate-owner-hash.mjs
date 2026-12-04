import { emitKeypressEvents } from 'node:readline';
import { randomBytes, scryptSync } from 'node:crypto';

async function readHiddenPassword() {
  if (!process.stdin.isTTY || typeof process.stdin.setRawMode !== 'function') {
    let input = '';
    for await (const chunk of process.stdin) input += chunk;
    return input.trimEnd();
  }
  emitKeypressEvents(process.stdin);
  process.stdin.setRawMode(true);
  process.stdin.resume();
  process.stderr.write('Owner password (hidden): ');
  return await new Promise((resolve, reject) => {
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

const password = await readHiddenPassword();
if (password.length < 16) {
  process.stderr.write('Use an owner password with at least 16 characters.\n');
  process.exitCode = 1;
} else {
  const salt = randomBytes(16);
  const digest = scryptSync(password, salt, 64);
  process.stdout.write(`scrypt$${salt.toString('base64url')}$${digest.toString('base64url')}\n`);
}
