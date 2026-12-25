// @ts-check
/**
 * Host-side process adapter. The ONLY module that spawns processes or touches the filesystem.
 * Business logic lives in the Python `swcae` package; this file only resolves Python, builds a
 * portable PYTHONPATH, runs a command with a timeout/abort signal, and returns captured output.
 */
import { spawn, spawnSync } from 'node:child_process';
import path from 'node:path';
import process from 'node:process';

const isWin = process.platform === 'win32';
const MAX_CAPTURE = 4 * 1024 * 1024;

/**
 * @typedef {object} RunResult
 * @property {number | null} exitCode
 * @property {string} stdout
 * @property {string} stderr
 * @property {boolean} timedOut
 * @property {boolean} aborted
 * @property {string | null} error
 */

/**
 * @typedef {object} RunOptions
 * @property {string} python
 * @property {string} payloadRoot
 * @property {string} [extraPythonPath]
 * @property {string} [cwd]
 * @property {string} [outDir]
 * @property {string} [assembly]
 * @property {number} [timeoutMs]
 * @property {AbortSignal} [signal]
 * @property {NodeJS.ProcessEnv} [env]
 */

/** @type {Map<string, string>} */
const cache = new Map();

/**
 * Candidate executables in priority order. Pure function for tests.
 * @param {string} explicit
 * @param {NodeJS.ProcessEnv} env
 * @returns {string[]}
 */
export function pythonCandidates(explicit, env) {
  const out = [];
  if (explicit) out.push(explicit);
  const fromEnv = (env.SWCAE_PYTHON || '').trim();
  if (fromEnv) out.push(fromEnv);
  if (isWin) out.push('python', 'python3');
  else out.push('python3', 'python');
  return [...new Set(out)];
}

/**
 * PYTHONPATH entries: payload first, then existing value, then configured extras, then auto-detected site dirs.
 * Pure (does not check existence); nonexistent directories are harmless to Python.
 * @param {{payloadRoot: string, pythonExe: string, extraPythonPath?: string, existing?: string}} p
 * @returns {string}
 */
export function buildPythonPath(p) {
  /** @type {string[]} */
  const parts = [p.payloadRoot];
  for (const chunk of (p.existing || '').split(path.delimiter)) if (chunk.trim()) parts.push(chunk.trim());
  for (const chunk of (p.extraPythonPath || '').split(path.delimiter)) if (chunk.trim()) parts.push(chunk.trim());
  const prefix = path.dirname(p.pythonExe);
  const sp = path.join(prefix, 'Lib', 'site-packages');
  parts.push(
    sp,
    path.join(sp, 'win32'),
    path.join(sp, 'win32', 'lib'),
    path.join(sp, 'pythonwin'),
    path.join(sp, 'pywin32_system32'),
  );
  // Windows paths are case-insensitive; dedupe accordingly.
  const seen = new Set();
  const kept = [];
  for (const item of parts) {
    const key = isWin ? item.toLowerCase() : item;
    if (seen.has(key)) continue;
    seen.add(key);
    kept.push(item);
  }
  return kept.join(path.delimiter);
}

/**
 * @param {{payloadRoot: string, pythonExe: string, extraPythonPath?: string, env?: NodeJS.ProcessEnv, outDir?: string, assembly?: string}} p
 * @returns {NodeJS.ProcessEnv}
 */
export function buildPythonEnv(p) {
  const base = { ...(p.env || process.env) };
  /** @type {NodeJS.ProcessEnv} */
  const env = base;
  env.PYTHONPATH = buildPythonPath({
    payloadRoot: p.payloadRoot,
    pythonExe: p.pythonExe,
    extraPythonPath: p.extraPythonPath,
    existing: base.PYTHONPATH,
  });
  env.PYTHONIOENCODING = 'utf-8';
  env.PYTHONUTF8 = '1';
  env.SWCAE_PLUGIN = '1';
  if (p.outDir) env.SWCAE_OUT = p.outDir;
  else delete env.SWCAE_OUT;
  if (p.assembly) env.SWCAE_ASSEMBLY = p.assembly;
  else delete env.SWCAE_ASSEMBLY;
  return env;
}

/**
 * Run `<candidate> --version` once to verify a real Python 3.11+.
 * @param {string} candidate
 * @returns {{ok: boolean, version?: string, reason?: string}}
 */
function probePython(candidate) {
  try {
    const r = spawnSync(candidate, ['--version'], {
      timeout: 5000,
      windowsHide: true,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    const text = `${r.stdout || ''} ${r.stderr || ''}`.trim();
    const m = /Python\s+(\d+)\.(\d+)(?:\.(\d+))?/.exec(text);
    if (r.status === 0 && m) {
      const major = Number(m[1]);
      const minor = Number(m[2]);
      if (major > 3 || (major === 3 && minor >= 11)) return { ok: true, version: m[0] };
      return { ok: false, reason: `${m[0]} 过旧，需要 Python >= 3.11` };
    }
    if (r.error) return { ok: false, reason: r.error.message };
    return { ok: false, reason: `退出码 ${r.status}: ${text.slice(0, 120) || '无输出'}` };
  } catch (e) {
    return { ok: false, reason: e instanceof Error ? e.message : String(e) };
  }
}

/**
 * Resolve a usable Python once per explicit setting. Throws an actionable Error when none works.
 * @param {{explicit?: string, env?: NodeJS.ProcessEnv}} [opts]
 * @returns {{exe: string, version: string}}
 */
export function resolvePython(opts = {}) {
  const env = opts.env || process.env;
  const candidates = pythonCandidates(opts.explicit || '', env);
  const cacheKey = candidates.join('\u0000');
  const hit = cache.get(cacheKey);
  if (hit) {
    const r = probePython(hit);
    if (r.ok) return { exe: hit, version: r.version || '' };
    cache.delete(cacheKey);
  }
  /** @type {string[]} */
  const reasons = [];
  for (const cand of candidates) {
    const r = probePython(cand);
    if (r.ok) {
      cache.set(cacheKey, cand);
      return { exe: cand, version: r.version || '' };
    }
    if (opts.explicit || cand === (env.SWCAE_PYTHON || '').trim()) reasons.push(`${cand}: ${r.reason}`);
  }
  const hint = '找不到 Python 3.11+。请在 DSH 插件配置里设置 python 为解释器绝对路径（或设置环境变量 SWCAE_PYTHON），然后重试 sw_cae_doctor。';
  throw new Error(`${hint}${reasons.length ? ` 详情：${reasons.join('；')}` : ''}`);
}

/**
 * @param {string} command
 * @param {string[]} args
 * @param {RunOptions} opts
 * @returns {Promise<RunResult>}
 */
export function runProcess(command, args, opts) {
  return new Promise((resolvePromise) => {
    const timeoutMs = opts.timeoutMs || 60_000;
    /** @type {RunResult} */
    const result = { exitCode: null, stdout: '', stderr: '', timedOut: false, aborted: false, error: null };
    let settled = false;
    let child;
    try {
      child = spawn(command, args, {
        cwd: opts.cwd,
        env: opts.env,
        windowsHide: true,
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch (e) {
      result.error = e instanceof Error ? e.message : String(e);
      resolvePromise(result);
      return;
    }
    const append = (/** @type {'stdout'|'stderr'} */ key, /** @type {Buffer} */ chunk) => {
      if (result[key].length >= MAX_CAPTURE) return;
      result[key] += chunk.toString('utf8');
      if (result[key].length > MAX_CAPTURE) result[key] = result[key].slice(0, MAX_CAPTURE) + '\n…[truncated]';
    };
    child.stdout.on('data', (c) => append('stdout', c));
    child.stderr.on('data', (c) => append('stderr', c));
    const finish = (/** @type {number | null} */ code, /** @type {string | null} */ err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (onAbort) opts.signal?.removeEventListener('abort', onAbort);
      result.exitCode = code;
      if (err) result.error = err;
      resolvePromise(result);
    };
    const timer = setTimeout(() => {
      result.timedOut = true;
      child.kill();
    }, timeoutMs);
    /** @type {(() => void) | null} */
    let onAbort = null;
    if (opts.signal) {
      if (opts.signal.aborted) {
        result.aborted = true;
        child.kill();
      } else {
        onAbort = () => {
          result.aborted = true;
          child.kill();
        };
        opts.signal.addEventListener('abort', onAbort, { once: true });
      }
    }
    child.on('error', (e) => finish(null, e.message));
    child.on('close', (code) => finish(code, null));
  });
}

/**
 * Run a Python command with the portable environment. `args` are arguments to Python itself (`['-m', 'swcae', ...]` or `[script]`).
 * @param {string[]} args
 * @param {RunOptions & {explicitPython?: string}} opts
 * @returns {Promise<RunResult & {python: string}>}
 */
export async function runPython(args, opts) {
  let resolved;
  try {
    resolved = resolvePython({ explicit: opts.explicitPython || opts.python || '', env: opts.env });
  } catch (e) {
    return { exitCode: null, stdout: '', stderr: '', timedOut: false, aborted: false, error: e instanceof Error ? e.message : String(e), python: '' };
  }
  const env = buildPythonEnv({
    payloadRoot: opts.payloadRoot,
    pythonExe: resolved.exe,
    extraPythonPath: opts.extraPythonPath,
    env: opts.env,
    outDir: opts.outDir,
    assembly: opts.assembly,
  });
  const result = await runProcess(resolved.exe, args, { ...opts, env });
  return { ...result, python: resolved.exe };
}
