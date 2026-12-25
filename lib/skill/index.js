// @ts-check
/**
 * Bundled skill `sw-cae`, registered as its own Cordis row (`dsh-sw-cae/skill`).
 * The skill body lives in ../../skills/sw-cae/SKILL.md and is re-read on every discovery, so editing it takes
 * effect on the next turn without reinstalling. This is procedural guidance only — the deterministic work is in
 * the sw_cae_* tools and the Python payload.
 */
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { parseSkillDocument } from '../skilldoc.js';

const SKILL_NAME = 'sw-cae';
const PROVIDER_NAME = 'sw-cae-bundled-skill';
const SKILL_URL = new URL('../../skills/sw-cae/SKILL.md', import.meta.url);
const RESOURCE_BASE = { kind: 'directory', path: fileURLToPath(new URL('../../skills/sw-cae/', import.meta.url)) };
const RANK = 600;
const INVOCATION = { modelInvocable: true, userInvocable: true };
const FALLBACK_DESCRIPTION =
  'SolidWorks CAE on this host: call sw_cae_doctor first, then the sw_cae_* tools for interference, motion replay, 1D FEA and strength checks. Use instead of hand calculations.';

/**
 * @param {AbortSignal | undefined} signal
 */
async function load(signal) {
  const { fields, body } = parseSkillDocument(await readFile(SKILL_URL, { encoding: 'utf8', ...(signal ? { signal } : {}) }));
  return {
    candidate: {
      name: SKILL_NAME,
      description: fields.description ?? FALLBACK_DESCRIPTION,
      ...(fields.whenToUse ? { whenToUse: fields.whenToUse } : {}),
      invocation: INVOCATION,
      provider: PROVIDER_NAME,
      source: 'bundled',
      resourceBase: RESOURCE_BASE,
      rank: RANK,
      locator: SKILL_URL,
      path: fileURLToPath(SKILL_URL),
      metadata: fields,
    },
    content: body,
  };
}

const provider = {
  name: PROVIDER_NAME,
  /** @param {{signal?: AbortSignal}} [options] */
  async list(options = {}) {
    const { candidate } = await load(options.signal);
    return [candidate];
  },
  /** @param {{name: string}} selected @param {{signal?: AbortSignal}} [options] */
  async get(selected, options = {}) {
    if (selected.name !== SKILL_NAME) return undefined;
    const { candidate, content } = await load(options.signal);
    return { ...candidate, content };
  },
};

const PROMPT_SECTION = [
  'SolidWorks CAE tools (`sw_cae_doctor`, `sw_cae_kinematics`, `sw_cae_interference`, `sw_cae_motion`, `sw_cae_fea`, `sw_cae_strength`) are installed by the dsh-sw-cae plugin.',
  'For any interference / motion / FEA / strength / thread-machine kinematics request, load the `sw-cae` skill and call those tools instead of hand-computing or writing new scripts.',
].join(' ');

export const name = 'sw-cae-skill';
export const inject = /** @type {string[]} */ ([]);

/** @param {any} ctx */
export function apply(ctx) {
  ctx.inject(['skills'], (/** @type {any} */ skillCtx) => {
    skillCtx.skills.registerProvider(() => provider);
  });
  ctx.inject(['systemPrompt'], (/** @type {any} */ promptCtx) => {
    promptCtx.systemPrompt.section({ name: 'sw-cae', order: 155, text: PROMPT_SECTION });
  });
}
