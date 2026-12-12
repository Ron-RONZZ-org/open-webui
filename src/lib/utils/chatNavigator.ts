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

const DEFAULT_MAX_PREVIEW_LENGTH = 120;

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
