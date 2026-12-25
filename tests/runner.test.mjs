import assert from 'node:assert/strict';
import path from 'node:path';
import test from 'node:test';
import { buildPythonEnv, buildPythonPath, pythonCandidates } from '../lib/runner.js';

test('pythonCandidates: explicit first, env second, no duplicates', () => {
  const win = pythonCandidates('D:\\python.exe', { SWCAE_PYTHON: 'C:\\Py\\python.exe' });
  assert.equal(win[0], 'D:\\python.exe');
  assert.equal(win[1], 'C:\\Py\\python.exe');
  assert.equal(new Set(win).size, win.length);
  const only = pythonCandidates('', {});
  assert.ok(only.length >= 1);
});

test('buildPythonPath: payload first, preserves existing, adds site-packages/win32 dirs, dedupes', () => {
  const payload = path.resolve('/payload/sw-exam');
  const exe = path.resolve('/py/python.exe');
  const p = buildPythonPath({ payloadRoot: payload, pythonExe: exe, extraPythonPath: ['/extra/a', '/extra/b'].join(path.delimiter), existing: ['/old', payload].join(path.delimiter) });
  const parts = p.split(path.delimiter);
  assert.equal(parts[0], payload);
  assert.ok(parts.includes('/old'));
  assert.ok(parts.includes('/extra/a'));
  assert.ok(parts.includes(path.join(path.dirname(exe), 'Lib', 'site-packages')));
  assert.ok(parts.includes(path.join(path.dirname(exe), 'Lib', 'site-packages', 'win32')));
  assert.ok(parts.includes(path.join(path.dirname(exe), 'Lib', 'site-packages', 'pythonwin')));
  assert.equal(parts.filter((x) => x === payload).length, 1, 'payload not duplicated');
});

test('buildPythonEnv: sets utf8, SWCAE_OUT/ASSEMBLY when given, removes stale ones when absent', () => {
  const env = buildPythonEnv({ payloadRoot: '/p', pythonExe: '/py/python.exe', env: { PATH: 'x', SWCAE_OUT: 'stale', SWCAE_ASSEMBLY: 'stale' }, outDir: '/o', assembly: '/a.SLDASM' });
  assert.equal(env.PYTHONIOENCODING, 'utf-8');
  assert.equal(env.PYTHONUTF8, '1');
  assert.equal(env.SWCAE_OUT, '/o');
  assert.equal(env.SWCAE_ASSEMBLY, '/a.SLDASM');
  const env2 = buildPythonEnv({ payloadRoot: '/p', pythonExe: '/py/python.exe', env: { PATH: 'x', SWCAE_OUT: 'stale', SWCAE_ASSEMBLY: 'stale' } });
  assert.equal(env2.SWCAE_OUT, undefined);
  assert.equal(env2.SWCAE_ASSEMBLY, undefined);
});
