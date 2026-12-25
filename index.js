// @ts-check
/**
 * dsh-sw-cae — model-facing tools for the SolidWorks CAE toolkit.
 *
 * Architecture: this file is a THIN host adapter. It registers six deterministic tools whose work is done by the
 * typed, unit-tested Python package `swcae` (payload/sw-exam/swcae) and its host runners (payload/sw-exam/host).
 * There is no CAE math and no COM code here — only argument marshalling, path resolution, and text formatting.
 */
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { applyEnvOverrides, normalizeConfig } from './lib/config.js';
import { formatDoctor, formatResult } from './lib/protocol.js';
import { resolvePython, runPython } from './lib/runner.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PAYLOAD_ROOT = path.join(HERE, 'payload', 'sw-exam');

/** @typedef {import('./lib/config.js').SwCaeConfig} SwCaeConfig */

/** @type {any} */
const textOnly = {
  schema: { type: 'object', additionalProperties: false, properties: { text: { type: 'string' } }, required: ['text'] },
  render: (/** @type {any} */ _args, /** @type {any} */ value) => [{ type: 'text', text: value.text }],
};

const ZH = 'zh-CN';

/**
 * @param {unknown} v
 * @param {number} fallback
 * @returns {number}
 */
function numberOr(v, fallback) {
  return typeof v === 'number' && Number.isFinite(v) ? v : fallback;
}

/**
 * @param {unknown} v
 * @param {number} fallback
 * @returns {number}
 */
function intOr(v, fallback) {
  return Math.max(1, Math.trunc(numberOr(v, fallback)));
}

/**
 * Keep only finite numeric entries of an optional numeric array argument.
 * @param {unknown} v
 * @returns {number[]}
 */
function numberList(v) {
  return Array.isArray(v) ? v.filter((/** @type {unknown} */ x) => typeof x === 'number' && Number.isFinite(x)) : [];
}

/**
 * Session workspace: explicit `workdir` argument, else DSH's workingDirectory service, else process.cwd().
 * @param {any} ctx
 * @param {any} exec
 * @param {any} args
 * @returns {Promise<string>}
 */
async function resolveWorkdir(ctx, exec, args) {
  const explicit = args && typeof args.workdir === 'string' ? args.workdir.trim() : '';
  if (explicit) return path.resolve(explicit);
  const wd = typeof ctx.get === 'function' ? ctx.get('workingDirectory') : undefined;
  if (wd && exec && exec.agent) {
    try {
      const p = await wd.ensure(exec.agent, exec.signal);
      if (typeof p === 'string' && p) return p;
    } catch {
      /* fall through */
    }
    try {
      const p = wd.get(exec.agent.session ?? exec.agent);
      if (typeof p === 'string' && p) return p;
    } catch {
      /* fall through */
    }
  }
  return process.cwd();
}

/**
 * @param {string} p
 * @returns {boolean}
 */
function isFile(p) {
  try {
    return fs.statSync(p).isFile();
  } catch {
    return false;
  }
}

/**
 * Resolve the assembly: explicit argument, then configured path, then one obvious .SLDASM in the workspace.
 * @param {string} cwd
 * @param {string} configured
 * @param {unknown} argAssembly
 * @returns {string}
 */
function resolveAssembly(cwd, configured, argAssembly) {
  const explicit = typeof argAssembly === 'string' ? argAssembly.trim() : '';
  if (explicit) return path.resolve(cwd, explicit);
  if (configured) {
    const p = path.resolve(cwd, configured);
    if (!isFile(p)) throw new Error(`配置的装配路径不存在: ${p}。请把 assembly 改成有效 .SLDASM 的绝对路径，或在调用时传 assembly。`);
    return p;
  }
  /** @type {string[]} */
  const found = [];
  const skip = new Set(['node_modules', '.git', 'payload', 'dist', 'build']);
  const consider = (/** @type {string} */ dir, /** @type {number} */ depth) => {
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      if (e.name.startsWith('.') || e.name.startsWith('~$')) continue;
      const full = path.join(dir, e.name);
      if (e.isFile() && e.name.toLowerCase().endsWith('.sldasm')) found.push(full);
      else if (e.isDirectory() && depth > 0 && !skip.has(e.name)) consider(full, depth - 1);
    }
  };
  consider(cwd, 1);
  if (found.length === 1) return found[0];
  if (found.length > 1) {
    throw new Error(`当前工作目录有多个装配，不能自动选择: ${found.map((p) => path.basename(p)).join(', ')}。请显式传 assembly 绝对路径。`);
  }
  throw new Error(
    `未找到 .SLDASM。请传 assembly 参数（如 D:\\proj\\ZP.SLDASM），或在插件配置 assembly / 环境变量 SWCAE_ASSEMBLY 指定。当前工作目录: ${cwd}`,
  );
}

/**
 * @param {string} p
 * @returns {unknown}
 */
function readJson(p) {
  try {
    return JSON.parse(fs.readFileSync(p, 'utf8'));
  } catch {
    return undefined;
  }
}

/**
 * Shared executor for the Python CLI tools.
 * @param {{kind: string, cfg: SwCaeConfig, ctx: any, exec: any, args: any, sub: string, pythonArgs: (outDir: string) => string[],
 *          reportStem: string, timeoutMs: number, withAssembly?: boolean}} p
 */
async function runPureTool(p) {
  const cwd = await resolveWorkdir(p.ctx, p.exec, p.args);
  const outDir = path.resolve(cwd, p.cfg.outputDir || 'sw-cae-out', p.sub);
  fs.mkdirSync(outDir, { recursive: true });
  const args = p.pythonArgs(outDir);
  const res = await runPython(args, {
    python: p.cfg.python,
    payloadRoot: PAYLOAD_ROOT,
    extraPythonPath: p.cfg.extraPythonPath,
    cwd: PAYLOAD_ROOT,
    outDir,
    timeoutMs: Math.min(p.timeoutMs, p.cfg.timeoutSec * 1000),
    signal: p.exec?.signal,
  });
  const reportPath = path.join(outDir, `${p.reportStem}.json`);
  const mdPath = path.join(outDir, `${p.reportStem}.md`);
  const report = readJson(reportPath);
  /** @type {string[]} */
  const artifacts = [];
  if (isFile(reportPath)) artifacts.push(reportPath);
  if (isFile(mdPath)) artifacts.push(mdPath);
  return {
    text: formatResult({
      kind: p.kind,
      exitCode: res.exitCode,
      stdout: res.stdout,
      stderr: res.stderr,
      timedOut: res.timedOut,
      aborted: res.aborted,
      error: res.error,
      report,
      reportPath: isFile(reportPath) ? reportPath : undefined,
      mdPath: isFile(mdPath) ? mdPath : undefined,
      artifacts,
    }),
  };
}

/**
 * Shared executor for host runners (SolidWorks paths). Runners live in payload/sw-exam/host and write to SWCAE_OUT.
 * @param {{kind: string, cfg: SwCaeConfig, ctx: any, exec: any, args: any, sub: string, script: string,
 *          scriptArgs: (assembly: string, outDir: string) => string[], reportStem: string, timeoutMs: number,
 *          needAssembly: boolean, artifactsGlob?: (outDir: string) => string[]}} p
 */
async function runHostTool(p) {
  const cwd = await resolveWorkdir(p.ctx, p.exec, p.args);
  let assembly = '';
  if (p.needAssembly) assembly = resolveAssembly(cwd, p.cfg.assembly || process.env.SWCAE_ASSEMBLY || '', p.args?.assembly);
  const outDir = path.resolve(cwd, p.cfg.outputDir || 'sw-cae-out', p.sub);
  fs.mkdirSync(outDir, { recursive: true });
  const script = path.join(PAYLOAD_ROOT, 'host', p.script);
  const res = await runPython([script, ...p.scriptArgs(assembly, outDir)], {
    python: p.cfg.python,
    payloadRoot: PAYLOAD_ROOT,
    extraPythonPath: p.cfg.extraPythonPath,
    cwd: PAYLOAD_ROOT,
    outDir,
    assembly: assembly || undefined,
    timeoutMs: Math.min(p.timeoutMs, p.cfg.timeoutSec * 1000),
    signal: p.exec?.signal,
  });
  const reportPath = path.join(outDir, `${p.reportStem}.json`);
  const mdPath = path.join(outDir, `${p.reportStem}.md`);
  const report = readJson(reportPath);
  /** @type {string[]} */
  const artifacts = [];
  if (isFile(reportPath)) artifacts.push(reportPath);
  if (isFile(mdPath)) artifacts.push(mdPath);
  if (p.artifactsGlob) for (const a of p.artifactsGlob(outDir)) artifacts.push(a);
  return {
    text: formatResult({
      kind: p.kind,
      exitCode: res.exitCode,
      stdout: res.stdout,
      stderr: res.stderr,
      timedOut: res.timedOut,
      aborted: res.aborted,
      error: res.error,
      report,
      reportPath: isFile(reportPath) ? reportPath : undefined,
      mdPath: isFile(mdPath) ? mdPath : undefined,
      artifacts,
    }),
  };
}

/** @param {any} ctx @param {SwCaeConfig} cfg @param {any} tool */
function register(ctx, cfg, tool) {
  ctx.effect(() => ctx.tools.register(tool), `sw-cae: tool ${tool.name}`);
}

export const name = 'sw-cae';
export const inject = ['tools'];

/**
 * @param {any} ctx
 * @param {unknown} rawConfig
 */
export function apply(ctx, rawConfig) {
  const cfg = applyEnvOverrides(normalizeConfig(rawConfig), process.env);

  /** @type {any[]} */
  const tools = [];
  const desc = '工具（DeepSeek Harness 插件 dsh-sw-cae）';

  tools.push({
    name: 'sw_cae_doctor',
    description:
      '体检 SolidWorks CAE 插件环境（只读、约 1 秒）：Python 与 swcae 包、comtypes/pywin32、SolidWorks COM 注册。任何 sw_cae_* 工具报错或第一次用前先调用它。返回 pure_cae_ready（运动学/FEA/强度/网格干涉只需 Python）与 solidworks_ready（装配干涉/回放需要）。',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: textOnly,
    timeoutMs: 45_000,
    /** @param {any} _args @param {any} exec */
    async execute(_args, exec) {
      const cwd = await resolveWorkdir(ctx, exec, {});
      const script = path.join(PAYLOAD_ROOT, 'host', 'cae_doctor.py');
      let res = await runPython([script], {
        python: cfg.python,
        payloadRoot: PAYLOAD_ROOT,
        extraPythonPath: cfg.extraPythonPath,
        cwd: PAYLOAD_ROOT,
        outDir: path.resolve(cwd, cfg.outputDir || 'sw-cae-out', 'doctor'),
        timeoutMs: Math.min(30_000, cfg.timeoutSec * 1000),
        signal: exec?.signal,
      });
      if (res.error && !res.stdout && !res.stderr) {
        return { text: `${desc}\n[sw_cae_doctor] Python 不可用 — ${res.error}\n在插件配置设置 python 绝对路径或环境变量 SWCAE_PYTHON。` };
      }
      try {
        const parsed = JSON.parse((res.stdout || '').trim().split(/\r?\n/).pop() || '{}');
        return { text: formatDoctor(parsed) };
      } catch {
        return {
          text: `[sw_cae_doctor] 体检脚本没有返回 JSON（exit=${String(res.exitCode)}）。\nstdout: ${(res.stdout || '').slice(-800)}\nstderr: ${(res.stderr || '').slice(-800)}`,
        };
      }
    },
  });

  tools.push({
    name: 'sw_cae_kinematics',
    description:
      '螺纹加工台运动学（纯计算，不需要 SolidWorks）：蜗杆 z1=1 带蜗轮 z2=25（i=25，手轮 1 圈→主轴 14.4°）；对 10 档螺距 P=1…5 mm 给出轴向进给=P/25 mm 每手轮圈、行程上限、时间线。问“传动比/转角/进给/行程”时用它，不要手算。',
    parameters: {
      type: 'object',
      properties: {
        pitchMm: { type: 'number', description: '选中的螺距 mm，默认 2（范围 1…5 的档位）' },
        turns: { type: 'number', description: '手轮圈数，默认 1' },
        frames: { type: 'integer', description: '时间线采样帧数，默认 24' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 75_000,
    /** @param {any} args @param {any} exec */
    async execute(args, exec) {
      const a = args || {};
      return runPureTool({
        kind: 'kinematics', cfg, ctx, exec, args: a, sub: 'kinematics', reportStem: 'kinematics', timeoutMs: 60_000,
        pythonArgs: (out) => ['-m', 'swcae', 'kinematics', '--pitch', String(numberOr(a.pitchMm, 2)), '--turns', String(numberOr(a.turns, 1)), '--frames', String(intOr(a.frames, 24)), '--out', out],
      });
    },
  });

  tools.push({
    name: 'sw_cae_interference',
    description:
      '静态干涉检查。默认模式（不传 spec）：用 SolidWorks 对 assembly 指定的 .SLDASM（缺省用插件配置 assembly 或工作区唯一 .SLDASM）做只读干涉检测，按件号把螺纹画法/占位弹簧豁免，归并真实缺陷并给处数、体积、位置、修改建议；只打开副本，不保存。传 spec 则改用纯 Python 三角网格引擎（JSON 组件规格）做无 SolidWorks 的干涉计算。',
    parameters: {
      type: 'object',
      properties: {
        assembly: { type: 'string', description: 'SolidWorks 装配 .SLDASM 路径（绝对路径，或相对当前工作目录）；缺省用配置/自动发现' },
        spec: { type: 'string', description: '可选：纯网格模式的组件规格 JSON 路径；给了它就不用 SolidWorks' },
        workdir: { type: 'string', description: '可选：输出目录 sw-cae-out 所在的工作目录，默认当前会话工作目录' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 960_000,
    /** @param {any} args @param {any} exec */
    async execute(args, exec) {
      const a = args || {};
      if (typeof a.spec === 'string' && a.spec.trim()) {
        const cwd = await resolveWorkdir(ctx, exec, a);
        const spec = path.resolve(cwd, a.spec.trim());
        if (!isFile(spec)) throw new Error(`spec 文件不存在: ${spec}`);
        return runPureTool({
          kind: 'interference', cfg, ctx, exec, args: a, sub: 'interference', reportStem: 'interference', timeoutMs: 600_000,
          pythonArgs: (out) => ['-m', 'swcae', 'interference', '--spec', spec, '--out', out],
        });
      }
      return runHostTool({
        kind: 'interference', cfg, ctx, exec, args: a, sub: 'interference', script: 'run_cae_interference.py',
        reportStem: 'interference_report', timeoutMs: 900_000, needAssembly: true, scriptArgs: (asm) => [asm],
      });
    },
  });

  tools.push({
    name: 'sw_cae_motion',
    description:
      '运动学 + SolidWorks 位姿回放：手轮转 turns 圈（螺距 pitchMm），按 i=25 与螺旋副算出各帧位姿，在 SolidWorks 装配里逐帧设 Transform2、读回转角/位移并判碰。返回轴向进给、主轴转角、pairs/regions、相对首帧的新增碰撞对。只读副本不保存。不是动力学仿真；v1 装配无 mates，因此不用马达。',
    parameters: {
      type: 'object',
      properties: {
        assembly: { type: 'string', description: '.SLDASM 路径（绝对或相对当前工作目录）；缺省用配置/自动发现' },
        pitchMm: { type: 'number', description: '螺距 mm，默认 2（例：5 为长行程）' },
        turns: { type: 'number', description: '手轮圈数，默认 1（例：长行程 50）' },
        frames: { type: 'integer', description: '总帧数 ≥1，默认 8' },
        collideEvery: { type: 'integer', description: '每多少帧判一次碰撞，默认 4；设 1 每帧都判更慢' },
        workdir: { type: 'string', description: '可选：输出目录 sw-cae-out 所在的工作目录' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 1_560_000,
    /** @param {any} args @param {any} exec */
    async execute(args, exec) {
      const a = args || {};
      const pitch = numberOr(a.pitchMm, 2);
      const turns = numberOr(a.turns, 1);
      const frames = intOr(a.frames, 8);
      const every = Math.max(1, Math.min(frames, intOr(a.collideEvery, 4)));
      return runHostTool({
        kind: 'motion', cfg, ctx, exec, args: a, sub: 'motion', script: 'run_cae_motion.py',
        reportStem: 'motion_report', timeoutMs: 1_500_000, needAssembly: true,
        scriptArgs: (asm) => ['--asm', asm, '--pitch', String(pitch), '--turns', String(turns), '--frames', String(frames), '--collide-every', String(every)],
        artifactsGlob: (out) => fs.readdirSync(out).filter((n) => /^motion_\d+\.bmp$/.test(n)).map((n) => path.join(out, n)),
      });
    },
  });

  tools.push({
    name: 'sw_cae_fea',
    description:
      '一维有限元（纯 Python，不需要 SolidWorks）：螺纹加工台主轴 3（40Cr 空心变截面轴，两支承）在扭矩 N·m 与端部径向切削力 N 扫描下的挠度、扭转角、von Mises、安全系数，及小轴 29/蜗杆 27 扭转；与独立解析解对照。参数不传就用默认扫描。结果是一维梁/轴模型，不含应力集中/接触/实体网格。',
    parameters: {
      type: 'object',
      properties: {
        torquesNm: { type: 'array', items: { type: 'number' }, description: '主轴扭矩扫描（N·m），例 [20, 50]；缺省用内置扫描' },
        cuttingForcesN: { type: 'array', items: { type: 'number' }, description: '端部径向切削力扫描（N），例 [200, 500]；缺省用内置扫描' },
        mesh: { type: 'integer', description: '每段单元数（默认 4；网格加密可 8/16）' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 300_000,
    /** @param {any} args @param {any} exec */
    async execute(args, exec) {
      const a = args || {};
      return runPureTool({
        kind: 'fea', cfg, ctx, exec, args: a, sub: 'fea', reportStem: 'fea', timeoutMs: 240_000,
        pythonArgs: (out) => {
          const cmd = ['-m', 'swcae', 'fea', '--out', out];
          if (typeof a.mesh === 'number') cmd.push('--mesh', String(intOr(a.mesh, 4)));
          const torques = numberList(a.torquesNm);
          const forces = numberList(a.cuttingForcesN);
          if (torques.length) cmd.push('--torque', ...torques.map((x) => `${x} N·m`));
          if (forces.length) cmd.push('--cutting-force', ...forces.map((x) => `${x} N`));
          return cmd;
        },
      });
    },
  });

  tools.push({
    name: 'sw_cae_strength',
    description:
      '解析强度校核（纯 Python）：螺纹加工台蜗杆副（接触 σH / 齿根弯曲 σF / 效率/输出扭矩）、轴弯扭+扭转刚度、平键挤压/剪切、螺栓预紧、压簧、螺纹牙；按输入手轮扭矩 N·m / 手力 N / 切削力 N 扫描，返回 PASS/FAIL/NEED_MORE_DATA 与许用值。试卷未给载荷时默认是假设工况，FAIL 只表示该载荷下超许用。',
    parameters: {
      type: 'object',
      properties: {
        torquesNm: { type: 'array', items: { type: 'number' }, description: '手轮输入扭矩扫描（N·m），例 [1.175, 2, 5]；缺省用内置扫描' },
        handForceN: { type: 'number', description: '手轮圆周力 N，例 50；不给用默认' },
        cuttingForcesN: { type: 'array', items: { type: 'number' }, description: '切削力扫描 N；缺省用内置扫描' },
      },
      additionalProperties: false,
    },
    output: textOnly,
    timeoutMs: 120_000,
    /** @param {any} args @param {any} exec */
    async execute(args, exec) {
      const a = args || {};
      return runPureTool({
        kind: 'strength', cfg, ctx, exec, args: a, sub: 'strength', reportStem: 'strength', timeoutMs: 90_000,
        pythonArgs: (out) => {
          const cmd = ['-m', 'swcae', 'strength', '--out', out];
          const torques = numberList(a.torquesNm);
          const forces = numberList(a.cuttingForcesN);
          if (torques.length) cmd.push('--torque', ...torques.map((x) => `${x} N·m`));
          if (typeof a.handForceN === 'number' && Number.isFinite(a.handForceN)) cmd.push('--hand-force', `${a.handForceN} N`);
          if (forces.length) cmd.push('--cutting-force', ...forces.map((x) => `${x} N`));
          return cmd;
        },
      });
    },
  });

  for (const tool of tools) register(ctx, cfg, tool);
}
