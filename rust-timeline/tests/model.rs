//! Deterministic property tests against a flat, eager interval model.
//! Full snapshots exist only here, never in the runtime.
use twobyte_timeline::{Clip, Edit, Timeline, boundary};

fn row(id: i64, track: i64, start: i64, end: i64) -> Clip {
    Clip {
        id,
        track,
        start,
        end,
        source: 10 * id,
    }
}
fn all(t: &Timeline) -> Vec<Clip> {
    t.query(0, 0, i64::MAX)
}
#[test]
fn boundary_round_once_and_overflow() {
    assert_eq!(boundary(30000, 30000, 1001, 48000), Ok(48000 * 1001));
    assert_eq!(boundary(1, 2, 1, 1), Ok(0));
    assert_eq!(boundary(3, 2, 1, 1), Ok(2));
    assert_eq!(boundary(7, 24000, 1001, 1000000), Ok(291958));
    assert_eq!(boundary(i64::MAX, 1, 2, i64::MAX), Err(-3));
    assert_eq!(boundary(0, 0, 1, 48000), Err(-3));
}
#[test]
fn invalid_batch_atomic_and_redo_fork() {
    let mut t = Timeline::default();
    let seed = [row(1, 1, 0, 10), row(2, 2, 20, 30)];
    t.apply(&seed, &[], false).unwrap();
    assert_eq!(t.query(0, 10, 20), vec![]);
    assert_eq!(t.snap(0, 15, 5, 0), Some(10));
    assert_eq!(t.snap(0, 15, 5, 1), Some(20));
    assert_eq!(t.split(1, 10, 99), Err(-3));
    assert_eq!(t.apply(&[row(3, 1, 10, 15)], &[1, 3], true), Err(-3));
    assert_eq!(
        t.apply(&[row(3, 1, 10, 15), row(3, 2, 50, 51)], &[], true),
        Err(-3)
    );
    assert_eq!(t.shift(&[2, 1], -1), Err(-3));
    assert_eq!(t.shift(&[2], i64::MAX), Err(-3));
    assert_eq!(t.ripple(1, 5, &[2, 1], &[]), Err(-3));
    assert_eq!(all(&t), seed);
    assert_eq!(t.apply(&seed, &[], false), Ok(1));
    assert_eq!(t.split(1, 6, 3), Ok(2));
    assert_eq!(t.get(3).unwrap().source, 16);
    assert_eq!(t.history(false), Ok(3));
    assert_eq!(all(&t), seed);
    assert_eq!(t.apply(&[], &[1, 2], true), Ok(4));
    assert_eq!(t.history(true), Err(-4));
    assert!(all(&t).is_empty());
    assert_eq!(t.history(false), Ok(5));
    assert_eq!(all(&t), seed);
    t.apply(&[row(1, 1, 0, 9)], &[], false).unwrap();
    assert_eq!(t.history(true), Err(-4));
}
#[test]
fn qw_locked_and_spanning() {
    let mut t = Timeline::default();
    let seed = [
        row(1, 1, 0, 100),
        row(3, 3, 0, 100),
        row(2, 2, 20, 50),
        row(4, 2, 60, 70),
    ];
    t.apply(&seed, &[], false).unwrap();
    assert_eq!(t.trim(2, 20, true, &[2], &[]), Err(-3));
    assert_eq!(t.trim(2, 40, false, &[1], &[]), Err(-3));
    for before in [false, true] {
        t.trim(2, 40, before, &[1, 2], &[[1, 5]]).unwrap();
        assert_eq!(
            t.last_edit(),
            Some(if before {
                Edit::TrimStart
            } else {
                Edit::TrimEnd
            })
        );
        assert_eq!(t.get(3), Some(seed[1]));
        assert_eq!(t.get(1).unwrap().end, if before { 20 } else { 40 });
        assert_eq!(t.get(2).unwrap().source, if before { 40 } else { 20 });
        assert_eq!(t.get(4).unwrap().start, if before { 40 } else { 50 });
        assert_eq!(t.get(5).unwrap().source, if before { 50 } else { 60 });
        t.history(false).unwrap();
        assert_eq!(all(&t), seed);
    }
}

struct Rng(u64);
impl Rng {
    fn pick(&mut self, n: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0 as usize % n
    }
}
fn check(t: &Timeline, rows: &[Clip], rng: &mut Rng) {
    assert_eq!(all(t), rows);
    let track = rng.pick(4) as i64;
    let a = rng.pick(24000) as i64;
    let b = a + rng.pick(700) as i64 + 1;
    let lane = rows
        .iter()
        .copied()
        .filter(|c| track == 0 || c.track == track);
    let oracle = lane
        .clone()
        .filter(|c| c.start < b && c.end > a)
        .collect::<Vec<_>>();
    assert_eq!(t.query(track, a, b), oracle);
    let target = lane
        .flat_map(|c| [c.start, c.end])
        .filter(|p| p.abs_diff(a) <= 30)
        .min_by_key(|&p| (p.abs_diff(a), p));
    assert_eq!(t.snap(track, a, 30, 0), target);
    let c = rows[rng.pick(rows.len())];
    assert_eq!(t.get(c.id), Some(c));
}
#[test]
fn mixed_operations_all_back_and_forward() {
    for seed in 1..=8 {
        let mut rng = Rng(seed * 73451);
        let mut t = Timeline::default();
        let mut rows = (1..=1200)
            .map(|id| row(id, 1 + id % 3, id * 20, id * 20 + 50 + rng.pick(80) as i64))
            .collect::<Vec<_>>();
        let mut new_id = 1200;
        t.apply(&rows, &[], false).unwrap();
        let mut versions = vec![rows.clone()];
        for _ in 0..500 {
            let i = rng.pick(rows.len());
            let c = rows[i];
            match rng.pick(6) {
                0 if c.end - c.start > 1 => {
                    let at = c.start + (c.end - c.start) / 2;
                    new_id += 1;
                    t.split(c.id, at, new_id).unwrap();
                    rows[i].end = at;
                    rows.push(Clip {
                        id: new_id,
                        start: at,
                        source: c.source + (at - c.start),
                        ..c
                    });
                }
                1 => {
                    let j = (i + 1) % rows.len();
                    t.shift(&[c.id, rows[j].id], 7).unwrap();
                    for k in [i, j] {
                        rows[k].start += 7;
                        rows[k].end += 7;
                    }
                }
                2 => {
                    let second = rows[(i + 1) % rows.len()].id;
                    t.apply(&[], &[c.id, second], true).unwrap();
                    rows.retain(|r| r.id != c.id && r.id != second);
                }
                3 => {
                    rows[i].track = c.track % 3 + 1;
                    t.apply(&[rows[i]], &[], true).unwrap();
                }
                4 => {
                    let a = c.start;
                    let b = a + 1 + rng.pick(40) as i64;
                    let mut pairs = vec![];
                    let mut next = vec![];
                    for mut r in rows {
                        if r.track == 3 || r.end <= a {
                            next.push(r);
                            continue;
                        }
                        if r.start < a {
                            next.push(Clip { end: a, ..r });
                            if r.end > b {
                                new_id += 1;
                                pairs.push([r.id, new_id]);
                                r.id = new_id;
                            }
                        }
                        if r.end > b {
                            if r.start < b {
                                r.source += b - r.start;
                            }
                            r.start = r.start.max(b) - (b - a);
                            r.end -= b - a;
                            next.push(r);
                        }
                    }
                    if next == *versions.last().unwrap() {
                        // If selected track 3 is beyond the unlocked suffix, force a real edit.
                        t.shift(&[c.id], 1).unwrap();
                        next[i].start += 1;
                        next[i].end += 1;
                    } else {
                        t.ripple(a, b, &[1, 2], &pairs).unwrap();
                    }
                    rows = next;
                }
                _ => {
                    new_id += 1;
                    let r = row(new_id, c.track, c.start + 1, c.end + 7);
                    t.apply(&[r], &[], true).unwrap();
                    rows.push(r);
                }
            }
            rows.sort_unstable_by_key(|c| c.key());
            check(&t, &rows, &mut rng);
            t.history(false).unwrap();
            check(&t, versions.last().unwrap(), &mut rng);
            t.history(true).unwrap();
            check(&t, &rows, &mut rng);
            versions.push(rows.clone());
        }
        assert_eq!(t.history_stats()[0], 500);
        for original in versions[..500].iter().rev() {
            t.history(false).unwrap();
            check(&t, original, &mut rng);
        }
        for modified in &versions[1..] {
            t.history(true).unwrap();
            check(&t, modified, &mut rng);
        }
    }
}

#[test]
fn long_overlap_and_equal_edges_survive_splits_empty_leaves_and_replay() {
    let mut t = Timeline::default();
    let mut seed: Vec<_> = (1..=4096)
        .map(|i| row(i, 1, i / 2 * 10, i / 2 * 10 + 4))
        .collect();
    seed[0].end = 30_000;
    // Out of order, with many identical starts. The first leaf must be found
    // even when all leaves between it and the hit are irrelevant.
    let mut unordered = seed.clone();
    unordered.reverse();
    t.apply(&unordered, &[], false).unwrap();
    let removed: Vec<_> = (257..=3210).collect();
    t.apply(&[], &removed, true).unwrap();
    for &id in &removed {
        assert_eq!(t.get(id), None);
    }
    t.ripple(100, 205, &[1], &[[1, 9001]]).unwrap();
    assert_eq!(t.get(4000).unwrap().start, 19_895);
    let tail = t.query(1, 19_895, 19_899);
    assert_eq!(
        tail.iter().map(|r| r.id).collect::<Vec<_>>(),
        [9001, 4000, 4001]
    );
    assert_eq!(t.snap(1, 19_899, 0, 0), Some(19_899));
    assert_eq!(t.query(1, 19_899, 19_900).len(), 1);
    assert_eq!(t.query(1, 5000, 8000).len(), 1);
    t.history(false).unwrap();
    t.history(false).unwrap();
    assert_eq!(all(&t), seed);
    for c in seed {
        assert_eq!(t.get(c.id), Some(c));
    }
    t.history(true).unwrap();
    t.history(true).unwrap();
    assert_eq!(t.query(0, 19_895, 19_899), tail);
}

#[test]
fn distant_insert_after_lazy_shift_rebases_without_overflow() {
    let mut t = Timeline::default();
    let seed: Vec<_> = (1..=512).map(|i| row(i, 1, i * 20, i * 20 + 10)).collect();
    t.apply(&seed, &[], false).unwrap();
    t.ripple(0, 20, &[1], &[]).unwrap();
    let extreme = row(513, 1, i64::MAX - 1, i64::MAX);
    t.apply(&[extreme], &[], true).unwrap();
    assert_eq!(t.get(513), Some(extreme));
    assert_eq!(t.snap(1, i64::MAX, 0, 0), Some(i64::MAX));
    t.history(false).unwrap();
    t.history(false).unwrap();
    assert_eq!(all(&t), seed);
}
