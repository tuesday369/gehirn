// SPDX-License-Identifier: AGPL-3.0-or-later
//! The bare `extern "C"` exports of the wasm module (no wasm-bindgen).
//!
//! WHAT: five functions. JavaScript asks `gc_in(n)` for a buffer of n bytes inside the module's memory, writes the input there, calls
//!       `gc_op(op)`, then reads `gc_out_len()` bytes at `gc_out_ptr()`. `gc_op` returns the output length (>= 0), or a negative number with the
//!       reason text in the output buffer (-1 error). `gc_version()` is the interface version.
//! WHY SO: the whole unsafe surface of the crate is this file, and this file contains no `unsafe` block: the lint `unsafe_code` flags every
//!       `#[no_mangle]` export on its own (a no_mangle symbol can clash with any other symbol), so the module needs `allow(unsafe_code)`; the crate
//!       root denies it everywhere else and the logic modules `forbid` it. The buffers live in a Mutex<Vec<u8>> owned by Rust, so Rust never
//!       reads from a raw pointer JavaScript gave it: it only hands out the address of its own Vec, and JavaScript writes into it.
//! PITFALLS: the address from `gc_in` is valid until the next `gc_in`; the output address until the next `gc_op`. Growing the module's memory
//!       (any allocation) detaches a JavaScript `Uint8Array` view of `memory.buffer`: take a fresh view after every call (gehirn-core.js does).
//!       Single threaded: wasm32-unknown-unknown has no threads here, the Mutex is only the safe way to own a static.
#![allow(unsafe_code)]

use crate::api;
use std::sync::Mutex;

struct Io {
    input: Vec<u8>,
    output: Vec<u8>,
}

static IO: Mutex<Io> = Mutex::new(Io { input: Vec::new(), output: Vec::new() });

pub const VERSION: u32 = 1;

#[no_mangle]
pub extern "C" fn gc_version() -> u32 {
    VERSION
}

/// Make the input buffer n bytes long and return its address.
#[no_mangle]
pub extern "C" fn gc_in(n: usize) -> *mut u8 {
    let mut io = IO.lock().unwrap_or_else(|e| e.into_inner());
    io.input.clear();
    io.input.resize(n, 0);
    io.input.as_mut_ptr()
}

/// Run operation `op` on the input buffer. >= 0: length of the output; -1: error, the output holds the reason text.
#[no_mangle]
pub extern "C" fn gc_op(op: u32) -> i32 {
    let mut io = IO.lock().unwrap_or_else(|e| e.into_inner());
    let result = api::call(op, &io.input);
    let (code, bytes) = match result {
        Ok(bytes) => (0, bytes),
        Err(reason) => (-1, reason.into_bytes()),
    };
    io.output = bytes;
    if code == 0 {
        i32::try_from(io.output.len()).unwrap_or(-1)
    } else {
        code
    }
}

#[no_mangle]
pub extern "C" fn gc_out_ptr() -> *const u8 {
    IO.lock().unwrap_or_else(|e| e.into_inner()).output.as_ptr()
}

#[no_mangle]
pub extern "C" fn gc_out_len() -> usize {
    IO.lock().unwrap_or_else(|e| e.into_inner()).output.len()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::api::{OP_SHA256, OP_VALIDATE_EVENT};

    /// The protocol exactly as gehirn-core.js uses it: reserve, write into the module's memory, run, read the output back.
    #[allow(unsafe_code)] // only the test touches raw memory, the way JavaScript does
    fn roundtrip(op: u32, input: &[u8]) -> (i32, Vec<u8>) {
        let ptr = gc_in(input.len());
        // SAFETY: gc_in made the input buffer exactly input.len() bytes long and nothing else touches it in this thread
        unsafe { std::ptr::copy_nonoverlapping(input.as_ptr(), ptr, input.len()) };
        let code = gc_op(op);
        let (out, len) = (gc_out_ptr(), gc_out_len());
        // SAFETY: gc_op set the output buffer to `len` bytes at `out`; no call has run since
        let bytes = unsafe { std::slice::from_raw_parts(out, len) }.to_vec();
        (code, bytes)
    }

    #[test]
    fn protocol_round_trip_and_errors() {
        // one test function on purpose: the buffers are process-wide, parallel tests would overwrite each other's output
        let (code, out) = roundtrip(OP_SHA256, b"abc");
        assert_eq!((code, out.len()), (32, 32));
        assert_eq!(out[0], 0xba);
        let (code, out) = roundtrip(OP_VALIDATE_EVENT, b"{broken");
        assert_eq!(code as usize, out.len());
        assert_eq!(String::from_utf8(out).unwrap(), "{\"ok\":false,\"reason\":\"not-json\"}");
        let (code, out) = roundtrip(999, b"{}");
        assert_eq!(code, -1);
        assert_eq!(String::from_utf8(out).unwrap(), "unknown-op");
        assert_eq!(gc_version(), VERSION);
        let (code, out) = roundtrip(OP_SHA256, b"");
        assert_eq!((code, out.len()), (32, 32)); // an empty input is legal
    }
}
