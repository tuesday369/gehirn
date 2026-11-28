// SPDX-License-Identifier: AGPL-3.0-or-later
// Tests of gehirn/static/firing.js (pure firing logic of the 3D view). Started from Python (tests/test_w3d_firing.py), never by hand in CI.
//
// WHAT: the seven transition cases of the plan (new ALIVE, an event of every kind, fresh->quiet, quiet->fresh, commit, gate change, nothing changed
//       = 0 spikes), the rate limiter (at most 3 flashes in ANY closed second), decay, reduced motion (0 animated frames, the list stays complete).
// WHY SO: the module has no DOM, no clock and no random: every function gets its time as a number, so every case is exact and repeatable.
// USAGE:  node --test tests/js/firing.test.mjs     (Python pins the NUMBER of tests: deleting one is red)
import test from "node:test";
import assert from "node:assert/strict";
import * as F from "../../gehirn/static/firing.js";

const task = (id, more = {}) => Object.assign({ id, l: "fresh", la: 1, alive_n: 3, steps_n: 2, last_kind: "step", last_at: "2026-10-25T20:30:20", last_text: "reading", gates: {} }, more);
const answer = (tasks, repos = []) => ({ v: 1, stand: "2026-10-25T20:38:00", alter_min: 0, cut: false, tasks, repos });
const only = (spikes, type) => spikes.filter((s) => s.type === type);

// ---- the seven transition cases ------------------------------------------------------------------------------------------------------------
test("1 new ALIVE line fires an alive spike (count up, or age down)", () => {
  const prev = answer([task("a1", { alive_n: 3, la: 7 }), task("a2", { alive_n: 3, la: 7 })]);
  const next = answer([task("a1", { alive_n: 4, la: 7 }), task("a2", { alive_n: 3, la: 0 })]);  // a1: counter, a2: only the age fell (counter saturated)
  const s = F.spikesFrom(prev, next);
  assert.deepEqual(s.map((x) => [x.id, x.type]), [["a1", "alive"], ["a2", "alive"]]);
});

test("2 an event of every kind fires a spike of that kind with its own label and colour", () => {
  const kinds = ["start", "end", "step", "tool", "test", "error", "commit"];
  const colours = new Set();
  for (const kind of kinds) {
    const s = F.spikesFrom(answer([task("a1", { steps_n: 2 })]), answer([task("a1", { steps_n: 3, last_kind: kind, last_at: "2026-10-25T20:31:00", last_text: "x" })]));
    assert.equal(s.length, 1, kind);
    assert.equal(s[0].type, "event", kind);
    assert.equal(s[0].kind, kind, kind);
    assert.equal(s[0].label, kind, kind);
    colours.add(s[0].color);
  }
  assert.equal(colours.size, kinds.length, "every kind has its own colour (colour is never the only channel: the label word is there too)");
  const w = F.spikesFrom(answer([task("a1")]), answer([task("a1", { steps_n: 3, last_kind: "tool", last_at: "2026-10-25T20:31:00", last_text: "Edit gehirn/cache.py" })]));
  const r = F.spikesFrom(answer([task("a1")]), answer([task("a1", { steps_n: 3, last_kind: "tool", last_at: "2026-10-25T20:31:00", last_text: "Read gehirn/cache.py" })]));
  assert.equal([w[0].sub, w[0].spark, r[0].sub, r[0].spark].join(), "write,true,read,false", "a write sends a spark along the line, a read does not");
});

test("3 traffic light fresh -> quiet", () => {
  const s = F.spikesFrom(answer([task("a1", { l: "fresh" })]), answer([task("a1", { l: "quiet", la: 31 })]));
  assert.equal(s.length, 1);
  assert.deepEqual([s[0].type, s[0].from, s[0].to, s[0].dim, s[0].mark], ["state", "fresh", "quiet", false, "▲"]);
});

test("4 traffic light quiet -> fresh (and to old: the neuron goes dark)", () => {
  const s = F.spikesFrom(answer([task("a1", { l: "quiet", la: 40 })]), answer([task("a1", { l: "fresh", la: 0 })]));
  assert.deepEqual(only(s, "state").map((x) => [x.from, x.to, x.dim]), [["quiet", "fresh", false]]);
  const o = F.spikesFrom(answer([task("a1", { l: "quiet" })]), answer([task("a1", { l: "old", la: 200 })]));
  assert.deepEqual(only(o, "state").map((x) => [x.to, x.dim, x.mark]), [["old", true, "■"]]);
});

test("5 commit: the repo neuron fires when its tip changed", () => {
  const s = F.spikesFrom(answer([], [{ id: "g1", commit: "3f9a2c1d" }, { id: "g2", commit: "aaaaaaaa" }]), answer([], [{ id: "g1", commit: "9d01b7e0" }, { id: "g2", commit: "aaaaaaaa" }]));
  assert.deepEqual(s.map((x) => [x.id, x.type, x.sha]), [["g1", "commit", "9d01b7e0"]]);
});

test("6 gate change fires one gate spike (not a second, generic one)", () => {
  const prev = answer([task("a1", { gates: { T1: "pass", T2: "unknown" }, last_kind: "step" })]);
  const next = answer([task("a1", { steps_n: 3, last_kind: "gate", last_at: "2026-10-25T20:35:40", last_text: "T2 pass", gates: { T1: "pass", T2: "pass" } })]);
  const s = F.spikesFrom(prev, next);
  assert.deepEqual(s.map((x) => [x.type, x.gate, x.result]), [["gate", "T2", "pass"]]);
  const same = answer([task("a1", { steps_n: 4, last_kind: "gate", last_at: "2026-10-25T20:36:40", last_text: "T2 pass", gates: { T1: "pass", T2: "pass" } })]);
  assert.equal(F.spikesFrom(next, same).length, 0, "the same result reported again is not a change");
  const bare = F.spikesFrom(answer([task("a1")]), answer([task("a1", { steps_n: 3, last_kind: "gate", last_at: "2026-10-25T20:35:40", gates: undefined })]));
  assert.deepEqual(bare.map((x) => [x.type, x.kind]), [["event", "gate"]], "an answer without the gates field still shows the gate event");
});

test("7 nothing changed = 0 spikes (also for the very first answer and for new neurons)", () => {
  const a = answer([task("a1"), task("a2", { l: "old", la: 400 })], [{ id: "g1", commit: "3f9a2c1d" }]);
  assert.deepEqual(F.spikesFrom(a, JSON.parse(JSON.stringify(a))), []);
  assert.deepEqual(F.spikesFrom(null, a), [], "no baseline: the first answer is not a burst");
  assert.deepEqual(F.spikesFrom(answer([task("a1")]), answer([task("a1"), task("a9", { alive_n: 50 })])), [], "a neuron seen the first time has no baseline");
  assert.deepEqual(F.spikesFrom(a, null), []);
  assert.deepEqual(F.spikesFrom({}, { tasks: "no" }), [], "garbage in, no spike and no throw");
  assert.deepEqual(F.spikesFrom(answer([task("a1", { la: 5 })]), answer([task("a1", { la: 6 })])), [], "the age growing one minute is time passing, not a spike");
});

// ---- more about the spikes --------------------------------------------------------------------------------------------------------------------
test("many events of one neuron in one answer are ONE spike that carries the count", () => {
  const s = F.spikesFrom(answer([task("a1", { steps_n: 2 })]), answer([task("a1", { steps_n: 52, last_kind: "test", last_at: "2026-10-25T20:40:00" })]));
  assert.equal(s.length, 1);
  assert.equal(s[0].count, 50);
});

test("the order is stable and the input is never changed", () => {
  const prev = answer([task("a1"), task("a2"), task("a3")], [{ id: "g1", commit: "11111111" }]);
  const next = answer([task("a1", { alive_n: 4 }), task("a2", { l: "old" }), task("a3", { steps_n: 3, last_at: "2026-10-25T20:40:00" })], [{ id: "g1", commit: "22222222" }]);
  const before = JSON.stringify([prev, next]);
  const s = F.spikesFrom(prev, next);
  assert.deepEqual(s.map((x) => x.id + ":" + x.type), ["a1:alive", "a2:state", "a3:event", "g1:commit"]);
  assert.equal(JSON.stringify([prev, next]), before);
  assert.equal(JSON.stringify(F.spikesFrom(prev, next)), JSON.stringify(s));
});

// ---- the rate limiter -------------------------------------------------------------------------------------------------------------------------
const burst = (n, type = "alive") => Array.from({ length: n }, (_v, i) => ({ id: "a" + i, type, kind: type, label: type, color: "#fff" }));

test("50 events in one answer: at most 3 flashes, the other 47 are merged into a count", () => {
  const r = F.limit(burst(50), 1000, []);
  assert.equal(r.fire.length, 3);
  assert.equal(r.merged, 47);
  assert.equal(r.times.length, 3);
  assert.equal(F.limit(burst(2), 1000, []).merged, 0, "control: below the limit nothing is merged");
  assert.equal(F.limit(burst(2), 1000, []).fire.length, 2);
});

test("over 10 simulated seconds, with 50 spikes every 250 ms, NO closed second holds more than 3 flashes", () => {
  let times = [];
  const flashes = [];
  for (let t = 0; t <= 10000; t += 250) {
    const r = F.limit(burst(50), t, times);
    times = r.times;
    for (let i = 0; i < r.fire.length; i++) flashes.push(t);
  }
  assert.ok(flashes.length >= 20, "control: the limiter does let flashes through (" + flashes.length + ")");
  let worst = 0;
  for (const start of flashes) worst = Math.max(worst, flashes.filter((t) => t >= start && t <= start + 1000).length);
  assert.ok(worst <= 3, "worst closed second: " + worst);
});

test("the important spikes win the three places, the choice is deterministic", () => {
  const spikes = [...burst(5, "alive"), { id: "e1", type: "event", kind: "error", label: "error" }, { id: "c1", type: "commit", kind: "commit", label: "commit" }, { id: "g1", type: "gate", kind: "gate", label: "gate" }];
  const r = F.limit(spikes, 5000, []);
  assert.deepEqual(r.fire.map((x) => x.id), ["e1", "g1", "c1"]);
  assert.deepEqual(F.limit(spikes, 5000, []).fire.map((x) => x.id), ["e1", "g1", "c1"]);
});

test("the old flash times fall out of the window and the input array is not changed", () => {
  const times = [0, 100, 200];
  const r = F.limit(burst(5), 1100, times);
  assert.deepEqual(times, [0, 100, 200]);
  assert.equal(r.fire.length, 1, "at 1100 the flash at 0 is out, those at 100 and 200 still count: one place is left");
  assert.equal(F.limit(burst(5), 1201, times).fire.length, 3, "at 1201 all three are out");
  assert.equal(F.limit(burst(5), 1000, times).fire.length, 0, "at 1000 the flash at 0 still counts (closed second)");
});

// ---- present: flashes, list, reduced motion -----------------------------------------------------------------------------------------------------
test("present: normal motion gives flashes of 600 ms and the full list", () => {
  const p = F.present(burst(50), { nowMs: 2000, times: [], reduced: false, firing: true });
  assert.equal(p.flashes.length, 3);
  assert.equal(p.more, 47);
  assert.equal(p.list.length, 50, "the list holds every spike");
  assert.deepEqual([p.flashes[0].startMs, p.flashes[0].durMs, p.animated], [2000, F.PULSE_MS, true]);
});

test("reduced motion or firing off: 0 flashes, 0 animated frames over 10 s, the list stays complete", () => {
  for (const opts of [{ reduced: true, firing: true }, { reduced: false, firing: false }]) {
    let times = [];
    let frames = 0;
    for (let t = 0; t <= 10000; t += 100) {
      const p = F.present(burst(50), Object.assign({ nowMs: t, times }, opts));
      times = p.times;
      assert.equal(p.flashes.length, 0);
      assert.equal(p.animated, false);
      assert.equal(p.list.length, 50, "the list is complete");
      assert.equal(p.tints.length, 50, "the state is shown by a still tint");
      if (F.needsFrame(p.flashes, t, { reduced: opts.reduced || !opts.firing, cameraMoving: false })) frames++;
    }
    assert.equal(frames, 0);
  }
  assert.equal(F.needsFrame([], 0, { reduced: true, cameraMoving: true }), true, "control: moving the camera still draws a frame");
});

// ---- decay, pulses, frames ---------------------------------------------------------------------------------------------------------------------
test("decay: 1 at the start, 0 at the end of the pulse, falling in between", () => {
  assert.equal(F.decay(0), 1);
  assert.equal(F.decay(F.PULSE_MS), 0);
  assert.equal(F.decay(-5), 0);
  let last = 1;
  for (let t = 50; t < F.PULSE_MS; t += 50) { const v = F.decay(t); assert.ok(v < last && v > 0, "t=" + t); last = v; }
});

test("halo: glow of the last activity fades over ten minutes", () => {
  assert.equal(F.halo(0), 1);
  assert.equal(F.halo(10), 0);
  assert.equal(F.halo(500), 0);
  assert.equal(F.halo(null), 0);
  let last = 1;
  for (let m = 1; m < 10; m++) { const v = F.halo(m); assert.ok(v < last && v > 0, "m=" + m); last = v; }
});

test("activePulses: never more than 64, the newest stay, finished ones are gone", () => {
  const fl = Array.from({ length: 200 }, (_v, i) => ({ id: "a" + i, startMs: i, durMs: 600 }));
  const a = F.activePulses(fl, 300);
  assert.equal(a.length, F.MAX_PULSES);
  assert.equal(F.MAX_PULSES, 64);
  assert.ok(a.every((p) => p.intensity > 0 && p.intensity <= 1));
  assert.equal(Math.max(...a.map((p) => p.startMs)), 199);
  assert.equal(F.activePulses(fl, 100000).length, 0);
});

test("needsFrame: idle = no frame (0 % GPU), a pulse or the camera = frame", () => {
  assert.equal(F.needsFrame([], 0, { reduced: false, cameraMoving: false }), false);
  assert.equal(F.needsFrame([{ id: "a", startMs: 0, durMs: 600 }], 100, { reduced: false, cameraMoving: false }), true);
  assert.equal(F.needsFrame([{ id: "a", startMs: 0, durMs: 600 }], 900, { reduced: false, cameraMoving: false }), false);
  assert.equal(F.needsFrame([], 0, { reduced: false, cameraMoving: true }), true);
});
