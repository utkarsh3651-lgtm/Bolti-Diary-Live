// Gemini Live voice session. Used on the Ask screen (read-only) and in the Speak screen's Bolti section (mode "record").
// Mic audio goes up as PCM16 at 16 kHz; Gemini's PCM16 at 24 kHz comes back and plays.
// Bolti answers from the worker's own records through lookups, and each lookup is shown as a chip.
// Anything Bolti proposes appears as a card. Nothing is written until the worker taps the card's button,
// which calls the normal endpoint, and the server re-runs the rules before it saves.
import { api, saveVisit, sendChange } from './api.js';
import { getLang, t } from './i18n.js';
import { extraText } from './extras.js';

const RISK_KEYS = { refer: 'draft_risk_refer', watch: 'draft_risk_watch', none: 'draft_risk_none' };
const LANG_TAG = { en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN', bn: 'bn-IN', te: 'te-IN' };
const TITLES = { visit: 'draft_title', new_person: 'draft_person', change: 'draft_change', removal: 'draft_remove',
                 vaccine: 'draft_vaccine', archive: 'draft_archive' };
const FIELD_LABEL = { address: 'draft_address', name: 'draft_name', pregnancy_months: 'draft_months', child_age_months: 'draft_child_age' };
const REASONS = [['mistake', 'reason_mistake'], ['duplicate', 'reason_duplicate'], ['wrong_woman', 'reason_wrong']];
const RANGES = { systolic: [60, 250], diastolic: [30, 160], hemoglobin: [3, 18], weight_kg: [2, 200], muac_cm: [5, 30],
                 pregnancy_months: [0.5, 9.5], child_age_months: [0, 60], birth_weight_kg: [0.4, 6] };
const inRange = (field, value) => {
  const v = parseFloat(value), r = RANGES[field];
  return r && Number.isFinite(v) && v >= r[0] && v <= r[1] ? (Number.isInteger(v) ? v : Math.round(v * 10) / 10) : null;
};
const visitHasData = (f) => Object.keys(RANGES).some((k) => f[k] != null) || ['symptoms', 'vaccines_given', 'medicines'].some((k) => (f[k] || []).length);
// Cards float above every screen, so what she is talking about is always in front of her.
let floatEl = null;
const floatHost = () => {
  if (!floatEl || !floatEl.isConnected) {
    floatEl = document.getElementById('boltiCards') || el('div', 'bolti-cards');
    floatEl.id = 'boltiCards';
    floatEl.setAttribute('aria-live', 'polite');
    if (!floatEl.isConnected) document.body.appendChild(floatEl);
  }
  return floatEl;
};
const pick = (obj) => (obj && (obj[getLang()] || obj.en)) || '';
const newId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);
const el = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text != null) x.textContent = text; return x; };
const button = (cls, label, onClick) => { const b = el('button', cls, label); b.type = 'button'; b.onclick = onClick; return b; };

const ICON_MIC = '<svg viewBox="0 0 24 24" width="40" height="40" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
const ICON_STOP = '<svg viewBox="0 0 24 24" width="36" height="36" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';

const STATE_LABELS = { idle: 'live_tap', connecting: 'live_connecting', listening: 'live_listening', thinking: 'live_thinking', speaking: 'live_speaking' };
const ICON_MIC_SM = ICON_MIC.replace('width="40" height="40"', 'width="22" height="22"');
const ICON_STOP_SM = ICON_STOP.replace('width="36" height="36"', 'width="20" height="20"');

// One Bolti session for the whole app. Screens attach to it and detach again; the conversation, the cards and the
// microphone stay on while the worker moves around. When no screen shows it, the dock (mountDock) does.
let S = null;
let hooks = { screen: () => ({}), navigate: () => {}, setLanguage: () => {}, screenText: () => '' };
const views = new Set();
let dock = null;
const refreshDock = () => { if (dock) dock.refresh(); };

/** The app gives Bolti what it needs to drive it: what is on screen, how to move, how to change language. */
export function initLive(h) { hooks = { ...hooks, ...h }; }
export function mountLive(root, opts = {}) { S ||= createSession(); S.attach(root, opts); return S; }
/** Sign-out: stop listening and forget the conversation, so the next worker starts clean. */
export function stopBolti() { if (S) S.reset(); }

export function mountDock(host) {
  host.innerHTML = '<div class="dock-bar"><button type="button" class="dock-orb"></button><button type="button" class="dock-line"></button></div><div class="dock-panel" hidden></div>';
  const orb = host.querySelector('.dock-orb'), line = host.querySelector('.dock-line'), panel = host.querySelector('.dock-panel');
  let open = false;
  const setOpen = (v) => {
    open = v; panel.hidden = !v; host.classList.toggle('open', v);
    if (v && S) { panel.append(S.thread); S.scrollDown(); }
  };
  orb.onclick = () => { if (S) S.toggle(); };
  line.onclick = () => setOpen(!open);
  dock = {
    refresh() {
      const i = S ? S.info() : null;
      const visible = !!i && i.views === 0 && !!localStorage.getItem('bolti.token') && (i.active || i.cards > 0);
      host.hidden = !visible;
      document.documentElement.style.setProperty('--dock-h', visible ? `${host.offsetHeight}px` : '0px');
      if (!visible) { if (open) setOpen(false); return; }
      host.dataset.state = i.state;
      orb.innerHTML = i.state === 'idle' ? ICON_MIC_SM : ICON_STOP_SM;
      orb.setAttribute('aria-label', t(i.state === 'idle' ? 'live_tap' : 'live_stop'));
      line.textContent = i.cards ? t('dock_card_waiting') : (i.line || t(i.state === 'listening' ? 'dock_listening' : STATE_LABELS[i.state]));
    },
  };
  dock.refresh();
}

function createSession() {
  const mode = 'record';
  const thread = el('div', 'live-thread');
  thread.setAttribute('aria-live', 'polite');
  let active = false, ws = null, stream = null, micCtx = null, proc = null, playCtx = null;
  let playhead = 0, sources = [], speaking = false, current = null;
  let lastLine = '', retries = 0, uiState = 'idle', cards = [];

  const paint = (v) => {
    v.section.dataset.state = uiState;
    v.stateEl.textContent = t(STATE_LABELS[uiState] || 'live_tap');
    v.orb.innerHTML = uiState === 'idle' ? ICON_MIC : ICON_STOP;
    v.orb.setAttribute('aria-label', uiState === 'idle' ? t('live_tap') : t('live_stop'));
  };
  const show = (state) => { uiState = state; views.forEach(paint); refreshDock(); };

  const scroll = () => { thread.scrollTop = thread.scrollHeight; };
  const bubble = (role, text) => {
    const x = el('div', `msg ${role === 'user' ? 'me' : 'bot'}`, text);
    thread.appendChild(x);
    scroll();
    return x;
  };
  // `undo` (optional) is an async function that reverses the change and returns the new chip text.
  const chip = (text, ok = true, undo = null, undoLabel = '') => {
    const c = el('div', `live-chip${ok ? '' : ' fail'}`, text);
    if (undo) {
      const b = button('live-chip-undo', undoLabel || t('draft_undo'), async () => {
        b.disabled = true;
        try { c.textContent = await undo(); } catch { c.textContent = t('draft_fail'); c.classList.add('fail'); }
      });
      c.append(' ', b);
    }
    thread.appendChild(c);
    scroll();
    refreshDock();
  };
  const numberField = (labelKey, min, max, step) => {
    const wrap = el('label', 'live-num');
    wrap.append(el('span', null, t(labelKey)));
    const input = document.createElement('input');
    input.type = 'number'; input.inputMode = 'decimal'; input.min = min; input.max = max; input.step = step;
    input.placeholder = t('draft_months_missing');
    wrap.append(input);
    return { wrap, get: () => { const v = parseFloat(input.value); return Number.isFinite(v) && v >= min && v <= max ? v : null; } };
  };
  // Transcript pieces from one speaker join into one bubble until the turn ends.
  const addTranscript = (role, text) => {
    if (!current || current.role !== role) current = { role, el: bubble(role, '') };
    current.el.textContent += text;
    if (role !== 'user') { lastLine = current.el.textContent; refreshDock(); }
    scroll();
  };
  const endTurn = () => { current = null; };

  const toBase64 = (buffer) => {
    const bytes = new Uint8Array(buffer);
    let s = '';
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const fromBase64 = (b64) => {
    const s = atob(b64);
    const bytes = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) bytes[i] = s.charCodeAt(i);
    return bytes;
  };

  // Barge-in: when the worker talks over Bolti, every queued chunk stops at once.
  const stopPlayback = () => {
    sources.forEach((s) => { try { s.stop(); } catch {} });
    sources = [];
    playhead = 0;
    speaking = false;
  };

  const playPcm16 = (bytes) => {
    const pcm = new Int16Array(bytes.buffer, bytes.byteOffset, bytes.byteLength >> 1);
    const buf = playCtx.createBuffer(1, pcm.length, 24000);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
    const src = playCtx.createBufferSource();
    src.buffer = buf;
    src.connect(playCtx.destination);
    playhead = Math.max(playhead, playCtx.currentTime + 0.05);
    src.start(playhead);
    playhead += buf.duration;
    sources.push(src);
    src.onended = () => {
      sources = sources.filter((s) => s !== src);
      if (!sources.length && speaking) { speaking = false; if (active) show('listening'); }
    };
    if (!speaking) { speaking = true; show('speaking'); }
  };

  // ---- voice actions. The server has already checked the arguments; the browser carries them out and answers.
  const pendingCard = () => { cards = cards.filter((c) => c.card.isConnected); return cards[cards.length - 1] || null; };
  const ROUTE_OK = /^#\/(home|record|alerts|registers(\/[a-z_]+)?|ask|b\/[\w-]+)$/;
  // ---- seeing and pressing what is on screen: tabs, filters and buttons that have no tool of their own
  const controls = new Map();
  const DANGEROUS = /erase|delete|remove|sign.?out|log.?out|reset|clear all|हटा|मिटा|साइन आउट|काढ|पुसा/i;
  const OUTBOUND = /notify|whats.?app|\bsend\b|\bshare\b|भेज|संदेश|पाठव/i;
  const SELECTABLE = 'a[href], button, [role="tab"], [role="radio"], [role="switch"], input:not([type="hidden"]), select, textarea, summary, [data-act], [data-x], [data-set]';
  const clean = (x, n = 60) => String(x || '').replace(/\s+/g, ' ').trim().slice(0, n);
  // visible: no hidden or display:none ancestor (a child of a hidden panel still reports its own display as visible)
  const seen = (e) => {
    for (let n = e; n && n !== document.body; n = n.parentElement) {
      if (n.hidden) return false;
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden') return false;
    }
    return true;
  };
  const labelOf = (e) => clean(e.getAttribute('aria-label') || e.getAttribute('title') || e.textContent || e.getAttribute('placeholder') || e.value);
  const contextOf = (e) => {
    const box = e.closest('article, li, .card, .alert-card, tr, .worker-card');
    const h = box && box.querySelector('h1, h2, h3, h4, b, strong');
    return h ? clean(h.textContent, 40) : '';
  };
  const kindOf = (e) => (e.matches('input[type="checkbox"], [role="switch"]') ? 'toggle' : e.matches('input, textarea, select') ? 'field'
    : e.getAttribute('role') === 'tab' ? 'tab' : e.matches('a') ? 'link' : 'button');
  const sensitiveField = (e) => /pass|pin|otp|code/i.test(`${e.type} ${e.name} ${e.id} ${e.autocomplete} ${e.getAttribute('aria-label') || ''}`);
  const look = () => {
    if (document.body.dataset.route === 'login') return { error: 'sign-in is done by hand' };
    controls.clear();
    const out = [];
    const roots = [document.getElementById('view'), document.querySelector('#sheet:not([hidden])'), document.getElementById('topbar')].filter(Boolean);
    for (const r of roots) {
      for (const e of r.querySelectorAll(SELECTABLE)) {
        if (out.length >= 60) break;
        if (e.closest('.live, .bolti-dock, .live-draft') || !seen(e)) continue;
        const label = labelOf(e);
        if (!label) continue;
        const id = `c${out.length + 1}`;
        const sensitive = e.classList.contains('danger') || DANGEROUS.test(label) || DANGEROUS.test(`${e.dataset.x || ''} ${e.dataset.act || ''}`)
          || OUTBOUND.test(label) || e.dataset.act === 'notify';
        controls.set(id, { el: e, label, sensitive });
        const selected = ['aria-selected', 'aria-current', 'aria-pressed', 'aria-checked'].some((a) => { const v = e.getAttribute(a); return v && v !== 'false'; }) || e.classList.contains('on') || e.checked === true;
        out.push({ id, label, kind: kindOf(e), ...(selected ? { selected: true } : {}), ...(e.disabled ? { disabled: true } : {}),
          ...(contextOf(e) ? { context: contextOf(e) } : {}), ...(sensitive ? { needs_clear_yes: true } : {}),
          ...(kindOf(e) === 'field' && !sensitiveField(e) ? { value: clean(e.value, 40) } : {}) });
      }
    }
    return { screen: document.body.dataset.route || '', title: clean(document.querySelector('#view h1')?.textContent, 60), controls: out };
  };
  const press = async ({ control, confirmed }) => {
    const c = controls.get(control);
    if (!c || !c.el.isConnected) return { error: 'the screen changed; look at the screen again' };
    if (document.body.dataset.route === 'login') return { error: 'sign-in is done by hand' };
    if (c.sensitive && !confirmed) return { error: 'ask her to say yes first, then call again with confirmed=true' };
    if (c.el.disabled) return { error: 'that control is not available right now' };
    c.el.click();
    await new Promise((r) => setTimeout(r, 350));
    return { ok: true, pressed: c.label, screen: document.body.dataset.route || '', title: clean(document.querySelector('#view h1')?.textContent, 60) };
  };
  const typeInto = ({ control, text }) => {
    const c = controls.get(control);
    if (!c || !c.el.isConnected) return { error: 'the screen changed; look at the screen again' };
    const e = c.el;
    if (!e.matches('input, textarea, select')) return { error: 'that is not a field' };
    if (sensitiveField(e)) return { error: 'PINs and passwords are typed by hand' };
    e.focus();
    e.value = String(text ?? '').slice(0, 200);
    e.dispatchEvent(new Event('input', { bubbles: true }));
    e.dispatchEvent(new Event('change', { bubbles: true }));
    return { ok: true, typed_into: c.label };
  };
  const FILE_OK = /^\/api\/(registers\/[a-z_]+|reports\/hmis)\?/;
  const download = async ({ url, filename }) => {
    if (!FILE_OK.test(url || '') || !/format=csv/.test(url)) return { error: 'that is not a file Bolti can download' };
    const full = url.includes('/api/reports/hmis') ? `${url}&lang=${getLang()}` : url;
    const name = clean(filename, 80).replace(/[^\w.\-]/g, '_') || 'bolti-file.csv';
    const save = async () => {
      const blob = await (await api(full, { raw: true })).blob();
      const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: name });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    };
    try { await save(); } catch (e) { return { error: e.status === 0 ? 'the phone is offline' : 'the file could not be fetched' }; }
    // If the browser blocked the automatic download, this button (a real tap) saves it.
    chip(t('file_saved', { name }), true, async () => { await save(); return t('file_saved', { name }); }, t('file_again'));
    return { ok: true, file: name, note: 'the file was sent to the phone; a button stays on screen in case the browser blocked it' };
  };

  const cardEdit = (op, a) => {
    const c = pendingCard();
    if (!c) return { error: 'no card is on screen; call the matching propose_ tool first' };
    if (!c.edit) return { error: 'this card cannot be edited; discard it and propose it again' };
    return c.edit(op, a.field, a.value, a);
  };
  const actions = {
    current_screen: () => {
      const c = pendingCard();
      return { ...hooks.screen(), pending_card: c ? { kind: c.kind, name: c.name, summary: c.summary, needs_clear_yes: c.risky } : null };
    },
    navigate: ({ route }) => {
      if (!ROUTE_OK.test(route || '')) return { error: 'that screen is not available' };
      hooks.navigate(route);
      return { ok: true, opened: route };
    },
    back: () => { history.back(); return { ok: true }; },
    look, press, type: typeInto, download,
    read: () => ({ text: hooks.screenText() }),
    language: ({ language }) => { hooks.setLanguage(language); return { ok: true, language }; },
    approve: (a) => { const c = pendingCard(); return c ? c.approve(a) : { error: 'no card is waiting, so nothing was saved. If she described a visit, a new person, a change, a vaccine, an archive or a removal, call the matching propose_ tool NOW with what she said, read the card back in one short sentence and ask her to confirm; save only after that. Never tell her it is saved.' }; },
    card_set: (a) => cardEdit('set', a),
    card_remove: (a) => cardEdit('remove', a),
    discard: () => { const c = pendingCard(); if (!c) return { error: 'no card is waiting, so there is nothing to discard' }; c.discard(); return { ok: true, discarded: true }; },
  };
  const runAction = async (m) => {
    let result;
    try { result = await (actions[m.name] ? actions[m.name](m.args || {}) : { error: 'unknown action' }); }
    catch { result = { error: 'the action failed' }; }
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'action_result', id: m.id, result }));
  };

  const onMessage = (e) => {
    const m = JSON.parse(e.data);
    switch (m.type) {
      case 'ready': retries = 0; show('listening'); break;
      case 'audio': playPcm16(fromBase64(m.data)); break;
      case 'transcript': addTranscript(m.role === 'user' ? 'user' : 'assistant', m.text); break;
      case 'tool':
        chip(m.ok ? `${t('live_lookup')}${m.count != null ? ` · ${m.count}` : ''}` : t('live_lookup_fail'), m.ok);
        if (!speaking) show('thinking');
        break;
      case 'interrupted':
        stopPlayback();
        endTurn();
        chip(t('live_interrupted'));
        show('listening');
        break;
      case 'guard':  // the server withheld an answer that gave away how Bolti is built
        stopPlayback();
        if (current && current.role === 'assistant') current.el.textContent = m.text; else bubble('assistant', m.text);
        endTurn();
        show('listening');
        break;
      case 'draft': renderDraft(m.draft); break;
      case 'action': runAction(m); break;
      case 'turn_complete': endTurn(); break;
      case 'error': chip(m.message, false); stop(); break;
    }
  };

  // ---- cards. Each one shows what Bolti proposes; only its button writes, through the normal endpoint.
  // Each line of a card, with what removing it means (drop) so the x button and the voice use the same edit.
  const visitItems = (d) => {
    const f = d.fields || {};
    const items = [{ text: d.is_new ? `${d.name} · ${t('draft_new')}` : d.name }];
    const add = (text, drop) => items.push({ text, drop });
    if (f.pregnancy_months) add(`${t('draft_pregnant')}: ${f.pregnancy_months}`, { field: 'pregnancy_months' });
    if (f.child_age_months) add(`${t('draft_child')}: ${f.child_age_months}`, { field: 'child_age_months' });
    if (f.systolic) add(`${t('draft_bp')}: ${f.systolic}/${f.diastolic}`, { field: 'bp' });
    if (f.hemoglobin) add(`${t('draft_hb')}: ${f.hemoglobin}`, { field: 'hemoglobin' });
    if (f.weight_kg) add(`${t('draft_weight')}: ${f.weight_kg} kg`, { field: 'weight_kg' });
    if (f.muac_cm) add(`${t('draft_muac')}: ${f.muac_cm} cm`, { field: 'muac_cm' });
    if (f.birth_weight_kg) add(`${extraText('birth_weight')}: ${f.birth_weight_kg}`, { field: 'birth_weight_kg' });
    (d.vaccines || []).forEach((v, i) => add(`${extraText('vac_title')}: ${pick(v)}`, { field: 'vaccine', value: (f.vaccines_given || [])[i] }));
    (d.symptoms || []).forEach((s, i) => add(pick(s), { field: 'symptom', value: (f.symptoms || [])[i] }));
    (f.medicines || []).forEach((m) => add(`${m.name}: ${m.quantity}`, { field: 'medicine', value: m.name }));
    return items;
  };
  const personItems = (d) => {
    const f = d.fields || {};
    const given = f.kind === 'pregnant' ? f.pregnancy_months : f.child_age_months;
    const items = [{ text: f.name }];
    if (given != null) items.push({ text: `${t(f.kind === 'pregnant' ? 'draft_months' : 'draft_child_age')}: ${given}` });
    items.push(f.address ? { text: `${t('draft_address')}: ${f.address}`, drop: { field: 'address' } }
                         : { text: `${t('draft_address')}: ${t('draft_not_recorded')}` });
    return items;
  };

  const renderDraft = (d) => {
    const card = el('div', 'live-draft');
    card.append(el('p', 'live-draft-title', t(d.kind === 'vaccine' && d.action === 'undo' ? 'draft_vaccine_undo' : (TITLES[d.kind] || 'draft_title'))));
    const body = el('ul', 'live-draft-body');
    const extras = [];
    const actions = el('div', 'live-draft-actions');
    let lines = [];
    let label = t('draft_save');
    let disabled = false;
    let action = null;   // async () => [[chipText, ok], ...]
    let chooseReason = null;
    let monthsField = null, riskEl = null, reasonsEl = null;

    if (d.kind === 'new_person') {
      const f = d.fields || {};
      const isPreg = f.kind === 'pregnant';
      const given = isPreg ? f.pregnancy_months : f.child_age_months;
      lines = [f.name, `${t('draft_address')}: ${f.address || t('draft_not_recorded')}`];
      if (given != null) lines.splice(1, 0, `${t(isPreg ? 'draft_months' : 'draft_child_age')}: ${given}`);
      else {
        // Not said yet: she can type it here, or leave it blank and add it later.
        monthsField = numberField(isPreg ? 'draft_months' : 'draft_child_age', isPreg ? 0.5 : 0, isPreg ? 9.5 : 60, isPreg ? 0.5 : 1);
        extras.push(monthsField.wrap);
      }
      label = t('draft_add_person');
      if ((d.similar || []).length) {
        const note = el('div', 'live-draft-note', t('draft_similar'));
        const list = el('div', 'live-similar');
        d.similar.forEach((s) => list.appendChild(button('btn ghost small', t('draft_open', { name: s.name }),
          () => { window.location.hash = `#/b/${s.id}`; })));
        extras.push(note, list);
        label = t('draft_add_anyway');
      }
      action = async () => {
        const r = await sendChange({ kind: 'add_person', label: f.name, method: 'POST', path: '/api/beneficiaries', json: {
          name: f.name, kind: f.kind, address: f.address,
          pregnancy_months: isPreg ? (monthsField ? monthsField.get() : f.pregnancy_months) : null,
          child_age_months: isPreg ? null : (monthsField ? monthsField.get() : f.child_age_months),
          force: (d.similar || []).length > 0 } });
        return r.queued ? [[t('draft_queued'), true]] : [[t('draft_saved_person'), true]];
      };
    } else if (d.kind === 'change') {
      const [field, c] = Object.entries(d.changes || {})[0] || [];
      lines = [d.name, `${t(FIELD_LABEL[field] || 'draft_name')}: ${c?.old ?? t('draft_not_recorded')} → ${c?.new}`];
      action = async () => {
        try {
          // base = the value the worker heard about; the server refuses the edit if the record has moved on.
          const r = await sendChange({ kind: 'edit_person', label: d.name, method: 'PATCH', path: `/api/beneficiaries/${d.beneficiary_id}`,
            json: { [field]: c.new, base: { [field]: c.old ?? null } } });
          return r.queued ? [[t('draft_queued'), true]] : [[t('draft_saved_change'), true]];
        } catch (err) {
          const conflict = err.body?.detail?.conflicts?.[0];
          if (err.status === 409 && conflict) return [[t('draft_conflict', { value: conflict.current || t('draft_not_recorded') }), false]];
          throw err;
        }
      };
    } else if (d.kind === 'removal') {
      lines = [d.name, t('draft_visit_on', { date: d.date }) + (d.bp ? ` · ${t('draft_bp')} ${d.bp}` : '')];
      if (d.risk) lines.push(t(RISK_KEYS[d.risk] || 'draft_risk_none'));
      let reason = null;
      const pick_ = el('div', 'live-reasons');
      pick_.append(el('p', 'live-draft-note', t('draft_reason')));
      const reasonButtons = REASONS.map(([code, key]) => {
        const b = button('live-reason', t(key), () => {
          reason = code;
          reasonButtons.forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
          primary.disabled = false;
        });
        b.setAttribute('aria-pressed', 'false');
        return b;
      });
      reasonButtons.forEach((b) => pick_.appendChild(b));
      extras.push(pick_);
      chooseReason = (code) => { const k = REASONS.findIndex(([c]) => c === code); if (k < 0) return false; reasonButtons[k].click(); return true; };
      label = t('draft_remove_btn');
      disabled = true;
      action = async () => {
        try {
          const r = await sendChange({ kind: 'remove_visit', label: d.name, method: 'POST', path: `/api/visits/${d.visit_id}/remove`, json: { reason } });
          return r.queued ? [[t('draft_queued'), true]] : [[t('draft_removed'), true]];
        } catch (err) {
          if (err.status === 404) return [[t('draft_gone'), false]];
          throw err;
        }
      };
    } else if (d.kind === 'vaccine') {
      const undo = d.action === 'undo';
      lines = [d.name, `${extraText('vac_title')}: ${pick(d.dose)}`];
      if (!undo && d.given_on) lines.push(t('draft_given_on', { date: d.given_on }));
      label = t(undo ? 'draft_vaccine_undo_btn' : 'draft_vaccine_given');
      action = async () => {
        const base = `/api/beneficiaries/${d.beneficiary_id}/vaccinations`;
        try {
          const r = undo
            ? await sendChange({ kind: 'vaccine_undo', label: d.name, method: 'DELETE', path: `${base}/${d.code}`, json: {} })
            : await sendChange({ kind: 'vaccine_given', label: d.name, method: 'POST', path: base, json: { code: d.code, given_on: d.given_on || null } });
          return r.queued ? [[t('draft_queued'), true]] : [[t(undo ? 'draft_vaccine_undone' : 'draft_vaccine_saved'), true]];
        } catch (err) {
          if (err.status === 404) return [[t('draft_gone'), false]];
          throw err;
        }
      };
    } else if (d.kind === 'archive') {
      // Archiving only hides her. The chip that follows has an Undo that brings her back.
      lines = [d.name, d.village, t('draft_visits_n', { n: d.visits || 0 })];
      if (d.open_alerts) lines.push(t('draft_alerts_n', { n: d.open_alerts }));
      extras.push(el('div', 'live-draft-note', t('draft_archive_note')));
      label = t('draft_archive_btn');
      action = async () => {
        try {
          const r = await sendChange({ kind: 'archive_person', label: d.name, method: 'POST', path: `/api/beneficiaries/${d.beneficiary_id}/archive`, json: {} });
          if (r.queued) return [[t('draft_queued'), true]];
          const restore = async () => { await api(`/api/beneficiaries/${d.beneficiary_id}/restore`, { method: 'POST', json: {} }); return t('draft_restored'); };
          return [[t('draft_archived'), true, restore]];
        } catch (err) {
          if (err.status === 404) return [[t('draft_gone'), false]];
          throw err;
        }
      };
    } else {
      // visit: the risk check and reasons are shown, and the server re-runs them on Save.
      riskEl = el('span', `live-risk ${d.risk}`, t(RISK_KEYS[d.risk] || 'draft_risk_none'));
      extras.push(riskEl);
      const reasons = el('ul', 'live-draft-reasons');
      reasonsEl = reasons;
      (d.reasons || []).forEach((r) => reasons.appendChild(el('li', null, pick(r))));
      extras.push(reasons);
      action = async () => {
        const payload = {
          client_id: newId(), transcript: '', language: LANG_TAG[getLang()] || 'en-IN',
          fields: d.fields, beneficiary_id: d.beneficiary_id,
          recorded_at: new Date().toISOString(), source: 'voice+live',
        };
        const saved = await saveVisit(payload);
        if (saved.queued) return [[t('draft_queued'), true]];
        const v = saved.visit;
        const level = (v.risk && v.risk.level) || d.risk;
        const out = [[`${t('draft_saved')} · ${t(RISK_KEYS[level] || 'draft_risk_none')}`, true]];
        if (level === 'refer') out.push([t('draft_refer_today'), false]);
        return out;
      };
    }

    const editable = d.kind === 'visit' || d.kind === 'new_person';
    const editNote = el('div', 'live-draft-note', t('draft_edited_note'));
    editNote.hidden = true;
    card.append(body, ...extras, editNote);

    const discard = button('btn ghost small', t('draft_discard'), () => { card.remove(); chip(t('draft_discarded')); });
    const risky = d.kind === 'removal' || d.kind === 'archive' || (d.kind === 'vaccine' && d.action === 'undo');
    const primary = button(risky ? 'btn danger small' : 'btn primary small', label, async () => {
      primary.disabled = true;
      discard.disabled = true;
      try {
        const out = await action();
        card.remove();
        out.forEach(([text, ok, undo]) => chip(text, ok, undo));
      } catch (err) {
        primary.disabled = false;
        discard.disabled = false;
        chip(err.status === 409 ? t('draft_similar') : t('draft_fail'), false);
      }
    });
    primary.disabled = disabled;

    // ---- editing: the x on a line, the add row, and the voice all go through applyEdit
    const items = () => (d.kind === 'visit' ? visitItems(d) : d.kind === 'new_person' ? personItems(d) : lines.filter(Boolean).map((text) => ({ text })));
    let applyEdit = null;
    const paintBody = () => {
      body.replaceChildren();
      items().forEach((it) => {
        const li = el('li', null, it.text);
        if (editable && it.drop) {
          const x = button('live-line-x', '\u00d7', () => applyEdit('remove', it.drop.field, it.drop.value));
          x.setAttribute('aria-label', t('draft_remove_line'));
          li.append(x);
        }
        body.appendChild(li);
      });
      if (d.edited) { if (riskEl) riskEl.hidden = true; if (reasonsEl) reasonsEl.hidden = true; editNote.hidden = false; }
      if (d.kind === 'visit') primary.disabled = !visitHasData(d.fields);
      refreshDock();
    };
    if (editable) {
      applyEdit = (op, field, value, extra = {}) => {
        const f = d.fields;
        const done = () => { d.edited = true; paintBody(); return { ok: true, card: items().map((i) => i.text).join('; ') }; };
        if (d.kind === 'new_person') {
          const monthsKey = f.kind === 'pregnant' ? 'pregnancy_months' : 'child_age_months';
          if (op === 'remove') {
            if (field !== 'address') return { error: 'only the address can be removed from this card; to change the months, say the new number' };
            f.address = ''; return done();
          }
          if (field === 'name' || field === 'address') {
            const text = String(value ?? '').trim().slice(0, 80);
            if (field === 'name' && !text) return { error: 'a name is needed' };
            f[field] = text; return done();
          }
          if (field === monthsKey) {
            const v = inRange(field, value);
            if (v == null) return { error: 'that number is out of range' };
            f[monthsKey] = v;
            if (monthsField) { monthsField.wrap.remove(); monthsField = null; }
            return done();
          }
          return { error: 'that field is not on this card' };
        }
        if (op === 'remove') {
          if (field === 'bp') { if (f.systolic == null) return { error: 'blood pressure is not on the card' }; delete f.systolic; delete f.diastolic; return done(); }
          if (RANGES[field]) { if (f[field] == null) return { error: 'that is not on the card' }; delete f[field]; return done(); }
          const group = { symptom: ['symptoms', 'symptoms'], vaccine: ['vaccines_given', 'vaccines'], medicine: ['medicines', null] }[field];
          if (!group) return { error: 'that field is not on this card' };
          const [fk, dk] = group;
          if (!(f[fk] || []).length) return { error: 'that is not on the card' };
          if (value == null || value === '') { delete f[fk]; if (dk) d[dk] = []; return done(); }
          if (field === 'medicine') {
            const keep = f.medicines.filter((m) => m.name.toLowerCase() !== String(value).toLowerCase());
            if (keep.length === f.medicines.length) return { error: 'that medicine is not on the card' };
            if (keep.length) f.medicines = keep; else delete f.medicines;
            return done();
          }
          const i = f[fk].indexOf(value);
          if (i < 0) return { error: 'that is not on the card' };
          f[fk].splice(i, 1); d[dk].splice(i, 1);
          if (!f[fk].length) delete f[fk];
          return done();
        }
        if (field === 'bp') {
          const m = /^\s*(\d{2,3})\s*[\/-]\s*(\d{2,3})\s*$/.exec(String(value));
          const sys = m && inRange('systolic', m[1]), dia = m && inRange('diastolic', m[2]);
          if (sys == null || dia == null) return { error: 'blood pressure should look like 120/80' };
          f.systolic = sys; f.diastolic = dia; return done();
        }
        if (RANGES[field]) {
          const v = inRange(field, value);
          if (v == null) return { error: 'that number is out of range' };
          f[field] = v; return done();
        }
        if (field === 'symptom') {
          f.symptoms ||= []; d.symptoms ||= [];
          if (!f.symptoms.includes(value)) { f.symptoms.push(value); d.symptoms.push(extra.label || { en: value }); }
          return done();
        }
        if (field === 'vaccine') {
          f.vaccines_given ||= []; d.vaccines ||= [];
          if (!f.vaccines_given.includes(value)) { f.vaccines_given.push(value); d.vaccines.push(extra.label || { en: value }); }
          return done();
        }
        if (field === 'medicine') {
          const q = parseInt(extra.quantity, 10);
          if (!Number.isFinite(q) || q < 0 || q > 500) return { error: 'a medicine needs a quantity from 0 to 500' };
          f.medicines = (f.medicines || []).filter((m) => m.name.toLowerCase() !== String(value).toLowerCase());
          f.medicines.push({ name: String(value).slice(0, 80), quantity: q });
          return done();
        }
        return { error: 'that field is not on this card' };
      };
      // A row for adding a field by hand: pick the field, type the value.
      const options = d.kind === 'visit'
        ? [['hemoglobin', t('draft_hb')], ['weight_kg', t('draft_weight')], ['muac_cm', t('draft_muac')], ['bp', t('draft_bp')]]
        : [['address', t('draft_address')], ['name', t('draft_name')]];
      const addRow = el('div', 'live-addrow');
      const sel = document.createElement('select');
      sel.setAttribute('aria-label', t('draft_add_field'));
      options.forEach(([k, label]) => { const o = document.createElement('option'); o.value = k; o.textContent = label; sel.appendChild(o); });
      const inp = document.createElement('input');
      inp.type = 'text'; inp.inputMode = d.kind === 'visit' ? 'decimal' : 'text'; inp.setAttribute('aria-label', t('draft_value'));
      const problem = el('span', 'live-draft-note');
      problem.hidden = true;
      addRow.append(sel, inp, button('btn ghost small', t('draft_add_field'), () => {
        const r = applyEdit('set', sel.value, inp.value);
        problem.hidden = !r.error;
        if (r.error) problem.textContent = t('draft_bad_value'); else inp.value = '';
      }), problem);
      card.append(addRow);
    }
    actions.append(discard, primary);
    card.append(actions);
    paintBody();
    floatHost().appendChild(card);
    scroll();
    // What the worker can do by voice with this card. Risky ones need her clear yes, passed on as `confirmed`.
    cards.push({
      card, kind: d.kind, name: d.name, risky, get summary() { return items().map((i) => i.text).join('; '); },
      edit: applyEdit,
      discard: () => { discard.onclick(); },
      approve: async ({ reason, confirmed } = {}) => {
        if (risky && !confirmed) return { error: 'ask her to say yes to this exact card, then call again with confirmed=true' };
        if (d.kind === 'removal' && !(chooseReason && chooseReason(reason))) return { error: 'ask why: mistake, duplicate or wrong_woman' };
        if (primary.disabled) return { error: 'this card cannot be saved yet' };
        await primary.onclick();
        return card.isConnected ? { error: 'it did not save; the card is still waiting' } : { ok: true, saved: true };
      },
    });
    refreshDock();
  };

  // release() lets go of the socket, the microphone and the speaker. stop() also ends the session.
  const release = () => {
    if (ws) {
      const w = ws; ws = null; w.onclose = null;
      try { if (w.readyState === WebSocket.OPEN) w.send(JSON.stringify({ type: 'end' })); } catch {}
      try { w.close(); } catch {}
    }
    if (proc) { try { proc.disconnect(); } catch {} proc = null; }
    if (stream) { stream.getTracks().forEach((tr) => tr.stop()); stream = null; }
    if (micCtx) { try { micCtx.close(); } catch {} micCtx = null; }
    stopPlayback();
    endTurn();
  };
  const stop = () => { active = false; release(); show('idle'); };

  const start = async () => {
    active = true;
    show('connecting');
    playCtx ||= new AudioContext();
    await playCtx.resume();
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(`${proto}://${location.host}/api/live?token=${encodeURIComponent(localStorage.getItem('bolti.token') || '')}&mode=${mode}`);
    ws.onmessage = onMessage;
    ws.onclose = async (e) => {
      if (!active || e.target !== ws) return;
      if (e.code === 4401) { chip(t('live_signin'), false); stop(); return; }
      if (retries < 2) {  // a long session can drop: reconnect quietly, twice, before giving up
        retries += 1;
        chip(t('live_reconnecting'));
        release();
        try { await start(); } catch { chip(t('live_closed'), false); stop(); }
        return;
      }
      chip(t('live_closed'), false);
      stop();
    };
    await new Promise((resolve, reject) => {
      ws.onopen = resolve;
      ws.onerror = () => reject(new Error(t('live_connect_fail')));
    });

    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    micCtx = new AudioContext({ sampleRate: 16000 });
    const source = micCtx.createMediaStreamSource(stream);
    proc = micCtx.createScriptProcessor(4096, 1, 1);
    proc.onaudioprocess = (ev) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      const f = ev.inputBuffer.getChannelData(0);
      const pcm = new Int16Array(f.length);
      for (let i = 0; i < f.length; i++) {
        const s = Math.max(-1, Math.min(1, f[i]));
        pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      ws.send(JSON.stringify({ type: 'audio', data: toBase64(pcm.buffer) }));
    };
    source.connect(proc);
    proc.connect(micCtx.destination);
  };

  const toggle = async () => {
    if (active) { stop(); return; }
    if (!localStorage.getItem('bolti.token')) { chip(t('live_signin'), false); return; }
    try {
      await start();
    } catch (err) {
      chip(err.name === 'NotAllowedError' ? t('live_mic_denied') : err.message, false);
      stop();
    }
  };

  // A screen shows the session: the orb, the state, and the same thread of messages and cards.
  const attach = (rootEl, { mode: viewMode = 'ask', auto = false } = {}) => {
    rootEl.innerHTML = `
      <section class="live" data-state="idle">
        <div class="live-stage">
          <button type="button" class="live-orb" aria-label="${t('live_tap')}">${ICON_MIC}</button>
          <p class="live-state" aria-live="polite">${t('live_tap')}</p>
        </div>
        <div class="live-thread-slot"></div>
        <p class="live-hint hint">${t(viewMode === 'record' ? 'live_empty_record' : 'live_empty')}</p>
      </section>`;
    const v = { section: rootEl.querySelector('.live'), orb: rootEl.querySelector('.live-orb'), stateEl: rootEl.querySelector('.live-state') };
    rootEl.querySelector('.live-thread-slot').replaceWith(thread);
    v.orb.addEventListener('click', toggle);
    views.add(v);
    paint(v);
    scroll();
    refreshDock();
    // Leaving the screen only lets go of the view. The session itself keeps running.
    const onNav = () => {
      if (!rootEl.isConnected) { views.delete(v); window.removeEventListener('hashchange', onNav); refreshDock(); }
    };
    window.addEventListener('hashchange', onNav);
    if (auto && !active) toggle();
  };

  return {
    thread, toggle, attach, stop, scrollDown: scroll,
    info: () => { cards = cards.filter((c) => c.card.isConnected); return { active, state: uiState, line: lastLine, cards: cards.length, views: views.size }; },
    reset: () => { active = false; release(); thread.replaceChildren(); floatHost().replaceChildren(); cards = []; lastLine = ''; show('idle'); },
  };
}
