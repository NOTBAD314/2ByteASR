use serde_json::json;
use std::time::Instant;
use tubai_media::{BLOCK, Index};

fn main() -> anyhow::Result<()> {
    let path = std::env::args_os().nth(1).expect("empty test directory");
    std::fs::create_dir(&path)?;
    let mut db = Index::open(path.as_ref(), 2048)?;
    let id = "a".repeat(64);
    let pcm: Vec<u8> = (0..BLOCK * 48)
        .flat_map(|i| {
            (((i as f32 * 0.1).sin() * 18000.0 * (i as f32 * 0.00004).sin()) as i16).to_le_bytes()
        })
        .collect();
    let mut built = 0;
    for duration in [600_000usize, 3_600_000, 21_600_000] {
        let now = Instant::now();
        while built * BLOCK < duration {
            db.run(
                &json!({"op":"wave","id":id,"block":built,"track":0,"channels":1}),
                &pcm,
            )?;
            built += 1;
        }
        println!(
            "duration {duration} added in {:.2}s",
            now.elapsed().as_secs_f64()
        );
        for span in [40, 12000, duration] {
            let mut samples = Vec::new();
            for i in 0..120 {
                let start = (duration - span) * i / 120;
                let q = json!({"op":"view","id":id,"start":start,"end":start+span,"pixels":1920,"track":0,"channel":0});
                let t = Instant::now();
                let v = db.run(&q, &[])?;
                samples.push(t.elapsed().as_micros());
                assert!(v["bins"].as_str().unwrap().len() >= 40 * 8);
            }
            samples.sort();
            println!(
                "span {span} p95 {} us max {} us",
                samples[113], samples[119]
            );
        }
    }
    Ok(())
}
