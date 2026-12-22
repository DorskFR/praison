<script lang="ts">
	import { AutoGrid, Button, Callout, Field, Input, Modal, Select, Stack, Text } from '@dorsk/tsumikit';
	import { api, ApiError, type Day, type Leave, type Month } from '#lib/api.ts';
	import { duration, longDay } from '#lib/format.ts';
	import { m } from '#lib/paraglide/messages.js';

	let { day, onsaved, onclose }: { day: Day; onsaved: (month: Month) => void; onclose: () => void } =
		$props();

	const hours = (minutes?: number) => (minutes ? duration(minutes) : '');
	// svelte-ignore state_referenced_locally
	const plan = day.plan;
	let office = $state(hours(plan?.office_minutes));
	let remote = $state(hours(plan?.remote_minutes));
	let leave = $state<Leave>(plan?.leave ?? 'none');
	let note = $state(plan?.note ?? '');
	let busy = $state(false);
	let error = $state('');

	const LEAVES = [
		{ value: 'none', label: m.plan_leave_none() },
		{ value: 'full', label: m.plan_leave_full() },
		{ value: 'half', label: m.plan_leave_half() },
		{ value: 'unpaid', label: m.plan_leave_unpaid() }
	];

	async function run(work: () => Promise<Month>) {
		busy = true;
		error = '';
		try {
			onsaved(await work());
		} catch (cause) {
			error = cause instanceof ApiError ? cause.message : String(cause);
		} finally {
			busy = false;
		}
	}

	const save = (event: SubmitEvent) => {
		event.preventDefault();
		run(() => api.savePlan(day.date, { office_minutes: office, remote_minutes: remote, leave, note }));
	};
</script>

<Modal title={longDay(day.date)} {onclose} {busy}>
	{#snippet body()}
		<form id="plan" onsubmit={save}>
			<Stack gap="var(--sp-3)">
				{#if error}<Callout tone="danger">{error}</Callout>{/if}
				<AutoGrid min="10rem">
					<Field label={m.plan_office()} for="plan-office">
						<Input id="plan-office" bind:value={office} placeholder={m.plan_office_example()} />
					</Field>
					<Field label={m.plan_wfh()} for="plan-wfh">
						<Input id="plan-wfh" bind:value={remote} placeholder={m.plan_wfh_example()} />
					</Field>
				</AutoGrid>
				<Field label={m.plan_leave()} for="plan-leave">
					<Select id="plan-leave" bind:value={leave} options={LEAVES} />
				</Field>
				<Field label={m.plan_note()} for="plan-note">
					<Input id="plan-note" bind:value={note} placeholder={m.plan_note_example()} maxlength={500} />
				</Field>
				<Text variant="caption" tone="muted">{m.plan_hint()}</Text>
			</Stack>
		</form>
	{/snippet}
	{#snippet footer()}
		<Button onclick={onclose}>{m.action_cancel()}</Button>
		{#if plan}
			<Button variant="danger" onclick={() => run(() => api.deletePlan(day.date))}>{m.action_delete()}</Button>
		{/if}
		<Button variant="primary" type="submit" form="plan">{m.action_save()}</Button>
	{/snippet}
</Modal>
