function escapeXml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function wrap(text: string, maxChars: number, maxLines: number): string[] {
  const words = text.split(/\s+/);
  const lines: string[] = [];
  let current = '';

  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length > maxChars && current) {
      lines.push(current);
      current = word;
      if (lines.length === maxLines) break;
    } else {
      current = candidate;
    }
  }
  if (lines.length < maxLines && current) lines.push(current);

  if (lines.length === maxLines) {
    const consumed = lines.join(' ').split(/\s+/).length;
    if (consumed < words.length) {
      const last = lines[maxLines - 1] ?? '';
      lines[maxLines - 1] = `${last.replace(/[,.;:!?]$/, '').slice(0, maxChars - 1)}…`;
    }
  }
  return lines;
}

interface OgOptions {
  eyebrow: string;
  title: string;
  meta?: string;
  accent?: string;
}

export function renderOgSvg({ eyebrow, title, meta, accent = '#e2571e' }: OgOptions): string {
  const lines = wrap(title, 28, 3);
  const titleLines = lines
    .map(
      (line, index) =>
        `<text x="80" y="${250 + index * 76}" font-family="Georgia, 'Times New Roman', serif" font-size="60" font-weight="600" fill="#f2efe8" letter-spacing="-1">${escapeXml(line)}</text>`,
    )
    .join('\n');

  return `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
  <defs>
    <pattern id="grid" width="28" height="28" patternUnits="userSpaceOnUse">
      <path d="M 28 0 L 0 0 0 28" fill="none" stroke="#2a2d35" stroke-width="1"/>
    </pattern>
    <linearGradient id="glow" x1="0" y1="1" x2="1" y2="0">
      <stop offset="0" stop-color="${accent}" stop-opacity="0.22"/>
      <stop offset="0.55" stop-color="${accent}" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <rect width="1200" height="630" fill="#0f1013"/>
  <rect width="1200" height="630" fill="url(#grid)" opacity="0.55"/>
  <rect width="1200" height="630" fill="url(#glow)"/>

  <g transform="translate(80, 76)">
    <rect width="34" height="34" rx="7" fill="${accent}"/>
    <g stroke="#0f1013" stroke-width="2.6" stroke-linecap="round">
      <path d="M9 25V17"/>
      <path d="M15 25V12"/>
      <path d="M21 25V15"/>
      <path d="M27 25V10"/>
    </g>
  </g>
  <text x="128" y="100" font-family="'Helvetica Neue', Arial, sans-serif" font-size="22" font-weight="700" fill="#f2efe8">Signal &amp; Schema</text>

  <text x="80" y="186" font-family="'Helvetica Neue', Arial, sans-serif" font-size="18" font-weight="700" fill="${accent}" letter-spacing="3">${escapeXml(eyebrow.toUpperCase())}</text>

  ${titleLines}

  <line x1="80" y1="536" x2="1120" y2="536" stroke="#2a2d35" stroke-width="1.5"/>
  <text x="80" y="578" font-family="'Helvetica Neue', Arial, sans-serif" font-size="21" fill="#9aa0ad">${escapeXml(meta ?? 'Gobinda Prasad Jamakatel · gobindajamakatel.com')}</text>
  <g transform="translate(1018, 560)" fill="none" stroke="${accent}" stroke-width="2.4" stroke-linecap="round">
    <path d="M0 18V9"/>
    <path d="M8 18V4"/>
    <path d="M16 18v-6"/>
    <path d="M24 18V7"/>
  </g>
  <text x="1052" y="578" font-family="'JetBrains Mono', monospace" font-size="17" fill="#6b7280">notes</text>
</svg>`;
}
