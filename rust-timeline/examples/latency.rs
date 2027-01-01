//! cargo run --release --example latency > native.csv
use std::hint::black_box;
use std::time::Instant;
use twobyte_timeline::{Clip, Timeline};
fn main() {
    println!("rows,depth,delta_bytes,op,n,p50_ns,p95_ns,p99_ns,max_ns");
    for n in [478, 1001, 2500, 5001, 10000] {
        let mut t = Timeline::default();
        let seed = (1..=n)
            .map(|id| Clip {
                id,
                track: 1,
                start: id * 1000,
                end: id * 1000 + 900,
                source: 0,
            })
            .collect::<Vec<_>>();
        t.apply(&seed, &[], false).unwrap();
        for depth in [0, 50, 100, 200, 300, 500] {
            while t.history_stats()[0] < depth {
                t.shift(&[n], if t.history_stats()[0] % 2 == 0 { 1 } else { -1 })
                    .unwrap();
            }
            let bytes = t.history_stats()[2];
            for op in ["hit", "snap", "split", "ripple", "undo", "redo"] {
                let mut samples = Vec::new();
                for i in 0..500 {
                    let id = 1 + (i * 7919) % n;
                    let at = id * 1000 + 100;
                    if matches!(op, "undo" | "redo") {
                        t.ripple(at, at + 100, &[1], &[[id, n + 1]]).unwrap();
                        if op == "redo" {
                            t.history(false).unwrap();
                        }
                    }
                    let start = Instant::now();
                    match op {
                        "hit" => {
                            black_box(t.query(1, at, at + 1));
                        }
                        "snap" => {
                            black_box(t.snap(1, at, 100, 0));
                        }
                        "split" => {
                            t.split(id, at, n + 1).unwrap();
                        }
                        "ripple" => {
                            t.ripple(at, at + 100, &[1], &[[id, n + 1]]).unwrap();
                        }
                        _ => {
                            t.history(op == "redo").unwrap();
                        }
                    }
                    samples.push(start.elapsed().as_nanos());
                    if matches!(op, "ripple" | "split" | "redo") {
                        t.history(false).unwrap();
                    }
                }
                samples.sort_unstable();
                println!(
                    "{n},{depth},{bytes},{op},500,{},{},{},{}",
                    samples[249], samples[474], samples[494], samples[499]
                );
            }
            assert_eq!(t.query(0, 0, i64::MAX), seed);
        }
    }
}
