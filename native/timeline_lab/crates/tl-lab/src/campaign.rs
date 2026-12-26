//! Hours of work in batches that can be stopped and taken up again.
//!
//! A batch is fully determined by the campaign seed and its number. Its
//! result is one file, written under a temporary name and renamed, so a batch
//! is either done or not there. Resuming means: do the numbers that have no
//! file yet.

use crate::case::*;
use crate::command_gen::{self, Generator};
use crate::project_gen::{project, Scale, Scenario};
use crate::rng::{mix, Rng};
use crate::runner::{replay, Progress, Session};
use crate::shrink::Shrinker;
use crate::stats::Stats;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::SeqCst};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tl_contract::{Project, TimelineCore};

pub struct Sequence {
    pub seed: u64,
    pub scale: Scale,
    pub scenario: Scenario,
    pub project: Project,
    pub steps: Vec<Step>,
    pub failure: Option<Failure>,
    pub stats: Stats,
}

/// One project and `length` accepted changes, all derived from `seed`.
pub fn sequence(core: &mut dyn TimelineCore, seed: u64, scale: Scale, scenario: Scenario, length: u64) -> Sequence {
    sequence_with(core, seed, scale, scenario, length, false)
}

/// `without_model`: only the rules that need no model are applied.
pub fn sequence_with(core: &mut dyn TimelineCore, seed: u64, scale: Scale, scenario: Scenario, length: u64, without_model: bool) -> Sequence {
    let mut rng = Rng::new(seed);
    let capabilities = core.capabilities();
    let start = project(&mut rng, scale, scenario, capabilities.known_differences.contains(command_gen::MAIN_GROWS));
    let mut out = Sequence { seed, scale, scenario, project: start.clone(), steps: vec![], failure: None, stats: Stats { sequences: 1, ..Default::default() } };
    let mut s = match Session::open(core, &start) {
        Ok(s) => s,
        Err(f) => {
            out.failure = Some(*f);
            return out;
        }
    };
    s.without_model = without_model;
    let mut generator = Generator::new(rng, scenario, &capabilities, &start);
    let mut stats = Stats::default();
    let mut n = 0;
    while s.stats.changes() < length && n < length * 4 {
        n += 1;
        let Some(step) = generator.step(&s.model, n, &mut stats) else { break };
        let result = s.run(&step);
        out.steps.push(step);
        match result {
            Ok(Progress::Changed) => {}
            Ok(_) => generator.was_refused(n),
            Err(f) => {
                out.failure = Some(*f);
                break;
            }
        }
    }
    if out.failure.is_none() && out.steps.iter().any(|s| s.act == Act::Copy) {
        let step = Step { step: n + 1, act: Act::CheckCopy };
        if let Err(f) = s.run(&step) {
            out.failure = Some(*f);
        }
        out.steps.push(step);
    }
    for k in 2..5 {
        let Some(command) = generator.idle(&s.model).filter(|_| out.failure.is_none()) else { break };
        let step = Step { step: n + k, act: Act::SendIdle { command } };
        if let Err(f) = s.run(&step) {
            out.failure = Some(*f);
        }
        out.steps.push(step);
    }
    out.stats.add(&s.stats);
    out.stats.add(&stats);
    out
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Plan {
    pub core: String,
    pub seed: u64,
    pub scales: Vec<Scale>,
    pub scenarios: Vec<Scenario>,
    /// Accepted changes per sequence; 0 = by scale.
    pub length: u64,
    pub sequences_per_batch: u64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SequenceRecord {
    pub seed: u64,
    pub steps: usize,
    pub changes: u64,
    /// Of the starting project and the steps, to prove a rebuilt run is the same run.
    pub fingerprint: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub failure: Option<Failure>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Batch {
    pub batch: u64,
    pub scale: Scale,
    pub scenario: Scenario,
    pub length: u64,
    pub seconds: f64,
    pub sequences: Vec<SequenceRecord>,
    pub stats: Stats,
}

/// Shorter where every change costs more: a core that carries its history in
/// the project slows down with each step.
pub fn default_length(scale: Scale) -> u64 {
    match scale {
        Scale::Tiny => 60,
        Scale::Small => 150,
        Scale::Dense => 120,
        Scale::Medium => 80,
        Scale::Large => 25,
        Scale::Huge => 10,
    }
}

/// FNV-1a over the JSON text; only for telling two runs apart.
pub fn fingerprint(project: &Project, steps: &[Step]) -> String {
    let text = serde_json::to_vec(&(project, steps)).unwrap();
    let h = text.iter().fold(0xcbf2_9ce4_8422_2325u64, |h, b| (h ^ *b as u64).wrapping_mul(0x0000_0100_0000_01b3));
    format!("{h:016x}")
}

pub fn batch_shape(plan: &Plan, batch: u64) -> (Scale, Scenario, u64) {
    let scale = plan.scales[(batch % plan.scales.len() as u64) as usize];
    let scenario = plan.scenarios[((batch / plan.scales.len() as u64) % plan.scenarios.len() as u64) as usize];
    (scale, scenario, if plan.length > 0 { plan.length } else { default_length(scale) })
}

pub fn sequence_seed(plan: &Plan, batch: u64, k: u64) -> u64 {
    mix(mix(plan.seed ^ batch.rotate_left(20)) ^ k)
}

pub struct Limits {
    pub changes: u64,
    pub batches: u64,
    pub time: Duration,
    pub shrink: Duration,
    pub workers: usize,
}

pub type CoreMaker<'a> = &'a (dyn Fn() -> Result<Box<dyn TimelineCore>, String> + Sync);

pub fn write_file(path: &Path, text: &[u8]) -> std::io::Result<()> {
    let temporary = path.with_extension("tmp");
    let mut f = fs::File::create(&temporary)?;
    f.write_all(text)?;
    f.sync_all()?;
    fs::rename(temporary, path)
}

#[derive(Default, Clone, Serialize, Deserialize)]
pub struct Summary {
    pub changes: u64,
    pub batches: u64,
    pub sequences: u64,
    pub failed_sequences: u64,
    pub signatures: BTreeMap<String, u64>,
}

pub fn run(out: &Path, plan: &Plan, limits: &Limits, make: CoreMaker) -> Result<Summary, String> {
    let io = |e: std::io::Error| format!("{}: {e}", out.display());
    let (batches, failures) = (out.join("batches"), out.join("failures"));
    fs::create_dir_all(&batches).map_err(io)?;
    fs::create_dir_all(&failures).map_err(io)?;
    let plan_file = out.join("plan.json");
    if plan_file.exists() {
        let old: Plan = serde_json::from_slice(&fs::read(&plan_file).map_err(io)?).map_err(|e| e.to_string())?;
        if old != *plan {
            return Err(format!("{} holds another campaign: {old:?}", out.display()));
        }
    } else {
        write_file(&plan_file, &serde_json::to_vec_pretty(plan).unwrap()).map_err(io)?;
    }
    let mut total = Summary::default();
    let mut found: HashMap<String, u64> = HashMap::new();
    let mut done = std::collections::HashSet::new();
    for b in load_batches(out)? {
        done.insert(b.batch);
        add(&mut total, &b);
        for f in b.sequences.iter().filter_map(|s| s.failure.as_ref()) {
            *found.entry(f.signature.clone()).or_default() += 1;
        }
    }
    let first = total.clone();
    if first.batches > 0 {
        eprintln!("resuming: {} batches, {} changes already done", first.batches, first.changes);
    }
    let (next, changes, count, stop) = (AtomicU64::new(0), AtomicU64::new(total.changes), AtomicU64::new(total.batches), AtomicBool::new(false));
    let (total, found) = (Mutex::new(total), Mutex::new(found));
    let begun = Instant::now();
    let problem: Mutex<Option<String>> = Mutex::new(None);
    std::thread::scope(|scope| {
        for _ in 0..limits.workers {
            scope.spawn(|| {
                let mut core = match make() {
                    Ok(c) => c,
                    Err(e) => {
                        *problem.lock().unwrap() = Some(e);
                        return stop.store(true, SeqCst);
                    }
                };
                loop {
                    let over = changes.load(SeqCst) >= limits.changes || count.load(SeqCst) >= limits.batches || begun.elapsed() > limits.time;
                    if over || stop.load(SeqCst) {
                        return;
                    }
                    let b = next.fetch_add(1, SeqCst);
                    if done.contains(&b) {
                        continue;
                    }
                    let batch = run_batch(&mut *core, plan, b, &failures, &found, limits.shrink);
                    let text = serde_json::to_vec(&batch).unwrap();
                    if let Err(e) = write_file(&batches.join(format!("{b:06}.json")), &text) {
                        *problem.lock().unwrap() = Some(e.to_string());
                        return stop.store(true, SeqCst);
                    }
                    changes.fetch_add(batch.stats.changes(), SeqCst);
                    count.fetch_add(1, SeqCst);
                    let mut t = total.lock().unwrap();
                    add(&mut t, &batch);
                    if t.batches % 20 == 0 || begun.elapsed() < Duration::from_secs(5) {
                        let speed = (t.changes - first.changes) as f64 / begun.elapsed().as_secs_f64();
                        eprintln!("{:>6.0} s  {} batches  {} changes  {:.0}/s  {} failed sequences, {} kinds", begun.elapsed().as_secs_f64(), t.batches, t.changes, speed, t.failed_sequences, t.signatures.len());
                    }
                }
            });
        }
    });
    if let Some(e) = problem.into_inner().unwrap() {
        return Err(e);
    }
    let total = total.into_inner().unwrap();
    write_file(&out.join("summary.json"), &serde_json::to_vec_pretty(&total).unwrap()).map_err(io)?;
    Ok(total)
}

fn add(t: &mut Summary, b: &Batch) {
    t.batches += 1;
    t.changes += b.stats.changes();
    t.sequences += b.sequences.len() as u64;
    for f in b.sequences.iter().filter_map(|s| s.failure.as_ref()) {
        t.failed_sequences += 1;
        *t.signatures.entry(f.signature.clone()).or_default() += 1;
    }
}

pub fn load_batches(out: &Path) -> Result<Vec<Batch>, String> {
    let mut paths: Vec<PathBuf> = match fs::read_dir(out.join("batches")) {
        Ok(d) => d.flatten().map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "json")).collect(),
        Err(_) => return Ok(vec![]),
    };
    paths.sort();
    paths.iter().map(|p| serde_json::from_slice(&fs::read(p).map_err(|e| e.to_string())?).map_err(|e| format!("{}: {e}", p.display()))).collect()
}

fn run_batch(core: &mut dyn TimelineCore, plan: &Plan, b: u64, failures: &Path, found: &Mutex<HashMap<String, u64>>, shrink: Duration) -> Batch {
    let (scale, scenario, length) = batch_shape(plan, b);
    let begun = Instant::now();
    let mut out = Batch { batch: b, scale, scenario, length, seconds: 0.0, sequences: vec![], stats: Stats::default() };
    for k in 0..plan.sequences_per_batch {
        let seed = sequence_seed(plan, b, k);
        let s = sequence(core, seed, scale, scenario, length);
        out.stats.add(&s.stats);
        if let Some(f) = &s.failure {
            let nth = {
                let mut found = found.lock().unwrap();
                let n = found.entry(f.signature.clone()).or_default();
                *n += 1;
                *n
            };
            if nth <= 3 {
                save_failure(core, plan, &s, f, failures, if nth == 1 { shrink } else { Duration::ZERO });
            }
        }
        out.sequences.push(SequenceRecord {
            seed, steps: s.steps.len(), changes: s.stats.changes(), fingerprint: fingerprint(&s.project, &s.steps), failure: s.failure,
        });
    }
    out.seconds = begun.elapsed().as_secs_f64();
    out
}

pub fn file_name(signature: &str) -> String {
    signature.chars().map(|c| if c.is_ascii_alphanumeric() || c == '_' { c } else { '-' }).collect::<String>().split('-').filter(|p| !p.is_empty()).collect::<Vec<_>>().join("-").chars().take(90).collect()
}

fn save_failure(core: &mut dyn TimelineCore, plan: &Plan, s: &Sequence, f: &Failure, dir: &Path, shrink: Duration) {
    let name = format!("{}-{:016x}", file_name(&f.signature), s.seed);
    let case = Case {
        format: FORMAT.into(), core: plan.core.clone(), seed: s.seed, scale: s.scale, scenario: s.scenario, failure: Some(f.clone()),
        shortened_from: None, note: None, project: s.project.clone(), steps: s.steps.clone(),
    };
    let whole = format!("{name}.json");
    let _ = write_file(&dir.join(&whole), &serde_json::to_vec(&case).unwrap());
    eprintln!("found {} (seed {:016x}, step {} of {})\n  expected {:.300}\n  actual   {:.300}", f.signature, s.seed, f.position + 1, s.steps.len(), f.expected, f.actual);
    if shrink.is_zero() {
        return;
    }
    let small = shorten(core, &case, &whole, shrink);
    let _ = write_file(&dir.join(format!("{name}.min.json")), &serde_json::to_vec_pretty(&small).unwrap());
    eprintln!("  shortened to {} steps, {} objects: {}", small.steps.len(), small.project.object_count(), small.failure.as_ref().map(|f| f.field.as_str()).unwrap_or(""));
}

pub fn shorten(core: &mut dyn TimelineCore, case: &Case, from: &str, limit: Duration) -> Case {
    let f = case.failure.as_ref().expect("only a failing case can be shortened");
    // A failure that does not come back in a replay is reported as such.
    let again = replay(core, &case.project, &case.steps).failure;
    if again.as_ref().map(|x| &x.signature) != Some(&f.signature) {
        return Case { shortened_from: Some(from.into()), note: Some(format!("not repeatable: the replay gave {again:?}")), ..case.clone() };
    }
    let mut s = Shrinker::new(core, &f.signature, limit);
    let (project, steps, failure) = s.shrink(&case.project, &case.steps, f);
    let note = format!("{} replays", s.runs);
    Case { project, steps, failure: Some(failure), shortened_from: Some(from.into()), note: Some(note), ..case.clone() }
}
