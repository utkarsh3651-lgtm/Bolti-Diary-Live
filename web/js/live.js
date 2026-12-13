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
const pick = (obj) => (obj && (obj[getLang()] || obj.en)) || '';
const newId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);
const el = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text != null) x.textContent = text; return x; };
const button = (cls, label, onClick) => { const b = el('button', cls, label); b.type = 'button'; b.onclick = onClick; return b; };

const ICON_MIC = '<svg viewBox="0 0 24 24" width="40" height="40" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
const ICON_STOP = '<svg viewBox="0 0 24 24" width="36" height="36" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';

export function mountLive(root, { mode = 'ask' } = {}) {
  root.innerHTML = `
    <section class="live" data-state="idle">
      <div class="live-stage">
        <button type="button" class="live-orb" aria-label="${t('live_tap')}">${ICON_MIC}</button>
        <p class="live-state" aria-live="polite">${t('live_tap')}</p>
      </div>
      <div class="live-thread" aria-live="polite"></div>
      <p class="live-hint hint">${t(mode === 'record' ? 'live_empty_record' : 'live_empty')}</p>
    </section>`;
  const section = root.querySelector('.live');
  const orb = root.querySelector('.live-orb');
  const stateEl = root.querySelector('.live-state');
  const thread = root.querySelector('.live-thread');
  const token = localStorage.getItem('bolti.token');

  let active = false, ws = null, stream = null, micCtx = null, proc = null, playCtx = null;
  let playhead = 0, sources = [], speaking = false, current = null;

  const show = (state) => {
    const labels = { idle: 'live_tap', connecting: 'live_connecting', listening: 'live_listening',
                     thinking: 'live_thinking', speaking: 'live_speaking' };
    section.dataset.state = state;
    stateEl.textContent = t(labels[state] || 'live_tap');
    orb.innerHTML = state === 'idle' ? ICON_MIC : ICON_STOP;
    orb.setAttribute('aria-label', state === 'idle' ? t('live_tap') : t('live_stop'));
  };

  const scroll = () => { thread.scrollTop = thread.scrollHeight; };
  const bubble = (role, text) => {
    const x = el('div', `msg ${role === 'user' ? 'me' : 'bot'}`, text);
    thread.appendChild(x);
    scroll();
    return x;
  };
  // `undo` (optional) is an async function that reverses the change and returns the new chip text.
  const chip = (text, ok = true, undo = null) => {
    const c = el('div', `live-chip${ok ? '' : ' fail'}`, text);
    if (undo) {
      const b = button('live-chip-undo', t('draft_undo'), async () => {
        b.disabled = true;
        try { c.textContent = await undo(); } catch { c.textContent = t('draft_fail'); c.classList.add('fail'); }
      });
      c.append(' ', b);
    }
    thread.appendChild(c);
    scroll();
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

  const onMessage = (e) => {
    const m = JSON.parse(e.data);
    switch (m.type) {
      case 'ready': show('listening'); break;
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
      case 'turn_complete': endTurn(); break;
      case 'error': chip(m.message, false); stop(); break;
    }
  };

  // ---- cards. Each one shows what Bolti proposes; only its button writes, through the normal endpoint.
  const visitLines = (d) => {
    const f = d.fields || {};
    const lines = [d.is_new ? `${d.name} · ${t('draft_new')}` : d.name];
    if (f.pregnancy_months) lines.push(`${t('draft_pregnant')}: ${f.pregnancy_months}`);
    if (f.child_age_months) lines.push(`${t('draft_child')}: ${f.child_age_months}`);
    if (f.systolic) lines.push(`${t('draft_bp')}: ${f.systolic}/${f.diastolic}`);
    if (f.hemoglobin) lines.push(`${t('draft_hb')}: ${f.hemoglobin}`);
    if (f.weight_kg) lines.push(`${t('draft_weight')}: ${f.weight_kg} kg`);
    if (f.muac_cm) lines.push(`${t('draft_muac')}: ${f.muac_cm} cm`);
    if (f.birth_weight_kg) lines.push(`${extraText('birth_weight')}: ${f.birth_weight_kg}`);
    (d.vaccines || []).forEach((v) => lines.push(`${extraText('vac_title')}: ${pick(v)}`));
    (d.symptoms || []).forEach((s) => lines.push(pick(s)));
    (f.medicines || []).forEach((m) => lines.push(`${m.name}: ${m.quantity}`));
    return lines;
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

    if (d.kind === 'new_person') {
      const f = d.fields || {};
      const isPreg = f.kind === 'pregnant';
      const given = isPreg ? f.pregnancy_months : f.child_age_months;
      let monthsField = null;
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
      lines = visitLines(d);
      extras.push(el('span', `live-risk ${d.risk}`, t(RISK_KEYS[d.risk] || 'draft_risk_none')));
      const reasons = el('ul', 'live-draft-reasons');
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

    lines.forEach((ln) => { if (ln) body.appendChild(el('li', null, ln)); });
    card.append(body, ...extras);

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
    actions.append(discard, primary);
    card.append(actions);
    thread.appendChild(card);
    scroll();
  };

  const stop = () => {
    active = false;
    if (ws) {
      try { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'end' })); } catch {}
      try { ws.close(); } catch {}
      ws = null;
    }
    if (proc) { try { proc.disconnect(); } catch {} proc = null; }
    if (stream) { stream.getTracks().forEach((tr) => tr.stop()); stream = null; }
    if (micCtx) { try { micCtx.close(); } catch {} micCtx = null; }
    stopPlayback();
    endTurn();
    show('idle');
  };

  const start = async () => {
    active = true;
    show('connecting');
    playCtx ||= new AudioContext();
    await playCtx.resume();
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(`${proto}://${location.host}/api/live?token=${encodeURIComponent(token)}&mode=${mode}`);
    ws.onmessage = onMessage;
    ws.onclose = (e) => {
      if (!active) return;
      chip(e.code === 4401 ? t('live_signin') : t('live_closed'), false);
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

  orb.addEventListener('click', async () => {
    if (active) { stop(); return; }
    if (!token) { chip(t('live_signin'), false); return; }
    try {
      await start();
    } catch (err) {
      chip(err.name === 'NotAllowedError' ? t('live_mic_denied') : err.message, false);
      stop();
    }
  });

  // Release the mic and the socket when the worker leaves this screen.
  const onNav = () => {
    if (!root.isConnected) { stop(); window.removeEventListener('hashchange', onNav); }
  };
  window.addEventListener('hashchange', onNav);
}
