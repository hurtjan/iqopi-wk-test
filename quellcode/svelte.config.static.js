import adapter from '@sveltejs/adapter-static';

/**
 * Statische Testseite (GitHub Pages, Projektseite iqopi-wk-test).
 * Nicht das Dashboard-Hosting: kein Cloudflare/Vercel, keine Server-Routen.
 */
const base = process.env.BASE_PATH ?? '/iqopi-wk-test';

/** @type {import('@sveltejs/kit').Config} */
const config = {
	compilerOptions: {
		runes: ({ filename }) => (filename.split(/[/\\]/).includes('node_modules') ? undefined : true)
	},
	kit: {
		adapter: adapter({ fallback: '404.html' }),
		paths: { base },
		prerender: {
			origin: 'https://hurtjan.github.io',
			crawl: false,
			entries: ['/', '/methodik', '/changelog'],
			handleHttpError: 'warn',
			handleMissingId: 'ignore'
		}
	}
};

export default config;
