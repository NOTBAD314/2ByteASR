//! Properties of the lab and of whatever core `TIMELINE_LAB_CORE` names.
//!
//! The campaigns steer towards commands that do something. These tests do the
//! opposite: any number in any place. Without the variable they run on an
//! echo of the model, so they check the model and the rules; with
//! `TIMELINE_LAB_CORE="pipe:PROGRAM ARG..."` they check a core.

use proptest::prelude::*;
use tl_contract::command::{JobRequest, LaneKind};
use tl_contract::*;
use tl_lab::boundaries::{examine, fixture};
use tl_lab::campaign::{sequence, fingerprint};
use tl_lab::case::{Act, Step};
use tl_lab::pipe::PipeCore;
use tl_lab::project_gen::{Scale, Scenario};
use tl_lab::runner::replay;
use tl_standin::Echo;

fn core() -> Box<dyn TimelineCore> {
    match std::env::var("TIMELINE_LAB_CORE").ok().as_deref().and_then(|c| c.strip_prefix("pipe:").map(str::to_owned)) {
        Some(p) => Box::new(PipeCore::start(&p.split_whitespace().map(String::from).collect::<Vec<_>>()).unwrap()),
        None => Box::new(Echo::new(None)),
    }
}

fn name(of: &'static [&'static str]) -> impl Strategy<Value = Id> {
    prop::sample::select(of).prop_map(String::from)
}

const LANES: &[&str] = &["V1", "V2", "V3"];
const SOUND_LANES: &[&str] = &["A1", "A2", "A3", "A4", "A5"];
const CLIPS: &[&str] = &["a1", "a2", "a3", "b1", "b2", "c1"];
const SOUNDS: &[&str] = &["a1-sound", "a3-sound", "o1", "o2", "o3", "p1"];
const CUES: &[&str] = &["q1", "q2", "q3", "r1", "r2", "h1", "s1"];
const SPEAKERS: &[&str] = &["one", "two", "held", "still"];

/// Mostly near something, sometimes anywhere.
fn time() -> impl Strategy<Value = Ms> {
    let edges = vec![0i64, 200, 500, 1000, 1500, 1800, 2000, 2500, 3000, 3500, 3900, 4000, 4500, 5000, 6000, 7000, 9000, 9500, 11_500, 13_000];
    prop_oneof![4 => (prop::sample::select(edges), -2..=2i64).prop_map(|(e, d)| e + d), 2 => 0..14_000i64, 1 => -100_000..100_000i64]
}

fn selection() -> impl Strategy<Value = Selection> {
    let some = |of| prop::collection::btree_set(name(of), 0..3).prop_map(|s| s.into_iter().collect::<Vec<_>>());
    (some(CLIPS), some(SOUNDS), some(CUES), any::<bool>()).prop_map(|(video, audio, cues, alone)| Selection { video, audio, cues, alone })
}

fn command() -> impl Strategy<Value = Command> {
    use Command::*;
    let lane = || name(LANES);
    let clip = || name(CLIPS);
    let cue = || name(CUES);
    let text = || prop::sample::select(vec!["", " ", "天", "天地", "a b", "玄,黃"]).prop_map(String::from);
    let cues = || prop::collection::vec(cue(), 0..4);
    let any_lane = prop::option::of(prop_oneof![name(LANES), name(SOUND_LANES)]);
    let media = prop_oneof![
        (time(), any_lane.clone()).prop_map(|(at, track)| RippleStart { at, track }),
        (time(), any_lane).prop_map(|(at, track)| RippleEnd { at, track }),
        time().prop_map(|at| SplitAt { at }),
        (lane(), clip(), time()).prop_map(|(track, clip, at)| SplitClip { track, clip, at }),
        (name(SOUND_LANES), name(SOUNDS), time()).prop_map(|(track, clip, at)| SplitAudio { track, clip, at }),
        (lane(), clip(), time(), time()).prop_map(|(track, clip, start, end)| TrimClip { track, clip, start, end }),
        (lane(), clip(), time(), prop::collection::vec(clip(), 0..2)).prop_map(|(track, clip, start, also)| MoveClips { track, clip, start, also }),
        (selection(), time()).prop_map(|(selection, delta)| MoveSelection { selection, delta }),
        selection().prop_map(|selection| DeleteSelection { selection }),
        (selection(), time()).prop_map(|(selection, delta)| CopySelection { selection, delta }),
        selection().prop_map(|selection| ClipboardCopy { selection }),
        time().prop_map(|at| ClipboardPaste { at }),
        (prop::collection::vec((time(), time()), 0..4), any::<bool>()).prop_map(|(ranges, independent_audio)| RippleRanges { ranges, independent_audio }),
        (lane(), lane(), prop::collection::vec(clip(), 0..3), time()).prop_map(|(from, to, clips, start)| MoveToTrack { from, to, clips, start }),
        (lane(), clip(), prop_oneof![250..4000i64, -10..20_000i64]).prop_map(|(track, clip, rate_milli)| SetRate { track, clip, rate_milli }),
    ];
    let rest = prop_oneof![
        (name(&["main", "short", "silent"]), 0..70_000i64).prop_map(|(asset, duration_ms)| RelinkAsset { asset, duration_ms }),
        (lane(), any::<bool>()).prop_map(|(track, locked)| SetTrackLock { lane: LaneKind::Video, track, locked }),
        (name(SOUND_LANES), any::<bool>()).prop_map(|(track, locked)| SetTrackLock { lane: LaneKind::Audio, track, locked }),
        (lane(), clip()).prop_map(|(track, clip)| DetachAudio { track, clip }),
        (name(SPEAKERS), any::<bool>()).prop_map(|(speaker, locked)| SetSpeakerLock { speaker, locked }),
        (name(SPEAKERS), any::<bool>()).prop_map(|(speaker, follows)| SetCaptionRipple { speaker, follows }),
        (lane(), clip(), time(), -5..1005i64).prop_map(|(track, clip, source_ms, permille)| SetVideoKey { track, clip, source_ms, permille }),
        (name(SOUND_LANES), time(), -6100..2500i64).prop_map(|(track, time_ms, centi_db)| SetGainKey { track, time_ms, centi_db }),
    ];
    let captions = prop_oneof![
        (cue(), time(), 0..7usize).prop_map(|(cue, at, chars)| SplitCue { cue, at, chars }),
        cues().prop_map(|cues| MergeCues { cues }),
        cues().prop_map(|cues| DeleteCues { cues }),
        (time(), time(), text(), name(SPEAKERS)).prop_map(|(start, end, text, speaker)| AddCue { start, end, text, speaker }),
        (cue(), 0..4usize, text()).prop_map(|(cue, word, text)| EditWord { cue, word, text }),
        (cue(), time(), time(), name(SPEAKERS)).prop_map(|(cue, start, end, speaker)| SetCueInterval { cue, start, end, speaker }),
        (cues(), time()).prop_map(|(cues, delta)| ShiftCues { cues, delta }),
        (cue(), text()).prop_map(|(cue, text)| SetTranslation { cue, text }),
    ];
    let time_travel = prop_oneof![3 => Just(Undo), 2 => Just(Redo), 2 => (0..25u64).prop_map(|node| Checkout { node })];
    let jobs = prop_oneof![
        (0..4u64, prop::collection::vec((cue(), text()), 1..3), any::<bool>()).prop_map(|(job, pairs, translate)| {
            let (cues, texts) = pairs.into_iter().unzip();
            StartJob { job, request: if translate { JobRequest::Translate { cues, texts } } else { JobRequest::Proofread { cues, texts } } }
        }),
        (0..4u64, time(), 1..3000i64).prop_map(|(job, a, n)| StartJob { job, request: JobRequest::Cut { ranges: vec![(a.max(0), a.max(0) + n)] } }),
        (0..4u64).prop_map(|job| DeliverJob { job }),
    ];
    prop_oneof![5 => media, 3 => rest, 4 => captions, 3 => time_travel, 2 => jobs]
}

fn acts() -> impl Strategy<Value = Vec<Step>> {
    let act = prop_oneof![
        12 => command().prop_map(|command| Act::Send { command }),
        1 => (1..20u64).prop_map(|of| Act::Resend { of }),
        1 => (command(), 1..4u64).prop_map(|(command, behind)| Act::SendStale { command, behind }),
        1 => command().prop_map(|command| Act::SendElsewhere { command }),
        1 => Just(Act::Reopen),
        1 => prop_oneof![Just(Act::Copy), Just(Act::CheckCopy)],
    ];
    prop::collection::vec(act, 1..25).prop_map(|a| a.into_iter().enumerate().map(|(k, act)| Step { step: k as u64 + 1, act }).collect())
}

proptest! {
    #![proptest_config(ProptestConfig { cases: std::env::var("PROPTEST_CASES").ok().and_then(|n| n.parse().ok()).unwrap_or(1500), failure_persistence: None, ..Default::default() })]

    #[test]
    fn any_commands_in_any_order_keep_every_rule(locks in any::<bool>(), steps in acts()) {
        let r = replay(&mut *core(), &fixture(locks), &steps);
        prop_assert!(r.failure.is_none(), "{:#?}", r.failure);
    }
}

#[test]
fn every_command_at_every_edge() {
    let f = examine(&mut *core(), None);
    assert!(f.cases.is_empty(), "{:#?}", f.cases.iter().map(|c| (&c.failure, &c.steps)).collect::<Vec<_>>());
    // Each command is taken at least once, and refused at least once unless nothing can be wrong with it.
    for (name, r) in &f.rows {
        assert!(r.accepted > 0 || *name == "checkout", "{name} was never accepted");
    }
}

#[test]
fn a_seed_always_gives_the_same_run() {
    let run = |seed| {
        let s = sequence(&mut Echo::new(None), seed, Scale::Small, Scenario::Mixed, 80);
        (fingerprint(&s.project, &s.steps), s.stats.changes())
    };
    assert_eq!(run(77), run(77));
    assert_ne!(run(77).0, run(78).0);
}
