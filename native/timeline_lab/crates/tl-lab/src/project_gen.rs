//! Starting projects of different sizes and shapes.

use crate::rng::Rng;
use serde::{Deserialize, Serialize};
use std::sync::{Arc, LazyLock};
use tl_contract::*;

/// Characters that the shipping word aligner treats as themselves: no
/// punctuation, no pronouns, nothing that script conversion would change.
pub static CHARS: LazyLock<Vec<char>> = LazyLock::new(|| include_str!("../data/chars.txt").trim().chars().collect());

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Scale {
    Tiny,
    Small,
    /// Few clips, captions around and above 64: from there on the shipping core
    /// keeps them in a tree and takes other ways through many edits.
    Dense,
    Medium,
    Large,
    Huge,
}

impl Scale {
    pub const ALL: [Scale; 6] = [Scale::Tiny, Scale::Small, Scale::Dense, Scale::Medium, Scale::Large, Scale::Huge];

    pub fn name(self) -> &'static str {
        match self {
            Scale::Tiny => "tiny",
            Scale::Small => "small",
            Scale::Dense => "dense",
            Scale::Medium => "medium",
            Scale::Large => "large",
            Scale::Huge => "huge",
        }
    }

    pub fn parse(s: &str) -> Option<Scale> {
        Scale::ALL.into_iter().find(|x| x.name() == s)
    }

    /// (picture lanes, clips a lane, own-sound lanes, sounds a lane, captions, speakers)
    fn shape(self, r: &mut Rng) -> (usize, usize, usize, usize, usize, usize) {
        let mut n = |a, b| r.between(a, b) as usize;
        match self {
            Scale::Tiny => (n(1, 2), n(1, 3), n(0, 1), n(1, 2), n(0, 4), n(1, 2)),
            Scale::Small => (n(1, 3), n(3, 8), n(0, 2), n(1, 4), n(5, 24), n(1, 3)),
            Scale::Dense => (n(1, 3), n(2, 8), n(0, 2), n(1, 4), n(60, 110), n(1, 4)),
            Scale::Medium => (n(2, 4), n(15, 40), n(1, 2), n(5, 20), n(80, 240), n(2, 4)),
            Scale::Large => (n(3, 5), n(80, 160), n(1, 3), n(30, 80), n(1200, 2400), n(3, 6)),
            Scale::Huge => (n(4, 6), n(250, 400), n(2, 4), n(100, 200), n(8000, 12000), n(4, 8)),
        }
    }
}

/// Which corners of the contract a run looks at.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Scenario {
    Mixed,
    /// Q, W and range removal through words, gaps and joined clips.
    Ripple,
    Captions,
    /// Locked lanes and speakers, linked and released sound.
    Locks,
    /// Clips at other speeds than 1x.
    Rates,
    /// Undo, redo, jumps between branches, reopening.
    Branches,
    /// Results that come back after the project moved on.
    Jobs,
    /// Copy, paste, moves across lanes, lanes that empty and come back.
    Lanes,
    /// Captions as people have them: punctuation, spaces, English, repeated
    /// characters, emoji and combining accents.
    Texts,
}

/// What captions are made of.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Style {
    /// Distinct characters, all of them timed.
    Plain,
    Chinese,
    English,
}

const ENGLISH: &[&str] = &["hello", "my", "dear", "friend", "welcome", "back", "home", "we", "never", "said", "it's", "a", "small", "world", "the", "Sun", "rises", "2026", "again", "don't", "café", "and", "so", "on", "to", "you"];
const CHINESE: &str = "你好朋友欢迎来到世界我们今天说的话不会忘记一个人走路看见太阳再次升起谢谢大家";
/// Not to be taken apart. The application keeps them in the word before.
const SIGNS: &[&str] = &["👍", "👨\u{200d}👩\u{200d}👧", "🇹🇼", "e\u{301}", "❤\u{fe0f}"];

impl Style {
    pub fn word(self, r: &mut Rng) -> String {
        match self {
            Style::Plain => { let n = r.between(1, 3) as usize; distinct(r, n).into_iter().collect() }
            Style::English => ENGLISH[r.below(ENGLISH.len())].into(),
            Style::Chinese => { let all: Vec<char> = CHINESE.chars().collect(); (0..r.between(1, 3)).map(|_| all[r.below(all.len())]).collect() }
        }
    }

    /// Words with what stands before each of them, and the end.
    pub fn sentence(self, r: &mut Rng, words: usize) -> (Vec<(String, String)>, String) {
        let mut out = vec![];
        for k in 0..words {
            let gap = match self {
                Style::Plain => "",
                Style::English if k == 0 => "",
                Style::English => *r.pick(&[" ", " ", " ", " ", ", ", ". "]).unwrap(),
                Style::Chinese if k == 0 => "",
                Style::Chinese => *r.pick(&["", "", "", "", "，", "。", "、", " "]).unwrap(),
            }.to_string();
            let mut word = self.word(r);
            if self != Style::Plain && r.chance(4) {
                word += r.pick(SIGNS).unwrap();
            }
            out.push((gap, word));
        }
        let end = match self { Style::Plain => "", Style::English => *r.pick(&["", ".", "!", "..."]).unwrap(), Style::Chinese => *r.pick(&["", "。", "！", "？"]).unwrap() };
        (out, end.to_string())
    }
}

impl Scenario {
    pub const ALL: [Scenario; 9] = [
        Scenario::Mixed, Scenario::Ripple, Scenario::Captions, Scenario::Locks,
        Scenario::Rates, Scenario::Branches, Scenario::Jobs, Scenario::Lanes, Scenario::Texts,
    ];

    pub fn name(self) -> &'static str {
        match self {
            Scenario::Mixed => "mixed",
            Scenario::Ripple => "ripple",
            Scenario::Captions => "captions",
            Scenario::Locks => "locks",
            Scenario::Rates => "rates",
            Scenario::Branches => "branches",
            Scenario::Jobs => "jobs",
            Scenario::Lanes => "lanes",
            Scenario::Texts => "texts",
        }
    }

    pub fn parse(s: &str) -> Option<Scenario> {
        Scenario::ALL.into_iter().find(|x| x.name() == s)
    }
}

pub const LONG_MAIN: Ms = 36_000_000;

pub fn text(r: &mut Rng, n: usize) -> String {
    (0..n).map(|_| CHARS[r.below(CHARS.len())]).collect()
}

/// `long_main`: the first file is far longer than any timeline of the run.
pub fn project(r: &mut Rng, scale: Scale, scenario: Scenario, long_main: bool) -> Project {
    let (lanes, per_lane, own_lanes, per_own, cues, speakers) = scale.shape(r);
    let assets: Vec<Asset> = (0..r.between(1, 4) as usize).map(|k| Asset {
        asset_id: format!("asset-{k}"),
        duration_ms: match r.below(4) { _ if k == 0 && long_main => LONG_MAIN, 0 => r.between(1, 60) * 1000, 1 => r.between(600, 5000), _ => r.between(20_000, 7_200_000) },
        has_audio: k == 0 || r.chance(75),
    }).collect();
    let rates = matches!(scenario, Scenario::Rates) || (scenario == Scenario::Mixed && r.chance(25));
    let style = match scenario { Scenario::Texts if r.chance(50) => Style::English, Scenario::Texts => Style::Chinese, _ => Style::Plain };
    let mut p = Project {
        project_id: format!("lab-{:08x}", r.next() as u32),
        language: match style { Style::Plain => "", Style::Chinese => "zh", Style::English => "en" }.into(),
        assets, video_tracks: vec![], audio_tracks: vec![], cues: vec![],
        locked_speakers: vec![], ripple_off_speakers: vec![],
    };
    let touching = r.chance(50);
    let mut serial = 0;
    for v in 0..lanes {
        let mut at = if r.chance(50) { 0 } else { r.between(0, 4000) };
        let (mut clips, mut sounds) = (vec![], vec![]);
        for _ in 0..per_lane {
            let a = &p.assets[r.below(p.assets.len())];
            let rate = if rates && r.chance(60) { *r.pick(&[500, 750, 900, 1001, 1250, 1500, 2000, 3000, 333, 8000]).unwrap() } else { 1000 };
            let (s0, s1) = source_range(r, a.duration_ms, scale);
            let length = (tl_model::piece::round_div((s1 - s0) as i128 * 1000, rate as i128) as Ms).max(1);
            if (s1 - s0) * 1000 > length * rate + invariants::rate_tolerance(rate) * 1000 || (s1 - s0) * 1000 < length * rate - invariants::rate_tolerance(rate) * 1000 {
                continue; // too short to be shown at this speed
            }
            serial += 1;
            let id = format!("clip-{serial}");
            let audible = a.has_audio && !r.chance(8);
            if audible {
                sounds.push(AudioClip {
                    id: format!("snd-{serial}"), asset_id: a.asset_id.clone(), source_in_ms: s0, source_out_ms: s1,
                    timeline_in_ms: at, timeline_out_ms: at + length, rate_milli: rate, linked_video_clip_id: id.clone(),
                });
            }
            let mut keys: Vec<VideoKey> = (0..if r.chance(15) { r.between(1, 3) } else { 0 })
                .map(|_| VideoKey { source_ms: r.between(0, a.duration_ms), permille: r.between(0, 1000) }).collect();
            keys.sort_by_key(|k| k.source_ms);
            keys.dedup_by_key(|k| k.source_ms);
            clips.push(VideoClip {
                id, asset_id: a.asset_id.clone(), source_in_ms: s0, source_out_ms: s1, timeline_in_ms: at,
                timeline_out_ms: at + length, rate_milli: rate, audio_enabled: audible || !a.has_audio, keys,
            });
            at += length + if touching || r.chance(60) { 0 } else { r.between(1, 3000) };
        }
        let locked = scenario == Scenario::Locks && r.chance(30);
        p.video_tracks.push(VideoTrack { id: format!("V{}", v + 1), locked, clips });
        p.audio_tracks.push(AudioTrack {
            id: format!("A{}", v + 1), locked: locked || (scenario == Scenario::Locks && r.chance(15)),
            linked_video_track_id: format!("V{}", v + 1), clips: sounds, gain_keys: vec![],
        });
    }
    let sounding: Vec<Asset> = p.assets.iter().filter(|a| a.has_audio).cloned().collect();
    for k in 0..own_lanes {
        let mut at = r.between(0, 5000);
        let mut clips = vec![];
        for _ in 0..per_own {
            let a = r.pick(&sounding).unwrap().clone();
            let (s0, s1) = source_range(r, a.duration_ms, scale);
            serial += 1;
            clips.push(AudioClip {
                id: format!("own-{serial}"), asset_id: a.asset_id.clone(), source_in_ms: s0, source_out_ms: s1,
                timeline_in_ms: at, timeline_out_ms: at + s1 - s0, rate_milli: 1000, linked_video_clip_id: String::new(),
            });
            at += s1 - s0 + if r.chance(40) { 0 } else { r.between(1, 6000) };
        }
        let mut gain: Vec<GainKey> = (0..if r.chance(30) { r.between(1, 4) } else { 0 })
            .map(|_| GainKey { time_ms: r.between(0, at), centi_db: r.between(-30, 12) * 100 }).collect();
        gain.sort_by_key(|g| g.time_ms);
        gain.dedup_by_key(|g| g.time_ms);
        p.audio_tracks.push(AudioTrack {
            id: format!("A{}", lanes + k + 1), locked: scenario == Scenario::Locks && r.chance(25),
            linked_video_track_id: String::new(), clips, gain_keys: gain,
        });
    }
    let end = p.duration_ms().max(5000);
    let names: Vec<String> = (0..speakers).map(|k| format!("spk{k}")).collect();
    // Captions of one speaker follow each other; different speakers overlap.
    for (k, name) in names.iter().enumerate() {
        let n = cues / speakers + usize::from(k < cues % speakers);
        let room = (end / (n.max(1) as i64)).max(120);
        for i in 0..n {
            let base = room * i as i64;
            let start = base + r.between(0, room / 4);
            let stop = (start + r.between(60, 6000)).min(base + room).max(start + 60);
            serial += 1;
            p.cues.push(Arc::new(cue(r, style, format!("cue-{serial}"), start, stop, name)));
        }
    }
    if scenario == Scenario::Locks {
        p.locked_speakers = names.iter().filter(|_| r.chance(30)).cloned().collect();
    }
    if matches!(scenario, Scenario::Locks | Scenario::Ripple) {
        p.ripple_off_speakers = names.iter().filter(|_| r.chance(20)).cloned().collect();
    }
    p.normalize();
    p
}

fn source_range(r: &mut Rng, duration: Ms, scale: Scale) -> (Ms, Ms) {
    let longest = match scale { Scale::Tiny | Scale::Small | Scale::Dense => 20_000, _ => 8_000 };
    let whole = r.chance(10) && duration <= longest * 3;
    if whole {
        return (0, duration);
    }
    let length = r.between(1.max(duration.min(40)), duration.min(longest));
    let s0 = if r.chance(15) { 0 } else { r.between(0, duration - length) };
    (s0, s0 + length)
}

fn cue(r: &mut Rng, style: Style, id: String, start: Ms, end: Ms, speaker: &str) -> Cue {
    let words = r.between(1, 7) as usize;
    let (body, tail) = loop {
        let made = style.sentence(r, words);
        let all: String = made.0.iter().map(|w| w.1.as_str()).collect();
        if style != Style::Plain || all.chars().collect::<std::collections::HashSet<_>>().len() == all.chars().count() {
            break made;
        }
    };
    let mut out = Cue {
        id, start_ms: start, end_ms: end, text: body.iter().map(|(gap, w)| format!("{gap}{w}")).collect::<String>() + &tail,
        speaker_id: speaker.into(), manual_text: false, words: vec![], translation: String::new(), manual_translation: false,
    };
    if r.chance(30) {
        out.translation = if style == Style::Plain { format!("t{}", r.below(100_000)) } else {
            let (made, tail) = if r.chance(50) { Style::English } else { Style::Chinese }.sentence(r, 4);
            made.iter().map(|(gap, w)| format!("{gap}{w}")).collect::<String>() + &tail
        };
        out.manual_translation = r.chance(40);
    }
    // One in five captions has sentence time only.
    if r.chance(80) && end - start >= words as i64 * 4 {
        let share = (end - start) / words as i64;
        let mut at = 0;
        for (i, (gap, w)) in body.iter().enumerate() {
            let (skip, n) = (gap.chars().count(), w.chars().count());
            let a = start + share * i as i64 + if r.chance(50) { 0 } else { r.between(0, share / 4) };
            let b = start + share * (i as i64 + 1) - if r.chance(50) { 0 } else { r.between(0, share / 4) };
            out.words.push(Word { text: w.clone(), char_start: at + skip, char_end: at + skip + n, start_ms: a, end_ms: b });
            at += skip + n;
        }
    }
    out
}

pub fn distinct(r: &mut Rng, n: usize) -> Vec<char> {
    let mut out: Vec<char> = Vec::with_capacity(n);
    while out.len() < n {
        let c = CHARS[r.below(CHARS.len())];
        if !out.contains(&c) {
            out.push(c);
        }
    }
    out
}
