import assert from 'node:assert/strict';
import test from 'node:test';
import {
  digestFea, digestInterference, digestKinematics, digestMotion, digestStrength, formatDoctor, formatResult, parseCaeLines,
} from '../lib/protocol.js';

test('parseCaeLines reads the fixed protocol including | in detail', () => {
  const lines = parseCaeLines('noise\nCAE|INTERFERENCE|COUNT_REAL|ok|58\n  [array] x\nCAE|MOTION|frame 0|ok|axial=0|new=0\nbroken CAE|A|B\n');
  assert.equal(lines.length, 2);
  assert.deepEqual(lines[0], { area: 'INTERFERENCE', item: 'COUNT_REAL', status: 'ok', detail: '58' });
  assert.equal(lines[1].detail, 'axial=0|new=0');
});

test('digestInterference reports counts, defects and evidence', () => {
  const report = {
    status: 'ok', source: 'SOLIDWORKS 34.3.2', reported_count: 123, n_pairs: 114,
    counts: { real: 58, unknown: 0, expected: 25, placeholder: 40, contact: 0 },
    defects: [{ regions: 10, total_mm3: 3878.61, cause: { title: '缺螺钉过孔', where: '零件特征' } }],
  };
  const s = digestInterference(report);
  assert.match(s, /自报 123 处 \/ 114 对/);
  assert.match(s, /real=58 unknown=0 expected=25 placeholder=40 contact=0/);
  assert.match(s, /归并为 1 个缺陷/);
  assert.match(s, /缺螺钉过孔 — 10 处, 3878\.61 mm³, 改哪里: 零件特征/);
});

test('digestInterference shows findings for mesh mode (no named defects)', () => {
  const s = digestInterference({ status: 'ok', counts: { real: 1 }, defects: [{ regions: 1, total_mm3: 12.345, cause: { title: '' } }], findings: [{ components: ['A', 'B'], kind: 'real', volume_mm3: 12.345, reason: 'overlap' }] });
  assert.match(s, /真实\/异常干涉（取前 8；完整表见报告）：/);
  assert.match(s, /A × B \[real, 12\.35 mm³\] overlap/);
  assert.doesNotMatch(s, /未归因/);
});

test('digestKinematics returns the 14.4 degree and travel facts', () => {
  const s = digestKinematics({
    status: 'ok',
    pitch_table: [{ pitch_mm: 5, spindle_deg_per_input_rev: 14.4, axial_mm_per_input_rev: 0.2, input_rev_per_spindle_rev: 25, axial_mm_per_spindle_rev: 5 }],
    stroke_table: [{ one_side_mm: 7.5, total_mm: 15 }], timeline: { dt_s: 0.5, frames: [1, 2, 3] },
  });
  assert.match(s, /P=5 mm: 主轴 14\.4°, 轴向 0\.2 mm\/手轮圈/);
  assert.match(s, /主轴 1 圈 ← 手轮 25 圈, 轴向 5 mm/);
  assert.match(s, /单侧 7\.5 mm，双侧总行程 15 mm/);
  assert.match(s, /3 帧/);
});

test('digestMotion lists only judged frames, new collisions and angle errors', () => {
  const s = digestMotion({
    status: 'ok', title: '位姿回放（P=5）',
    replay: { frames: [
      { index: 0, axial_mm: 0, n_pairs: 114, n_regions: 123, new: [] },
      { index: 1, axial_mm: 1, n_pairs: null, n_regions: null, new: [] },
      { index: 8, axial_mm: 8, n_pairs: 114, n_regions: 132, new: [{ components: ['12-II-1', '3_主轴-1'], volume_mm3: 79.87, baseline_mm3: 201.6, regions: 2, baseline_regions: 1 }] },
    ] },
    angle_errors_deg: { '蜗杆27': 0, '蜗轮26': 1e-12, '主轴3': 0 },
  });
  assert.match(s, /回放 3 帧，判碰 2 帧/);
  assert.match(s, /frame 8: axial=8 mm, pairs=114, regions=132, new=1/);
  assert.doesNotMatch(s, /frame 1:/);
  assert.match(s, /新增碰撞对 \(1\): 12-II-1 × 3_主轴-1/);
  assert.match(s, /蜗杆27=0\.00e\+0/);
});

test('digestFea picks worst stress, min SF and max comparison error', () => {
  const s = digestFea({
    status: 'ok', title: '一维有限元',
    spindle: [
      { summary: { case: 'a', max_von_mises_mpa: 10, max_von_mises_at_mm: 155, max_deflection_mm: 0.01, safety_factor: 50 } },
      { summary: { case: 'b', max_von_mises_mpa: 42.61, max_von_mises_at_mm: 277, max_deflection_mm: 0.02834, safety_factor: 12.67 } },
    ],
    torsion: [{ shaft: '小轴29', summary: { case: 'T=10N·m', max_von_mises_mpa: 29.47 } }],
    comparison: [{ rel_error: -1e-3 }, { rel_error: 6.4e-10 }],
    simulation: { status: 'unavailable', detail: 'no license' },
  });
  assert.match(s, /最大 von Mises=42\.61 MPa @ 工况「b」, x=277 mm/);
  assert.match(s, /最小安全系数=12\.67/);
  assert.match(s, /与独立解析解对照：最大相对误差=1\.00e-3/);
  assert.match(s, /SOLIDWORKS Simulation: unavailable — no license/);
});

test('digestStrength lists counts and failure items with verdicts', () => {
  const s = digestStrength({
    status: 'ok', title: '强度校核', counts: { INFO: 12, PASS: 77, NEED_MORE_DATA: 5, FAIL: 1 },
    groups: [{ load: 'T1 = 2 N·m', checks: [
      { item: '蜗轮接触 σH', value: 466, unit: 'MPa', allowable: 440, verdict: 'FAIL' },
      { item: '键剪切', value: 30, unit: 'MPa', allowable: 60, verdict: 'PASS' },
      { item: '胶合', value: null, verdict: 'NEED_MORE_DATA' },
    ] }],
  });
  assert.match(s, /PASS=77 FAIL=1 NEED_MORE_DATA=5 ERROR=0 INFO=12/);
  assert.match(s, /\[FAIL\] T1 = 2 N·m → 蜗轮接触 σH: 466 MPa（许用 440）/);
  assert.match(s, /\[NEED_MORE_DATA\] T1 = 2 N·m → 胶合/);
  assert.match(s, /FAIL 只表示/);
});

test('formatDoctor renders readiness lines and hint', () => {
  const s = formatDoctor({ ok: true, pure_cae_ready: true, solidworks_ready: false, payload_root: 'P', hint: '安装 SW',
    checks: { python: { version: '3.14.4', executable: 'D:\\python.exe' }, swcae: { ok: true, version: 'x' }, comtypes: { ok: false, error: 'nf' }, win32com: { ok: true, version: 'installed' }, pythoncom: { ok: true }, host_scripts: { ok: true }, solidworks_registry: { ok: false, error: '未注册' } } });
  assert.match(s, /ok=true pure_cae_ready=true solidworks_ready=false/);
  assert.match(s, /Python: 3\.14\.4 @ D:\\python\.exe/);
  assert.match(s, /comtypes: 缺失 — nf/);
  assert.match(s, /solidworks_registry: 未注册/);
  assert.match(s, /提示: 安装 SW/);
});

test('formatResult: success includes digest+report, failure includes diagnostics and next step', () => {
  const good = formatResult({ kind: 'strength', exitCode: 0, report: { status: 'ok', counts: { PASS: 1 } }, reportPath: 'r.json', mdPath: 'r.md' });
  assert.match(good, /^\[strength\] exit=0（OK）/);
  assert.match(good, /报告: r\.json \| r\.md/);
  const bad = formatResult({ kind: 'interference', exitCode: 2, stdout: 'CAE|INTERFERENCE|solidworks|unavailable|x\n', stderr: 'boom\n', report: { status: 'unavailable' }, error: null });
  assert.match(bad, /exit=2（完成但有 unavailable\/部分失败）/);
  assert.match(bad, /诊断行:/);
  assert.match(bad, /CAE\|INTERFERENCE\|solidworks\|unavailable\|x/);
  assert.match(bad, /stderr（尾）:\nboom/);
  assert.match(bad, /下一步: 先调用 sw_cae_doctor/);
  const timeout = formatResult({ kind: 'motion', exitCode: null, timedOut: true, error: 'x' });
  assert.match(timeout, /超时/);
});
