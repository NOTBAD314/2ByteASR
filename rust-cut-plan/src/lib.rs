//! The cut plan, version 1: what the highlight engine hands over and how a project may take it.
//!
//! Checked against the shared vectors, including immovable locks. Nothing here keeps state,
//! reads a clock or touches a file, and bad input is an `Error`, never a panic.
#![forbid(unsafe_code)]
#![deny(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::panic,
    clippy::indexing_slicing
)]

mod clips;
mod decisions;
mod json;
mod plan;
mod shorts;

pub use clips::{
    Applied, Clip, Conflict, Options, Receipt, SHORTEST_MS, Why, apply, clips_hash, conflicts,
    reviewed_preview, rows_hash, undo,
};
pub use decisions::{
    Again, Decision, Decisions, Doubt, Pin, Span, Take, Verdict, carry_over, cuts,
};
pub use plan::{Action, Caption, Plan, Segment, check, lines_hash, lines_now, plan_id, segment_id};
pub use shorts::{Short, shorts};

pub const SCHEMA: &str = "twobyte.cutplan";
pub const DECISIONS: &str = "twobyte.cutdecisions";
pub const VERSION: i64 = 1;
/// The largest whole number every JSON reader agrees on. It also keeps all sums here far from overflow.
pub const LATEST_MS: i64 = (1 << 53) - 1;

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    /// The input is not what the contract says. `class` is `Invalid.code` in Python.
    Invalid { class: &'static str, why: String },
    /// These are not the clips the caller looked at, or somebody edited them since.
    TimelineChanged,
    /// Clips lie over each other: more than one lane was passed, and a ripple has no meaning there.
    TimelineOverlaps,
}

impl Error {
    pub(crate) fn new(class: &'static str, why: impl Into<String>) -> Self {
        Self::Invalid {
            class,
            why: why.into(),
        }
    }

    pub fn class(&self) -> &'static str {
        match self {
            Self::Invalid { class, .. } => class,
            Self::TimelineChanged => "timeline_changed",
            Self::TimelineOverlaps => "timeline_overlaps",
        }
    }
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Invalid { why, .. } => f.write_str(why),
            other => f.write_str(other.class()),
        }
    }
}

impl std::error::Error for Error {}

pub(crate) fn need(condition: bool, class: &'static str, why: impl Into<String>) -> Result<()> {
    if condition {
        Ok(())
    } else {
        Err(Error::new(class, why))
    }
}
