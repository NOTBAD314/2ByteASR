use serde_json::json;
use tubai_subtitles::*;
fn s(i: u64) -> Stamp {
    Stamp {
        revision: i,
        head: i.to_string(),
    }
}
fn cue(i: usize) -> Cue {
    Cue {
        id: format!("k{i}").into(),
        start: i as i64 * 10,
        end: i as i64 * 10 + 8,
        text: "臺灣字幕".into(),
        speaker: "A".into(),
        review: false,
        translated: false,
    }
}
fn build(n: usize) -> Index {
    Index::build(
        s(0),
        (0..n).map(cue).collect(),
        Fold::new([('臺', '台'), ('灣', '湾')]),
    )
    .unwrap()
}
#[test]
fn boundaries() {
    let mut rows: Vec<_> = (0..800).map(cue).collect();
    rows[0].end = 7000;
    rows[1].start = 0;
    let idx = Index::build(s(0), rows, Fold::default()).unwrap();
    let v = idx.read(&s(0)).unwrap();
    assert_eq!(v.range(1, 1).count(), 0);
    assert_eq!(v.playing(6001).count(), 2);
    assert_eq!(v.playing(7000).count(), 1);
    assert_eq!(v.overlaps(6001, 6008).count(), 1);
    assert_eq!(v.gaps(6999, 7021), vec![(7008, 7010), (7018, 7020)]);
    assert_eq!(v.neighbours(6999), (v.nth(699), v.nth(700)));
    assert_eq!(v.neighbours(-1).0, None);
    assert!(v.page(usize::MAX, usize::MAX).is_empty());
    assert_eq!(v.page(255, 3)[1], cue(256));
}
#[test]
fn filters_and_identity() {
    let mut idx = build(1000);
    let mut c = cue(7);
    c.text = "臺灣字幕庫".into();
    c.review = true;
    c.speaker = "B".into();
    c.end += 10;
    let notice = idx.accepted(&s(0), s(1), &[], vec![c.clone()]).unwrap();
    assert_eq!(notice.ranks, Some((7, 8)));
    let v = idx.read(&s(1)).unwrap();
    assert_eq!(
        v.search(
            Filter {
                speaker: Some("B"),
                review: true,
                untranslated: true,
                shorter: Some(19),
                longer: Some(17),
                terms: &["台湾", "幕庫"],
                equivalent: true
            },
            10
        ),
        vec![c.id.clone()]
    );
    assert!(
        v.search(
            Filter {
                terms: &["台湾"],
                ..Default::default()
            },
            10
        )
        .is_empty()
    );
    idx.accepted(&s(1), s(2), &[c.id], vec![]).unwrap();
    assert!(
        idx.read(&s(2))
            .unwrap()
            .search(
                Filter {
                    terms: &["幕庫"],
                    ..Default::default()
                },
                10
            )
            .is_empty()
    );
    assert!(idx.read(&s(1)).is_err());
}
#[test]
fn rejected_updates_are_atomic() {
    let mut idx = build(600);
    assert!(
        idx.accepted(&s(0), s(1), &["k1".into()], vec![cue(1)])
            .is_err()
    );
    assert!(idx.accepted(&s(0), s(9), &[], vec![cue(2)]).is_err());
    for d in [-100, 100, i64::MAX, i64::MIN] {
        assert!(idx.shifted(&s(0), s(1), 1, 500, d).is_err());
    }
    assert_eq!(idx.read(&s(0)).unwrap().get("k1"), Some((1, cue(1))));
}
#[test]
fn shuffled_differential() {
    let mut idx = build(1300);
    let mut rows: Vec<_> = (0..1300).map(cue).collect();
    let mut seed = 71u64;
    let mut rand = || {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        (seed >> 32) as usize
    };
    for i in 0..400 {
        let j = rand() % rows.len();
        match i % 5 {
            0 => {
                let d = if i % 10 == 0 { 100 } else { -100 };
                idx.shifted(&s(i), s(i + 1), 0, rows.len(), d).unwrap();
                for r in &mut rows {
                    r.start += d;
                    r.end += d;
                }
            }
            1 => {
                let old = rows.remove(j);
                idx.accepted(&s(i), s(i + 1), &[old.id], vec![]).unwrap();
            }
            2 => {
                let mut c = cue(2000 + i as usize);
                c.start = rows[j].start;
                c.end = c.start + 30;
                rows.push(c.clone());
                idx.accepted(&s(i), s(i + 1), &[], vec![c]).unwrap();
            }
            _ => {
                let c = &mut rows[j];
                c.start = 100 + (rand() % 12000) as i64;
                c.end = c.start + (rand() % 500) as i64 + 1;
                c.text = "更新".into();
                idx.accepted(&s(i), s(i + 1), &[], vec![c.clone()]).unwrap();
            }
        }
        rows.sort_by_key(|c| (c.start, c.end, c.id.clone()));
        let v = idx.read(&s(i + 1)).unwrap();
        let t = (rand() % 14000) as i64;
        assert_eq!(
            v.range(t, t + 60).collect::<Vec<_>>(),
            rows.iter()
                .filter(|r| r.start < t + 60 && r.end > t)
                .cloned()
                .collect::<Vec<_>>()
        );
        assert_eq!(v.get(&rows[j].id), Some((j, rows[j].clone())));
        assert_eq!(v.page(j, 40), rows[j..(j + 40).min(rows.len())]);
    }
}
#[test]
fn empty_split_and_refill() {
    let mut i = build(0);
    let rows: Vec<_> = (0..2050).rev().map(cue).collect();
    i.accepted(&s(0), s(1), &[], rows.clone()).unwrap();
    let v = i.read(&s(1)).unwrap();
    assert_eq!(v.page(0, 3000).len(), 2048);
    for n in 0..2050 {
        assert_eq!(v.get(&cue(n).id), Some((n, cue(n))));
    }
    i.accepted(
        &s(1),
        s(2),
        &rows.into_iter().map(|c| c.id).collect::<Vec<_>>(),
        vec![],
    )
    .unwrap();
    assert_eq!(i.read(&s(2)).unwrap().count(), 0);
    i.accepted(&s(2), s(3), &[], vec![cue(1)]).unwrap();
    assert_eq!(i.read(&s(3)).unwrap().nth(0), Some(cue(1)));
}
#[test]
fn panel_only_requested_fields() {
    use panel::*;
    let idx = build(1);
    let v = idx.read(&s(0)).unwrap();
    let stamp = s(0);
    let d = Detail {
        stamp: &stamp,
        row: &json!({"id":"k0","text":"臺灣字幕","start_ms":0,"end_ms":8,"style_id":"custom"}),
        source_ms: Some((100, 108)),
        language: "zh",
        translations: &[("en", "caption")],
        receipt: &json!({}),
        manual: None,
        locked: true,
        quality: &json!("ok"),
        suggestions: &[json!("suggestion")],
        history_heads: &["a"],
    };
    let out = v.panel("k0", &d, &[Field::Style, Field::Source]).unwrap();
    assert_eq!(out["style_id"], "custom");
    assert_eq!(out["source_ms"][0], 100);
    assert!(out.get("suggestions").is_none());
}
#[cfg(windows)]
#[test]
fn windows_chinese() {
    let idx = Index::build(s(0), vec![cue(0)], Fold::chinese().unwrap()).unwrap();
    assert_eq!(
        idx.read(&s(0))
            .unwrap()
            .search(
                Filter {
                    terms: &["台湾"],
                    equivalent: true,
                    ..Default::default()
                },
                10
            )
            .len(),
        1
    );
}
#[test]
fn reuse_only_untouched_pages() {
    let mut i = build(1000);
    let mut cache = PageCache::default();
    let first = cache.page(&i.read(&s(0)).unwrap(), 20, 64);
    let n = i.shifted(&s(0), s(1), 90, 100, 1).unwrap();
    cache.invalidate(&s(0), &n);
    let other = cache.page(&i.read(&s(1)).unwrap(), 20, 64);
    assert!(std::sync::Arc::ptr_eq(&first, &other));
    let n = i.shifted(&s(1), s(2), 80, 81, 1).unwrap();
    cache.invalidate(&s(1), &n);
    let v = i.read(&s(2)).unwrap();
    assert_ne!(cache.page(&v, 20, 64), first);
    let ids = v.resolve(&["k80".into(), "unknown".into()]).unwrap();
    assert_eq!(ids[0].as_ref().unwrap().1.start, 801);
    assert!(ids[1].is_none());
}

#[test]
fn borrowed_placements_match_absolute_ranks_after_ripple() {
    let mut rows: Vec<_> = (0..1300).map(cue).collect();
    rows[1].end = 8500;
    let index = Index::build(s(0), rows.clone(), Fold::default()).unwrap();
    let removed = vec![rows[255].id.clone()];
    let index = index
        .ripple(&s(0), s(1), 2560, -10, removed, vec![])
        .unwrap();
    rows.remove(255);
    for row in &mut rows[255..] {
        row.start -= 10;
        row.end -= 10;
    }
    let v = index.read(&s(1)).unwrap();
    for start in [0, 253, 254, 255, 256, 510, 1000, 1299, usize::MAX] {
        let expected: Vec<_> = rows
            .iter()
            .skip(start)
            .map(|r| (&*r.id, r.start, r.end))
            .collect();
        assert_eq!(v.ordered(start).collect::<Vec<_>>(), expected);
    }
    for (a, b) in [(2549, 2551), (6500, 6501), (8499, 8501), (2570, 2570)] {
        let expected: Vec<_> = rows
            .iter()
            .enumerate()
            .filter(|(_, r)| a < b && r.start < b && r.end > a)
            .map(|(i, r)| (i, &*r.id, r.start, r.end))
            .collect();
        assert_eq!(v.intersecting(a, b).collect::<Vec<_>>(), expected);
    }
}
