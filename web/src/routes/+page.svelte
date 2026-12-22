<script lang="ts">
	import { EmptyState, Spinner } from '@dorsk/tsumikit';
	import { goto } from '$app/navigation';
	import { api, ApiError } from '#lib/api.ts';
	import { m } from '#lib/paraglide/messages.js';

	let error = $state('');

	async function enter() {
		error = '';
		try {
			const session = await api.session();
			const [year, month] = session.today.split('-').map(Number);
			await goto(session.signed_in ? `/month/${year}/${month}` : '/login', { replaceState: true });
		} catch (cause) {
			error = cause instanceof ApiError ? cause.message : String(cause);
		}
	}
	enter();
</script>

{#if error}
	<EmptyState tone="danger" icon="alert-circle" title={m.error_load()} description={error} actionLabel={m.action_retry()} onAction={enter} />
{:else}
	<Spinner label={m.loading()} />
{/if}
