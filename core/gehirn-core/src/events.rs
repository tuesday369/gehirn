// SPDX-License-Identifier: AGPL-3.0-or-later
//! The event stream door: schema `gehirn-event.v1` (docs/EVENTS.md).
//!
//! WHAT: `validate_event(&Value)` decides like `gehirn.events.validate_event` (same limits, same fixed reasons, same order of checks) and returns the
//!       NORMALISED event (known keys only). `validate_line(bytes)` adds the line limit and the JSON step. `scan_tail` counts a tail window the way
//!       the fixture `tests/fixtures/events.v1.expect.json` states.
//! WHY SO: the writer, the reader and the Android app all have to agree what a valid line is; the Python door is the reference and the differential
//!       test (core/tools/gen_corpus.py + tests/diff_native.rs + tools/wasm_diff.mjs) proves the Rust door gives the same answer on thousands of lines.
//! PITFALLS: texts are NOT redacted here (the reader redacts when it reads); this door only checks shape and length. Python's `v != 1` accepts the
//!       float 1.0 (but not `true`), so does this port. Lengths count characters (Unicode scalar values), not bytes. Bytes that are not UTF-8 are
//!       "not-json" (a Python reader that decodes with errors="replace" would see U+FFFD instead; the line is not an event either way unless the
//!       bad bytes sit in an unknown key).
#![forbid(unsafe_code)]

use crate::json::{parse, Mode, Value};
use std::collections::BTreeMap;

pub const SCHEMA: &str = "gehirn-event.v1";
pub const LINE_MAX: usize = 4096;
pub const TEXT_MAX: usize = 300;
pub const TAIL_MAX: usize = 256 * 1024;
pub const ROTATE_AT: usize = 1024 * 1024;
pub const FUTURE_MIN: i64 = 5;
pub const AGENTS: [&str; 6] = ["claude-code", "codex", "agy", "deepseek", "qwen", "other"];
pub const SRCS: [&str; 5] = ["hook", "cli", "git", "wrapper", "demo"];
pub const KINDS: [&str; 8] = ["start", "end", "step", "tool", "commit", "test", "gate", "error"];
const RESULTS_END: [&str; 3] = ["done", "stopped", "failed"];
const RESULTS_GATE: [&str; 3] = ["pass", "fail", "unknown"];
const RED_PROBE: [&str; 2] = ["seen", "not-shown"];
const GATES: [&str; 6] = ["T1", "T2", "T3", "T4", "T5", "T6"];
const COUNT_MAX: usize = 40;

fn is_text(v: &Value) -> bool {
    match v {
        Value::Str(s) => {
            let n = s.chars().count();
            n > 0 && n <= TEXT_MAX && !s.contains('\0')
        }
        _ => false,
    }
}

fn is_path(v: &Value) -> bool {
    if !is_text(v) {
        return false;
    }
    let s = v.as_str().unwrap_or("");
    let b = s.as_bytes();
    !s.starts_with('/') && !s.contains('\\') && !s.split('/').any(|seg| seg == "..") && !(b.len() >= 2 && b[0].is_ascii_alphabetic() && b[1] == b':')
}

fn is_count(v: &Value) -> bool {
    matches!(v, Value::Int(i) if (0..1_000_000_000).contains(i))
}

/// `[A-Za-z0-9][A-Za-z0-9_.:-]{0,59}`, ASCII only.
fn is_name(v: &Value) -> bool {
    match v {
        Value::Str(s) => {
            let b = s.as_bytes();
            !b.is_empty() && b.len() <= 60 && b[0].is_ascii_alphanumeric() && b.iter().all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'.' | b':' | b'-'))
        }
        _ => false,
    }
}

/// `[0-9a-f]{7,40}`.
fn is_sha(v: &Value) -> bool {
    match v {
        Value::Str(s) => (7..=40).contains(&s.len()) && s.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')),
        _ => false,
    }
}

fn is_at(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() == 19
        && b.iter().enumerate().all(|(i, c)| match i {
            4 | 7 => *c == b'-',
            10 => *c == b'T',
            13 | 16 => *c == b':',
            _ => c.is_ascii_digit(),
        })
}

fn one_of(v: &Value, list: &[&str]) -> bool {
    v.as_str().map_or(false, |s| list.contains(&s))
}

type Check = fn(&Value) -> bool;

/// Required fields and optional fields of a kind, in the order the reference checks them.
fn fields_of(kind: &str) -> (&'static [(&'static str, Check)], &'static [(&'static str, Check)]) {
    match kind {
        "end" => (&[("result", |v| one_of(v, &RESULTS_END))], &[]),
        "step" | "error" => (&[("text", is_text)], &[]),
        "tool" => (&[("name", is_name)], &[("path", is_path)]),
        "commit" => (&[("repo", is_name), ("sha", is_sha), ("subject", is_text)], &[]),
        "test" => (&[("passed", is_count), ("total", is_count), ("red_probe", |v| one_of(v, &RED_PROBE))], &[]),
        "gate" => (
            &[("gate", |v| one_of(v, &GATES)), ("result", |v| one_of(v, &RESULTS_GATE))],
            &[("count", |v| matches!(v, Value::Str(s) if { let n = s.chars().count(); n > 0 && n <= COUNT_MAX }))],
        ),
        _ => (&[], &[]), // start
    }
}

/// Ok(normalised event) or Err(reason). Reasons are fixed words: bad-shape, bad-version, bad-time, bad-agent, bad-src, unknown-kind, bad-<field>.
pub fn validate_event(obj: &Value) -> Result<Value, String> {
    if !obj.is_obj() {
        return Err("bad-shape".into());
    }
    match obj.get("v") {
        Some(Value::Int(1)) => {}
        Some(Value::Float(f)) if *f == 1.0 => {}
        _ => return Err("bad-version".into()),
    }
    let at = match obj.get("at") {
        Some(Value::Str(s)) if is_at(s) => s.clone(),
        _ => return Err("bad-time".into()),
    };
    let agent = obj.get("agent").filter(|v| one_of(v, &AGENTS)).ok_or("bad-agent")?;
    let src = obj.get("src").filter(|v| one_of(v, &SRCS)).ok_or("bad-src")?;
    let kind = obj.get("kind").filter(|v| one_of(v, &KINDS)).ok_or("unknown-kind")?;
    let kind_s = kind.as_str().unwrap_or("");
    let mut out: Vec<(String, Value)> = vec![
        ("v".into(), Value::Int(1)),
        ("at".into(), Value::Str(at)),
        ("kind".into(), kind.clone()),
        ("agent".into(), agent.clone()),
        ("src".into(), src.clone()),
    ];
    let (required, optional) = fields_of(kind_s);
    for (name, test) in required {
        match obj.get(name) {
            Some(v) if test(v) => out.push((name.to_string(), v.clone())),
            _ => return Err(format!("bad-{}", name.replace('_', "-"))),
        }
    }
    for (name, test) in optional {
        if let Some(v) = obj.get(name) {
            if !test(v) {
                return Err(format!("bad-{}", name));
            }
            out.push((name.to_string(), v.clone()));
        }
    }
    if kind_s == "test" {
        if let (Some(Value::Int(p)), Some(Value::Int(t))) = (obj.get("passed"), obj.get("total")) {
            if p > t {
                return Err("bad-passed".into());
            }
        }
    }
    Ok(Value::Obj(out))
}

/// One raw line (without the newline): the length limit, JSON, then the schema. Err carries the reason (`too-long`, `not-json` or a schema reason).
pub fn validate_line(raw: &[u8]) -> Result<Value, String> {
    if raw.len() > LINE_MAX {
        return Err("too-long".into());
    }
    let text = std::str::from_utf8(raw).map_err(|_| "not-json".to_string())?;
    let value = parse(text, Mode::Python).map_err(|_| "not-json".to_string())?;
    validate_event(&value)
}

/// Minutes since 1970-01-01 of a `YYYY-MM-DDTHH:MM:SS` text read as if it were UTC (both sides of a comparison use the same clock). None if malformed.
pub fn at_minutes(at: &str) -> Option<i64> {
    if !is_at(at) {
        return None;
    }
    let n = |a: usize, b: usize| at[a..b].parse::<i64>().ok();
    let (y, m, d, hh, mm) = (n(0, 4)?, n(5, 7)?, n(8, 10)?, n(11, 13)?, n(14, 16)?);
    if !(1..=12).contains(&m) || !(1..=31).contains(&d) || hh > 23 || mm > 59 {
        return None;
    }
    // days from civil (Howard Hinnant)
    let y2 = if m <= 2 { y - 1 } else { y };
    let era = y2.div_euclid(400);
    let yoe = y2 - era * 400;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    Some((era * 146097 + doe - 719468) * 1440 + hh * 60 + mm)
}

/// The counts of one tail window.
#[derive(Debug, Default, PartialEq)]
pub struct Scan {
    pub lines: usize,
    pub dropped_first_partial_line: usize,
    pub valid: usize,
    pub rejected: usize,
    pub reasons: BTreeMap<String, usize>,
    pub future: usize,
}

/// Count the lines of a tail window. `cut` = the window starts in the middle of the file, so its first line may be cut and is dropped.
/// Blank lines are ignored. `now_min` (minutes, same clock as `at_minutes`) lets a valid line count as "future" when its `at` is more than FUTURE_MIN ahead.
pub fn scan_tail(window: &[u8], cut: bool, now_min: Option<i64>) -> Scan {
    let mut scan = Scan::default();
    let mut first = true;
    for raw in window.split(|b| *b == b'\n') {
        if raw.is_empty() || raw.iter().all(|b| b.is_ascii_whitespace()) {
            continue;
        }
        scan.lines += 1;
        if first && cut {
            first = false;
            scan.dropped_first_partial_line = 1;
            continue;
        }
        first = false;
        match validate_line(raw) {
            Ok(ev) => {
                scan.valid += 1;
                if let (Some(now), Some(Value::Str(at))) = (now_min, ev.get("at")) {
                    if at_minutes(at).map_or(false, |m| m > now + FUTURE_MIN) {
                        scan.future += 1;
                    }
                }
            }
            Err(reason) => {
                scan.rejected += 1;
                *scan.reasons.entry(reason).or_insert(0) += 1;
            }
        }
    }
    scan
}

#[cfg(test)]
mod tests {
    use super::*;

    fn check(line: &str) -> Result<Value, String> {
        validate_line(line.as_bytes())
    }
    const BASE: &str = "\"v\":1,\"at\":\"2026-10-25T20:31:10\",\"agent\":\"codex\",\"src\":\"cli\"";

    #[test]
    fn each_kind_valid_and_normalised() {
        let lines = [
            format!("{{{},\"kind\":\"start\"}}", BASE),
            format!("{{{},\"kind\":\"end\",\"result\":\"done\"}}", BASE),
            format!("{{{},\"kind\":\"step\",\"text\":\"x\"}}", BASE),
            format!("{{{},\"kind\":\"tool\",\"name\":\"Edit\",\"path\":\"a/b.py\"}}", BASE),
            format!("{{{},\"kind\":\"commit\",\"repo\":\"r\",\"sha\":\"abcdef1\",\"subject\":\"s\"}}", BASE),
            format!("{{{},\"kind\":\"test\",\"passed\":3,\"total\":3,\"red_probe\":\"seen\"}}", BASE),
            format!("{{{},\"kind\":\"gate\",\"gate\":\"T4\",\"result\":\"pass\",\"count\":\"12 of 12\"}}", BASE),
            format!("{{{},\"kind\":\"error\",\"text\":\"e\"}}", BASE),
        ];
        for l in &lines {
            assert!(check(l).is_ok(), "{}", l);
        }
        // an unknown key is dropped
        let ev = check(&format!("{{{},\"kind\":\"start\",\"extra\":[1,2]}}", BASE)).unwrap();
        assert!(ev.get("extra").is_none());
    }

    #[test]
    fn reasons_in_the_order_of_the_reference() {
        assert_eq!(check("[1]"), Err("bad-shape".into()));
        assert_eq!(check("{\"v\":2}"), Err("bad-version".into()));
        assert_eq!(check("{\"v\":true}"), Err("bad-version".into()));
        assert_eq!(check("{\"v\":1.0,\"at\":\"x\"}"), Err("bad-time".into()));
        assert_eq!(check("{\"v\":1,\"at\":\"2026-10-25T20:31:10\",\"agent\":\"gpt\"}"), Err("bad-agent".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"dance\"}}", BASE)), Err("unknown-kind".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"step\"}}", BASE)), Err("bad-text".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"test\",\"passed\":5,\"total\":3,\"red_probe\":\"seen\"}}", BASE)), Err("bad-passed".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"test\",\"passed\":1,\"total\":3,\"red_probe\":\"maybe\"}}", BASE)), Err("bad-red-probe".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"test\",\"passed\":1.0,\"total\":3,\"red_probe\":\"seen\"}}", BASE)), Err("bad-passed".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"tool\",\"name\":\"Edit\",\"path\":\"../x\"}}", BASE)), Err("bad-path".into()));
        assert_eq!(check("{not json"), Err("not-json".into()));
    }

    #[test]
    fn limits() {
        let long = format!("{{{},\"kind\":\"step\",\"text\":\"{}\"}}", BASE, "x".repeat(4100));
        assert_eq!(check(&long), Err("too-long".into()));
        let t300 = format!("{{{},\"kind\":\"step\",\"text\":\"{}\"}}", BASE, "é".repeat(300));
        assert!(check(&t300).is_ok()); // 300 characters, 600 bytes
        let t301 = format!("{{{},\"kind\":\"step\",\"text\":\"{}\"}}", BASE, "é".repeat(301));
        assert_eq!(check(&t301), Err("bad-text".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"step\",\"text\":\"a\\u0000b\"}}", BASE)), Err("bad-text".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"test\",\"passed\":0,\"total\":1000000000,\"red_probe\":\"seen\"}}", BASE)), Err("bad-total".into()));
        assert_eq!(check(&format!("{{{},\"kind\":\"tool\",\"name\":\"{}\"}}", BASE, "n".repeat(61))), Err("bad-name".into()));
        assert!(check(&format!("{{{},\"kind\":\"tool\",\"name\":\"{}\"}}", BASE, "n".repeat(60))).is_ok());
        assert_eq!(check(&format!("{{{},\"kind\":\"tool\",\"name\":\"Edit\",\"path\":\"C:/x\"}}", BASE)), Err("bad-path".into()));
    }

    #[test]
    fn minutes_and_future() {
        assert_eq!(at_minutes("1970-01-01T00:00:00"), Some(0));
        assert_eq!(at_minutes("1970-01-02T00:01:59"), Some(1441));
        assert_eq!(at_minutes("2000-03-01T00:00:00"), Some(11017 * 1440));
        assert_eq!(at_minutes("2026-13-01T00:00:00"), None);
    }
}
