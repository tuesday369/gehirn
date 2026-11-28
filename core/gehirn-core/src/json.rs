// SPDX-License-Identifier: AGPL-3.0-or-later
//! A small, strict JSON reader and writer (no dependencies).
//!
//! WHAT: `parse(text, mode)` builds a `Value` tree, `Value::write` / `to_json` print one. Duplicate keys keep the LAST value at the position of the
//!       FIRST (what Python's `json.loads` and JavaScript's `JSON.parse` both do).
//! WHY SO: the event door must decide exactly like `gehirn.events.validate_event` after `json.loads`, and the firing logic must read exactly what
//!         `JSON.parse` gives `firing.js`. The two references differ in one place only: Python accepts the constants NaN, Infinity and -Infinity,
//!         JavaScript does not. `Mode::Python` and `Mode::Js` carry that difference; everything else is the strict RFC 8259 grammar.
//! PITFALLS: a lone surrogate escape (`\ud800`) cannot live in a Rust `String`; it is stored as U+FFFD, which keeps the character count right (the
//!         only thing the callers measure). Nesting deeper than `MAX_DEPTH` is refused. Integers are kept apart from floats because Python's
//!         `isinstance(x, int)` does so (`12.0` is not an int, `12` is); integers outside i64 become `BigInt` and count as numbers only.
#![forbid(unsafe_code)]

use std::collections::HashMap;

/// Deepest nesting accepted. A 4096-byte event line can hold about 2048 levels; Python 3.14 accepts all of them.
pub const MAX_DEPTH: usize = 2100;

/// Which reference decides the grammar.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Mode {
    /// Python `json.loads`: also accepts `NaN`, `Infinity`, `-Infinity`.
    Python,
    /// JavaScript `JSON.parse`: only the RFC constants.
    Js,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    Null,
    Bool(bool),
    /// An integer literal that fits i64.
    Int(i64),
    /// An integer literal outside i64 (value approximated).
    BigInt(f64),
    Float(f64),
    Str(String),
    Arr(Vec<Value>),
    Obj(Vec<(String, Value)>),
}

impl Value {
    pub fn get(&self, key: &str) -> Option<&Value> {
        match self {
            Value::Obj(items) => items.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
    pub fn as_str(&self) -> Option<&str> {
        match self {
            Value::Str(s) => Some(s),
            _ => None,
        }
    }
    /// Any number as f64 (JavaScript has only this one number type).
    pub fn as_f64(&self) -> Option<f64> {
        match self {
            Value::Int(i) => Some(*i as f64),
            Value::BigInt(f) | Value::Float(f) => Some(*f),
            _ => None,
        }
    }
    /// JavaScript `isNum`: a finite number.
    pub fn as_finite(&self) -> Option<f64> {
        self.as_f64().filter(|f| f.is_finite())
    }
    pub fn is_obj(&self) -> bool {
        matches!(self, Value::Obj(_))
    }
    pub fn as_arr(&self) -> Option<&[Value]> {
        match self {
            Value::Arr(a) => Some(a),
            _ => None,
        }
    }
    pub fn to_json(&self) -> String {
        let mut out = String::new();
        self.write(&mut out);
        out
    }
    pub fn write(&self, out: &mut String) {
        match self {
            Value::Null => out.push_str("null"),
            Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
            Value::Int(i) => out.push_str(&i.to_string()),
            Value::BigInt(f) | Value::Float(f) => {
                if f.is_finite() {
                    out.push_str(&format!("{}", f));
                } else {
                    out.push_str("null"); // JSON has no NaN or Infinity (JavaScript's JSON.stringify prints null as well)
                }
            }
            Value::Str(s) => write_str(s, out),
            Value::Arr(items) => {
                out.push('[');
                for (i, v) in items.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    v.write(out);
                }
                out.push(']');
            }
            Value::Obj(items) => {
                out.push('{');
                for (i, (k, v)) in items.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    write_str(k, out);
                    out.push(':');
                    v.write(out);
                }
                out.push('}');
            }
        }
    }
}

fn write_str(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

/// Parse one complete JSON text. Err carries a short fixed reason.
pub fn parse(text: &str, mode: Mode) -> Result<Value, &'static str> {
    let mut p = Parser { b: text.as_bytes(), i: 0, mode };
    p.ws();
    let v = p.value(0)?;
    p.ws();
    if p.i != p.b.len() {
        return Err("extra-data");
    }
    Ok(v)
}

struct Parser<'a> {
    b: &'a [u8],
    i: usize,
    mode: Mode,
}

impl Parser<'_> {
    fn ws(&mut self) {
        while self.i < self.b.len() && matches!(self.b[self.i], b' ' | b'\t' | b'\n' | b'\r') {
            self.i += 1;
        }
    }

    fn eat(&mut self, lit: &str) -> bool {
        if self.b[self.i..].starts_with(lit.as_bytes()) {
            self.i += lit.len();
            true
        } else {
            false
        }
    }

    fn value(&mut self, depth: usize) -> Result<Value, &'static str> {
        if depth > MAX_DEPTH {
            return Err("too-deep");
        }
        match self.b.get(self.i) {
            None => Err("unexpected-end"),
            Some(b'{') => self.object(depth),
            Some(b'[') => self.array(depth),
            Some(b'"') => Ok(Value::Str(self.string()?)),
            Some(b't') if self.eat("true") => Ok(Value::Bool(true)),
            Some(b'f') if self.eat("false") => Ok(Value::Bool(false)),
            Some(b'n') if self.eat("null") => Ok(Value::Null),
            Some(b'N') if self.mode == Mode::Python && self.eat("NaN") => Ok(Value::Float(f64::NAN)),
            Some(b'I') if self.mode == Mode::Python && self.eat("Infinity") => Ok(Value::Float(f64::INFINITY)),
            Some(b'-') if self.mode == Mode::Python && self.b[self.i..].starts_with(b"-Infinity") => {
                self.i += 9;
                Ok(Value::Float(f64::NEG_INFINITY))
            }
            Some(b'-') | Some(b'0'..=b'9') => self.number(),
            Some(_) => Err("bad-value"),
        }
    }

    fn number(&mut self) -> Result<Value, &'static str> {
        let start = self.i;
        if self.b[self.i] == b'-' {
            self.i += 1;
        }
        match self.b.get(self.i) {
            Some(b'0') => self.i += 1,
            Some(b'1'..=b'9') => {
                while matches!(self.b.get(self.i), Some(b'0'..=b'9')) {
                    self.i += 1;
                }
            }
            _ => return Err("bad-number"),
        }
        let mut is_float = false;
        if self.b.get(self.i) == Some(&b'.') && matches!(self.b.get(self.i + 1), Some(b'0'..=b'9')) {
            is_float = true;
            self.i += 1;
            while matches!(self.b.get(self.i), Some(b'0'..=b'9')) {
                self.i += 1;
            }
        }
        if matches!(self.b.get(self.i), Some(b'e') | Some(b'E')) {
            let mut j = self.i + 1;
            if matches!(self.b.get(j), Some(b'+') | Some(b'-')) {
                j += 1;
            }
            if matches!(self.b.get(j), Some(b'0'..=b'9')) {
                is_float = true;
                while matches!(self.b.get(j), Some(b'0'..=b'9')) {
                    j += 1;
                }
                self.i = j;
            }
        }
        let token = std::str::from_utf8(&self.b[start..self.i]).map_err(|_| "bad-number")?;
        if !is_float {
            return Ok(match token.parse::<i64>() {
                Ok(i) => Value::Int(i),
                Err(_) => Value::BigInt(token.parse::<f64>().map_err(|_| "bad-number")?),
            });
        }
        Ok(Value::Float(token.parse::<f64>().map_err(|_| "bad-number")?))
    }

    fn hex4(&mut self) -> Result<u32, &'static str> {
        let digits = self.b.get(self.i..self.i + 4).ok_or("bad-escape")?;
        let mut v = 0u32;
        for d in digits {
            v = v * 16 + (*d as char).to_digit(16).ok_or("bad-escape")?;
        }
        self.i += 4;
        Ok(v)
    }

    fn string(&mut self) -> Result<String, &'static str> {
        self.i += 1; // the opening quote
        let mut out = String::new();
        loop {
            let start = self.i;
            while self.i < self.b.len() && self.b[self.i] != b'"' && self.b[self.i] != b'\\' && self.b[self.i] >= 0x20 {
                self.i += 1;
            }
            // `b` came from a &str and we only stop at ASCII bytes, so this slice is valid UTF-8
            out.push_str(std::str::from_utf8(&self.b[start..self.i]).map_err(|_| "bad-utf8")?);
            match self.b.get(self.i) {
                None => return Err("unterminated-string"),
                Some(b'"') => {
                    self.i += 1;
                    return Ok(out);
                }
                Some(b'\\') => {
                    self.i += 1;
                    let c = *self.b.get(self.i).ok_or("bad-escape")?;
                    self.i += 1;
                    match c {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\u{8}'),
                        b'f' => out.push('\u{c}'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let hi = self.hex4()?;
                            if (0xD800..0xDC00).contains(&hi) && self.b[self.i..].starts_with(b"\\u") {
                                let save = self.i;
                                self.i += 2;
                                let lo = self.hex4()?;
                                if (0xDC00..0xE000).contains(&lo) {
                                    let cp = 0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00);
                                    out.push(char::from_u32(cp).ok_or("bad-escape")?);
                                } else {
                                    self.i = save; // the second escape is read again on its own
                                    out.push('\u{FFFD}');
                                }
                            } else {
                                out.push(char::from_u32(hi).unwrap_or('\u{FFFD}')); // a lone surrogate becomes U+FFFD (one character, as in Python)
                            }
                        }
                        _ => return Err("bad-escape"),
                    }
                }
                Some(_) => return Err("control-character"), // a raw control character inside a string
            }
        }
    }

    fn array(&mut self, depth: usize) -> Result<Value, &'static str> {
        self.i += 1;
        let mut items = Vec::new();
        self.ws();
        if self.b.get(self.i) == Some(&b']') {
            self.i += 1;
            return Ok(Value::Arr(items));
        }
        loop {
            self.ws();
            items.push(self.value(depth + 1)?);
            self.ws();
            match self.b.get(self.i) {
                Some(b',') => self.i += 1,
                Some(b']') => {
                    self.i += 1;
                    return Ok(Value::Arr(items));
                }
                _ => return Err("bad-array"),
            }
        }
    }

    fn object(&mut self, depth: usize) -> Result<Value, &'static str> {
        self.i += 1;
        let mut items: Vec<(String, Value)> = Vec::new();
        let mut index: HashMap<String, usize> = HashMap::new();
        self.ws();
        if self.b.get(self.i) == Some(&b'}') {
            self.i += 1;
            return Ok(Value::Obj(items));
        }
        loop {
            self.ws();
            if self.b.get(self.i) != Some(&b'"') {
                return Err("bad-key");
            }
            let key = self.string()?;
            self.ws();
            if self.b.get(self.i) != Some(&b':') {
                return Err("bad-object");
            }
            self.i += 1;
            self.ws();
            let v = self.value(depth + 1)?;
            match index.get(&key) {
                Some(&at) => items[at].1 = v,
                None => {
                    index.insert(key.clone(), items.len());
                    items.push((key, v));
                }
            }
            self.ws();
            match self.b.get(self.i) {
                Some(b',') => self.i += 1,
                Some(b'}') => {
                    self.i += 1;
                    return Ok(Value::Obj(items));
                }
                _ => return Err("bad-object"),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn p(s: &str) -> Result<Value, &'static str> {
        parse(s, Mode::Python)
    }

    #[test]
    fn scalars_and_kinds_of_numbers() {
        assert_eq!(p("12"), Ok(Value::Int(12)));
        assert_eq!(p("12.0"), Ok(Value::Float(12.0)));
        assert_eq!(p("1e2"), Ok(Value::Float(100.0)));
        assert_eq!(p("-0"), Ok(Value::Int(0)));
        assert!(matches!(p("123456789012345678901234567890"), Ok(Value::BigInt(_))));
        assert_eq!(p("true"), Ok(Value::Bool(true)));
        assert_eq!(p("null"), Ok(Value::Null));
    }

    #[test]
    fn strict_grammar() {
        for bad in ["", " ", "01", "1.", ".5", "+1", "[1,]", "{\"a\":1,}", "{'a':1}", "[1 2]", "\"a\nb\"", "\"\\x\"", "tru", "1 2", "{\"a\"}", "-", "[", "\"\\u12\""] {
            assert!(p(bad).is_err(), "should be refused: {:?}", bad);
        }
    }

    #[test]
    fn python_constants_only_in_python_mode() {
        assert!(matches!(p("NaN"), Ok(Value::Float(f)) if f.is_nan()));
        assert_eq!(p("-Infinity"), Ok(Value::Float(f64::NEG_INFINITY)));
        assert!(parse("NaN", Mode::Js).is_err());
        assert!(parse("Infinity", Mode::Js).is_err());
    }

    #[test]
    fn strings_surrogates_and_duplicates() {
        assert_eq!(p("\"\\ud83d\\ude00\""), Ok(Value::Str("\u{1F600}".to_string()))); // a pair is ONE character
        assert_eq!(p("\"\\ud800\""), Ok(Value::Str("\u{FFFD}".to_string())));
        assert_eq!(p("\"\\ud800A\""), Ok(Value::Str("\u{FFFD}A".to_string())));
        assert_eq!(p("\"\\ud800\\u0041\""), Ok(Value::Str("\u{FFFD}A".to_string())));
        assert_eq!(p("{\"a\":1,\"b\":2,\"a\":3}").unwrap().to_json(), "{\"a\":3,\"b\":2}");
    }

    #[test]
    fn depth_limit() {
        let ok = format!("{}{}", "[".repeat(2000), "]".repeat(2000));
        assert!(p(&ok).is_ok());
        let deep = format!("{}{}", "[".repeat(MAX_DEPTH + 5), "]".repeat(MAX_DEPTH + 5));
        assert_eq!(p(&deep), Err("too-deep"));
    }

    #[test]
    fn writer_round_trip() {
        let text = "{\"a\":[1,2.5,\"x\\ny\\u0001\",null,true],\"b\":{}}";
        assert_eq!(p(text).unwrap().to_json(), text);
    }
}
