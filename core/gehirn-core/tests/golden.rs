// SPDX-License-Identifier: AGPL-3.0-or-later
//! Golden tests: the fixtures of the contracts (tests/fixtures/*) against the Rust core.
mod common;
use common::*;
use gehirn_core::events::{at_minutes, scan_tail};
use gehirn_core::firing::spikes_from;
use gehirn_core::json::{parse, Mode, Value};
use gehirn_core::layout::{self, in_form};

fn golden() -> Value {
    parse(&fixture("brain-layout.v1.json"), Mode::Js).unwrap()
}

#[test]
fn ten_test_points_of_the_contract() {
    let g = golden();
    let tol = g.get("constants").unwrap().get("tolerance").unwrap().as_f64().unwrap();
    let points = g.get("points").unwrap().as_arr().unwrap();
    assert_eq!(points.len(), 10);
    let mut exact = 0;
    for p in points {
        let sort = p.get("sort").unwrap().as_str().unwrap().chars().next().unwrap();
        let get = |k: &str| p.get(k).unwrap().as_f64().unwrap() as usize;
        let (x, y, z) = layout::place(sort, get("sector"), get("index"), get("count"));
        let want: Vec<f64> = p.get("xyz").unwrap().as_arr().unwrap().iter().map(|v| v.as_f64().unwrap()).collect();
        for (got, w) in [x, y, z].iter().zip(&want) {
            assert!((got - w).abs() <= tol, "{:?}: {} vs {}", p.get("name"), got, w);
        }
        if [x, y, z].iter().zip(&want).all(|(a, b)| a.to_bits() == b.to_bits()) {
            exact += 1;
        }
    }
    println!("GOLDEN place: 10 of 10 within 1e-6, {} of 10 bit-identical to the Python reference", exact);
    assert_eq!(exact, 10, "the port is meant to be bit-identical");
}

#[test]
fn constants_equal_the_golden_file() {
    let g = golden();
    let c = g.get("constants").unwrap();
    assert_eq!(c.get("gap").unwrap().as_f64(), Some(layout::GAP));
    let axes: Vec<f64> = c.get("half_axes").unwrap().as_arr().unwrap().iter().map(|v| v.as_f64().unwrap()).collect();
    assert_eq!(axes, [layout::AX, layout::AY, layout::AZ]);
    assert_eq!(c.get("furrow").unwrap().as_f64(), Some(layout::FURROW));
    let flat: Vec<f64> = c.get("flat").unwrap().as_arr().unwrap().iter().map(|v| v.as_f64().unwrap()).collect();
    assert_eq!(flat, [layout::FLAT_Y, layout::FLAT_K]);
    let cortex: Vec<f64> = c.get("cortex").unwrap().as_arr().unwrap().iter().map(|v| v.as_f64().unwrap()).collect();
    assert_eq!(cortex, [layout::CORTEX.0, layout::CORTEX.1]);
}

#[test]
fn rank_order_of_the_golden_file() {
    let g = golden();
    let rank = g.get("rank").unwrap();
    let ids: Vec<String> = rank.get("ids").unwrap().as_arr().unwrap().iter().map(|v| v.as_str().unwrap().to_string()).collect();
    let mut shuffled = ids.clone();
    shuffled.reverse();
    let want: Vec<&str> = rank.get("ordered").unwrap().as_arr().unwrap().iter().map(|v| v.as_str().unwrap()).collect();
    assert_eq!(layout::rank_in_group(&shuffled), want);
}

#[test]
fn two_thousand_points_in_the_form_none_in_the_cleft_depth_monotone() {
    // the property tests of the contract page, on generated points (deterministic ids)
    let areas: Vec<String> = (0..9).map(|i| format!("area{}", i)).collect();
    let sorts = ["r", "t", "g", "p", "a", "a", "a"];
    let points: Vec<layout::Point> = (0..2000)
        .map(|i| layout::Point { id: format!("p{:012}", i * 7919 % 100003), sort: Some(sorts[i % sorts.len()].to_string()), area: Some(areas[(i * 31) % areas.len()].clone()) })
        .collect();
    let placed = layout::layout_all(&points, &areas).unwrap();
    let mut in_shape = 0;
    let mut in_cleft = 0;
    let mut depth: std::collections::HashMap<&str, (f64, f64)> = std::collections::HashMap::new(); // sort -> (min, max) of the distance from the centre of the hemisphere
    for (p, (_, (x, y, z))) in points.iter().zip(&placed) {
        if in_form(*x, *y, *z, 1e-9) {
            in_shape += 1;
        }
        if x.abs() < 0.02 {
            in_cleft += 1;
        }
        let cx = if *x >= 0.0 { layout::GAP / 2.0 + layout::AX } else { -(layout::GAP / 2.0 + layout::AX) };
        let yy = if *y < layout::FLAT_Y { layout::FLAT_Y + (y - layout::FLAT_Y) / layout::FLAT_K } else { *y };
        let d = (((x - cx) / layout::AX).powi(2) + (yy / layout::AY).powi(2) + (z / layout::AZ).powi(2)).sqrt();
        let e = depth.entry(p.sort.as_deref().unwrap()).or_insert((f64::MAX, 0.0));
        e.0 = e.0.min(d);
        e.1 = e.1.max(d);
    }
    println!("GOLDEN form: {} of 2000 in the form, {} in the cleft", in_shape, in_cleft);
    assert_eq!(in_shape, 2000);
    assert_eq!(in_cleft, 0);
    // rings lie deeper (smaller distance) for rule < topic < repo < plan < task; the ranges must not overlap
    let (r, t, g, p, a) = (depth["r"], depth["t"], depth["g"], depth["p"], depth["a"]);
    assert!(r.1 < t.0 && t.1 < g.0 && g.1 < p.0 && p.1 < a.0, "rings overlap: {:?}", (r, t, g, p, a));
}

#[test]
fn event_fixture_counts() {
    let expect = parse(&fixture("events.v1.expect.json"), Mode::Js).unwrap();
    let stream = fixture("events.v1.jsonl");
    // the collector clock of the fixture: just after the last regular line (20:36) so that the line "from the future" counts as future
    let now = at_minutes("2026-10-25T20:40:00").unwrap();
    let scan = scan_tail(stream.as_bytes(), true, Some(now));
    let n = |k: &str| expect.get(k).unwrap().as_f64().unwrap() as usize;
    assert_eq!(scan.lines, n("lines"));
    assert_eq!(scan.dropped_first_partial_line, n("dropped_first_partial_line"));
    assert_eq!(scan.valid, n("valid"));
    assert_eq!(scan.rejected, n("rejected"));
    assert_eq!(scan.future, n("future"));
    let reasons = expect.get("reasons").unwrap();
    assert_eq!(scan.reasons.len(), match reasons { Value::Obj(o) => o.len(), _ => 0 });
    for (k, count) in &scan.reasons {
        assert_eq!(Some(*count as f64), reasons.get(k).and_then(Value::as_f64), "reason {}", k);
    }
    println!("GOLDEN events: lines {} valid {} rejected {} future {}", scan.lines, scan.valid, scan.rejected, scan.future);
}

#[test]
fn no_bait_fragment_reaches_the_output_of_the_event_door() {
    // the door does not redact (the reader does), but it must not invent or copy anything outside the known keys
    let stream = fixture("events.v1.jsonl");
    let mut seen_extra = 0;
    for line in stream.lines().skip(1) {
        if let Ok(ev) = gehirn_core::events::validate_line(line.as_bytes()) {
            if let Value::Obj(items) = &ev {
                for (k, _) in items {
                    if !["v", "at", "kind", "agent", "src", "result", "text", "name", "path", "repo", "sha", "subject", "passed", "total", "red_probe", "gate", "count"].contains(&k.as_str()) {
                        seen_extra += 1;
                    }
                }
            }
        }
    }
    assert_eq!(seen_extra, 0);
}

#[test]
fn pulse_fixture_with_itself_gives_no_spike_and_with_a_change_one() {
    let a = parse(&fixture("pulse.v1.json"), Mode::Js).unwrap();
    assert!(spikes_from(&a, &a).is_empty());
    let b = parse(&fixture("pulse.v1.json").replace("\"commit\": \"3f9a2c1\"", "\"commit\": \"9999999\""), Mode::Js).unwrap();
    let sp = spikes_from(&a, &b);
    assert_eq!(sp.len(), 1);
    assert_eq!(sp[0].get("type").and_then(Value::as_str), Some("commit"));
}
