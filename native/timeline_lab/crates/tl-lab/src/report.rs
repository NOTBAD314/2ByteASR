//! What one or more campaigns did, as Markdown.

use crate::campaign::{load_batches, Batch, Plan};
use crate::project_gen::{Scale, Scenario};
use crate::stats::{OpCount, Stats};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write;
use std::path::Path;

#[derive(Default)]
struct Sum {
    batches: u64,
    sequences: u64,
    failed: u64,
    seconds: f64,
    stats: Stats,
}

impl Sum {
    fn add(&mut self, b: &Batch) {
        self.batches += 1;
        self.sequences += b.sequences.len() as u64;
        self.failed += b.sequences.iter().filter(|s| s.failure.is_some()).count() as u64;
        self.seconds += b.seconds;
        self.stats.add(&b.stats);
    }

    fn row(&self) -> String {
        format!("{} | {} | {} | {} | {:.0} | {}", self.batches, self.sequences, thousands(self.stats.changes()), thousands(self.answers()), self.stats.changes() as f64 / self.seconds.max(0.001), self.failed)
    }

    /// Refused, repeated, stale, silent, reopened: checked, but no change.
    fn answers(&self) -> u64 {
        self.stats.ops.values().map(|c| c.unchanged).sum()
    }
}

pub fn thousands(n: u64) -> String {
    let s = n.to_string();
    let mut out = String::new();
    for (i, c) in s.chars().enumerate() {
        if i > 0 && (s.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    out
}

const HEAD: &str = "batches | sequences | effective changes | answers without change | changes/s per worker | failed sequences |\n|---|--:|--:|--:|--:|--:|--:|";

pub fn report(dirs: &[String]) -> Result<String, String> {
    let mut t = String::new();
    let (mut all, mut scales, mut scenarios): (Sum, BTreeMap<usize, Sum>, BTreeMap<Scenario, Sum>) = Default::default();
    let mut failures: BTreeMap<String, Vec<(String, u64, u64)>> = BTreeMap::new();
    let mut seeds = BTreeSet::new();
    let _ = writeln!(t, "## Campaigns\n\n| campaign | seed | {HEAD}");
    for d in dirs {
        let text = std::fs::read(Path::new(d).join("plan.json")).map_err(|e| format!("{d}: {e}"))?;
        let plan: Plan = serde_json::from_slice(&text).map_err(|e| e.to_string())?;
        let mut sum = Sum::default();
        let name = Path::new(d).file_name().unwrap_or_default().to_string_lossy().into_owned();
        for b in load_batches(Path::new(d))? {
            sum.add(&b);
            all.add(&b);
            scales.entry(Scale::ALL.iter().position(|s| *s == b.scale).unwrap()).or_default().add(&b);
            scenarios.entry(b.scenario).or_default().add(&b);
            for s in &b.sequences {
                if !seeds.insert((s.seed, b.scale.name(), b.scenario.name(), b.length)) {
                    return Err(format!("{d}: a sequence is counted twice"));
                }
                if let Some(f) = &s.failure {
                    failures.entry(f.signature.clone()).or_default().push((name.clone(), b.batch, s.seed));
                }
            }
        }
        let _ = writeln!(t, "| {name} | {} | {} |", plan.seed, sum.row());
    }
    let _ = writeln!(t, "| **all** | | {} |", all.row());
    let _ = writeln!(t, "\n## By size of project\n\n| size | {HEAD}");
    for (k, s) in &scales {
        let _ = writeln!(t, "| {} | {} |", Scale::ALL[*k].name(), s.row());
    }
    let _ = writeln!(t, "\n## By scenario\n\n| scenario | {HEAD}");
    for (k, s) in &scenarios {
        let _ = writeln!(t, "| {} | {} |", k.name(), s.row());
    }

    let _ = writeln!(t, "\n## Every operation\n\n| operation | changed the project | answered without change | not sent | failed | refusals by reason |\n|---|--:|--:|--:|--:|---|");
    let mut rows: Vec<(&String, &OpCount)> = all.stats.ops.iter().collect();
    rows.sort_by_key(|(n, c)| (std::cmp::Reverse(c.changed), (*n).clone()));
    for (n, c) in rows {
        let why: Vec<String> = all.stats.refusals.iter().filter_map(|(k, v)| k.strip_prefix(&format!("{n}:")).map(|r| format!("{r} {}", thousands(*v)))).collect();
        let _ = writeln!(t, "| {n} | {} | {} | {} | {} | {} |", thousands(c.changed), thousands(c.unchanged), thousands(c.skipped), c.failed, why.join(", "));
    }

    let names: Vec<&String> = all.stats.ops.iter().filter(|(_, c)| c.changed + c.unchanged > 0).map(|(n, _)| n).collect();
    let met = all.stats.pairs.keys().filter(|k| !k.starts_with("open>")).count();
    let missing: Vec<String> = names.iter().flat_map(|a| names.iter().map(move |b| format!("{a}>{b}"))).filter(|p| !all.stats.pairs.contains_key(p)).collect();
    let _ = writeln!(t, "\n## Combinations\n\n{met} of {} ordered pairs of operations met directly one after the other.", names.len() * names.len());
    if !missing.is_empty() {
        let _ = writeln!(t, "Never met: {}{}", missing.iter().take(60).map(|m| format!("`{m}`")).collect::<Vec<_>>().join(", "), if missing.len() > 60 { " …" } else { "" });
    }
    let mut often: Vec<(&String, &u64)> = all.stats.pairs.iter().filter(|(k, _)| !k.starts_with("open>")).collect();
    often.sort_by_key(|(_, n)| **n);
    let middle = often.get(often.len() / 2).map_or(0, |x| *x.1);
    let _ = writeln!(t, "The median pair met {} times.", thousands(middle));

    let _ = writeln!(t, "\n## What the generator did not ask, and what was tolerated\n\n| reason | times |\n|---|--:|");
    let mut steered: Vec<_> = all.stats.steered.iter().collect();
    steered.sort_by_key(|(_, n)| std::cmp::Reverse(**n));
    for (why, n) in steered {
        let _ = writeln!(t, "| {why} | {} |", thousands(*n));
    }

    let _ = writeln!(t, "\n## Failures\n");
    if failures.is_empty() {
        let _ = writeln!(t, "None.");
    } else {
        let _ = writeln!(t, "| signature | sequences | first seen |\n|---|--:|---|");
        for (s, at) in &failures {
            let _ = writeln!(t, "| `{s}` | {} | {} batch {}, seed {:016x} |", at.len(), at[0].0, at[0].1, at[0].2);
        }
    }
    Ok(t)
}
