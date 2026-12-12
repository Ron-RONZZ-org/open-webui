<script lang="ts">
	import { getContext, onDestroy, tick } from 'svelte';
	import type { i18n as i18nType } from 'i18next';
	import type { Writable } from 'svelte/store';

	import { mobile } from '$lib/stores';
	import { getChatNavigatorItems, type ChatNavigatorItem } from '$lib/utils/chatNavigator';

	export let history: any = null;
	export let container: HTMLElement | null = null;
	export let onSelect: (id: string) => void = () => {};

	const i18n: Writable<i18nType> = getContext('i18n');

	let items: ChatNavigatorItem[] = [];
	let activeId: string | null = null;
	let scrollable = false;

	let observedContainer: HTMLElement | null = null;
	let resizeObserver: ResizeObserver | null = null;
	let scrollFrame = 0;

	const measure = () => {
		if (!container) {
			scrollable = false;
			activeId = null;
			return;
		}

		scrollable = container.scrollHeight > container.clientHeight + 24;
		updateActive();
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

	onDestroy(releaseContainer);

	$: items = history?.currentId
		? getChatNavigatorItems(history, history.currentId, { roles: ['user'] })
		: [];

	$: visible = !$mobile && items.length > 1 && scrollable;

	$: if (items.length > 0) {
		tick().then(measure);
	}

	$: watchContainer(container);
</script>

{#if visible}
	<nav
		class="pointer-events-none absolute right-2 top-1/2 z-20 -translate-y-1/2"
		aria-label={$i18n.t('Message navigation')}
	>
		<div
			class="group pointer-events-auto flex max-h-[min(60vh,420px)] w-[34px] flex-col overflow-x-hidden overflow-y-auto rounded-2xl border border-gray-100/70 bg-white/80 py-1 shadow-sm backdrop-blur-md transition-[width] duration-200 scrollbar-hidden hover:w-[240px] focus-within:w-[240px] dark:border-gray-800/60 dark:bg-gray-900/75"
		>
			{#each items as item (item.id)}
				{@const active = item.id === activeId}
				<button
					type="button"
					class="flex h-[30px] shrink-0 items-center justify-end gap-2 rounded-lg px-2 transition-colors hover:bg-gray-100/60 dark:hover:bg-gray-800/50"
					aria-label={item.text || $i18n.t('Jump to message')}
					aria-current={active ? 'location' : undefined}
					title={item.text}
					on:click={() => onSelect(item.id)}
				>
					<span
						class="min-w-0 flex-1 truncate text-left text-xs leading-5 opacity-0 transition-opacity duration-100 group-hover:opacity-100 group-focus-within:opacity-100 {active
							? 'font-medium text-gray-900 dark:text-white'
							: 'text-gray-500 dark:text-gray-400'}"
						dir="auto"
					>
						{item.text}
					</span>
					<span
						class="h-0.5 w-2 shrink-0 rounded-full transition-all {active
							? 'scale-x-150 bg-gray-900 dark:bg-white'
							: 'bg-gray-300 dark:bg-gray-600'}"
					></span>
				</button>
			{/each}
		</div>
	</nav>
{/if}
