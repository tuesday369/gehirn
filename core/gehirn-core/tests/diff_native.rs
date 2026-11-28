// SPDX-License-Identifier: AGPL-3.0-or-later
//! Differential test, native side: the Rust core against the references (Python for layout, event door and sha256; node + firing.js for the firing logic).
//!
//! WHAT: generates the corpus with `core/tools/gen_corpus.py` (or reads `GC_CORPUS`), runs every case through `api::call` and counts the differences.
//! WHY SO: the same corpus feeds `core/tools/wasm_diff.mjs`; "native = wasm = reference" is then a statement about the same cases.
//! PITFALLS: needs python3 and node on PATH; a missing tool fails the test (it never skips). Set GC_CORPUS to reuse a corpus file.
mod common;
use common::*;
use std::collections::BTreeMap;
use std::process::Command;

fn corpus_text() -> String {
    if let Ok(path) = std::env::var("GC_CORPUS") {
        return std::fs::read_to_string(path).expect("GC_CORPUS is not readable");
    }
    let out = std::path::PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join("corpus.jsonl");
    let status = Command::new("python3")
        .current_dir(repo_root())
        .args(["-I", "core/tools/gen_corpus.py", "--out"])
        .arg(&out)
        .status()
        .expect("python3 is needed for the corpus");
    assert!(status.success(), "gen_corpus.py failed");
    std::fs::read_to_string(out).unwrap()
}

#[test]
fn native_equals_the_references() {
    let cases = load_corpus(&corpus_text());
    let mut per_op: BTreeMap<String, (usize, usize)> = BTreeMap::new();
    let mut shown = 0;
    for c in &cases {
        let entry = per_op.entry(c.name.clone()).or_insert((0, 0));
        entry.0 += 1;
        if let Err(why) = run_case(c) {
            entry.1 += 1;
            if shown < 8 {
                shown += 1;
                eprintln!("DIFF {} in={} :: {}", c.name, c.input.to_json().chars().take(200).collect::<String>(), why);
            }
        }
    }
    let total: usize = per_op.values().map(|v| v.0).sum();
    let diffs: usize = per_op.values().map(|v| v.1).sum();
    for (name, (n, d)) in &per_op {
        println!("DIFFTEST native {:<16} cases {:>6} differences {}", name, n, d);
    }
    println!("DIFFTEST native TOTAL cases {} differences {}", total, diffs);
    assert!(total >= 15000, "corpus too small: {}", total);
    for name in ["place", "layout_all", "validate_event", "spikes_from", "limit", "present", "sha256"] {
        assert!(per_op.get(name).map_or(0, |v| v.0) >= 100, "too few {} cases", name);
    }
    assert_eq!(diffs, 0, "native answers differ from the references");
}

#[test]
fn the_comparer_sees_a_difference() {
    // red proof for the test itself: a changed reference answer must be reported as a difference
    let text = "{\"op\":2,\"name\":\"place\",\"in\":{\"sort\":\"a\",\"sector\":0,\"index\":0,\"count\":5},\"expect\":[-0.489193,0.180105,0.902868]}\n";
    let cases = load_corpus(text);
    assert!(run_case(&cases[0]).is_err(), "a wrong expectation (6 digits instead of the exact value) must not pass the strict comparison");
    let text2 = "{\"op\":10,\"name\":\"halo\",\"in\":{\"ageMin\":20},\"expect\":0.5}\n";
    assert!(run_case(&load_corpus(text2)[0]).is_err());
    let text3 = "{\"op\":10,\"name\":\"halo\",\"in\":{\"ageMin\":20},\"expect\":0}\n";
    assert!(run_case(&load_corpus(text3)[0]).is_ok());
}
