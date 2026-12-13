import type { APIRoute, GetStaticPaths } from 'astro';
import sharp from 'sharp';
import { getCategory, getPosts, type Post } from '@/utils/posts';
import { formatDate } from '@/utils/url';
import { renderOgSvg } from '@/utils/og';

export const prerender = true;

export const getStaticPaths: GetStaticPaths = async () => {
  const posts = await getPosts();
  return posts.map((post) => ({
    params: { slug: post.id },
    props: { post },
  }));
};

export const GET: APIRoute<{ post: Post }> = async ({ props }) => {
  const { post } = props;
  const category = getCategory(post);
  const svg = renderOgSvg({
    eyebrow: category.name,
    title: post.data.title,
    meta: `${post.data.author} · ${formatDate(post.data.pubDate)}`,
    accent: category.accent,
  });

  const png = await sharp(Buffer.from(svg)).png({ compressionLevel: 9 }).toBuffer();

  return new Response(new Uint8Array(png), {
    headers: {
      'Content-Type': 'image/png',
      'Cache-Control': 'public, max-age=31536000, immutable',
    },
  });
};
