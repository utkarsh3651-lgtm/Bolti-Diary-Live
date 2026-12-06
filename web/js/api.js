// API client, app state, offline cache and the offline visit queue (IndexedDB).
const saved = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };

export const state = {
  token: localStorage.getItem('bolti.token'),
  user: saved('bolti.user', null),
  lang: localStorage.getItem('bolti.lang') || 'en',
  settings: { stt: 'auto', tts: 'auto', autoReadback: true, voiceConfirm: true, voiceOnly: true, ...saved('bolti.settings', {}) },
  health: saved('bolti.health', null),
  sttBroken: false,
};

export function persist() {
  localStorage.setItem('bolti.lang', state.lang);
  localStorage.setItem('bolti.settings', JSON.stringify(state.settings));
  if (state.token) localStorage.setItem('bolti.token', state.token); else localStorage.removeItem('bolti.token');
  localStorage.setItem('bolti.user', JSON.stringify(state.user));
}

export class ApiError extends Error {
  constructor(message, status, body) { super(message); this.status = status; this.body = body; }
}

export async function api(path, { method = 'GET', json, body, raw = false, cache = false } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
  let res;
  try {
    res = await fetch(path, { method, headers, body });
  } catch (e) {
    if (cache) {
      const hit = saved(`bolti.cache.${state.user?.id}.${path}`, null);
      if (hit) return { ...hit, __offline: true };
    }
    throw new ApiError('offline', 0);
  }
  if (res.status === 401 && state.token) {
    window.dispatchEvent(new Event('bolti:signed-out'));
  }
  if (!res.ok) {
    let data = null; try { data = await res.json(); } catch {}
    throw new ApiError(data?.detail || data?.error || res.statusText, res.status, data);
  }
  if (raw) return res;
  const data = await res.json();
  if (cache) try { localStorage.setItem(`bolti.cache.${state.user?.id}.${path}`, JSON.stringify(data)); } catch {}
  return data;
}

// ------------------------------------------------------------------ offline queue
const DB = 'bolti-diary', STORE = 'pending-visits';
function idb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 2);
    req.onupgradeneeded = () => { if (!req.result.objectStoreNames.contains(STORE)) req.result.createObjectStore(STORE, { keyPath: 'client_id' }); };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
async function tx(mode, fn) {
  const db = await idb();
  return new Promise((resolve, reject) => {
    const t = db.transaction(STORE, mode);
    const out = fn(t.objectStore(STORE));
    t.oncomplete = () => { db.close(); resolve(out?.result ?? out); };
    t.onerror = () => { db.close(); reject(t.error); };
  });
}
export const queue = {
  add: (visit) => tx('readwrite', (s) => s.put({ ...visit, worker_id: state.user?.id })),
  all: () => tx('readonly', (s) => s.getAll()).then((r) => (r || []).filter((v) => v.worker_id === state.user?.id)),
  remove: (id) => tx('readwrite', (s) => s.delete(id)),
};

let syncing = null;
/** Push queued visits. Each has a client_id, so a retry never creates a duplicate. */
export function syncQueue() {
  if (syncing) return syncing;
  syncing = (async () => {
    const pending = await queue.all();
    let sent = 0;
    for (const v of pending) {
      if (!navigator.onLine) break;
      try {
        await api('/api/visits', { method: 'POST', json: v });
        await queue.remove(v.client_id);
        sent++;
      } catch (e) {
        if (e.status && e.status < 500 && e.status !== 401) await queue.remove(v.client_id); // invalid; drop
        else break;
      }
    }
    window.dispatchEvent(new CustomEvent('bolti:queue', { detail: { sent } }));
    return sent;
  })().finally(() => { syncing = null; });
  return syncing;
}
