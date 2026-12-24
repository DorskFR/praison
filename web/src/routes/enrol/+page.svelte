<script lang="ts">
	import { passkeysSupported } from '@dorsk/kagi';
	import { OwnerError, takeLinkToken } from '@dorsk/kagi/owner';
	import { Button, Field, Input } from '@dorsk/tsumikit';
	import { onMount } from 'svelte';
	import { api } from '#lib/api.ts';
	import { m } from '#lib/paraglide/messages.js';
	import { owner, words } from '#lib/passkeys.svelte.ts';

	const token = takeLinkToken();

	let step = $state<'checking' | 'name' | 'try' | 'link' | 'dead'>('checking');
	let name = $state('');
	let busy = $state(false);
	let error = $state('');

	function failed(e: unknown) {
		const dead = step !== 'try' && e instanceof OwnerError && e.reason === 'refused';
		if (dead) step = 'dead';
		error = dead ? m.passkeys_enrol_dead() : words(e);
	}

	onMount(() => {
		if (!passkeysSupported() || !token) {
			step = 'dead';
			error = token ? m.passkeys_unsupported() : m.passkeys_enrol_empty();
			return;
		}
		owner.checkLink(token).then(() => {
			step = 'name';
		}, failed);
	});

	async function run(action: () => Promise<void>, done: () => void) {
		busy = true;
		error = '';
		try {
			await action();
			done();
		} catch (e) {
			failed(e);
		} finally {
			busy = false;
		}
	}

	function add(event: SubmitEvent) {
		event.preventDefault();
		run(
			() => owner.enrol(token, name),
			() => {
				step = 'try';
			},
		);
	}

	// The passkey opens the account that is signed in here, once both sign-ins are there.
	async function signIn() {
		let linked = false;
		let used: string | undefined;
		await run(
			async () => {
				await owner.signIn();
				used = (await owner.status())?.passkeys.find((passkey) => passkey.current)?.name;
				linked = (await api.session()).signed_in;
				if (linked) await api.passkeyLink();
			},
			() => {
				if (used !== name.trim()) error = m.passkeys_enrol_other();
				else if (linked) location.replace('/');
				else step = 'link';
			},
		);
	}
</script>

<!-- A second link in the same tab changes only the fragment, which loads nothing by itself. -->
<svelte:window onhashchange={() => location.reload()} />

<div class="enrol">
	{#if step === 'checking'}
		{#if error}<p class="error" role="alert">{error}</p>{:else}<p role="status">{m.passkeys_enrol_checking()}</p>{/if}
	{:else if step === 'name'}
		<p>{m.passkeys_enrol_intro()}</p>
		<form onsubmit={add}>
			<Field label={m.passkeys_name()} hint={m.passkeys_name_hint()} for="passkey-name" {error}>
				<Input id="passkey-name" bind:value={name} maxlength={64} required autocomplete="off" />
			</Field>
			<Button type="submit" tone="accent" loading={busy}>{m.passkeys_add()}</Button>
		</form>
	{:else if step === 'try'}
		<p role="status">{m.passkeys_enrol_done()}</p>
		<Button tone="accent" loading={busy} onclick={signIn}>{m.passkeys_sign_in()}</Button>
		{#if error}<p class="error" role="alert">{error}</p>{/if}
	{:else if step === 'link'}
		<p role="status">{m.passkeys_enrol_link()}</p>
		<a href="/login">{m.login_title()}</a>
	{:else}
		<p class="error" role="alert">{error}</p>
		<a href="/">{m.passkeys_enrol_open()}</a>
	{/if}
</div>

<style>
	.enrol {
		display: grid;
		gap: var(--sp-4);
		max-width: 22rem;
		margin: 0 auto;
		padding: var(--sp-10) var(--sp-3);
	}
	p {
		margin: 0;
	}
	form {
		display: grid;
		gap: var(--sp-3);
	}
	.error {
		color: var(--danger);
	}
	a {
		color: var(--link);
	}
</style>
