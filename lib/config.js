// @ts-check
/**
 * Configuration normalization for dsh-sw-cae. No I/O, so it is unit-testable.
 * Config comes from the Cordis row (`cordis.patch.yml`), then env overrides are applied in index.js/runner.js.
 */

/**
 * @typedef {object} SwCaeConfig
 * @property {string} python          Absolute Python 3.11+ executable; empty = auto-detect.
 * @property {string} assembly        Default .SLDASM path; empty = auto-detect in the session workspace.
 * @property {string} outputDir       Output folder; relative paths resolve against session workspace; empty = sw-cae-out.
 * @property {string} extraPythonPath Extra PYTHONPATH entries separated by the OS path delimiter.
 * @property {number} timeoutSec      Hard ceiling for one tool call; each tool also has its own smaller ceiling.
 */

/** @type {Readonly<SwCaeConfig>} */
export const DEFAULT_CONFIG = Object.freeze({
  python: '',
  assembly: '',
  outputDir: '',
  extraPythonPath: '',
  timeoutSec: 1800,
});

/**
 * @param {unknown} raw
 * @returns {SwCaeConfig}
 */
export function normalizeConfig(raw) {
  const r = raw && typeof raw === 'object' ? /** @type {Record<string, unknown>} */ (raw) : {};
  /** @param {unknown} v */
  const str = (v) => (typeof v === 'string' ? v.trim() : '');
  const n = Number(r.timeoutSec);
  const timeoutSec = Number.isFinite(n) ? Math.min(Math.max(n, 30), 14400) : DEFAULT_CONFIG.timeoutSec;
  return {
    python: str(r.python),
    assembly: str(r.assembly),
    outputDir: str(r.outputDir),
    extraPythonPath: str(r.extraPythonPath),
    timeoutSec,
  };
}

/**
 * Effective values: explicit config wins, otherwise environment variables (handy when the bundle config is left empty).
 * @param {SwCaeConfig} config
 * @param {NodeJS.ProcessEnv} env
 * @returns {SwCaeConfig}
 */
export function applyEnvOverrides(config, env) {
  return {
    ...config,
    python: config.python || strEnv(env.SWCAE_PYTHON),
    assembly: config.assembly || strEnv(env.SWCAE_ASSEMBLY),
    outputDir: config.outputDir || strEnv(env.SWCAE_OUTPUT_DIR),
    extraPythonPath: config.extraPythonPath || strEnv(env.SWCAE_EXTRA_PYTHONPATH),
  };
}

/**
 * @param {string | undefined} v
 * @returns {string}
 */
function strEnv(v) {
  return typeof v === 'string' ? v.trim() : '';
}
