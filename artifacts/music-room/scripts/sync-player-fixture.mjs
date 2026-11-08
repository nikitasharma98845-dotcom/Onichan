// Copy real production components into an isolated, no-network regression
// fixture. These are not implementations or an authentication bypass.
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = fileURLToPath(new URL('../../../', import.meta.url));
const source = path.join(root, 'artifacts/music-room/src');
const dest = path.join(root, 'artifacts/mockup-sandbox/src/components/mockups/music-player-regression');
await mkdir(dest, { recursive: true });
const files = {
  'components/room/transport.tsx': '_transport.tsx',
  'components/room/search-panel.tsx': '_search.tsx',
  'components/room/queue-panel.tsx': '_queue.tsx',
  'components/room/spotify-panel.tsx': '_spotify.tsx',
  'components/room/yt-player.tsx': '_yt.tsx',
  'lib/room.ts': '_room.ts',
  'lib/youtube.ts': '_youtube.ts',
};
for (const [input, output] of Object.entries(files)) {
  let text = await readFile(path.join(source, input), 'utf8');
  text = text.replaceAll("'@workspace/api-client-react'", "'./_api'")
    .replaceAll("'@/lib/room'", "'./_room'")
    .replaceAll("'@/lib/telegram'", "'./_telegram'")
    .replaceAll("'@/lib/youtube'", "'./_youtube'")
    .replaceAll("'@/components/room/transport'", "'./_transport'");
  await writeFile(path.join(dest, output), '// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.\n' + text);
}
await writeFile(path.join(dest, '_api-types.ts'),
  await readFile(path.join(root, 'lib/api-client-react/src/generated/api.schemas.ts'), 'utf8'));
const html = await readFile(path.join(root, 'artifacts/music-room/index.html'), 'utf8');
const fonts = [...html.matchAll(/href="(https:\/\/fonts.googleapis.com\/[^"]+)"/g)]
  .map((m) => `@import url('${m[1].replaceAll('&amp;', '&')}');`).join('\n');
const css = (await readFile(path.join(source, 'index.css'), 'utf8'))
  .replace(/^@import\s+['"](?:tailwindcss|tw-animate-css)['"];?\s*$/gm, '')
  .replace(/^@plugin[^\n]*\n/gm, '');
await writeFile(path.join(dest, '_group.css'), fonts + '\n' + css);
console.log('Synced actual player, search, queue, Spotify and YouTube components to the isolated fixture.');
