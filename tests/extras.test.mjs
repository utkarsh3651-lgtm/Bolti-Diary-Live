// Smoke test for the v2 screens' HTML builders, with no browser: checks they run and render the right pieces.
import assert from 'node:assert/strict';
const store = {};
globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } };
globalThis.document = { documentElement: {}, addEventListener() {} };
globalThis.window = { addEventListener() {}, dispatchEvent() {} };
globalThis.indexedDB = {};
const { init, profileExtras, extraText } = await import('../web/js/extras.js');
const { setLang } = await import('../web/js/i18n.js');

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
init({ esc, icon: (n) => `<i:${n}>`, fmtDate: (iso) => String(iso).slice(0, 10), toast() {}, render() {}, go() {}, waLink: () => '#' });

const card = [
  { code: 'bcg', name: { en: 'BCG', hi: 'बीसीजी' }, status: 'given', given_on: '2026-09-01', due_on: '2026-09-01' },
  { code: 'penta1', name: { en: 'Pentavalent 1', hi: 'पेंटावेलेंट 1' }, status: 'overdue', due_on: '2026-10-15', given_on: null },
  { code: 'mr1', name: { en: 'MR 1' }, status: 'upcoming', due_on: '2027-06-01', given_on: null },
];
const child = { id: 'b1', kind: 'child', consent_at: null, vaccines: { card, summary: { given: 1, due: 0, overdue: 1, total: 3 } } };

let html = profileExtras(child, true);
assert.match(html, /Vaccination card/);
assert.match(html, /1 of 3 doses given/);
assert.match(html, /data-x="vac-give" data-code="penta1"/, 'an overdue dose can be marked given');
assert.match(html, /data-x="vac-undo" data-code="bcg"/, 'a given dose can be undone');
assert.doesNotMatch(html, /data-x="vac-give" data-code="mr1"/, 'a dose that is not due yet has no give button');
assert.match(html, /data-x="erase"/);
assert.match(html, /No family consent recorded/);

html = profileExtras({ ...child, consent_at: '2026-12-01' }, true);
assert.match(html, /Family has agreed to be contacted/);
assert.match(html, /data-given="0"/);

// a supervisor sees the card but none of the buttons that change records
html = profileExtras(child, false);
assert.match(html, /Vaccination card/);
assert.doesNotMatch(html, /data-x="(vac-give|vac-undo|erase|consent)"/);

assert.match(profileExtras({ id: 'p', kind: 'pregnant' }, true), /data-x="delivery"/);
assert.doesNotMatch(profileExtras({ id: 'p', kind: 'pregnant' }, false), /data-x="delivery"/);
assert.match(profileExtras({ id: 'p', kind: 'postnatal', delivered_on: '2026-12-03' }, true), /After delivery/);

// names and labels follow the language, and fall back to English
setLang('hi');
assert.match(profileExtras(child, true), /बीसीजी/);
assert.equal(extraText('vac_title'), 'टीकाकरण कार्ड');
setLang('te');
assert.equal(extraText('vac_title'), 'టీకా కార్డు');
assert.equal(extraText('imp_sub').slice(0, 6), 'Take a', 'untranslated text falls back to English');
setLang('bn');
assert.equal(extraText('vil_title'), 'গ্রাম');

// every language has the same placeholders as English wherever it has a translation
const en = { vac_summary: ['given', 'total'], vac_on: ['date'], erase_title: ['name'], imp_rows: ['n'], dig_days: ['n'], aud_more: ['n'] };
for (const lang of ['hi', 'mr', 'bn', 'te']) {
  setLang(lang);
  for (const [k, vars] of Object.entries(en)) {
    const out = extraText(k, Object.fromEntries(vars.map((v) => [v, 'ZZ'])));
    assert.doesNotMatch(out, /\{\w+\}/, `${lang}.${k} has an unfilled placeholder`);
  }
}
console.log('ok   extras screens');
