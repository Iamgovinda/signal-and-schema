import { defineConfig } from 'astro/config';
import sitemap from '@astrojs/sitemap';
import tailwindcss from '@tailwindcss/vite';

/**
 * Deployment configuration
 * ------------------------
 * SITE_URL  e.g. https://iamgovinda.github.io
 * BASE_PATH e.g. /signal-and-schema   (use "" for a user/organisation page)
 *
 * Both are injected by the GitHub Pages workflow so the same code can be
 * deployed to a project page, a user page, or a custom domain.
 */
const site = process.env.SITE_URL || 'https://iamgovinda.github.io';
const base = process.env.BASE_PATH ?? '/signal-and-schema';

export default defineConfig({
  site,
  base,
  trailingSlash: 'always',
  build: {
    format: 'directory',
  },
  integrations: [
    sitemap({
      filter: (page) => !page.includes('/drafts/') && !page.includes('/search/'),
    }),
  ],
  vite: {
    plugins: [tailwindcss()],
  },
  markdown: {
    shikiConfig: {
      themes: {
        light: 'github-light',
        dark: 'github-dark-dimmed',
      },
      defaultColor: 'light',
      wrap: true,
    },
  },
});
