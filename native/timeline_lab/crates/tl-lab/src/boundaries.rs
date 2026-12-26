//! First tier: every command by itself, on and beside every edge there is.
//!
//! One small project holds each kind of object once or twice. A command is
//! sent with every time at which something begins or ends, and one
//! millisecond to either side; with locked, missing and repeated objects; and
//! with sizes around each limit. What was accepted is undone, done again and
//! left by a jump to the start, so that all inputs meet the same project.

use crate::case::*;
use crate::project_gen::{Scale, Scenario};
use crate::runner::{replay, Progress, Session};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write;
use std::sync::Arc;
use tl_contract::command::{JobRequest, LaneKind};
use tl_contract::Command::*;
use tl_contract::*;

/// Commands before the one that is examined, and that one.
type Input = (Vec<Act>, Command);

pub const NOBODY: &str = "no-such-object";

#[derive(Default)]
pub struct Row {
    pub inputs: u64,
    pub accepted: u64,
    pub refused: u64,
    /// The contract leaves the answer open; the core is not asked.
    pub open: u64,
    pub failed: u64,
    pub reasons: BTreeMap<String, u64>,
}

pub struct Findings {
    pub rows: BTreeMap<&'static str, Row>,
    pub cases: Vec<Case>,
    /// Changes in all, with undo, redo and the jump back.
    pub changes: u64,
}

pub fn examine(core: &mut dyn TimelineCore, only: Option<&str>) -> Findings {
    let mut out = Findings { rows: BTreeMap::new(), cases: vec![], changes: 0 };
    let mut signatures = BTreeSet::new();
    let name = core.capabilities().core_name;
    for locks in [false, true] {
        let project = fixture(locks);
        let mut todo = inputs(&project);
        todo.retain(|(_, c)| only.is_none_or(|n| n == c.name()));
        // Few enough that the history stays short, and all of one command together.
        for part in todo.chunks(40) {
            let mut left = part;
            while !left.is_empty() {
                let done = session(core, &project, left, &mut out, &mut signatures, &name);
                left = &left[done..];
            }
        }
    }
    out
}

/// Runs inputs until one fails; returns how many were taken.
fn session(core: &mut dyn TimelineCore, project: &Project, inputs: &[Input], out: &mut Findings, seen: &mut BTreeSet<String>, name: &str) -> usize {
    let mut steps: Vec<Step> = vec![];
    let mut n = 0;
    let mut s = Session::open(core, project).unwrap_or_else(|f| panic!("the project of the boundary tests does not open: {f:?}"));
    for (k, (before, command)) in inputs.iter().enumerate() {
        let from = steps.len();
        let mut failure = None;
        let mut answer = None;
        let mut moved = false;
        let again = [Act::Send { command: Undo }, Act::Send { command: Redo }, Act::Send { command: Checkout { node: 0 } }];
        let reasons = s.stats.refusals.clone();
        for act in before.iter().cloned().chain([Act::Send { command: command.clone() }]).chain(again) {
            let examined = steps.len() - from == before.len();
            let follows = steps.len() - from > before.len();
            if follows && !(moved && (answer == Some("accepted") || matches!(act, Act::Send { command: Checkout { .. } }))) {
                continue;
            }
            n += 1;
            let step = Step { step: n, act };
            let result = s.run(&step);
            steps.push(step);
            match result {
                Ok(p) => {
                    moved |= matches!(p, Progress::Changed);
                    if examined {
                        answer = Some(match p { Progress::Changed => "accepted", Progress::Unchanged if command.is_silent() => "accepted", Progress::Unchanged => "refused", Progress::Skipped => "open" });
                    }
                }
                Err(f) => {
                    failure = Some(*f);
                    break;
                }
            }
        }
        let row = out.rows.entry(command.name()).or_default();
        row.inputs += 1;
        let mut why_not = false;
        for (reason, count) in &s.stats.refusals {
            if let (Some(why), true) = (reason.strip_prefix(&format!("{}:", command.name())), *count > reasons.get(reason).copied().unwrap_or(0)) {
                *row.reasons.entry(why.into()).or_default() += 1;
                why_not = true;
            }
        }
        match answer {
            Some("open") => row.open += 1,
            Some(_) if why_not => row.refused += 1,
            Some(_) => row.accepted += 1,
            None => {}
        }
        if let Some(f) = failure {
            row.failed += 1;
            out.changes += s.stats.changes();
            drop(s);
            if seen.insert(f.signature.clone()) {
                out.cases.push(case(core, project, &steps[from..], &steps, f, name));
            }
            return k + 1;
        }
    }
    let end = Step { step: n + 1, act: Act::Reopen };
    let last = s.run(&end);
    out.changes += s.stats.changes();
    if let Err(f) = last {
        steps.push(end);
        drop(s);
        if seen.insert(f.signature.clone()) {
            out.cases.push(case(core, project, &steps, &steps, *f, name));
        }
    }
    inputs.len()
}

/// The input by itself if that fails as well, else everything before it.
fn case(core: &mut dyn TimelineCore, project: &Project, short: &[Step], long: &[Step], f: Failure, name: &str) -> Case {
    let alone = replay(core, project, short).failure.filter(|g| g.signature == f.signature);
    let (steps, failure) = match alone { Some(g) => (short, g), None => (long, f) };
    Case { format: FORMAT.into(), core: name.into(), seed: 0, scale: Scale::Tiny, scenario: Scenario::Mixed, failure: Some(failure), shortened_from: None, note: Some("boundary test".into()), project: project.clone(), steps: steps.to_vec() }
}

pub fn table(f: &Findings) -> String {
    let mut t = String::from("| command | inputs | accepted | refused | left open | failed | reasons for refusing |\n|---|--:|--:|--:|--:|--:|---|\n");
    let mut sum = Row::default();
    for (name, r) in &f.rows {
        let why: Vec<String> = r.reasons.iter().map(|(k, n)| format!("{k} {n}")).collect();
        let _ = writeln!(t, "| {name} | {} | {} | {} | {} | {} | {} |", r.inputs, r.accepted, r.refused, r.open, r.failed, why.join(", "));
        sum.inputs += r.inputs;
        sum.accepted += r.accepted;
        sum.refused += r.refused;
        sum.open += r.open;
        sum.failed += r.failed;
    }
    let _ = writeln!(t, "| **all {}** | {} | {} | {} | {} | {} | |", f.rows.len(), sum.inputs, sum.accepted, sum.refused, sum.open, sum.failed);
    let _ = writeln!(t, "\n{} changes with undo, redo and the jump back; {} kinds of failure", f.changes, f.cases.len());
    t
}

/// Every kind of object: touching clips of one file, a gap, another speed,
/// silent pictures, sound of its own, a file that is used to its end, timed and
/// untimed captions, translations of a machine and of a person, both keys.
pub fn fixture(locks: bool) -> Project {
    let clip = |id: &str, asset: &str, src: (Ms, Ms), at: (Ms, Ms), rate, sound: bool, keys: &[Ms]| VideoClip {
        id: id.into(), asset_id: asset.into(), source_in_ms: src.0, source_out_ms: src.1, timeline_in_ms: at.0, timeline_out_ms: at.1,
        rate_milli: rate, audio_enabled: sound, keys: keys.iter().map(|k| VideoKey { source_ms: *k, permille: 500 }).collect(),
    };
    let sound = |id: &str, asset: &str, src: Ms, at: (Ms, Ms)| AudioClip {
        id: id.into(), asset_id: asset.into(), source_in_ms: src, source_out_ms: src + at.1 - at.0, timeline_in_ms: at.0, timeline_out_ms: at.1,
        rate_milli: 1000, linked_video_clip_id: String::new(),
    };
    let lanes = [
        ("1", false, vec![
            clip("a1", "main", (1000, 5000), (0, 4000), 1000, true, &[1000, 3000]),
            clip("a2", "main", (5000, 7000), (4000, 6000), 1000, true, &[]),
            clip("a3", "short", (0, 3000), (7000, 9000), 1500, true, &[]),
        ]),
        ("2", false, vec![
            clip("b1", "silent", (0, 3000), (2000, 5000), 1000, false, &[]),
            clip("b2", "short", (3000, 5000), (9500, 11_500), 1000, true, &[]),
        ]),
        ("3", locks, vec![clip("c1", "main", (20_000, 22_000), (1000, 3000), 1000, true, &[])]),
    ];
    let mut p = Project {
        project_id: "lab-boundaries".into(), language: String::new(),
        assets: [("main", 60_000, true), ("short", 5000, true), ("silent", 20_000, false)].map(|(id, duration_ms, has_audio)| Asset { asset_id: id.into(), duration_ms, has_audio }).into(),
        video_tracks: vec![], audio_tracks: vec![], cues: vec![],
        locked_speakers: if locks { vec!["held".into()] } else { vec![] },
        ripple_off_speakers: if locks { vec!["still".into()] } else { vec![] },
    };
    for (n, locked, clips) in lanes {
        let sounds = clips.iter().filter(|c| c.audio_enabled).map(|c| AudioClip {
            id: format!("{}-sound", c.id), asset_id: c.asset_id.clone(), source_in_ms: c.source_in_ms, source_out_ms: c.source_out_ms,
            timeline_in_ms: c.timeline_in_ms, timeline_out_ms: c.timeline_out_ms, rate_milli: c.rate_milli, linked_video_clip_id: c.id.clone(),
        }).collect();
        p.video_tracks.push(VideoTrack { id: format!("V{n}"), locked, clips });
        p.audio_tracks.push(AudioTrack { id: format!("A{n}"), locked, linked_video_track_id: format!("V{n}"), clips: sounds, gain_keys: vec![] });
    }
    let own = |id: &str, locked, clips, gain: &[Ms]| AudioTrack {
        id: id.into(), locked, linked_video_track_id: String::new(), clips, gain_keys: gain.iter().map(|t| GainKey { time_ms: *t, centi_db: -300 }).collect(),
    };
    p.audio_tracks.push(own("A4", false, vec![sound("o1", "main", 30_000, (500, 2500)), sound("o2", "main", 32_000, (2500, 3500)), sound("o3", "short", 4000, (12_000, 13_000))], &[1000, 5000]));
    p.audio_tracks.push(own("A5", locks, vec![sound("p1", "main", 40_000, (3000, 3500))], &[]));
    let cue = |id: &str, speaker: &str, at: (Ms, Ms), words: &[(&str, Ms, Ms)], text: &str, translation: &str, typed| {
        let mut place = 0;
        let words = words.iter().map(|(w, a, b)| {
            let from = place;
            place += w.chars().count();
            Word { text: (*w).into(), char_start: from, char_end: place, start_ms: *a, end_ms: *b }
        }).collect();
        Arc::new(Cue { id: id.into(), start_ms: at.0, end_ms: at.1, text: text.into(), speaker_id: speaker.into(), manual_text: false, words, translation: translation.into(), manual_translation: typed })
    };
    p.cues = vec![
        cue("q1", "one", (200, 1800), &[("甲乙", 200, 700), ("丙", 700, 1200), ("丁戊", 1300, 1800)], "甲乙丙丁戊", "", false),
        cue("q2", "one", (1800, 3900), &[("己", 1900, 2600), ("庚辛", 3000, 3900)], "己庚辛", "ta", false),
        cue("q3", "one", (7200, 8800), &[], "壬癸子", "", false),
        cue("r1", "two", (1500, 4500), &[("丑", 1500, 2500), ("寅卯", 2500, 3500), ("辰", 3500, 4500)], "丑寅卯辰", "tb", true),
        cue("r2", "two", (5000, 5900), &[("巳", 5000, 5400), ("午", 5500, 5900)], "巳午", "", false),
        cue("h1", "held", (3500, 5500), &[("未", 3500, 4500), ("申", 4500, 5500)], "未申", "", false),
        cue("s1", "still", (4200, 4700), &[], "酉戌", "", false),
    ];
    p.normalize();
    p
}

fn sel(video: &[&str], audio: &[&str], cues: &[&str], alone: bool) -> Selection {
    let own = |x: &[&str]| x.iter().map(|s| s.to_string()).collect();
    Selection { video: own(video), audio: own(audio), cues: own(cues), alone }
}

/// Each edge and its two neighbours.
fn around(edges: impl IntoIterator<Item = Ms>) -> Vec<Ms> {
    edges.into_iter().flat_map(|t| [t - 1, t, t + 1]).collect::<BTreeSet<_>>().into_iter().collect()
}

fn inputs(p: &Project) -> Vec<Input> {
    let id = |s: &str| s.to_string();
    let clips: Vec<(&VideoTrack, &VideoClip)> = p.video_tracks.iter().flat_map(|t| t.clips.iter().map(move |c| (t, c))).collect();
    let sounds: Vec<(&AudioTrack, &AudioClip)> = p.audio_tracks.iter().flat_map(|t| t.clips.iter().map(move |c| (t, c))).collect();
    let media = clips.iter().flat_map(|(_, c)| [c.timeline_in_ms, c.timeline_out_ms]).chain(sounds.iter().flat_map(|(_, c)| [c.timeline_in_ms, c.timeline_out_ms]));
    let spoken = p.cues.iter().flat_map(|c| [c.start_ms, c.end_ms].into_iter().chain(c.words.iter().flat_map(|w| [w.start_ms, w.end_ms])));
    let everywhere = around(media.chain(spoken).chain([0, p.duration_ms() + 5000]));
    let mut all: Vec<Input> = vec![];
    let mut add = |c: Command| all.push((vec![], c));

    for &at in &everywhere {
        add(RippleStart { at, track: None });
        add(RippleEnd { at, track: None });
        add(SplitAt { at });
    }
    let lanes = p.video_tracks.iter().map(|t| (t.id.clone(), t.clips.iter().flat_map(|c| [c.timeline_in_ms, c.timeline_out_ms]).collect::<Vec<_>>()))
        .chain(p.audio_tracks.iter().map(|t| (t.id.clone(), t.clips.iter().flat_map(|c| [c.timeline_in_ms, c.timeline_out_ms]).collect())));
    for (lane, edges) in lanes {
        for at in around(edges) {
            add(RippleStart { at, track: Some(lane.clone()) });
            add(RippleEnd { at, track: Some(lane.clone()) });
        }
    }
    for (t, c) in &clips {
        let (a, b) = (c.timeline_in_ms, c.timeline_out_ms);
        let (track, clip) = (t.id.clone(), c.id.clone());
        let named = |f: &dyn Fn(Id, Id) -> Command| f(track.clone(), clip.clone());
        for at in around([a, b, (a + b) / 2]) {
            add(named(&|track, clip| SplitClip { track, clip, at }));
        }
        // How far the file reaches to both sides, at the speed of the clip.
        let whole = p.asset(&c.asset_id).unwrap().duration_ms;
        let reach = (a - c.source_in_ms * 1000 / c.rate_milli, b + (whole - c.source_out_ms) * 1000 / c.rate_milli);
        for start in around([a, b, reach.0, 0]) {
            add(named(&|track, clip| TrimClip { track, clip, start, end: b }));
        }
        for end in around([a, b, reach.1]) {
            add(named(&|track, clip| TrimClip { track, clip, start: a, end }));
        }
        add(named(&|track, clip| TrimClip { track, clip, start: a + 100, end: b - 100 }));
        for start in around([0, a, 2000, 6000, 7000 - (b - a), 9000, 13_000]) {
            add(named(&|track, clip| MoveClips { track, clip, start, also: vec![] }));
        }
        for rate_milli in [0, 1, 249, 250, 999, 1000, 1001, 1500, 3999, 4000, 8000, 16_000, -1000] {
            add(named(&|track, clip| SetRate { track, clip, rate_milli }));
        }
        add(named(&|track, clip| DetachAudio { track, clip }));
        for source_ms in around([c.source_in_ms, c.source_out_ms, 0, whole]).into_iter().chain([1000, 2999, 3000, 3001]) {
            for permille in [-1, 0, 1000, 1001] {
                add(named(&|track, clip| SetVideoKey { track, clip, source_ms, permille }));
            }
            add(named(&|track, clip| DeleteVideoKey { track, clip, source_ms }));
        }
        for to in p.video_tracks.iter().map(|t| t.id.clone()).chain([id(NOBODY)]) {
            for start in [-1, 0, a, 6000, 15_000] {
                add(MoveToTrack { from: track.clone(), to: to.clone(), clips: vec![clip.clone()], start });
            }
        }
    }
    add(MoveClips { track: id("V1"), clip: id("a1"), start: 20_000, also: vec![id("a2")] });
    add(MoveClips { track: id("V1"), clip: id("a2"), start: 5000, also: vec![id("a1"), id("a3")] });
    add(MoveClips { track: id("V1"), clip: id("a1"), start: 20_000, also: vec![id(NOBODY)] });
    add(MoveToTrack { from: id("V1"), to: id("V2"), clips: vec![id("a1"), id("a2")], start: 20_000 });
    add(MoveToTrack { from: id("V1"), to: id("V2"), clips: vec![id("a1"), id(NOBODY)], start: 20_000 });
    add(MoveToTrack { from: id("V1"), to: id("V2"), clips: vec![], start: 20_000 });
    for (t, c) in &sounds {
        for at in around([c.timeline_in_ms, c.timeline_out_ms, (c.timeline_in_ms + c.timeline_out_ms) / 2]) {
            add(SplitAudio { track: t.id.clone(), clip: c.id.clone(), at });
        }
    }

    let selections = [
        sel(&["a1"], &[], &[], false), sel(&["a1"], &[], &[], true), sel(&[], &["a1-sound"], &[], false), sel(&[], &["a1-sound"], &[], true),
        sel(&["b1"], &[], &[], false), sel(&[], &["o1"], &[], false), sel(&[], &["o1", "o2"], &[], false), sel(&[], &[], &["q1"], false),
        sel(&["a1", "a2", "a3"], &[], &[], false), sel(&["a2", "b1"], &["o2"], &["q2", "r1"], false), sel(&["c1"], &[], &[], false),
        sel(&[], &["p1"], &[], false), sel(&[], &[], &["h1"], false), sel(&["a1", "c1"], &[], &[], false), sel(&["a1"], &[], &["h1"], false),
        sel(&[], &[], &[], false), sel(&[NOBODY], &[], &[], false), sel(&["a1", NOBODY], &[], &[], false), sel(&[], &["o1", NOBODY], &[], false),
        sel(&[], &[], &["q1", NOBODY], false), sel(&["a3", "b2"], &["o3"], &["q3"], false),
    ];
    for s in &selections {
        add(DeleteSelection { selection: s.clone() });
        for delta in [-20_000, -501, -500, -201, -200, -1, 0, 1, 1000, 1001, 7000, 30_000] {
            add(MoveSelection { selection: s.clone(), delta });
            add(CopySelection { selection: s.clone(), delta });
        }
        add(ClipboardCopy { selection: s.clone() });
    }

    let spots = [(0, 1), (-5, 1), (0, 0), (5, 4), (0, 4000), (3999, 4000), (3999, 4001), (4000, 6000), (6000, 7000), (5999, 7001), (700, 1200), (699, 1201), (1200, 1300), (2500, 2500), (8998, 9000), (0, 14_000), (13_999, 20_000), (14_000, 20_000)];
    for (a, b) in spots {
        for independent_audio in [false, true] {
            add(RippleRanges { ranges: vec![(a, b)], independent_audio });
        }
    }
    for ranges in [vec![], vec![(100, 200), (150, 300)], vec![(100, 200), (200, 300)], vec![(300, 400), (100, 200)], vec![(100, 200), (100, 200)], vec![(100, 5000), (200, 300)]] {
        add(RippleRanges { ranges, independent_audio: false });
    }

    for a in &p.assets {
        let used = clips.iter().filter(|(_, c)| c.asset_id == a.asset_id).map(|(_, c)| c.source_out_ms).chain(sounds.iter().filter(|(_, c)| c.asset_id == a.asset_id).map(|(_, c)| c.source_out_ms)).max().unwrap();
        for duration_ms in around([0, used, a.duration_ms]) {
            add(RelinkAsset { asset: a.asset_id.clone(), duration_ms });
        }
    }
    add(RelinkAsset { asset: id(NOBODY), duration_ms: 1000 });
    for locked in [false, true] {
        for t in p.video_tracks.iter().map(|t| &t.id).chain([&id(NOBODY)]) {
            add(SetTrackLock { lane: LaneKind::Video, track: t.clone(), locked });
        }
        for t in p.audio_tracks.iter().map(|t| &t.id).chain([&id(NOBODY)]) {
            add(SetTrackLock { lane: LaneKind::Audio, track: t.clone(), locked });
        }
        for speaker in ["one", "two", "held", "still"] {
            add(SetSpeakerLock { speaker: id(speaker), locked });
            add(SetCaptionRipple { speaker: id(speaker), follows: locked });
        }
    }
    for t in p.audio_tracks.iter().map(|t| &t.id) {
        for time_ms in around([0, 1000, 5000, p.duration_ms()]) {
            for centi_db in [GAIN_LIMITS.0 - 1, GAIN_LIMITS.0, 0, GAIN_LIMITS.1, GAIN_LIMITS.1 + 1] {
                add(SetGainKey { track: t.clone(), time_ms, centi_db });
            }
            add(DeleteGainKey { track: t.clone(), time_ms });
        }
    }

    for c in &p.cues {
        let n = c.text.chars().count();
        for at in around([c.start_ms, c.end_ms, (c.start_ms + c.end_ms) / 2].into_iter().chain(c.words.iter().flat_map(|w| [w.start_ms, w.end_ms]))) {
            for chars in 0..=n + 1 {
                add(SplitCue { cue: c.id.clone(), at, chars });
            }
        }
        add(DeleteCues { cues: vec![c.id.clone()] });
        for word in 0..=c.words.len() {
            for text in ["", " ", "亥", "亥天地", &c.text] {
                add(EditWord { cue: c.id.clone(), word, text: text.into() });
            }
        }
        for (start, end) in [(c.start_ms, c.end_ms), (c.start_ms - 1, c.end_ms), (c.start_ms, c.end_ms + 1), (c.start_ms + 1, c.end_ms - 1), (-1, c.end_ms), (0, 1), (5, 5), (6, 5), (30_000, 31_000)] {
            for speaker in ["one", "two", "held", "still"] {
                add(SetCueInterval { cue: c.id.clone(), start, end, speaker: id(speaker) });
            }
        }
        for delta in around([0, -c.start_ms, 500, 40_000]) {
            add(ShiftCues { cues: vec![c.id.clone()], delta });
        }
        for text in ["", "  ", "x", "ta", "tb", " a \n\n b ", "一行\n二行"] {
            add(SetTranslation { cue: c.id.clone(), text: text.into() });
        }
    }
    for cues in [&["q1", "q2"][..], &["q2", "q1"], &["q1", "q2", "q3"], &["q1", "q3"], &["q1", "r1"], &["q1"], &[], &["q1", "q1"], &["q1", NOBODY], &["r1", "r2"], &["h1", "r1"], &["s1", "r2"]] {
        let cues: Vec<Id> = cues.iter().map(|c| id(c)).collect();
        add(MergeCues { cues: cues.clone() });
        add(DeleteCues { cues: cues.clone() });
        for delta in [-1500, -200, 200] {
            add(ShiftCues { cues: cues.clone(), delta });
        }
    }
    add(SplitCue { cue: id(NOBODY), at: 1000, chars: 1 });
    add(EditWord { cue: id(NOBODY), word: 0, text: id("亥") });
    add(SetTranslation { cue: id(NOBODY), text: id("x") });
    for (start, end) in [(0, 1), (0, 0), (5, 4), (-1, 100), (1800, 3900), (6000, 7000), (13_000, 13_500), (90_000, 90_100)] {
        for speaker in ["one", "held", "still"] {
            for text in ["", "  ", "天", "天地玄黃"] {
                add(AddCue { start, end, text: id(text), speaker: id(speaker) });
            }
        }
    }
    add(Undo);
    add(Redo);
    add(Checkout { node: 0 });

    // What needs something to have happened before.
    let send = |command: Command| Act::Send { command };
    let mut after = |before: Vec<Command>, c: Command| all.push((before.into_iter().map(send).collect(), c));
    after(vec![], ClipboardPaste { at: 0 });
    for s in &selections {
        for at in [-1, 0, 1, 6000, 13_000, 13_001, 20_000] {
            after(vec![ClipboardCopy { selection: s.clone() }], ClipboardPaste { at });
        }
        after(vec![ClipboardCopy { selection: s.clone() }, DeleteSelection { selection: s.clone() }], ClipboardPaste { at: 20_000 });
    }
    let jobs = [
        JobRequest::Translate { cues: vec![id("q1"), id("q2")], texts: vec![id("m1"), id("m2")] },
        JobRequest::Translate { cues: vec![id("r1"), id("h1")], texts: vec![id("m1"), id("m2")] },
        JobRequest::Proofread { cues: vec![id("q1")], texts: vec![id("甲乙丙丁己")] },
        JobRequest::Proofread { cues: vec![id("q1"), id("h1")], texts: vec![id("甲乙丙丁戊"), id("未酉")] },
        JobRequest::Cut { ranges: vec![(700, 1200)] },
        JobRequest::Cut { ranges: vec![(0, 4000), (7000, 9000)] },
    ];
    let meanwhile = [
        vec![], vec![SetTranslation { cue: id("q1"), text: id("typed") }], vec![EditWord { cue: id("q1"), word: 0, text: id("亥") }],
        vec![DeleteCues { cues: vec![id("q1")] }], vec![SetSpeakerLock { speaker: id("one"), locked: true }, SetSpeakerLock { speaker: id("one"), locked: false }],
        vec![SplitCue { cue: id("q1"), at: 1200, chars: 3 }], vec![RippleStart { at: 500, track: None }], vec![ShiftCues { cues: vec![id("q1")], delta: 10 }],
        vec![SplitAt { at: 3000 }, Undo], vec![MergeCues { cues: vec![id("q1"), id("q2")] }],
    ];
    let mut n = 1;
    for request in &jobs {
        for between in &meanwhile {
            // Job names must be new in the whole session.
            let mut before = vec![StartJob { job: n, request: request.clone() }];
            before.extend(between.iter().cloned());
            after(before.clone(), DeliverJob { job: n });
            before[0] = StartJob { job: n + 1, request: request.clone() };
            before.push(DeliverJob { job: n + 1 });
            after(before, DeliverJob { job: n + 1 });
            n += 2;
        }
        after(vec![], StartJob { job: n, request: request.clone() });
        n += 1;
    }
    after(vec![], DeliverJob { job: 9999 });
    after(vec![SplitAt { at: 3000 }], Undo);
    after(vec![SplitAt { at: 3000 }, Undo], Redo);
    after(vec![SplitAt { at: 3000 }, Undo, SplitAt { at: 3001 }], Redo);
    after(vec![SplitAt { at: 3000 }, Undo], Undo);
    after(vec![SplitAt { at: 3000 }, Checkout { node: 0 }], Redo);
    all.sort_by_key(|(_, c)| c.name());
    all
}
