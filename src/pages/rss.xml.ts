import rss from '@astrojs/rss';
import type { APIContext } from 'astro';
import { SITE } from '@/consts';
import { getCategory, getPosts, postUrl } from '@/utils/posts';
import { absoluteUrl } from '@/utils/url';

export async function GET(context: APIContext) {
  const posts = await getPosts();

  return rss({
    title: SITE.title,
    description: SITE.description,
    site: absoluteUrl('/'),
    xmlns: { atom: 'http://www.w3.org/2005/Atom' },
    customData: `<language>en</language><managingEditor>${SITE.author.email} (${SITE.author.name})</managingEditor><webMaster>${SITE.author.email} (${SITE.author.name})</webMaster>`,
    items: posts.map((post) => {
      const category = getCategory(post);
      const categories = [...new Set([category.name, ...post.data.tags])].filter((c) => c !== category.name);
      return {
        title: post.data.title,
        description: post.data.description,
        pubDate: post.data.publishedAt ?? post.data.pubDate,
        link: absoluteUrl(postUrl(post)),
        categories: [category.name, ...categories],
        author: post.data.author,
      };
    }),
  });
}
