use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Duration;
use tl_contract::TimelineCore;
use tl_lab::campaign::*;
use tl_lab::case::Case;
use tl_lab::pipe::PipeCore;
use tl_lab::project_gen::{Scale, Scenario};
use tl_lab::runner::replay;
use tl_standin::{Echo, MUTANTS};

const HELP: &str = "\
timeline-lab: property, state machine and differential tests for a timeline core

  run      --out DIR [--core CORE] [--changes N] [--batches N] [--minutes M] [--seed S]
           [--scales tiny,small,dense,medium,large,huge] [--scenarios mixed,ripple,...]
           [--length N] [--per-batch N] [--workers N] [--shrink-seconds N]
           Runs until one limit is reached. The same command continues a stopped run.
  replay   FILE... [--core CORE]     repeat saved cases; fails when one still fails
  shorten  FILE [--core CORE] [--seconds N] [--to FILE]
  rebuild  --seed S --scale X --scenario Y --length N [--core CORE] [--to FILE]
           make the starting project and all steps of a recorded sequence again
  report   DIR...                    totals of one or more runs as Markdown
  boundaries [--core CORE] [--only COMMAND] [--out DIR]
           every command by itself, on and beside every edge of a small project
  mutants  [--seed S] [--changes N]  put known defects into an echo of the model
           and count how long each stays unnoticed; fails when one is never found
  faults   [--seed S] [--histories N] [--defects yes]
           power cuts, full disks, damage, versions and concurrent programs on
           a simulated disk, against the provisional store (NOT 2BYTES01);
           with --defects, against deliberately broken stores instead

CORE is `python` (the shipping Python core through bridge/python_core.py),
`pipe:PROGRAM ARG...` (any core that speaks the line protocol), or `echo` and
`mutant:NAME` (the reference model answering for itself: tests of the lab only).
";

struct Args {
    words: Vec<String>,
    options: Vec<(String, String)>,
}

impl Args {
    fn read() -> Args {
        let mut a = Args { words: vec![], options: vec![] };
        let mut it = std::env::args().skip(1);
        while let Some(w) = it.next() {
            match w.strip_prefix("--") {
                Some(k) => a.options.push((k.to_string(), it.next().unwrap_or_default())),
                None => a.words.push(w),
            }
        }
        a
    }
    fn get(&self, key: &str) -> Option<&str> {
        self.options.iter().rev().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
    }
    fn number(&self, key: &str, default: u64) -> Result<u64, String> {
        match self.get(key) {
            None => Ok(default),
            Some(v) => v.strip_prefix("0x").map(|h| u64::from_str_radix(h, 16)).unwrap_or_else(|| v.replace('_', "").parse()).map_err(|e| format!("--{key} {v}: {e}")),
        }
    }
}

pub fn lab_dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn make_core(name: &str) -> Result<Box<dyn TimelineCore>, String> {
    if name == "echo" {
        return Ok(Box::new(Echo::new(None)));
    }
    if let Some(m) = name.strip_prefix("mutant:") {
        let m = MUTANTS.iter().find(|x| x.name == m).ok_or(format!("no mutant {m:?}"))?;
        return Ok(Box::new(Echo::new(Some(m))));
    }
    let program = match name.strip_prefix("pipe:") {
        Some(p) => p.split_whitespace().map(String::from).collect(),
        None if name == "python" => {
            let python = std::env::var("TIMELINE_LAB_PYTHON").unwrap_or("python3".into());
            vec![python, lab_dir().join("bridge/python_core.py").to_string_lossy().into_owned()]
        }
        None => return Err(format!("unknown core {name:?}")),
    };
    PipeCore::start(&program).map(|c| Box::new(c) as _).map_err(|e| e.0)
}

fn list<T>(a: &Args, key: &str, default: &[T], parse: fn(&str) -> Option<T>) -> Result<Vec<T>, String>
where T: Copy {
    match a.get(key) {
        None => Ok(default.to_vec()),
        Some(v) => v.split(',').map(|x| parse(x).ok_or(format!("--{key}: {x}?"))).collect(),
    }
}

fn main() -> ExitCode {
    match act() {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::from(1),
        Err(e) => {
            eprintln!("{e}");
            ExitCode::from(2)
        }
    }
}

fn act() -> Result<bool, String> {
    let a = Args::read();
    let core = a.get("core").unwrap_or("python").to_string();
    let load = |p: &str| -> Result<Case, String> { serde_json::from_slice(&std::fs::read(p).map_err(|e| format!("{p}: {e}"))?).map_err(|e| format!("{p}: {e}")) };
    match a.words.first().map(String::as_str) {
        Some("run") => {
            let out = PathBuf::from(a.get("out").ok_or("--out DIR is needed")?);
            let plan = Plan {
                core: core.clone(),
                seed: a.number("seed", 1)?,
                scales: list(&a, "scales", &[Scale::Tiny, Scale::Small, Scale::Dense, Scale::Medium], Scale::parse)?,
                scenarios: list(&a, "scenarios", &Scenario::ALL, Scenario::parse)?,
                length: a.number("length", 0)?,
                sequences_per_batch: a.number("per-batch", 10)?,
            };
            let limits = Limits {
                changes: a.number("changes", u64::MAX)?,
                batches: a.number("batches", u64::MAX)?,
                time: Duration::from_secs(60 * a.number("minutes", 60 * 24 * 365)?),
                shrink: Duration::from_secs(a.number("shrink-seconds", 120)?),
                workers: a.number("workers", std::thread::available_parallelism().map(|n| n.get() as u64).unwrap_or(1))? as usize,
            };
            let s = run(&out, &plan, &limits, &|| make_core(&core))?;
            println!("{}", serde_json::to_string_pretty(&s).unwrap());
            Ok(s.failed_sequences == 0)
        }
        Some("replay") => {
            let mut core = make_core(&core)?;
            let mut good = true;
            for p in &a.words[1..] {
                let c = load(p)?;
                let r = replay(&mut *core, &c.project, &c.steps);
                match r.failure {
                    None => println!("holds    {p}  ({} steps, {} changes)", c.steps.len(), r.stats.changes()),
                    Some(f) => {
                        good = false;
                        println!("FAILS    {p}\n  {} at step {}\n  field    {}\n  expected {}\n  actual   {}", f.signature, f.step, f.field, f.expected, f.actual);
                    }
                }
            }
            Ok(good)
        }
        Some("shorten") => {
            let from = a.words.get(1).ok_or("which file?")?;
            let name = Path::new(from).file_name().unwrap().to_string_lossy().into_owned();
            let (mut core, mut case) = (make_core(&core)?, load(from)?);
            // What fails first may have changed since the case was saved, with the core.
            let Some(now) = replay(&mut *core, &case.project, &case.steps).failure else {
                println!("holds    {from}: nothing to shorten");
                return Ok(true);
            };
            if case.failure.as_ref().is_none_or(|f| f.signature != now.signature) {
                println!("fails with {} now", now.signature);
                case.failure = Some(now);
            }
            let small = shorten(&mut *core, &case, &name, Duration::from_secs(a.number("seconds", 300)?));
            let to = a.get("to").map(String::from).unwrap_or(from.replace(".json", ".min.json"));
            write_file(Path::new(&to), &serde_json::to_vec_pretty(&small).unwrap()).map_err(|e| e.to_string())?;
            println!("{} steps, {} objects -> {to}", small.steps.len(), small.project.object_count());
            Ok(true)
        }
        Some("boundaries") => {
            let f = tl_lab::boundaries::examine(&mut *make_core(&core)?, a.get("only"));
            print!("{}", tl_lab::boundaries::table(&f));
            for c in &f.cases {
                let x = c.failure.as_ref().unwrap();
                println!("\n{}\n  field    {}\n  expected {}\n  actual   {}\n  steps    {}", x.signature, x.field, x.expected, x.actual, serde_json::to_string(&c.steps).unwrap().chars().take(600).collect::<String>());
                if let Some(out) = a.get("out") {
                    std::fs::create_dir_all(out).map_err(|e| e.to_string())?;
                    write_file(&Path::new(out).join(format!("{}.json", file_name(&x.signature))), &serde_json::to_vec_pretty(c).unwrap()).map_err(|e| e.to_string())?;
                }
            }
            Ok(f.cases.is_empty())
        }
        Some("report") => {
            print!("{}", tl_lab::report::report(&a.words[1..])?);
            Ok(true)
        }
        Some("mutants") => {
            let rows = tl_lab::mutants::hunt(a.number("seed", 1)?, a.number("changes", 40_000)?);
            print!("{}", tl_lab::mutants::table(&rows));
            Ok(rows.iter().all(|r| r.found.is_some()))
        }
        Some("faults") => {
            let (seed, n) = (a.number("seed", 1)?, a.number("histories", 6)?);
            if a.get("defects").is_some() {
                let (text, all) = tl_lab::faults::broken_stores(seed, n);
                print!("{text}");
                return Ok(all);
            }
            let r = tl_lab::faults::examine::<tl_store::standin::Standin>(seed, n, true);
            print!("{}", tl_lab::faults::table::<tl_store::standin::Standin>(&r));
            Ok(r.violations.is_empty())
        }
        Some("rebuild") => {
            let scale = a.get("scale").and_then(Scale::parse).ok_or("--scale?")?;
            let scenario = a.get("scenario").and_then(Scenario::parse).ok_or("--scenario?")?;
            let s = sequence(&mut *make_core(&core)?, a.number("seed", 0)?, scale, scenario, a.number("length", default_length(scale))?);
            println!("fingerprint {}  {} steps  {} changes  failure {:?}", fingerprint(&s.project, &s.steps), s.steps.len(), s.stats.changes(), s.failure.as_ref().map(|f| &f.signature));
            if let Some(to) = a.get("to") {
                let case = Case { format: tl_lab::case::FORMAT.into(), core, seed: s.seed, scale, scenario, failure: s.failure, shortened_from: None, note: None, project: s.project, steps: s.steps };
                write_file(Path::new(to), &serde_json::to_vec(&case).unwrap()).map_err(|e| e.to_string())?;
            }
            Ok(true)
        }
        _ => {
            print!("{HELP}");
            Ok(a.words.is_empty())
        }
    }
}
