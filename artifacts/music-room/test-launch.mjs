import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

const source = readFileSync(new URL('./src/lib/telegram.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const sdk = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);
const room = 'r_example123';
const fakeData = new URLSearchParams({ start_param: `music_${room}`, hash: 'synthetic-test-only' }).toString();
function browser(url, webApp) {
  globalThis.window = { location: new URL(url), Telegram: webApp ? { WebApp: webApp } : undefined };
}

browser(`https://music.example/music-room/room?room=${room}`);
assert.equal(sdk.getRoomReference(), room);
browser(`https://music.example/music-room/room?tgWebAppStartParam=music_${room}`);
assert.equal(sdk.getRoomReference(), room);
browser('https://music.example/music-room/room', {
  initData: fakeData, initDataUnsafe: { start_param: `music_${room}` },
});
assert.equal(sdk.getRoomReference(), room);
browser('https://music.example/music-room/room#' + new URLSearchParams({ tgWebAppData: fakeData }));
assert.equal(sdk.getInitData(), fakeData);
assert.equal(sdk.getRoomReference(), room);
browser('https://music.example/music-room/room?room=../../bad');
assert.equal(sdk.getRoomReference(), undefined);
browser('https://music.example/music-room/room?room=r_other123#' +
  new URLSearchParams({ tgWebAppData: fakeData }));
assert.equal(sdk.getRoomReference(), 'r_other123'); // Server must reject signed/query mismatches.
browser('https://music.example/music-room/room');
assert.equal(sdk.getInitData(), '');
assert.equal(sdk.getRoomReference(), undefined);

const entrySource = readFileSync(new URL('../../bot_src/modules/music_room_entry.py', import.meta.url), 'utf8');
const entryScript = entrySource.match(/<script[^>]*>([\s\S]*?)<\/script>/)[1];
function entryRedirect(search, hash = '', pathname = '/') {
  let target;
  vm.runInNewContext(entryScript, {
    URLSearchParams,
    location: { search, hash, pathname, replace: (value) => { target = value; } },
  });
  return target;
}
const hash = '#' + new URLSearchParams({ tgWebAppData: fakeData }).toString();
assert.equal(entryRedirect(`?tgWebAppStartParam=music_${room}`, hash),
  `/music-room/room?room=${room}${hash}`);
assert.equal(entryRedirect('', hash), `/music-room/room?room=${room}${hash}`);
assert.equal(entryRedirect('?tgWebAppStartParam=referral_123'), undefined);
assert.equal(entryRedirect('?tgWebAppStartParam=https://evil.example'), undefined);
assert.equal(entryRedirect(`?tgWebAppStartParam=music_${room}`, hash, '/music-room/room'), undefined);
console.log('PASS: Main Mini App query/fragment parsing, signed-data preservation, safe routing and legacy references.');
await import('./test-search.mjs');
await import('./test-audio.mjs');
