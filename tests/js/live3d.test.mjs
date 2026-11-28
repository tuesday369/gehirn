// SPDX-License-Identifier: AGPL-3.0-or-later
// Tests of gehirn/static/live3d.js (the glue of the 3D view). Started from Python (tests/test_w3d_live.py).
//
// WHAT: gate formats (work answer -> ring, pulse -> ring), the controller: a changed answer fires `pulse`, nothing changed fires nothing, reduced
//       motion and "Firing off", activity sent whole and only once the view is built, work answers asked for the ring (at most WORK_MAX_FETCH on the
//       first answer, later only on a gate change), the count of a gate never reaches the ring.
// USAGE:  node --test tests/js/live3d.test.mjs     (Python pins the NUMBER of tests)
import test from "node:test";
import assert from "node:assert/strict";
import * as L from "../../gehirn/static/live3d.js";

const A1 = "a1b2c3d4e5f60", A2 = "a2c3d4e5f6a10", G1 = "g4e5f6a1b2c30";
const task = (id, more = {}) => Object.assign({ id, l: "fresh", la: 1, alive_n: 3, steps_n: 2, last_kind: "step", last_at: "2026-10-25T20:30:20", last_text: "reading" }, more);
const answer = (tasks, repos = []) => ({ v: 1, stand: "2026-10-25T20:38:00", alter_min: 0, cut: false, tasks, repos });
const work = (items) => ({ v: 1, id: A1, gates: { branch: "build/x", items } });

function rig(over = {}) {
  const calls = { pulse: [], act: [], fetch: [] };
  let t = 1000, ready = over.ready !== undefined ? over.ready : true;
  const env = {
    api: { pulse: (id) => { calls.pulse.push(id); return true; }, setActivity: (id, a) => calls.act.push([id, a]) },
    fetchJson: (url) => { calls.fetch.push(url); return Promise.resolve(over.work ? over.work(url) : null); },
    workUrl: (id) => "gehirn/work/" + id + ".json",
    now: () => (t += 2000),
    reduced: () => over.reduced === true,
    firing: () => over.firing !== false,
    ready: () => ready,
  };
  return { live: L.createLive(env), calls, setReady: (v) => { ready = v; } };
}

test("gatesFromWork maps the proof to the red probe word and drops the count", () => {
  const g = L.gatesFromWork(work([{ gate: "T4", result: "pass", count: "SECRET COUNT", proof: "proven" }, { gate: "T5", result: "fail", count: null, proof: "reported" },
    { gate: "T6", result: "weird", proof: "unknown" }, { gate: "T9", result: "pass" }, "x"]));
  assert.deepEqual(g, [{ id: "T4", result: "pass", red_probe: "seen" }, { id: "T5", result: "fail", red_probe: "not-shown" }, { id: "T6", result: "unknown" }]);
  assert.ok(!JSON.stringify(g).includes("SECRET"));
  assert.equal(L.gatesFromWork({ gates: null }), null);
  assert.equal(L.gatesFromWork(null), null);
});

test("gatesFromPulse takes the stream results in gate order, proof unknown", () => {
  assert.deepEqual(L.gatesFromPulse(task(A1, { gates: { T5: "fail", T1: "pass", X: "pass" } })), [{ id: "T1", result: "pass" }, { id: "T5", result: "fail" }]);
  assert.equal(L.gatesFromPulse(task(A1, { gates: {} })), null);
  assert.equal(L.gatesFromPulse(task(A1)), null);
});

test("the first answer fires nothing; a new heartbeat fires its neuron", () => {
  const { live, calls } = rig();
  assert.equal(live.apply(answer([task(A1), task(A2)])).flashes, 0);
  assert.deepEqual(calls.pulse, []);
  live.apply(answer([task(A1, { alive_n: 4 }), task(A2)]));
  assert.deepEqual(calls.pulse, [A1]);
});

test("nothing changed means no pulse at all", () => {
  const { live, calls } = rig();
  live.apply(answer([task(A1)], [{ id: G1, commit: "3f9a2c1" }]));
  for (let i = 0; i < 5; i++) { live.apply(answer([task(A1)], [{ id: G1, commit: "3f9a2c1" }])); }
  assert.deepEqual(calls.pulse, []);
});

test("a commit fires the repo neuron", () => {
  const { live, calls } = rig();
  live.apply(answer([], [{ id: G1, commit: "3f9a2c1" }]));
  live.apply(answer([], [{ id: G1, commit: "9d01b7e" }]));
  assert.deepEqual(calls.pulse, [G1]);
});

test("firing off: no pulse; reduced motion: still tints through pulse", () => {
  const off = rig({ firing: false });
  off.live.apply(answer([task(A1)]));
  off.live.apply(answer([task(A1, { alive_n: 9 })]));
  assert.deepEqual(off.calls.pulse, []);
  const still = rig({ reduced: true });
  still.live.apply(answer([task(A1)]));
  still.live.apply(answer([task(A1, { alive_n: 9 })]));
  assert.deepEqual(still.calls.pulse, [A1]);
});

test("activity is sent whole (gates and last step together) and only when it changed", () => {
  const { live, calls } = rig();
  live.apply(answer([task(A1, { gates: { T4: "pass" } })]));
  live.apply(answer([task(A1, { gates: { T4: "pass" } })]));
  assert.deepEqual(calls.act, [[A1, { gates: [{ id: "T4", result: "pass" }], lastStep: "reading" }]]);
  live.apply(answer([task(A1, { gates: { T4: "pass" }, last_text: "writing" })]));
  assert.deepEqual(calls.act[1], [A1, { gates: [{ id: "T4", result: "pass" }], lastStep: "writing" }]);
});

test("before the view is built nothing is sent; once built everything is sent again", () => {
  const r = rig({ ready: false });
  r.live.apply(answer([task(A1, { gates: { T4: "fail" } })]));
  assert.deepEqual(r.calls.act, []);
  r.setReady(true);
  r.live.apply(answer([task(A1, { gates: { T4: "fail" } })]));
  assert.deepEqual(r.calls.act, [[A1, { gates: [{ id: "T4", result: "fail" }], lastStep: "reading" }]]);
});

test("the first answer asks the work answers of at most WORK_MAX_FETCH tasks; their gates win over the stream", async () => {
  const many = Array.from({ length: L.WORK_MAX_FETCH + 6 }, (_v, i) => task("a" + i.toString(16).padStart(12, "0"), { gates: { T1: "pass" } }));
  const { live, calls } = rig({ work: (url) => (url.includes("/a000000000000.") ? work([{ gate: "T4", result: "fail", proof: "proven", count: "1 of 3" }]) : null) });
  const r = live.apply(answer(many));
  assert.equal(r.asks.length, L.WORK_MAX_FETCH);
  await r.done;
  assert.equal(calls.fetch.length, L.WORK_MAX_FETCH);
  const last = calls.act.filter(([id]) => id === "a000000000000").pop();
  assert.deepEqual(last[1].gates, [{ id: "T4", result: "fail", red_probe: "seen" }]);
  live.apply(answer(many));  // later answers do not overwrite the gates of the file with those of the stream
  assert.deepEqual(calls.act.filter(([id]) => id === "a000000000000").pop()[1].gates, [{ id: "T4", result: "fail", red_probe: "seen" }]);
  assert.equal(calls.fetch.length, L.WORK_MAX_FETCH);  // and ask nothing new
});

test("a gate change asks that task again, but not the selected one (its window reloads it)", async () => {
  const { live, calls } = rig();
  live.apply(answer([task(A1, { gates: { T4: "pass" } }), task(A2, { gates: { T4: "pass" } })]));
  calls.fetch.length = 0;
  live.selected(A2);
  const r = live.apply(answer([task(A1, { gates: { T4: "fail" }, last_kind: "gate" }), task(A2, { gates: { T4: "fail" }, last_kind: "gate" })]));
  await r.done;
  assert.deepEqual(calls.fetch, ["gehirn/work/" + A1 + ".json"]);
  assert.ok(r.fired.includes(A2));
});

test("only point ids reach the renderer; a hostile answer is ignored", () => {
  const { live, calls } = rig();
  live.apply(answer([task("../../etc"), task(A1)]));
  live.apply(answer([task("../../etc", { alive_n: 9 }), task(A1)]));
  assert.deepEqual(calls.pulse, []);
  assert.deepEqual(live.apply(null), { flashes: 0, tints: 0 });
  assert.equal(live.selected("g4e5f6a1b2c30"), null);  // only a task opens the window
  assert.equal(live.selected(A1), A1);
});

test("once built, the ring answers are asked for the task neurons of the view (also tasks that do not run), only once", async () => {
  const calls = { fetch: [], act: [] };
  let ready = false;
  const live = L.createLive({
    api: { pulse: () => true, setActivity: (id, a) => calls.act.push([id, a]) },
    fetchJson: (url) => { calls.fetch.push(url); return Promise.resolve(null); },
    workUrl: (id) => "gehirn/work/" + id + ".json", now: () => 0, reduced: () => false, firing: () => true, ready: () => ready,
    taskIds: () => [A2, "g4e5f6a1b2c30", "a9a9a9a9a9a90"],
  });
  assert.deepEqual(live.apply(answer([task(A1)])).asks, []);  // not built yet: nothing asked
  ready = true;
  const r = live.apply(answer([task(A1)]));
  assert.deepEqual(r.asks, [A2, "a9a9a9a9a9a90"]);  // the tasks of the view, a repo id is left out
  await r.done;
  assert.deepEqual(live.apply(answer([task(A1)])).asks, []);
});

test("when the renderer fires itself, the glue draws no pulse but still feeds rings and the window", () => {
  const calls = { pulse: [], act: [] };
  const live = L.createLive({
    api: { pulse: (id) => { calls.pulse.push(id); return true; }, setActivity: (id, a) => calls.act.push([id, a]) },
    fetchJson: () => Promise.resolve(null), workUrl: (id) => "gehirn/work/" + id + ".json", now: () => 5000, reduced: () => false, firing: () => true,
    ready: () => true, firesItself: () => true,
  });
  live.apply(answer([task(A1, { gates: { T4: "pass" } })]));
  const r = live.apply(answer([task(A1, { alive_n: 9, gates: { T4: "pass" } })]));
  assert.deepEqual(calls.pulse, []);
  assert.equal(r.flashes, 0);
  assert.ok(calls.act.length >= 1);
  assert.ok(r.fired.includes(A1));  // the window of a selected task still reloads on its spikes
});
