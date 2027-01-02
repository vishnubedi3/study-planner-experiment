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

const REQUIRED = ['day_tasks', 'day_done', 'day_bp', 'done_total', 'streak', 'pace_x10', 'subj_total', 'subj_done', 'today_index', 'overdue_tasks', 'overdue_days', 'first_pending_day', 'day_complete', 'task_matches', 'task_visible', 'day_shown', 'toast_show', 'toast_age', 'toast_dismiss', 'toast_undo_task', 'toast_undo_to', 'toast_visible', 'toast_task', 'toast_day_done', 'route_resolve', 'route_valid', 'route_default', 'palette_count', 'palette_item', 'palette_next', 'palette_prev', 'palette_clamp', 'action_len', 'action_code', 'sync_init', 'sync_stamp', 'sync_saved', 'sync_pull', 'sync_take_remote', 'sync_take_empty', 'sync_take_local', 'sync_queue', 'sync_replay_due', 'sync_state_local', 'sync_state_ready', 'sync_state_push', 'sync_clear_push', 'plan_days', 'plan_tasks', 'task_day', 'task_subj', 'task_valid', 'plan_check'];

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
    this.qptr = 0;
    this.qcap = 0;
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

  /** Write the query character codes into their own scratch buffer; returns the length. */
  _codes(qcodes) {
    const len = qcodes.length;
    const want = len > 0 ? len : 1;
    if (!this.qptr || this.qcap < want) {
      if (this.qptr) this.e.blood_free(this.qptr, this.qcap * 8);
      this.qptr = this.e.blood_alloc(want * 8, 8);
      this.qcap = want;
      if (!this.qptr) throw new Error('planner_core.wasm: out of memory');
    }
    const view = new BigUint64Array(this.e.memory.buffer, this.qptr, len);
    for (let i = 0; i < len; i++) view[i] = BigInt(qcodes[i] ?? 0);
    return len;
  }

  matchesTask(id, qcodes) {
    const len = this._codes(qcodes);
    return this.e.task_matches(BigInt(id | 0), this.qptr, len) === 1n;
  }

  isTaskVisible(id, subj, hideDone, qcodes, masks) {
    const qlen = this._codes(qcodes);
    const mlen = this._slice(masks);
    return this.e.task_visible(BigInt(id | 0), BigInt(subj | 0), hideDone ? 1n : 0n, this.qptr, qlen, this.ptr, mlen) === 1n;
  }

  getDayShown(day, subj, hideDone, qcodes, masks) {
    const qlen = this._codes(qcodes);
    const mlen = this._slice(masks);
    return Number(this.e.day_shown(BigInt(day | 0), BigInt(subj | 0), hideDone ? 1n : 0n, this.qptr, qlen, this.ptr, mlen));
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

  /* ---------- persistence and sync state (blood/sync.blood) ---------- */

  syncInit(local) {
    const v = Math.floor(Number(local));
    const ok = Number.isFinite(v) && v > 0 && v < 1e14;   // a millisecond stamp; a truncated or absurd value starts as none
    return Number(this.e.sync_init(BigInt(ok ? v : 0)));
  }

  syncStamp(now, cloud, local) {
    return Number(this.e.sync_stamp(BigInt(now), BigInt(cloud), BigInt(local)));
  }

  syncSaved(now, cloud, state) {
    return Number(this.e.sync_saved(BigInt(now), BigInt(cloud), BigInt(state)));
  }

  syncPull(hasRow, remote, state) {
    return Number(this.e.sync_pull(hasRow ? 1n : 0n, BigInt(remote), BigInt(state)));
  }

  syncTakeRemote(remote) { return Number(this.e.sync_take_remote(BigInt(remote))); }

  syncTakeEmpty(now, cloud, state) {
    return Number(this.e.sync_take_empty(BigInt(now), BigInt(cloud), BigInt(state)));
  }

  syncTakeLocal(remote, state) {
    return Number(this.e.sync_take_local(BigInt(remote), BigInt(state)));
  }

  syncQueue(ready) { return Number(this.e.sync_queue(ready ? 1n : 0n)) === 1; }

  syncReplayDue(ready, pending) {
    return Number(this.e.sync_replay_due(ready ? 1n : 0n, BigInt(pending | 0))) === 1;
  }

  syncLocal(state) { return Number(this.e.sync_state_local(BigInt(state))); }

  syncReady(state) { return Number(this.e.sync_state_ready(BigInt(state))) === 1; }

  syncPush(state) { return Number(this.e.sync_state_push(BigInt(state))) === 1; }

  syncClearPush(state) { return Number(this.e.sync_clear_push(BigInt(state))); }

  /* ---------- plan data model (blood/data.blood) ---------- */

  planDays() { return Number(this.e.plan_days()); }

  planTasks() { return Number(this.e.plan_tasks()); }

  taskDay(id) { return Number(this.e.task_day(BigInt(id | 0))); }

  taskSubj(id) { return Number(this.e.task_subj(BigInt(id | 0))); }

  taskValid(id) { return Number(this.e.task_valid(BigInt(id | 0))) === 1; }

  planCheck(dayCounts, subjTotals) {
    const dl = this._slice(dayCounts);
    const sl = this._codes(subjTotals);
    return Number(this.e.plan_check(this.ptr, dl, this.qptr, sl)) === 1;
  }

  /* ---------- command palette (blood/palette.blood) ---------- */

  paletteCount(qcodes, masks) {
    const qlen = this._codes(qcodes);
    const mlen = this._slice(masks);
    return Number(this.e.palette_count(this.qptr, qlen, this.ptr, mlen));
  }

  paletteItem(qcodes, masks, i) {
    const qlen = this._codes(qcodes);
    const mlen = this._slice(masks);
    return this.e.palette_item(this.qptr, qlen, this.ptr, mlen, BigInt(i | 0));
  }

  paletteNext(sel, len) {
    return Number(this.e.palette_next(BigInt(sel | 0), BigInt(len | 0)));
  }

  palettePrev(sel, len) {
    return Number(this.e.palette_prev(BigInt(sel | 0), BigInt(len | 0)));
  }

  paletteClamp(sel, len) {
    return Number(this.e.palette_clamp(BigInt(sel | 0), BigInt(len | 0)));
  }

  actionLen(i) {
    return Number(this.e.action_len(BigInt(i | 0)));
  }

  actionCode(i, j) {
    return Number(this.e.action_code(BigInt(i | 0), BigInt(j | 0)));
  }

  /* ---------- routing (blood/routing.blood) ---------- */

  resolveRoute(route) {
    const len = this._codes(this._routeCodes(route));
    return Number(this.e.route_resolve(this.qptr, len));
  }

  routeValid(route) {
    const len = this._codes(this._routeCodes(route));
    return this.e.route_valid(this.qptr, len) === 1n;
  }

  defaultRoute() {
    return Number(this.e.route_default());
  }

  _routeCodes(route) {
    const s = route == null ? '' : String(route);
    const out = [];
    for (let i = 0; i < s.length; i++) out.push(s.charCodeAt(i));
    return out;
  }

  /* ---------- toast + undo state (packed u64 owned by blood/toast.blood) ---------- */

  showToast(taskIdx, on, dayDone) {
    return this.e.toast_show(BigInt(taskIdx | 0), on ? 1n : 0n, dayDone ? 1n : 0n);
  }

  ageToast(packed, ms) {
    return this.e.toast_age(packed, BigInt(ms | 0));
  }

  dismissToast(packed) {
    return this.e.toast_dismiss(packed);
  }

  toastUndoTask(packed) {
    return Number(this.e.toast_undo_task(packed));
  }

  toastUndoTo(packed) {
    return this.e.toast_undo_to(packed) === 1n;
  }

  toastVisible(packed) {
    return this.e.toast_visible(packed) === 1n;
  }

  toastTask(packed) {
    return Number(this.e.toast_task(packed));
  }

  toastDayDone(packed) {
    return this.e.toast_day_done(packed) === 1n;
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
    if (this.qptr) this.e.blood_free(this.qptr, this.qcap * 8);
    this.ptr = 0;
    this.cap = 0;
    this.qptr = 0;
    this.qcap = 0;
  }
}
// version probe B (temporary deployment-transition check; removed after verification)
