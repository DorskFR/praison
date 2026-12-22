import { THEME_PREPAINT } from '@dorsk/tsumikit';
import type { Handle } from '@sveltejs/kit/hooks';

/** Runs at build time only, for the one page the server sends for every address. */
export const handle: Handle = ({ event, resolve }) =>
	resolve(event, {
		transformPageChunk: ({ html }) =>
			html.replace('<!-- theme -->', () => `<script>${THEME_PREPAINT}</script>`)
	});
