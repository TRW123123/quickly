/**
 * Lightweight in-memory Stale-While-Revalidate (SWR) cache for the mobile hub.
 *
 * - Entries are considered fresh for `ttlMs` (default 60s).
 * - Stale entries can still be read synchronously via `getCached(key)` so tabs
 *   and filter pills render immediately without flickering.
 * - Concurrent fetches for the same key share a single in-flight promise
 *   (no duplicate requests between MobileShell and child tabs).
 * - Mutations invalidate affected keys / prefixes so the next load fetches fresh data.
 */

export const DEFAULT_TTL_MS = 60_000;

/** @type {Map<string, { data: any, updatedAt: number }>} */
const _store = new Map();

/** @type {Map<string, Promise<any>>} */
const _inflight = new Map();

/** @type {Map<string, Set<(data: any) => void>>} */
const _listeners = new Map();

function _notify(key, data) {
  const set = _listeners.get(key);
  if (!set) return;
  set.forEach((fn) => {
    try {
      fn(data);
    } catch {
      /* ignore listener errors */
    }
  });
}

/** Return cached data for `key` (even if stale), or `undefined` on cache miss. */
export function getCached(key) {
  const entry = _store.get(key);
  return entry ? entry.data : undefined;
}

/** Return true if `key` is cached and younger than `ttlMs`. */
export function isFresh(key, ttlMs = DEFAULT_TTL_MS) {
  const entry = _store.get(key);
  if (!entry) return false;
  return Date.now() - entry.updatedAt < ttlMs;
}

/** Store `data` under `key` with the current timestamp and notify subscribers. */
export function setCached(key, data) {
  _store.set(key, { data, updatedAt: Date.now() });
  _notify(key, data);
  return data;
}

/**
 * Subscribe to cache updates for a specific key.
 * Returns an unsubscribe function.
 */
export function subscribeCache(key, listener) {
  let set = _listeners.get(key);
  if (!set) {
    set = new Set();
    _listeners.set(key, set);
  }
  set.add(listener);
  return () => {
    set.delete(listener);
    if (set.size === 0) _listeners.delete(key);
  };
}

/**
 * Fetch with SWR + in-flight deduplication.
 *
 * - If `!force` and the entry is still fresh (< `ttlMs`), resolves immediately
 *   with the cached value without calling `fetcher`.
 * - If a request for `key` is already in flight (and `!force`), reuses it.
 * - Otherwise calls `fetcher()`, caches the result, and notifies subscribers.
 */
export function fetchCached(key, fetcher, { force = false, ttlMs = DEFAULT_TTL_MS } = {}) {
  if (!force && isFresh(key, ttlMs)) {
    return Promise.resolve(_store.get(key).data);
  }

  if (!force && _inflight.has(key)) {
    return _inflight.get(key);
  }

  const promise = Promise.resolve()
    .then(() => fetcher())
    .then((data) => {
      // Only write if this promise wasn't superseded by an invalidation or newer force fetch.
      if (_inflight.get(key) === promise) {
        _inflight.delete(key);
      }
      return setCached(key, data);
    })
    .catch((err) => {
      if (_inflight.get(key) === promise) {
        _inflight.delete(key);
      }
      throw err;
    });

  _inflight.set(key, promise);
  return promise;
}

/** Invalidate a single exact cache key. */
export function invalidateKey(key) {
  _store.delete(key);
  _inflight.delete(key);
}

/** Invalidate all cache keys that start with `prefix`. */
export function invalidatePrefix(prefix) {
  for (const k of Array.from(_store.keys())) {
    if (k.startsWith(prefix)) _store.delete(k);
  }
  for (const k of Array.from(_inflight.keys())) {
    if (k.startsWith(prefix)) _inflight.delete(k);
  }
}

/** Common mobile cache key builders. */
export const MOBILE_CACHE_KEYS = {
  overview: '/mobile/hub/overview',
  numbersPrefix: '/mobile/hub/numbers',
  numbers: (period = '14d') => `/mobile/hub/numbers?period=${period}`,
  crmPrefix: '/mobile/hub/crm',
  crm: (tab) => `/mobile/hub/crm?tab=${tab}`,
  repliesPrefix: '/mobile/replies',
  replies: (filter, includeAuto) => `/mobile/replies?filter=${filter}&include_auto=${includeAuto}`,
  replyDetail: (id) => `/mobile/replies/${id}`,
};
