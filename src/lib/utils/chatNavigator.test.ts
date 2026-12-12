import { describe, expect, it } from 'vitest';
import { getChatNavigatorItems, getMessagePreview, splitPreviewMath } from './chatNavigator';

const buildHistory = (messages: Array<Record<string, any>>, currentId: string) => ({
	currentId,
	messages: Object.fromEntries(messages.map((message) => [message.id, message]))
});

const conversation = () => [
	{ id: 'm1', role: 'user', content: 'Explain entropy', parentId: null },
	{ id: 'm2', role: 'assistant', content: 'Entropy is...', parentId: 'm1' },
	{ id: 'm3', role: 'user', content: 'What is U(S, V, N)?', parentId: 'm2' },
	{ id: 'm4', role: 'assistant', content: 'Internal energy...', parentId: 'm3' }
];

describe('getChatNavigatorItems', () => {
	it('lists user messages of the active branch in chronological order', () => {
		const items = getChatNavigatorItems(buildHistory(conversation(), 'm4'), 'm4');

		expect(items.map((item) => item.id)).toEqual(['m1', 'm3']);
		expect(items.map((item) => item.role)).toEqual(['user', 'user']);
		expect(items.map((item) => item.text)).toEqual(['Explain entropy', 'What is U(S, V, N)?']);
	});

	it('follows the branch the currentId belongs to', () => {
		const history = buildHistory(conversation(), 'm2');

		expect(getChatNavigatorItems(history, 'm2').map((item) => item.id)).toEqual(['m1']);
	});

	it('includes other roles when requested', () => {
		const items = getChatNavigatorItems(buildHistory(conversation(), 'm4'), 'm4', {
			roles: ['user', 'assistant']
		});

		expect(items.map((item) => item.id)).toEqual(['m1', 'm2', 'm3', 'm4']);
	});

	it('lists every message when the role filter is empty', () => {
		const items = getChatNavigatorItems(buildHistory(conversation(), 'm4'), 'm4', { roles: [] });

		expect(items).toHaveLength(4);
	});

	it('returns an empty list without a current message', () => {
		expect(getChatNavigatorItems(buildHistory(conversation(), 'm4'), null)).toEqual([]);
		expect(getChatNavigatorItems(null, 'm4')).toEqual([]);
	});

	it('stops on a circular parent chain', () => {
		const history = buildHistory(
			[
				{ id: 'a', role: 'user', content: 'a', parentId: 'b' },
				{ id: 'b', role: 'user', content: 'b', parentId: 'a' }
			],
			'a'
		);

		expect(getChatNavigatorItems(history, 'a').map((item) => item.id)).toEqual(['b', 'a']);
	});
});

describe('getMessagePreview', () => {
	it('collapses whitespace into a single line', () => {
		expect(getMessagePreview({ content: 'first\n\nsecond\tthird   fourth' })).toBe(
			'first second third fourth'
		);
	});

	it('prefers structured output text over the plain content', () => {
		expect(
			getMessagePreview({
				content: 'fallback',
				output: [{ type: 'message', content: [{ type: 'output_text', text: 'from output' }] }]
			})
		).toBe('from output');
	});

	it('reads text parts of an array content', () => {
		expect(getMessagePreview({ content: [{ text: 'part one' }, 'part two'] })).toBe(
			'part one part two'
		);
	});

	it('truncates to the requested length with an ellipsis', () => {
		const preview = getMessagePreview({ content: 'abcdefghij' }, 5);

		expect(preview).toBe('abcd…');
		expect(preview).toHaveLength(5);
	});

	it('returns an empty string for a message without text', () => {
		expect(getMessagePreview({ content: '' })).toBe('');
		expect(getMessagePreview({})).toBe('');
	});
});

describe('splitPreviewMath', () => {
	it('splits inline and display math from the text', () => {
		expect(splitPreviewMath('For $P=P(V,T)$ or $$x^2$$')).toEqual([
			{ type: 'text', value: 'For ' },
			{ type: 'math', value: 'P=P(V,T)', display: false },
			{ type: 'text', value: ' or ' },
			{ type: 'math', value: 'x^2', display: true }
		]);
	});

	it('supports \\(...\\) and \\[...\\] delimiters', () => {
		expect(splitPreviewMath('a \\(x\\) b \\[y\\] c')).toEqual([
			{ type: 'text', value: 'a ' },
			{ type: 'math', value: 'x', display: false },
			{ type: 'text', value: ' b ' },
			{ type: 'math', value: 'y', display: true },
			{ type: 'text', value: ' c' }
		]);
	});

	it('keeps currency amounts as text', () => {
		expect(splitPreviewMath('costs $5 and $10')).toEqual([
			{ type: 'text', value: 'costs $5 and $10' }
		]);
	});

	it('keeps escaped dollars as text', () => {
		expect(splitPreviewMath('a \\$x\\$ b')).toEqual([{ type: 'text', value: 'a \\$x\\$ b' }]);
	});

	it('returns a single text segment when there is no math', () => {
		expect(splitPreviewMath('plain words only')).toEqual([
			{ type: 'text', value: 'plain words only' }
		]);
		expect(splitPreviewMath('')).toEqual([]);
	});
});
