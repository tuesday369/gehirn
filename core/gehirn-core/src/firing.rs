// SPDX-License-Identifier: AGPL-3.0-or-later
//! The firing logic of the 3D view (plan section 3.2): which neurons flash, how often, how long, and what stays still.
//!
//! WHAT: a port of `static/firing.js` (strand B, commit 280c598): `spikes_from(prev, next)` compares two answers of /gehirn/pulse.json, `limit` keeps
//!       at most 3 flashes in any closed second and merges the rest into a count, `present` turns spikes into flashes, a complete list and still
//!       tints (reduced motion, "firing off"), `decay`, `halo`, `active_pulses` and `needs_frame` give the renderer its numbers.
//! WHY SO: pure functions on plain data, no clock, no random: every time is a number the caller passes in. The data is `json::Value` (what
//!       `JSON.parse` would give the JavaScript original), and the answers are `Value`s too, so a differential test can compare the port with
//!       firing.js on the same inputs without a second data model. Three flashes per second is the limit of WCAG 2.3.1.
//! PITFALLS: JavaScript's `isNum` means "finite number", `list()` keeps only objects with a string `id`; both are kept. Known, harmless
//!       differences to the original: (1) a traffic-light word such as "constructor" looks up a property of `Object.prototype` in JavaScript, here
//!       it is simply unknown (mark "?"); (2) a flash with a non-numeric `durMs` counts as expired here, JavaScript coerces; (3) a spike that is not
//!       an object ranks like a step. The first answer has no baseline and gives no spike; a neuron seen for the first time gives none either.
#![forbid(unsafe_code)]

use crate::json::Value;
use std::collections::HashMap;

pub const PULSE_MS: f64 = 600.0;
pub const MAX_PULSES: usize = 64;
pub const MAX_FLASHES_PER_SECOND: usize = 3;
pub const WINDOW_MS: f64 = 1000.0;
pub const HALO_MIN: f64 = 10.0;

/// (kind, colour, rank): lower rank wins when flashes have to be dropped. The label is the kind itself.
const KIND_STYLE: [(&str, &str, u8); 10] = [
    ("alive", "#ffffff", 5),
    ("start", "#cfd8dc", 8),
    ("end", "#90a4ae", 8),
    ("step", "#7fd1ff", 9),
    ("tool", "#b07cff", 7),
    ("test", "#ffd23f", 4),
    ("error", "#ff4d4d", 0),
    ("commit", "#4cd964", 2),
    ("gate", "#ff9f43", 1),
    ("state", "#ffffff", 3),
];
const READ_TOOLS: [&str; 7] = ["Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch", "WebSearch"];
const WRITE_TOOLS: [&str; 4] = ["Edit", "Write", "MultiEdit", "NotebookEdit"];

fn style(kind: &str) -> Option<(&'static str, &'static str, u8)> {
    KIND_STYLE.iter().find(|(k, _, _)| *k == kind).copied()
}

/// The shape mark of a traffic-light word (the second channel besides colour).
fn state_mark(l: &str) -> &'static str {
    match l {
        "fresh" => "\u{25CF}",
        "quiet" => "\u{25B2}",
        "old" => "\u{25A0}",
        _ => "?",
    }
}

fn s(x: &str) -> Value {
    Value::Str(x.to_string())
}
fn obj(items: Vec<(&str, Value)>) -> Value {
    Value::Obj(items.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}
fn opt_str(v: Option<&Value>) -> Value {
    match v {
        Some(Value::Str(x)) => Value::Str(x.clone()),
        _ => Value::Null,
    }
}
/// Copy of an object with some fields set (existing ones keep their place), like `Object.assign({}, o, {...})`.
fn assign(o: &Value, set: Vec<(&str, Value)>) -> Value {
    let mut items = match o {
        Value::Obj(i) => i.clone(),
        _ => Vec::new(),
    };
    for (k, v) in set {
        match items.iter_mut().find(|(ik, _)| ik == k) {
            Some(slot) => slot.1 = v,
            None => items.push((k.to_string(), v)),
        }
    }
    Value::Obj(items)
}

/// JavaScript `list()`: the objects with a string `id`.
fn list(x: Option<&Value>) -> Vec<&Value> {
    match x {
        Some(Value::Arr(items)) => items.iter().filter(|e| e.is_obj() && matches!(e.get("id"), Some(Value::Str(_)))).collect(),
        _ => Vec::new(),
    }
}

fn id_of(v: &Value) -> &str {
    v.get("id").and_then(Value::as_str).unwrap_or("")
}

fn tool_sub(text: Option<&Value>) -> &'static str {
    let first = text.and_then(Value::as_str).map(|t| t.split(' ').next().unwrap_or("")).unwrap_or("");
    if READ_TOOLS.contains(&first) {
        "read"
    } else if WRITE_TOOLS.contains(&first) {
        "write"
    } else {
        "other"
    }
}

fn event_spike(t: &Value, p: &Value) -> Option<Value> {
    let kind = t.get("last_kind").and_then(Value::as_str).filter(|k| *k != "alive" && *k != "state" && style(k).is_some())?;
    let grew = matches!((t.get("steps_n").and_then(Value::as_finite), p.get("steps_n").and_then(Value::as_finite)), (Some(a), Some(b)) if a > b);
    let moved = match t.get("last_at") {
        Some(Value::Str(at)) => p.get("last_at").and_then(Value::as_str) != Some(at.as_str()) || p.get("last_kind").and_then(Value::as_str) != Some(kind),
        _ => false,
    };
    if !grew && !moved {
        return None;
    }
    let count = if grew { t.get("steps_n").and_then(Value::as_f64).unwrap_or(0.0) - p.get("steps_n").and_then(Value::as_f64).unwrap_or(0.0) } else { 1.0 };
    let (_, colour, _) = style(kind)?;
    let mut spike = obj(vec![
        ("id", s(id_of(t))),
        ("type", s("event")),
        ("kind", s(kind)),
        ("label", s(kind)),
        ("color", s(colour)),
        ("text", opt_str(t.get("last_text"))),
        ("count", Value::Float(count)),
        ("at", opt_str(t.get("last_at"))),
    ]);
    if kind == "tool" {
        let sub = tool_sub(t.get("last_text"));
        let tone = match sub {
            "read" => "#5aa9ff",
            "write" => "#4cd964",
            _ => "#b07cff",
        };
        spike = assign(&spike, vec![("sub", s(sub)), ("color", s(tone)), ("spark", Value::Bool(sub == "write"))]); // a write sends a spark along the line task -> repo
    }
    Some(spike)
}

fn gate_spikes(t: &Value, p: &Value) -> Vec<Value> {
    let mut out = Vec::new();
    let now = match t.get("gates") {
        Some(Value::Obj(items)) => items.as_slice(),
        _ => &[],
    };
    let before = p.get("gates").filter(|g| g.is_obj());
    let mut names: Vec<&(String, Value)> = now.iter().collect();
    names.sort_by(|a, b| a.0.encode_utf16().cmp(b.0.encode_utf16())); // JavaScript's default sort compares UTF-16 code units
    for (gate, result) in names.into_iter().map(|e| (&e.0, &e.1)) {
        if let Value::Str(r) = result {
            let was = before.and_then(|b| b.get(gate));
            if was.and_then(Value::as_str) != Some(r.as_str()) {
                out.push(obj(vec![
                    ("id", s(id_of(t))),
                    ("type", s("gate")),
                    ("kind", s("gate")),
                    ("label", s("gate")),
                    ("color", s(style("gate").map_or("", |x| x.1))),
                    ("gate", s(gate)),
                    ("result", s(r)),
                    ("from", opt_str(was)),
                ]));
            }
        }
    }
    out
}

/// The spikes between two answers of /gehirn/pulse.json. The answers are not changed. No baseline (first sight of a neuron) = no spike.
pub fn spikes_from(prev: &Value, next: &Value) -> Vec<Value> {
    if !prev.is_obj() || !next.is_obj() {
        return Vec::new();
    }
    let mut before: HashMap<&str, &Value> = HashMap::new();
    for t in list(prev.get("tasks")) {
        before.insert(id_of(t), t); // the later entry wins, like `new Map(...)`
    }
    let mut out = Vec::new();
    for t in list(next.get("tasks")) {
        let p = match before.get(id_of(t)) {
            Some(p) => *p,
            None => continue,
        };
        if let (Some(now), Some(was)) = (t.get("l").and_then(Value::as_str), p.get("l").and_then(Value::as_str)) {
            if now != was {
                out.push(obj(vec![
                    ("id", s(id_of(t))),
                    ("type", s("state")),
                    ("kind", s("state")),
                    ("label", s("state")),
                    ("color", s("#ffffff")),
                    ("from", s(was)),
                    ("to", s(now)),
                    ("dim", Value::Bool(now == "old")),
                    ("mark", s(state_mark(now))),
                ]));
            }
        }
        let num = |v: &Value, k: &str| v.get(k).and_then(Value::as_finite);
        let alive_grew = matches!((num(t, "alive_n"), num(p, "alive_n")), (Some(a), Some(b)) if a > b);
        let la_fell = matches!((num(t, "la"), num(p, "la")), (Some(a), Some(b)) if a < b); // `alive_n` stops growing when the status file is longer than the window read
        if alive_grew || la_fell {
            out.push(obj(vec![("id", s(id_of(t))), ("type", s("alive")), ("kind", s("alive")), ("label", s("alive")), ("color", s("#ffffff"))]));
        }
        let gates = gate_spikes(t, p);
        let covered = t.get("last_kind").and_then(Value::as_str) == Some("gate") && (!gates.is_empty() || t.get("gates").map_or(false, Value::is_obj));
        out.extend(gates);
        if !covered {
            if let Some(e) = event_spike(t, p) {
                out.push(e);
            }
        }
    }
    let mut tips: HashMap<&str, &Value> = HashMap::new();
    for r in list(prev.get("repos")) {
        tips.insert(id_of(r), r);
    }
    for r in list(next.get("repos")) {
        if let (Some(p), Some(commit)) = (tips.get(id_of(r)), r.get("commit").and_then(Value::as_str)) {
            if p.get("commit").and_then(Value::as_str) != Some(commit) {
                out.push(obj(vec![
                    ("id", s(id_of(r))),
                    ("type", s("commit")),
                    ("kind", s("commit")),
                    ("label", s("commit")),
                    ("color", s("#4cd964")),
                    ("sha", s(commit)),
                    ("spark", Value::Bool(true)),
                ]));
            }
        }
    }
    out
}

fn rank_of(spike: &Value) -> u8 {
    let key = match spike.get("type").and_then(Value::as_str) {
        Some("event") => spike.get("kind").and_then(Value::as_str),
        other => other,
    };
    key.and_then(style).map_or(9, |x| x.2)
}

/// Result of `limit`: the spikes that flash, how many were merged into "+N", and the start times to remember.
pub struct Limited {
    pub fire: Vec<Value>,
    pub merged: usize,
    pub times: Vec<f64>,
}

/// At most MAX_FLASHES_PER_SECOND flashes in any closed second. `times` = start times of the flashes already shown (not changed). The most important
/// spikes win (error, gate, commit, state, test ...), ties keep their order.
pub fn limit(spikes: &[Value], now_ms: f64, times: &[f64]) -> Limited {
    let recent: Vec<f64> = times.iter().copied().filter(|t| t.is_finite() && *t >= now_ms - WINDOW_MS && *t <= now_ms).collect();
    let room = MAX_FLASHES_PER_SECOND.saturating_sub(recent.len());
    let mut ranked: Vec<(u8, usize)> = spikes.iter().enumerate().map(|(i, sp)| (rank_of(sp), i)).collect();
    ranked.sort(); // by rank, then by position
    let fire: Vec<Value> = ranked.iter().take(room).map(|(_, i)| spikes[*i].clone()).collect();
    let mut times_out = recent;
    times_out.extend(std::iter::repeat(now_ms).take(fire.len()));
    Limited { merged: spikes.len() - fire.len(), fire, times: times_out }
}

fn numbers(v: Option<&Value>) -> Vec<f64> {
    match v {
        Some(Value::Arr(items)) => items.iter().filter_map(Value::as_finite).collect(),
        _ => Vec::new(),
    }
}

/// What to show for these spikes: `list` always holds every spike, `flashes` are the limited animated ones (none with reduced motion or when firing is
/// switched off), `tints` are the still colour changes for that case, `more` is the "+N" of the merged flashes.
pub fn present(spikes: &Value, opts: &Value) -> Value {
    let all: Vec<Value> = spikes.as_arr().map(<[Value]>::to_vec).unwrap_or_default();
    let now_ms = opts.get("nowMs").and_then(Value::as_finite).unwrap_or(0.0);
    let still = matches!(opts.get("reduced"), Some(Value::Bool(true))) || matches!(opts.get("firing"), Some(Value::Bool(false)));
    if still {
        let tints: Vec<Value> = all
            .iter()
            .map(|sp| {
                let mut items: Vec<(&str, Value)> = Vec::new();
                for key in ["id", "color"] {
                    if let Some(v) = sp.get(key) {
                        items.push((key, v.clone()));
                    }
                }
                items.push(("brighten", Value::Bool(true)));
                items.push(("mark", match sp.get("mark") {
                    Some(Value::Str(m)) if !m.is_empty() => s(m),
                    _ => Value::Null,
                }));
                obj(items)
            })
            .collect();
        let times = match opts.get("times") {
            Some(Value::Arr(t)) => Value::Arr(t.clone()),
            _ => Value::Arr(Vec::new()),
        };
        return obj(vec![("flashes", Value::Arr(Vec::new())), ("more", Value::Int(0)), ("list", Value::Arr(all)), ("tints", Value::Arr(tints)), ("animated", Value::Bool(false)), ("times", times)]);
    }
    let r = limit(&all, now_ms, &numbers(opts.get("times")));
    let flashes: Vec<Value> = r.fire.iter().map(|sp| assign(sp, vec![("startMs", Value::Float(now_ms)), ("durMs", Value::Float(PULSE_MS))])).collect();
    obj(vec![
        ("animated", Value::Bool(!flashes.is_empty())),
        ("flashes", Value::Arr(flashes)),
        ("more", Value::Int(r.merged as i64)),
        ("list", Value::Arr(all)),
        ("tints", Value::Arr(Vec::new())),
        ("times", Value::Arr(r.times.into_iter().map(Value::Float).collect())),
    ])
}

/// Strength of a flash 1 -> 0 over its length (quadratic ease-out).
pub fn decay(age_ms: f64, dur_ms: f64) -> f64 {
    if !age_ms.is_finite() || age_ms < 0.0 || age_ms >= dur_ms {
        return 0.0;
    }
    let k = 1.0 - age_ms / dur_ms;
    k * k
}

/// The glow of a neuron after its last activity: 1 at once, 0 after HALO_MIN minutes, falling exponentially in between.
pub fn halo(age_min: f64) -> f64 {
    if !age_min.is_finite() || age_min < 0.0 || age_min >= HALO_MIN {
        return if age_min == 0.0 { 1.0 } else { 0.0 };
    }
    let floor = (-3.0f64).exp();
    (((-3.0 * age_min) / HALO_MIN).exp() - floor) / (1.0 - floor)
}

/// The flashes still running at `now_ms` with their strength (`intensity`), at most `max` (the newest stay).
pub fn active_pulses(flashes: &Value, now_ms: f64, max: usize) -> Vec<Value> {
    let mut live: Vec<(f64, Value)> = Vec::new();
    for f in flashes.as_arr().unwrap_or(&[]) {
        if !f.is_obj() {
            continue;
        }
        let start = f.get("startMs").and_then(Value::as_f64).unwrap_or(f64::NAN);
        let dur = match f.get("durMs") {
            None => PULSE_MS,
            Some(v) => v.as_f64().unwrap_or(f64::NAN),
        };
        let k = decay(now_ms - start, dur);
        if k > 0.0 {
            live.push((start, assign(f, vec![("intensity", Value::Float(k))])));
        }
    }
    live.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal)); // newest first; the sort is stable
    live.into_iter().take(max).map(|e| e.1).collect()
}

/// Does the renderer have to draw a frame now? Not when nothing moves (0 % GPU in idle); with reduced motion only the camera counts.
pub fn needs_frame(flashes: &Value, now_ms: f64, state: &Value) -> bool {
    if matches!(state.get("cameraMoving"), Some(Value::Bool(true))) {
        return true;
    }
    if matches!(state.get("reduced"), Some(Value::Bool(true))) {
        return false;
    }
    !active_pulses(flashes, now_ms, 1).is_empty()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::json::{parse, Mode};

    fn j(text: &str) -> Value {
        parse(text, Mode::Js).unwrap()
    }
    fn task(extra: &str) -> String {
        format!("{{\"id\":\"t1\",\"l\":\"fresh\",\"la\":1,\"alive_n\":3,\"steps_n\":2,\"last_kind\":\"step\",\"last_at\":\"2026-10-25T10:00:00\",\"last_text\":\"x\"{}}}", extra)
    }
    fn answer(task_json: &str, repo_commit: &str) -> Value {
        j(&format!("{{\"tasks\":[{}],\"repos\":[{{\"id\":\"g1\",\"commit\":\"{}\"}}]}}", task_json, repo_commit))
    }
    fn kinds(v: &[Value]) -> Vec<String> {
        v.iter().map(|x| format!("{}:{}", x.get("type").unwrap().as_str().unwrap(), x.get("kind").unwrap().as_str().unwrap())).collect()
    }

    #[test]
    fn nothing_changed_gives_no_spike() {
        let a = answer(&task(""), "aaa");
        assert!(spikes_from(&a, &a).is_empty());
    }

    #[test]
    fn first_answer_and_new_neuron_give_none() {
        let a = answer(&task(""), "aaa");
        assert!(spikes_from(&Value::Null, &a).is_empty());
        let empty = j("{\"tasks\":[],\"repos\":[]}");
        assert!(spikes_from(&empty, &a).is_empty());
    }

    #[test]
    fn the_seven_transitions() {
        let base = answer(&task(""), "aaa");
        // 1 alive: alive_n grew
        let t = task("").replace("\"alive_n\":3", "\"alive_n\":4");
        assert_eq!(kinds(&spikes_from(&base, &answer(&t, "aaa"))), ["alive:alive"]);
        // 2 event: steps grew, kind test
        let t = task("").replace("\"steps_n\":2", "\"steps_n\":5").replace("\"step\"", "\"test\"");
        let sp = spikes_from(&base, &answer(&t, "aaa"));
        assert_eq!(kinds(&sp), ["event:test"]);
        assert_eq!(sp[0].get("count").unwrap().as_f64(), Some(3.0));
        // 3/4 traffic light both ways
        let t = task("").replace("\"fresh\"", "\"quiet\"");
        let sp = spikes_from(&base, &answer(&t, "aaa"));
        assert_eq!(sp[0].get("mark").unwrap().as_str(), Some("\u{25B2}"));
        assert_eq!(spikes_from(&answer(&t, "aaa"), &base)[0].get("to").unwrap().as_str(), Some("fresh"));
        // 5 commit
        let sp = spikes_from(&base, &answer(&task(""), "bbb"));
        assert_eq!(kinds(&sp), ["commit:commit"]);
        assert_eq!(sp[0].get("spark"), Some(&Value::Bool(true)));
        // 6 gate change
        let t = task(",\"gates\":{\"T2\":\"pass\"}");
        let sp = spikes_from(&base, &answer(&t, "aaa"));
        assert_eq!(kinds(&sp), ["gate:gate"]);
        assert_eq!(sp[0].get("from"), Some(&Value::Null));
        // 7 old: state spike dims
        let t = task("").replace("\"fresh\"", "\"old\"");
        assert_eq!(spikes_from(&base, &answer(&t, "aaa"))[0].get("dim"), Some(&Value::Bool(true)));
    }

    #[test]
    fn write_tool_sends_a_spark() {
        let base = answer(&task(""), "aaa");
        let t = task("").replace("\"step\"", "\"tool\"").replace("\"steps_n\":2", "\"steps_n\":3").replace("\"x\"", "\"Edit a.py\"");
        let sp = spikes_from(&base, &answer(&t, "aaa"));
        assert_eq!(sp[0].get("sub").unwrap().as_str(), Some("write"));
        assert_eq!(sp[0].get("spark"), Some(&Value::Bool(true)));
        assert_eq!(sp[0].get("color").unwrap().as_str(), Some("#4cd964"));
    }

    fn many(n: usize) -> Vec<Value> {
        (0..n).map(|i| obj(vec![("id", s(&format!("t{}", i))), ("type", s("event")), ("kind", s("step")), ("color", s("#7fd1ff"))])).collect()
    }

    #[test]
    fn fifty_events_flash_at_most_three_per_second() {
        let r = limit(&many(50), 10_000.0, &[]);
        assert_eq!((r.fire.len(), r.merged), (3, 47));
        // the same second again: no room left
        let r2 = limit(&many(5), 10_500.0, &r.times);
        assert_eq!((r2.fire.len(), r2.merged), (0, 5));
        // a closed second: a start time exactly 1000 ms ago still counts, 1001 ms ago does not
        assert_eq!(limit(&many(5), 11_000.0, &[10_000.0, 10_000.0, 10_000.0]).fire.len(), 0);
        assert_eq!(limit(&many(5), 11_001.0, &[10_000.0, 10_000.0, 10_000.0]).fire.len(), 3);
    }

    #[test]
    fn most_important_spikes_win_the_room() {
        let mut v = many(4);
        v.push(obj(vec![("id", s("e")), ("type", s("event")), ("kind", s("error"))]));
        v.push(obj(vec![("id", s("c")), ("type", s("commit")), ("kind", s("commit"))]));
        let r = limit(&v, 0.0, &[]);
        let ids: Vec<&str> = r.fire.iter().map(|x| x.get("id").unwrap().as_str().unwrap()).collect();
        assert_eq!(ids, ["e", "c", "t0"]);
    }

    #[test]
    fn reduced_motion_animates_nothing_but_lists_everything() {
        let spikes = Value::Arr(many(10));
        let out = present(&spikes, &j("{\"nowMs\":5,\"reduced\":true}"));
        assert_eq!(out.get("flashes").unwrap().as_arr().unwrap().len(), 0);
        assert_eq!(out.get("list").unwrap().as_arr().unwrap().len(), 10);
        assert_eq!(out.get("tints").unwrap().as_arr().unwrap().len(), 10);
        assert_eq!(out.get("animated"), Some(&Value::Bool(false)));
        let off = present(&spikes, &j("{\"nowMs\":5,\"firing\":false}"));
        assert_eq!(off.get("animated"), Some(&Value::Bool(false)));
        let on = present(&spikes, &j("{\"nowMs\":5}"));
        assert_eq!(on.get("flashes").unwrap().as_arr().unwrap().len(), 3);
        assert_eq!(on.get("more"), Some(&Value::Int(7)));
    }

    #[test]
    fn decay_halo_and_frame_need() {
        assert_eq!(decay(0.0, PULSE_MS), 1.0);
        assert_eq!(decay(600.0, PULSE_MS), 0.0);
        assert_eq!(decay(-1.0, PULSE_MS), 0.0);
        assert!((decay(300.0, PULSE_MS) - 0.25).abs() < 1e-12);
        assert!((halo(0.0) - 1.0).abs() < 1e-12);
        assert_eq!(halo(10.0), 0.0);
        assert!(halo(5.0) > 0.0 && halo(5.0) < halo(1.0));
        let flashes = j("[{\"startMs\":1000,\"durMs\":600,\"id\":\"a\"}]");
        assert!(needs_frame(&flashes, 1200.0, &j("{}")));
        assert!(!needs_frame(&flashes, 1700.0, &j("{}")));
        assert!(!needs_frame(&flashes, 1200.0, &j("{\"reduced\":true}")));
        assert!(needs_frame(&flashes, 1700.0, &j("{\"cameraMoving\":true}")));
        let many_flashes = Value::Arr((0..100).map(|i| j(&format!("{{\"startMs\":{},\"durMs\":600}}", 1000 + i))).collect());
        assert_eq!(active_pulses(&many_flashes, 1100.0, MAX_PULSES).len(), 64);
    }
}
