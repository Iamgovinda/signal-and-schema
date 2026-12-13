import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';

const blog = defineCollection({
  loader: glob({ pattern: '**/[^_]*.{md,mdx}', base: './src/content/blog' }),
  schema: z.object({
    title: z.string().min(10).max(140),
    description: z.string().min(40).max(240),
    pubDate: z.coerce.date(),
    publishedAt: z.coerce.date().optional(),
    updatedDate: z.coerce.date().optional(),
    category: z.string(),
    tags: z.array(z.string()).min(1).max(8),
    featured: z.boolean().default(false),
    draft: z.boolean().default(false),
    author: z.string().default('Gobinda Prasad Jamakatel'),
    sources: z
      .array(
        z.object({
          title: z.string(),
          url: z.string().url(),
        }),
      )
      .default([]),
    series: z.string().optional(),
  }),
});

export const collections = { blog };
