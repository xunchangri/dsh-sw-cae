// Host-side smoke test without DSH: exercises the payload the same way the plugin tools do.
// Usage: node tools/smoke.mjs      (from the plugin directory; needs Python 3.11+ on PATH or SWCAE_PYTHON)
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { formatDoctor, formatResult } from '../lib/protocol.js';
import { runPython } from '../lib/runner.js';

const HERE = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const PAYLOAD = path.join(HERE, 'payload', 'sw-exam');
const base = { python: process.env.SWCAE_PYTHON || '', payloadRoot: PAYLOAD, cwd: PAYLOAD, timeoutMs: 30_000, explicitPython: process.env.SWCAE_PYTHON || '' };

let failed = 0;
const doctorRes = await runPython([path.join(PAYLOAD, 'host', 'cae_doctor.py')], base);
try {
  const doc = JSON.parse((doctorRes.stdout || '').trim().split(/\r?\n/).pop() || '{}');
  console.log(formatDoctor(doc));
  if (!doc.pure_cae_ready) { console.error('smoke: pure_cae_ready is false'); failed++; }
} catch (e) {
  console.error('smoke: doctor failed', doctorRes.error, doctorRes.stderr, e);
  failed++;
}

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'swcae-smoke-'));
for (const [kind, stem, args] of [
  ['kinematics', 'kinematics', ['kinematics', '--pitch', '5', '--out', tmp]],
  ['fea', 'fea', ['fea', '--torque', '20 N·m', '--cutting-force', '300 N', '--out', tmp]],
  ['strength', 'strength', ['strength', '--torque', '2 N·m', '--out', tmp]],
]) {
  const res = await runPython(['-m', 'swcae', ...args], { ...base, timeoutMs: 60_000, outDir: tmp });
  let report;
  try { report = JSON.parse(fs.readFileSync(path.join(tmp, `${stem}.json`), 'utf8')); } catch { /* noop */ }
  const text = formatResult({ kind, exitCode: res.exitCode, stdout: res.stdout, stderr: res.stderr, timedOut: res.timedOut, aborted: res.aborted, error: res.error, report });
  console.log(text.split('\n').slice(0, 4).join('\n'));
  if (res.exitCode !== 0 || !report) { console.error(`smoke: ${kind} failed exit=${res.exitCode}`); failed++; }
}
fs.rmSync(tmp, { recursive: true, force: true });
console.log(failed ? `SMOKE FAIL (${failed})` : 'SMOKE OK');
process.exit(failed ? 1 : 0);
