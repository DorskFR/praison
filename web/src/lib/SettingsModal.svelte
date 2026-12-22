<script lang="ts">
	import { AutoGrid, Button, Callout, Field, Input, Modal, Spinner, Stack, Text } from '@dorsk/tsumikit';
	import { api, ApiError } from '#lib/api.ts';
	import { m } from '#lib/paraglide/messages.js';

	let { onsaved, onclose }: { onsaved: () => void; onclose: () => void } = $props();

	let account = $state('');
	let hours = $state<number | null>(null);
	let wfh = $state<number | null>(null);
	let ready = $state(false);
	let busy = $state(false);
	let error = $state('');

	const text = (cause: unknown) => (cause instanceof ApiError ? cause.message : String(cause));

	Promise.all([api.session(), api.settings()])
		.then(([session, settings]) => {
			account = `${session.praise_email} @ ${session.praise_url}`;
			hours = settings.hours_per_day;
			wfh = settings.wfh_hours_per_business_day;
			ready = true;
		})
		.catch((cause) => (error = text(cause)));

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (hours === null || wfh === null) return;
		busy = true;
		error = '';
		try {
			await api.saveSettings({ hours_per_day: hours, wfh_hours_per_business_day: wfh });
			onsaved();
		} catch (cause) {
			error = text(cause);
		} finally {
			busy = false;
		}
	}
</script>

<Modal title={m.action_settings()} {onclose} {busy}>
	{#snippet body()}
		<form id="settings" onsubmit={save}>
			<Stack gap="var(--sp-3)">
				{#if error}<Callout tone="danger">{error}</Callout>{/if}
				{#if ready}
					<Text tone="muted" size="sm">{account}</Text>
					<AutoGrid min="10rem">
						<Field label={m.settings_hours()} for="settings-hours">
							<Input id="settings-hours" type="number" min="1" max="24" step="1" bind:value={hours} required />
						</Field>
						<Field label={m.settings_wfh()} for="settings-wfh">
							<Input id="settings-wfh" type="number" min="0" max="24" step="0.5" bind:value={wfh} required />
						</Field>
					</AutoGrid>
				{:else if !error}
					<Spinner label={m.loading()} />
				{/if}
			</Stack>
		</form>
	{/snippet}
	{#snippet footer()}
		<Button onclick={onclose}>{m.action_cancel()}</Button>
		<Button variant="primary" type="submit" form="settings" disabled={!ready}>{m.action_save()}</Button>
	{/snippet}
</Modal>
