import { paraglideVitePlugin } from '@inlang/paraglide-js';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vite';
import pkg from './package.json' with { type: 'json' };

declare const process: { env: Record<string, string | undefined> };

const server = process.env.PRAISON_SERVER ?? 'http://127.0.0.1:24601';

export default defineConfig({
	plugins: [
		paraglideVitePlugin({
			project: './project.inlang',
			outdir: './src/lib/paraglide',
			strategy: ['baseLocale'],
			disableAsyncLocalStorage: true,
			outputStructure: 'message-modules'
		}),
		sveltekit({ preprocess: vitePreprocess(), adapter: adapter({ fallback: 'index.html' }) })
	],
	define: { __UI_VERSION__: JSON.stringify(pkg.version) },
	server: { proxy: { '/auth': 'http://127.0.0.1:8099', '/api': server, '/version': server, '/demo-login': server } }
});
