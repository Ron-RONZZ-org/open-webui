import { getOutputText } from '../components/chat/Messages/structuredOutput';

export type ChatNavigatorItem = {
	id: string;
	role: string;
	text: string;
};

export type ChatNavigatorOptions = {
	roles?: string[];
	maxPreviewLength?: number;
};

export type ChatNavigatorPreviewSegment =
	| { type: 'text'; value: string }
	| { type: 'math'; value: string; display: boolean };

const DEFAULT_MAX_PREVIEW_LENGTH = 120;

// Inline and display delimiters used by the Markdown/Katex extension. The
// single-dollar form refuses a leading/trailing space so prose like
// "$5 and $10" is not mistaken for math.
const PREVIEW_MATH_PATTERN =
	/\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$([^\s$](?:[^$\n]*?[^\s$])?)\$/g;

/**
 * Splits a preview string into plain-text and math segments so the navigator
 * can render the formulas with KaTeX instead of showing the raw delimiters.
 */
export const splitPreviewMath = (text: string): ChatNavigatorPreviewSegment[] => {
	if (!text) {
		return [];
	}

	const segments: ChatNavigatorPreviewSegment[] = [];
	let lastIndex = 0;

	for (const match of text.matchAll(PREVIEW_MATH_PATTERN)) {
		const index = match.index ?? 0;

		// A backslash-escaped dollar is literal text, not a delimiter.
		if (index > 0 && text[index - 1] === '\\') {
			continue;
		}

		if (index > lastIndex) {
			segments.push({ type: 'text', value: text.slice(lastIndex, index) });
		}

		const [raw, doubleDollar, displayBracket, inlineParen, singleDollar] = match;
		const value = (doubleDollar ?? displayBracket ?? inlineParen ?? singleDollar ?? '').trim();

		if (value) {
			segments.push({
				type: 'math',
				value,
				display: doubleDollar !== undefined || displayBracket !== undefined
			});
		} else {
			segments.push({ type: 'text', value: raw });
		}

		lastIndex = index + raw.length;
	}

	if (lastIndex < text.length) {
		segments.push({ type: 'text', value: text.slice(lastIndex) });
	}

	return segments;
};

const getContentText = (content: unknown): string => {
	if (typeof content === 'string') {
		return content;
	}

	if (Array.isArray(content)) {
		return content
			.map((part) => {
				if (typeof part === 'string') {
					return part;
				}
				return typeof part?.text === 'string' ? part.text : '';
			})
			.join(' ');
	}

	return '';
};

export const getMessagePreview = (
	message: any,
	maxPreviewLength = DEFAULT_MAX_PREVIEW_LENGTH
): string => {
	const rawText = getOutputText(message?.output) || getContentText(message?.content);
	const text = rawText.replace(/\s+/g, ' ').trim();

	if (text.length <= maxPreviewLength) {
		return text;
	}

	return `${text.slice(0, Math.max(maxPreviewLength - 1, 0))}…`;
};

/**
 * Walks the active branch (from `currentId` back to the root) and returns the
 * messages selected by `roles`, in chronological order.
 */
export const getChatNavigatorItems = (
	history: any,
	currentId: string | null | undefined,
	{ roles = ['user'], maxPreviewLength = DEFAULT_MAX_PREVIEW_LENGTH }: ChatNavigatorOptions = {}
): ChatNavigatorItem[] => {
	if (!history?.messages || !currentId) {
		return [];
	}

	const roleFilter = roles.length > 0 ? new Set(roles) : null;
	const items: ChatNavigatorItem[] = [];
	const visited = new Set<string>();

	let message = history.messages[currentId];

	while (message?.id) {
		if (visited.has(message.id)) {
			console.warn('Circular dependency detected in message history', message.id);
			break;
		}
		visited.add(message.id);

		if (!roleFilter || roleFilter.has(message.role)) {
			items.push({
				id: message.id,
				role: message.role,
				text: getMessagePreview(message, maxPreviewLength)
			});
		}

		message = message.parentId ? history.messages[message.parentId] : null;
	}

	return items.reverse();
};
