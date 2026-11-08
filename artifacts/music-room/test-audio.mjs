import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

const require = createRequire(new URL('./package.json', import.meta.url));
const searchMarker = 'SearchPanel';

function renderTree(root, stopBefore) {
  if (root == null || typeof root === 'boolean') return [];
  if (Array.isArray(root)) return root.flatMap((child) => renderTree(child, stopBefore));
  if (typeof root !== 'object') return [root];
  if (root.type === stopBefore) return [root];
  if (typeof root.type === 'function') return renderTree(root.type(root.props ?? {}), stopBefore);
  return [root, ...renderTree(root.props?.children, stopBefore)];
}

// Recompile the component in a document-aware harness; the real component and
// zod schema run, while validation, room acks and network audio are deterministic.
function documentHarness() {
  const values = { url: '', title: '', consent: false }, watchers = new Set();
  const validations = [], requests = [], elements = [];
  let formInitialized = false;
  const resolveDeferred = (list, value) => {
    let resolve, reject;
    const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
    const item = { ...value, resolve, reject, promise };
    list.push(item); return item;
  };
  const document = {
    createElement(tag) {
      const el = {
        tag, duration: NaN, preload: '', autoplay: false, muted: false,
        onloadedmetadata: null, onerror: null, removed: false,
        set src(value) { this.source = value; if (value) elements.push(this); },
        removeAttribute() { this.source = ''; this.removed = true; },
        load() {},
      };
      return el;
    },
  };
  const jsx = (type, props) => ({ type, props: props ?? {} });
  const schemaPath = new URL('./src/components/room/request-panel.tsx', import.meta.url);
  const raw = readFileSync(schemaPath, 'utf8');
  const transpiled = ts.transpileModule(raw + '\nexports.__AudioRequestForm = AudioRequestForm;\nexports.__schema = schema;', {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
  let cursor = 0;
  const hookStore = [];
  const useState = (initial) => {
    const i = cursor++;
    if (!(i in hookStore)) hookStore[i] = typeof initial === 'function' ? initial() : initial;
    return [hookStore[i], (next) => { hookStore[i] = typeof next === 'function' ? next(hookStore[i]) : next; }];
  };
  const useRef = (initial) => { const i = cursor++; if (!(i in hookStore)) hookStore[i] = { current: initial }; return hookStore[i]; };
  const reactHookForm = {
    useForm({ resolver, defaultValues }) {
      if (!formInitialized) {
        Object.assign(values, defaultValues);
        formInitialized = true;
      }
      return {
        control: {}, formState: { errors: {} },
        watch(callback) { watchers.add(callback); return { unsubscribe: () => watchers.delete(callback) }; },
        reset(next) { Object.assign(values, next); for (const cb of watchers) cb(values); },
        handleSubmit(submit) { return async (event) => {
          event?.preventDefault?.();
          const result = await resolver(values);
          if (!Object.keys(result.errors).length) return submit(result.values);
        }; },
      };
    },
  };
  const modules = {
    react: { useState, useRef, useEffect(effect) { const i = cursor++; if (!(i in hookStore)) { hookStore[i] = true; effects.push(effect); } } },
    'react/jsx-runtime': { jsx, jsxs: jsx, Fragment: 'fragment' },
    'react-hook-form': reactHookForm,
    '@hookform/resolvers/zod': { zodResolver: (schema) => async (input) => {
      const result = schema.safeParse(input);
      return result.success ? { values: result.data, errors: {} } : { values: {}, errors: result.error.flatten().fieldErrors };
    } },
    zod: require('zod'),
    'lucide-react': new Proxy({}, { get: (_o, key) => String(key) }),
    '@workspace/api-client-react': { useValidateRoomAudioLink: () => ({ mutateAsync: ({ data }) =>
      resolveDeferred(validations, { data }).promise }) },
    '@/components/ui/form': {
      Form: 'Form', FormControl: 'FormControl', FormItem: 'FormItem', FormLabel: 'FormLabel', FormMessage: 'FormMessage',
      FormField: (props) => props.render({ field: {
        name: props.name, ref() {}, onBlur() {},
        value: values[props.name],
        onChange(event) {
          values[props.name] = props.name === 'consent' ? typeof event === 'boolean' ? event : event.target.checked : event.target.value;
          for (const callback of watchers) callback(values);
        },
      } }),
    },
    '@/lib/telegram': { getRoomReference: () => 'room-test', haptic() {} },
    '@/lib/room': { fmtTime: String },
    '@/components/room/search-panel': { SearchPanel: 'SearchPanel' },
    '@/components/room/transport': { ackError: (error, fallback) => error?.message ?? fallback },
  };
  const effects = [], exports = {};
  const globals = { exports, document, require(name) { assert.ok(name in modules, `Unexpected dependency: ${name}`); return modules[name]; },
    URL, crypto: globalThis.crypto, setTimeout, clearTimeout, console };
  vm.runInNewContext(transpiled, globals);
  const props = { initData: 'synthetic-init-data', fallbackRoomId: 'room-test', online: true,
    request(payload, id) { return resolveDeferred(requests, { payload, id }).promise; } };
  function renderComponent(component = exports.__AudioRequestForm, nextProps = props, stopBefore = exports.__AudioRequestForm) {
    cursor = 0;
    const rendered = renderTree(component(nextProps), stopBefore);
    while (effects.length) effects.shift()();
    return rendered;
  }
  function render() { return renderComponent(); }
  function find(id) { return render().find((n) => n?.props?.['data-testid'] === id); }
  function type(id, value) { find(id).props.onChange({ target: { value, checked: Boolean(value) } }); }
  function submit() {
    const form = find('form-audio-request');
    assert.ok(form, 'Audio request form should be rendered.');
    return form.props.onSubmit({ preventDefault() {} });
  }
  return { values, validations, requests, elements, render, renderComponent, find, type, submit, schema: exports.__schema, exports, props };
}

// The request choice starts empty. It is reversible, keyboard accessible and
// only changes what is submitted, never current playback or another listener.
{
  const h = documentHarness();
  const render = () => h.renderComponent(h.exports.RequestPanel, h.props, h.exports.__AudioRequestForm);
  const find = (nodes, id) => nodes.find((n) => n?.props?.['data-testid'] === id);
  let nodes = render();
  assert.ok(find(nodes, 'button-mode-audio'));
  assert.ok(find(nodes, 'button-mode-video'));
  assert.equal(nodes.find((n) => n?.type === 'SearchPanel'), undefined);
  find(nodes, 'button-mode-video').props.onClick();
  nodes = render();
  assert.ok(nodes.find((n) => n?.type === 'SearchPanel'));
  find(nodes, 'button-mode-video').props.onClick();
  nodes = render();
  assert.equal(nodes.find((n) => n?.type === 'SearchPanel'), undefined);
  find(nodes, 'button-mode-video').props.onKeyDown({ key: 'ArrowDown', preventDefault() {} });
  nodes = render();
  assert.ok(nodes.find((n) => n?.type === h.exports.__AudioRequestForm));
  find(nodes, 'button-clear-mode').props.onClick();
  nodes = render();
  assert.equal(nodes.find((n) => n?.type === h.exports.__AudioRequestForm), undefined);
}

{
  const h = documentHarness();
  assert.equal(h.schema.safeParse({
    url: 'https://www.youtube.com/watch?v=aaaaaaaaaaa', title: 'A song', consent: true,
  }).success, false);
  h.type('input-audio-url', 'https://media.example.com/test.mp3');
  h.type('input-audio-title', 'Sample song');
  h.type('checkbox-audio-consent', true);
  assert.equal(h.validations.length, 0, 'The audio host must not be contacted before submit.');
  const attempt = h.submit();
  await new Promise(setImmediate);
  assert.equal(h.validations.length, 1);
  assert.equal(h.validations[0].data.can_share, true);
  assert.equal(h.validations[0].data.roomId, 'room-test');
  h.validations[0].resolve({ url: 'https://media.example.com/test.mp3' });
  await new Promise(setImmediate);
  assert.equal(h.elements.length, 1, 'Read length using a non-playing, temporary element.');
  assert.equal(h.elements[0].autoplay, false);
  assert.equal(h.elements[0].preload, 'metadata');
  h.elements[0].duration = 61.1;
  h.elements[0].onloadedmetadata();
  await new Promise(setImmediate);
  assert.equal(h.requests.length, 1);
  assert.equal(h.requests[0].payload.type, 'add_audio');
  assert.equal(h.requests[0].payload.duration_sec, 62);
  assert.equal(h.requests[0].payload.can_share, true);
  assert.equal(h.find('text-audio-queued'), undefined, 'No success before the room ACK.');
  h.requests[0].resolve({ ok: true, request_id: h.requests[0].id });
  await attempt;
  assert.ok(h.find('text-audio-queued'), 'Only an acknowledged queue entry is shown as added.');
}

{
  const h = documentHarness();
  h.type('input-audio-url', 'https://media.example.com/test.mp3');
  h.type('input-audio-title', 'Sample song');
  h.type('checkbox-audio-consent', true);
  const first = h.submit();
  await new Promise(setImmediate);
  h.validations[0].resolve({ url: 'https://media.example.com/test.mp3' });
  await new Promise(setImmediate);
  h.elements[0].duration = 30.2;
  h.elements[0].onloadedmetadata();
  await new Promise(setImmediate);
  const originalId = h.requests[0].id;
  const originalPayload = JSON.stringify(h.requests[0].payload);
  h.requests[0].reject(new Error('Lost confirmation.'));
  await first;
  assert.ok(h.find('text-audio-request-error'));
  const retry = h.submit();
  await new Promise(setImmediate);
  assert.equal(h.validations.length, 1, 'A failed retry must reuse the same already-validated media.');
  assert.equal(h.requests.length, 2);
  assert.equal(h.requests[1].id, originalId);
  assert.equal(JSON.stringify(h.requests[1].payload), originalPayload);
  h.requests[1].resolve({ ok: true, request_id: originalId });
  await retry;
  assert.ok(h.find('text-audio-queued'));
}

{
  const h = documentHarness();
  h.type('input-audio-url', 'https://media.example.com/stale.mp3');
  h.type('input-audio-title', 'Sample song');
  h.type('checkbox-audio-consent', true);
  const pending = h.submit();
  await new Promise(setImmediate);
  h.validations[0].resolve({ url: 'https://media.example.com/stale.mp3' });
  await new Promise(setImmediate);
  assert.equal(h.elements.length, 1);
  h.type('input-audio-title', 'Edited while checking');
  assert.equal(h.elements[0].removed, true, 'Editing cancels the pending metadata probe.');
  await pending;
  assert.equal(h.requests.length, 0, 'An edited submission must not enqueue the prior file.');
}

console.log('PASS: Mini App Audio/Video choice, consented direct-audio validation, metadata-only probing, ack-only success, stable retry, and edit-time cancellation.');
