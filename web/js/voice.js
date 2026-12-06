// Speech layer: browser speech recognition when available, Gemini transcription as fallback,
// browser speech synthesis or Gemini TTS for read-back and briefings.
import { api, state } from './api.js';

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
export const deviceSttAvailable = () => !!SR;
const LOCALE = { en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN' };

let active = null; // current capture session

/**
 * Start listening. Callbacks: onInterim(text), onLevel(0..1), onState('listening'|'processing'|'idle'), onError(code)
 * Resolves with the final transcript ('' if nothing heard).
 */
export function listen({ lang, onInterim, onLevel, onState, maxMs = 45000, silenceMs = 1800, short = false } = {}) {
  stopListening();
  const engine = pickSttEngine();
  if (engine === 'none') return Promise.reject(Object.assign(new Error('no-stt'), { code: 'no-stt' }));
  return engine === 'device'
    ? listenDevice({ lang, onInterim, onLevel, onState, maxMs, silenceMs: short ? 1200 : silenceMs })
        .catch((e) => {
          // Electron/embedded browsers expose SpeechRecognition but fail with "network"; fall back to Gemini.
          if (['network', 'service-not-allowed', 'language-not-supported', 'start-failed'].includes(e.code) && state.health?.ai) {
            state.sttBroken = true;
            return listenGemini({ lang, onInterim, onLevel, onState, maxMs, silenceMs });
          }
          throw e;
        })
    : listenGemini({ lang, onInterim, onLevel, onState, maxMs, silenceMs: short ? 1300 : silenceMs });
}

export function stopListening() { if (active) active.stop(); }
export const isListening = () => !!active;

export function pickSttEngine() {
  const pref = state.settings.stt;
  const gemini = !!state.health?.ai && navigator.onLine && !!navigator.mediaDevices?.getUserMedia && 'MediaRecorder' in window;
  if (pref === 'gemini' && gemini) return 'gemini';
  if (pref === 'device' && SR) return 'device';
  if (SR && !state.sttBroken && navigator.onLine) return 'device';
  if (gemini) return 'gemini';
  if (SR) return 'device';
  return 'none';
}

async function levelMeter(onLevel) {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Uint8Array(analyser.fftSize);
    let raf = 0, level = 0;
    const tick = () => {
      analyser.getByteTimeDomainData(buf);
      let sum = 0; for (const v of buf) sum += (v - 128) ** 2;
      level = Math.min(1, Math.sqrt(sum / buf.length) / 40);
      onLevel?.(level);
      raf = requestAnimationFrame(tick);
    };
    tick();
    return { stream, get level() { return level; }, close() { cancelAnimationFrame(raf); stream.getTracks().forEach((t) => t.stop()); ctx.close(); onLevel?.(0); } };
  } catch (e) {
    return { stream: null, level: 0, close() {}, error: e };
  }
}

function listenDevice({ lang, onInterim, onLevel, onState, maxMs, silenceMs }) {
  return new Promise(async (resolve, reject) => {
    const rec = new SR();
    rec.lang = LOCALE[lang] || 'en-IN';
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    let finalText = '', interim = '', done = false, silenceTimer, maxTimer, heard = false;
    const meter = await levelMeter(onLevel);
    const finish = (err) => {
      if (done) return; done = true;
      clearTimeout(silenceTimer); clearTimeout(maxTimer);
      meter.close(); active = null; onState?.('idle');
      try { rec.abort(); } catch {}
      if (err && !heard) reject(err); else resolve((finalText + ' ' + interim).replace(/\s+/g, ' ').trim());
    };
    const armSilence = () => { clearTimeout(silenceTimer); silenceTimer = setTimeout(() => { try { rec.stop(); } catch {} setTimeout(() => finish(), 400); }, silenceMs); };
    rec.onresult = (ev) => {
      interim = '';
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const r = ev.results[i];
        if (r.isFinal) finalText += ' ' + r[0].transcript; else interim += r[0].transcript;
      }
      heard = true;
      onInterim?.((finalText + ' ' + interim).replace(/\s+/g, ' ').trim());
      armSilence();
    };
    rec.onerror = (ev) => { if (ev.error === 'no-speech' || ev.error === 'aborted') return finish(); finish(Object.assign(new Error(ev.error), { code: ev.error })); };
    rec.onend = () => finish();
    let started = false;
    rec.onstart = rec.onaudiostart = () => { started = true; };
    // Some embedded/headless browsers expose the API but never start; switch engines instead of hanging.
    setTimeout(() => { if (!started && !done) finish(Object.assign(new Error('stalled'), { code: 'network' })); }, 2500);
    active = { stop: () => { try { rec.stop(); } catch {} setTimeout(() => finish(), 500); } };
    maxTimer = setTimeout(() => active?.stop(), maxMs);
    silenceTimer = setTimeout(() => active?.stop(), 8000); // nothing said at all
    try { rec.start(); onState?.('listening'); } catch (e) { finish(Object.assign(e, { code: 'start-failed' })); }
  });
}

function listenGemini({ lang, onInterim, onLevel, onState, maxMs, silenceMs }) {
  return new Promise(async (resolve, reject) => {
    const meter = await levelMeter(onLevel);
    if (!meter.stream) return reject(Object.assign(new Error('mic'), { code: 'not-allowed' }));
    const mime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'].find((m) => MediaRecorder.isTypeSupported?.(m)) || '';
    const recorder = new MediaRecorder(meter.stream, mime ? { mimeType: mime } : undefined);
    const chunks = [];
    let spoke = false, quietSince = 0, done = false;
    const started = Date.now();
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    recorder.onstop = async () => {
      meter.close(); clearInterval(watch);
      if (!spoke) { active = null; onState?.('idle'); return resolve(''); }
      onState?.('processing');
      onInterim?.('…');
      try {
        const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
        const form = new FormData();
        form.append('audio', blob, 'note.webm');
        form.append('lang', lang);
        const { text } = await api('/api/transcribe', { method: 'POST', body: form });
        onInterim?.(text);
        resolve(text);
      } catch (e) { reject(Object.assign(e, { code: 'transcribe-failed' })); }
      finally { active = null; onState?.('idle'); }
    };
    const stop = () => { if (done) return; done = true; if (recorder.state !== 'inactive') recorder.stop(); };
    const watch = setInterval(() => {
      const lvl = meter.level;
      if (lvl > 0.12) { spoke = true; quietSince = 0; }
      else if (spoke) { quietSince ||= Date.now(); if (Date.now() - quietSince > silenceMs) stop(); }
      if (!spoke && Date.now() - started > 8000) stop();
      if (Date.now() - started > maxMs) stop();
    }, 100);
    active = { stop };
    recorder.start(250);
    onState?.('listening');
    onInterim?.('');
  });
}

// ------------------------------------------------------------------ speaking
let currentAudio = null;
let voicesReady = new Promise((r) => {
  if (!('speechSynthesis' in window)) return r([]);
  const v = speechSynthesis.getVoices();
  if (v.length) return r(v);
  speechSynthesis.onvoiceschanged = () => r(speechSynthesis.getVoices());
  setTimeout(() => r(speechSynthesis.getVoices()), 1200);
});

async function deviceVoice(lang) {
  const voices = await voicesReady;
  const loc = LOCALE[lang];
  return voices.find((v) => v.lang === loc && /google/i.test(v.name)) || voices.find((v) => v.lang === loc)
    || voices.find((v) => v.lang?.startsWith(lang + '-')) || null;
}

export function stopSpeaking() {
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  if (currentAudio) { currentAudio.pause(); currentAudio = null; }
}

/** Speak text; resolves when finished. */
export async function speak(text, lang, { onStart } = {}) {
  stopSpeaking();
  if (!text) return;
  const pref = state.settings.tts;
  const voice = 'speechSynthesis' in window ? await deviceVoice(lang) : null;
  const useGemini = state.health?.ai && navigator.onLine && (pref === 'gemini' || (pref === 'auto' && !voice));
  if (useGemini) {
    try {
      const blob = await api('/api/tts', { method: 'POST', json: { text, lang }, raw: true }).then((r) => r.blob());
      const audio = new Audio(URL.createObjectURL(blob));
      currentAudio = audio;
      onStart?.();
      await new Promise((res) => { audio.onended = res; audio.onerror = res; audio.play().catch(res); });
      if (currentAudio === audio) currentAudio = null;
      return;
    } catch { /* fall through to the device voice */ }
  }
  if (!('speechSynthesis' in window)) return;
  await new Promise((res) => {
    const u = new SpeechSynthesisUtterance(text);
    u.lang = LOCALE[lang] || 'en-IN';
    if (voice) u.voice = voice;
    u.rate = lang === 'en' ? 0.95 : 0.9;
    u.onstart = () => onStart?.();
    u.onend = res; u.onerror = res;
    speechSynthesis.speak(u);
    setTimeout(res, 20000 + text.length * 120);
  });
}

export async function hasDeviceVoice(lang) { return !!(await deviceVoice(lang)); }
