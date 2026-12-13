import { getCollection, type CollectionEntry } from 'astro:content';
import { CATEGORIES, categoryByName, type Category } from '@/consts';
import { readingTime, slugify } from '@/utils/url';

export type Post = CollectionEntry<'blog'>;

let cache: Post[] | null = null;

/** All published posts, newest first. */
export async function getPosts(): Promise<Post[]> {
  if (cache) return cache;
  const posts = await getCollection('blog', ({ data }) => !data.draft);
  const publishedAt = (post: Post) => post.data.publishedAt?.valueOf() ?? post.data.pubDate.valueOf();
  cache = posts.sort(
    (a, b) => publishedAt(b) - publishedAt(a) || b.id.localeCompare(a.id),
  );
  return cache;
}

export function postUrl(post: Post): string {
  return `/blog/${post.id}/`;
}

export function getCategory(post: Post): Category {
  return (
    categoryByName(post.data.category) ?? {
      slug: slugify(post.data.category),
      name: post.data.category,
      shortName: post.data.category,
      description: '',
      accent: '#cc4b13',
    }
  );
}

export function getTagSlug(tag: string): string {
  return slugify(tag);
}

export function getReadingTime(post: Post): string {
  return readingTime(post.body ?? '');
}

export function getWordCount(post: Post): number {
  return (post.body ?? '').split(/\s+/).filter(Boolean).length;
}

export async function getPostsByCategory(slug: string): Promise<Post[]> {
  const posts = await getPosts();
  return posts.filter((p) => getCategory(p).slug === slug);
}

export async function getPostsByTag(slug: string): Promise<Post[]> {
  const posts = await getPosts();
  return posts.filter((p) => p.data.tags.some((t) => getTagSlug(t) === slug));
}

export async function getAllTags(): Promise<Map<string, { label: string; count: number }>> {
  const posts = await getPosts();
  const tags = new Map<string, { label: string; count: number }>();
  for (const post of posts) {
    for (const tag of post.data.tags) {
      const slug = getTagSlug(tag);
      const current = tags.get(slug);
      if (current) current.count += 1;
      else tags.set(slug, { label: tag, count: 1 });
    }
  }
  return new Map([...tags.entries()].sort((a, b) => b[1].count - a[1].count || a[1].label.localeCompare(b[1].label)));
}

export async function getCategoryCounts(): Promise<Map<string, number>> {
  const posts = await getPosts();
  const counts = new Map<string, number>();
  for (const post of posts) {
    const slug = getCategory(post).slug;
    counts.set(slug, (counts.get(slug) ?? 0) + 1);
  }
  return counts;
}

export function getAdjacentPosts(posts: Post[], current: Post): { prev?: Post; next?: Post } {
  const index = posts.findIndex((p) => p.id === current.id);
  if (index === -1) return {};
  // `posts` is newest-first: index+1 is older (previous), index-1 is newer (next).
  return {
    prev: posts[index + 1],
    next: posts[index - 1],
  };
}

export function getRelatedPosts(posts: Post[], current: Post, limit = 3): Post[] {
  const currentCategory = getCategory(current).slug;
  const currentTags = new Set(current.data.tags.map((t) => getTagSlug(t)));

  const scored = posts
    .filter((p) => p.id !== current.id)
    .map((post) => {
      const sharedTags = post.data.tags.filter((t) => currentTags.has(getTagSlug(t))).length;
      const sameCategory = getCategory(post).slug === currentCategory ? 1 : 0;
      const score = sharedTags * 3 + sameCategory * 2;
      return { post, score };
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || b.post.data.pubDate.valueOf() - a.post.data.pubDate.valueOf());

  return scored.slice(0, limit).map((entry) => entry.post);
}

export function getCategoriesWithPosts(posts: Post[]): Array<Category & { count: number }> {
  const counts = new Map<string, number>();
  for (const post of posts) {
    const slug = getCategory(post).slug;
    counts.set(slug, (counts.get(slug) ?? 0) + 1);
  }
  return CATEGORIES.map((category) => ({ ...category, count: counts.get(category.slug) ?? 0 })).filter(
    (category) => category.count > 0,
  );
}
