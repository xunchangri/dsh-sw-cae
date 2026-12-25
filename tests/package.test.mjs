import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { parseSkillDocument } from '../lib/skilldoc.js';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));

test('parseSkillDocument reads flat frontmatter and body', () => {
  const { fields, body } = parseSkillDocument('---\nname: sw-cae\ndescription: "a: b"\nwhenToUse: \'x\'\n---\n# body\n');
  assert.equal(fields.name, 'sw-cae');
  assert.equal(fields.description, 'a: b');
  assert.equal(fields.whenToUse, 'x');
  assert.match(body, /# body/);
  assert.deepEqual(parseSkillDocument('no frontmatter').fields, {});
});

test('bundled SKILL.md is valid, names all six tools, and is loaded by lib/skill/index.js', () => {
  const skill = fs.readFileSync(path.join(ROOT, 'skills', 'sw-cae', 'SKILL.md'), 'utf8');
  const { fields, body } = parseSkillDocument(skill);
  assert.equal(fields.name, 'sw-cae');
  assert.ok(fields.description.length > 20);
  for (const tool of ['sw_cae_doctor', 'sw_cae_kinematics', 'sw_cae_interference', 'sw_cae_motion', 'sw_cae_fea', 'sw_cae_strength']) {
    assert.match(body, new RegExp(tool));
    assert.match(fs.readFileSync(path.join(ROOT, 'index.js'), 'utf8'), new RegExp(`name: '${tool}'`));
  }
  for (const ref of ['EXAMPLES.md', 'FAILURES.md']) assert.ok(fs.existsSync(path.join(ROOT, 'skills', 'sw-cae', 'references', ref)));
  assert.ok(fs.statSync(path.join(ROOT, 'lib', 'skill', 'index.js')).size > 0);
});

test('manifest shape and package metadata', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
  assert.equal(pkg.name, 'dsh-sw-cae');
  assert.equal(pkg.dsh.bundle.patch, './cordis.patch.yml');
  assert.equal(pkg.exports['./skill'], './lib/skill/index.js');
  for (const f of ['index.js', 'cordis.patch.yml', 'locale/zh.json', 'locale/en.json', 'icon.svg', 'docs/DETAIL.md', 'payload-manifest.json']) {
    assert.ok(fs.existsSync(path.join(ROOT, f)), `missing ${f}`);
  }
  const patch = fs.readFileSync(path.join(ROOT, 'cordis.patch.yml'), 'utf8');
  assert.match(patch, /name: dsh-sw-cae/);
  assert.match(patch, /name: "dsh-sw-cae\/skill"/);
  for (const f of ['payload/sw-exam/swcae/__init__.py', 'payload/sw-exam/host/cae_doctor.py', 'payload/sw-exam/host/run_cae_interference.py']) {
    assert.ok(fs.existsSync(path.join(ROOT, f)), `missing ${f}`);
  }
  const icon = fs.readFileSync(path.join(ROOT, 'icon.svg'), 'utf8');
  assert.match(icon, /<svg[^>]+viewBox="0 0 36 36"/);
  assert.ok(Buffer.byteLength(icon) < 256 * 1024);
});

test('payload manifest hashes match every shipped file (drift guard)', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(ROOT, 'payload-manifest.json'), 'utf8'));
  assert.equal(manifest.schema, 'dsh-sw-cae.payload-manifest.v1');
  assert.equal(manifest.fileCount, manifest.files.length);
  assert.ok(manifest.fileCount >= 60);
  const payloadRoot = path.join(ROOT, 'payload', 'sw-exam');
  for (const entry of manifest.files) {
    const file = path.join(payloadRoot, ...entry.path.split('/'));
    assert.ok(fs.existsSync(file), `manifest file missing: ${entry.path}`);
    const hash = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
    assert.equal(hash, entry.sha256, `hash drift: ${entry.path} — run tools/sync-payload.ps1`);
    assert.equal(fs.statSync(file).size, entry.bytes);
  }
});
