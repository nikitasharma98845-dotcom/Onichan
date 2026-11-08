import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

// Deterministic handler-level test of the ACTUAL component. A tiny hook/JSX
// harness lets us resolve network promises in any order without DOM timing,
// provider calls, browser automation or a production authentication bypass.
const source = readFileSync(new URL('./src/components/room/search-panel.tsx', import.meta.url), 'utf8');
const code = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
}).outputText;
const track = (id) => ({ id, title: `Recording ${id}`, duration_sec: 200, thumbnail: null, added_by: 'Synthetic' });
const flush = () => new Promise((resolve) => setImmediate(resolve));
const deferred = () => {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
};
function harness() {
  const hooks = [], effects = [], searches = [], adds = [];
  let cursor = 0;
  const react = {
    useState(initial) {
      const index = cursor++;
      if (!(index in hooks)) hooks[index] = typeof initial === 'function' ? initial() : initial;
      return [hooks[index], (next) => { hooks[index] = typeof next === 'function' ? next(hooks[index]) : next; }];
    },
    useRef(initial) {
      const index = cursor++;
      if (!(index in hooks)) hooks[index] = { current: initial };
      return hooks[index];
    },
    useEffect(effect) {
      const index = cursor++;
      if (!(index in hooks)) { hooks[index] = true; effects.push(effect()); }
    },
  };
  const jsx = (type, props) => ({ type, props });
  const modules = {
    react,
    'react/jsx-runtime': { jsx, jsxs: jsx, Fragment: 'fragment' },
    'lucide-react': {},
    '@workspace/api-client-react': { useSearchMusicTracks: () => ({
      mutateAsync(input) { const d = deferred(); searches.push({ ...d, input }); return d.promise; },
    }) },
    '@/lib/room': { fmtTime: (seconds) => String(seconds) },
    '@/lib/telegram': { haptic() {}, getRoomReference: () => 'isolated-test' },
    '@/components/ui/skeleton': { Skeleton: 'skeleton' },
    '@/components/room/transport': { ackError: (e) => e?.message ?? 'Error' },
  };
  const exports = {};
  vm.runInNewContext(code, {
    exports, require: (name) => {
      assert.ok(name in modules, `Unexpected dependency ${name}`);
      return modules[name];
    }, crypto: globalThis.crypto, console,
  });
  const props = {
    initData: 'synthetic-not-authentication', online: true,
    request(payload, id) { const d = deferred(); adds.push({ ...d, payload, id }); return d.promise; },
  };
  const render = () => { cursor = 0; return exports.SearchPanel(props); };
  const walk = (root) => {
    if (root == null || typeof root === 'boolean') return [];
    if (Array.isArray(root)) return root.flatMap(walk);
    if (typeof root !== 'object') return [root];
    return [root, ...walk(root.props?.children)];
  };
  const nodes = () => walk(render());
  const find = (id) => nodes().find((n) => n?.props?.['data-testid'] === id);
  const form = () => nodes().find((n) => n?.type === 'form');
  const type = (q) => find('input-search').props.onChange({ target: { value: q } });
  const submit = () => form().props.onSubmit({ preventDefault() {} });
  const text = () => nodes().filter((n) => typeof n === 'string').join(' ');
  return { searches, adds, find, type, submit, text, unmount: () => effects.forEach((f) => f?.()) };
}

// Clear BEFORE a promise resolves: its late success must not repopulate rows.
{
  const h = harness();
  h.type('slow');
  const pending = h.submit();
  assert.equal(h.searches.length, 1);
  h.find('button-clear-search').props.onClick();
  h.searches[0].resolve({ tracks: [track('old')] });
  await pending;
  assert.equal(h.find('input-search').props.value, '');
  assert.equal(h.find('button-add-result-old'), undefined);
  assert.equal(h.find('text-search-error'), undefined);
}
// Replacing a search must suppress BOTH an old error and its loading cleanup.
{
  const h = harness();
  h.type('older');
  const old = h.submit();
  h.type('newer');
  const fresh = h.submit();
  h.searches[0].reject(new Error('delayed old failure'));
  await old;
  assert.equal(h.find('text-search-error'), undefined);
  assert.equal(h.find('button-search').props.disabled, true);
  h.searches[1].resolve({ tracks: [track('fresh')] });
  await flush();
  assert.equal(h.adds.length, 1);
  assert.equal(JSON.stringify(h.adds[0].payload), JSON.stringify({ type: 'add', video_id: 'fresh' }));
  h.adds[0].resolve({ ok: true, request_id: h.adds[0].id });
  await fresh;
  assert.ok(h.find('button-add-result-fresh'));
  assert.match(h.text(), /\bQueued\b/);
  assert.equal(h.find('button-search').props.disabled, false);
}
// Reverse success order must never replace fresh results with older ones.
{
  const h = harness();
  h.type('old'); const old = h.submit();
  h.type('new'); const fresh = h.submit();
  h.searches[1].resolve({ tracks: [track('new')] });
  await flush();
  h.adds[0].resolve({ ok: true, request_id: h.adds[0].id });
  await fresh;
  h.searches[0].resolve({ tracks: [track('old')] }); await old;
  assert.ok(h.find('button-add-result-new'));
  assert.equal(h.find('button-add-result-old'), undefined);
}
// The first match is automatically added; only a positive ack confirms and retry reuses ID.
{
  const h = harness();
  h.type('song'); const pending = h.submit();
  h.searches[0].resolve({ tracks: [track('chosen'), track('other')] });
  await flush();
  assert.equal(h.adds.length, 1);
  assert.equal(JSON.stringify(h.adds[0].payload), JSON.stringify({ type: 'add', video_id: 'chosen' }));
  const button = h.find('button-add-result-chosen');
  const attempt = button.props.onClick();
  await button.props.onClick(); // The pending automatic add blocks duplicate clicks.
  assert.equal(h.adds.length, 1);
  assert.match(h.text(), /Sending/);
  assert.doesNotMatch(h.text(), /\bQueued\b/);
  h.adds[0].reject(new Error('Not accepted'));
  await attempt;
  await pending;
  assert.equal(h.find('button-add-result-chosen').props.disabled, false);
  assert.match(h.text(), /Retry/);
  const retry = h.find('button-add-result-chosen').props.onClick();
  assert.equal(h.adds[1].id, h.adds[0].id);
  h.adds[1].resolve({ ok: true, request_id: h.adds[1].id });
  await retry;
  assert.match(h.text(), /Queued/);
  assert.equal(h.find('button-add-result-chosen').props.disabled, true);
}
// Unmount must invalidate an unresolved request, not write into new UI.
{
  const h = harness();
  h.type('slow'); const pending = h.submit();
  h.unmount();
  h.searches[0].resolve({ tracks: [track('unmounted')] }); await pending;
  assert.equal(h.find('button-add-result-unmounted'), undefined);
}
console.log('PASS: actual SearchPanel first-match auto-queue, stale-search suppression, pending duplicate lock, server-confirmed retry and unmount guards.');
