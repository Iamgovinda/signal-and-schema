import type { APIRoute } from 'astro';
import sharp from 'sharp';
import { renderOgSvg } from '@/utils/og';

export const prerender = true;

export const GET: APIRoute = async () => {
  const svg = renderOgSvg({
    eyebrow: 'Data · Systems · Craft',
    title: 'Notes from the data layer.',
    meta: 'Gobinda Prasad Jamakatel · Software & Data Engineer',
  });

  const png = await sharp(Buffer.from(svg)).png({ compressionLevel: 9 }).toBuffer();

  return new Response(new Uint8Array(png), {
    headers: {
      'Content-Type': 'image/png',
      'Cache-Control': 'public, max-age=31536000, immutable',
    },
  });
};
