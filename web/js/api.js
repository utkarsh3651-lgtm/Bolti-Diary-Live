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
// Visits and changes (edits, removals, new people) wait on the phone when the server cannot be reached.
// Every item has a client_id, so a retry is applied once. A refusal from the server is kept for the worker
// to decide (retry, keep mine, use theirs, save as new, discard); nothing is dropped silently.
const DB = 'bolti-diary', VISITS = 'pending-visits', CHANGES = 'pending-changes';
function idb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 3);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(VISITS)) db.createObjectStore(VISITS, { keyPath: 'client_id' });
      if (!db.objectStoreNames.contains(CHANGES)) db.createObjectStore(CHANGES, { keyPath: 'client_id' });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
async function tx(store, mode, fn) {
  const db = await idb();
  return new Promise((resolve, reject) => {
    const t = db.transaction(store, mode);
    const out = fn(t.objectStore(store));
    t.oncomplete = () => { db.close(); resolve(out?.result ?? out); };
    t.onerror = () => { db.close(); reject(t.error); };
  });
}
async function patchItem(store, id, patch) {
  const cur = await tx(store, 'readonly', (s) => s.get(id));
  if (cur) await tx(store, 'readwrite', (s) => s.put({ ...cur, ...patch }));
}
const mine = (v) => v.worker_id === state.user?.id;
const byCreated = (a, b) => String(a.created || '').localeCompare(String(b.created || ''));
const newId = () => (globalThis.crypto?.randomUUID ? crypto.randomUUID() : `c-${Date.now()}-${Math.random().toString(16).slice(2)}`);

export const queue = {
  add: (visit) => tx(VISITS, 'readwrite', (s) => s.put({ ...visit, worker_id: state.user?.id, status: 'queued', created: new Date().toISOString() })),
  all: () => tx(VISITS, 'readonly', (s) => s.getAll()).then((r) => (r || []).filter(mine)),
  remove: (id) => tx(VISITS, 'readwrite', (s) => s.delete(id)),
};
export const changes = {
  put: (op) => tx(CHANGES, 'readwrite', (s) => s.put(op)),
  all: () => tx(CHANGES, 'readonly', (s) => s.getAll()).then((r) => (r || []).filter(mine).sort(byCreated)),
  remove: (id) => tx(CHANGES, 'readwrite', (s) => s.delete(id)),
};

const isNetworkFailure = (e) => e.status === 0 || e.status >= 500;

/** Save a visit now, or keep it on the phone if the server cannot be reached. Refusals are thrown to the caller. */
export async function saveVisit(payload) {
  try {
    return { queued: false, visit: await api('/api/visits', { method: 'POST', json: payload }) };
  } catch (e) {
    if (!isNetworkFailure(e)) throw e;
    await queue.add(payload);
    window.dispatchEvent(new CustomEvent('bolti:queue', { detail: { queued: 1 } }));
    return { queued: true, client_id: payload.client_id };
  }
}

/**
 * Send a change (edit, removal, new person). If the server cannot be reached, it waits on the phone.
 * Refusals (409 conflict or similar name, 400, 404) are thrown so the worker sees them at once.
 */
export async function sendChange({ kind, label, method, path, json }) {
  const client_id = json?.client_id || newId();
  const body = { ...(json || {}), client_id };
  try {
    return { queued: false, result: await api(path, { method, json: body }) };
  } catch (e) {
    if (!isNetworkFailure(e)) throw e;
    await changes.put({ client_id, kind, label, method, path, json: body, status: 'queued', worker_id: state.user?.id, created: new Date().toISOString() });
    window.dispatchEvent(new CustomEvent('bolti:queue', { detail: { queued: 1 } }));
    return { queued: true, client_id };
  }
}

const refusalReason = (e) => {
  if (e.status === 409) return e.body?.detail?.conflicts ? 'conflict' : 'similar';
  return 'refused';
};

let syncing = null;
/** Send what is waiting, oldest first. Visits go first, then changes in the order they were made. */
export function syncQueue() {
  if (syncing) return syncing;
  syncing = (async () => {
    let sent = 0, gone = 0;
    const visits = (await queue.all()).filter((v) => v.status !== 'rejected').sort(byCreated);
    for (const v of visits) {
      if (!navigator.onLine) break;
      try {
        await api('/api/visits', { method: 'POST', json: v });
        await queue.remove(v.client_id);
        sent++;
      } catch (e) {
        if (isNetworkFailure(e) || e.status === 401) break;
        await patchItem(VISITS, v.client_id, { status: 'rejected', reason: refusalReason(e), message: String(e.message || '') });
      }
    }
    for (const op of (await changes.all()).filter((c) => c.status !== 'rejected')) {
      if (!navigator.onLine) break;
      try {
        await api(op.path, { method: op.method, json: op.json });
        await changes.remove(op.client_id);
        sent++;
      } catch (e) {
        if (isNetworkFailure(e) || e.status === 401) break;
        if (e.status === 404) { await changes.remove(op.client_id); gone++; continue; } // already removed or deleted elsewhere
        const detail = e.body?.detail || {};
        await patchItem(CHANGES, op.client_id, {
          status: 'rejected', reason: refusalReason(e), message: String(e.message || ''),
          conflicts: detail.conflicts || null, current: detail.current || null, similar: detail.similar || null,
        });
      }
    }
    window.dispatchEvent(new CustomEvent('bolti:queue', { detail: { sent, gone } }));
    return sent;
  })().finally(() => { syncing = null; });
  return syncing;
}

/** Everything the worker must decide: refused visits and refused changes. */
export async function refusedItems() {
  const [v, c] = await Promise.all([queue.all(), changes.all()]);
  return [
    ...v.filter((x) => x.status === 'rejected').map((x) => ({ ...x, store: 'visit' })),
    ...c.filter((x) => x.status === 'rejected').map((x) => ({ ...x, store: 'change' })),
  ];
}

/** How many items are still waiting to be sent. */
export async function waitingCount() {
  const [v, c] = await Promise.all([queue.all(), changes.all()]);
  return v.filter((x) => x.status !== 'rejected').length + c.filter((x) => x.status !== 'rejected').length;
}

/**
 * The worker's decision on a refused item.
 *  retry      send it again as it is
 *  keep_mine  send the same change on top of the value the server now has (only for conflicts)
 *  use_theirs drop my change and keep what the server has
 *  keep_new   the similar name is a different person: add them anyway
 *  discard    drop it
 */
export async function decide(item, action) {
  if (item.store === 'visit') {
    if (action === 'discard') return queue.remove(item.client_id);
    return patchItem(VISITS, item.client_id, { status: 'queued', reason: null, message: null });
  }
  if (action === 'discard' || action === 'use_theirs') return changes.remove(item.client_id);
  if (action === 'keep_mine') {
    const base = Object.fromEntries((item.conflicts || []).map((c) => [c.field, c.current]));
    const json = { ...item.json, base: { ...(item.json.base || {}), ...base } };
    return changes.put({ ...stripRefusal(item), json, status: 'queued' });
  }
  if (action === 'keep_new') return changes.put({ ...stripRefusal(item), json: { ...item.json, force: true }, status: 'queued' });
  return changes.put({ ...stripRefusal(item), status: 'queued' }); // retry
}
function stripRefusal(item) {
  const { store, conflicts, current, similar, reason, message, ...rest } = item;
  return rest;
}
