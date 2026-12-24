<script lang="ts">
	import { Button, Callout, Card, CopyButton, Field, Heading, Input, Link, Spinner, Stack, Text } from '@dorsk/tsumikit';
	import { goto } from '$app/navigation';
	import { api, ApiError, type LoginStarted } from '#lib/api.ts';
	import { owner, words } from '#lib/passkeys.svelte.ts';
	import { m } from '#lib/paraglide/messages.js';

	let ready = $state(false);
	let entering = $state(false);
	let url = $state('');
	let again = $state(false);
	let error = $state('');
	let starting = $state(false);
	let started = $state<LoginStarted | null>(null);

	const text = (cause: unknown) => (cause instanceof ApiError ? cause.message : String(cause));

	api
		.session()
		.then((session) => {
			if (session.signed_in && !session.needs_reauth) return goto('/', { replaceState: true });
			again = session.signed_in;
			url ||= session.praise_url ?? '';
		})
		.catch((cause) => (error = text(cause)));

	owner.status().then((status) => (ready = status?.ready ?? false));

	async function withPasskey() {
		entering = true;
		error = '';
		try {
			await owner.signIn();
			await api.passkeySession();
			await goto('/', { replaceState: true });
		} catch (cause) {
			if (cause instanceof ApiError) error = cause.status === 409 ? m.passkeys_unlinked() : cause.message;
			else error = words(cause);
		} finally {
			entering = false;
		}
	}

	/** Someone who signed in with a passkey that opens no account yet is asked about it. */
	async function next(): Promise<string> {
		const soon = new Promise<null>((resolve) => setTimeout(resolve, 3000, null));
		const status = await Promise.race([owner.status(), soon]);
		return status?.signedIn && !(await api.session()).passkeys_linked ? '/enrol' : '/';
	}

	async function start(event: SubmitEvent) {
		event.preventDefault();
		starting = true;
		error = '';
		try {
			started = await api.login(url);
		} catch (cause) {
			error = text(cause);
		} finally {
			starting = false;
		}
	}

	$effect(() => {
		if (!started) return;
		let stopped = false;
		let timer: ReturnType<typeof setTimeout>;
		const every = started.interval_seconds * 1000;
		const poll = async () => {
			try {
				const { state } = await api.pollLogin();
				if (stopped) return;
				if (state === 'done') return void goto(await next().catch(() => '/'), { replaceState: true });
			} catch (cause) {
				if (stopped) return;
				// No answer at all may be a passing outage: keep asking.
				if (!(cause instanceof ApiError) || cause.status !== 0) {
					error = text(cause);
					started = null;
					return;
				}
			}
			timer = setTimeout(poll, every);
		};
		timer = setTimeout(poll, every);
		return () => {
			stopped = true;
			clearTimeout(timer);
		};
	});
</script>

<div class="narrow">
	<Card>
		<Stack gap="var(--sp-4)">
			<Heading level={1} size="lg">{m.login_title()}</Heading>
			{#if started}
				<Text tone="muted">{m.login_wait_intro()}</Text>
				<Text>
					{m.login_step_open()}
					<Link href={started.verification_url} target="_blank" rel="noopener">{started.verification_url}</Link>
				</Text>
				<Text>{m.login_step_code()}</Text>
				<div class="code">
					<Text mono size="xl" weight="semibold">{started.user_code}</Text>
					<CopyButton text={started.user_code} />
				</div>
				<div class="waiting">
					<Spinner label="" />
					<Text tone="muted" size="sm">{m.login_waiting()}</Text>
				</div>
			{:else}
				<Text tone="muted">{again ? m.login_again() : m.login_intro()}</Text>
				{#if error}<Callout tone="danger">{error}</Callout>{/if}
				<form onsubmit={start}>
					<Stack gap="var(--sp-3)">
						<Field label={m.login_url()} for="praise-url">
							<Input id="praise-url" bind:value={url} placeholder="praise.example.com" autocomplete="url" required />
						</Field>
						<Button variant="primary" type="submit" loading={starting}>{m.login_continue()}</Button>
					</Stack>
				</form>
				{#if ready && !again}
					<Button loading={entering} onclick={withPasskey}>{m.passkeys_sign_in()}</Button>
				{/if}
			{/if}
		</Stack>
	</Card>
</div>

<style>
	.narrow {
		width: 100%;
		max-width: 26rem;
		margin: var(--sp-8) auto 0;
	}
	.code,
	.waiting {
		display: flex;
		align-items: center;
		gap: var(--sp-2);
	}
	.code {
		justify-content: center;
	}
</style>
