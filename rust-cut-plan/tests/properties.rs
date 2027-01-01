//! What must hold for any plan, any decisions and any lane. Times are small, so every millisecond is counted.
use serde_json::{Value, json};
use std::collections::HashMap;
use twobyte_cut_plan::*;

const ROUNDS: u64 = 4000;

/// SplitMix64: the same cases on every machine.
struct Dice(u64);
impl Dice {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    fn within(&mut self, a: i64, b: i64) -> i64 {
        a + (self.next() % (b - a + 1) as u64) as i64
    }
    fn one_in(&mut self, n: u64) -> bool {
        self.next().is_multiple_of(n)
    }
    fn pick<T: Copy>(&mut self, from: &[T]) -> T {
        from[self.next() as usize % from.len()]
    }
}

struct Case {
    plan: Plan,
    said: Decisions,
    spans: Vec<Span>,
    clips: Vec<Clip>,
    now: HashMap<String, String>,
}

fn case(seed: u64) -> Case {
    let mut dice = Dice(seed);
    let plan = random_plan(&mut dice);
    let mut said = Decisions::new(&plan);
    for s in plan.segments() {
        let verdict = match dice.within(0, 4) {
            0 => Verdict::Accept,
            1 => Verdict::Reject,
            2 => {
                // Mostly a little, sometimes anywhere: far into the neighbours and away from its own place.
                let reach = if dice.one_in(4) { 1500 } else { 90 };
                let start_ms = (s.start_ms + dice.within(-reach, reach)).max(0);
                let end_ms = (s.end_ms + dice.within(-reach, reach)).max(start_ms + 1);
                Verdict::Adjust { start_ms, end_ms }
            }
            _ => continue,
        };
        said.decide(&plan, &s.id, verdict, "").unwrap();
    }
    let take = dice.pick(&[Take::Accepted, Take::Sure, Take::All]);
    let spans = cuts(&plan, Some(&said), take).unwrap();
    let mut now = HashMap::new();
    for s in plan.segments() {
        let hash = if dice.one_in(6) {
            "other"
        } else {
            &s.lines_hash
        };
        now.insert(s.id.clone(), hash.to_string());
    }
    let clips = random_lane(&mut dice, plan.segments().last().unwrap().end_ms);
    Case {
        plan,
        said,
        spans,
        clips,
        now,
    }
}

fn random_plan(dice: &mut Dice) -> Plan {
    let (mut at, mut rows) = (0, Vec::new());
    for _ in 0..dice.within(1, 9) {
        let end = at + dice.pick(&[1, 25, 39, 40, 41, 120, 300, 500]) + dice.within(0, 30);
        rows.push(json!({
            "id": segment_id("s", at, end), "start_ms": at, "end_ms": end, "score": 0.5, "reason": "r",
            "action": dice.pick(&["keep", "remove", "remove", "review"]), "confidence": dice.pick(&[0.5, 0.85, 1.0]),
            "doubts": if dice.one_in(3) { json!(["?"]) } else { json!([]) }, "lines_hash": "same",
            "slack": {"start": [at, at], "end": [end, end]}, "evidence": [{"source": "text"}],
        }));
        at = end;
    }
    let mut json = json!({"schema": SCHEMA, "version": VERSION, "source": {"source_id": "s", "duration_ms": at},
                          "basis": {}, "segments": rows});
    json["plan_id"] = plan_id(&json).unwrap().into();
    Plan::try_from(json).unwrap()
}

/// Pieces of the recording, some locked, some fast, gaps and other sources in between. Two lanes of three walk
/// through it once, the third takes pieces in any order and some moments twice.
fn random_lane(dice: &mut Dice, duration: i64) -> Vec<Clip> {
    let (mut at, mut out) = (0, Vec::new());
    let (tangled, mut from) = (dice.one_in(3), 0);
    for n in 0..dice.within(0, 9) {
        if dice.one_in(4) {
            at += dice.within(1, 200);
        }
        if !tangled && from >= duration {
            break;
        }
        let a = if tangled {
            dice.within(0, duration - 1)
        } else {
            from
        };
        let b = dice.within(a + 1, duration);
        from = b + dice.pick(&[0, 0, 0, 50]);
        let mut row = json!({"id": format!("k{}{}", n / 2, if n % 2 == 1 { "~1" } else { "" }), "source_id": "s",
                             "source_in_ms": a, "source_out_ms": b, "timeline_in_ms": at, "note": n});
        let mut length = b - a;
        match dice.within(0, 11) {
            0 => row["locked"] = true.into(),
            1 => row["source_id"] = "other".into(),
            2 => {
                row["rate"] = json!(2.0);
                length = (length + 1) / 2;
            }
            3 => length = (length + dice.within(-1, 1)).max(0), // an edge that was rounded to the frame
            _ => {}
        }
        at += length;
        row["timeline_out_ms"] = at.into();
        out.push(Clip::try_from(row).unwrap());
    }
    if dice.one_in(5) {
        out.reverse();
    }
    out
}

fn every(run: impl Fn(&Case, &Applied)) {
    let mut worked = 0;
    for seed in 0..ROUNDS {
        let case = case(seed);
        let done = go(&case, &case.clips);
        worked += u64::from(done.cut_ms > 0);
        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| run(&case, &done)));
        assert!(outcome.is_ok(), "seed {seed}");
    }
    assert!(worked > ROUNDS / 4, "only {worked} cases cut anything");
}

fn go(case: &Case, clips: &[Clip]) -> Applied {
    let options = Options {
        lines_now: Some(&case.now),
        expect: None,
        decisions: Some(&case.said),
    };
    apply(&case.plan, &case.spans, clips, options).unwrap()
}

fn end(clips: &[Clip]) -> i64 {
    clips.iter().map(|c| c.timeline_out_ms).max().unwrap_or(0)
}

/// How often each millisecond of the recording is on the lane.
fn uses(clips: &[Clip], duration: i64) -> Vec<u32> {
    let mut out = vec![0; duration as usize];
    for c in clips.iter().filter(|c| c.source_id == "s") {
        for t in c.source_in_ms..c.source_out_ms {
            out[t as usize] += 1;
        }
    }
    out
}

fn duration(case: &Case) -> i64 {
    case.plan.segments().last().unwrap().end_ms
}

#[test]
fn the_lane_gets_shorter_by_what_was_cut() {
    every(|case, done| {
        assert!(done.cut_ms >= 0);
        assert_eq!(
            done.holes.iter().map(|(a, b)| b - a).sum::<i64>(),
            done.cut_ms
        );
        assert!(
            done.holes.iter().all(|(a, b)| a < b) && done.holes.windows(2).all(|w| w[0].1 < w[1].0)
        );
        // With a last clip that went, the gap in front of it goes too.
        let shorter = end(&case.clips) - end(&done.clips);
        let last = case.clips.iter().max_by_key(|c| c.timeline_out_ms);
        let stayed = last.is_none_or(|l| {
            done.clips
                .iter()
                .any(|c| c.extra["note"] == l.extra["note"])
        });
        assert!(shorter == done.cut_ms || shorter > done.cut_ms && !stayed);
        let length = |clips: &[Clip]| -> i64 {
            clips
                .iter()
                .map(|c| c.timeline_out_ms - c.timeline_in_ms)
                .sum()
        };
        assert_eq!(length(&case.clips) - length(&done.clips), done.cut_ms);
        for pair in done.clips.windows(2) {
            assert!(pair[0].timeline_out_ms <= pair[1].timeline_in_ms);
        }
    });
}

#[test]
fn other_sources_only_move_and_locked_clips_do_not_move_at_all() {
    every(|case, done| {
        for fixed in case.clips.iter().filter(|c| c.locked()) {
            assert!(done.clips.contains(fixed), "locked clip moved: {fixed:?}");
        }
        let still = |clips: &[Clip]| -> Vec<Value> {
            let mut rows: Vec<_> = clips
                .iter()
                .filter(|c| c.source_id != "s" || c.locked() || !c.plain_speed())
                .cloned()
                .collect();
            rows.sort_by_key(|c| (c.timeline_in_ms, c.timeline_out_ms));
            rows.iter()
                .map(|c| {
                    let length = c.timeline_out_ms - c.timeline_in_ms;
                    json!([
                        c.id,
                        c.source_id,
                        c.source_in_ms,
                        c.source_out_ms,
                        length,
                        c.extra
                    ])
                })
                .collect()
        };
        assert_eq!(still(&case.clips), still(&done.clips));
    });
}

#[test]
fn clips_keep_their_order_and_have_their_own_names() {
    every(|case, done| {
        let mut before: Vec<_> = case.clips.iter().collect();
        before.sort_by_key(|c| (c.timeline_in_ms, c.timeline_out_ms));
        let mut place = 0;
        for c in &done.clips {
            // `note` says which clip a piece came from.
            while before[place].extra["note"] != c.extra["note"] {
                place += 1;
            }
            assert!(before[place].source_in_ms <= c.source_in_ms);
            assert!(before[place].source_out_ms >= c.source_out_ms);
        }
        let mut names: Vec<_> = done.clips.iter().map(|c| &c.id).collect();
        names.sort();
        names.dedup();
        assert_eq!(names.len(), done.clips.len());
    });
}

#[test]
fn undo_gives_back_exactly_what_was_there() {
    every(|case, done| {
        assert_eq!(undo(&done.clips, &done.undo).unwrap(), case.clips);
        let stored = serde_json::to_string(&done.undo).unwrap();
        let receipt: Receipt = serde_json::from_str(&stored).unwrap();
        assert_eq!(undo(&done.clips, &receipt).unwrap(), case.clips);
    });
}

#[test]
fn the_same_cuts_twice_change_nothing_more() {
    every(|case, done| {
        let again = go(case, &done.clips);
        assert_eq!(again.clips, done.clips);
        assert_eq!(again.cut_ms, 0);
    });
}

#[test]
fn nothing_goes_that_was_not_cut() {
    every(|case, done| {
        let duration = duration(case);
        let (before, after) = (uses(&case.clips, duration), uses(&done.clips, duration));
        let holds = |a: i64, b: i64, what: &str| {
            let range = a as usize..b.min(duration) as usize;
            assert_eq!(before[range.clone()], after[range], "{what} {a}..{b}");
        };
        for d in &case.said.decisions {
            match (d.verdict, d.action) {
                (Verdict::Reject, Action::Keep) => {}
                (Verdict::Reject, _) => holds(d.start_ms, d.end_ms, "rejected"),
                (Verdict::Adjust { start_ms, end_ms }, Action::Keep) if start_ms < duration => {
                    holds(start_ms, end_ms, "kept by hand")
                }
                _ => {}
            }
        }
        for held in done.conflicts.iter().filter(|h| h.span.start_ms < duration) {
            holds(held.span.start_ms, held.span.end_ms, "held back");
        }
        // Whatever else is missing is a leftover too short to be a clip.
        let cut = |t: i64| done.cut.iter().any(|s| s.start_ms <= t && t < s.end_ms);
        let mut run = 0;
        for t in 0..duration {
            let (b, a) = (before[t as usize], after[t as usize]);
            assert!(a <= b);
            if cut(t) {
                assert_eq!(a, 0, "{t} is still there");
            }
            run = if !cut(t) && a < b { run + 1 } else { 0 };
            // Several clips can each lose one, side by side.
            assert!(run < SHORTEST_MS * case.clips.len().max(1) as i64);
        }
        let lost: i64 = (0..duration)
            .filter(|&t| !cut(t))
            .map(|t| i64::from(before[t as usize] - after[t as usize]))
            .sum();
        let edges = 2 * done.cut.len() * case.clips.len();
        assert!(lost < SHORTEST_MS * (edges as i64 + 1));
    });
}

#[test]
fn cuts_are_apart_and_respect_a_no() {
    for seed in 0..ROUNDS {
        let case = case(seed);
        for pair in case.spans.windows(2) {
            assert!(pair[0].end_ms < pair[1].start_ms, "seed {seed}");
        }
        for d in &case.said.decisions {
            if d.verdict == Verdict::Reject && d.action != Action::Keep {
                let mut spans = case.spans.iter();
                assert!(
                    spans.all(|s| s.end_ms <= d.start_ms || d.end_ms <= s.start_ms),
                    "seed {seed}"
                );
            }
        }
    }
}

fn changed(case: &Case, id: &str) -> bool {
    let s = case.plan.segment(id).unwrap();
    case.now.get(id).is_some_and(|now| *now != s.lines_hash)
}

#[test]
fn a_split_cut_is_the_same_cut() {
    let mut split = 0;
    every(|case, done| {
        let held = done.conflicts.iter().map(|h| &h.span);
        let mut pieces: Vec<_> = done.cut.iter().chain(held).collect();
        pieces.sort_by_key(|s| s.start_ms);
        let mut pieces = pieces.into_iter().peekable();
        for asked in &case.spans {
            let mut at = asked.start_ms;
            while let Some(s) = pieces.next_if(|s| s.end_ms <= asked.end_ms) {
                assert_eq!(s.start_ms, at, "a hole or an overlap in {asked:?}");
                let known = |i: &String| asked.ids.contains(i) || changed(case, i);
                assert!(!s.ids.is_empty() && s.ids.iter().all(known));
                at = s.end_ms;
            }
            assert_eq!(at, asked.end_ms);
        }
        assert!(pieces.next().is_none(), "a piece nobody asked for");
    });
    for seed in 0..ROUNDS {
        let case = case(seed);
        let done = go(&case, &case.clips);
        split += usize::from(done.cut.len() + done.conflicts.len() > case.spans.len());
    }
    assert!(split > 200, "only {split} cases split anything");
}

/// Also when only a neighbour's edge was pulled into it and no decision was about it.
#[test]
fn a_changed_segment_loses_nothing_and_holds_back_nobody_else() {
    let reached = std::cell::Cell::new(0);
    every(|case, done| {
        let over = |s: &Segment, span: &Span| s.start_ms < span.end_ms && span.start_ms < s.end_ms;
        let (before, after) = (
            uses(&case.clips, duration(case)),
            uses(&done.clips, duration(case)),
        );
        for s in case.plan.segments().iter().filter(|s| changed(case, &s.id)) {
            assert!(!done.cut.iter().any(|cut| over(s, cut)), "{} was cut", s.id);
            for asked in case.spans.iter().filter(|asked| over(s, asked)) {
                reached.set(reached.get() + usize::from(!asked.ids.contains(&s.id)));
                let (a, b) = (s.start_ms.max(asked.start_ms), s.end_ms.min(asked.end_ms));
                let range = a as usize..b as usize;
                assert_eq!(before[range.clone()], after[range], "changed {a}..{b}");
            }
        }
        for held in &done.conflicts {
            if held.why == Why::CaptionsChanged {
                assert!(held.span.ids.iter().all(|i| changed(case, i)));
            }
        }
        for cut in &done.cut {
            assert!(!cut.ids.iter().any(|i| changed(case, i)));
        }
    });
    assert!(
        reached.get() > 200,
        "only {} edges reached into one",
        reached.get()
    );
}

#[test]
fn studio_requires_review_and_preserves_even_a_one_ms_tail() {
    let mut dice = Dice(77);
    let plan = random_plan(&mut dice);
    let s = plan
        .segments()
        .iter()
        .find(|s| s.action != Action::Keep && s.end_ms - s.start_ms > 2)
        .unwrap();
    let clips = vec![Clip {
        id: "v".into(),
        source_id: plan.source_id().into(),
        source_in_ms: s.start_ms,
        source_out_ms: s.end_ms,
        timeline_in_ms: 0,
        timeline_out_ms: s.end_ms - s.start_ms,
        extra: Default::default(),
    }];
    let hash = rows_hash(&clips);
    let now = HashMap::from([(s.id.clone(), s.lines_hash.clone())]);
    let mut review = Decisions::new(&plan);
    assert_eq!(
        reviewed_preview(&plan, &review, &clips, &hash, &now)
            .unwrap()
            .cut_ms,
        0
    );
    review
        .decide(
            &plan,
            &s.id,
            Verdict::Adjust {
                start_ms: s.start_ms + 1,
                end_ms: s.end_ms,
            },
            "",
        )
        .unwrap();
    assert!(reviewed_preview(&plan, &review, &clips, "stale", &now).is_err());
    assert!(reviewed_preview(&plan, &review, &clips, &hash, &HashMap::new()).is_err());
    let preview = reviewed_preview(&plan, &review, &clips, &hash, &now).unwrap();
    assert_eq!(preview.cut_ms, s.end_ms - s.start_ms - 1);
    assert_eq!(undo(&preview.clips, &preview.undo).unwrap(), clips);
}

#[test]
fn a_lock_on_another_source_blocks_ripple_but_not_cuts_after_it() {
    let plan = random_plan(&mut Dice(77));
    let s = plan
        .segments()
        .iter()
        .find(|s| s.action != Action::Keep)
        .unwrap();
    let mut review = Decisions::new(&plan);
    review.decide(&plan, &s.id, Verdict::Accept, "").unwrap();
    let spans = cuts(&plan, Some(&review), Take::Accepted).unwrap();
    assert_eq!(spans.len(), 1);
    let now = HashMap::from([(s.id.clone(), s.lines_hash.clone())]);
    let mut clip = Clip {
        id: "source".into(),
        source_id: plan.source_id().into(),
        source_in_ms: s.start_ms,
        source_out_ms: s.end_ms,
        timeline_in_ms: 0,
        timeline_out_ms: s.end_ms - s.start_ms,
        extra: Default::default(),
    };
    let fixed = Clip {
        id: "fixed".into(),
        source_id: "other".into(),
        source_in_ms: 0,
        source_out_ms: 100,
        timeline_in_ms: 1000,
        timeline_out_ms: 1100,
        extra: serde_json::from_value(json!({"locked": true, "volume": 0.37})).unwrap(),
    };
    // Deliberately unsorted. A gap is still shortened by a ripple.
    let lane = [fixed.clone(), clip.clone()];
    let held = conflicts(&plan, &spans, &lane, Some(&now)).unwrap();
    assert_eq!(
        held,
        vec![Conflict {
            span: spans[0].clone(),
            why: Why::Locked
        }]
    );
    let applied = apply(&plan, &spans, &lane, Options::default()).unwrap();
    assert_eq!(applied.conflicts, held);
    assert!(applied.holes.is_empty() && applied.cut.is_empty() && applied.cut_ms == 0);
    assert_eq!(applied.clips, vec![clip.clone(), fixed.clone()]);
    assert!(matches!(
        reviewed_preview(&plan, &review, &lane, &rows_hash(&lane), &now),
        Err(Error::TimelineChanged)
    ));
    clip.timeline_in_ms += 1100;
    clip.timeline_out_ms += 1100;
    let mut repeat = clip.clone();
    repeat.id = "repeat".into();
    let ambiguous = [lane[1].clone(), fixed.clone(), repeat];
    assert_eq!(
        conflicts(&plan, &spans, &ambiguous, Some(&now)).unwrap(),
        held
    );
    assert_eq!(
        reviewed_preview(&plan, &review, &ambiguous, &rows_hash(&ambiguous), &now),
        Err(Error::TimelineChanged)
    );
    let lane = [fixed.clone(), clip];
    let preview = reviewed_preview(&plan, &review, &lane, &rows_hash(&lane), &now).unwrap();
    let applied = apply(&plan, &spans, &lane, Options::default()).unwrap();
    assert_eq!(preview, applied);
    assert_eq!(applied.clips, vec![fixed]);
    assert_eq!(undo(&applied.clips, &applied.undo).unwrap(), lane);
}
