import { api, ApiError, decide, persist, queue, refusedItems, saveVisit, state, syncQueue, waitingCount } from './api.js';
import { LANGS, getLang, medicineName, MEDICINE_NAMES, setLang, t } from './i18n.js';
import { evaluate, evaluateWithHistory, loadRules, symptomLabel } from './rules.js';
import { extractLocal } from './extract-local.js';
import { isListening, listen, pickSttEngine, speak, stopListening, stopSpeaking } from './voice.js';
import { initLive, mountDock, mountLive, stopBolti } from './live.js';
import * as extras from './extras.js';

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const icon = (n, cls = '') => `<svg class="ic ${cls}" aria-hidden="true"><use href="/assets/icons.svg#i-${n}"/></svg>`;
const view = () => $('#view');
const locale = () => ({ en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN', bn: 'bn-IN', te: 'te-IN' }[getLang()]);
const fmtDate = (iso, opts = { day: 'numeric', month: 'short' }) => iso ? new Intl.DateTimeFormat(locale(), opts).format(new Date(iso)) : '';
const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
const SEG = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter() : null;
const firstGlyph = (w) => (SEG ? SEG.segment(w)[Symbol.iterator]().next().value?.segment : [...w][0]) || '';
const initials = (name) => (name || '?').replace(/\(.*?\)/g, '').replace(/[^\p{L}\p{M}\s]/gu, '').trim().split(/\s+/).slice(0, 2).map(firstGlyph).join('').toUpperCase() || '?';

function ago(iso) {
  if (!iso) return '';
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return t('just_now');
  if (s < 3600) return t('min_ago', { n: Math.round(s / 60) });
  if (s < 86400) return t('hr_ago', { n: Math.round(s / 3600) });
  const d = Math.round(s / 86400);
  return d === 1 ? t('yesterday') : t('days_ago', { n: d });
}

let toastTimer;
function toast(msg, kind = '') {
  const el = $('#toast');
  el.textContent = msg; el.className = `toast show ${kind}`;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove('show'), 3200);
}

const draft = {
  get() { try { return JSON.parse(sessionStorage.getItem('bolti.draft')); } catch { return null; } },
  set(d) { sessionStorage.setItem('bolti.draft', JSON.stringify(d)); },
  clear() { sessionStorage.removeItem('bolti.draft'); },
};

// ------------------------------------------------------------------ router
const routes = { login: viewLogin, home: viewHome, record: viewRecord, saved: viewSaved, registers: viewRegisters,
  ask: viewAsk, alerts: viewAlerts, import: (q, a) => extras.viewImport(q, a), b: viewProfile, queue: viewSupervisor, workers: viewWorkers, phone: viewPhone, mcp: viewMcp };
export const go = (path) => { if (location.hash === '#/' + path) render(); else location.hash = '/' + path; };
let renderSeq = 0;

async function render() {
  stopListening(); stopSpeaking();
  state.focus = null;  // the person whose page is open; the profile and record screens set it
  const [path, qs] = location.hash.replace(/^#\/?/, '').split('?');
  const [name, ...args] = path.split('/');
  const query = Object.fromEntries(new URLSearchParams(qs || ''));
  if (!state.token && name !== 'login') return go('login');
  const fallback = state.user?.role === 'supervisor' ? 'queue' : 'home';
  const fn = routes[name] || (() => go(state.token ? fallback : 'login'));
  if (state.user?.role === 'supervisor' && ['home', 'record', 'saved', 'ask', 'alerts', 'phone', 'import'].includes(name)) return go('queue');
  if (state.user?.role === 'worker' && ['queue', 'workers'].includes(name)) return go('home');
  document.body.dataset.route = name || 'login';
  renderShell(name);
  const fresh = view().cloneNode(false); // drop listeners from the previous screen
  view().replaceWith(fresh);
  const seq = ++renderSeq;
  try {
    await fn(...args, query, () => seq === renderSeq);
  } catch (e) {
    console.error(e);
    if (seq === renderSeq) view().innerHTML = `<div class="empty">${icon('triangle-alert')}<p>${esc(e.status === 0 ? t('offline_action') : e.message || t('error_generic'))}</p><button class="btn ghost" onclick="location.reload()">${icon('refresh-cw')} ${t('back_home')}</button></div>`;
  }
  view().focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', render);

// ------------------------------------------------------------------ shell
function renderShell(route) {
  const signedIn = !!state.token;
  $('#topbar').hidden = !signedIn;
  // The general Speak screen (#/record) keeps the bottom nav; a visit opened from a profile (#/record/<id>) does not.
  $('#nav').hidden = !signedIn || (route === 'record' && location.hash.slice(2).includes('/')) || ['saved', 'phone', 'mcp'].includes(route);
  if (!signedIn) return;
  const sup = state.user.role === 'supervisor';
  const items = sup
    ? [['queue', 'bell-ring', t('nav_queue')], ['workers', 'users', t('nav_people')], ['registers', 'clipboard-list', t('nav_registers')]]
    : [['home', 'house', t('nav_home')], ['registers', 'clipboard-list', t('nav_registers')], ['record', 'mic', t('nav_record')], ['ask', 'message-circle-question', t('nav_ask')], ['alerts', 'bell-ring', t('nav_alerts')]];
  $('#nav').className = `nav ${sup ? 'sup' : ''}`;
  $('#nav').innerHTML = items.map(([r, ic, label]) => r === 'record'
    ? `<a class="nav-mic" href="#/record?auto=1" aria-label="${esc(label)}"><span class="mic-disc">${icon('mic')}</span><span>${esc(label)}</span></a>`
    : `<a class="nav-item ${route === r ? 'active' : ''}" href="#/${r}" ${route === r ? 'aria-current="page"' : ''}>${icon(ic)}<span>${esc(label)}</span></a>`).join('');
  $('#langBtn').textContent = { en: 'EN', hi: 'हिं', mr: 'मरा', bn: 'বাং', te: 'తెలు' }[getLang()];
  updateNet();
}

async function updateNet() {
  const chip = $('#netChip');
  if (!chip || !state.user) return;
  const pending = state.user.role === 'worker' ? await waitingCount().catch(() => 0) : 0;
  const online = navigator.onLine;
  chip.className = `net ${online ? 'on' : 'off'} ${pending ? 'pending' : ''}`;
  chip.innerHTML = `${icon(online ? (pending ? 'cloud-upload' : 'wifi') : 'wifi-off')}<span>${pending ? t('pending', { n: pending }) : online ? t('online') : t('offline')}</span>`;
}
window.addEventListener('online', () => { updateNet(); syncQueue(); });
window.addEventListener('offline', updateNet);
window.addEventListener('bolti:queue', (e) => { updateNet(); if (e.detail.sent) toast(t('synced', { n: e.detail.sent }), 'ok'); if (['home', 'registers'].includes(document.body.dataset.route)) render(); });
window.addEventListener('bolti:signed-out', () => signOut());

function signOut() {
  stopListening(); stopSpeaking(); stopBolti();
  state.token = null; state.user = null; persist(); draft.clear();
  closeSheet(); go('login');
}

// ------------------------------------------------------------------ sheet (bottom drawer)
function openSheet(html, onMount) {
  const sheet = $('#sheet');
  sheet.innerHTML = `<div class="sheet-backdrop" data-close></div><div class="sheet-panel" role="dialog" aria-modal="true"><div class="sheet-grip"></div>${html}</div>`;
  sheet.hidden = false;
  requestAnimationFrame(() => sheet.classList.add('open'));
  sheet.onclick = (e) => { if (e.target.closest('[data-close]')) closeSheet(); };
  onMount?.($('.sheet-panel', sheet));
  $('.sheet-panel input, .sheet-panel button:not([data-close])', sheet)?.focus();
}
function closeSheet() {
  const sheet = $('#sheet');
  sheet.classList.remove('open');
  setTimeout(() => { sheet.hidden = true; sheet.innerHTML = ''; }, 200);
}
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#sheet').hidden) closeSheet(); });
window.addEventListener('hashchange', () => { if (!$('#sheet').hidden) closeSheet(); });

function openSettings() {
  const s = state.settings, h = state.health;
  const seg = (name, value, opts) => `<div class="seg" role="radiogroup">${opts.map(([v, l]) => `<button role="radio" aria-checked="${value === v}" class="${value === v ? 'on' : ''}" data-set="${name}" data-val="${v}">${esc(l)}</button>`).join('')}</div>`;
  openSheet(`
    <h2 class="sheet-title">${t('settings')}</h2>
    <div class="set-row"><label>${t('language')}</label>${seg('lang', getLang(), LANGS)}</div>
    <label class="toggle"><input type="checkbox" data-toggle="autoReadback" ${s.autoReadback ? 'checked' : ''}><span>${t('auto_readback')}</span></label>
    <label class="toggle"><input type="checkbox" data-toggle="voiceConfirm" ${s.voiceConfirm ? 'checked' : ''}><span>${t('voice_confirm')}</span></label>
    <label class="toggle"><input type="checkbox" data-toggle="voiceOnly" ${s.voiceOnly ? 'checked' : ''}><span>${t('voice_only')}</span></label>
    <p class="ai-status ${h?.ai ? 'on' : ''}">${icon(h?.ai ? 'sparkles' : 'shield-check')} ${esc(h?.ai ? t('ai_on', { model: h.model }) : t('ai_off'))}</p>
    <p class="fine">${t('safety')}</p>
    <div class="sheet-actions">
      ${state.user?.role === 'worker' ? `<button class="btn ghost" data-act="import">${icon('cloud-upload')} ${extras.extraText('import_btn')}</button>` : ''}
      <button class="btn ghost" data-act="pin">${icon('shield-check')} ${extras.extraText('change_pin')}</button>
      ${h?.demo ? `<button class="btn ghost" data-act="reset">${icon('refresh-cw')} ${t('reset_demo')}</button>` : ''}
      <button class="btn ghost danger-text" data-act="signout">${icon('log-out')} ${t('sign_out')}</button>
    </div>`, (panel) => {
    panel.addEventListener('click', async (e) => {
      const b = e.target.closest('[data-set]');
      if (b) {
        if (b.dataset.set === 'lang') { state.lang = b.dataset.val; setLang(state.lang); localStorage.setItem('bolti.lang.chosen', '1'); }
        else state.settings[b.dataset.set] = b.dataset.val;
        persist(); closeSheet(); render(); return;
      }
      const act = e.target.closest('[data-act]')?.dataset.act;
      if (act === 'signout') signOut();
      if (act === 'import') { closeSheet(); go('import'); }
      if (act === 'pin') { closeSheet(); setTimeout(() => extras.openChangePin(), 220); }
      if (act === 'reset') { await api('/api/demo/reset', { method: 'POST' }); closeSheet(); toast(t('reset_done'), 'ok'); render(); }
    });
    panel.addEventListener('change', (e) => { const k = e.target.dataset.toggle; if (k) { state.settings[k] = e.target.checked; persist(); } });
  });
}

function openLanguage() {
  openSheet(`<h2 class="sheet-title">${t('language')}</h2><div class="lang-list">${LANGS.map(([v, l]) => `<button class="lang-opt ${getLang() === v ? 'on' : ''}" data-lang="${v}"><span>${l}</span>${getLang() === v ? icon('check') : ''}</button>`).join('')}</div>`, (p) => {
    p.addEventListener('click', (e) => { const b = e.target.closest('[data-lang]'); if (!b) return; state.lang = b.dataset.lang; setLang(state.lang); localStorage.setItem('bolti.lang.chosen', '1'); persist(); closeSheet(); render(); });
  });
}

// ------------------------------------------------------------------ login
async function viewLogin(query, alive) {
  let users = [];
  try { users = await api('/api/login-options'); } catch { users = []; }
  if (!alive()) return;
  view().innerHTML = `
    <section class="login">
      <div class="login-brand">
        <div class="logo-mark">${icon('mic')}</div>
        <h1>${t('app_name')}</h1>
        <p>${t('tagline')}</p>
      </div>
      <div class="login-langs">${LANGS.map(([v, l]) => `<button class="${getLang() === v ? 'on' : ''}" data-lang="${v}">${l}</button>`).join('')}</div>
      <h2 class="login-q">${t('login_title')}</h2>
      <div class="people">${users.map((u) => `
        <button class="person" data-user="${esc(u.id)}" data-pin="${esc(u.demo_pin || '')}">
          <span class="avatar ${u.role}">${esc(initials(u.name))}</span>
          <span class="person-text"><strong>${esc(u.name)}</strong><span>${esc(u.role === 'supervisor' ? t('role_supervisor') : t('role_worker'))} · ${esc(u.village)}</span></span>
          ${icon('chevron-right', 'muted')}
        </button>`).join('') || `<p class="empty">${t('offline_action')}</p>`}
      </div>
      ${(() => { const w = users.find((u) => u.role !== 'supervisor' && u.demo_pin); return w ? `<p class="login-hint">${esc(t('login_hint', { name: w.name, pin: w.demo_pin }))}</p>` : ''; })()}
    </section>`;
  view().addEventListener('click', (e) => {
    const l = e.target.closest('[data-lang]');
    if (l) { state.lang = l.dataset.lang; setLang(state.lang); localStorage.setItem('bolti.lang.chosen', '1'); persist(); render(); return; }
    const p = e.target.closest('[data-user]');
    if (p) pinSheet(users.find((u) => u.id === p.dataset.user));
  });
}

function pinSheet(user) {
  let pin = '';
  openSheet(`
    <div class="pin-head"><span class="avatar ${user.role} lg">${esc(initials(user.name))}</span><h2 class="sheet-title">${esc(user.name)}</h2><p>${t('login_pin')}</p></div>
    <div class="pin-dots" aria-live="polite">${'<i></i>'.repeat(4)}</div>
    <p class="pin-err" role="alert"></p>
    <div class="pinpad">${[1, 2, 3, 4, 5, 6, 7, 8, 9, '', 0, '⌫'].map((k) => k === '' ? '<span></span>' : `<button data-k="${k}" aria-label="${k === '⌫' ? 'Delete' : k}">${k}</button>`).join('')}</div>
    ${user.demo_pin ? `<button class="demo-pin" data-fill="${esc(user.demo_pin)}">${t('demo_pin', { pin: user.demo_pin })}</button>` : ''}`, (panel) => {
    const dots = () => $$('.pin-dots i', panel).forEach((d, i) => d.classList.toggle('on', i < pin.length));
    const submit = async () => {
      try {
        const res = await api('/api/login', { method: 'POST', json: { user_id: user.id, pin } });
        state.token = res.token; state.user = res.user;
        if (!localStorage.getItem('bolti.lang.chosen') && res.user.language) { state.lang = res.user.language.slice(0, 2); setLang(state.lang); }
        persist(); closeSheet(); syncQueue();
        go(res.user.role === 'supervisor' ? 'queue' : 'home');
        if (res.must_change_pin) setTimeout(() => extras.openChangePin(true), 500);
      } catch (e) {
        pin = ''; dots(); $('.pin-err', panel).textContent = e.status === 0 ? t('offline_action') : t('wrong_pin');
        $('.pin-dots', panel).classList.add('shake'); setTimeout(() => $('.pin-dots', panel)?.classList.remove('shake'), 400);
      }
    };
    const press = (k) => { if (k === '⌫') pin = pin.slice(0, -1); else if (pin.length < 4) pin += k; dots(); if (pin.length === 4) submit(); };
    panel.addEventListener('click', (e) => {
      const k = e.target.closest('[data-k]')?.dataset.k; if (k !== undefined) press(k);
      const f = e.target.closest('[data-fill]'); if (f) { pin = f.dataset.fill; dots(); submit(); }
    });
    panel.addEventListener('keydown', (e) => { if (/^\d$/.test(e.key)) press(e.key); if (e.key === 'Backspace') press('⌫'); });
  });
}

// ------------------------------------------------------------------ worker home + briefing
function greeting(name) {
  const h = new Date().getHours();
  return t(h < 12 ? 'greet_morning' : h < 17 ? 'greet_afternoon' : 'greet_evening', { name: name.split(' ')[0] });
}
function reasonText(d) {
  if (d.reason === 'referral_followup') return t('reason_referral_followup');
  if (d.reason === 'vaccine_due') return extras.extraText('vac_due');
  if (d.reason === 'vaccine_overdue') return extras.extraText('vac_overdue');
  if (d.reason === 'postnatal_due') return extras.extraText('postnatal_title');
  if (!d.last_visit) return t('reason_first');
  return d.reason === 'overdue' ? t('reason_overdue', { n: d.days_overdue }) : t('reason_due');
}
// ------------------------------------------------------------------ WhatsApp alerts (one tap, sent from the worker's own WhatsApp)
const waLink = (phone, text) => `https://wa.me/${String(phone || '').replace(/\D/g, '')}?text=${encodeURIComponent(text)}`;
const reasonsIn = (reasons, lang) => (reasons || []).filter((r) => r.level === 'refer').map((r) => r.text?.[lang] || r.text?.en).join(', ');
const shortTime = (iso) => new Date(iso || Date.now()).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
function waButton(phone, text, label) {
  if (!phone) return '';
  return `<a class="btn wa" href="${esc(waLink(phone, text))}" target="_blank" rel="noopener">${icon('message-circle')} ${esc(label)}</a>`;
}
function familyMsg({ name, reasons, phc }) {
  return t('wa_family_msg', { worker: state.user.name, village: state.user.village || '', name, reasons: reasonsIn(reasons, getLang()), phc: phc || 'PHC' });
}
function supervisorMsg({ name, months, village, reasons, when, bid }) {
  return [
    '🔴 Bolti Diary: same-day PHC referral',
    `Patient: ${name}${months ? `, ${months} months pregnant` : ''}${village ? `, ${village}` : ''}`,
    `Danger signs: ${reasonsIn(reasons, 'en')}`,
    `Raised by: ${state.user.name} (${state.user.village || ''}), ${shortTime(when)}`,
    'Action: please confirm she reaches the PHC today.',
    `Case: ${location.origin}/#/b/${bid}`,
  ].join('\n');
}
function workerMsg({ name, reasons, worker }) {
  return `Bolti Diary: ${worker ? worker.split(' ')[0] + ', ' : ''}please confirm ${name} has reached ${state.user.village || 'the PHC'} today. Danger signs: ${reasonsIn(reasons, 'en')}. Reply with an update.`;
}

function gapText(g) {
  if (g.code === 'bp_rising') return g.text?.[getLang()] || g.text?.en;
  return t('gap_' + g.code, { have: g.have, need: g.need });
}
function gapIcon(code) { return { bp_rising: 'activity', anc: 'calendar-check', ifa: 'pill', bp_missing: 'heart-pulse' }[code] || 'clock'; }

function riskReasons(reasons, level = 'refer') {
  return (reasons || []).filter((r) => !level || r.level === level).map((r) => r.text?.[getLang()] || r.text?.en).join(', ');
}

// Items the server refused (or a similar name, or a changed record). The worker decides; nothing is dropped silently.
function refusedCard(items) {
  if (!items.length) return '';
  const label = (it) => it.label || it.fields?.patient_name || '—';
  const reasonKey = (it) => (['conflict', 'similar'].includes(it.reason) ? it.reason : 'refused');
  return `<section class="block refused">
    <h2 class="block-title danger">${icon('triangle-alert')} ${esc(t('refused_title', { n: items.length }))}</h2>
    ${items.map((it) => `<div class="refused-item" data-cid="${esc(it.client_id)}" data-store="${it.store}">
      <b>${esc(label(it))}</b>
      <p class="note">${esc(t('refused_' + reasonKey(it)))}</p>
      ${it.reason === 'conflict' && it.conflicts?.[0] ? `<p class="note">${esc(t('refused_now', { v: it.conflicts[0].current || t('draft_not_recorded') }))}</p>` : ''}
      <div class="refused-actions">
        ${it.reason === 'conflict' ? `<button class="btn small" data-act="keep_mine">${esc(t('act_keep_mine'))}</button><button class="btn ghost small" data-act="use_theirs">${esc(t('act_use_theirs'))}</button>` : ''}
        ${it.reason === 'similar' ? `<button class="btn small" data-act="keep_new">${esc(t('act_keep_new'))}</button>` : ''}
        ${it.reason !== 'conflict' && it.reason !== 'similar' ? `<button class="btn small" data-act="retry">${esc(t('act_retry'))}</button>` : ''}
        <button class="btn ghost small" data-act="discard">${esc(t('act_discard'))}</button>
      </div></div>`).join('')}
  </section>`;
}

document.addEventListener('click', async (e) => {
  const b = e.target.closest('.refused-item [data-act]');
  if (!b) return;
  const card = b.closest('.refused-item');
  const item = (await refusedItems().catch(() => [])).find((x) => x.client_id === card.dataset.cid && x.store === card.dataset.store);
  if (item) {
    b.disabled = true;
    await decide(item, b.dataset.act);
    if (b.dataset.act !== 'discard' && b.dataset.act !== 'use_theirs') syncQueue();
  }
  render();
});

async function viewHome(query, alive) {
  const data = await api('/api/home', { cache: true });
  if (!alive()) return;
  const pending = (await queue.all().catch(() => [])).filter((v) => v.status !== 'rejected');
  const refused = state.user.role === 'worker' ? await refusedItems().catch(() => []) : [];
  const s = data.stats;
  view().innerHTML = `
    <section class="hello">
      <p class="date">${esc(fmtDate(new Date().toISOString(), { weekday: 'long', day: 'numeric', month: 'long' }))}</p>
      <h1>${esc(greeting(state.user.name))}</h1>
      <div class="tally">
        <a href="#/registers/home_visit"><b>${s.visits_today + pending.length}</b><span>${t('stats_visits')}</span></a>
        <a href="#due"><b>${s.due_today}</b><span>${t('stats_due')}</span></a>
        <a href="#/alerts" class="${s.active_alerts ? 'hot' : ''}"><b>${s.active_alerts}</b><span>${t('stats_alerts')}</span></a>
      </div>
    </section>

    <section class="saved-time" aria-live="polite">
      ${icon('clock')}
      <div><strong>${s.minutes_saved_today > 0 ? t('ts_today', { n: s.minutes_saved_today }) : t('ts_none')}</strong>
        <span>${s.entries_today > 0 ? t('ts_lines', { n: s.entries_today }) + ' · ' : ''}${s.minutes_saved_week > 0 ? t('ts_week', { n: s.minutes_saved_week }) : ''}</span>
        <small>${t('ts_model', { a: state.health?.time_model?.min_per_entry ?? 3, b: state.health?.time_model?.spoken_min_per_visit ?? 1 })}</small></div>
    </section>

    <section class="briefing" id="briefing">
      <button class="play" id="playBriefing" aria-label="${t('play_briefing')}">${icon('play')}</button>
      <div class="briefing-body">
        <h2>${icon('sun')} ${t('briefing_title')}</h2>
        <p id="briefingText" class="loading">${t('briefing_loading')}</p>
      </div>
    </section>

    ${data.alerts.length ? `<section class="block">
      <h2 class="block-title danger">${icon('triangle-alert')} ${t('urgent_title')}</h2>
      ${groupByWoman(data.alerts).map(([a]) => `<a class="row urgent" href="#/b/${a.beneficiary_id}">
        <span class="avatar">${esc(initials(a.beneficiary_name))}</span>
        <span class="row-text"><strong>${esc(a.beneficiary_name)}</strong><span>${esc(riskReasons(a.reasons))}</span></span>
        <span class="pill ${a.status}">${t('status_' + a.status)}</span></a>`).join('')}
    </section>` : ''}

    <section class="block" id="due">
      <h2 class="block-title">${icon('calendar-check')} ${t('due_today')}</h2>
      ${data.due.length ? data.due.map((d) => `<div class="row">
        <a class="row-link" href="#/b/${d.beneficiary.id}">
          <span class="avatar ${d.beneficiary.kind}">${esc(initials(d.beneficiary.name))}</span>
          <span class="row-text"><strong>${esc(d.beneficiary.name)}</strong><span>${esc(reasonText(d))}${d.beneficiary.current_months ? ' · ' + t('months_val', { n: Math.floor(d.beneficiary.current_months) }) : ''}</span></span>
        </a>
        <a class="mini-mic" href="#/record/${d.beneficiary.id}?auto=1" aria-label="${esc(t('rec_for', { name: d.beneficiary.name }))}">${icon('mic')}</a>
      </div>`).join('') : `<p class="empty-line">${t('none_due')}</p>`}
    </section>

    ${(data.care_gaps || []).length ? `<section class="block">
      <h2 class="block-title watch">${icon('activity')} ${t('gaps_title')}</h2>
      ${data.care_gaps.map((g) => `<a class="row gap-row" href="#/b/${g.beneficiary.id}">
        <span class="avatar ${g.beneficiary.kind}">${esc(initials(g.beneficiary.name))}</span>
        <span class="row-text"><strong>${esc(g.beneficiary.name)}</strong>${g.gaps.map((x) => `<span class="gap ${x.code}">${icon(gapIcon(x.code), 'tiny')} ${esc(gapText(x))}</span>`).join('')}</span>
        ${icon('chevron-right', 'muted')}</a>`).join('')}
    </section>` : ''}

    <a class="phone-link" href="#/phone">${icon('phone')} <span>${t('phone_link')}</span>${icon('chevron-right', 'muted')}</a>

    <section class="block">
      <h2 class="block-title">${icon('history')} ${t('recent_title')}</h2>
      ${refusedCard(refused)}
      ${pending.map((v) => `<div class="row"><span class="avatar">${esc(initials(v.fields.patient_name))}</span><span class="row-text"><strong>${esc(v.fields.patient_name || '—')}</strong><span>${icon('cloud-upload', 'tiny')} ${t('pending', { n: 1 })}</span></span></div>`).join('')}
      ${data.recent.length || pending.length ? data.recent.map((v) => `<a class="row" href="#/b/${v.beneficiary_id}">
        <span class="avatar">${esc(initials(v.beneficiary_name))}</span>
        <span class="row-text"><strong>${esc(v.beneficiary_name)}</strong><span>${esc(visitLine(v.fields))}</span></span>
        <span class="when">${esc(ago(v.created_at))}${v.risk.level !== 'none' ? `<i class="dot ${v.risk.level}"></i>` : ''}</span></a>`).join('') : `<p class="empty-line">${t('no_recent')}</p>`}
    </section>`;

  api('/api/beneficiaries', { cache: true }).catch(() => {}); // for offline name matching
  let briefingText = '';
  const playBtn = $('#playBriefing');
  playBtn.onclick = async () => {
    if (playBtn.classList.contains('playing')) { stopSpeaking(); return; }
    playBtn.classList.add('playing'); playBtn.innerHTML = icon('pause');
    await speak(briefingText || $('#briefingText').textContent, getLang());
    playBtn.classList.remove('playing'); playBtn.innerHTML = icon('play');
  };
  api(`/api/briefing?lang=${getLang()}`).then((b) => {
    if (!alive()) return;
    briefingText = b.text;
    const el = $('#briefingText'); el.classList.remove('loading'); el.textContent = b.text;
    el.onclick = () => el.classList.toggle('open'); // long summaries show four lines; tap to read all
  }).catch(() => {
    if (!alive()) return;
    const el = $('#briefingText'); el.classList.remove('loading');
    el.textContent = `${greeting(state.user.name)}. ${data.due.length ? t('due_today') + ': ' + data.due.map((d) => d.beneficiary.name).join(', ') : t('none_due')}`;
  });
}

function visitLine(f) {
  const parts = [];
  if (f.pregnancy_months) parts.push(t('months_val', { n: f.pregnancy_months }));
  if (f.systolic) parts.push(`${t('col_bp')} ${f.systolic}/${f.diastolic}`);
  if (f.hemoglobin) parts.push(`Hb ${f.hemoglobin}`);
  if (f.muac_cm) parts.push(`MUAC ${f.muac_cm}`);
  if (f.weight_kg) parts.push(t('kg_val', { n: f.weight_kg }));
  (f.symptoms || []).slice(0, 2).forEach((c) => parts.push(symptomLabel(c, getLang())));
  return parts.join(' · ') || t('type_other');
}

// ------------------------------------------------------------------ record
function micMarkup() {
  return `<div class="mic-stage" id="micStage" data-state="idle">
      <div class="mic-ring" id="micRing"></div>
      <button class="mic-big" id="micBtn" aria-label="${t('rec_tap_speak')}">${icon('mic', 'mic-on')}${icon('square', 'mic-stop')}</button>
    </div>
    <p class="mic-state" id="micState" aria-live="polite">${t('rec_tap_speak')}</p>`;
}

function bindMic({ onText, onFinal, short = false }) {
  const btn = $('#micBtn'), stage = $('#micStage'), label = $('#micState'), ring = $('#micRing');
  const setState = (s) => {
    stage.dataset.state = s;
    label.textContent = { idle: t('rec_tap_speak'), listening: t('rec_listening'), processing: t('rec_processing') }[s] || '';
    btn.setAttribute('aria-label', s === 'listening' ? t('rec_tap_stop') : t('rec_tap_speak'));
  };
  const start = async () => {
    if (isListening()) { stopListening(); return; }
    stopSpeaking();
    try {
      const text = await listen({ lang: getLang(), short, onState: setState, onInterim: (x) => onText?.(x),
        onLevel: (l) => { ring.style.setProperty('--lvl', l.toFixed(3)); } });
      setState('idle');
      if (text) onFinal?.(text); else toast(t('heard_nothing'));
    } catch (e) {
      setState('idle');
      toast(e.code === 'not-allowed' ? t('mic_denied') : e.code === 'no-stt' ? t('no_stt') : t('stt_failed'), 'warn');
      if (e.code === 'no-stt' || e.code === 'not-allowed') { const w = $('#noteWrap'); if (w) w.hidden = false; const g = $('#goBtn'); if (g) g.hidden = false; $('#showType')?.setAttribute('hidden', ''); $('#note')?.focus(); }
    }
  };
  btn.onclick = start;
  return { start, setState };
}

async function findLocalMatch(fields) {
  try {
    const r = await api('/api/match', { method: 'POST', json: { name: fields.patient_name, name_latin: fields.patient_name_latin } });
    return r.match ? { ...r.match, history: r.history || [] } : null;
  }
  catch {
    const list = (await api('/api/beneficiaries', { cache: true }).catch(() => [])) || [];
    const keys = [fields.patient_name, fields.patient_name_latin].filter(Boolean).map((x) => x.toLowerCase().split(/\s+/)[0]);
    const hits = (Array.isArray(list) ? list : []).filter((b) => keys.includes(b.name.toLowerCase().split(/\s+/)[0]) || keys.includes((b.name_latin || '').toLowerCase().split(/\s+/)[0]));
    return hits.length === 1 ? { id: hits[0].id, name: hits[0].name, current_months: hits[0].current_months, last_visit_at: hits[0].last_visit_at } : null;
  }
}

/** Understand step: Gemini via the ADK agent when online, on-phone rules otherwise. */
async function understand(transcript, previous = null, base = {}) {
  await loadRules();
  try {
    const res = await api('/api/extract', { method: 'POST', json: { transcript, lang: getLang(), previous: previous?.fields || null } });
    return { ...base, transcript: previous ? `${previous.transcript} / ${transcript}` : transcript, fields: res.fields, risk: res.risk,
      match: base.forced_match || res.match || previous?.match || null, source: 'gemini' };
  } catch (e) {
    if (e.status && e.status !== 503) throw e;
    let fields = extractLocal(transcript);
    if (previous) {
      const merged = { ...previous.fields };
      for (const [k, v] of Object.entries(fields)) {
        if (k === 'patient_name' && previous.fields.patient_name && !/name|नाम|नाव/i.test(transcript)) continue;
        if (Array.isArray(v) ? v.length : v !== null && v !== undefined) merged[k] = Array.isArray(v) && ['symptoms', 'medicines'].includes(k) && !fields.denied_symptoms.length ? [...new Map([...(merged[k] || []), ...v].map((x) => [JSON.stringify(x), x])).values()] : v;
      }
      merged.symptoms = (merged.symptoms || []).filter((s) => !(fields.denied_symptoms || []).includes(s));
      merged.missing = (previous.fields.missing || []).filter((m) => !({ bp: merged.systolic, name: merged.patient_name, pregnancy_months: merged.pregnancy_months, weight: merged.weight_kg, muac: merged.muac_cm })[m]);
      fields = merged;
    }
    const match = base.forced_match || previous?.match || await findLocalMatch(fields);
    return { ...base, transcript: previous ? `${previous.transcript} / ${transcript}` : transcript, fields, risk: evaluateWithHistory(fields, match?.history || [], match?.kind || fields.beneficiary_type, match?.age_months ?? fields.child_age_months), match, source: 'local' };
  }
}

async function viewRecord(bid, query, alive) {
  if (typeof bid === 'object') { alive = query; query = bid; bid = null; }
  let forced = null;
  if (bid) { try { const b = await api(`/api/beneficiaries/${bid}`); forced = { id: b.id, name: b.name, current_months: b.current_months, last_visit_at: b.last_visit_at }; } catch {} }
  if (!alive()) return;
  if (forced) state.focus = { id: forced.id, name: forced.name };
  draft.clear();
  view().innerHTML = `
    <section class="record">
      <header class="sub-head">${forced ? `<a class="icon-btn" href="#/home" aria-label="${t('back')}">${icon('arrow-left')}</a>` : ''}<h1>${esc(forced ? t('rec_for', { name: forced.name }) : t('speak_title'))}</h1></header>
      <section class="bolti-section" aria-labelledby="boltiTitle">
        <h2 class="bolti-title" id="boltiTitle">${t('bolti_title')}</h2>
        <p class="hint">${t('bolti_hint')}</p>
        <div id="boltiMount" class="live-mount"></div>
      </section>
      <div id="legacyRecord" hidden>
      ${micMarkup()}
      ${state.settings.voiceOnly ? `<p class="voice-hint">${t('voice_hint')}</p><button class="btn ghost small" id="showType" type="button">${icon('keyboard')} ${t('type_instead')}</button>` : ''}
      <div class="note-wrap" id="noteWrap" ${state.settings.voiceOnly ? 'hidden' : ''}>
        <textarea id="note" class="note" rows="4" aria-label="${esc(t('rec_title'))}" aria-describedby="example"></textarea>
        <div class="example" id="example"><span>${t('rec_hint')}</span><q>${esc(t('rec_example'))}</q><small>${icon('keyboard', 'tiny')} ${esc(t('rec_ph'))}</small></div>
      </div>
      <button class="btn primary wide" id="goBtn" disabled>${icon('clipboard-list')} ${t('rec_continue')}</button>
      ${pickSttEngine() === 'none' ? `<p class="engine-note">${esc(t('no_stt'))}</p>` : ''}
      </div>
      <div id="inlineConfirm" class="inline-confirm" hidden></div>
    </section>`;
  // Speak is always Bolti: she talks, Bolti shows a card, and only a tap saves. There is no separate "check before saving"
  // page any more, and nothing here starts a recording on its own. A visit opened from a profile or a due row lands here too.
  // Tapping Speak starts Bolti; the flag is removed from the address so a reload never starts the microphone by itself.
  const auto = query?.auto === '1';
  if (auto) history.replaceState(null, '', `#/record${bid ? '/' + bid : ''}`);
  mountLive($('#boltiMount'), { mode: 'record', auto });
  return;
  const note = $('#note'), goBtn = $('#goBtn'), example = $('#example');
  if (state.settings.voiceOnly) goBtn.hidden = true;
  $('#showType')?.addEventListener('click', () => { $('#noteWrap').hidden = false; goBtn.hidden = false; $('#showType').hidden = true; note.focus(); });
  const sync = () => { goBtn.disabled = !note.value.trim(); example.hidden = !!note.value.trim(); };
  note.addEventListener('input', sync);
  // The confirm card appears on this screen, under the note or Bolti area. Save still needs a tap.
  const showInline = (dr, { autoRead = true } = {}) => {
    stopListening(); stopSpeaking();
    $('#boltiMount')?.closest('.bolti-section')?.setAttribute('hidden', '');
    $('#legacyRecord').hidden = true;
    const host = $('#inlineConfirm');
    host.hidden = false;
    renderConfirm(host, dr, { alive, autoRead, refresh: () => showInline(draft.get() || dr, { autoRead: false }), onRestart: () => render() });
  };
  const run = async () => {
    const text = note.value.trim(); if (!text) return;
    goBtn.disabled = true; goBtn.innerHTML = `<span class="spinner"></span> ${t('rec_understanding')}`;
    try {
      const d = await understand(text, null, { client_id: uid(), lang: getLang(), forced_match: forced, started_at: new Date().toISOString() });
      draft.set(d); showInline(d);
    } catch (e) { toast(e.message || t('error_generic'), 'warn'); goBtn.disabled = false; goBtn.innerHTML = `${icon('clipboard-list')} ${t('rec_continue')}`; }
  };
  goBtn.onclick = run;
  note.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) run(); });
  const mic = bindMic({ onText: (x) => { note.value = x; sync(); }, onFinal: (x) => { note.value = x; sync(); run(); } });
  if (query.auto && pickSttEngine() !== 'none') mic.start(); else if (!state.settings.voiceOnly || pickSttEngine() === 'none') { const w = $('#noteWrap'); if (w) w.hidden = false; goBtn.hidden = false; $('#showType')?.setAttribute('hidden', ''); note.focus(); }
}

// ------------------------------------------------------------------ confirm (Verify step)
const FIELD_ORDER = ['patient_name', 'beneficiary_type', 'pregnancy_months', 'bp', 'weight_kg', 'hemoglobin', 'child_age_months', 'muac_cm', 'symptoms', 'medicines', 'notes'];
const FIELD_LABEL = { patient_name: 'f_name', beneficiary_type: 'f_type', pregnancy_months: 'f_months', bp: 'f_bp', weight_kg: 'f_weight', hemoglobin: 'f_hb', child_age_months: 'f_age', muac_cm: 'f_muac', symptoms: 'f_symptoms', medicines: 'f_medicines', notes: 'f_notes' };

function visibleFields(f) {
  const kind = f.beneficiary_type;
  return FIELD_ORDER.filter((k) => {
    if (['patient_name', 'symptoms', 'medicines'].includes(k)) return true;
    if (k === 'beneficiary_type') return true;
    if (k === 'pregnancy_months') return kind === 'pregnant' || f.pregnancy_months;
    if (k === 'bp') return kind !== 'child' || f.systolic;
    if (k === 'child_age_months' || k === 'muac_cm') return kind === 'child' || f[k];
    return f[k] !== null && f[k] !== undefined && f[k] !== '';
  });
}

function fieldValue(k, f) {
  const ns = `<span class="ns">${t('not_said')}</span>`;
  switch (k) {
    case 'patient_name': return f.patient_name ? esc(f.patient_name) : ns;
    case 'beneficiary_type': return esc(t('type_' + (f.beneficiary_type || 'other')));
    case 'pregnancy_months': return f.pregnancy_months ? esc(t('months_val', { n: f.pregnancy_months })) : ns;
    case 'bp': return f.systolic ? `<span class="num">${f.systolic}<small>/</small>${f.diastolic ?? '?'}</span> <small>mmHg</small>` : ns;
    case 'weight_kg': return f.weight_kg ? esc(t('kg_val', { n: f.weight_kg })) : ns;
    case 'hemoglobin': return f.hemoglobin ? `<span class="num">${esc(f.hemoglobin)}</span> <small>g/dL</small>` : ns;
    case 'muac_cm': return f.muac_cm ? `<span class="num">${esc(f.muac_cm)}</span> <small>cm</small>` : ns;
    case 'child_age_months': return f.child_age_months ? esc(t('months_val', { n: f.child_age_months })) : ns;
    case 'symptoms': {
      const has = (f.symptoms || []).map((c) => `<span class="chip ${riskClass(c)}">${esc(symptomLabel(c, getLang()))}</span>`).join('');
      const notes = (f.symptom_notes || []).map((n) => `<span class="chip">${esc(n)}</span>`).join('');
      const den = (f.denied_symptoms || []).map((c) => `<span class="chip denied" title="${esc(t('f_denied'))}">${esc(symptomLabel(c, getLang()))}</span>`).join('');
      return (has + notes + den) || `<span class="ns">${t('none')}</span>`;
    }
    case 'medicines': return (f.medicines || []).map((m) => `<span class="chip med">${esc(medicineName(m.name))}${m.quantity ? ` <b>×${m.quantity}</b>` : ''}</span>`).join('') || `<span class="ns">${t('none')}</span>`;
    case 'notes': return esc(f.notes || '');
  }
  return '';
}
let RULES_CACHE = null;
function riskClass(code) {
  RULES_CACHE ||= JSON.parse(localStorage.getItem('bolti.rules') || 'null');
  if (!RULES_CACHE) return '';
  return RULES_CACHE.refer_today_symptoms.includes(code) ? 'refer' : RULES_CACHE.watch_symptoms.includes(code) ? 'watch' : '';
}

function readbackLines(d) {
  const f = d.fields, L = [];
  const name = d.match?.name || f.patient_name;
  if (name) L.push(['patient_name', t('rb_name', { v: name })]);
  if (f.pregnancy_months) L.push(['pregnancy_months', t('rb_months', { v: f.pregnancy_months })]);
  if (f.child_age_months) L.push(['child_age_months', t('rb_age', { v: f.child_age_months })]);
  if (f.systolic) L.push(['bp', t('rb_bp', { s: f.systolic, d: f.diastolic ?? '' })]);
  if (f.weight_kg) L.push(['weight_kg', t('rb_weight', { v: f.weight_kg })]);
  if (f.hemoglobin) L.push(['hemoglobin', t('rb_hb', { v: f.hemoglobin })]);
  if (f.muac_cm) L.push(['muac_cm', t('rb_muac', { v: f.muac_cm })]);
  const sy = (f.symptoms || []).map((c) => symptomLabel(c, getLang()));
  L.push(['symptoms', sy.length ? t('rb_symptoms', { v: sy.join(', ') }) : t('rb_no_symptoms')]);
  const meds = (f.medicines || []).map((m) => (m.quantity ? `${m.quantity} ` : '') + medicineName(m.name));
  if (meds.length) L.push(['medicines', t('rb_medicines', { v: meds.join(', ') })]);
  if (d.risk.level === 'refer') L.push(['risk', t('rb_refer')]);
  L.push(['end', t('rb_end')]);
  return L;
}

const YES = /^(yes|yeah|yep|ya|haan|han|haa|ha|hā|ho|hoy|correct|right|ok|okay|save|theek|thik|sahi|barobar|हाँ|हां|हा|हो|होय|ठीक|सही|सेव|जी|बरोबर)( (hai|है|आहे|ji|जी|save|सेव|करो|करा|it))*$/i;
const NO = /^(no|nope|nahi|nahin|nai|नहीं|नही|नाही|नको|galat|गलत|चूक|wrong)$/i;
const clean = (s) => s.toLowerCase().replace(/[.,!?।]/g, '').trim();

async function renderConfirm(host, d, { alive, autoRead = false, refresh, onRestart }) {
  if (!d) return;
  await loadRules();
  if (!alive()) return;
  const f = d.fields;
  const missing = (f.missing || []).filter((m) => !(m === 'name' && d.match));
  const question = missing.length ? (d.source === 'gemini' && f.clarifying_question) || t('miss_q_' + missing[0]) : '';
  const lvl = d.risk.level;
  host.innerHTML = `
    <section class="confirm">
      <header class="inline-head"><button class="icon-btn" type="button" data-act="restart" aria-label="${t('back')}">${icon('arrow-left')}</button><h2>${t('confirm_title')}</h2></header>
      ${lvl !== 'none' ? `<div class="risk ${lvl}" role="alert">
        <div class="stamp" aria-hidden="true">${t(lvl === 'refer' ? 'stamp_refer' : 'stamp_watch')}</div>
        <strong>${t(lvl === 'refer' ? 'risk_refer_title' : 'risk_watch_title')}</strong>
        <ul>${d.risk.reasons.filter((r) => lvl === 'watch' || r.level === 'refer').map((r) => `<li>${esc(r.text[getLang()] || r.text.en)}</li>`).join('')}</ul>
      </div>` : ''}
      <div class="who">
        <span class="avatar lg ${f.beneficiary_type || ''}">${esc(initials(d.match?.name || f.patient_name))}</span>
        <div><h2>${esc(d.match?.name || f.patient_name || t('not_said'))}</h2>
        <p>${d.match ? esc(t('existing_ben', { date: d.match.last_visit_at ? fmtDate(d.match.last_visit_at) : '—' })) : esc(t('new_ben'))}</p></div>
      </div>
      ${question ? `<div class="ask-missing"><p>${icon('message-circle-question')} <span>${esc(question)}</span></p><button class="btn small" data-act="answer">${icon('mic')} ${t('answer_voice')}</button></div>` : ''}
      <div class="ledger" role="list">
        ${visibleFields(f).map((k) => `<button class="line" role="listitem" data-field="${k}" aria-label="${esc(t('edit_field', { field: t(FIELD_LABEL[k]) }))}">
          <span class="line-k">${t(FIELD_LABEL[k])}</span><span class="line-v">${fieldValue(k, f)}</span>${icon('pencil', 'line-edit')}</button>`).join('')}
      </div>
      <p class="said">“${esc(d.transcript)}”</p>
      <p class="source ${d.source}">${icon(d.source === 'gemini' ? 'sparkles' : 'shield-check', 'tiny')} ${t(d.source === 'gemini' ? 'ai_extract' : 'offline_extract')}</p>
      <div class="voice-status" id="vstatus" aria-live="polite"></div>
    </section>
    <div class="action-bar">
      <button class="btn round" data-act="readback" aria-label="${t('readback_play')}">${icon('volume-2')}</button>
      <button class="btn round" data-act="change" aria-label="${t('change_voice')}">${icon('mic')}</button>
      <button class="btn primary grow" data-act="save">${icon('check')} ${t('confirm_save')}</button>
    </div>`;

  const status = (html, cls = '') => { const el = host.querySelector('#vstatus'); if (el) { el.className = `voice-status ${cls}`; el.innerHTML = html; } };
  let busy = false;

  const readback = async ({ thenListen = state.settings.voiceConfirm } = {}) => {
    stopListening();
    const lines = readbackLines(d);
    status(`${icon('volume-2', 'pulse')} ${t('speaking')}`);
    const deviceMode = state.settings.tts === 'device' || !state.health?.ai || !navigator.onLine;
    if (deviceMode) {
      for (const [key, text] of lines) {
        if (!alive()) return;
        host.querySelectorAll('.line').forEach((l) => l.classList.toggle('speaking', l.dataset.field === key));
        host.querySelector('.risk')?.classList.toggle('speaking', key === 'risk');
        await speak(text, getLang());
      }
    } else {
      host.querySelector('.ledger')?.classList.add('speaking-all');
      await speak(lines.map((l) => l[1]).join(' '), getLang());
      host.querySelector('.ledger')?.classList.remove('speaking-all');
    }
    host.querySelectorAll('.line.speaking, .risk.speaking').forEach((l) => l.classList.remove('speaking'));
    if (!alive()) return;
    status(`<span class="hint">${icon('mic', 'tiny')} ${t('readback_say')}</span>`);
    if (thenListen) await voiceReply();
  };

  const voiceReply = async (prompt = t('readback_listening')) => {
    if (pickSttEngine() === 'none' || !alive()) return;
    status(`<span class="listening-dot"></span> ${prompt}`, 'listening');
    let heard = '';
    try { heard = await listen({ lang: getLang(), short: true, maxMs: 15000, onInterim: (x) => x && status(`<span class="listening-dot"></span> “${esc(x)}”`, 'listening') }); }
    catch { status(''); return; }
    if (!alive()) return;
    const c = clean(heard);
    if (!c) { status(`<span class="hint">${t('readback_say')}</span>`); return; }
    if (YES.test(c)) return save();
    if (NO.test(c)) return voiceReply(t('readback_say'));
    return correct(heard);
  };

  const correct = async (text) => {
    if (busy) return; busy = true;
    status(`<span class="spinner"></span> ${t('correcting')}`);
    try {
      const nd = await understand(text, d, { client_id: d.client_id, lang: d.lang, forced_match: d.forced_match, started_at: d.started_at });
      draft.set(nd); busy = false; refresh();
    } catch { busy = false; status(''); toast(t('error_generic'), 'warn'); }
  };

  const save = async () => {
    if (busy) return; busy = true;
    stopListening(); stopSpeaking();
    const btn = host.querySelector('[data-act="save"]');
    btn.disabled = true; btn.innerHTML = `<span class="spinner"></span>`;
    const payload = { client_id: d.client_id, transcript: d.transcript, language: { en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN', bn: 'bn-IN', te: 'te-IN' }[d.lang] || 'en-IN',
      fields: d.fields, beneficiary_id: d.match?.id || null, recorded_at: new Date().toISOString(), source: d.source === 'gemini' ? 'voice+gemini' : 'voice+rules' };
    let result;
    try {
      const saved = await saveVisit(payload);
      if (saved.queued) throw Object.assign(new Error('queued'), { status: 0 });
      const v = saved.visit;
      result = { offline: false, name: v.beneficiary_name, registers: v.registers, risk: v.risk, beneficiary_id: v.beneficiary_id,
        phone: v.beneficiary_phone, village: v.village, months: d.fields.pregnancy_months, when: v.created_at, minutes_saved: v.minutes_saved };
    } catch (e) {
      if (e.status && e.status !== 0 && e.status < 500) { busy = false; btn.disabled = false; btn.innerHTML = `${icon('check')} ${t('confirm_save')}`; return toast(e.message, 'warn'); }
      const regs = ['home_visit'];
      if (d.fields.beneficiary_type === 'pregnant' || d.fields.systolic) regs.push('anc');
      if ((d.fields.medicines || []).length) regs.push('medicine');
      if (d.fields.beneficiary_type === 'child' || d.fields.muac_cm) regs.push('child_growth');
      if (d.risk.level === 'refer') regs.push('high_risk');
      const cached = d.match?.id ? ((await api('/api/beneficiaries', { cache: true }).catch(() => [])) || []).find?.((b) => b.id === d.match.id) : null;
      result = { offline: true, name: d.match?.name || d.fields.patient_name, registers: regs, risk: d.risk, beneficiary_id: d.match?.id,
        phone: cached?.phone, village: cached?.village || state.user.village, months: d.fields.pregnancy_months, when: new Date().toISOString(), minutes_saved: Math.max(0, regs.length * (state.health?.time_model?.min_per_entry ?? 3) - (state.health?.time_model?.spoken_min_per_visit ?? 1)) };
    }
    sessionStorage.setItem('bolti.saved', JSON.stringify(result));
    draft.clear();
    go('saved');
  };

  host.onclick = (e) => {
    const line = e.target.closest('[data-field]');
    if (line) { stopListening(); stopSpeaking(); return editField(line.dataset.field, d, refresh); }
    const act = e.target.closest('[data-act]')?.dataset.act;
    if (act === 'restart') { stopListening(); stopSpeaking(); return onRestart?.(); }
    if (act === 'readback') readback({ thenListen: state.settings.voiceConfirm });
    if (act === 'change') { stopSpeaking(); voiceReply(t('readback_say')); }
    if (act === 'answer') { stopSpeaking(); voiceReply(question); }
    if (act === 'save') save();
  };

  if (autoRead && state.settings.autoReadback) setTimeout(() => alive() && readback(), 350);
}

function editField(key, d, onDone) {
  const f = d.fields;
  const num = (name, value, attrs = '') => `<input class="input num-in" type="number" inputmode="decimal" name="${name}" value="${value ?? ''}" ${attrs}>`;
  let body = '';
  switch (key) {
    case 'patient_name': body = `<input class="input" name="patient_name" value="${esc(f.patient_name || '')}" autocomplete="off">`; break;
    case 'beneficiary_type': body = `<div class="seg wrap">${['pregnant', 'child', 'mother', 'other'].map((v) => `<label class="seg-opt"><input type="radio" name="beneficiary_type" value="${v}" ${f.beneficiary_type === v ? 'checked' : ''}><span>${t('type_' + v)}</span></label>`).join('')}</div>`; break;
    case 'pregnancy_months': body = `<div class="month-grid">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map((m) => `<label class="seg-opt"><input type="radio" name="pregnancy_months" value="${m}" ${Number(f.pregnancy_months) === m ? 'checked' : ''}><span>${m}</span></label>`).join('')}</div>`; break;
    case 'bp': body = `<div class="bp-edit">${num('systolic', f.systolic, 'min="60" max="250" aria-label="Systolic"')}<span>/</span>${num('diastolic', f.diastolic, 'min="30" max="160" aria-label="Diastolic"')}<small>mmHg</small></div>`; break;
    case 'weight_kg': case 'hemoglobin': case 'muac_cm': case 'child_age_months': body = num(key, f[key], 'step="0.1" min="0"'); break;
    case 'symptoms': {
      const R = JSON.parse(localStorage.getItem('bolti.rules') || '{}');
      body = `<div class="sym-grid">${Object.keys(R.symptom_codes || {}).filter((c) => c !== 'other').map((c) => `<label class="sym ${riskClass(c)}"><input type="checkbox" name="symptoms" value="${c}" ${(f.symptoms || []).includes(c) ? 'checked' : ''}><span>${esc(symptomLabel(c, getLang()))}</span></label>`).join('')}</div>`;
      break;
    }
    case 'medicines': {
      const meds = [...(f.medicines || [])];
      const names = Object.keys(MEDICINE_NAMES);
      body = `<div class="med-list">${names.map((n) => { const m = meds.find((x) => x.name === n); return `<label class="med-row"><input type="checkbox" name="med" value="${esc(n)}" ${m ? 'checked' : ''}><span>${esc(medicineName(n))}</span><input class="input qty" type="number" inputmode="numeric" min="0" name="qty:${esc(n)}" value="${m?.quantity ?? ''}" placeholder="${t('medicine_qty')}"></label>`; }).join('')}
        ${meds.filter((m) => !names.includes(m.name)).map((m) => `<label class="med-row"><input type="checkbox" name="med" value="${esc(m.name)}" checked><span>${esc(m.name)}</span><input class="input qty" type="number" name="qty:${esc(m.name)}" value="${m.quantity ?? ''}"></label>`).join('')}</div>`;
      break;
    }
    case 'notes': body = `<textarea class="input" name="notes" rows="3">${esc(f.notes || '')}</textarea>`; break;
  }
  openSheet(`<form class="edit-form"><h2 class="sheet-title">${esc(t('edit_field', { field: t(FIELD_LABEL[key]) }))}</h2>${body}
    <div class="sheet-actions"><button type="button" class="btn ghost" data-close>${t('cancel')}</button><button class="btn primary" type="submit">${icon('check')} ${t('save_field')}</button></div></form>`, (panel) => {
    $('form', panel).addEventListener('submit', (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const numOrNull = (v) => (v === null || v === '' ? null : Number(v));
      if (key === 'patient_name') { f.patient_name = fd.get('patient_name').trim() || null; f.patient_name_latin = /^[a-z\s]+$/i.test(f.patient_name || '') ? f.patient_name : f.patient_name_latin; d.match = d.forced_match || null; }
      if (key === 'beneficiary_type') f.beneficiary_type = fd.get('beneficiary_type');
      if (key === 'pregnancy_months') { f.pregnancy_months = numOrNull(fd.get('pregnancy_months')); if (f.pregnancy_months) f.beneficiary_type = 'pregnant'; }
      if (key === 'bp') { f.systolic = numOrNull(fd.get('systolic')); f.diastolic = numOrNull(fd.get('diastolic')); }
      if (['weight_kg', 'hemoglobin', 'muac_cm', 'child_age_months'].includes(key)) f[key] = numOrNull(fd.get(key));
      if (key === 'symptoms') { f.symptoms = fd.getAll('symptoms'); f.denied_symptoms = (f.denied_symptoms || []).filter((c) => !f.symptoms.includes(c)); }
      if (key === 'medicines') f.medicines = fd.getAll('med').map((n) => ({ name: n, quantity: numOrNull(fd.get('qty:' + n)) }));
      if (key === 'notes') f.notes = fd.get('notes').trim() || null;
      f.missing = (f.missing || []).filter((m) => !({ bp: f.systolic, name: f.patient_name, pregnancy_months: f.pregnancy_months, weight: f.weight_kg, muac: f.muac_cm })[m]);
      d.risk = d.source === 'gemini' && d.match ? { ...evaluate(f), reasons: [...evaluate(f).reasons, ...(d.risk.reasons || []).filter((r) => ['bp_rising', 'weight_loss', 'growth_faltering'].includes(r.code))] } : evaluateWithHistory(f, d.match?.history || [], d.match?.kind || f.beneficiary_type, d.match?.age_months ?? f.child_age_months);
      if (d.risk.level === 'none' && d.risk.reasons.length) d.risk.level = 'watch';
      const finish = (match) => { if (match !== undefined && !d.forced_match) d.match = match; draft.set(d); closeSheet(); onDone?.(); };
      if (key === 'patient_name') findLocalMatch(f).then(finish).catch(() => finish());
      else finish();
    });
  });
}

// ------------------------------------------------------------------ saved
async function viewSaved(query, alive) {
  const r = JSON.parse(sessionStorage.getItem('bolti.saved') || 'null');
  if (!r) return go('home');
  let sup = {};
  try { sup = (await api('/api/home', { cache: true })).supervisor || {}; } catch {}
  const supPhone = sup.phone || '';
  if (!alive()) return;
  const refer = r.risk?.level === 'refer';
  view().innerHTML = `
    <section class="saved ${refer ? 'refer' : ''}">
      <div class="tick">${icon('circle-check')}</div>
      <h1>${t('saved_title', { n: r.registers.length })}</h1>
      ${r.minutes_saved > 0 ? `<p class="time-chip">${icon('clock', 'tiny')} ${t('ts_saved', { n: Math.round(r.minutes_saved) })}</p>` : ''}
      ${r.offline ? `<p class="offline-note">${icon('cloud-upload', 'tiny')} ${t('saved_offline')}</p>` : ''}
      <ul class="reg-list">${r.registers.map((g) => `<li>${icon(g === 'high_risk' ? 'triangle-alert' : g === 'medicine' ? 'pill' : g === 'child_growth' ? 'baby' : g === 'anc' ? 'heart-pulse' : 'clipboard-list')}<span>${t('reg_' + g)}</span>${icon('check', 'ok')}</li>`).join('')}</ul>
      ${refer ? `<div class="refer-card" role="alert">
        <div class="stamp">${t('stamp_refer')}</div>
        <p><strong>${esc(t(r.offline ? 'saved_alert_offline' : 'saved_alert', { name: r.name }))}</strong></p>
        <p class="reasons">${esc(riskReasons(r.risk.reasons))}</p>
        <div class="call-row">
          ${waButton(r.phone, familyMsg({ name: r.name, reasons: r.risk.reasons, phc: sup.village }), t('wa_family'))}
          ${waButton(supPhone, supervisorMsg({ name: r.name, months: r.months, village: r.village, reasons: r.risk.reasons, when: r.when, bid: r.beneficiary_id || '' }), t('wa_supervisor'))}
        </div>
        <p class="wa-hint">${t('wa_hint')}</p>
        <div class="call-row"><a class="btn danger" href="tel:108">${icon('phone')} ${t('call_108')}</a>${supPhone ? `<a class="btn ghost" href="tel:${esc(supPhone)}">${icon('phone')} ${t('call_supervisor')}</a>` : ''}</div>
      </div>` : ''}
      <div class="saved-actions">
        <a class="btn primary wide" href="#/record?auto=1">${icon('mic')} ${t('record_next')}</a>
        <a class="btn ghost wide" href="#/home">${icon('house')} ${t('back_home')}</a>
      </div>
    </section>`;
  if (refer) speak(t(r.offline ? 'saved_alert_offline' : 'saved_alert', { name: r.name }), getLang());
  sessionStorage.removeItem('bolti.saved');
}

// ------------------------------------------------------------------ registers
// Builds the visit line in the worker's language from structured data; older rows fall back to the stored English summary.
function visitSummary(d) {
  if (!d.symptoms && !d.medicines && !d.systolic && !d.pregnancy_months) return d.summary || '';
  const lang = getLang(), parts = [];
  if (d.pregnancy_months) parts.push(`${d.pregnancy_months} · ${t('col_months')}`);
  if (d.systolic) parts.push(`${t('draft_bp')} ${d.systolic}/${d.diastolic ?? ''}`);
  (d.symptoms || []).forEach((c) => parts.push(symptomLabel(c, lang)));
  (d.medicines || []).forEach((m) => parts.push(`${medicineName(m.name)}${m.quantity ? ` ×${m.quantity}` : ''}`));
  return parts.join(', ') || d.summary || '';
}

const REG_COLS = {
  home_visit: [['col_name', (d) => d.name], ['col_summary', (d) => visitSummary(d)], ['col_risk', (d) => d.risk && d.risk !== 'none' ? `<i class="dot ${d.risk}"></i>` : '', true]],
  anc: [['col_name', (d) => d.name], ['col_months', (d) => d.months ?? '—'], ['col_bp', (d) => d.bp ?? '—'], ['col_weight', (d) => d.weight_kg ?? '—'], ['col_hb', (d) => d.hemoglobin ?? '—'], ['col_symptoms', (d) => (d.symptoms || []).map((c) => symptomLabel(c, getLang())).join(', ') || '—'], ['col_risk', (d) => d.risk && d.risk !== 'none' ? `<i class="dot ${d.risk}"></i>` : '', true]],
  medicine: [['col_name', (d) => d.name], ['col_medicine', (d) => medicineName(d.medicine)], ['col_qty', (d) => d.quantity ?? '—']],
  child_growth: [['col_name', (d) => d.name], ['col_age', (d) => d.age_months ?? '—'], ['col_weight', (d) => d.weight_kg ?? '—'], ['col_muac', (d) => d.muac_cm ?? '—'], ['col_risk', (d) => d.risk && d.risk !== 'none' ? `<i class="dot ${d.risk}"></i>` : '', true]],
  high_risk: [['col_name', (d) => d.name], ['col_reasons', (d) => (d.reasons || []).join(', ')], ['col_action', (d) => d.action]],
};

async function viewRegisters(name = 'home_visit', query, alive) {
  if (typeof name === 'object') { alive = query; query = name; name = 'home_visit'; }
  if (name === 'hmis') return viewHmis(query, alive);
  if (!REG_COLS[name]) name = 'home_visit';
  const rows = await api(`/api/registers/${name}`, { cache: true });
  if (!alive()) return;
  const sup = state.user.role === 'supervisor';
  const cols = [['col_date', (d, r) => fmtDate(r.created_at, { day: '2-digit', month: '2-digit' })], ...(sup ? [['col_worker', (d, r) => r.worker_name]] : []), ...REG_COLS[name]];
  // Phone-first list: one card per entry. The table stays for printing and CSV.
  const cardOf = (r) => {
    const pick = (key, html) => { const c = cols.find(([k]) => k === key); if (!c) return ''; const v = c[1](r.data, r); return html ? v : esc(String(v ?? '')); };
    const rest = cols.filter(([k]) => !['col_date', 'col_name', 'col_risk', 'col_worker'].includes(k));
    return `<li class="reg-card" data-b="${r.beneficiary_id}"><div class="reg-card-main"><b>${pick('col_name')}</b>
      <small>${esc(fmtDate(r.created_at, { day: '2-digit', month: '2-digit' }))}${sup ? ` · ${esc(String(r.worker_name ?? ''))}` : ''}</small>
      <span class="reg-card-text">${rest.map(([, fn, html]) => html ? fn(r.data, r) : esc(String(fn(r.data, r) ?? ''))).join(' · ')}</span></div>
      <span class="reg-card-risk">${pick('col_risk', true)}</span></li>`;
  };
  view().innerHTML = `
    <section class="registers">
      <header class="page-head"><h1>${t('reg_title')}</h1>
        <div class="head-actions"><button class="icon-btn" data-act="csv" aria-label="${t('download_csv')}">${icon('download')}</button><button class="icon-btn" data-act="print" aria-label="${t('print')}">${icon('printer')}</button></div></header>
      <nav class="tabs" aria-label="${t('reg_title')}">${[...Object.keys(REG_COLS), 'hmis'].map((r) => `<a href="#/registers/${r}" class="${r === name ? 'on' : ''}" ${r === name ? 'aria-current="page"' : ''}>${t('reg_' + r)}</a>`).join('')}</nav>
      <div class="book">
        <h2 class="book-title">${t('reg_' + name)} <span>${rows.length}</span></h2>
        ${rows.length ? `<ul class="reg-cards">${rows.map(cardOf).join('')}</ul><div class="table-wrap reg-table"><table class="ledger-table"><thead><tr><th class="sn">#</th>${cols.map(([c]) => `<th>${t(c)}</th>`).join('')}</tr></thead>
        <tbody>${rows.map((r, i) => `<tr data-b="${r.beneficiary_id}"><td class="sn">${rows.length - i}</td>${cols.map(([, fn, html]) => `<td>${html ? fn(r.data, r) : esc(fn(r.data, r))}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
        : `<p class="empty-line">${t('reg_empty')}</p>`}
      </div>
    </section>`;
  $('.tabs .on')?.scrollIntoView({ inline: 'center', block: 'nearest' });
  view().addEventListener('click', async (e) => {
    const tr = e.target.closest('[data-b]');
    if (tr) return go('b/' + tr.dataset.b);
    const act = e.target.closest('[data-act]')?.dataset.act;
    if (act === 'print') window.print();
    if (act === 'csv') {
      try {
        const blob = await (await api(`/api/registers/${name}?format=csv`, { raw: true })).blob();
        const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: `bolti-${name}-register.csv` });
        document.body.append(a); a.click(); a.remove();
      } catch { toast(t('offline_action'), 'warn'); }
    }
  });
}

// ------------------------------------------------------------------ HMIS monthly summary (official format)
async function viewHmis(query, alive) {
  const month = query.month || '';
  const rep = await api(`/api/reports/hmis${month ? `?month=${month}` : ''}`, { cache: true });
  if (!alive()) return;
  const L = getLang();
  let sec = '';
  view().innerHTML = `
    <section class="registers">
      <header class="page-head"><h1>${t('reg_title')}</h1>
        <div class="head-actions"><button class="icon-btn" data-act="csv" aria-label="${t('download_csv')}">${icon('download')}</button><button class="icon-btn" data-act="print" aria-label="${t('print')}">${icon('printer')}</button></div></header>
      <nav class="tabs" aria-label="${t('reg_title')}">${[...Object.keys(REG_COLS), 'hmis'].map((r) => `<a href="#/registers/${r}" class="${r === 'hmis' ? 'on' : ''}" ${r === 'hmis' ? 'aria-current="page"' : ''}>${t('reg_' + r)}</a>`).join('')}</nav>
      <div class="book">
        <h2 class="book-title">${t('hmis_title')} <span>${esc(rep.month)}</span></h2>
        <label class="month-pick">${t('hmis_month')} <input type="month" id="hmisMonth" lang="${L}" value="${esc(rep.month)}"></label>
        <div class="table-wrap"><table class="ledger-table hmis"><thead><tr><th>${t('hmis_item')}</th><th class="num-col">${t('hmis_value')}</th></tr></thead><tbody>
        ${rep.items.map((it) => { const head = it.section !== sec ? `<tr class="sec"><td colspan="2">${esc(it.section_label_i18n?.[L] || it.section_label)}</td></tr>` : ''; sec = it.section; return `${head}<tr><td>${esc(it.label[L] || it.label.en)}</td><td class="num-col"><b>${it.value}</b></td></tr>`; }).join('')}
        </tbody></table></div>
        <p class="fine">${t('hmis_note')}</p>
      </div>
    </section>`;
  $('.tabs .on')?.scrollIntoView({ inline: 'center', block: 'nearest' });
  $('#hmisMonth').onchange = (e) => go('registers/hmis?month=' + e.target.value);
  view().addEventListener('click', async (e) => {
    const act = e.target.closest('[data-act]')?.dataset.act;
    if (act === 'print') window.print();
    if (act === 'csv') {
      try {
        const blob = await (await api(`/api/reports/hmis?format=csv&lang=${L}&month=${rep.month}`, { raw: true })).blob();
        const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: `bolti-hmis-${rep.month}.csv` });
        document.body.append(a); a.click(); a.remove();
      } catch { toast(t('offline_action'), 'warn'); }
    }
  });
}

// ------------------------------------------------------------------ MCP card (digital copy of the ANC record)
async function viewMcp(id, query, alive) {
  const b = await api(`/api/beneficiaries/${id}`);
  if (!alive()) return;
  const visits = [...b.visits].reverse().filter((v) => v.fields.systolic || v.fields.weight_kg || v.fields.hemoglobin || (v.fields.medicines || []).length);
  const qty = (v, re) => (v.fields.medicines || []).filter((m) => re.test(m.name || '')).reduce((n, m) => n + (Number(m.quantity) || 0), 0) || '';
  const first = [...b.visits].reverse().find((v) => v.fields.pregnancy_months || v.fields.systolic);
  const months = b.current_months ? Math.floor(b.current_months) : '';
  const edd = b.current_months ? new Date(Date.now() + (9 - b.current_months) * 30.4 * 86400000) : null;
  const signs = (v) => (v.fields.symptoms || []).map((c) => symptomLabel(c, getLang())).join(', ');
  view().innerHTML = `
    <section class="mcp">
      <header class="sub-head no-print"><a class="icon-btn" href="javascript:history.back()" aria-label="${t('back')}">${icon('arrow-left')}</a><h1>${t('mcp_btn')}</h1>
        <button class="icon-btn" data-act="print" aria-label="${t('print')}">${icon('printer')}</button></header>
      <div class="mcp-card">
        <h2>${t('mcp_title')}</h2><p class="mcp-sub">${t('mcp_sub')}</p>
        <dl class="mcp-grid">
          <dt>${t('mcp_name')}</dt><dd>${esc(b.name)}</dd>
          <dt>${t('mcp_husband')}</dt><dd>${esc(b.husband || '')}</dd>
          <dt>${t('mcp_village')}</dt><dd>${esc(b.village || '')}</dd>
          <dt>${t('mcp_worker')}</dt><dd>${esc(state.user.name)}</dd>
          <dt>${t('mcp_reg')}</dt><dd>${first ? esc(fmtDate(first.created_at, { day: 'numeric', month: 'short', year: 'numeric' })) : ''}</dd>
          <dt>${t('mcp_months')}</dt><dd>${months ? t('months_val', { n: months }) : ''}</dd>
          <dt>${t('mcp_edd')}</dt><dd>${edd ? esc(fmtDate(edd.toISOString(), { month: 'short', year: 'numeric' })) : ''}</dd>
        </dl>
        <div class="table-wrap"><table class="ledger-table mcp-table"><thead><tr><th>#</th><th>${t('mcp_date')}</th><th>${t('mcp_month')}</th><th>${t('mcp_weight')}</th><th>${t('mcp_bp')}</th><th>${t('mcp_hb')}</th><th>${t('mcp_ifa')}</th><th>${t('mcp_ca')}</th><th>${t('mcp_signs')}</th><th>${t('mcp_ref')}</th></tr></thead>
        <tbody>${visits.map((v, i) => `<tr><td>${i + 1}</td><td>${esc(fmtDate(v.created_at, { day: 'numeric', month: 'numeric', year: '2-digit' }))}</td><td>${v.fields.pregnancy_months ?? ''}</td><td>${v.fields.weight_kg ?? ''}</td><td>${v.fields.systolic ? `${v.fields.systolic}/${v.fields.diastolic ?? ''}` : ''}</td><td>${v.fields.hemoglobin ?? ''}</td><td>${qty(v, /iron|ifa/i)}</td><td>${qty(v, /calcium/i)}</td><td>${esc(signs(v))}</td><td>${v.risk?.level === 'refer' ? t('yes') : ''}</td></tr>`).join('') || `<tr><td colspan="10">${t('no_recent')}</td></tr>`}</tbody></table></div>
        <p class="fine">${t('mcp_blank')}</p>
      </div>
    </section>`;
  view().addEventListener('click', (e) => { if (e.target.closest('[data-act="print"]')) window.print(); });
}

// ------------------------------------------------------------------ phone-call mode (simulator of the real phone line)
async function viewPhone(query, alive) {
  const h = state.health || {};
  view().innerHTML = `
    <section class="phone-mode">
      <header class="sub-head"><a class="icon-btn" href="#/home" aria-label="${t('back')}">${icon('arrow-left')}</a><h1>${t('phone_title')}</h1></header>
      <p class="lead">${t('phone_sub')}</p>
      ${h.phone_number ? `<p class="phone-no">${icon('phone')} ${t('phone_number', { n: esc(h.phone_number) })}</p>` : ''}
      <div class="handset" id="handset" data-state="idle">
        <div class="screen" id="callLog" aria-live="polite"></div>
        <div class="dial-status" id="callState">${t('phone_ended')}</div>
        <div class="keypad" id="keypad">${[1, 2, 3, 4, 5, 6, 7, 8, 9, '', 0, ''].map((k) => k === '' ? '<span></span>' : `<button data-key="${k}">${k}</button>`).join('')}</div>
        <div class="call-actions">
          <button class="btn primary" id="callBtn">${icon('phone')} ${t('phone_call')}</button>
          <button class="btn danger" id="endBtn" hidden>${icon('phone')} ${t('phone_end')}</button>
        </div>
        <form id="sayForm" class="say-form" hidden><button type="button" class="icon-btn solid" id="sayMic" aria-label="${t('phone_speak')}">${icon('mic')}</button>
          <input class="input" id="sayText" placeholder="${esc(t('phone_type'))}" autocomplete="off"><button class="icon-btn solid" aria-label="${t('ask_send')}">${icon('send')}</button></form>
      </div>
      <p class="fine">${t('phone_demo_note')}</p>
    </section>`;
  const log = $('#callLog'), stateEl = $('#callState'), hs = $('#handset');
  let session = null, ended = true, expect = 'dtmf', busy = false, pinBuf = '', stage = 'pin';
  const line = (who, text) => { log.insertAdjacentHTML('beforeend', `<p class="ln ${who}">${esc(text)}</p>`); log.scrollTop = log.scrollHeight; };
  const setUi = () => {
    hs.dataset.state = ended ? 'idle' : 'live';
    $('#callBtn').hidden = !ended; $('#endBtn').hidden = ended;
    $('#sayForm').hidden = ended || !['speech', 'both'].includes(expect);
    $('#keypad').classList.toggle('dim', ended || !['dtmf', 'both'].includes(expect));
    stateEl.textContent = ended ? t('phone_ended') : busy ? t('phone_wait') : ['speech', 'both'].includes(expect) ? t('phone_speak') : '';
  };
  const speakLines = async (lines, lang) => {
    for (const l of lines) { if (ended || !alive()) return; line('bot', l); await speak(l, lang); }
  };
  const turn = async (payload) => {
    if (busy) return; busy = true; setUi();
    try {
      const r = await api('/api/ivr/sim', { method: 'POST', json: { session, ...payload } });
      session = r.session; expect = r.expect; stage = r.stage; busy = false;
      if (r.saved) { line('sys', `✓ ${(r.saved.registers || []).length} registers · ≈ ${r.saved.minutes_saved ?? 0} min saved`); }
      if (expect === 'hangup') ended = true;
      setUi();
      await speakLines(r.say, r.lang === 'mr' || r.lang === 'hi' || r.lang === 'en' ? r.lang : 'en');
      if (expect === 'hangup') { ended = true; setUi(); }
    } catch (e) { busy = false; ended = true; line('sys', e.status === 0 ? t('offline_action') : (e.message || t('error_generic'))); setUi(); }
  };
  $('#callBtn').onclick = () => { log.innerHTML = ''; session = null; ended = false; pinBuf = ''; expect = 'dtmf'; stage = 'pin'; turn({}); };
  $('#endBtn').onclick = () => { ended = true; stopSpeaking(); stopListening(); setUi(); };
  $('#keypad').onclick = (e) => {
    const k = e.target.closest('[data-key]')?.dataset.key; if (k === undefined || ended || busy || !['dtmf', 'both'].includes(expect)) return;
    stopSpeaking(); line('me', k);
    if (stage !== 'pin') return turn({ digits: k });
    pinBuf += k; if (pinBuf.length >= 4) { const d = pinBuf; pinBuf = ''; turn({ digits: d }); }
  };
  $('#sayForm').onsubmit = (e) => { e.preventDefault(); const v = $('#sayText').value.trim(); if (!v) return; $('#sayText').value = ''; stopSpeaking(); line('me', v); turn({ speech: v }); };
  $('#sayMic').onclick = async () => {
    if (isListening()) { stopListening(); return; }
    stopSpeaking();
    try { const text = await listen({ lang: getLang(), short: false, maxMs: 30000 }); if (text) { $('#sayText').value = ''; line('me', text); turn({ speech: text }); } }
    catch { toast(t('mic_denied'), 'warn'); }
  };
}

// ------------------------------------------------------------------ beneficiary profile
function bpChart(visits) {
  const pts = visits.filter((v) => v.fields.systolic).slice(0, 8).reverse();
  if (pts.length < 2) return '';
  const W = 320, H = 120, P = 22, min = 50, max = 180;
  const x = (i) => P + (i * (W - 2 * P)) / (pts.length - 1);
  const y = (v) => H - P - ((v - min) * (H - 2 * P)) / (max - min);
  const line = (k) => pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.fields[k]).toFixed(1)}`).join(' ');
  return `<figure class="chart"><figcaption>${t('profile_bp')}</figcaption><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t('profile_bp')}">
    <rect x="${P}" y="${y(140)}" width="${W - 2 * P}" height="${y(90) - y(140)}" class="band"/>
    <line x1="${P}" x2="${W - P}" y1="${y(140)}" y2="${y(140)}" class="limit"/><text x="${W - P + 3}" y="${y(140) + 4}" class="lbl" text-anchor="start">140</text>
    <line x1="${P}" x2="${W - P}" y1="${y(90)}" y2="${y(90)}" class="limit"/><text x="${W - P + 3}" y="${y(90) + 4}" class="lbl" text-anchor="start">90</text>
    <path d="${line('systolic')}" class="sys"/><path d="${line('diastolic')}" class="dia"/>
    ${pts.map((p, i) => `<circle cx="${x(i)}" cy="${y(p.fields.systolic)}" r="3.5" class="sys-pt ${p.fields.systolic >= 140 ? 'hi' : ''}"/><circle cx="${x(i)}" cy="${y(p.fields.diastolic)}" r="3" class="dia-pt"/><text x="${x(i)}" y="${H - 4}" class="lbl" text-anchor="middle">${esc(fmtDate(p.created_at, { day: 'numeric', month: 'numeric' }))}</text>`).join('')}
  </svg></figure>`;
}

async function viewProfile(id, query, alive) {
  const b = await api(`/api/beneficiaries/${id}`);
  if (!alive()) return;
  state.focus = { id: b.id, name: b.name };
  const worker = state.user.role === 'worker';
  view().innerHTML = `
    <section class="profile">
      <header class="sub-head"><a class="icon-btn" href="javascript:history.back()" aria-label="${t('back')}">${icon('arrow-left')}</a><h1>${esc(b.name)}</h1></header>
      <div class="who big">
        <span class="avatar lg ${b.kind}">${esc(initials(b.name))}</span>
        <div><h2>${esc(t('type_' + (b.kind || 'other')))}</h2>
          <p>${b.current_months ? esc(t('months_now', { n: Math.floor(b.current_months) })) + ' · ' : ''}${icon('map-pin', 'tiny')} ${esc(b.village || '')}</p></div>
      </div>
      <div class="profile-actions">
        ${worker ? `<a class="btn primary" href="#/record/${b.id}?auto=1">${icon('mic')} ${t('record_for_btn')}</a>` : ''}
        ${b.phone ? `<a class="btn ghost" href="tel:${esc(b.phone)}">${icon('phone')} ${t('call')}</a>` : ''}
        ${b.kind === 'pregnant' ? `<a class="btn ghost" href="#/mcp/${b.id}">${icon('clipboard-list')} ${t('mcp_btn')}</a>` : ''}
      </div>
      ${((open) => open.slice(0, 1).map((a) => `<div class="risk refer compact"><strong>${t('risk_refer_title')}</strong><p>${esc(riskReasons(a.reasons))}</p><span class="pill ${a.status}">${t('status_' + a.status)}</span></div>`).join('') + (open.length > 1 ? `<p class="note earlier">${esc(t('alerts_earlier', { n: open.length - 1 }))}</p>` : ''))(b.alerts.filter((a) => a.status !== 'resolved'))}
      ${(b.care_gaps || []).length ? `<div class="gap-card"><strong>${icon('activity', 'tiny')} ${t('gaps_title')}</strong>${b.care_gaps.map((x) => `<span class="gap ${x.code}">${icon(gapIcon(x.code), 'tiny')} ${esc(gapText(x))}</span>`).join('')}</div>` : ''}
      ${extras.profileExtras(b, worker)}
      ${bpChart(b.visits)}
      <h3 class="block-title">${icon('history')} ${t('profile_visits')}</h3>
      <ol class="timeline">${b.visits.map((v) => `<li class="${v.risk.level}">
        <time>${esc(fmtDate(v.created_at, { day: 'numeric', month: 'short', year: 'numeric' }))}</time>
        <p class="tl-main">${esc(visitLine(v.fields))}${(v.fields.medicines || []).length ? ' · ' + esc(v.fields.medicines.map((m) => medicineName(m.name)).join(', ')) : ''}</p>
        ${v.transcript ? `<p class="tl-said">“${esc(v.transcript)}”</p>` : ''}
      </li>`).join('') || `<li class="empty-line">${t('no_recent')}</li>`}</ol>
    </section>`;
  extras.bindProfileExtras(view().querySelector('.profile'), b);
}

// ------------------------------------------------------------------ ask (voice questions)
const thread = [];
// The Ask screen is voice-only: Gemini Live answers from the worker's records (see live.js).
async function viewAsk(query, alive) {
  view().innerHTML = `
    <section class="ask ask-live">
      <header class="page-head"><h1>${t('ask_title')}</h1></header>
      <div id="liveMount" class="live-mount"></div>
      <div class="ask-examples">
        <p class="section-title">${t('ask_try')}</p>
        ${[1, 2, 3, 4].map((i) => `<button type="button" class="ask-chip" data-q="${esc(t('ask_s' + i))}">${esc(t('ask_s' + i))}</button>`).join('')}
      </div>
      <div id="askAnswer" class="ask-answer" aria-live="polite"></div>
    </section>`;
  mountLive($('#liveMount'));
  // Example questions go to the same records-based answer service as the voice screen, and the answer shows as a card.
  $('.ask-examples').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-q]'); if (!b) return;
    const out = $('#askAnswer');
    out.innerHTML = `<p class="ask-thinking">${esc(t('thinking'))}</p>`;
    try {
      const res = await api('/api/ask', { method: 'POST', json: { question: b.dataset.q, lang: getLang() } });
      out.innerHTML = `<div class="ask-card"><b>${esc(b.dataset.q)}</b><p>${esc(res.answer)}</p></div>`;
    } catch { out.innerHTML = `<p class="ask-thinking">${esc(t('live_lookup_fail'))}</p>`; }
  });
}

// ------------------------------------------------------------------ alerts (worker) & supervisor
function alertCard(a, { sup = false, supervisor = null } = {}) {
  const f = a.fields || {};
  const next = { open: ['contacted', 'referred'], contacted: ['referred'], referred: [], resolved: [] }[a.status] || [];
  const actions = [...next, ...(sup && a.status !== 'resolved' ? ['resolved'] : [])];
  return `<article class="alert-card ${a.status}" data-id="${a.id}">
    <header><span class="avatar">${esc(initials(a.beneficiary_name))}</span>
      <div><h3><a href="#/b/${a.beneficiary_id}">${esc(a.beneficiary_name)}</a></h3><p>${esc(a.village || '')}${sup ? ` · ${icon('user', 'tiny')} ${esc(a.worker_name)}` : ''} · ${esc(t('raised', { when: ago(a.created_at) }))}</p></div>
      <span class="pill ${a.status}">${t('status_' + a.status)}</span></header>
    <p class="reasons">${icon('triangle-alert', 'tiny')} ${esc(riskReasons(a.reasons))}</p>
    <p class="facts">${esc(visitLine(f))}</p>
    ${a.history?.length > 1 ? `<details><summary>${t('history')} (${a.history.length})</summary><ol class="hist">${a.history.map((h) => `<li><b>${t('status_' + h.status)}</b> · ${esc(ago(h.at))}${h.note ? ` — ${esc(h.note)}` : ''}</li>`).join('')}</ol></details>` : ''}
    ${a.status !== 'resolved' ? `<div class="alert-actions wa-row">${sup
      ? waButton(a.worker_phone, workerMsg({ name: a.beneficiary_name, reasons: a.reasons, worker: a.worker_name }), t('wa_worker', { name: a.worker_name.split(' ')[0] }))
        + waButton(a.beneficiary_phone, t('wa_family_from_sup_msg', { sup: state.user.name, phc: state.user.village, name: a.beneficiary_name, reasons: reasonsIn(a.reasons, getLang()) }), t('wa_family'))
      : waButton(a.beneficiary_phone, familyMsg({ name: a.beneficiary_name, reasons: a.reasons, phc: supervisor?.village }), t('wa_family'))
        + waButton(supervisor?.phone, supervisorMsg({ name: a.beneficiary_name, months: a.fields?.pregnancy_months, village: a.village, reasons: a.reasons, when: a.created_at, bid: a.beneficiary_id }), t('wa_supervisor'))}</div>` : ''}
    <div class="alert-actions">
      ${sup && a.worker_phone ? `<a class="btn small ghost" href="tel:${esc(a.worker_phone)}">${icon('phone')} ${esc(a.worker_name.split(' ')[0])}</a>` : ''}
      ${a.beneficiary_phone ? `<a class="btn small ghost" href="tel:${esc(a.beneficiary_phone)}">${icon('phone')} ${esc(a.beneficiary_name.split(' ')[0])}</a>` : ''}
      ${actions.map((s) => `<button class="btn small ${s === 'resolved' ? 'ok' : ''}" data-status="${s}">${t('mark_' + s)}</button>`).join('')}
    </div>
  </article>`;
}

function bindAlertActions(rerender) {
  view().addEventListener('click', (e) => {
    const b = e.target.closest('[data-status]'); if (!b) return;
    const card = b.closest('[data-id]');
    openSheet(`<form class="edit-form"><h2 class="sheet-title">${t('mark_' + b.dataset.status)}</h2><textarea class="input" name="note" rows="3" placeholder="${esc(t('note_ph'))}"></textarea>
      <div class="sheet-actions"><button type="button" class="btn ghost" data-close>${t('cancel')}</button><button class="btn primary">${icon('check')} ${t('mark_' + b.dataset.status)}</button></div></form>`, (panel) => {
      $('form', panel).onsubmit = async (ev) => {
        ev.preventDefault();
        try { await api(`/api/alerts/${card.dataset.id}`, { method: 'PATCH', json: { status: b.dataset.status, note: new FormData(ev.target).get('note') } }); closeSheet(); rerender(); }
        catch (err) { toast(err.status === 0 ? t('offline_action') : err.message, 'warn'); }
      };
    });
  });
}

function groupByWoman(list) {
  const groups = new Map();
  [...list].sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || ''))).forEach((a) => groups.set(a.beneficiary_id, [...(groups.get(a.beneficiary_id) || []), a]));
  return [...groups.values()];
}

async function viewAlerts(query, alive) {
  const [alerts, home] = await Promise.all([api('/api/alerts', { cache: true }), api('/api/home', { cache: true }).catch(() => ({}))]);
  if (!alive()) return;
  const supervisor = home.supervisor;
  const active = alerts.filter((a) => a.status !== 'resolved');
  view().innerHTML = `<section class="alerts"><header class="page-head"><h1>${t('alerts_title')}</h1></header>
    ${active.length ? groupByWoman(active).map((g) => alertCard(g[0], { supervisor }) + (g.length > 1 ? `<p class="note earlier">${esc(t('alerts_earlier', { n: g.length - 1 }))}</p>` : '')).join('') : `<div class="empty">${icon('shield-check')}<p>${t('no_alerts')}</p></div>`}
    ${alerts.length > active.length ? `<h3 class="block-title">${t('status_resolved')}</h3>${alerts.filter((a) => a.status === 'resolved').map((a) => alertCard(a)).join('')}` : ''}</section>`;
  bindAlertActions(render);
}

let supFilter = 'active';
async function viewSupervisor(query, alive) {
  const data = await api('/api/supervisor', { cache: true });
  if (!alive()) return;
  const list = data.alerts.filter((a) => supFilter === 'all' || (supFilter === 'active' ? a.status !== 'resolved' : a.status === 'resolved'));
  view().innerHTML = `
    <section class="sup">
      <section class="hello sup-hello">
        <p class="date">${esc(fmtDate(new Date().toISOString(), { weekday: 'long', day: 'numeric', month: 'long' }))} · ${esc(state.user.village)}</p>
        <h1>${t('sup_title')}</h1>
        <div class="tally">
          <div class="${data.totals.open ? 'hot' : ''}"><b>${data.totals.open}</b><span>${t('sup_open')}</span></div>
          <div><b>${data.totals.in_progress}</b><span>${t('sup_progress')}</span></div>
          <div><b>${data.totals.visits_today}</b><span>${t('sup_visits')}</span></div>
        </div>
      </section>
      ${insightsBlock(data.insights)}
      <div id="supExtra"></div>
      <div class="filters" role="tablist">${[['active', 'filter_active'], ['all', 'filter_all'], ['resolved', 'filter_resolved']].map(([v, k]) => `<button role="tab" aria-selected="${supFilter === v}" class="${supFilter === v ? 'on' : ''}" data-filter="${v}">${t(k)}</button>`).join('')}</div>
      ${list.length ? groupByWoman(list).map((g) => alertCard(g[0], { sup: true }) + (g.length > 1 ? `<p class="note earlier">${esc(t('alerts_earlier', { n: g.length - 1 }))}</p>` : '')).join('') : `<div class="empty">${icon('shield-check')}<p>${t('sup_empty')}</p></div>`}
    </section>`;
  view().addEventListener('click', (e) => { const f = e.target.closest('[data-filter]'); if (f) { supFilter = f.dataset.filter; render(); } });
  bindAlertActions(render);
  extras.supervisorExtras($('#supExtra'));
  clearInterval(window.__supPoll);
  window.__supPoll = setInterval(() => { if (document.body.dataset.route === 'queue' && !$('#sheet').classList.contains('open') && navigator.onLine) render(); else if (document.body.dataset.route !== 'queue') clearInterval(window.__supPoll); }, 20000);
}

function insightsBlock(ins) {
  if (!ins) return '';
  const max = Math.max(1, ...ins.by_village.map((v) => v.count));
  return `<section class="insights">
    <h2 class="block-title">${icon('activity')} ${t('ins_title')}</h2>
    <div class="ins-card ${ins.stale_referrals.length ? 'hot' : 'calm'}">
      <h3>${icon('clock', 'tiny')} ${t('ins_stale')} <b>${ins.stale_referrals.length}</b></h3>
      ${ins.stale_referrals.length ? ins.stale_referrals.map((r) => `<p><strong>${esc(r.name)}</strong> · ${esc(r.worker)} · ${t('ins_hours', { n: r.hours })} · ${t('status_' + r.status)}</p>`).join('') : `<p>${t('ins_stale_none')}</p>`}
    </div>
    ${ins.by_village.length ? `<div class="ins-card"><h3>${icon('map-pin', 'tiny')} ${t('ins_village')}</h3>${ins.by_village.map((v) => `<div class="bar"><span>${esc(v.village)}</span><i style="--w:${(v.count / max) * 100}%"></i><b>${v.count}</b></div>`).join('')}</div>` : ''}
    <div class="ins-card"><h3>${icon('users', 'tiny')} ${t('ins_workers')}</h3>
      <table class="ins-table"><thead><tr><th></th><th>${t('ins_anc')}</th><th>${t('ins_due')}</th><th>${t('ins_gaps')}</th></tr></thead><tbody>
      ${ins.workers.map((w) => `<tr><td><strong>${esc(w.name)}</strong><br><small>${esc(w.village)}</small></td><td>${w.anc_on_track}/${w.pregnant}</td><td>${w.due}${w.overdue ? ` <small class="hot">(${w.overdue} ${t('ins_overdue')})</small>` : ''}</td><td class="${w.care_gaps ? 'hot' : ''}">${w.care_gaps}</td></tr>`).join('')}
      </tbody></table></div>
  </section>`;
}

async function viewWorkers(query, alive) {
  const data = await api('/api/supervisor', { cache: true });
  if (!alive()) return;
  view().innerHTML = `<section class="workers"><header class="page-head"><h1>${t('sup_workers')}</h1></header>
    ${data.workers.map((w) => `<article class="worker-card">
      <header><span class="avatar worker">${esc(initials(w.name))}</span><div><h3>${esc(w.name)}</h3><p>${icon('map-pin', 'tiny')} ${esc(w.village)} · ${w.last_seen ? esc(t('last_seen', { when: ago(w.last_seen) })) : t('never_seen')}</p></div>
      ${w.phone ? `<a class="icon-btn" href="tel:${esc(w.phone)}" aria-label="${t('call')}">${icon('phone')}</a>` : ''}</header>
      <div class="tally small"><div><b>${w.stats.visits_today}</b><span>${t('stats_visits')}</span></div><div><b>${w.stats.due_today}</b><span>${t('stats_due')}</span></div><div class="${w.stats.active_alerts ? 'hot' : ''}"><b>${w.stats.active_alerts}</b><span>${t('stats_alerts')}</span></div></div>
    </article>`).join('')}</section>`;
}

// ------------------------------------------------------------------ boot
async function boot() {
  extras.init({ esc, icon, $, $$, toast, openSheet, closeSheet, render, fmtDate, go, uid, waLink, view });
  setLang(state.lang);
  // What Bolti can do to the app by voice.
  initLive({
    screen: () => ({ screen: document.body.dataset.route || 'login', person: state.focus || null }),
    navigate: (route) => { if (location.hash === route) render(); else location.hash = route; },
    setLanguage: (code) => { state.lang = code; setLang(code); localStorage.setItem('bolti.lang.chosen', '1'); persist(); render(); },
    screenText: () => (view().innerText || '').replace(/\s+/g, ' ').trim().slice(0, 1200),
  });
  mountDock($('#boltiDock'));
  $('#langBtn').onclick = openLanguage;
  $('#settingsBtn').onclick = openSettings;
  $('#netChip').onclick = () => { syncQueue(); updateNet(); };
  loadRules();
  try { state.health = await api('/api/health'); localStorage.setItem('bolti.health', JSON.stringify(state.health)); } catch {}
  if (state.token) { try { state.user = await api('/api/me'); persist(); } catch (e) { if (e.status === 401) { state.token = null; persist(); } } }
  render();
  if (state.token) syncQueue();
  if ('serviceWorker' in navigator && location.protocol !== 'file:') navigator.serviceWorker.register('/sw.js').catch(() => {});
}
boot();
