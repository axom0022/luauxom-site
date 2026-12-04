import { spawn } from 'node:child_process';
import process from 'node:process';

const children = [];
const start = (label, command, args) => {
  const child = spawn(command, args, { stdio: 'inherit', env: process.env });
  child.on('exit', (code, signal) => {
    if (code && !signal) console.error(`${label} exited with code ${code}`);
    if (code && !signal) shutdown(code);
  });
  children.push(child);
};

let stopping = false;
function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) if (!child.killed) child.kill('SIGTERM');
  setTimeout(() => process.exit(code), 200).unref();
}

process.on('SIGINT', () => shutdown(0));
process.on('SIGTERM', () => shutdown(0));
start('LuauXom API', process.execPath, ['server.mjs']);
start('Vite', process.execPath, ['node_modules/vite/bin/vite.js', '--host', '0.0.0.0']);
