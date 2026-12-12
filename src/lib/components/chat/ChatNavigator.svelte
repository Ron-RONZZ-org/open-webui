<script lang="ts">
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import type { i18n as i18nType } from 'i18next';
	import type { Writable } from 'svelte/store';
	import type { renderToString as katexRenderToString } from 'katex';

	import { mobile } from '$lib/stores';
	import {
		getChatNavigatorItems,
		splitPreviewMath,
		type ChatNavigatorItem
	} from '$lib/utils/chatNavigator';

	export let history: any = null;
	export let container: HTMLElement | null = null;
	export let onSelect: (id: string) => void = () => {};

	const i18n: Writable<i18nType> = getContext('i18n');

	type RenderedItem = ChatNavigatorItem & { html: string; plain: string };

	let items: ChatNavigatorItem[] = [];
	let renderedItems: RenderedItem[] = [];
	let activeId: string | null = null;
	let scrollable = false;
	let railTop: number | null = null;
	let railRight = 8;

	let observedContainer: HTMLElement | null = null;
	let resizeObserver: ResizeObserver | null = null;
	let scrollFrame = 0;

	let renderMath: typeof katexRenderToString | null = null;
	let katexReady = false;

	const escapeHtml = (value: string) =>
		value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');

	const renderMathSafe = (tex: string) => {
		if (!renderMath) {
			return escapeHtml(tex);
		}

		try {
			return renderMath(tex, { displayMode: false, throwOnError: false });
		} catch (error) {
			console.warn('Failed to render a message navigator preview formula', error);
			return escapeHtml(tex);
		}
	};

	const updateActive = () => {
		if (!container || items.length === 0) {
			activeId = null;
			return;
		}

		const center = container.getBoundingClientRect().top + container.clientHeight / 2;
		let index = 0;

		for (let i = 0; i < items.length; i += 1) {
			const element = document.getElementById(`message-${items[i].id}`);
			if (!element) {
				continue;
			}

			if (element.getBoundingClientRect().top <= center) {
				index = i;
			} else {
				index = Math.max(i - 1, 0);
				break;
			}
		}

		activeId = items[index]?.id ?? null;
	};

	const updateRailPosition = () => {
		if (!container) {
			railTop = null;
			return;
		}

		const containerRect = container.getBoundingClientRect();
		railTop = containerRect.top + containerRect.height / 2;
		railRight = Math.max(window.innerWidth - containerRect.right + 8, 8);
	};

	const measure = () => {
		if (!container) {
			scrollable = false;
			activeId = null;
			railTop = null;
			return;
		}

		scrollable = container.scrollHeight > container.clientHeight + 24;
		updateActive();
		updateRailPosition();
	};

	const onScroll = () => {
		if (scrollFrame) {
			return;
		}

		scrollFrame = requestAnimationFrame(() => {
			scrollFrame = 0;
			measure();
		});
	};

	const reserveContainer = () => {
		if (!container) {
			return;
		}

		container.addEventListener('scroll', onScroll, { passive: true });
		resizeObserver = new ResizeObserver(measure);
		resizeObserver.observe(container);
		tick().then(measure);
	};

	const releaseContainer = () => {
		if (!observedContainer) {
			return;
		}

		observedContainer.removeEventListener('scroll', onScroll);
		resizeObserver?.disconnect();
		resizeObserver = null;

		if (scrollFrame) {
			cancelAnimationFrame(scrollFrame);
			scrollFrame = 0;
		}
	};

	const watchContainer = (nextContainer: HTMLElement | null) => {
		if (nextContainer === observedContainer) {
			return;
		}

		releaseContainer();
		observedContainer = nextContainer;
		reserveContainer();
	};

	onMount(async () => {
		try {
			const katex = await import('katex');
			await import('katex/dist/katex.min.css');
			renderMath = katex.renderToString;
			katexReady = true;
		} catch (error) {
			console.warn('Failed to load KaTeX for the message navigator', error);
		}
	});

	onDestroy(releaseContainer);

	$: items = history?.currentId
		? getChatNavigatorItems(history, history.currentId, { roles: ['user'] })
		: [];

	$: renderedItems = items.map((item) => {
		const segments = splitPreviewMath(item.text);
		const plain = segments.map((segment) => segment.value).join('');

		return {
			...item,
			plain,
			html: katexReady
				? segments
						.map((segment) =>
							segment.type === 'math'
								? renderMathSafe(segment.value)
								: escapeHtml(segment.value)
						)
						.join('')
				: escapeHtml(plain)
		};
	});

	$: visible = !$mobile && renderedItems.length > 1 && scrollable;

	$: if (renderedItems.length > 0) {
		tick().then(measure);
	}

	$: watchContainer(container);
</script>

{#if visible}
	<nav
		class="pointer-events-none fixed z-20 -translate-y-1/2"
		style={railTop !== null ? `top: ${railTop}px; right: ${railRight}px;` : 'top: 50%; right: 0.5rem;'}
		aria-label={$i18n.t('Message navigation')}
	>
		<div
			class="group pointer-events-auto flex max-h-[min(60vh,420px)] w-[34px] flex-col overflow-x-hidden overflow-y-auto rounded-2xl border border-gray-100/70 bg-white/80 py-1 shadow-sm backdrop-blur-md transition-[width] duration-200 scrollbar-hidden hover:w-[240px] focus-within:w-[240px] dark:border-gray-800/60 dark:bg-gray-900/75"
		>
			{#each renderedItems as item (item.id)}
				{@const active = item.id === activeId}
				<button
					type="button"
					class="relative flex h-[30px] w-full shrink-0 items-center rounded-lg transition-colors hover:bg-gray-100/60 dark:hover:bg-gray-800/50"
					aria-label={item.plain || $i18n.t('Jump to message')}
					aria-current={active ? 'location' : undefined}
					title={item.plain}
					on:click={() => onSelect(item.id)}
				>
					<span
						class="pointer-events-none absolute inset-y-0 left-2 right-6 flex items-center overflow-hidden opacity-0 transition-opacity duration-100 group-hover:opacity-100 group-focus-within:opacity-100"
					>
						<span
							class="chat-navigator-preview block w-full truncate text-left text-xs leading-5 {active
								? 'font-medium text-gray-900 dark:text-white'
								: 'text-gray-500 dark:text-gray-400'}"
							dir="auto"
						>
							{@html item.html}
						</span>
					</span>
					<span
						class="absolute right-[13px] h-0.5 w-2 shrink-0 rounded-full transition-all group-hover:right-2 group-focus-within:right-2 {active
							? 'scale-x-150 bg-gray-900 dark:bg-white'
							: 'bg-gray-300 dark:bg-gray-600'}"
					></span>
				</button>
			{/each}
		</div>
	</nav>
{/if}

<style>
	.chat-navigator-preview :global(.katex) {
		font-size: 0.9em;
	}

	.chat-navigator-preview :global(.katex-display) {
		display: inline-block;
		margin: 0;
	}
</style>
