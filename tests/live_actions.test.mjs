// Voice actions in the browser, with a fake DOM, socket and microphone: the server asks the page to do something,
// the page does it and answers. Needs jsdom (not a dependency of the app): skips with a note if it is missing.
// Run with: node tests/live_actions.test.mjs
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

let JSDOM;
try { ({ JSDOM } = await import('jsdom')); } catch {
  try { ({ JSDOM } = createRequire('/tmp/jt/package.json')('jsdom')); } catch { console.log('skip  live actions (jsdom not installed)'); process.exit(0); }
}

const dom = new JSDOM('<!doctype html><main id="view"></main><div id="boltiDock" hidden></div><div id="m1"></div><div id="m2"></div>', { url: 'https://bolti.test/#/home' });
const w = dom.window;
Object.assign(globalThis, { window: w, document: w.document, localStorage: w.localStorage, location: w.location, history: w.history,
  Event: w.Event, CustomEvent: w.CustomEvent, indexedDB: {} });
localStorage.setItem('bolti.token', 'tok');

const calls = [];
globalThis.fetch = async (path, opts = {}) => {
  calls.push({ path, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null });
  return { ok: true, status: 200, statusText: 'OK', json: async () => ({ ok: true }) };
};
class FakeWS {
  static OPEN = 1;
  constructor(url) { this.url = url; this.readyState = 1; this.sent = []; FakeWS.last = this; setTimeout(() => this.onopen && this.onopen(), 0); }
  send(d) { this.sent.push(JSON.parse(d)); }
  close() { this.readyState = 3; }
}
globalThis.WebSocket = FakeWS;
class FakeCtx {
  constructor() { this.destination = {}; this.currentTime = 0; }
  resume() { return Promise.resolve(); }
  close() {}
  createMediaStreamSource() { return { connect() {} }; }
  createScriptProcessor() { return { connect() {}, disconnect() {} }; }
}
globalThis.AudioContext = FakeCtx;
Object.defineProperty(globalThis, 'navigator', { value: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) }, onLine: true }, configurable: true });

const { initLive, mountDock, mountLive, stopBolti } = await import('../web/js/live.js');
const navigated = [], langs = [];
initLive({
  screen: () => ({ screen: 'b', person: { id: 'b_diya', name: 'Diya' } }),
  navigate: (r) => navigated.push(r),
  setLanguage: (c) => langs.push(c),
  screenText: () => 'Diya vaccination card',
});
const dockHost = document.getElementById('boltiDock');
mountDock(dockHost);
assert.equal(dockHost.hidden, true, 'the dock is hidden while Bolti is idle');

const m1 = document.getElementById('m1');
mountLive(m1, { mode: 'record' });
m1.querySelector('.live-orb').click();                 // tap to talk
await new Promise((r) => setTimeout(r, 20));
const ws = FakeWS.last;
assert.ok(ws && ws.url.includes('mode=record') && ws.url.includes('token=tok'), 'one record-mode session is opened');
ws.onmessage({ data: JSON.stringify({ type: 'ready' }) });
assert.equal(m1.querySelector('.live').dataset.state, 'listening');

const say = async (msg) => { ws.onmessage({ data: JSON.stringify(msg) }); await new Promise((r) => setTimeout(r, 20)); };
const answer = (id) => ws.sent.filter((x) => x.type === 'action_result' && x.id === id).pop()?.result;

// a card arrives, and the add-person button has the right label
await say({ type: 'draft', draft: { kind: 'new_person', name: 'Anguri Yadav', similar: [], fields: { name: 'Anguri Yadav', kind: 'pregnant', pregnancy_months: 5, address: null } } });
const primary = () => [...document.querySelectorAll('.live-draft-actions button')].pop();
assert.equal(primary().textContent, 'Add person');

await say({ type: 'action', id: 'a1', name: 'current_screen', args: {} });
assert.equal(answer('a1').person.name, 'Diya');
assert.equal(answer('a1').pending_card.kind, 'new_person');

// navigation is limited to the app's own screens
await say({ type: 'action', id: 'a2', name: 'navigate', args: { route: '#/alerts' } });
assert.deepEqual(navigated, ['#/alerts']);
await say({ type: 'action', id: 'a3', name: 'navigate', args: { route: 'https://evil.test/' } });
assert.ok(answer('a3').error);
await say({ type: 'action', id: 'a3b', name: 'navigate', args: { route: '#/b/b_diya' } });
assert.equal(answer('a3b').ok, true);

await say({ type: 'action', id: 'a4', name: 'language', args: { language: 'mr' } });
assert.deepEqual(langs, ['mr']);
await say({ type: 'action', id: 'a5', name: 'read', args: {} });
assert.equal(answer('a5').text, 'Diya vaccination card');

// approving by voice taps the card's own button, so the normal request goes out
await say({ type: 'action', id: 'a6', name: 'approve', args: {} });
assert.deepEqual(answer('a6'), { ok: true, saved: true });
assert.equal(calls.at(-1).path, '/api/beneficiaries');
assert.equal(calls.at(-1).body.name, 'Anguri Yadav');
assert.equal(document.querySelectorAll('.live-draft').length, 0, 'the card is gone once saved');
await say({ type: 'action', id: 'a7', name: 'approve', args: {} });
assert.ok(answer('a7').error, 'nothing to approve when no card is waiting');

// a risky card needs a clear yes passed on as confirmed
await say({ type: 'draft', draft: { kind: 'archive', beneficiary_id: 'b_rekha', name: 'Rekha', village: 'Rampur', visits: 3, open_alerts: 1 } });
await say({ type: 'action', id: 'a8', name: 'approve', args: {} });
assert.match(answer('a8').error, /confirmed=true/);
assert.equal(document.querySelectorAll('.live-draft').length, 1, 'still waiting');
await say({ type: 'action', id: 'a9', name: 'approve', args: { confirmed: true } });
assert.equal(answer('a9').ok, true);
assert.equal(calls.at(-1).path, '/api/beneficiaries/b_rekha/archive');
assert.ok(m1.querySelector('.live-chip-undo'), 'the chip that follows has an Undo');

// removing a visit needs a reason
await say({ type: 'draft', draft: { kind: 'removal', visit_id: 'v1', beneficiary_id: 'b_meena', name: 'Meena', date: '2026-12-01', bp: '120/80', risk: 'none' } });
await say({ type: 'action', id: 'a10', name: 'approve', args: { confirmed: true } });
assert.match(answer('a10').error, /why/);
await say({ type: 'action', id: 'a11', name: 'approve', args: { confirmed: true, reason: 'duplicate' } });
assert.equal(answer('a11').ok, true);
assert.deepEqual(calls.at(-1).body.reason, 'duplicate');

// discard by voice
await say({ type: 'draft', draft: { kind: 'new_person', name: 'Test', similar: [], fields: { name: 'Test', kind: 'child', child_age_months: 4, address: null } } });
await say({ type: 'action', id: 'a12', name: 'discard', args: {} });
assert.equal(answer('a12').discarded, true);
assert.equal(document.querySelectorAll('.live-draft').length, 0);

// leaving the screen keeps the session and shows the dock; coming back brings the same thread
await say({ type: 'transcript', role: 'assistant', text: 'Three women are due today.' });
m1.remove();
window.dispatchEvent(new w.Event('hashchange'));
assert.equal(dockHost.hidden, false, 'the dock appears when no screen shows Bolti');
assert.match(dockHost.querySelector('.dock-line').textContent, /Three women are due today/);
assert.equal(ws.readyState, 1, 'the session is still open');
const m2 = document.getElementById('m2');
mountLive(m2, { mode: 'record' });
assert.equal(dockHost.hidden, true);
assert.match(m2.textContent, /Three women are due today/, 'the conversation carried over');

// sign-out stops everything and forgets the conversation
stopBolti();
assert.equal(ws.readyState, 3);
assert.equal(m2.querySelectorAll('.msg').length, 0);
console.log('ok   live actions: screen context, navigation, approve/discard, risky confirmation, dock, sign-out');
process.exit(0);
