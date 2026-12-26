//! Subtitle search for 2ByteASR: layered Chinese matching, time and event queries, and safe replacement plans.
//!
//! The index is a cache of what the host said its projects hold. It never becomes the record of a project,
//! and nothing here writes one.

pub mod engine;
mod exec;
mod find;
pub mod fold;
pub mod index;
pub mod nl;
pub mod number;
mod pattern;
pub mod pinyin;
mod postings;
pub mod query;
pub mod replace;
pub mod service;
pub mod store;
pub mod terms;

pub use engine::{Engine, Update};
pub use exec::{run, run_scan};
pub use index::{Applied, Change, Index, Layer, ProjectInfo, Row, SoundEvent, Speaker, Stats, Storage, protect, text_key};
pub use query::{Answer, CONTRACT, Level, Node, Query};
pub use terms::{Glossary, GlossaryRows};
