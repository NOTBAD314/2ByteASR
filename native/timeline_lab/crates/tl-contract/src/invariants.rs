//! Rules that must hold whatever the reference model says.
//!
//! These functions look only at what a core reported before and after one
//! command. They never call the model, so a mistake in the model cannot hide
//! a broken project, and a mistake here cannot be hidden by the model.

use crate::command::{Command, JobRequest, LaneKind};
use crate::*;
use std::collections::{HashMap, HashSet};

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Violation {
    pub rule: String,
    /// The first wrong field, e.g. `video_tracks[V1].clips[clip-3].source_out_ms`.
    pub field: String,
    pub detail: String,
}

fn bad(rule: &str, field: String, detail: String) -> Violation {
    Violation { rule: rule.into(), field, detail }
}

/// How far a rounded source span may be from `timeline span x rate`.
/// Each end is rounded to a whole millisecond by itself.
pub fn rate_tolerance(rate_milli: i64) -> Ms {
    if rate_milli == 1000 { 0 } else { 2 + rate_milli.div_euclid(1000) }
}

/// Everything that can be judged from one project alone.
pub fn check_project(p: &Project) -> Vec<Violation> {
    let mut out = Vec::new();
    let assets: HashMap<&str, &Asset> = p.assets.iter().map(|a| (a.asset_id.as_str(), a)).collect();
    unique(&mut out, "video_tracks", p.video_tracks.iter().map(|t| &t.id));
    unique(&mut out, "audio_tracks", p.audio_tracks.iter().map(|t| &t.id));
    let clips = p.video_tracks.iter().flat_map(|t| &t.clips).map(|c| &c.id).chain(p.audio_tracks.iter().flat_map(|t| &t.clips).map(|c| &c.id));
    unique(&mut out, "clips and cues", clips.chain(p.cues.iter().map(|c| &c.id)));

    let mut owners: HashMap<&str, (&str, &VideoClip)> = HashMap::new();
    for t in &p.video_tracks {
        for c in &t.clips {
            owners.insert(&c.id, (&t.id, c));
            let at = || format!("video_tracks[{}].clips[{}]", t.id, c.id);
            geometry(&mut out, &at, assets.get(c.asset_id.as_str()).copied(), &c.asset_id,
                     (c.source_in_ms, c.source_out_ms), (c.timeline_in_ms, c.timeline_out_ms), c.rate_milli);
            if c.keys.windows(2).any(|w| w[0].source_ms >= w[1].source_ms) {
                out.push(bad("keys_in_order", at() + ".keys", format!("{:?}", c.keys)));
            }
        }
    }
    let mut heard: HashSet<&str> = HashSet::new();
    for t in &p.audio_tracks {
        for c in &t.clips {
            let at = || format!("audio_tracks[{}].clips[{}]", t.id, c.id);
            geometry(&mut out, &at, assets.get(c.asset_id.as_str()).copied(), &c.asset_id,
                     (c.source_in_ms, c.source_out_ms), (c.timeline_in_ms, c.timeline_out_ms), c.rate_milli);
            if c.linked_video_clip_id.is_empty() {
                continue;
            }
            match owners.get(c.linked_video_clip_id.as_str()) {
                None => out.push(bad("linked_audio_has_owner", at() + ".linked_video_clip_id", c.linked_video_clip_id.clone())),
                Some((lane, v)) => {
                    if *lane != t.linked_video_track_id {
                        out.push(bad("linked_audio_on_paired_lane", at(), format!("owner on {lane}, lane follows {}", t.linked_video_track_id)));
                    }
                    let a = (&c.asset_id, c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms, c.rate_milli);
                    let b = (&v.asset_id, v.source_in_ms, v.source_out_ms, v.timeline_in_ms, v.timeline_out_ms, v.rate_milli);
                    if a != b {
                        out.push(bad("linked_audio_matches_picture", at(), format!("audio {a:?} picture {b:?}")));
                    }
                    if !heard.insert(&c.linked_video_clip_id) {
                        out.push(bad("one_linked_sound_per_clip", at(), c.linked_video_clip_id.clone()));
                    }
                }
            }
        }
        if t.gain_keys.windows(2).any(|w| w[0].time_ms >= w[1].time_ms) || t.gain_keys.iter().any(|k| k.time_ms < 0) {
            out.push(bad("keys_in_order", format!("audio_tracks[{}].gain_keys", t.id), format!("{:?}", t.gain_keys)));
        }
    }
    for c in &p.cues {
        let at = || format!("cues[{}]", c.id);
        if c.start_ms < 0 || c.end_ms <= c.start_ms {
            out.push(bad("cue_interval", at(), format!("[{}, {})", c.start_ms, c.end_ms)));
        }
        if c.text.trim().is_empty() {
            out.push(bad("cue_text", at() + ".text", "empty caption".into()));
        }
        words(&mut out, c, &at);
    }
    out
}

fn unique<'a>(out: &mut Vec<Violation>, kind: &str, ids: impl Iterator<Item = &'a Id>) {
    let mut seen = HashSet::new();
    for id in ids {
        if id.is_empty() || !seen.insert(id) {
            out.push(bad("unique_ids", kind.to_string(), format!("duplicate or empty id {id:?}")));
        }
    }
}

fn geometry(out: &mut Vec<Violation>, at: &dyn Fn() -> String, asset: Option<&Asset>, asset_id: &str,
            source: (Ms, Ms), time: (Ms, Ms), rate: i64) {
    let Some(asset) = asset else {
        out.push(bad("asset_exists", at() + ".asset_id", asset_id.to_string()));
        return;
    };
    if source.0 < 0 || source.1 <= source.0 || source.1 > asset.duration_ms {
        out.push(bad("source_inside_file", at() + ".source", format!("[{}, {}) of {} ms", source.0, source.1, asset.duration_ms)));
    }
    if time.0 < 0 || time.1 <= time.0 {
        out.push(bad("timeline_interval", at() + ".timeline", format!("[{}, {})", time.0, time.1)));
    }
    if rate <= 0 {
        out.push(bad("rate", at() + ".rate_milli", rate.to_string()));
        return;
    }
    let off = ((source.1 - source.0) * 1000 - (time.1 - time.0) * rate).abs();
    if off > rate_tolerance(rate) * 1000 {
        out.push(bad("rate_matches_span", at(), format!("source {} ms, timeline {} ms, rate {rate}/1000", source.1 - source.0, time.1 - time.0)));
    }
}

fn words(out: &mut Vec<Violation>, c: &Cue, at: &dyn Fn() -> String) {
    let chars: Vec<char> = c.text.chars().collect();
    let (mut last_char, mut last_start) = (0, Ms::MIN);
    for (i, w) in c.words.iter().enumerate() {
        let here = || format!("{}.words[{i}]", at());
        if w.char_start < last_char || w.char_end <= w.char_start || w.char_end > chars.len() {
            out.push(bad("word_index", here(), format!("[{}, {}) after {last_char} in {} characters", w.char_start, w.char_end, chars.len())));
            return;
        }
        let slice: String = chars[w.char_start..w.char_end].iter().collect();
        if slice != w.text {
            out.push(bad("word_text", here(), format!("{:?} but the caption reads {slice:?}", w.text)));
        }
        if w.start_ms < last_start || w.end_ms < w.start_ms || w.start_ms < 0 {
            out.push(bad("word_time", here(), format!("[{}, {}) after {last_start}", w.start_ms, w.end_ms)));
        }
        last_char = w.char_end;
        last_start = w.start_ms;
    }
}

/// Rules about what one accepted command may change.
/// `job`: the request behind a `DeliverJob`.
pub fn check_change(before: &Project, after: &Project, command: &Command, job: Option<&JobRequest>) -> Vec<Violation> {
    use Command::*;
    let mut out = crate::effects::check_effect(before, after, command, job);
    let history = matches!(command, Undo | Redo | Checkout { .. });
    if before.project_id != after.project_id {
        out.push(bad("project_identity", "project_id".into(), after.project_id.clone()));
    }
    if !history {
        locked_lanes(&mut out, before, after, command);
        for speaker in &before.locked_speakers {
            if !matches!(command, SetSpeakerLock { .. }) {
                same_cues(&mut out, "locked_captions", before, after, |c| &c.speaker_id == speaker);
            }
        }
        new_overlaps(&mut out, before, after);
    }
    match command {
        RippleStart { .. } | RippleEnd { .. } | RippleRanges { .. } => {
            for speaker in &before.ripple_off_speakers {
                same_cues(&mut out, "ripple_off_captions", before, after, |c| &c.speaker_id == speaker);
            }
            ripple_only_removes(&mut out, before, after);
        }
        SplitAt { .. } | SplitClip { .. } | SplitAudio { .. } => {
            same_cues(&mut out, "razor_keeps_captions", before, after, |_| true);
            razor_keeps_coverage(&mut out, before, after);
        }
        TrimClip { .. } | MoveClips { .. } | MoveToTrack { .. } | SetRate { .. } | RelinkAsset { .. }
        | DetachAudio { .. } | SetTrackLock { .. } | SetVideoKey { .. } | DeleteVideoKey { .. }
        | SetGainKey { .. } | DeleteGainKey { .. } => same_cues(&mut out, "media_edit_keeps_captions", before, after, |_| true),
        SplitCue { .. } | MergeCues { .. } | DeleteCues { .. } | AddCue { .. } | EditWord { .. }
        | SetCueInterval { .. } | ShiftCues { .. } | SetTranslation { .. } | SetCaptionRipple { .. } | SetSpeakerLock { .. } => {
            if before.video_tracks != after.video_tracks {
                out.push(bad("caption_edit_keeps_media", "video_tracks".into(), "changed by a caption edit".into()));
            }
            if before.audio_tracks != after.audio_tracks {
                out.push(bad("caption_edit_keeps_media", "audio_tracks".into(), "changed by a caption edit".into()));
            }
        }
        _ => {}
    }
    out
}

/// A refused command leaves the project exactly as it was.
pub fn check_refused(before: &Project, after: &Project) -> Vec<Violation> {
    if before == after {
        return Vec::new();
    }
    vec![bad("refused_changes_nothing", first_difference(before, after), "state changed although the command was refused".into())]
}

fn locked_lanes(out: &mut Vec<Violation>, before: &Project, after: &Project, command: &Command) {
    let named = |kind: LaneKind, id: &str| matches!(command, Command::SetTrackLock { lane, track, .. } if *lane == kind && track == id);
    for t in before.video_tracks.iter().filter(|t| t.locked && !named(LaneKind::Video, &t.id)) {
        if after.video_tracks.iter().find(|x| x.id == t.id) != Some(t) {
            out.push(bad("locked_lane", format!("video_tracks[{}]", t.id), "a locked picture lane changed".into()));
        }
    }
    for t in before.audio_tracks.iter().filter(|t| t.locked) {
        // The switch of a picture lane also locks and unlocks the sound grouped with it.
        if named(LaneKind::Audio, &t.id) || named(LaneKind::Video, &t.linked_video_track_id) {
            continue;
        }
        if after.audio_tracks.iter().find(|x| x.id == t.id) != Some(t) {
            out.push(bad("locked_lane", format!("audio_tracks[{}]", t.id), "a locked sound lane changed".into()));
        }
    }
}

fn same_cues(out: &mut Vec<Violation>, rule: &str, before: &Project, after: &Project, pick: impl Fn(&Cue) -> bool) {
    let new: HashMap<&str, &Arc<Cue>> = after.cues.iter().filter(|c| pick(c)).map(|c| (c.id.as_str(), c)).collect();
    let mut count = 0;
    for c in before.cues.iter().filter(|c| pick(c)) {
        count += 1;
        match new.get(c.id.as_str()) {
            Some(x) if ***x == **c => {}
            other => {
                out.push(bad(rule, format!("cues[{}]", c.id), format!("was {c:?}, is {other:?}")));
                return;
            }
        }
    }
    if new.len() != count {
        out.push(bad(rule, "cues".into(), format!("{count} captions became {}", new.len())));
    }
}

fn new_overlaps(out: &mut Vec<Violation>, before: &Project, after: &Project) {
    let old: HashMap<&str, (Ms, Ms)> = before.video_tracks.iter().flat_map(|t| &t.clips)
        .map(|c| (c.id.as_str(), (c.timeline_in_ms, c.timeline_out_ms))).collect();
    for t in &after.video_tracks {
        for (i, a) in t.clips.iter().enumerate() {
            for b in t.clips[i + 1..].iter().take_while(|b| b.timeline_in_ms < a.timeline_out_ms) {
                let now = a.timeline_out_ms.min(b.timeline_out_ms) - b.timeline_in_ms;
                let was = match (old.get(a.id.as_str()), old.get(b.id.as_str())) {
                    (Some(x), Some(y)) => (x.1.min(y.1) - x.0.max(y.0)).max(0),
                    _ => 0,
                };
                if now > was {
                    out.push(bad("no_new_overlap", format!("video_tracks[{}].clips[{}]", t.id, a.id), format!("overlaps {} by {now} ms", b.id)));
                }
            }
        }
    }
}

type Spans<'a> = HashMap<(&'a str, &'a str), Vec<(Ms, Ms)>>;

fn source_spans(p: &Project) -> (Spans<'_>, Spans<'_>) {
    let mut v: Spans = HashMap::new();
    let mut a: Spans = HashMap::new();
    for t in &p.video_tracks {
        for c in &t.clips {
            v.entry((&t.id, &c.asset_id)).or_default().push((c.source_in_ms, c.source_out_ms));
        }
    }
    for t in &p.audio_tracks {
        for c in &t.clips {
            a.entry((&t.id, &c.asset_id)).or_default().push((c.source_in_ms, c.source_out_ms));
        }
    }
    (v, a)
}

/// Sorted multiset of source milliseconds, as (from, to, how many times).
fn coverage(spans: &[(Ms, Ms)]) -> Vec<(Ms, Ms, i32)> {
    let mut edges: Vec<(Ms, i32)> = spans.iter().flat_map(|&(a, b)| [(a, 1), (b, -1)]).collect();
    edges.sort();
    let (mut out, mut depth, mut from): (Vec<(Ms, Ms, i32)>, i32, Ms) = (Vec::new(), 0, 0);
    for (at, step) in edges {
        if at > from && depth > 0 {
            match out.last_mut() {
                Some(last) if last.1 == from && last.2 == depth => last.1 = at,
                _ => out.push((from, at, depth)),
            }
        }
        from = at;
        depth += step;
    }
    out
}

/// A razor shows exactly the same source material as before.
fn razor_keeps_coverage(out: &mut Vec<Violation>, before: &Project, after: &Project) {
    let ((bv, ba), (av, aa)) = (source_spans(before), source_spans(after));
    for (what, old, new) in [("video", bv, av), ("audio", ba, aa)] {
        for (key, spans) in &old {
            let now = new.get(key).map(|s| coverage(s)).unwrap_or_default();
            if coverage(spans) != now {
                out.push(bad("razor_keeps_source", format!("{what} lane {} asset {}", key.0, key.1), format!("{:?} became {now:?}", coverage(spans))));
            }
        }
    }
}

/// A ripple may only take source material away, never show more of it.
fn ripple_only_removes(out: &mut Vec<Violation>, before: &Project, after: &Project) {
    let ((bv, ba), (av, aa)) = (source_spans(before), source_spans(after));
    for (what, old, new) in [("video", bv, av), ("audio", ba, aa)] {
        for (key, spans) in &new {
            let was = old.get(key).map(|s| coverage(s)).unwrap_or_default();
            for (a, b, n) in coverage(spans) {
                let mut at = a;
                for &(x, y, m) in was.iter().filter(|r| r.1 > a && r.0 < b) {
                    if x > at || m < n {
                        break;
                    }
                    at = y;
                }
                if at < b {
                    out.push(bad("ripple_only_removes", format!("{what} lane {} asset {}", key.0, key.1), format!("[{a}, {b}) x{n} was not shown before")));
                }
            }
        }
    }
}

/// Dotted path of the first field that differs, in reading order.
pub fn first_difference(a: &Project, b: &Project) -> String {
    let (x, y) = (serde_json::to_value(a).unwrap(), serde_json::to_value(b).unwrap());
    path_of_difference(&x, &y).unwrap_or_default()
}

fn path_of_difference(a: &serde_json::Value, b: &serde_json::Value) -> Option<String> {
    use serde_json::Value::{Array, Object};
    if a == b {
        return None;
    }
    let join = |head: String, rest: Option<String>| match rest {
        Some(r) if !r.is_empty() && !r.starts_with('[') => format!("{head}.{r}"),
        Some(r) => head + &r,
        None => head,
    };
    match (a, b) {
        (Object(x), Object(y)) => x.iter().find(|(k, v)| y.get(*k) != Some(v))
            .map(|(k, v)| join(k.clone(), y.get(k).and_then(|w| path_of_difference(v, w)))),
        (Array(x), Array(y)) => {
            let i = (0..x.len().max(y.len())).find(|&i| x.get(i) != y.get(i))?;
            Some(join(format!("[{i}]"), x.get(i).zip(y.get(i)).and_then(|(v, w)| path_of_difference(v, w))))
        }
        _ => Some(String::new()),
    }
}
