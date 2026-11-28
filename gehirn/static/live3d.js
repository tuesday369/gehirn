// SPDX-License-Identifier: AGPL-3.0-or-later
// live3d.js -- wires the 3D view to the live answers: firing neurons, the coding window on a click, the gate ring, privacy.
//
// WHAT: while the 3D view is open (event `gehirn:view3d`) and the tab is visible, asks /gehirn/pulse.json every POLL_MS; the difference of two answers
//   (`spikesFrom` of firing.js) becomes flashes (unless the renderer runs its own firing feed, `data-feed` = on) through `present` (at most 3 a second, reduced motion -> still tints, "Firing off" -> none) that
//   `window.gehirn3d.pulse(id)` draws. A selected TASK neuron opens the coding window (workwin.js `mount`) below the view and loads
//   /gehirn/work/<id>.json; its gates (with the strength of the proof from the gate file) go to the ring of the neuron via `setActivity`. Without a
//   work answer the ring takes the gate results of the stream from pulse.json (proof unknown). The privacy switch of the view (attribute
//   `data-privacy` of #gh-3d) is passed to the window. Language: workwin.js redraws itself on `gehirn:langchange`.
// WHY SO: a separate module so that the renderer (brain3d.js), the firing logic (firing.js) and the window (workwin.js) stay as their strands built
//   and tested them; this file only moves data between their public APIs. `createLive` takes every effect as an argument (fetch, clock, view
//   state), so node tests run it without a browser. The count of a gate is free text: it never goes to the ring (the 3D view does not show it).
// PITFALLS: `setActivity` replaces BOTH fields of a neuron (gates and last step), so the merged activity of each task is kept here and sent whole,
//   and only when it changed and the view has finished building (event `gehirn3d:ready`; before that the renderer drops the call). At most WORK_MAX_FETCH
//   work answers are asked for gate rings once the view is built; later only for a task whose gate changed or that is selected.
//   Rule for every line: no innerHTML, no insertAdjacentHTML, no string-built markup (the window draws with textContent).
import { spikesFrom, present } from "./firing.js";
import "./workwin.js";

export const POLL_MS = 5000;
export const PULSE_URL = "gehirn/pulse.json";
export const WORK_MAX_FETCH = 24;
const ID_RE = /^[mrtgpa][0-9a-f]{12}$/;
const TASK_RE = /^a[0-9a-f]{12}$/;
const GATE_IDS = ["T1", "T2", "T3", "T4", "T5", "T6"];
const RESULTS = { pass: 1, fail: 1, unknown: 1 };
const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** Gates of a work answer -> the ring format of brain3d.js ({id, result, red_probe}); the free-text count is left out. null when the answer has none. */
export function gatesFromWork(answer) {
  if (!isObj(answer) || !isObj(answer.gates) || !Array.isArray(answer.gates.items)) { return null; }
  const out = [];
  for (const g of answer.gates.items.slice(0, 6)) {
    if (!isObj(g) || GATE_IDS.indexOf(g.gate) < 0) { continue; }
    const item = { id: g.gate, result: Object.prototype.hasOwnProperty.call(RESULTS, g.result) ? g.result : "unknown" };
    if (g.proof === "proven") { item.red_probe = "seen"; } else if (g.proof === "reported") { item.red_probe = "not-shown"; }
    out.push(item);
  }
  return out;
}

/** Gate results that the stream reported (pulse.json `gates`: {"T4": "pass"}) -> ring format, proof unknown. null when there are none. */
export function gatesFromPulse(task) {
  if (!isObj(task) || !isObj(task.gates)) { return null; }
  const out = GATE_IDS.filter((id) => Object.prototype.hasOwnProperty.call(task.gates, id))
    .map((id) => ({ id, result: Object.prototype.hasOwnProperty.call(RESULTS, task.gates[id]) ? task.gates[id] : "unknown" }));
  return out.length ? out : null;
}

/**
 * The controller, without a DOM. `env`:
 *   api          window.gehirn3d (pulse, setActivity)
 *   fetchJson    url -> Promise of the parsed answer or null
 *   now          () -> ms (performance.now)
 *   reduced      () -> true under prefers-reduced-motion
 *   firing       () -> false when the "Firing off" switch is pressed
 *   ready        () -> true when the view has finished building
 *   workUrl      id -> url of the work answer (workwin.js)
 *   taskIds      () -> ids of all task neurons of the view (optional; else the running tasks of pulse.json)
 *   firesItself  () -> true when the renderer runs its own firing feed (optional): then this glue draws no pulse, so the
 *                page never shows more than the three flashes a second of ONE limiter
 * Returns { apply(next), workGates(id, answer), selected(id), state() }; apply returns { flashes, tints, asks, fired, done }.
 */
export function createLive(env) {
  let prev = null, times = [], wasReady = false;
  const acts = new Map(), sent = new Map(), fromWork = new Set();
  let current = null;

  function send(id) {
    const a = acts.get(id) || {};
    const key = JSON.stringify(a);
    if (sent.get(id) === key) { return; }
    env.api.setActivity(id, { gates: a.gates || undefined, lastStep: typeof a.lastStep === "string" ? a.lastStep : undefined });
    sent.set(id, key);
  }
  function update(id, patch) {
    acts.set(id, Object.assign({}, acts.get(id) || {}, patch));
    if (env.ready()) { send(id); }
  }
  function workGates(id, answer) {
    const g = gatesFromWork(answer);
    if (g) { fromWork.add(id); update(id, { gates: g }); }
    return g;
  }
  function fetchWork(id) {
    const url = env.workUrl(id);
    if (!url) { return Promise.resolve(null); }
    return env.fetchJson(url).then((a) => { workGates(id, a); return a; }, () => null);
  }
  function apply(next) {
    if (!isObj(next)) { return { flashes: 0, tints: 0 }; }
    const ready = env.ready();
    const built = ready && !wasReady;
    if (built) { sent.clear(); acts.forEach((_a, id) => send(id)); }  // the view has just been built: calls before were dropped
    wasReady = ready;
    const spikes = spikesFrom(prev, next).filter((s) => isObj(s) && ID_RE.test(String(s.id)));
    const shown = present(spikes, { nowMs: env.now(), times, reduced: env.reduced(), firing: env.firing() });
    times = shown.times;
    const own = typeof env.firesItself === "function" && env.firesItself();
    if (!own) {
      shown.flashes.forEach((f) => env.api.pulse(f.id));
      if (env.reduced() && env.firing()) { shown.tints.forEach((t) => env.api.pulse(t.id)); }  // brain3d draws a still tint under reduced motion
    }
    const tasks = Array.isArray(next.tasks) ? next.tasks.filter((t) => isObj(t) && TASK_RE.test(String(t.id))) : [];
    for (const t of tasks) {
      const patch = {};
      if (typeof t.last_text === "string") { patch.lastStep = t.last_text; }
      if (!fromWork.has(t.id)) { const g = gatesFromPulse(t); if (g) { patch.gates = g; } }
      if (Object.keys(patch).length) { update(t.id, patch); }
    }
    const asks = [];
    if (built) {  // once: the gate rings of the first WORK_MAX_FETCH task neurons (also done or waiting tasks: their gate files are what the ring shows)
      const ids = typeof env.taskIds === "function" ? env.taskIds() : null;
      (Array.isArray(ids) && ids.length ? ids.filter((id) => TASK_RE.test(String(id))) : tasks.map((t) => t.id)).slice(0, WORK_MAX_FETCH).forEach((id) => asks.push(id));
    }
    spikes.forEach((s) => { if (s.type === "gate" && TASK_RE.test(s.id) && asks.indexOf(s.id) < 0) { asks.push(s.id); } });
    const wanted = asks.filter((id) => id !== current);  // the selected task is reloaded by its window (one request, the window and the ring both use it)
    prev = next;
    return { flashes: own ? 0 : shown.flashes.length, tints: shown.tints.length, asks: wanted, fired: spikes.map((s) => s.id), done: Promise.all(wanted.map(fetchWork)) };
  }
  return {
    apply,
    workGates,
    selected: (id) => { current = typeof id === "string" && TASK_RE.test(id) ? id : null; return current; },
    state: () => ({ acts: new Map(acts), current, fromWork: new Set(fromWork) }),
  };
}

// ---- the page (not run under node) ----
function wire(win) {
  const doc = win.document, api = win.gehirn3d, WW = win.GehirnWorkWin, view = doc.getElementById("gh-3d");
  if (!api || !WW || !view || !view.parentNode) { return; }
  const dock = doc.createElement("section");
  dock.id = "gh-3d-work";
  dock.className = "gh-3d-work";
  dock.hidden = true;
  view.parentNode.insertBefore(dock, view.nextSibling);
  const win3 = WW.mount(win, dock, { privacy: view.getAttribute("data-privacy") === "1" });
  const fetchJson = (url) => win.fetch(url, { credentials: "same-origin", cache: "no-store", headers: { "Accept": "application/json" } })
    .then((r) => (r.ok ? r.json() : null));
  const live = createLive({
    api, fetchJson, workUrl: WW.workUrl,
    now: () => win.performance.now(),
    reduced: () => !!(win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches),
    firing: () => view.getAttribute("data-fire") !== "0",
    ready: () => built,
    firesItself: () => view.getAttribute("data-feed") === "on",  // the renderer's own feed (Rust core or its JavaScript fallback) fires
    taskIds: () => Array.prototype.map.call(view.querySelectorAll(".b3-rowbtn[data-id^='a']"), (b) => b.getAttribute("data-id")),
  });
  let on = false, timer = null, selected = null, built = false;
  // the renderer says when its build is done (`data-state` = open is set earlier, when the view opens): calls before that go to a stub
  view.addEventListener("gehirn3d:ready", () => { built = true; if (on) { poll(); } });
  function schedule() { win.clearTimeout(timer); timer = on && !doc.hidden ? win.setTimeout(poll, POLL_MS) : null; }
  function poll() {
    win.clearTimeout(timer);
    if (!on || doc.hidden) { return; }
    fetchJson(PULSE_URL).then((next) => {
      const r = live.apply(next);
      if (selected && r && Array.isArray(r.fired) && r.fired.indexOf(selected) >= 0) {
        win3.reload().then((answer) => { if (answer) { live.workGates(selected, answer); } });
      }
    }, () => null).then(schedule, schedule);
  }
  function show() { dock.hidden = !(on && selected); }
  win.addEventListener("gehirn:view3d", (e) => { on = !!(e && e.detail && e.detail.on); show(); if (on) { poll(); } else { win.clearTimeout(timer); } });
  doc.addEventListener("visibilitychange", () => { if (on && !doc.hidden) { poll(); } else { win.clearTimeout(timer); } });
  api.onSelect((id) => {
    selected = live.selected(id);
    if (!selected) { win3.clear(); show(); return; }
    show();
    win3.load(selected).then((answer) => { if (answer) { live.workGates(selected, answer); } });
  });
  if (win.MutationObserver) {
    new win.MutationObserver(() => win3.setPrivacy(view.getAttribute("data-privacy") === "1")).observe(view, { attributes: true, attributeFilter: ["data-privacy"] });
  }
  if (api.state && api.state().active) { on = true; poll(); }
}

if (typeof window !== "undefined" && window.document) { wire(window); }
