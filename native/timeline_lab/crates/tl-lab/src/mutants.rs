//! Does the lab notice a defect when there is one?

use crate::campaign::{sequence_with, Sequence};
use crate::project_gen::{Scale, Scenario};
use crate::rng::mix;
use std::fmt::Write;
use tl_standin::{Echo, Mutant, MUTANTS};

pub struct Row {
    pub mutant: &'static Mutant,
    pub changes: u64,
    pub sequences: u64,
    /// The signature of the first failure.
    pub found: Option<String>,
    /// The same with the model left out: only rules that need none.
    pub by_rules: Option<String>,
}

/// The same inputs a campaign would use, until the first failure.
pub fn hunt(seed: u64, budget: u64) -> Vec<Row> {
    MUTANTS.iter().map(|m| {
        let mut row = Row { mutant: m, changes: 0, sequences: 0, found: None, by_rules: None };
        let mut core = Echo::new(Some(m));
        for k in 0.. {
            let s = shape(&mut core, seed, k, true);
            row.changes += s.stats.changes();
            row.by_rules = s.failure.map(|f| f.signature);
            if row.by_rules.is_some() || row.changes > budget / 3 { break }
        }
        row.changes = 0;
        while row.found.is_none() && row.changes < budget {
            let k = row.sequences;
            let s = shape(&mut core, seed, k, false);
            row.sequences += 1;
            row.changes += s.stats.changes();
            row.found = s.failure.map(|f| f.signature);
        }
        row
    }).collect()
}

fn shape(core: &mut Echo, seed: u64, k: u64, without_model: bool) -> Sequence {
    let scale = [Scale::Tiny, Scale::Small][k as usize % 2];
    let scenario = Scenario::ALL[k as usize % Scenario::ALL.len()];
    sequence_with(core, mix(seed ^ mix(k)), scale, scenario, 100, without_model)
}

pub fn table(rows: &[Row]) -> String {
    let mut t = String::from("| injected defect | rule it breaks | noticed after | as | without the model |\n|---|---|---|---|---|\n");
    for r in rows {
        let after = match &r.found {
            Some(_) => format!("{} changes, sequence {}", r.changes, r.sequences),
            None => format!("**never** ({} changes)", r.changes),
        };
        let _ = writeln!(t, "| `{}` | {} | {after} | `{}` | {} |", r.mutant.name, r.mutant.breaks, r.found.as_deref().unwrap_or("-"), r.by_rules.as_ref().map_or("-".into(), |s| format!("`{s}`")));
    }
    let _ = writeln!(t, "\n{} of {} noticed, {} of them also by the rules that need no model", rows.iter().filter(|r| r.found.is_some()).count(), rows.len(), rows.iter().filter(|r| r.by_rules.is_some()).count());
    t
}
