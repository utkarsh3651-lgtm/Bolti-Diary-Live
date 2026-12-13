// Cards float above every screen, and fields can be added and removed by voice or by tap before saving.
// Needs jsdom (not a dependency of the app): skips with a note if it is missing.
// Run with: node tests/live_cards.test.mjs
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

let JSDOM;
try { ({ JSDOM } = await import('jsdom')); } catch {
  try { ({ JSDOM } = createRequire('/tmp/jt/package.json')('jsdom')); } catch { console.log('skip  live cards (jsdom not installed)'); process.exit(0); }
}
const dom = new JSDOM('<!doctype html><main id="view"></main><div id="boltiDock" hidden></div><div id="m1"></div>', { url: 'https://bolti.test/#/home' });
const w = dom.window;
Object.assign(globalThis, { window: w, document: w.document, localStorage: w.localStorage, location: w.location, history: w.history,
  Event: w.Event, CustomEvent: w.CustomEvent, getComputedStyle: w.getComputedStyle.bind(w), indexedDB: {} });
localStorage.setItem('bolti.token', 'tok');
const calls = [];
globalThis.fetch = async (path, opts = {}) => {
  calls.push({ path, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null });
  return { ok: true, status: 200, statusText: 'OK', json: async () => ({ risk: { level: 'none' } }) };
};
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

const { initLive, mountDock, mountLive } = await import('../web/js/live.js');
initLive({});
const dockHost = document.getElementById('boltiDock');
mountDock(dockHost);
const m1 = document.getElementById('m1');
mountLive(m1, { mode: 'record' });
m1.querySelector('.live-orb').click();
await new Promise((r) => setTimeout(r, 20));
const ws = FakeWS.last;
ws.onmessage({ data: JSON.stringify({ type: 'ready' }) });
let n = 0;
const say = async (msg) => { ws.onmessage({ data: JSON.stringify(msg) }); await new Promise((r) => setTimeout(r, 30)); };
const act = async (name, args = {}) => { const id = `e${++n}`; await say({ type: 'action', id, name, args }); return ws.sent.filter((x) => x.type === 'action_result' && x.id === id).pop().result; };
const floating = () => document.getElementById('boltiCards');
const lines = () => [...floating().querySelectorAll('.live-draft-body li')].map((li) => li.textContent.replace('×', '').trim());
const save = () => [...floating().querySelectorAll('.live-draft-actions button')].pop();

// ---- the card floats in the page, not in the thread
await say({ type: 'draft', draft: { kind: 'visit', name: 'Rekha', is_new: false, beneficiary_id: 'b_rekha', risk: 'watch', reasons: [{ en: 'High BP' }],
  fields: { patient_name: 'Rekha', systolic: 150, diastolic: 95, hemoglobin: 9.5, weight_kg: 58, symptoms: ['headache'], medicines: [{ name: 'Iron', quantity: 30 }] },
  symptoms: [{ en: 'Headache' }], vaccines: [] } });
assert.equal(floating().querySelectorAll('.live-draft').length, 1, 'the card floats above the screen');
assert.equal(m1.querySelectorAll('.live-draft').length, 0, 'and is not in the thread');
assert.ok(lines().includes('Hb: 9.5') || lines().some((l) => /9\.5/.test(l)));
assert.equal(floating().querySelector('.live-risk').hidden, false);

// ---- voice: change a value, add, remove
let r = await act('card_set', { field: 'hemoglobin', value: '10.5' });
assert.equal(r.ok, true);
assert.ok(lines().some((l) => /10\.5/.test(l)) && !lines().some((l) => /9\.5/.test(l)));
assert.equal(floating().querySelector('.live-risk').hidden, true, 'the old risk label is hidden once the card is edited');
assert.equal(floating().querySelector('.live-draft-note:not([hidden])') !== null, true, 'a note says the risk is checked again on save');
r = await act('card_set', { field: 'muac_cm', value: '22' });
assert.ok(lines().some((l) => /22/.test(l)));
r = await act('card_set', { field: 'bp', value: '120/80' });
assert.ok(lines().some((l) => /120\/80/.test(l)));
r = await act('card_set', { field: 'symptom', value: 'fever', label: { en: 'Fever' } });
assert.ok(lines().includes('Fever'));
r = await act('card_set', { field: 'medicine', value: 'Calcium', quantity: 60 });
assert.ok(lines().includes('Calcium: 60'));
r = await act('card_remove', { field: 'weight_kg' });
assert.equal(r.ok, true);
assert.ok(!lines().some((l) => /58/.test(l)));
r = await act('card_remove', { field: 'symptom', value: 'headache' });
assert.ok(!lines().includes('Headache') && lines().includes('Fever'));
r = await act('card_remove', { field: 'medicine', value: 'iron' });
assert.ok(!lines().some((l) => /^Iron/.test(l)), 'a medicine is removed by name, ignoring case');
r = await act('card_remove', { field: 'hemoglobin' });
r = await act('card_remove', { field: 'hemoglobin' });
assert.match(r.error, /not on the card/);
r = await act('card_set', { field: 'hemoglobin', value: '99' });
assert.match(r.error, /range/);
r = await act('card_set', { field: 'bp', value: 'high' });
assert.ok(r.error);

// ---- tap: the x on a line, and the add row
const xs = [...floating().querySelectorAll('.live-line-x')];
assert.ok(xs.length >= 3, 'each field has a remove button');
const before = lines().length;
xs[0].click();
assert.equal(lines().length, before - 1);
const sel = floating().querySelector('.live-addrow select'), inp = floating().querySelector('.live-addrow input');
sel.value = 'weight_kg'; inp.value = '61';
floating().querySelector('.live-addrow .btn').click();
assert.ok(lines().some((l) => /61/.test(l)));
sel.value = 'weight_kg'; inp.value = 'abc';
floating().querySelector('.live-addrow .btn').click();
assert.equal(floating().querySelector('.live-addrow .live-draft-note').hidden, false, 'a bad value is explained');

// ---- save sends exactly what is on the card
r = await act('approve');
assert.equal(r.ok, true, JSON.stringify(r));
const visit = calls.filter((c) => c.path === '/api/visits').pop().body;
assert.equal(visit.fields.weight_kg, 61);
assert.equal(visit.fields.hemoglobin, undefined, 'a removed field is not sent');
assert.equal(visit.fields.headache, undefined);
assert.deepEqual(visit.fields.symptoms, ['fever']);
assert.deepEqual(visit.fields.medicines, [{ name: 'Calcium', quantity: 60 }]);
assert.equal(floating().querySelectorAll('.live-draft').length, 0, 'the card is gone once saved');

// ---- an emptied visit cannot be saved
await say({ type: 'draft', draft: { kind: 'visit', name: 'Sita', is_new: true, risk: 'none', reasons: [], fields: { patient_name: 'Sita', hemoglobin: 11 }, symptoms: [], vaccines: [] } });
assert.equal(save().disabled, false);
await act('card_remove', { field: 'hemoglobin' });
assert.equal(save().disabled, true, 'nothing left to save');
r = await act('approve');
assert.ok(r.error);
await act('card_set', { field: 'weight_kg', value: '50' });
assert.equal(save().disabled, false);
await act('discard');

// ---- a new person card: name, address, months
await say({ type: 'draft', draft: { kind: 'new_person', name: 'Anguri', similar: [], fields: { name: 'Anguri', kind: 'pregnant', pregnancy_months: null, address: null } } });
assert.ok(floating().querySelector('.live-num'), 'the months box is shown when not said');
await act('card_set', { field: 'address', value: 'Ward 4' });
await act('card_set', { field: 'pregnancy_months', value: '5' });
assert.ok(lines().some((l) => /Ward 4/.test(l)) && lines().some((l) => /5/.test(l)));
assert.equal(floating().querySelector('.live-num'), null, 'the months box goes once she has said it');
await act('card_remove', { field: 'address' });
assert.ok(!lines().some((l) => /Ward 4/.test(l)));
r = await act('card_remove', { field: 'pregnancy_months' });
assert.ok(r.error, 'months are changed, not removed');
r = await act('approve');
assert.equal(r.ok, true);
const person = calls.filter((c) => c.path === '/api/beneficiaries').pop().body;
assert.equal(person.pregnancy_months, 5);
assert.ok(!person.address, 'a removed address is not sent');

// ---- other cards cannot be edited
await say({ type: 'draft', draft: { kind: 'archive', beneficiary_id: 'b_x', name: 'Rekha', village: 'Rampur', visits: 1, open_alerts: 0 } });
r = await act('card_set', { field: 'name', value: 'Other' });
assert.match(r.error, /cannot be edited/);
await act('discard');
r = await act('card_set', { field: 'hemoglobin', value: '10' });
assert.match(r.error, /no card is on screen/);

// ---- the card follows her to other screens: the dock sits below it
m1.remove();
window.dispatchEvent(new w.Event('hashchange'));
await say({ type: 'draft', draft: { kind: 'new_person', name: 'Test', similar: [], fields: { name: 'Test', kind: 'child', child_age_months: 4, address: null } } });
assert.equal(floating().querySelectorAll('.live-draft').length, 1);
assert.equal(dockHost.hidden, false);
assert.equal(dockHost.querySelector('.dock-panel').hidden, true, 'the panel stays closed; the card floats on its own');
console.log('ok   live cards: floating, voice and tap edits, save sends what is shown');
process.exit(0);
