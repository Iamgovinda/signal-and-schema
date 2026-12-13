import type { APIRoute } from 'astro';
import { getCategory, getPosts, postUrl } from '@/utils/posts';
import { formatDate, plainText, withBase } from '@/utils/url';

export const prerender = true;

export const GET: APIRoute = async () => {
  const posts = await getPosts();

  const docs = posts.map((post) => ({
    title: post.data.title,
    description: post.data.description,
    category: getCategory(post).name,
    tags: post.data.tags,
    url: withBase(postUrl(post)),
    date: formatDate(post.data.pubDate, 'short'),
    body: plainText(post.body ?? '').slice(0, 2400),
  }));

  return new Response(JSON.stringify(docs), {
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
    },
  });
};
