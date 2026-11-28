// SPDX-License-Identifier: AGPL-3.0-or-later
//! gehirn-core: the Rust core of the gehirn control room (brain layout, firing logic, event validation).
//!
//! WHAT: four pure modules and a thin byte interface. `layout` (contract brain-layout.v1), `firing` (plan section 3.2), `events` (schema
//!       gehirn-event.v1) and the helpers `sha256` and `json`; `api::call` is the single entry point; `ffi` exports it to WebAssembly.
//! WHY SO: project rule (cores in Rust, Python and JavaScript only as glue). Every function has a reference in the house (tools/brain_layout_ref.py,
//!       gehirn/events.py, static/firing.js) and a differential test against it; see core/README.md.
//! PITFALLS: no dependencies on purpose (nothing to vendor, nothing to audit but this directory). The crate root denies unsafe code; only
//!       `ffi` may contain it (it has none, see there), every logic module forbids it.
#![deny(unsafe_code)]

pub mod api;
pub mod events;
pub mod firing;
pub mod json;
pub mod layout;
pub mod sha256;

pub mod ffi;
