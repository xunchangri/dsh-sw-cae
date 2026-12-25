// @ts-check
/**
 * Minimal SKILL.md frontmatter parser (flat `key: value` pairs, optional single/double quotes).
 * Kept separate from lib/skill/index.js so it can be unit-tested without a DSH host.
 */

/**
 * @param {string} source
 * @returns {{fields: Record<string, string>, body: string}}
 */
export function parseSkillDocument(source) {
  const newline = source.startsWith('---\r\n') ? '\r\n' : '\n';
  const opening = `---${newline}`;
  if (!source.startsWith(opening)) return { fields: {}, body: source };
  const closing = `${newline}---${newline}`;
  const end = source.indexOf(closing, opening.length);
  if (end === -1) return { fields: {}, body: source };
  /** @type {Record<string, string>} */
  const fields = {};
  for (const line of source.slice(opening.length, end).split(newline)) {
    const match = /^([A-Za-z][\w-]*):\s*(.*)$/u.exec(line);
    if (!match) continue;
    const value = match[2].trim().replace(/^(['"])([\s\S]*)\1$/u, '$2');
    if (value) fields[match[1]] = value;
  }
  return { fields, body: source.slice(end + closing.length) };
}
