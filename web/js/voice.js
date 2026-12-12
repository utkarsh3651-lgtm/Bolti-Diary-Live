// Speech layer. All listening goes through Gemini on Vertex AI (the phone records, the server transcribes).
// Read-back and briefings use Gemini TTS when online; the phone's own voice is only a fallback when offline.
import { api, state } from './api.js';

const LOCALE = { en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN', bn: 'bn-IN', te: 'te-IN' };

let active = null; // current capture session

/**
 * Start listening. Callbacks: onInterim(text), onLevel(0..1), onState('listening'|'processing'|'idle')
 * Resolves with the final transcript ('' if nothing heard). Rejects with code 'no-stt' when offline.
 */
export function listen({ lang, onInterim, onLevel, onState, maxMs = 45000, silenceMs = 1800, short = false } = {}) {
  stopListening();
  const engine = pickSttEngine();
  if (engine === 'none') return Promise.reject(Object.assign(new Error('no-stt'), { code: 'no-stt' }));
  if (engine === 'device') return listenDevice({ lang, onInterim, onLevel, onState, maxMs, silenceMs: short ? 1300 : silenceMs });
  return listenGemini({ lang, onInterim, onLevel, onState, maxMs, silenceMs: short ? 1300 : silenceMs });
}

export function stopListening() { if (active) active.stop(); }
export const isListening = () => !!active;

const DeviceSR = () => window.SpeechRecognition || window.webkitSpeechRecognition || null;

/**
 * Which engine hears the worker.
 *   gemini  the phone records and the server transcribes (best accuracy, needs a network)
 *   device  the phone's own recogniser, used only when there is no network. It works only if the phone has an
 *           offline speech pack for the language; otherwise it stops with 'no-stt' and the worker types the note.
 *   none    nothing is available: type the note.
 */
export function pickSttEngine() {
  const ready = !!state.health?.ai && navigator.onLine && !!navigator.mediaDevices?.getUserMedia && 'MediaRecorder' in window;
  if (ready) return 'gemini';
  return !navigator.onLine && DeviceSR() ? 'device' : 'none';
}

/** Offline dictation with the phone's own speech recogniser. Asks the browser to keep the audio on the phone. */
function listenDevice({ lang, onInterim, onLevel, onState, maxMs, silenceMs }) {
  return new Promise((resolve, reject) => {
    const rec = new (DeviceSR())();
    rec.lang = LOCALE[lang] || 'en-IN';
    rec.interimResults = true; rec.continuous = true; rec.maxAlternatives = 1;
    if ('processLocally' in rec) rec.processLocally = true; // never send audio away; fails if no offline pack
    let text = '', interim = '', done = false, quiet = null;
    const finish = (err) => {
      if (done) return; done = true;
      clearTimeout(quiet); clearTimeout(cap); active = null; onState?.('idle');
      if (err) reject(Object.assign(new Error('no-stt'), { code: 'no-stt', cause: err })); else resolve((text + ' ' + interim).trim());
    };
    const bump = () => { clearTimeout(quiet); quiet = setTimeout(() => rec.stop(), silenceMs + 1200); };
    const cap = setTimeout(() => rec.stop(), maxMs);
    rec.onresult = (ev) => {
      interim = '';
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const r = ev.results[i];
        if (r.isFinal) text += ' ' + r[0].transcript; else interim += r[0].transcript;
      }
      onInterim?.((text + ' ' + interim).trim()); bump();
    };
    rec.onerror = (ev) => finish(ev.error === 'no-speech' || ev.error === 'aborted' ? null : ev.error || 'error');
    rec.onend = () => finish();
    active = { stop: () => { try { rec.stop(); } catch { /* already stopped */ } } };
    onState?.('listening');
    try { rec.start(); bump(); } catch (e) { finish(e.message || 'error'); }
  });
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
  // Gemini TTS whenever the server is reachable; the phone's voice only when it is not.
  const useGemini = state.health?.ai && navigator.onLine;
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
