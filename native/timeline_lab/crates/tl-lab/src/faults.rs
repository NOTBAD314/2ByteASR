//! Fault injection on project files made by real editing histories.

use crate::campaign::sequence;
use crate::project_gen::{Scale, Scenario};
use crate::rng::{mix, Rng};
use crate::runner::Session;
use std::fmt::Write;
use tl_contract::Project;
use tl_standin::Echo;
use tl_store::faults::{Action, Bench, Report};
use tl_store::standin::{check, Defect, Standin, DEFECT, DEFECTS};
use tl_store::ProjectStore;

/// The project after each change of a generated sequence.
fn history(seed: u64, scale: Scale, scenario: Scenario, length: u64) -> Vec<Project> {
    let mut echo = Echo::new(None);
    let made = sequence(&mut echo, seed, scale, scenario, length);
    let mut again = Echo::new(None);
    let mut s = Session::open(&mut again, &made.project).ok().unwrap();
    let mut states = vec![s.model.view()];
    for step in &made.steps {
        let _ = s.run(step);
        let now = s.model.view();
        if states.last() != Some(&now) {
            states.push(now);
        }
    }
    states
}

fn newer(file: &mut Vec<u8>) {
    file[8..12].copy_from_slice(&99u32.to_le_bytes());
    let sum = check(&file[..28]);
    file[28..32].copy_from_slice(&sum.to_le_bytes());
}

pub fn examine<S: ProjectStore + 'static>(seed: u64, histories: u64, thorough: bool) -> Report {
    let mut total = Report::default();
    for k in 0..histories {
        let mut rng = Rng::new(mix(seed ^ mix(k)));
        let scenario = Scenario::ALL[k as usize % Scenario::ALL.len()];
        let states = history(mix(seed.wrapping_add(k)), if k % 3 == 2 { Scale::Small } else { Scale::Tiny }, scenario, 9);
        let commits = states.len() - 1;
        let mut script = vec![];
        for c in 0..commits {
            script.push(Action::Commit);
            if c == commits / 2 { script.push(Action::Checkpoint) }
            if c == commits / 3 || c + 2 == commits { script.push(Action::Reopen) }
        }
        let attachments = vec![("font.bin".to_string(), (0..700u32).map(|i| (i * 7) as u8).collect()), ("paint.json".to_string(), b"{}".to_vec())];
        let mut chance = |n: usize| rng.below(n);
        let mut bench = Bench { states: &states, script: &script, attachments: &attachments, chance: &mut chance, report: Report::default() };
        bench.power_cuts::<S>(1, if thorough { 12 } else { 4 });
        bench.failing_disk::<S>(1);
        bench.damage::<S>(if thorough { 60 } else { 15 });
        bench.others_at_work::<S>(&newer);
        bench.races::<S>();
        total.add(bench.report);
    }
    total
}

pub fn table<S: ProjectStore>(r: &Report) -> String {
    let mut t = format!("Store under test: {}\n\n| fault | experiments | endings | rules broken |\n|---|---:|---|---:|\n", S::NAME);
    for (fault, n) in &r.tried {
        let endings: Vec<String> = r.outcomes.iter().filter_map(|(k, v)| k.strip_prefix(&format!("{fault}: ")).map(|k| format!("{k} {v}"))).collect();
        let _ = writeln!(t, "| {fault} | {n} | {} | {} |", endings.join("; "), r.violations.iter().filter(|v| v.fault == *fault).count());
    }
    let _ = writeln!(t, "\n{} experiments, {} rules broken", r.tried.values().sum::<u64>(), r.violations.len());
    for v in r.violations.iter().take(20) {
        let _ = writeln!(t, "- {}: {}", v.fault, v.detail);
    }
    t
}

/// The same faults against stores with one known defect each.
pub fn broken_stores(seed: u64, histories: u64) -> (String, bool) {
    let mut t = String::from("| defect of the store | broken rules found | first |\n|---|---:|---|\n");
    let mut found = 0;
    for d in DEFECTS {
        DEFECT.set(*d);
        let r = examine::<Standin>(seed, histories, false);
        DEFECT.set(Defect::None);
        found += !r.violations.is_empty() as usize;
        let first = r.violations.first().map(|v| format!("{}: {}", v.fault, v.detail)).unwrap_or("**not noticed**".into());
        let _ = writeln!(t, "| {d:?} | {} | {first} |", r.violations.len());
    }
    let _ = writeln!(t, "\n{found} of {} noticed", DEFECTS.len());
    (t, found == DEFECTS.len())
}
