//! Pure index benchmark, no Studio project, UI or disk IO.
#[rustfmt::skip]
#[path="../../rust-document/src/allocation.rs"]
mod allocation;
use serde_json::json;
use std::{hint::black_box, time::Instant};
use tubai_subtitles::*;
fn s(n: u64) -> Stamp {
    Stamp {
        revision: n,
        head: n.to_string(),
    }
}
fn measure<T>(reps: usize, mut f: impl FnMut() -> T) -> u128 {
    let t = Instant::now();
    for _ in 0..reps {
        black_box(f());
    }
    t.elapsed().as_nanos() / reps as u128
}
fn run(n: usize) {
    let before = allocation::live();
    let rows = (0..n)
        .map(|i| Cue {
            id: format!("c{i}").into(),
            start: i as i64 * 1000,
            end: i as i64 * 1000 + 850,
            text: if i == n / 2 {
                "臺灣稀有字幕".into()
            } else {
                format!("臺灣字幕{}", i % 1000).into()
            },
            speaker: if i % 2 == 0 { "A".into() } else { "B".into() },
            review: i % 7 == 0,
            translated: i % 3 == 0,
        })
        .collect();
    let start = Instant::now();
    let mut idx = Index::build(s(0), rows, Fold::new([('臺', '台'), ('灣', '湾')])).unwrap();
    let build = start.elapsed().as_micros();
    let live = allocation::live() - before;
    let row =
        json!({"id":format!("c{}",n/2),"text":"臺灣稀有字幕","start_ms":n*500,"end_ms":n*500+850});
    let state = json!({"studio_state":{"manual_caption_text":{}}});
    let request = edit::Selection {
        stamp: &s(0),
        state: &state,
        rows: vec![(n / 2, &row)],
    }
    .plan(
        "1",
        edit::Action::Replace {
            from: "臺灣稀有字幕",
            to: "手動改字",
        },
    )
    .unwrap();
    let wire = serde_json::to_vec(&request).unwrap().len();
    let v = idx.read(&s(0)).unwrap();
    let mid = n / 2;
    let t = mid as i64 * 1000;
    let a = v.nth(mid).unwrap();
    let b = v.nth(mid + 1).unwrap();
    let id = a.id.clone();
    let single = measure(1000, || v.playing(black_box(t)).next().unwrap());
    let lookup = measure(1000, || v.get(&id).unwrap());
    let page = measure(200, || v.page(mid, 64));
    let batch = measure(100, || {
        (0..100)
            .map(|i| v.playing(t + i * 1000).count())
            .sum::<usize>()
    });
    let search = measure(100, || {
        v.search(
            Filter {
                terms: &["台湾", "稀有"],
                equivalent: true,
                ..Default::default()
            },
            64,
        )
    });
    let common = measure(50, || {
        v.search(
            Filter {
                terms: &["字幕"],
                ..Default::default()
            },
            64,
        )
    });
    let mut change = a.clone();
    change.text = "手動改字".into();
    let edit = measure(1, || {
        idx.accepted(&s(0), s(1), &[], vec![change.clone()])
            .unwrap()
    });
    let shift = measure(1, || idx.shifted(&s(1), s(2), 0, n, 50).unwrap());
    idx.shifted(&s(2), s(3), 0, n, -50).unwrap();
    let mut joined = a.clone();
    joined.text = format!("{}{}", change.text, b.text).into();
    joined.end = b.end;
    let merge = measure(1, || {
        idx.accepted(
            &s(3),
            s(4),
            std::slice::from_ref(&b.id),
            vec![joined.clone()],
        )
        .unwrap()
    });
    let undo = measure(1, || {
        idx.accepted(&s(4), s(5), &[], vec![change.clone(), b.clone()])
            .unwrap()
    });
    let v = idx.read(&s(5)).unwrap();
    assert_eq!(v.nth(mid + 1), Some(b));
    assert_eq!(v.count(), n);
    let mut data = v.page(0, 1000);
    for c in &mut data {
        c.text = "統一置換".into();
    }
    let bulk = measure(1, || {
        idx.accepted(&s(5), s(6), &[], std::mem::take(&mut data))
            .unwrap()
    });
    println!(
        "{}",
        json!({"n":n,"wire":wire,"live_bytes":live,"build_us":build,"point_ns":single,"id_ns":lookup,"page64_ns":page,"batch100_ns":batch,"rare_ns":search,"common_ns":common,"edit_ns":edit,"shift_all_ns":shift,"merge_ns":merge,"undo_ns":undo,"bulk1000_ns":bulk})
    );
}
fn main() {
    for n in [1000, 10000, 100000, 1000000] {
        run(n)
    }
}
