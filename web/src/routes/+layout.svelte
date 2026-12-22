<script lang="ts">
	import '@dorsk/tsumikit/styles/app.css';
	import { Hmm } from '@dorsk/hmm';
	import { Cluster, Container, Stack, Text, ThemePicker, Toaster } from '@dorsk/tsumikit';
	import { page } from '$app/state';
	import { api } from '#lib/api.ts';
	import { m } from '#lib/paraglide/messages.js';

	let { children } = $props();

	let feedbackUrl = $state('');
	api
		.session()
		.then((session) => (feedbackUrl = session.feedback_url ?? ''))
		.catch(() => {});
</script>

<Container as="main" pad>
	<Stack gap="var(--sp-3)">
		<Cluster justify="space-between">
			<a class="brand" href="/">
				<img src="/favicon.svg" width="28" height="28" alt="" />
				<span class="names">
					<Text weight="semibold">{m.app_name()}</Text>
					<Text variant="caption" tone="muted">v{__UI_VERSION__}</Text>
				</span>
			</a>
			<ThemePicker auto variant="ghost" />
		</Cluster>
		{@render children()}
	</Stack>
</Container>
<Toaster />
<Hmm
	projectKey="praison"
	endpoint={feedbackUrl}
	launcher={{ form: 'edge', side: 'right', align: 'end' }}
	context={() => ({ app: 'praison', uiVersion: __UI_VERSION__, route: page.route.id ?? page.url.pathname })}
/>

<style>
	:global(:root) {
		--content-max: 47.5rem;
	}
	.brand {
		display: inline-flex;
		align-items: center;
		gap: var(--sp-2);
		color: var(--text);
		text-decoration: none;
	}
	.names {
		display: flex;
		flex-direction: column;
		line-height: 1.1;
	}
</style>
