//! Deterministic, bounded Studio histories. The case seed is sufficient to replay a failure.
#![forbid(unsafe_code)]
mod audit;
mod cuts;
mod disk;
mod scene;

use anyhow::{Context, Result, bail, ensure};
use disk::Bridge;
use serde_json::json;
use std::{
    collections::BTreeMap,
    panic::{AssertUnwindSafe, catch_unwind},
    time::Instant,
};

const MAX_CASE: usize = 12;
const STRIDE: u64 = 0x9e37_79b9_7f4a_7c15;

fn mix(mut n: u64) -> u64 {
    n = (n ^ (n >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    n = (n ^ (n >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    n ^ (n >> 31)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Op {
    Split,
    Ripple,
    Merge,
    Divide,
    Text,
    Translate,
    Lock,
    Visibility,
    Highlight,
    Whole,
    Speed,
    Undo,
    Redo,
    Jump,
    Save,
    Open,
    Truncate,
    Flip,
    MissingSeal,
    Speaker,
    Stale,
}

#[derive(Clone, Copy, Debug)]
struct Turn {
    op: Op,
    rank: usize,
    bits: u64,
}

impl Turn {
    fn new(seed: u64, rank: usize) -> Self {
        use Op::*;
        let dice = mix(seed.wrapping_add((1 + rank as u64).wrapping_mul(STRIDE)));
        let op = match dice % 1024 {
            0..=86 => Split,
            87..=210 => Ripple,
            211..=261 => Merge,
            262..=325 => Divide,
            326..=434 => Text,
            435..=509 => Translate,
            510..=586 => Lock,
            587..=633 => Visibility,
            634..=689 => Highlight,
            690..=727 => Whole,
            728..=772 => Speed,
            773..=838 => Undo,
            839..=898 => Redo,
            899..=968 => Jump,
            969..=979 => Save,
            980..=990 => Open,
            991..=998 => Truncate,
            999..=1006 => Flip,
            1007..=1010 => MissingSeal,
            // A complete speaker-role scenario runs several Qt commands and
            // compares two films. Give it its own lower sampling rate.
            1011..=1012 if (dice >> 10).is_multiple_of(8) => Speaker,
            1011..=1012 => Visibility,
            _ => Stale,
        };
        Self {
            op,
            rank,
            bits: mix(dice),
        }
    }
    fn pick(self, n: usize) -> usize {
        (self.bits % n.max(1) as u64) as usize
    }
}

#[derive(Default)]
struct Counts {
    tried: BTreeMap<String, u64>,
    done: BTreeMap<String, u64>,
    checkouts: usize,
    faults: BTreeMap<String, u64>,
    bridge_ms: BTreeMap<String, u128>,
    cases: usize,
}

impl Counts {
    fn turn(&mut self, op: Op, accepted: bool) {
        let name = format!("{op:?}");
        *self.tried.entry(name.clone()).or_default() += 1;
        if accepted {
            *self.done.entry(name).or_default() += 1;
        }
    }
}

// Search by cardinality, not greedy deletion. Equal-length witnesses use original order.
// For n <= 12 this proves shortest *within the failing history*, at most 4095 replays.
fn minimize(case: &[Turn], mut same: impl FnMut(&[Turn]) -> bool) -> Vec<Turn> {
    for n in 0..case.len() {
        for mask in 0..1_u32 << case.len() {
            if mask.count_ones() as usize != n {
                continue;
            }
            let trial: Vec<_> = case
                .iter()
                .enumerate()
                .filter(|(i, _)| mask & (1 << i) != 0)
                .map(|(_, t)| *t)
                .collect();
            if same(&trial) {
                return trial;
            }
        }
    }
    case.to_vec()
}

thread_local! {
    static PANIC_SITE: std::cell::Cell<Option<String>> =
        const { std::cell::Cell::new(None) };
}

static BACKGROUND_PANIC: std::sync::Mutex<Option<String>> = std::sync::Mutex::new(None);

fn caught<T>(run: impl FnOnce() -> Result<T>) -> Result<T> {
    PANIC_SITE.set(None);
    catch_unwind(AssertUnwindSafe(run)).unwrap_or_else(|e| {
        let message = e
            .downcast_ref::<String>()
            .map(String::as_str)
            .or_else(|| e.downcast_ref::<&str>().copied())
            .unwrap_or("unknown payload");
        Err(anyhow::anyhow!("panic {:?}: {message}", PANIC_SITE.take()))
    })
}

fn play(seed: u64, turns: &[Turn], bridge: &mut Bridge, count: &mut Counts) -> Result<()> {
    let mut scene = caught(|| scene::Scene::new(seed))?;
    for &turn in turns {
        let ok = caught(|| scene.step(turn, bridge, count))
            .with_context(|| format!("turn {} {:?}", turn.rank, turn.op))?;
        count.turn(turn.op, ok);
    }
    drop(scene);
    twobyte_document::drain_deferred()?;
    if let Some(message) = BACKGROUND_PANIC.lock().unwrap().take() {
        bail!("panic background: {message}");
    }
    count.cases += 1;
    Ok(())
}

fn signature(error: &anyhow::Error) -> String {
    // Ignore a varying rank or id. Keep the failing operation and the specific assertion.
    let top = error.to_string();
    let op = if top.starts_with("turn ") {
        top.split_whitespace().nth(2)
    } else {
        None
    };
    let cause = error.root_cause().to_string();
    if cause.starts_with("panic ") {
        return format!("{op:?}/{cause}");
    }
    format!(
        "{:?}/{}",
        op,
        cause.split_once(':').map_or(cause.as_str(), |p| p.0)
    )
}

fn main() -> Result<()> {
    let main_thread = std::thread::current().id();
    let report = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        if std::thread::current().id() == main_thread {
            PANIC_SITE.set(info.location().map(ToString::to_string));
        } else {
            if let Ok(mut recorded) = BACKGROUND_PANIC.try_lock() {
                *recorded = Some(info.to_string());
            }
            report(info);
        }
    }));
    let mut args = std::env::args().skip(1);
    let (mut seed, mut steps, mut seeds) = (13_u64, MAX_CASE, 1_usize);
    let mut only: Option<Vec<usize>> = None;
    while let Some(key) = args.next() {
        let value = args.next().context("expected a value")?;
        match key.as_str() {
            "--seed" => seed = value.parse()?,
            "--steps" => steps = value.parse()?,
            "--seeds" => seeds = value.parse()?,
            "--only" => only = Some(value.split(',').map(str::parse).collect::<Result<_, _>>()?),
            _ => bail!("options: --seed N --steps N --seeds N [--only 0,2,...]"),
        }
    }
    ensure!(
        steps > 0 && seeds > 0 && steps.checked_mul(seeds).is_some(),
        "invalid counts"
    );
    if let Some(rows) = &only {
        ensure!(
            seeds == 1
                && steps <= MAX_CASE
                && rows.iter().all(|i| *i < steps)
                && rows.windows(2).all(|pair| pair[0] < pair[1]),
            "invalid replay ranks"
        );
    }
    let start = Instant::now();
    let mut bridge = Bridge::default();
    let mut count = Counts::default();
    for n in 0..seeds {
        let first = seed.wrapping_add(n as u64);
        for start_at in (0..steps).step_by(MAX_CASE) {
            let case_seed =
                first.wrapping_add(((start_at / MAX_CASE) as u64).wrapping_mul(0x1_0000_0000));
            let turns: Vec<_> = (0..MAX_CASE.min(steps - start_at))
                .filter(|i| only.as_ref().is_none_or(|ranks| ranks.contains(i)))
                .map(|i| Turn::new(case_seed, i))
                .collect();
            if let Err(error) = play(case_seed, &turns, &mut bridge, &mut count) {
                eprintln!("FAILED --seed {case_seed} {error:#}");
                let sig = signature(&error);
                let small = minimize(&turns, |trial| {
                    play(case_seed, trial, &mut bridge, &mut Counts::default())
                        .is_err_and(|e| signature(&e) == sig)
                });
                let ranks = small
                    .iter()
                    .map(|t| t.rank.to_string())
                    .collect::<Vec<_>>()
                    .join(",");
                if small.is_empty() {
                    eprintln!("REPLAY --seed {case_seed} (initial document)");
                } else {
                    eprintln!("REPLAY --seed {case_seed} --only {ranks}  {small:?}");
                }
                return Err(error);
            }
        }
        eprintln!(
            "seed={first} completed={} elapsed={:.3}s",
            count.tried.values().sum::<u64>(),
            start.elapsed().as_secs_f64()
        );
    }
    println!(
        "{}",
        json!({"seed":seed,"seeds":seeds,"steps":count.tried.values().sum::<u64>(),
        "cases":count.cases,"tried":count.tried,"accepted":count.done,"checkouts":count.checkouts,
        "storage":count.faults,"worker_ms":count.bridge_ms,"elapsed_ms":start.elapsed().as_millis()})
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn panics_in_different_operations_or_with_different_messages_are_distinct() {
        let sig = |op, message| {
            let e = caught::<()>(|| panic!("{message}")).unwrap_err();
            signature(&e.context(format!("turn 2 {op}")))
        };
        assert_ne!(sig("Text", "bounds"), sig("Undo", "bounds"));
        assert_ne!(sig("Text", "bounds"), sig("Text", "overflow"));
    }

    #[test]
    fn shortest_not_just_one_minimal() {
        let seq: Vec<_> = (0..8).map(|i| Turn::new(134, i)).collect();
        let result = minimize(&seq, |ts| {
            let has = |i| ts.iter().any(|t| t.rank == i);
            (has(0) && has(1) && has(2)) || (has(5) && has(7))
        });
        assert_eq!(result.iter().map(|t| t.rank).collect::<Vec<_>>(), [5, 7]);
    }

    #[test]
    fn independent_histories_and_coverage() -> Result<()> {
        let (mut stats, mut bridge) = (Counts::default(), Bridge::default());
        for seed in 0..72 {
            let case: Vec<_> = (0..MAX_CASE).map(|rank| Turn::new(seed, rank)).collect();
            play(seed, &case, &mut bridge, &mut stats).with_context(|| format!("seed {seed}"))?;
        }
        for op in [
            "Split",
            "Ripple",
            "Merge",
            "Divide",
            "Text",
            "Translate",
            "Lock",
            "Visibility",
            "Highlight",
            "Speed",
            "Undo",
            "Jump",
            "Save",
            "Open",
            "Flip",
            "Truncate",
        ] {
            ensure!(stats.done.contains_key(op), "never exercised {op}");
        }
        Ok(())
    }
}
