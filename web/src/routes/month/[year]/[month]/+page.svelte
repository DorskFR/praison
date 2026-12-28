<script lang="ts">
	import {
		AutoGrid,
		Callout,
		Cluster,
		DataTable,
		EmptyState,
		Heading,
		IconButton,
		type KeyValueRow,
		Link,
		Spinner,
		Stack,
		Text
	} from '@dorsk/tsumikit';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, ApiError, type Day, type DayType, type Month } from '#lib/api.ts';
	import { dayLabel, duration, monthLabel, shiftMonth, signed } from '#lib/format.ts';
	import Passkeys from '#lib/Passkeys.svelte';
	import { account, loadAccount, owner, signIn } from '#lib/passkeys.svelte.ts';
	import PlanModal from '#lib/PlanModal.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import SettingsModal from '#lib/SettingsModal.svelte';
	import Stat from '#lib/Stat.svelte';

	const RELOAD_MS = 600_000;
	const TYPE: Record<DayType, string> = {
		working_day: '',
		weekend: m.type_weekend(),
		holiday: m.type_holiday(),
		paid_leave: m.type_paid_leave(),
		half_day_paid_leave: m.type_half_day_paid_leave(),
		unpaid_leave: m.type_unpaid_leave()
	};
	const COLUMNS = [
		{ key: 'date', label: m.col_date(), nowrap: true },
		{ key: 'type', label: m.col_type(), hideBelow: 'sm' as const },
		{ key: 'office', label: m.col_office() },
		{ key: 'wfh', label: m.col_wfh() },
		{ key: 'balance', label: m.col_balance() },
		{ key: 'note', label: m.col_note() }
	];

	const year = $derived(Number(page.params.year));
	const month = $derived(Number(page.params.month));

	let data = $state<Month | null>(null);
	let error = $state('');
	let refreshing = $state(false);
	let planning = $state<Day | null>(null);
	let settings = $state(false);

	const shown = $derived(data?.year === year && data?.month === month ? data : null);
	const go = (by: number) => `/month/${shiftMonth(year, month, by).join('/')}`;

	async function load(work: () => Promise<Month>) {
		const wanted = `${year}/${month}`;
		try {
			const answer = await work();
			if (`${year}/${month}` !== wanted) return;
			data = answer;
			error = '';
		} catch (cause) {
			if (cause instanceof ApiError && cause.status === 401) return void goto('/login');
			if (`${year}/${month}` === wanted) error = cause instanceof ApiError ? cause.message : String(cause);
		}
	}

	$effect(() => {
		const [y, mo] = [year, month];
		const read = () => load(() => api.month(y, mo));
		read();
		const timer = setInterval(read, RELOAD_MS);
		return () => clearInterval(timer);
	});

	async function refresh() {
		refreshing = true;
		await load(() => api.refresh(year, month));
		refreshing = false;
	}

	let passkeys = $state(false);
	loadAccount();

	async function showPasskeys() {
		if (!account.status?.signedIn) await signIn();
		passkeys = account.status?.signedIn ?? false;
	}

	async function logout() {
		if (account.status?.signedIn) await owner.signOut().catch(() => {});
		await api.logout().catch(() => {});
		await goto('/login');
	}

	const clocked = (minutes: number | null) => (minutes === null ? '–' : duration(minutes));
	const tone = (bad: boolean) => (bad ? 'danger' : 'ok');

	const stats = $derived.by((): { title: string; rows: KeyValueRow[] }[] => {
		if (!shown) return [];
		const s = shown.stats;
		const short = s.total_deficit_minutes > 0;
		return [
			{
				title: m.stat_office(),
				rows: [
					{ label: m.row_clocked(), value: clocked(s.office_clocked_minutes) },
					{
						label: m.row_planned(),
						value: duration(s.office_planned_minutes),
						tone: tone(s.office_planned_minutes < s.office_required_minutes)
					},
					{ label: m.row_required(), value: duration(s.office_required_minutes) }
				]
			},
			{
				title: m.stat_wfh(),
				rows: [
					{ label: m.row_clocked(), value: clocked(s.remote_clocked_minutes) },
					{
						label: m.row_planned(),
						value: duration(s.remote_planned_minutes),
						tone: tone(s.remote_planned_minutes > s.remote_quota_minutes)
					},
					{ label: m.row_quota(), value: duration(s.remote_quota_minutes) }
				]
			},
			{
				title: m.stat_balance(),
				rows: [
					{
						label: m.row_to_date(),
						value: duration(s.balance_minutes),
						tone: tone(s.balance_minutes < 0)
					},
					{ label: m.row_leave_at(), value: s.leave_at ?? '–' }
				]
			},
			{
				title: m.stat_end(),
				rows: [
					{
						label: short ? m.row_deficit() : m.row_surplus(),
						value: signed(-s.total_deficit_minutes),
						tone: tone(short)
					},
					{ label: m.row_required(), value: duration(s.total_required_minutes) }
				]
			},
			{
				title: m.stat_days(),
				rows: [
					{ label: m.row_working(), value: s.working_days },
					{ label: m.row_leave(), value: s.paid_leave_days }
				]
			},
			{
				title: m.stat_all(),
				rows: [
					{ label: m.row_clocked(), value: clocked(s.all_clocked_minutes) },
					{
						label: m.row_to_date(),
						value: duration(s.all_balance_minutes),
						tone: tone(s.all_balance_minutes < 0)
					},
					{
						label: m.row_end(),
						value: signed(-s.all_deficit_minutes),
						tone: tone(s.all_deficit_minutes > 0)
					}
				]
			}
		];
	});

	const rowClass = (day: Day) =>
		[
			day.day_type,
			day.date === shown?.today && 'today',
			shown && day.date > shown.today && 'future',
			!day.can_plan && 'fixed'
		]
			.filter(Boolean)
			.join(' ');
</script>

<Stack gap="var(--sp-4)">
	<Cluster justify="space-between">
		<Cluster gap="var(--sp-1)">
			<IconButton as="a" href={go(-1)} icon="chevron-left" label={m.nav_previous()} />
			<Heading level={1} size="lg">{monthLabel(year, month)}</Heading>
			<IconButton as="a" href={go(1)} icon="chevron-right" label={m.nav_next()} />
		</Cluster>
		<Cluster gap="var(--sp-1)">
			<IconButton
				icon="retry"
				spin={refreshing}
				label={shown?.fetched_at ? m.action_refresh_since({ time: shown.fetched_at }) : m.action_refresh()}
				onclick={refresh}
			/>
			{#if account.status?.ready}
				<IconButton icon="key-round" label={m.passkeys_title()} onclick={showPasskeys} />
			{/if}
			<IconButton icon="settings" label={m.action_settings()} onclick={() => (settings = true)} />
			<IconButton icon="log-out" label={m.action_logout()} onclick={logout} />
		</Cluster>
	</Cluster>

	{#if error && !shown}
		<EmptyState
			tone="danger"
			icon="alert-circle"
			title={m.error_load()}
			description={error}
			actionLabel={m.action_retry()}
			onAction={() => load(() => api.month(year, month))}
		/>
	{:else if !shown}
		<Spinner label={m.loading()} />
	{:else}
		{#if error}<Callout tone="danger">{error}</Callout>{/if}
		{#if shown.needs_reauth}
			<Callout tone="danger">{m.warn_reauth()} <Link href="/login">{m.action_reconnect()}</Link></Callout>
		{/if}
		{#if shown.fetch_error}
			<Callout tone="danger">{m.warn_fetch({ error: shown.fetch_error })}</Callout>
		{/if}
		{#each shown.warnings as warning (warning)}<Callout tone="warn">{warning}</Callout>{/each}

		<AutoGrid min="8rem" maxCols={3} gap="var(--sp-2)">
			{#each stats as stat (stat.title)}<Stat {...stat} />{/each}
		</AutoGrid>

		<div class="month">
			<DataTable
				columns={COLUMNS}
				rows={shown.days}
				rowKey={(day) => day.date}
				{rowClass}
				rowTone={(day) => (day.date === shown.today ? 'info' : undefined)}
				onrowclick={(day) => {
					if (day.can_plan) planning = day;
				}}
				cellSnippets={{ date, type, office, wfh, balance, note }}
			/>
		</div>
	{/if}
</Stack>

{#snippet date(day: Day)}
	{dayLabel(day.date)}{#if day.plan}<span class="planned" title={m.day_planned()}>&nbsp;✎</span>{/if}
{/snippet}
{#snippet type(day: Day)}{TYPE[day.day_type]}{/snippet}
{#snippet office(day: Day)}{day.office_minutes ? duration(day.office_minutes) : ''}{/snippet}
{#snippet wfh(day: Day)}{day.remote_minutes ? duration(day.remote_minutes) : ''}{/snippet}
{#snippet balance(day: Day)}
	<Text tone={tone(day.balance_minutes < 0)} size="sm">{duration(day.balance_minutes)}</Text>
{/snippet}
{#snippet note(day: Day)}<div class="note" title={day.note}>{day.note}</div>{/snippet}

{#if planning}
	<PlanModal
		day={planning}
		onclose={() => (planning = null)}
		onsaved={(answer) => {
			data = answer;
			planning = null;
		}}
	/>
{/if}
{#if settings}
	<SettingsModal
		onclose={() => (settings = false)}
		onsaved={() => {
			settings = false;
			load(() => api.month(year, month));
		}}
	/>
{/if}

<Passkeys bind:open={passkeys} />

<style>
	.month {
		font-variant-numeric: tabular-nums;
	}
	.month :global(tr.fixed) {
		cursor: default;
	}
	.month :global(tr:is(.weekend, .holiday)) {
		color: var(--text-muted);
	}
	.month :global(tr:is(.paid_leave, .half_day_paid_leave) td) {
		color: var(--accent);
	}
	.month :global(tr.unpaid_leave td) {
		color: var(--warn);
	}
	.month :global(tr.future) {
		font-style: italic;
	}
	.month :global(tr.today td) {
		background: color-mix(in srgb, var(--accent) 16%, transparent);
		font-weight: var(--fw-semibold);
	}
	.note {
		max-width: clamp(3.5rem, 15vw, 14rem);
		overflow: hidden;
		color: var(--text-muted);
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.planned {
		color: var(--warn);
	}
</style>
