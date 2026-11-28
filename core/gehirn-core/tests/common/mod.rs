// SPDX-License-Identifier: AGPL-3.0-or-later
//! Shared helpers of the integration tests: reading the corpus, running one case through `api::call`, comparing with the reference answer.
#![allow(dead_code)]

use gehirn_core::api;
use gehirn_core::json::{parse, Mode, Value};
use std::collections::BTreeMap;
use std::path::PathBuf;

pub struct Case {
    pub op: u32,
    pub name: String,
    pub input: Value,
    pub expect: Value,
}

pub fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..")
}

pub fn fixture(name: &str) -> String {
    let path = repo_root().join("tests").join("fixtures").join(name);
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("cannot read {}: {}", path.display(), e))
}

/// How two numbers are compared.
#[derive(Clone, Copy)]
pub enum Cmp {
    /// identical bit pattern (the layout)
    Bits,
    /// equal as numbers (-0 equals 0)
    Eq,
    /// absolute difference at most this (only `halo`: exp() of glibc, of the wasm libm and of V8 differ in the last bit)
    Tol(f64),
}

/// Same value? Numbers as `cmp` says, objects without regard to key order.
pub fn same(a: &Value, b: &Value, cmp: Cmp) -> bool {
    match (a, b) {
        (Value::Arr(x), Value::Arr(y)) => x.len() == y.len() && x.iter().zip(y).all(|(p, q)| same(p, q, cmp)),
        (Value::Obj(x), Value::Obj(y)) => {
            let mx: BTreeMap<&str, &Value> = x.iter().map(|(k, v)| (k.as_str(), v)).collect();
            let my: BTreeMap<&str, &Value> = y.iter().map(|(k, v)| (k.as_str(), v)).collect();
            mx.len() == my.len() && mx.iter().all(|(k, v)| my.get(k).map_or(false, |w| same(v, w, cmp)))
        }
        (Value::Str(x), Value::Str(y)) => x == y,
        (Value::Bool(x), Value::Bool(y)) => x == y,
        (Value::Null, Value::Null) => true,
        _ => match (a.as_f64(), b.as_f64()) {
            (Some(x), Some(y)) => match cmp {
                Cmp::Bits => x.to_bits() == y.to_bits(),
                Cmp::Eq => x == y,
                Cmp::Tol(t) => (x - y).abs() <= t,
            },
            _ => false,
        },
    }
}

pub fn load_corpus(text: &str) -> Vec<Case> {
    text.lines()
        .filter(|l| !l.is_empty())
        .map(|line| {
            let v = parse(line, Mode::Js).unwrap_or_else(|e| panic!("corpus line is not JSON ({}): {}", e, &line[..line.len().min(120)]));
            Case {
                op: match v.get("op") {
                    Some(Value::Int(i)) => *i as u32,
                    _ => panic!("corpus line without op"),
                },
                name: v.get("name").and_then(Value::as_str).unwrap_or("").to_string(),
                input: v.get("in").cloned().unwrap_or(Value::Null),
                expect: v.get("expect").cloned().unwrap_or(Value::Null),
            }
        })
        .collect()
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

fn unhex(s: &str) -> Vec<u8> {
    (0..s.len() / 2).map(|i| u8::from_str_radix(&s[2 * i..2 * i + 2], 16).unwrap()).collect()
}

/// Run one case through the same entry point the wasm module uses. Ok(()) if the answer equals the reference answer.
pub fn run_case(c: &Case) -> Result<(), String> {
    let input: Vec<u8> = match (c.op, &c.input) {
        (api::OP_SHA256, Value::Str(h)) => unhex(h),
        (api::OP_VALIDATE_EVENT, Value::Str(line)) => line.clone().into_bytes(),
        (_, v) => v.to_json().into_bytes(),
    };
    let out = api::call(c.op, &input);
    if c.op == api::OP_LAYOUT_ALL && c.expect == Value::Null {
        return if out.is_err() { Ok(()) } else { Err("expected an error (duplicate id), got an answer".into()) };
    }
    let bytes = out.map_err(|e| format!("error {}", e))?;
    if c.op == api::OP_SHA256 {
        let got = hex(&bytes);
        return if Some(got.as_str()) == c.expect.as_str() { Ok(()) } else { Err(format!("sha256 {} != {:?}", got, c.expect)) };
    }
    let got = parse(std::str::from_utf8(&bytes).map_err(|_| "output is not UTF-8")?, Mode::Js).map_err(|e| format!("output is not JSON: {}", e))?;
    let cmp = cmp_for(c.op);
    if same(&got, &c.expect, cmp) {
        Ok(())
    } else {
        Err(format!("got {} expected {}", cut(&got.to_json()), cut(&c.expect.to_json())))
    }
}

/// The layout must agree to the last bit; `halo` to 1e-12 (see `Cmp::Tol`); everything else exactly.
pub fn cmp_for(op: u32) -> Cmp {
    match op {
        api::OP_PLACE | api::OP_LAYOUT_ALL => Cmp::Bits,
        api::OP_HALO => Cmp::Tol(1e-12),
        _ => Cmp::Eq,
    }
}

fn cut(s: &str) -> String {
    s.chars().take(300).collect()
}
