// host.js — the bridge between the Study Atlas page and the Blood core (planner_core.wasm).
//
// ABI (verified against the committed module):
//   u64        -> BigInt in JavaScript
//   [u64]      -> (pointer: number, length: number), 8 bytes per element, little-endian
//   memory     -> exported WebAssembly.Memory
//   blood_alloc(n, align) / blood_free(ptr, n) -> scratch memory for slices
// The module needs no imports.
//
// Application API (synchronous once the core is loaded):
//   getDayTasks(day)              -> number
//   getDayDone(day, masks)        -> number
//   getDayProgress(day, masks)    -> number, basis points 0..10000
//   getTotalDone(masks)           -> number
//   getStreak(today, masks)       -> number
//   getPace(today, masks)         -> number, x10
//   getSubjectTotal(k)            -> number (1 English, 2 SST, 3 ICT, 4 Grammar, 5 Science, 6 Review)
//   getSubjectDone(k, masks)      -> number
// `masks` is an array of BigInt (or number) per day: bit k of masks[d] is task k of day d.
// Use masksFromDone(dayCounts, isDone) to build it from the page's ticked ids.

const REQUIRED = ['day_tasks', 'day_done', 'day_bp', 'done_total', 'streak', 'pace_x10', 'subj_total', 'subj_done', 'today_index', 'overdue_tasks', 'overdue_days', 'first_pending_day', 'day_complete'];

export async function loadCore(url = 'planner_core.wasm') {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) throw new Error('planner_core.wasm: HTTP ' + res.status);
  return loadCoreBytes(await res.arrayBuffer());
}

export function loadCoreBytes(bytes) {
  return WebAssembly.instantiate(bytes, {}).then(({ instance }) => new PlannerCore(instance.exports));
}

/** Build the per-day masks from the page's ticked task ids. */
export function masksFromDone(dayCounts, isDone) {
  const masks = new Array(dayCounts.length).fill(0n);
  let id = 0;
  for (let d = 0; d < dayCounts.length; d++) {
    let m = 0n;
    for (let k = 0; k < dayCounts[d]; k++, id++) {
      if (isDone(id)) m |= 1n << BigInt(k);
    }
    masks[d] = m;
  }
  return masks;
}

export class PlannerCore {
  constructor(e) {
    if (!(e.memory instanceof WebAssembly.Memory)) throw new Error('planner_core.wasm: no memory export');
    const missing = REQUIRED.filter((n) => typeof e[n] !== 'function');
    if (missing.length) throw new Error('planner_core.wasm: missing exports: ' + missing.join(', '));
    this.e = e;
    this.ptr = 0;
    this.cap = 0;
  }

  /** Write the masks slice into wasm memory; returns its length. Reallocates only when it grows. */
  _slice(masks) {
    const len = masks.length;
    if (!this.ptr || this.cap < len) {
      if (this.ptr) this.e.blood_free(this.ptr, this.cap * 8);
      this.ptr = this.e.blood_alloc(len * 8, 8);
      this.cap = len;
      if (!this.ptr) throw new Error('planner_core.wasm: out of memory');
    }
    const view = new BigUint64Array(this.e.memory.buffer, this.ptr, len);
    for (let i = 0; i < len; i++) view[i] = BigInt(masks[i] ?? 0);
    return len;
  }

  getDayTasks(day) {
    return Number(this.e.day_tasks(BigInt(day | 0)));
  }

  getDayDone(day, masks) {
    const len = this._slice(masks);
    return Number(this.e.day_done(BigInt(day | 0), this.ptr, len));
  }

  getDayProgress(day, masks) {
    const len = this._slice(masks);
    return Number(this.e.day_bp(BigInt(day | 0), this.ptr, len));
  }

  getTotalDone(masks) {
    const len = this._slice(masks);
    return Number(this.e.done_total(this.ptr, len));
  }

  getStreak(today, masks) {
    const len = this._slice(masks);
    return Number(this.e.streak(BigInt(today | 0), this.ptr, len));
  }

  getPace(today, masks) {
    const len = this._slice(masks);
    return Number(this.e.pace_x10(BigInt(today | 0), this.ptr, len));
  }

  getTodayIndex(ymd) {
    return Number(this.e.today_index(BigInt(ymd | 0)));
  }

  getOverdueTasks(today, masks) {
    const len = this._slice(masks);
    return Number(this.e.overdue_tasks(BigInt(today | 0), this.ptr, len));
  }

  getOverdueDays(today, masks) {
    const len = this._slice(masks);
    return Number(this.e.overdue_days(BigInt(today | 0), this.ptr, len));
  }

  getFirstPendingDay(from, masks) {
    const len = this._slice(masks);
    return Number(this.e.first_pending_day(BigInt(from | 0), this.ptr, len));
  }

  isDayComplete(day, masks) {
    const len = this._slice(masks);
    return this.e.day_complete(BigInt(day | 0), this.ptr, len) === 1n;
  }

  getSubjectTotal(k) {
    return Number(this.e.subj_total(BigInt(k | 0)));
  }

  getSubjectDone(k, masks) {
    const len = this._slice(masks);
    return Number(this.e.subj_done(BigInt(k | 0), this.ptr, len));
  }

  dispose() {
    if (this.ptr) this.e.blood_free(this.ptr, this.cap * 8);
    this.ptr = 0;
    this.cap = 0;
  }
}
