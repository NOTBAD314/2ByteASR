//! What was really exercised.

use crate::case::Failure;
use crate::runner::Progress;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use tl_contract::RejectCode;

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct OpCount {
    /// The project changed, and both sides agree on the result.
    pub changed: u64,
    /// Refused, repeated or silent, as the contract says.
    pub unchanged: u64,
    /// Not sent: the contract gives no answer or the object does not exist.
    pub skipped: u64,
    pub failed: u64,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Stats {
    pub ops: BTreeMap<String, OpCount>,
    /// `a>b`: b was sent directly after a.
    pub pairs: BTreeMap<String, u64>,
    /// `op:reason`
    pub refusals: BTreeMap<String, u64>,
    /// Inputs the generator turned down, and why.
    pub steered: BTreeMap<String, u64>,
    pub sequences: u64,
}

impl Stats {
    pub fn count(&mut self, op: &str, result: &Result<Progress, Box<Failure>>) {
        let c = self.ops.entry(op.to_string()).or_default();
        match result {
            Ok(Progress::Changed) => c.changed += 1,
            Ok(Progress::Unchanged) => c.unchanged += 1,
            Ok(Progress::Skipped) => c.skipped += 1,
            Err(_) => c.failed += 1,
        }
    }

    pub fn pair(&mut self, a: &str, b: &str) {
        *self.pairs.entry(format!("{a}>{b}")).or_default() += 1;
    }

    pub fn refused(&mut self, op: &str, why: RejectCode) {
        *self.refusals.entry(format!("{op}:{why:?}")).or_default() += 1;
    }

    pub fn steer(&mut self, why: &str) {
        *self.steered.entry(why.to_string()).or_default() += 1;
    }

    /// State changes that count: accepted, and the project is not what it was.
    pub fn changes(&self) -> u64 {
        self.ops.values().map(|c| c.changed).sum()
    }

    pub fn add(&mut self, other: &Stats) {
        for (k, v) in &other.ops {
            let c = self.ops.entry(k.clone()).or_default();
            c.changed += v.changed;
            c.unchanged += v.unchanged;
            c.skipped += v.skipped;
            c.failed += v.failed;
        }
        for (mine, theirs) in [(&mut self.pairs, &other.pairs), (&mut self.refusals, &other.refusals), (&mut self.steered, &other.steered)] {
            for (k, v) in theirs {
                *mine.entry(k.clone()).or_default() += v;
            }
        }
        self.sequences += other.sequences;
    }
}
