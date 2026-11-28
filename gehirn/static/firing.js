// SPDX-License-Identifier: AGPL-3.0-or-later
// firing.js -- the firing logic of the 3D view: which neurons flash, how often, how long, and what stays still.
//
// WHAT: pure functions on plain data. `spikesFrom(prev, next)` compares two answers of /gehirn/pulse.json and returns the spikes (a new heartbeat, an
//   event of a kind, a traffic-light change, a new commit, a gate change). `limit` keeps at most 3 flashes in ANY closed second and merges the rest into
//   a count ("+7"). `present` turns spikes into flashes, a complete list and still tints, honouring reduced motion and the "firing off" switch. `decay`,
//   `halo`, `activePulses` and `needsFrame` give the renderer its numbers (at most 64 pulses, no frame when nothing moves).
// WHY SO: no DOM, no clock, no random, no network. Every time is a number the caller passes in, so each case is exact and a node test (started from
//   Python) can run it without a browser. The renderer (brain3d.js) only draws what these functions return. Three flashes per second is the limit
//   of WCAG 2.3.1; colour is never the only channel (every spike has a label word and a state mark), so the list and the still tints carry the same facts.
// USAGE:  import { spikesFrom, limit, present, decay, halo, activePulses, needsFrame } from "./firing.js";
//   const spikes = spikesFrom(previousAnswer, answer);
//   const shown = present(spikes, { nowMs, times, reduced, firing });   // keep shown.times for the next call
//   each frame: const pulses = activePulses(allFlashes, nowMs); if (needsFrame(allFlashes, nowMs, { reduced, cameraMoving })) draw(pulses);
// PITFALLS: the first answer has no baseline and gives no spike; a neuron seen for the first time gives none either. `la` (age in minutes) falling
//   counts as a new heartbeat because `alive_n` stops growing when the status file is longer than the window the server reads. Text in a spike comes
//   from the server (already redacted) and must reach the page only through textContent. The answer is foreign data: every field is checked.

export const PULSE_MS = 600;  // length of one flash
export const MAX_PULSES = 64;  // flashes drawn at the same time
export const MAX_FLASHES_PER_SECOND = 3;  // WCAG 2.3.1: no more than three flashes in any one-second period
export const WINDOW_MS = 1000;
export const HALO_MIN = 10;  // the glow of the last activity fades over this many minutes

// colour = secondary channel; `label` is the word the list and the screen reader use
export const KIND_STYLE = Object.freeze({
  alive: { color: "#ffffff", label: "alive", rank: 5 },
  start: { color: "#cfd8dc", label: "start", rank: 8 },
  end: { color: "#90a4ae", label: "end", rank: 8 },
  step: { color: "#7fd1ff", label: "step", rank: 9 },
  tool: { color: "#b07cff", label: "tool", rank: 7 },
  test: { color: "#ffd23f", label: "test", rank: 4 },
  error: { color: "#ff4d4d", label: "error", rank: 0 },
  commit: { color: "#4cd964", label: "commit", rank: 2 },
  gate: { color: "#ff9f43", label: "gate", rank: 1 },
  state: { color: "#ffffff", label: "state", rank: 3 },
});
const TOOL_COLOUR = Object.freeze({ read: "#5aa9ff", write: "#4cd964", other: "#b07cff" });
const READ_TOOLS = new Set(["Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch", "WebSearch"]);
const WRITE_TOOLS = new Set(["Edit", "Write", "MultiEdit", "NotebookEdit"]);
export const STATE_MARK = Object.freeze({ fresh: "●", quiet: "▲", old: "■", none: "?" });  // shape is the second channel of the traffic light

const isObj = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
const isNum = (x) => typeof x === "number" && Number.isFinite(x);
const isStr = (x) => typeof x === "string";
const list = (x) => (Array.isArray(x) ? x.filter((e) => isObj(e) && isStr(e.id)) : []);

function toolSub(text) {
  const first = isStr(text) ? text.split(" ", 1)[0] : "";
  return READ_TOOLS.has(first) ? "read" : WRITE_TOOLS.has(first) ? "write" : "other";
}

function eventSpike(t, p) {
  const kind = isStr(t.last_kind) && Object.hasOwn(KIND_STYLE, t.last_kind) && t.last_kind !== "alive" && t.last_kind !== "state" ? t.last_kind : null;
  if (kind === null) return null;
  const grew = isNum(t.steps_n) && isNum(p.steps_n) && t.steps_n > p.steps_n;
  const moved = isStr(t.last_at) && (t.last_at !== p.last_at || t.last_kind !== p.last_kind);
  if (!grew && !moved) return null;
  const spike = { id: t.id, type: "event", kind, label: KIND_STYLE[kind].label, color: KIND_STYLE[kind].color, text: isStr(t.last_text) ? t.last_text : null,
    count: grew ? t.steps_n - p.steps_n : 1, at: isStr(t.last_at) ? t.last_at : null };
  if (kind === "tool") {
    spike.sub = toolSub(t.last_text);
    spike.color = TOOL_COLOUR[spike.sub];
    spike.spark = spike.sub === "write";  // a write sends a spark along the line task -> repo
  }
  return spike;
}

function gateSpikes(t, p) {
  const out = [];
  const now = isObj(t.gates) ? t.gates : {};
  const before = isObj(p.gates) ? p.gates : {};
  for (const gate of Object.keys(now).sort()) {
    if (isStr(now[gate]) && now[gate] !== before[gate]) {
      out.push({ id: t.id, type: "gate", kind: "gate", label: "gate", color: KIND_STYLE.gate.color, gate, result: now[gate], from: isStr(before[gate]) ? before[gate] : null });
    }
  }
  return out;
}

/** The spikes between two answers of /gehirn/pulse.json. Pure; the answers are not changed. No baseline (null, first sight of a neuron) = no spike. */
export function spikesFrom(prev, next) {
  if (!isObj(prev) || !isObj(next)) return [];
  const before = new Map(list(prev.tasks).map((t) => [t.id, t]));
  const out = [];
  for (const t of list(next.tasks)) {
    const p = before.get(t.id);
    if (!p) continue;
    if (isStr(t.l) && isStr(p.l) && t.l !== p.l) {
      out.push({ id: t.id, type: "state", kind: "state", label: "state", color: KIND_STYLE.state.color, from: p.l, to: t.l, dim: t.l === "old", mark: STATE_MARK[t.l] || STATE_MARK.none });
    }
    if ((isNum(t.alive_n) && isNum(p.alive_n) && t.alive_n > p.alive_n) || (isNum(t.la) && isNum(p.la) && t.la < p.la)) {
      out.push({ id: t.id, type: "alive", kind: "alive", label: "alive", color: KIND_STYLE.alive.color });
    }
    const gates = gateSpikes(t, p);
    out.push(...gates);
    if (!(t.last_kind === "gate" && (gates.length > 0 || isObj(t.gates)))) {  // a gate event with a gates field is covered by the gate spike (or is no change)
      const e = eventSpike(t, p);
      if (e) out.push(e);
    }
  }
  const tips = new Map(list(prev.repos).map((r) => [r.id, r]));
  for (const r of list(next.repos)) {
    const p = tips.get(r.id);
    if (p && isStr(r.commit) && r.commit !== p.commit) {
      out.push({ id: r.id, type: "commit", kind: "commit", label: "commit", color: KIND_STYLE.commit.color, sha: r.commit, spark: true });
    }
  }
  return out;
}

const rankOf = (s) => (KIND_STYLE[s.type === "event" ? s.kind : s.type] || KIND_STYLE.step).rank;

/** At most MAX_FLASHES_PER_SECOND flashes in any closed second. `times` = start times of the flashes already shown (not changed). The most important
 *  spikes win (error, gate, commit, state, test ...), ties keep their order. Returns { fire, merged, times }. */
export function limit(spikes, nowMs, times) {
  const recent = (Array.isArray(times) ? times : []).filter((t) => isNum(t) && t >= nowMs - WINDOW_MS && t <= nowMs);
  const room = Math.max(0, MAX_FLASHES_PER_SECOND - recent.length);
  const ranked = spikes.map((s, i) => [rankOf(s), i, s]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const fire = ranked.slice(0, room).map((e) => e[2]);
  return { fire, merged: spikes.length - fire.length, times: recent.concat(fire.map(() => nowMs)) };
}

/** What to show for these spikes. `list` always holds every spike (the text list is complete); `flashes` are the limited animated ones, none with
 *  reduced motion or when firing is switched off; `tints` are the still colour changes for that case. `more` is the "+N" of the merged flashes. */
export function present(spikes, opts) {
  const o = isObj(opts) ? opts : {};
  const nowMs = isNum(o.nowMs) ? o.nowMs : 0;
  const all = Array.isArray(spikes) ? spikes : [];
  const still = o.reduced === true || o.firing === false;
  if (still) {
    return { flashes: [], more: 0, list: all.slice(), tints: all.map((s) => ({ id: s.id, color: s.color, brighten: true, mark: s.mark || null })), animated: false,
      times: Array.isArray(o.times) ? o.times.slice() : [] };
  }
  const r = limit(all, nowMs, o.times);
  const flashes = r.fire.map((s) => Object.assign({}, s, { startMs: nowMs, durMs: PULSE_MS }));
  return { flashes, more: r.merged, list: all.slice(), tints: [], animated: flashes.length > 0, times: r.times };
}

/** Strength of a flash 1 -> 0 over its length (quadratic ease-out). */
export function decay(ageMs, durMs = PULSE_MS) {
  if (!isNum(ageMs) || ageMs < 0 || ageMs >= durMs) return 0;
  const k = 1 - ageMs / durMs;
  return k * k;
}

/** The glow of a neuron after its last activity: 1 at once, 0 after HALO_MIN minutes, falling exponentially in between. */
export function halo(ageMin) {
  if (!isNum(ageMin) || ageMin < 0 || ageMin >= HALO_MIN) return ageMin === 0 ? 1 : 0;
  const floor = Math.exp(-3);
  return (Math.exp((-3 * ageMin) / HALO_MIN) - floor) / (1 - floor);
}

/** The flashes still running at nowMs with their strength, at most MAX_PULSES (the newest stay). */
export function activePulses(flashes, nowMs, max = MAX_PULSES) {
  const live = [];
  for (const f of Array.isArray(flashes) ? flashes : []) {
    const k = decay(nowMs - f.startMs, f.durMs);
    if (k > 0) live.push(Object.assign({}, f, { intensity: k }));
  }
  live.sort((a, b) => b.startMs - a.startMs);
  return live.slice(0, max);
}

/** Does the renderer have to draw a frame now? Not when nothing moves (0 % GPU in idle); with reduced motion only the camera counts. */
export function needsFrame(flashes, nowMs, state) {
  const s = isObj(state) ? state : {};
  if (s.cameraMoving === true) return true;
  if (s.reduced === true) return false;
  return activePulses(flashes, nowMs, 1).length > 0;
}
