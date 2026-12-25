// @ts-check
/**
 * Pure presentation / protocol helpers: no I/O, no process, no clock. Given the runner's captured
 * output and an already-parsed report object, produce the compact text a model reads back.
 */

/**
 * @typedef {{area: string, item: string, status: string, detail: string}} CaeLine
 * @typedef {{kind: string, exitCode: number | null, stdout?: string, stderr?: string, timedOut?: boolean,
 *            aborted?: boolean, error?: string | null, artifacts?: string[], report?: unknown, reportPath?: string,
 *            mdPath?: string, note?: string}} FormatInput
 */

/**
 * Parse `CAE|AREA|ITEM|STATUS|detail` lines emitted by the host runners.
 * @param {string} stdout
 * @returns {CaeLine[]}
 */
export function parseCaeLines(stdout) {
  /** @type {CaeLine[]} */
  const out = [];
  for (const raw of String(stdout || '').split(/\r?\n/)) {
    const i = raw.indexOf('CAE|');
    if (i < 0) continue;
    const parts = raw.slice(i + 4).split('|');
    if (parts.length < 4) continue;
    out.push({ area: parts[0], item: parts[1], status: parts[2], detail: parts.slice(3).join('|') });
  }
  return out;
}

/**
 * @param {unknown} v
 * @returns {number | null}
 */
export function num(v) {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

/**
 * @param {unknown} v
 * @param {number} [digits]
 * @returns {string}
 */
export function fixed(v, digits = 2) {
  const n = num(v);
  if (n === null) return '—';
  if (n === 0) return '0';
  if (Math.abs(n) >= 1e6 || Math.abs(n) < 1e-3) return n.toExponential(2);
  return n.toFixed(digits).replace(/\.?0+$/, '');
}

/**
 * @param {unknown} obj
 * @param {string} key
 * @returns {Record<string, unknown>}
 */
function section(obj, key) {
  if (!obj || typeof obj !== 'object') return {};
  const v = /** @type {Record<string, unknown>} */ (obj)[key];
  return v && typeof v === 'object' && !Array.isArray(v) ? /** @type {Record<string, unknown>} */ (v) : {};
}

/**
 * @param {unknown} obj
 * @param {string} key
 * @returns {unknown[]}
 */
function list(obj, key) {
  if (!obj || typeof obj !== 'object') return [];
  const v = /** @type {Record<string, unknown>} */ (obj)[key];
  return Array.isArray(v) ? v : [];
}

/**
 * @param {unknown} obj
 * @param {string} key
 * @returns {string}
 */
function text(obj, key) {
  if (!obj || typeof obj !== 'object') return '';
  const v = /** @type {Record<string, unknown>} */ (obj)[key];
  return typeof v === 'string' ? v : '';
}

/**
 * @param {unknown} report
 * @returns {string}
 */
export function digestInterference(report) {
  if (!report || typeof report !== 'object') return '（报告 JSON 未生成）';
  const r = /** @type {Record<string, unknown>} */ (report);
  const counts = section(r, 'counts');
  const defects = list(r, 'defects');
  const findings = list(r, 'findings');
  const lines = [];
  lines.push(`状态: ${text(r, 'status') || '?'}；${text(r, 'source')}`);
  lines.push(
    `自报 ${String(r.reported_count ?? '—')} 处${r.n_pairs != null ? ` / ${String(r.n_pairs)} 对` : ''}；` +
      `real=${String(counts.real ?? '—')} unknown=${String(counts.unknown ?? '—')} expected=${String(counts.expected ?? '—')} ` +
      `placeholder=${String(counts.placeholder ?? '—')} contact=${String(counts.contact ?? '—')}`,
  );
  const namedDefects = defects.filter((d) => text(section(d, 'cause'), 'title'));
  if (namedDefects.length) {
    lines.push(`归并为 ${namedDefects.length} 个缺陷（按合计体积，取前 6）：`);
    namedDefects.slice(0, 6).forEach((d, i) => {
      const dd = /** @type {Record<string, unknown>} */ (d || {});
      const cause = section(dd, 'cause');
      lines.push(
        `  ${i + 1}. ${text(cause, 'title')} — ${String(dd.regions ?? '?')} 处, ` +
          `${fixed(dd.total_mm3)} mm³, 改哪里: ${text(cause, 'where') || '?'}`,
      );
    });
  } else if (findings.length) {
    lines.push('真实/异常干涉（取前 8；完整表见报告）：');
    findings.slice(0, 8).forEach((f) => {
      const ff = /** @type {Record<string, unknown>} */ (f || {});
      lines.push(`  - ${Array.isArray(ff.components) ? ff.components.join(' × ') : '?'} [${String(ff.kind ?? '?')}, ${fixed(ff.volume_mm3)} mm³] ${text(ff, 'reason')}`);
    });
  }
  return lines.join('\n');
}

/**
 * @param {unknown} report
 * @returns {string}
 */
export function digestKinematics(report) {
  if (!report || typeof report !== 'object') return '（报告 JSON 未生成）';
  const r = /** @type {Record<string, unknown>} */ (report);
  const pitch = list(r, 'pitch_table');
  const stroke = list(r, 'stroke_table');
  const lines = [`状态: ${text(r, 'status') || '?'}`, '螺距档位（手轮 1 圈 → 主轴角 / 轴向进给；主轴 1 圈 ← 手轮圈数 / 轴向）：'];
  for (const row of pitch) {
    const x = /** @type {Record<string, unknown>} */ (row || {});
    lines.push(
      `  P=${fixed(x.pitch_mm)} mm: 主轴 ${fixed(x.spindle_deg_per_input_rev)}°, 轴向 ${fixed(x.axial_mm_per_input_rev)} mm/手轮圈; ` +
        `主轴 1 圈 ← 手轮 ${fixed(x.input_rev_per_spindle_rev)} 圈, 轴向 ${fixed(x.axial_mm_per_spindle_rev)} mm`,
    );
  }
  const st = stroke.map((s) => /** @type {Record<string, unknown>} */ (s || {}));
  if (st.length) {
    const first = st[0];
    lines.push(`行程上限（从对中位置）：单侧 ${fixed(first.one_side_mm)} mm，双侧总行程 ${fixed(first.total_mm)} mm（与螺距无关）`);
  }
  const tl = section(r, 'timeline');
  if (Array.isArray(tl.frames)) lines.push(`时间线：${tl.frames.length} 帧，dt=${fixed(tl.dt_s, 4)} s`);
  return lines.join('\n');
}

/**
 * @param {unknown} report
 * @returns {string}
 */
export function digestMotion(report) {
  if (!report || typeof report !== 'object') return '（报告 JSON 未生成）';
  const r = /** @type {Record<string, unknown>} */ (report);
  const replay = section(r, 'replay');
  const frames = Array.isArray(replay.frames) ? replay.frames : [];
  const lines = [`状态: ${text(r, 'status') || '?'}；${text(r, 'title')}`];
  const judged = frames.filter((f) => /** @type {Record<string, unknown>} */ (f || {}).n_pairs != null);
  lines.push(`回放 ${frames.length} 帧，判碰 ${judged.length} 帧；位姿由 swcae 运动学算出，SOLIDWORKS 只摆位和判碰（不是动力学仿真）。`);
  for (const f of frames) {
    const x = /** @type {Record<string, unknown>} */ (f || {});
    if (x.n_pairs == null) continue;
    const nw = Array.isArray(x.new) ? x.new.length : 0;
    lines.push(
      `  frame ${String(x.index ?? '?')}: axial=${fixed(x.axial_mm, 4)} mm, pairs=${String(x.n_pairs)}, regions=${String(x.n_regions ?? '—')}, new=${nw}`,
    );
  }
  const errs = section(r, 'angle_errors_deg');
  const errKeys = Object.keys(errs);
  if (errKeys.length) lines.push('转角读回误差(°): ' + errKeys.map((k) => `${k}=${typeof errs[k] === 'number' ? (errs[k]).toExponential(2) : '—'}`).join(', '));
  /** @type {Set<string>} */
  const newPairs = new Set();
  for (const f of frames) {
    const nw = /** @type {Record<string, unknown>} */ (f || {}).new;
    if (!Array.isArray(nw)) continue;
    for (const p of nw) {
      const pp = /** @type {Record<string, unknown>} */ (p && typeof p === 'object' ? p : {});
      if (Array.isArray(pp.components)) newPairs.add(pp.components.join(' × '));
      else if (Array.isArray(p)) newPairs.add(p.join(' × '));
      else newPairs.add(String(p));
    }
  }
  lines.push(newPairs.size ? `新增碰撞对 (${newPairs.size}): ${[...newPairs].join('; ')}` : '相对首帧新增碰撞对: 0');
  return lines.join('\n');
}

/**
 * @param {unknown} report
 * @returns {string}
 */
export function digestFea(report) {
  if (!report || typeof report !== 'object') return '（报告 JSON 未生成）';
  const r = /** @type {Record<string, unknown>} */ (report);
  const lines = [`状态: ${text(r, 'status') || '?'}；${text(r, 'title')}`];
  const spindleRows = list(r, 'spindle').map((x) => section(x, 'summary'));
  if (spindleRows.length) {
    /** @type {{s: Record<string, unknown>, max: number}} */
    let worst = { s: {}, max: -Infinity };
    /** @type {{s: Record<string, unknown>, max: number}} */
    let minSf = { s: {}, max: Infinity };
    for (const s of spindleRows) {
      const vm = num(s.max_von_mises_mpa) ?? -Infinity;
      if (vm > worst.max) worst = { s, max: vm };
      const sf = num(s.safety_factor);
      if (sf !== null && sf < minSf.max) minSf = { s, max: sf };
    }
    lines.push(
      `主轴3 弯扭（${spindleRows.length} 工况）: 最大 von Mises=${fixed(worst.max)} MPa @ 工况「${text(worst.s, 'case')}」, x=${fixed(worst.s.max_von_mises_at_mm)} mm；` +
        `最大挠度=${fixed(worst.s.max_deflection_mm, 4)} mm；最小安全系数=${fixed(minSf.max)}`,
    );
  }
  const torsionRows = list(r, 'torsion').map((x) => ({ name: text(x, 'shaft'), s: section(x, 'summary') }));
  if (torsionRows.length) {
    lines.push(`扭转件（${torsionRows.length} 工况）：取最不利 von Mises：`);
    let worstT = { name: '', s: /** @type {Record<string, unknown>} */ ({}), max: -Infinity };
    for (const row of torsionRows) {
      const vm = num(row.s.max_von_mises_mpa) ?? -Infinity;
      if (vm > worstT.max) worstT = { name: row.name, s: row.s, max: vm };
    }
    lines.push(`  最大 τ/von Mises=${fixed(worstT.max)} MPa；${worstT.name} @「${text(worstT.s, 'case')}」`);
  }
  const comparison = list(r, 'comparison');
  if (comparison.length) {
    let maxErr = -Infinity;
    for (const c of comparison) {
      const e = num(section(c, 'rel_error').value ?? /** @type {Record<string, unknown>} */ (c || {}).rel_error);
      if (e !== null && Math.abs(e) > maxErr) maxErr = Math.abs(e);
    }
    if (Number.isFinite(maxErr)) lines.push(`与独立解析解对照：最大相对误差=${maxErr.toExponential(2)}（只反映求解器，不代表模型假设的准确度）`);
  }
  const sim = section(r, 'simulation');
  if (text(sim, 'status')) lines.push(`SOLIDWORKS Simulation: ${text(sim, 'status')} — ${text(sim, 'detail')}`);
  lines.push('载荷若未由用户给出即为假设扫描值；一维梁/轴模型无应力集中、无接触、无实体网格。');
  return lines.join('\n');
}

/**
 * @param {unknown} report
 * @returns {string}
 */
export function digestStrength(report) {
  if (!report || typeof report !== 'object') return '（报告 JSON 未生成）';
  const r = /** @type {Record<string, unknown>} */ (report);
  const counts = section(r, 'counts');
  const lines = [`状态: ${text(r, 'status') || '?'}；${text(r, 'title')}`];
  lines.push(
    `计数: PASS=${String(counts.PASS ?? 0)} FAIL=${String(counts.FAIL ?? 0)} NEED_MORE_DATA=${String(counts.NEED_MORE_DATA ?? 0)} ` +
      `ERROR=${String(counts.ERROR ?? 0)} INFO=${String(counts.INFO ?? 0)}`,
  );
  /** @type {string[]} */
  const issues = [];
  const groups = list(r, 'groups');
  for (const g of groups) {
    const gg = /** @type {Record<string, unknown>} */ (g || {});
    const load = text(gg, 'load') || '?';
    for (const c of list(gg, 'checks')) {
      const cc = /** @type {Record<string, unknown>} */ (c || {});
      const v = text(cc, 'verdict');
      if (v === 'FAIL' || v === 'NEED_MORE_DATA' || v === 'ERROR') {
        issues.push(`  [${v}] ${load} → ${text(cc, 'item')}: ${fixed(cc.value, 3)} ${text(cc, 'unit')}${cc.allowable != null ? `（许用 ${fixed(cc.allowable, 3)}）` : ''}`);
      }
    }
  }
  if (issues.length) {
    lines.push(`超许用/缺数据项（${issues.length}，取前 10）：`);
    lines.push(...issues.slice(0, 10));
    if (issues.length > 10) lines.push(`  …另 ${issues.length - 10} 项见报告`);
  } else lines.push('没有 FAIL / NEED_MORE_DATA 项。');
  if (counts.FAIL) lines.push('注意：FAIL 只表示“在该假设载荷下超许用”，试卷/用户未给载荷时不能据判决设计不合格。');
  return lines.join('\n');
}

/**
 * Format the final tool text.
 * @param {FormatInput} x
 * @returns {string}
 */
export function formatResult(x) {
  const head = `[${x.kind}] exit=${x.exitCode === null ? 'null' : String(x.exitCode)}`;
  /** @type {Record<string, (r: unknown) => string>} */
  const digest = {
    interference: digestInterference,
    kinematics: digestKinematics,
    motion: digestMotion,
    fea: digestFea,
    strength: digestStrength,
  };
  const body = digest[x.kind] ? digest[x.kind](x.report) : '（无摘要器）';
  const out = [`${head}（${x.exitCode === 0 ? 'OK' : x.exitCode === 2 ? '完成但有 unavailable/部分失败' : '失败'}）`, body];
  if (x.note) out.push(x.note);
  if (x.reportPath) out.push(`报告: ${x.reportPath}${x.mdPath ? ` | ${x.mdPath}` : ''}`);
  if (x.artifacts && x.artifacts.length) out.push(`产物: ${x.artifacts.join(' | ')}`);
  // Failure diagnostics: CAE error lines first, then stderr tail. Exit 2 is "ran but something unavailable" and still needs them.
  const failed = x.exitCode !== 0;
  if (failed) {
    const lines = parseCaeLines(x.stdout || '').filter((l) => l.status !== 'ok' && l.status !== 'done');
    if (lines.length) {
      out.push('诊断行:');
      for (const l of lines.slice(0, 8)) out.push(`  CAE|${l.area}|${l.item}|${l.status}|${l.detail}`);
    }
    if (x.error) out.push(`错误: ${x.error}`);
    if (x.timedOut) out.push('错误: 超时（子进程被终止）。大装配可调大插件 timeoutSec，或换更小的 frames/collideEvery。');
    if (x.aborted) out.push('错误: 已取消。');
    const errTail = String(x.stderr || '').trim().split(/\r?\n/).slice(-8).join('\n');
    if (errTail) out.push(`stderr（尾）:\n${errTail}`);
    out.push('下一步: 先调用 sw_cae_doctor 看环境；检查传入的装配路径/参数；若 Python 或 SOLIDWORKS 不可用，纯计算工具仍可用。');
  }
  return out.join('\n');
}

/**
 * Render doctor JSON (from cae_doctor.py) as compact text.
 * @param {unknown} report
 * @returns {string}
 */
export function formatDoctor(report) {
  if (!report || typeof report !== 'object') return '环境体检未返回 JSON。';
  const r = /** @type {Record<string, unknown>} */ (report);
  const checks = section(r, 'checks');
  const lines = [];
  lines.push(`[sw_cae_doctor] ok=${String(r.ok)} pure_cae_ready=${String(r.pure_cae_ready)} solidworks_ready=${String(r.solidworks_ready)}`);
  const py = section(checks, 'python');
  lines.push(`Python: ${text(py, 'version') || '?'} @ ${text(py, 'executable') || '?'}`);
  for (const k of ['swcae', 'comtypes', 'win32com', 'pythoncom']) {
    const c = section(checks, k);
    lines.push(`  ${k}: ${c.ok === true ? `ok (${text(c, 'version') || 'installed'})` : `缺失 — ${text(c, 'error')}`}`);
  }
  const hs = section(checks, 'host_scripts');
  lines.push(`  host_scripts: ${hs.ok === true ? 'ok' : '缺失 ' + (Array.isArray(hs.missing) ? hs.missing.join(', ') : '')}`);
  const sw = section(checks, 'solidworks_registry');
  lines.push(`  solidworks_registry: ${sw.ok === true ? `ok (${text(sw, 'server')})` : text(sw, 'error')}`);
  if (typeof r.hint === 'string' && r.hint) lines.push(`提示: ${r.hint}`);
  if (typeof r.payload_root === 'string') lines.push(`payload_root: ${r.payload_root}`);
  return lines.join('\n');
}
