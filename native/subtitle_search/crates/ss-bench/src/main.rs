//! ss-bench all --out evidence/bench.json 1000 10000 100000 1000000
//!
//! Every backend and size runs in a process of its own, one after another, so that neither memory nor cores are shared.

mod backends;
mod corpus;
mod engine;

use backends::{Backend, Characters, Ours, Scan, Sqlite, Tantivy, fresh};
use corpus::{Corpus, Dice, corpus, needles};
use serde_json::{Map, Value, json};
use std::path::{Path, PathBuf};
use std::time::Instant;

const BACKENDS: [&str; 7] = ["engine", "sqlite-trigram", "sqlite-bigram", "tantivy-bigram", "character-index", "parallel-scan", "sqlite-scan"];

pub fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().nth(4).unwrap().to_path_buf()
}

pub fn ms(from: Instant) -> f64 {
    from.elapsed().as_secs_f64() * 1000.0
}

/// Megabytes from /proc: what the process holds, and the most it held since `restart_peak`.
pub fn memory(field: &str) -> f64 {
    let status = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    status.lines().find_map(|l| l.strip_prefix(field)?.trim_start_matches(':').trim().strip_suffix(" kB")?.trim().parse::<f64>().ok()).unwrap_or(f64::NAN) / 1024.0
}

pub fn restart_peak() {
    let _ = std::fs::write("/proc/self/clear_refs", "5");
}

pub fn spread(mut times: Vec<f64>) -> Value {
    times.sort_by(f64::total_cmp);
    let at = |q: f64| (times[((times.len() - 1) as f64 * q).round() as usize] * 10_000.0).round() / 10_000.0;
    json!({ "n": times.len(), "p50": at(0.5), "p95": at(0.95), "p99": at(0.99), "max": at(1.0) })
}

fn answers<B: Backend>(b: &B, corpus: &Corpus, out: &mut Map<String, Value>) {
    let (mut kinds, mut all, mut check) = (Map::new(), Vec::new(), Vec::new());
    // For slow ways and large sizes a part of the questions is enough; the check covers all that were asked.
    let start = Instant::now();
    for (kind, list) in needles(corpus) {
        let mut times = Vec::new();
        let began = Instant::now();
        for round in 0..3 {
            for (i, needle) in list.iter().enumerate() {
                if times.len() >= 6 && began.elapsed().as_secs_f64() > 3.0 {
                    break;
                }
                let t = Instant::now();
                let (total, rows) = b.find(needle);
                times.push(ms(t));
                if round == 0 {
                    check.push(json!([kind, i, total, rows.first().map_or(0, |r| r.1), rows.last().map_or(0, |r| r.1), rows.len()]));
                }
            }
        }
        all.extend(times.iter().copied());
        kinds.insert(kind.into(), spread(times));
    }
    out.insert("query_ms".into(), spread(all));
    out.insert("query_ms_by_kind".into(), kinds.into());
    out.insert("answers".into(), check.into());
    out.insert("query_seconds".into(), json!(start.elapsed().as_secs_f64()));
}

fn measure<B: Backend>(count: usize, folder: &Path) -> Map<String, Value> {
    let mut corpus = corpus(&root(), count).unwrap();
    let mut out = Map::new();
    let (before, folder) = (memory("VmRSS"), fresh(folder));
    restart_peak();
    let t = Instant::now();
    let mut b = B::build(&corpus, &folder);
    out.insert("build_ms".into(), json!(ms(t)));
    out.insert("build_peak_mb".into(), json!(memory("VmHWM") - before));
    out.insert("memory_mb".into(), json!(memory("VmRSS") - before));
    out.insert("text_mb".into(), json!(corpus.rows.iter().map(|r| r.text.len()).sum::<usize>() as f64 / 1e6));
    answers(&b, &corpus, &mut out);

    // One caption after another gets the text of a different one; each time the index has to know it at once.
    let mut d = Dice(99);
    let (mut edits, mut both) = (Vec::new(), Vec::new());
    let began = Instant::now();
    for i in 0..300 {
        if i >= 20 && began.elapsed().as_secs_f64() > 6.0 {
            break;
        }
        let at = d.below(count);
        let text = format!("改{}{i}次", corpus.rows[d.below(count)].text);
        corpus.rows[at].text = text;
        let t = Instant::now();
        b.edit(at, &corpus.rows[at]);
        edits.push(ms(t));
        let (total, rows) = b.find(&corpus.rows[at].text);
        both.push(ms(t));
        assert!(total == 1 && rows[0].0 == corpus.rows[at].cue_id, "the edit is not found: {:?}", corpus.rows[at].text);
    }
    out.insert("edit_ms".into(), spread(edits));
    out.insert("edit_and_find_ms".into(), spread(both));

    let t = Instant::now();
    let mut shifts = b.shift(500).then(|| vec![ms(t)]).unwrap_or_default();
    for _ in 0..if shifts.is_empty() { 0 } else { 4 } {
        let t = Instant::now();
        b.shift(100);
        shifts.push(ms(t));
    }
    // Without a shift of its own a backend builds again.
    out.insert("shift_ms".into(), if shifts.is_empty() { Value::Null } else { spread(shifts) });
    let t = Instant::now();
    if let Some(bytes) = b.save(&folder) {
        out.insert("save_ms".into(), json!(ms(t)));
        out.insert("disk_mb".into(), json!(bytes as f64 / 1e6));
    }
    out
}

/// In a process that knows nothing yet, with the file still in the system's cache.
fn reopen<B: Backend>(count: usize, folder: &Path) -> Map<String, Value> {
    let needle = corpus(&root(), count.min(1000)).unwrap().names[3].clone();
    let mut out = Map::new();
    let before = memory("VmRSS");
    let t = Instant::now();
    let b = B::open(folder);
    out.insert("open_ms".into(), json!(ms(t)));
    b.find(&needle);
    out.insert("open_and_first_answer_ms".into(), json!(ms(t)));
    out.insert("reopened_memory_mb".into(), json!(memory("VmRSS") - before));
    out
}

fn one(step: &str, backend: &str, count: usize, folder: &Path) -> Map<String, Value> {
    fn go<B: Backend>(step: &str, count: usize, folder: &Path) -> Map<String, Value> {
        if step == "run" { measure::<B>(count, folder) } else { reopen::<B>(count, folder) }
    }
    match backend {
        "engine" => go::<Ours>(step, count, folder),
        "sqlite-scan" => go::<Sqlite<0>>(step, count, folder),
        "sqlite-trigram" => go::<Sqlite<1>>(step, count, folder),
        "sqlite-bigram" => go::<Sqlite<2>>(step, count, folder),
        "tantivy-bigram" => go::<Tantivy>(step, count, folder),
        "character-index" => go::<Characters>(step, count, folder),
        "parallel-scan" => go::<Scan>(step, count, folder),
        _ => panic!("no backend {backend}"),
    }
}

fn child(arguments: &[&str]) -> Map<String, Value> {
    let done = std::process::Command::new(std::env::current_exe().unwrap()).args(arguments).stderr(std::process::Stdio::inherit()).output().unwrap();
    assert!(done.status.success(), "{arguments:?} failed");
    serde_json::from_slice(&done.stdout).unwrap()
}

fn all(sizes: &[usize], out: &Path, only: Option<&str>) {
    let scratch = std::env::temp_dir().join(format!("ss-bench-{}", std::process::id()));
    let mut results = Map::new();
    for &count in sizes {
        let (mut here, mut right) = (Map::new(), Value::Null);
        for backend in BACKENDS.iter().filter(|b| only.is_none_or(|o| o.split(',').any(|o| o == **b))) {
            let folder = scratch.join(backend);
            let at = folder.to_str().unwrap();
            let start = Instant::now();
            let mut result = child(&["run", backend, &count.to_string(), at]);
            if result.contains_key("disk_mb") {
                result.extend(child(&["reopen", backend, &count.to_string(), at]));
            }
            let _ = std::fs::remove_dir_all(&folder);
            // Everybody who was asked the same must have said the same.
            let said = result.remove("answers").unwrap();
            if right.is_null() {
                right = said;
            } else {
                let known: std::collections::HashMap<String, &Value> = right.as_array().unwrap().iter().map(|a| (format!("{} {}", a[0], a[1]), a)).collect();
                let wrong: Vec<String> = said.as_array().unwrap().iter().filter_map(|a| known.get(&format!("{} {}", a[0], a[1])).filter(|r| **r != a).map(|r| format!("{a} not {r}"))).collect();
                result.insert("answers_unlike_the_engine".into(), json!(wrong.len()));
                wrong.iter().take(5).for_each(|w| eprintln!("  {backend}: {w}"));
            }
            eprintln!("{count} {backend}: {:.1} s; build {:.0} ms, query p95 {} ms, edit p95 {} ms", start.elapsed().as_secs_f64(), result["build_ms"].as_f64().unwrap(),
                result["query_ms"]["p95"], result["edit_ms"]["p95"]);
            here.insert(backend.to_string(), result.into());
        }
        results.insert(count.to_string(), here.into());
        std::fs::write(out, serde_json::to_string_pretty(&json!({ "machine": machine(), "sizes": results })).unwrap()).unwrap();
    }
    let _ = std::fs::remove_dir_all(scratch);
}

pub fn machine() -> Value {
    let read = |p: &str| std::fs::read_to_string(p).unwrap_or_default();
    let field = |text: String, name: &str| text.lines().find(|l| l.starts_with(name)).and_then(|l| l.split(':').nth(1)).unwrap_or("").trim().to_string();
    json!({ "cpu": field(read("/proc/cpuinfo"), "model name"), "cores": std::thread::available_parallelism().map_or(0, |n| n.get()), "memory": field(read("/proc/meminfo"), "MemTotal"),
        "system": read("/proc/version").split(" (").next().unwrap_or(""), "sqlite": rusqlite::version(), "tantivy": "0.25" })
}

fn main() {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let words: Vec<&str> = arguments.iter().map(String::as_str).collect();
    match words[..] {
        ["run" | "reopen", backend, count, folder] => println!("{}", Value::from(one(words[0], backend, count.parse().unwrap(), Path::new(folder)))),
        ["all", "--out", out, ref sizes @ ..] => {
            let only = sizes.iter().find_map(|s| s.strip_prefix("--only="));
            all(&sizes.iter().filter_map(|s| s.parse().ok()).collect::<Vec<_>>(), Path::new(out), only);
        }
        ["queries", count] => println!("{}", engine::queries(count.parse().unwrap())),
        ["quality"] => println!("{}", serde_json::to_string_pretty(&engine::quality()).unwrap()),
        // For the Python side: the captions and the questions.
        ["gen", count, folder] => {
            let corpus = corpus(&root(), count.parse().unwrap()).unwrap();
            let folder = Path::new(folder);
            std::fs::create_dir_all(folder).unwrap();
            ss_files::write_rows(&folder.join(format!("{count}.jsonl")), &corpus.rows).unwrap();
            std::fs::write(folder.join(format!("{count}.needles.json")), json!(needles(&corpus)).to_string()).unwrap();
        }
        _ => eprintln!("ss-bench all --out FILE [--only=a,b] SIZES… | queries SIZE | quality | gen SIZE FOLDER"),
    }
}
