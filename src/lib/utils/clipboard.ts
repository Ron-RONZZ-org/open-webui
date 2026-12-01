const KATEX_SELECTOR = '.katex';
const KATEX_HTML_SELECTOR = '.katex-html';
const KATEX_DISPLAY_SELECTOR = '.katex-display';
const TEX_ANNOTATION_SELECTOR = 'annotation[encoding="application/x-tex"]';
const EDITABLE_SELECTOR =
	'input, textarea, [contenteditable]:not([contenteditable="false"]), .cm-editor';

export interface SelectionCopyPayload {
	text: string;
	html: string;
}

function elementFor(node: Node | null): Element | null {
	if (!node) {
		return null;
	}
	return node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
}

function katexAncestor(node: Node | null): Element | null {
	return elementFor(node)?.closest(KATEX_SELECTOR) ?? null;
}

function katexSource(node: Element): string | null {
	const source = node.querySelector(TEX_ANNOTATION_SELECTOR)?.textContent;
	return source && source.trim().length > 0 ? source : null;
}

export interface SelectedMath {
	displayMode: boolean;
	source: string;
}

/**
 * The formulas the selection touches, in document order. The display mode must
 * be read from the live DOM: when a selection starts or ends inside a display
 * formula, `expandPartialMath` widens it to the formula and `cloneContents()`
 * omits the surrounding `.katex-display` wrapper, so the clone alone reports
 * every formula as inline.
 */
function collectSelectedMath(range: Range): SelectedMath[] {
	const scope = elementFor(range.commonAncestorContainer);
	if (!scope) {
		return [];
	}

	const ancestor = scope.closest(KATEX_SELECTOR);
	const candidates: Element[] = ancestor ? [ancestor] : [];
	candidates.push(...Array.from(scope.querySelectorAll(KATEX_SELECTOR)));

	return candidates
		.filter((node) => range.intersectsNode(node))
		.map((node) => ({
			displayMode: node.closest(KATEX_DISPLAY_SELECTOR) !== null,
			source: katexSource(node)
		}))
		.filter((entry): entry is SelectedMath => entry.source !== null);
}

/**
 * Replace each rendered KaTeX node in a cloned fragment with its TeX source so
 * the plain-text clipboard contains `$...$` / `$$...$$` instead of the two
 * rendered representations (MathML + HTML). `selected` carries the display mode
 * captured from the live nodes, paired with the clones in document order.
 */
export function replaceRenderedMathWithTex(root: ParentNode, selected: SelectedMath[] = []): void {
	const nodes = Array.from(root.querySelectorAll(KATEX_SELECTOR));
	const writeText = (node: Element, displayMode: boolean, source: string) => {
		node.replaceWith(document.createTextNode(displayMode ? `$$${source}$$` : `$${source}$`));
	};

	if (nodes.length === selected.length) {
		nodes.forEach((node, index) =>
			writeText(node, selected[index].displayMode, selected[index].source)
		);
		return;
	}

	// The clone and the selection disagree (an unexpected partial clone): fall
	// back to the clone's own ancestry rather than dropping the delimiters.
	nodes.forEach((node) => {
		const source = katexSource(node);
		if (source !== null) {
			writeText(node, node.closest(KATEX_DISPLAY_SELECTOR) !== null, source);
		}
	});
}

/**
 * Drop the visual KaTeX markup from the HTML clipboard, keeping the MathML.
 * Without it a rich-text target renders both the MathML and the HTML copy.
 */
export function removeRenderedMathHtml(root: ParentNode): void {
	root.querySelectorAll(KATEX_HTML_SELECTOR).forEach((node) => node.remove());
}

export function isEditableTarget(target: EventTarget | null): boolean {
	return target instanceof Element && target.closest(EDITABLE_SELECTOR) !== null;
}

export function isEditableSelection(selection: Selection): boolean {
	return elementFor(selection.anchorNode)?.closest(EDITABLE_SELECTOR) !== null;
}

/**
 * A selection that starts or ends inside a formula only clones part of the
 * KaTeX markup. Widen it to the formula root so the copied text keeps the
 * whole formula instead of a fragment.
 */
function expandPartialMath(range: Range): Range {
	const start = katexAncestor(range.startContainer);
	const end = katexAncestor(range.endContainer);
	if (!start && !end) {
		return range;
	}

	const expanded = range.cloneRange();
	if (start) {
		expanded.setStartBefore(start);
	}
	if (end) {
		expanded.setEndAfter(end);
	}
	return expanded;
}

function rangeHasMath(selection: Selection): boolean {
	if (selection.rangeCount === 0) {
		return false;
	}

	const range = selection.getRangeAt(0);
	if (katexAncestor(range.startContainer) || katexAncestor(range.endContainer)) {
		return true;
	}
	return range.cloneContents().querySelector(KATEX_SELECTOR) !== null;
}

function applyTableCopyStyles(root: ParentNode): void {
	root.querySelectorAll('table').forEach((table) => {
		table.style.borderCollapse = 'collapse';
		table.style.width = 'auto';
		table.style.tableLayout = 'auto';
	});

	root.querySelectorAll('th').forEach((th) => {
		th.style.whiteSpace = 'nowrap';
		th.style.padding = '4px 8px';
	});
}

/**
 * `innerText` needs layout, so the fragment is attached offscreen. Without it
 * (e.g. in a DOM test environment) fall back to `textContent`.
 */
function innerTextOf(node: HTMLElement): string {
	const host = document.createElement('div');
	host.setAttribute('aria-hidden', 'true');
	host.style.cssText = 'position:fixed;left:-10000px;top:0;white-space:pre-wrap;';
	host.appendChild(node);
	document.body.appendChild(host);

	try {
		return typeof host.innerText === 'string' ? host.innerText : (host.textContent ?? '');
	} finally {
		host.remove();
	}
}

function cleanPlainText(text: string): string {
	return text
		.replace(/\r\n/g, '\n')
		.replace(/^[ \t]+$/gm, '')
		.replace(/\n{3,}/g, '\n\n')
		.replace(/^\n+|\n+$/g, '');
}

const DISPLAY_BLOCK = /\$\$([\s\S]*?)\$\$/g;

/** One gathered block: each equation keeps its own line breaks and gets a `\\`. */
function gatheredBlock(contents: string[]): string {
	const rows = contents.map((content) =>
		content
			.replace(/\s+$/, '')
			.replace(/\\\\$/, '')
			.trim()
			.split('\n')
			.map((line) => line.trimEnd())
			.join('\n')
	);
	return `$$\n\\begin{gathered}\n${rows.join(' \\\\\n')}\n\\end{gathered}\n$$`;
}

/** Character ranges covered by ``` fences, so code samples are left alone. */
function fencedRanges(text: string): Array<[number, number]> {
	const ranges: Array<[number, number]> = [];
	let offset = 0;
	let fenceStart = -1;
	for (const line of text.split('\n')) {
		if (/^\s*```/.test(line)) {
			if (fenceStart < 0) {
				fenceStart = offset;
			} else {
				ranges.push([fenceStart, offset + line.length]);
				fenceStart = -1;
			}
		}
		offset += line.length + 1;
	}
	if (fenceStart >= 0) {
		ranges.push([fenceStart, text.length]);
	}
	return ranges;
}

/**
 * A reader never copies two display equations back to back: merge a run of
 * `$$...$$` blocks separated only by whitespace into one gathered block, keeping
 * each equation's own line breaks and joining them with `\\`. Code fences are
 * skipped.
 */
export function normalizeCopiedMath(text: string): string {
	const blocks: Array<{ start: number; end: number; content: string }> = [];
	for (const match of text.matchAll(DISPLAY_BLOCK)) {
		blocks.push({
			start: match.index ?? 0,
			end: (match.index ?? 0) + match[0].length,
			content: match[1]
		});
	}
	if (blocks.length < 2) {
		return text;
	}

	const fenced = fencedRanges(text);
	const isFenced = (position: number) =>
		fenced.some(([start, end]) => position >= start && position < end);

	let output = '';
	let cursor = 0;
	let index = 0;
	while (index < blocks.length) {
		const first = blocks[index];
		if (isFenced(first.start)) {
			output += text.slice(cursor, first.end);
			cursor = first.end;
			index += 1;
			continue;
		}

		const run = [first];
		let lastEnd = first.end;
		while (
			index + 1 < blocks.length &&
			!isFenced(blocks[index + 1].start) &&
			text.slice(lastEnd, blocks[index + 1].start).trim() === ''
		) {
			index += 1;
			run.push(blocks[index]);
			lastEnd = blocks[index].end;
		}

		if (run.length > 1) {
			output +=
				text.slice(cursor, first.start) + gatheredBlock(run.map((block) => block.content));
		} else {
			output += text.slice(cursor, lastEnd);
		}
		cursor = lastEnd;
		index += 1;
	}
	return output + text.slice(cursor);
}

export function buildSelectionCopyPayload(selection: Selection): SelectionCopyPayload | null {
	if (selection.isCollapsed || selection.rangeCount === 0) {
		return null;
	}

	const range = expandPartialMath(selection.getRangeAt(0));
	const selectedMath = collectSelectedMath(range);
	const source = document.createElement('div');
	source.appendChild(range.cloneContents());
	applyTableCopyStyles(source);

	const rich = source.cloneNode(true) as HTMLElement;
	removeRenderedMathHtml(rich);

	let text: string;
	if (selectedMath.length > 0) {
		replaceRenderedMathWithTex(source, selectedMath);
		text = innerTextOf(source);
	} else {
		// Preserve the pre-existing behaviour for selections without math.
		text = selection.toString();
	}

	return { text: normalizeCopiedMath(cleanPlainText(text)), html: rich.innerHTML };
}

/**
 * App-wide fallback for selections the per-message copy handler cannot see:
 * user messages, the merged view and selections that span several messages.
 * Selections without rendered math are left to the browser.
 */
export function installSelectionCopyHandler(): () => void {
	const onCopy = (event: ClipboardEvent) => {
		if (event.defaultPrevented || !event.clipboardData) {
			return;
		}
		if (isEditableTarget(event.target)) {
			return;
		}

		const selection = window.getSelection();
		if (!selection || selection.isCollapsed || selection.rangeCount === 0) {
			return;
		}
		if (isEditableSelection(selection) || !rangeHasMath(selection)) {
			return;
		}

		const payload = buildSelectionCopyPayload(selection);
		if (!payload) {
			return;
		}

		event.clipboardData.setData('text/html', payload.html);
		event.clipboardData.setData('text/plain', payload.text);
		event.preventDefault();
	};

	document.addEventListener('copy', onCopy);
	return () => document.removeEventListener('copy', onCopy);
}
