// SPDX-License-Identifier: AGPL-3.0-or-later
//! The brain layout (contract `brain-layout.v1`, docs/BRAIN-LAYOUT.md): where a neuron sits in the 3D brain.
//!
//! WHAT: `place(sort, sector, index, count)` gives (x, y, z) of one neuron, `sector_of` maps a topic to one of eight sectors, `rank_in_group`
//!       orders ids by the hex digest of sha256(id), `layout_all` does the whole glue for a list of points.
//! WHY SO: a line-by-line port of `tools/brain_layout_ref.py` (the reference). Same constants, same order of every floating point operation, no fused
//!       multiply-add (Rust never contracts), `round9` = Python's `round(x, 9)` (exact decimal rounding, not `(x * 1e9).round() / 1e9`, which
//!       differs in rare cases). sin and cos come from the platform's libm (glibc natively, the compiler's libm in wasm); both are fdlibm-grade, and a
//!       difference of one unit in the last place disappears in `round9` except on a rounding boundary. The differential test counts it.
//! PITFALLS: `layout_all` follows the glue of `static/brain3d.js::layoutAll` (the contract page leaves it open): groups are (sort, sector), the centre
//!       file `m` is ONE group, a point whose topic is not in the list takes the `rank` of `sector_of` from its place among the unknown-topic
//!       points of the same sort. Duplicate ids are refused (a Map in the browser would overwrite silently).
#![forbid(unsafe_code)]

use crate::sha256;
use std::collections::{HashMap, HashSet};
use std::f64::consts::PI;

pub const GAP: f64 = 0.08;
pub const AX: f64 = 0.42;
pub const AY: f64 = 0.72;
pub const AZ: f64 = 1.00;
pub const FLAT_Y: f64 = -0.45;
pub const FLAT_K: f64 = 0.6;
pub const FURROW: f64 = 0.035;
pub const CORTEX: (f64, f64) = (0.90, 0.98);
pub const GOLDEN_FRACTION: f64 = 0.6180339887498949;
pub const OTHER_LOBE: usize = 3;

/// (psi0, psi1, chi0, chi1) per lobe: psi = angle from the frontal pole, chi = angle around the front-back axis (0 up, pi/2 sideways, pi down).
fn lobe(l: usize) -> (f64, f64, f64, f64) {
    match l {
        0 => (0.20, 1.00, -0.30 * PI, 0.95 * PI), // frontal
        1 => (1.00, 1.90, -0.30 * PI, 0.45 * PI), // parietal
        2 => (1.00, 1.90, 0.50 * PI, 0.95 * PI),  // temporal
        _ => (1.90, 2.90, -0.30 * PI, 0.95 * PI), // occipital
    }
}

/// Share of the surface for the rings 1..4; every other sort (the tasks) lies in the cortex layer.
fn rho_of(sort: char) -> Option<f64> {
    match sort {
        'r' => Some(0.25),
        't' => Some(0.50),
        'g' => Some(0.65),
        'p' => Some(0.80),
        _ => None,
    }
}

/// Python's `round(x, 9)`: the exact binary value rounded to 9 decimals (ties to even), read back as a double.
pub fn round9(x: f64) -> f64 {
    if !x.is_finite() {
        return x;
    }
    format!("{:.9}", x).parse::<f64>().unwrap_or(x)
}

fn furrow(psi: f64, chi: f64) -> f64 {
    ((5.0 * psi + 0.7 * chi).sin() + (3.0 * chi - 2.0 * psi + 1.3).sin() + (7.0 * psi - 2.0 * chi + 0.4).sin()) / 3.0
}

/// (x, y, z) of the neuron with number `index` (0-based, by sha256 rank) of `count` in this sector (0..7) and sort ('m','r','t','g','p','a').
/// `count` must be at least 1 and `index` below it; sector must be below 8 (the callers check, this function is the bare formula).
pub fn place(sort: char, sector: usize, index: usize, count: usize) -> (f64, f64, f64) {
    if sort == 'm' {
        return (round9((index as f64 - (count as f64 - 1.0) / 2.0) * 0.02), 0.0, 0.0);
    }
    let (l, side) = (sector / 2, sector % 2);
    let sx = if side == 1 { 1.0 } else { -1.0 };
    let (psi0, psi1, chi0, chi1) = lobe(l);
    let i = index as f64;
    let frac = (i + 0.5) / count as f64;
    let psi = psi0 + (psi1 - psi0) * frac;
    let chi = chi0 + (chi1 - chi0) * (((i + 0.5) * GOLDEN_FRACTION) % 1.0);
    let rho = rho_of(sort).unwrap_or(CORTEX.0 + (CORTEX.1 - CORTEX.0) * frac);
    let k = 1.0 + FURROW * furrow(psi, chi);
    let lat = AX * psi.sin() * chi.sin() * k;
    let mut up = AY * psi.sin() * chi.cos() * k;
    let front = AZ * psi.cos() * k;
    if up < FLAT_Y {
        up = FLAT_Y + (up - FLAT_Y) * FLAT_K;
    }
    (round9(sx * (GAP / 2.0 + AX + rho * lat)), round9(rho * up), round9(rho * front))
}

/// Sector 0..7 = 2 * lobe + hemisphere. Topic number i of the list -> sector i mod 8; an unknown topic -> occipital, the hemisphere from the parity of `rank`.
pub fn sector_of(area: Option<&str>, areas: &[String], rank: usize) -> usize {
    if let Some(a) = area {
        if let Some(i) = areas.iter().position(|x| x == a) {
            return i % 8;
        }
    }
    2 * OTHER_LOBE + rank % 2
}

/// The ids ordered by the hex digest of sha256(id as UTF-8): same ids, same order, whatever order they arrive in (a stable sort, as in Python).
pub fn rank_in_group(ids: &[String]) -> Vec<String> {
    let mut keyed: Vec<([u8; 32], &String)> = ids.iter().map(|id| (sha256::digest(id.as_bytes()), id)).collect();
    keyed.sort_by(|a, b| a.0.cmp(&b.0)); // byte order of the digest == order of the lower-case hex text
    keyed.into_iter().map(|(_, id)| id.clone()).collect()
}

/// One point of `data.json`: id, sort (`s`; "m", "r", "t", "g", "p" are special, every other word, even a missing one, lies in the cortex like a task,
/// but forms its own group: a missing `s` and an empty one are different groups, as `undefined` and `""` are in the browser) and topic (`b`).
#[derive(Clone, Debug, PartialEq)]
pub struct Point {
    pub id: String,
    pub sort: Option<String>,
    pub area: Option<String>,
}

/// The single letter `place` understands for a sort word.
pub fn formula_sort(sort: Option<&str>) -> char {
    match sort {
        Some("m") => 'm',
        Some("r") => 'r',
        Some("t") => 't',
        Some("g") => 'g',
        Some("p") => 'p',
        _ => 'a',
    }
}

/// The place and sector of every point, in the order of the input. Err("dup-id") if two points share an id.
pub fn layout_all(points: &[Point], areas: &[String]) -> Result<Vec<(usize, (f64, f64, f64))>, &'static str> {
    let mut seen = HashSet::new();
    for p in points {
        if !seen.insert(p.id.as_str()) {
            return Err("dup-id");
        }
    }
    let known = |p: &Point| p.area.as_deref().map_or(false, |a| areas.iter().any(|x| x == a));
    // unknown-topic points of one sort get their rank from the sha256 order among themselves
    let mut unknown_by_sort: Vec<(Option<&str>, Vec<String>)> = Vec::new();
    for p in points {
        if p.sort.as_deref() != Some("m") && !known(p) {
            match unknown_by_sort.iter_mut().find(|(s, _)| *s == p.sort.as_deref()) {
                Some((_, ids)) => ids.push(p.id.clone()),
                None => unknown_by_sort.push((p.sort.as_deref(), vec![p.id.clone()])),
            }
        }
    }
    let mut unknown_rank: HashMap<String, usize> = HashMap::new();
    for (_, ids) in &unknown_by_sort {
        for (i, id) in rank_in_group(ids).into_iter().enumerate() {
            unknown_rank.insert(id, i);
        }
    }
    let mut sectors = Vec::with_capacity(points.len());
    let mut groups: Vec<((Option<&str>, usize), Vec<String>)> = Vec::new();
    for p in points {
        let sec = if p.sort.as_deref() == Some("m") { 0 } else { sector_of(p.area.as_deref(), areas, unknown_rank.get(&p.id).copied().unwrap_or(0)) };
        sectors.push(sec);
        let key = (p.sort.as_deref(), sec);
        match groups.iter_mut().find(|(k, _)| *k == key) {
            Some((_, ids)) => ids.push(p.id.clone()),
            None => groups.push((key, vec![p.id.clone()])),
        }
    }
    let mut pos: HashMap<String, (f64, f64, f64)> = HashMap::new();
    for ((sort, sec), ids) in &groups {
        let ordered = rank_in_group(ids);
        let n = ordered.len();
        for (i, id) in ordered.into_iter().enumerate() {
            pos.insert(id, place(formula_sort(*sort), *sec, i, n));
        }
    }
    Ok(points.iter().zip(sectors).map(|(p, s)| (s, pos[&p.id])).collect())
}

/// Is (x, y, z) inside the envelope of the two hemispheres (surface pushed out by the furrow depth)? Used to prove every neuron lies in the form.
pub fn in_form(x: f64, y: f64, z: f64, tol: f64) -> bool {
    let side_right = x >= 0.0;
    let cx = (if side_right { 1.0 } else { -1.0 }) * (GAP / 2.0 + AX);
    let yy = if y < FLAT_Y { FLAT_Y + (y - FLAT_Y) / FLAT_K } else { y };
    let q = ((x - cx) / AX).powi(2) + (yy / AY).powi(2) + (z / AZ).powi(2);
    let bound = (1.0 + FURROW).powi(2) + tol;
    q <= bound && (if side_right { x > 0.0 } else { x < 0.0 })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round9_is_exact_decimal_rounding() {
        // values checked against Python 3 round(x, 9)
        assert_eq!(round9(0.1234567895), 0.123456789); // the binary value is just below the tie ...
        assert_ne!((0.1234567895f64 * 1e9).round() / 1e9, round9(0.1234567895)); // ... which the naive multiply-and-round gets wrong
        assert_eq!(round9(-1e-12).to_bits(), (-0.0f64).to_bits());
        assert_eq!(round9(2.5e-10), 0.0);
        assert_eq!(round9(1.5e-9), 1e-9);
        assert_eq!(round9(2.5e-9), 3e-9);
        assert_eq!(round9(1.0), 1.0);
    }

    #[test]
    fn rank_order_example_from_the_contract() {
        let ids: Vec<String> = ["a000000000004", "a000000000002", "a000000000001", "a000000000003"].iter().map(|s| s.to_string()).collect();
        assert_eq!(rank_in_group(&ids), ["a000000000001", "a000000000003", "a000000000002", "a000000000004"]);
    }

    #[test]
    fn sector_rules() {
        let areas: Vec<String> = (0..10).map(|i| format!("t{}", i)).collect();
        assert_eq!(sector_of(Some("t3"), &areas, 0), 3);
        assert_eq!(sector_of(Some("t9"), &areas, 0), 1); // the ninth entry shares a sector with the first
        assert_eq!(sector_of(Some("zz"), &areas, 0), 6);
        assert_eq!(sector_of(None, &areas, 1), 7);
    }

    #[test]
    fn duplicate_ids_are_refused() {
        let p = Point { id: "x".into(), sort: Some("a".into()), area: None };
        assert_eq!(layout_all(&[p.clone(), p], &[]), Err("dup-id"));
    }

    #[test]
    fn layout_all_is_independent_of_input_order() {
        let areas: Vec<String> = ["alpha", "beta", "gamma"].iter().map(|s| s.to_string()).collect();
        let mut pts: Vec<Point> = (0..40)
            .map(|i| Point { id: format!("a{:012}", i), sort: Some(if i % 7 == 0 { "g" } else { "a" }.to_string()), area: Some(["alpha", "beta", "gamma", "other"][i % 4].to_string()) })
            .collect();
        let forward = layout_all(&pts, &areas).unwrap();
        let by_id: HashMap<String, _> = pts.iter().map(|p| p.id.clone()).zip(forward).collect();
        pts.reverse();
        let reversed = layout_all(&pts, &areas).unwrap();
        for (p, r) in pts.iter().zip(reversed) {
            assert_eq!(by_id[&p.id], r);
        }
    }
}
