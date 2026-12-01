import { describe, expect, it } from 'vitest';
import { normalizeCopiedMath } from './clipboard';

const gathered = (...rows: string[]) =>
	['$$', '\\begin{gathered}', rows.join(' \\\\\n'), '\\end{gathered}', '$$'].join('\n');

describe('normalizeCopiedMath', () => {
	it('leaves a single display block untouched', () => {
		const text = 'Before\n\n$$\na = b\n$$\n\nAfter';
		expect(normalizeCopiedMath(text)).toBe(text);
	});

	it('merges two display blocks separated by a blank line', () => {
		expect(normalizeCopiedMath('$$\na = b\n$$\n\n$$\n= c\n$$')).toBe(gathered('a = b', '= c'));
	});

	it('merges a run of three blocks into one gathered block', () => {
		expect(normalizeCopiedMath('$$a$$\n$$b$$\n$$c$$')).toBe(gathered('a', 'b', 'c'));
	});

	it('keeps each equation own line breaks', () => {
		expect(normalizeCopiedMath('$$\na\n= b\n$$\n\n$$c$$')).toBe(gathered('a\n= b', 'c'));
	});

	it('does not merge blocks separated by text', () => {
		const text = '$$\na\n$$\n\nand then\n\n$$\nb\n$$';
		expect(normalizeCopiedMath(text)).toBe(text);
	});

	it('does not touch inline math next to text', () => {
		const text = 'Value $a_0$ and $b_0$ here.';
		expect(normalizeCopiedMath(text)).toBe(text);
	});

	it('strips a trailing line break before joining', () => {
		expect(normalizeCopiedMath('$$\na = b \\\\\n$$\n\n$$= c$$')).toBe(gathered('a = b', '= c'));
	});

	it('is idempotent', () => {
		const once = normalizeCopiedMath('$$a$$\n\n$$b$$');
		expect(normalizeCopiedMath(once)).toBe(once);
	});

	it('leaves display blocks inside a code fence alone', () => {
		const text = '```markdown\n$$a$$\n\n$$b$$\n```';
		expect(normalizeCopiedMath(text)).toBe(text);
	});

	it('merges outside a fence but keeps fenced blocks intact', () => {
		const text = '$$a$$\n\n$$b$$\n\n```\n$$c$$\n\n$$d$$\n```';
		expect(normalizeCopiedMath(text)).toBe(
			`${gathered('a', 'b')}\n\n\`\`\`\n$$c$$\n\n$$d$$\n\`\`\``
		);
	});
});
