// Seeing and pressing what is on screen, and downloads, with a fake DOM, socket and microphone.
// Needs jsdom (not a dependency of the app): skips with a note if it is missing.
// Run with: node tests/live_screen.test.mjs
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

let JSDOM;
try { ({ JSDOM } = await import('jsdom')); } catch {
  try { ({ JSDOM } = createRequire('/tmp/jt/package.json')('jsdom')); } catch { console.log('skip  live screen control (jsdom not installed)'); process.exit(0); }
}

const dom = new JSDOM(`<!doctype html>
<div id="topbar"><button id="settingsBtn" aria-label="Settings">s</button></div>
<main id="view">
  <h1>Registers</h1>
  <nav class="tabs"><a href="#/registers/home_visit" class="on" aria-current="page">Home visit</a><a href="#/registers/anc">ANC</a></nav>
  <button data-act="csv" aria-label="Download CSV">d</button>
  <button data-act="signout">Sign out</button>
  <article><h3>Rekha</h3><button data-act="notify">Notify family</button><button data-act="contacted">Mark contacted</button></article>
  <input id="q" placeholder="Search"><input id="pin" type="password" aria-label="PIN">
  <div hidden><button>Hidden thing</button></div>
  <div style="display:none"><button>Also hidden</button></div>
</main>
<div id="boltiDock" hidden></div><div id="m1"></div>`, { url: 'https://bolti.test/#/registers' });
const w = dom.window;
Object.assign(globalThis, { window: w, document: w.document, localStorage: w.localStorage, location: w.location, history: w.history,
  Event: w.Event, CustomEvent: w.CustomEvent, getComputedStyle: w.getComputedStyle.bind(w), indexedDB: {} });
localStorage.setItem('bolti.token', 'tok');
document.body.dataset.route = 'registers';
let blobs = 0;
globalThis.URL.createObjectURL = () => { blobs += 1; return 'blob:test'; };
globalThis.URL.revokeObjectURL = () => {};

const fetched = [];
globalThis.fetch = async (path) => { fetched.push(path); return { ok: true, status: 200, statusText: 'OK', blob: async () => ({}), json: async () => ({}) }; };
class FakeWS {
  static OPEN = 1;
  constructor(url) { this.url = url; this.readyState = 1; this.sent = []; FakeWS.last = this; setTimeout(() => this.onopen && this.onopen(), 0); }
  send(d) { this.sent.push(JSON.parse(d)); }
  close() { this.readyState = 3; }
}
globalThis.WebSocket = FakeWS;
class FakeCtx { constructor() { this.destination = {}; } resume() { return Promise.resolve(); } close() {} createMediaStreamSource() { return { connect() {} }; } createScriptProcessor() { return { connect() {}, disconnect() {} }; } }
globalThis.AudioContext = FakeCtx;
Object.defineProperty(globalThis, 'navigator', { value: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) }, onLine: true }, configurable: true });

const clicked = [];
document.getElementById('view').addEventListener('click', (e) => { const b = e.target.closest('button, a'); if (b) clicked.push(b.dataset.act || b.textContent.trim()); });

const { initLive, mountLive } = await import('../web/js/live.js');
initLive({});
const root = document.getElementById('m1');
mountLive(root, { mode: 'record' });
root.querySelector('.live-orb').click();
await new Promise((r) => setTimeout(r, 20));
const ws = FakeWS.last;
ws.onmessage({ data: JSON.stringify({ type: 'ready' }) });
let n = 0;
const act = async (name, args = {}) => {
  const id = `s${++n}`;
  ws.onmessage({ data: JSON.stringify({ type: 'action', id, name, args }) });
  await new Promise((r) => setTimeout(r, 450));
  return ws.sent.filter((x) => x.type === 'action_result' && x.id === id).pop().result;
};

// ---- look: tabs and filters are controls, hidden things are not, risky ones are marked
const seen = await act('look');
assert.equal(seen.title, 'Registers');
const by = (label) => seen.controls.find((c) => c.label === label);
assert.equal(by('Home visit').kind, 'link');
assert.equal(by('Home visit').selected, true, 'the open tab is marked selected');
assert.ok(by('ANC') && !by('ANC').selected);
assert.ok(by('Download CSV') && !by('Download CSV').needs_clear_yes, 'a download is not risky');
assert.equal(by('Sign out').needs_clear_yes, true);
assert.equal(by('Notify family').needs_clear_yes, true, 'sending a message needs a clear yes');
assert.equal(by('Mark contacted').context, 'Rekha', 'each button says whose it is');
assert.ok(by('Settings'), 'the top bar is included');
assert.ok(!seen.controls.some((c) => /hidden/i.test(c.label)), 'hidden controls are not offered');
const pin = seen.controls.find((c) => c.label === 'PIN');
assert.ok(pin && !('value' in pin), 'a PIN field never shows its value');

// ---- press
let r = await act('press', { control: by('ANC').id });
assert.equal(r.ok, true);
assert.ok(clicked.includes('ANC'));
r = await act('press', { control: by('Sign out').id });
assert.match(r.error, /confirmed=true/);
assert.ok(!clicked.includes('signout'), 'a risky control is not pressed without a clear yes');
r = await act('press', { control: by('Mark contacted').id });
assert.equal(r.ok, true);
assert.ok(clicked.includes('contacted'));
r = await act('press', { control: 'c99' });
assert.match(r.error, /look at the screen again/);

// ---- type
r = await act('type', { control: seen.controls.find((c) => c.label === 'Search').id, text: 'Rekha' });
assert.equal(r.ok, true);
assert.equal(document.getElementById('q').value, 'Rekha');
r = await act('type', { control: pin.id, text: '1234' });
assert.match(r.error, /by hand/);
assert.equal(document.getElementById('pin').value, '', 'nothing was typed into the PIN field');
r = await act('type', { control: by('Home visit').id, text: 'x' });
assert.match(r.error, /not a field/);

// ---- download: fetched with the app's own request, and a button stays in case the browser blocks it
r = await act('download', { url: '/api/registers/anc?format=csv', filename: 'bolti-anc-register.csv' });
assert.equal(r.ok, true);
assert.equal(fetched.at(-1), '/api/registers/anc?format=csv');
assert.ok(blobs >= 1);
assert.match(root.textContent, /File ready: bolti-anc-register\.csv/);
assert.ok(root.querySelector('.live-chip-undo'), 'a Download again button is shown');
r = await act('download', { url: '/api/reports/hmis?format=csv&month=2026-11', filename: 'bolti-hmis-2026-11.csv' });
assert.equal(r.ok, true);
assert.match(fetched.at(-1), /^\/api\/reports\/hmis\?format=csv&month=2026-11&lang=en$/);
for (const bad of ['https://evil.test/x.csv', '/api/admin/backup?format=csv', '/api/registers/anc', '/api/beneficiaries/b1/export?format=csv']) {
  r = await act('download', { url: bad, filename: 'x.csv' });
  assert.ok(r.error, `refused: ${bad}`);
}

// ---- the sign-in screen is never driven by voice
document.body.dataset.route = 'login';
assert.match((await act('look')).error, /by hand/);
document.body.dataset.route = 'registers';

// ---- opening a register by name is an allowed screen
r = await act('navigate', { route: '#/registers/high_risk' });
assert.equal(r.ok, true);
r = await act('navigate', { route: '#/registers/../admin' });
assert.ok(r.error);
console.log('ok   live screen control: look, press, type, risky gating, downloads, sign-in refusal');
process.exit(0);
