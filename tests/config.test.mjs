import assert from 'node:assert/strict';
import test from 'node:test';
import { applyEnvOverrides, DEFAULT_CONFIG, normalizeConfig } from '../lib/config.js';

test('normalizeConfig fills defaults for junk input', () => {
  assert.deepEqual(normalizeConfig(undefined), DEFAULT_CONFIG);
  assert.deepEqual(normalizeConfig(null), DEFAULT_CONFIG);
  assert.deepEqual(normalizeConfig('x'), DEFAULT_CONFIG);
});

test('normalizeConfig trims strings and clamps timeoutSec', () => {
  const c = normalizeConfig({ python: '  D:\\python.exe ', assembly: ' a.SLDASM ', outputDir: ' out ', extraPythonPath: ' x ', timeoutSec: 5 });
  assert.equal(c.python, 'D:\\python.exe');
  assert.equal(c.assembly, 'a.SLDASM');
  assert.equal(c.outputDir, 'out');
  assert.equal(c.extraPythonPath, 'x');
  assert.equal(c.timeoutSec, 30, 'below minimum clamps to 30');
  assert.equal(normalizeConfig({ timeoutSec: 999999 }).timeoutSec, 14400);
  assert.equal(normalizeConfig({ timeoutSec: 'abc' }).timeoutSec, 1800);
  assert.equal(normalizeConfig({ python: 42 }).python, '');
});

test('applyEnvOverrides: config wins, env fills blanks only', () => {
  const cfg = normalizeConfig({ python: 'cfgpy' });
  const env = { SWCAE_PYTHON: 'envpy', SWCAE_ASSEMBLY: 'E:\\a.SLDASM', SWCAE_OUTPUT_DIR: 'o', SWCAE_EXTRA_PYTHONPATH: 'p' };
  const eff = applyEnvOverrides(cfg, env);
  assert.equal(eff.python, 'cfgpy');
  assert.equal(eff.assembly, 'E:\\a.SLDASM');
  assert.equal(eff.outputDir, 'o');
  assert.equal(eff.extraPythonPath, 'p');
  assert.equal(applyEnvOverrides(normalizeConfig({}), { SWCAE_PYTHON: '  e  ' }).python, 'e');
});
