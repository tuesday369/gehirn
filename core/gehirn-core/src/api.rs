// SPDX-License-Identifier: AGPL-3.0-or-later
//! The one entry point behind the wasm exports: `call(op, input)` -> output bytes.
//!
//! WHAT: every function of the core as an "operation" with a JSON input and a JSON output (sha256 has raw bytes). `Op` numbers are part of the
//!       interface (core/gehirn-core.js repeats them); never renumber, only append.
//! WHY SO: a plain byte-in / byte-out surface is the smallest thing wasm can export without wasm-bindgen and without unsafe code in the logic:
//!       JavaScript writes the input into the module's memory, calls `gc_op`, reads the output. The same `call` is what the native tests and the
//!       differential driver use, so wasm and native run exactly the same code path above the memory copy.
//! PITFALLS: numbers cross as JSON text; Rust prints the shortest text that reads back as the same double, so nothing is lost. Input is untrusted:
//!       nothing here panics on bad input, it returns Err(reason).
#![forbid(unsafe_code)]

use crate::events;
use crate::firing;
use crate::json::{parse, Mode, Value};
use crate::layout;
use crate::sha256;

pub const OP_SHA256: u32 = 1;
pub const OP_PLACE: u32 = 2;
pub const OP_LAYOUT_ALL: u32 = 3;
pub const OP_VALIDATE_EVENT: u32 = 4;
pub const OP_SCAN_TAIL: u32 = 5;
pub const OP_SPIKES_FROM: u32 = 6;
pub const OP_LIMIT: u32 = 7;
pub const OP_PRESENT: u32 = 8;
pub const OP_DECAY: u32 = 9;
pub const OP_HALO: u32 = 10;
pub const OP_ACTIVE_PULSES: u32 = 11;
pub const OP_NEEDS_FRAME: u32 = 12;

fn obj(items: Vec<(&str, Value)>) -> Value {
    Value::Obj(items.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}

fn num(v: &Value, key: &str) -> Result<f64, String> {
    v.get(key).and_then(Value::as_f64).ok_or_else(|| format!("bad-{}", key))
}

fn whole(v: &Value, key: &str, max: usize) -> Result<usize, String> {
    match v.get(key) {
        Some(Value::Int(i)) if *i >= 0 && (*i as u64) <= max as u64 => Ok(*i as usize),
        _ => Err(format!("bad-{}", key)),
    }
}

fn xyz(p: (f64, f64, f64)) -> Value {
    Value::Arr(vec![Value::Float(p.0), Value::Float(p.1), Value::Float(p.2)])
}

/// Run one operation. Err carries a short reason word.
pub fn call(op: u32, input: &[u8]) -> Result<Vec<u8>, String> {
    if op == OP_SHA256 {
        return Ok(sha256::digest(input).to_vec());
    }
    if op == OP_VALIDATE_EVENT {
        let out = match events::validate_line(input) {
            Ok(ev) => obj(vec![("ok", Value::Bool(true)), ("event", ev)]),
            Err(reason) => obj(vec![("ok", Value::Bool(false)), ("reason", Value::Str(reason))]),
        };
        return Ok(out.to_json().into_bytes());
    }
    let text = std::str::from_utf8(input).map_err(|_| "bad-utf8".to_string())?;
    let v = parse(text, Mode::Js).map_err(|e| format!("bad-json: {}", e))?;
    let out: Value = match op {
        OP_PLACE => {
            let sort = layout::formula_sort(Some(v.get("sort").and_then(Value::as_str).ok_or("bad-sort")?));
            let count = whole(&v, "count", 1 << 24)?;
            let index = whole(&v, "index", 1 << 24)?;
            let sector = whole(&v, "sector", 7)?;
            if count == 0 || index >= count {
                return Err("bad-index".into());
            }
            xyz(layout::place(sort, sector, index, count))
        }
        OP_LAYOUT_ALL => {
            let areas: Vec<String> = match v.get("areas") {
                Some(Value::Arr(a)) => a.iter().map(|x| x.as_str().map(str::to_string).ok_or("bad-areas")).collect::<Result<_, _>>()?,
                _ => return Err("bad-areas".into()),
            };
            let mut points = Vec::new();
            for p in v.get("points").and_then(Value::as_arr).ok_or("bad-points")? {
                let id = p.get("id").and_then(Value::as_str).ok_or("bad-point")?.to_string();
                let sort = p.get("s").and_then(Value::as_str).map(str::to_string);
                let area = p.get("b").and_then(Value::as_str).map(str::to_string);
                points.push(layout::Point { id, sort, area });
            }
            let placed = layout::layout_all(&points, &areas).map_err(str::to_string)?;
            Value::Arr(placed.into_iter().map(|(sector, p)| obj(vec![("sector", Value::Int(sector as i64)), ("xyz", xyz(p))])).collect())
        }
        OP_SCAN_TAIL => {
            let window = v.get("text").and_then(Value::as_str).ok_or("bad-text")?;
            let cut = matches!(v.get("cut"), Some(Value::Bool(true)));
            let now_min = v.get("now_min").and_then(Value::as_f64).map(|m| m as i64);
            let scan = events::scan_tail(window.as_bytes(), cut, now_min);
            obj(vec![
                ("lines", Value::Int(scan.lines as i64)),
                ("dropped_first_partial_line", Value::Int(scan.dropped_first_partial_line as i64)),
                ("valid", Value::Int(scan.valid as i64)),
                ("rejected", Value::Int(scan.rejected as i64)),
                ("reasons", Value::Obj(scan.reasons.into_iter().map(|(k, n)| (k, Value::Int(n as i64))).collect())),
                ("future", Value::Int(scan.future as i64)),
            ])
        }
        OP_SPIKES_FROM => {
            let null = Value::Null;
            Value::Arr(firing::spikes_from(v.get("prev").unwrap_or(&null), v.get("next").unwrap_or(&null)))
        }
        OP_LIMIT => {
            let spikes = v.get("spikes").and_then(Value::as_arr).unwrap_or(&[]);
            let times: Vec<f64> = v.get("times").and_then(Value::as_arr).unwrap_or(&[]).iter().filter_map(Value::as_finite).collect();
            let r = firing::limit(spikes, num(&v, "nowMs")?, &times);
            obj(vec![
                ("fire", Value::Arr(r.fire)),
                ("merged", Value::Int(r.merged as i64)),
                ("times", Value::Arr(r.times.into_iter().map(Value::Float).collect())),
            ])
        }
        OP_PRESENT => {
            let null = Value::Null;
            firing::present(v.get("spikes").unwrap_or(&null), v.get("opts").unwrap_or(&null))
        }
        OP_DECAY => Value::Float(firing::decay(num(&v, "ageMs")?, v.get("durMs").and_then(Value::as_f64).unwrap_or(firing::PULSE_MS))),
        OP_HALO => Value::Float(firing::halo(num(&v, "ageMin")?)),
        OP_ACTIVE_PULSES => {
            let null = Value::Null;
            let max = match v.get("max") {
                Some(Value::Int(m)) if *m >= 0 => *m as usize,
                _ => firing::MAX_PULSES,
            };
            Value::Arr(firing::active_pulses(v.get("flashes").unwrap_or(&null), num(&v, "nowMs")?, max))
        }
        OP_NEEDS_FRAME => {
            let null = Value::Null;
            Value::Bool(firing::needs_frame(v.get("flashes").unwrap_or(&null), num(&v, "nowMs")?, v.get("state").unwrap_or(&null)))
        }
        _ => return Err("unknown-op".into()),
    };
    Ok(out.to_json().into_bytes())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(op: u32, input: &str) -> String {
        String::from_utf8(call(op, input.as_bytes()).unwrap()).unwrap()
    }

    #[test]
    fn sha256_and_place_round_trip() {
        assert_eq!(call(OP_SHA256, b"abc").unwrap()[..4], [0xba, 0x78, 0x16, 0xbf]);
        assert_eq!(run(OP_PLACE, "{\"sort\":\"m\",\"sector\":0,\"index\":0,\"count\":1}"), "[0,0,0]");
    }

    #[test]
    fn bad_input_is_an_error_not_a_panic() {
        assert!(call(OP_PLACE, b"{\"sort\":\"a\",\"sector\":9,\"index\":0,\"count\":1}").is_err());
        assert!(call(OP_PLACE, b"{\"sort\":\"a\",\"sector\":0,\"index\":1,\"count\":1}").is_err());
        assert!(call(OP_PLACE, b"{\"sort\":\"a\",\"sector\":0,\"index\":0,\"count\":0}").is_err());
        assert!(call(OP_LAYOUT_ALL, b"{}").is_err());
        assert!(call(OP_SPIKES_FROM, b"nope").is_err());
        assert!(call(OP_SPIKES_FROM, &[0xff, 0xfe]).is_err());
        assert!(call(999, b"{}").is_err());
        assert_eq!(run(OP_VALIDATE_EVENT, "{broken"), "{\"ok\":false,\"reason\":\"not-json\"}");
    }

    #[test]
    fn layout_all_through_the_api() {
        let out = run(OP_LAYOUT_ALL, "{\"areas\":[\"x\"],\"points\":[{\"id\":\"a000000000001\",\"s\":\"a\",\"b\":\"x\"},{\"id\":\"m1\",\"s\":\"m\"}]}");
        assert!(out.starts_with("[{\"sector\":0,\"xyz\":["), "{}", out);
        assert!(call(OP_LAYOUT_ALL, b"{\"areas\":[],\"points\":[{\"id\":\"x\"},{\"id\":\"x\"}]}").is_err());
    }
}
