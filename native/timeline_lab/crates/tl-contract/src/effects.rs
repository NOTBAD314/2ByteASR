//! What one accepted command may reach, judged without the model.
//!
//! Every rule here compares the core's project before a command with its
//! project after it. Objects a command does not name keep every field; a
//! ripple takes one stretch of time out of each lane that follows; a razor
//! replaces a clip by its two halves.

use crate::command::{Command, JobRequest, LaneKind};
use crate::invariants::{rate_tolerance, Violation};
use crate::*;
use std::collections::{HashMap, HashSet};

fn bad(rule: &str, field: String, detail: String) -> Violation {
    Violation { rule: rule.into(), field, detail }
}

/// `job`: the request behind a `DeliverJob`, with the core's own names.
pub fn check_effect(before: &Project, after: &Project, command: &Command, job: Option<&JobRequest>) -> Vec<Violation> {
    use Command::*;
    let mut out = Vec::new();
    match command {
        Undo | Redo | Checkout { .. } => return out,
        RippleStart { at, .. } => ripple(&mut out, before, after, Taken::EndsAt(*at)),
        RippleEnd { at, .. } => ripple(&mut out, before, after, Taken::StartsAt(*at)),
        RippleRanges { ranges, .. } => ripple(&mut out, before, after, Taken::Known(merged(ranges))),
        DeliverJob { .. } => match job {
            Some(JobRequest::Cut { ranges }) => ripple(&mut out, before, after, Taken::Known(merged(ranges))),
            Some(JobRequest::Translate { cues, .. }) => written(&mut out, before, after, cues, false),
            Some(JobRequest::Proofread { cues, .. }) => written(&mut out, before, after, cues, true),
            None => {}
        },
        SplitAt { at } | SplitClip { at, .. } | SplitAudio { at, .. } => razor(&mut out, before, after, *at),
        SetTrackLock { lane, track, locked } => {
            let mut want = before.clone();
            // Which lanes a switch reaches is the model's business; what is on them is not.
            // Only a lane with nothing on it may go when its lock does.
            want.audio_tracks.retain(|t| *locked || !t.clips.is_empty() || !t.gain_keys.is_empty() || after.audio_tracks.iter().any(|x| x.id == t.id));
            for t in &mut want.video_tracks {
                t.locked = after.video_tracks.iter().find(|x| x.id == t.id).is_some_and(|x| x.locked);
            }
            for t in &mut want.audio_tracks {
                t.locked = after.audio_tracks.iter().find(|x| x.id == t.id).is_some_and(|x| x.locked);
            }
            whole(&mut out, "lock_changes_only_locks", &want, after);
            let is = match lane {
                LaneKind::Video => after.video_tracks.iter().find(|t| t.id == *track).map(|t| t.locked),
                LaneKind::Audio => after.audio_tracks.iter().find(|t| t.id == *track).map(|t| t.locked),
            };
            if is.unwrap_or(false) != *locked {
                out.push(bad("lock_is_set", track.clone(), format!("{is:?}, asked for {locked}")));
            }
        }
        SetSpeakerLock { .. } => whole(&mut out, "lock_changes_only_locks", &Project { locked_speakers: after.locked_speakers.clone(), ..before.clone() }, after),
        SetCaptionRipple { .. } => whole(&mut out, "switch_changes_only_itself", &Project { ripple_off_speakers: after.ripple_off_speakers.clone(), ..before.clone() }, after),
        SetGainKey { track, .. } | DeleteGainKey { track, .. } => {
            let mut want = before.clone();
            for t in want.audio_tracks.iter_mut().filter(|t| t.id == *track) {
                t.gain_keys = after.audio_tracks.iter().find(|x| x.id == t.id).map(|x| x.gain_keys.clone()).unwrap_or_default();
            }
            // An empty lane that only its last key kept may go with it.
            if matches!(command, DeleteGainKey { .. }) && !after.audio_tracks.iter().any(|t| t.id == *track) {
                want.audio_tracks.retain(|t| t.id != *track || t.locked || !t.clips.is_empty() || before.audio_tracks.iter().any(|b| b.id == t.id && b.gain_keys.len() > 1));
            }
            whole(&mut out, "volume_key_changes_only_its_lane", &want, after);
        }
        SetVideoKey { clip, .. } | DeleteVideoKey { clip, .. } => {
            let mut want = before.clone();
            for c in want.video_tracks.iter_mut().flat_map(|t| &mut t.clips).filter(|c| c.id == *clip) {
                c.keys = after.video_tracks.iter().flat_map(|t| &t.clips).find(|x| x.id == c.id).map(|x| x.keys.clone()).unwrap_or_default();
            }
            whole(&mut out, "keyframe_changes_only_its_clip", &want, after);
        }
        TrimClip { clip, .. } | SetRate { clip, .. } => others(&mut out, before, after, &Named::new(before).clip(clip), 0, 0),
        DetachAudio { clip, .. } => others(&mut out, before, after, &Named::new(before).clip(clip), 1, 0),
        MoveClips { clip, also, .. } => others(&mut out, before, after, &also.iter().fold(Named::new(before).clip(clip), |n, c| n.clip(c)), 0, 0),
        MoveToTrack { clips, .. } => others(&mut out, before, after, &clips.iter().fold(Named::new(before), |n, c| n.clip(c)), 0, 0),
        MoveSelection { selection, .. } => others(&mut out, before, after, &Named::new(before).all(selection), 0, 0),
        DeleteSelection { selection } => {
            // A picture deleted alone leaves its sound behind as a sound of its own.
            let left = if selection.alone { selection.video.len() } else { 0 };
            others(&mut out, before, after, &Named::new(before).all(selection), left, 0)
        }
        CopySelection { selection, .. } => {
            let n = Named::new(before).all(selection);
            others(&mut out, before, after, &Named::new(before), n.clips.len(), n.cues.len());
        }
        ClipboardPaste { .. } => others(&mut out, before, after, &Named::new(before), usize::MAX, usize::MAX),
        RelinkAsset { asset, .. } => {
            let clips: Vec<&Id> = before.video_tracks.iter().flat_map(|t| &t.clips).filter(|c| c.asset_id == *asset).map(|c| &c.id).collect();
            let sounds = before.audio_tracks.iter().flat_map(|t| &t.clips).filter(|c| c.asset_id == *asset).map(|c| c.id.as_str());
            let mut n = clips.into_iter().fold(Named::new(before), |n, c| n.clip(c));
            n.clips.extend(sounds);
            others(&mut out, before, after, &n, 0, 0);
            if before.assets.iter().zip(&after.assets).any(|(a, b)| a != b && a.asset_id != *asset) || before.assets.len() != after.assets.len() {
                out.push(bad("other_files_stay", "assets".into(), format!("{:?} became {:?}", before.assets, after.assets)));
            }
        }
        SplitCue { cue, .. } => {
            others(&mut out, before, after, &Named::new(before).cues([cue]), 0, 1);
            divided(&mut out, before, after, &[cue.clone()]);
        }
        AddCue { .. } => others(&mut out, before, after, &Named::new(before), 0, 1),
        MergeCues { cues } => {
            others(&mut out, before, after, &Named::new(before).cues(cues), 0, 1);
            divided(&mut out, before, after, cues);
        }
        DeleteCues { cues } | ShiftCues { cues, .. } => others(&mut out, before, after, &Named::new(before).cues(cues), 0, 0),
        EditWord { cue, .. } | SetCueInterval { cue, .. } | SetTranslation { cue, .. } => others(&mut out, before, after, &Named::new(before).cues([cue]), 0, 0),
        ClipboardCopy { .. } | StartJob { .. } => whole(&mut out, "silent_command_changes_nothing", before, after),
    }
    out
}

fn whole(out: &mut Vec<Violation>, rule: &str, want: &Project, is: &Project) {
    if want != is {
        out.push(bad(rule, crate::invariants::first_difference(want, is), "changed as well".into()));
    }
}

/// The objects a command names, with the other half of each linked pair.
struct Named<'a> {
    before: &'a Project,
    clips: HashSet<&'a str>,
    cues: HashSet<&'a str>,
}

impl<'a> Named<'a> {
    fn new(before: &'a Project) -> Named<'a> {
        Named { before, clips: HashSet::new(), cues: HashSet::new() }
    }

    fn clip(mut self, id: &str) -> Named<'a> {
        for t in &self.before.video_tracks {
            self.clips.extend(t.clips.iter().filter(|c| c.id == id).map(|c| c.id.as_str()));
        }
        for c in self.before.audio_tracks.iter().flat_map(|t| &t.clips) {
            if c.id == id || c.linked_video_clip_id == id {
                self.clips.insert(&c.id);
                if !c.linked_video_clip_id.is_empty() {
                    self.clips.insert(&c.linked_video_clip_id);
                }
            }
        }
        self
    }

    fn cues<'b>(mut self, ids: impl IntoIterator<Item = &'b Id>) -> Named<'a> {
        let ids: HashSet<&str> = ids.into_iter().map(|x| x.as_str()).collect();
        self.cues.extend(self.before.cues.iter().filter(|c| ids.contains(c.id.as_str())).map(|c| c.id.as_str()));
        self
    }

    fn all(self, s: &Selection) -> Named<'a> {
        s.video.iter().chain(&s.audio).fold(self, |n, c| n.clip(c)).cues(&s.cues)
    }
}

/// Clips and captions that are not named keep their lane and every field,
/// and no more than so many objects are new.
fn others(out: &mut Vec<Violation>, before: &Project, after: &Project, named: &Named, new_clips: usize, new_cues: usize) {
    let mut fresh = 0;
    {
        let is: HashMap<&str, (&str, &VideoClip)> = after.video_tracks.iter().flat_map(|t| t.clips.iter().map(move |c| (c.id.as_str(), (t.id.as_str(), c)))).collect();
        let mut kept = 0;
        for t in &before.video_tracks {
            for c in &t.clips {
                kept += is.contains_key(c.id.as_str()) as usize;
                if !named.clips.contains(c.id.as_str()) && is.get(c.id.as_str()) != Some(&(&t.id, c)) {
                    out.push(bad("other_clips_stay", format!("video_tracks[{}].clips[{}]", t.id, c.id), format!("was {c:?}, is {:?}", is.get(c.id.as_str()))));
                    return;
                }
            }
        }
        fresh += is.len() - kept;
    }
    let is: HashMap<&str, (&str, &AudioClip)> = after.audio_tracks.iter().flat_map(|t| t.clips.iter().map(move |c| (c.id.as_str(), (t.id.as_str(), c)))).collect();
    let mut kept = 0;
    for t in &before.audio_tracks {
        for c in &t.clips {
            kept += is.contains_key(c.id.as_str()) as usize;
            if !named.clips.contains(c.id.as_str()) && is.get(c.id.as_str()) != Some(&(&t.id, c)) {
                out.push(bad("other_clips_stay", format!("audio_tracks[{}].clips[{}]", t.id, c.id), format!("was {c:?}, is {:?}", is.get(c.id.as_str()))));
                return;
            }
        }
        if after.audio_tracks.iter().find(|x| x.id == t.id).is_some_and(|x| x.gain_keys != t.gain_keys) {
            out.push(bad("volume_keys_stay", format!("audio_tracks[{}].gain_keys", t.id), format!("{:?}", t.gain_keys)));
        }
    }
    fresh += is.len() - kept;
    if fresh > new_clips {
        out.push(bad("no_unasked_clips", "clips".into(), format!("{fresh} new, {new_clips} asked for")));
    }
    let is: HashMap<&str, &Arc<Cue>> = after.cues.iter().map(|c| (c.id.as_str(), c)).collect();
    let mut kept = 0;
    for c in &before.cues {
        let now = is.get(c.id.as_str());
        kept += now.is_some() as usize;
        if !named.cues.contains(c.id.as_str()) && now.is_none_or(|x| **x != *c) {
            out.push(bad("other_captions_stay", format!("cues[{}]", c.id), format!("was {c:?}, is {now:?}")));
            return;
        }
    }
    if is.len() - kept > new_cues {
        out.push(bad("no_unasked_captions", "cues".into(), format!("{} new, {new_cues} asked for", is.len() - kept)));
    }
}

/// Dividing or joining captions loses nothing of their text and translation,
/// and what a person translated stays a person's.
fn divided(out: &mut Vec<Violation>, before: &Project, after: &Project, named: &[Id]) {
    let old: HashSet<&Id> = before.cues.iter().map(|c| &c.id).collect();
    // Spaces and punctuation at the seam may go; what is said may not.
    let bare = |cues: &[&Arc<Cue>], field: fn(&Cue) -> &String| -> String { cues.iter().flat_map(|c| field(c).chars()).filter(|c| c.is_alphanumeric()).collect() };
    let mut was: Vec<&Arc<Cue>> = before.cues.iter().filter(|c| named.contains(&c.id)).collect();
    let mut is: Vec<&Arc<Cue>> = after.cues.iter().filter(|c| named.contains(&c.id) || !old.contains(&c.id)).collect();
    was.sort_by_key(|c| (c.start_ms, c.end_ms));
    is.sort_by_key(|c| (c.start_ms, c.end_ms));
    for (name, field) in [("text", (|c| &c.text) as fn(&Cue) -> &String), ("translation", |c| &c.translation)] {
        let (a, b) = (bare(&was, field), bare(&is, field));
        if a != b {
            out.push(bad("division_keeps_all_text", format!("cues[{}].{name}", named[0]), format!("{a:?} became {b:?}")));
        }
    }
    let typed = |cues: &[&Arc<Cue>]| cues.iter().any(|c| c.manual_translation);
    // Joined with a caption whose translation a person took away, the whole
    // counts as a person's; a division has no such second part.
    if typed(&was) && !typed(&is) || !typed(&was) && typed(&is) && named.len() == 1 {
        out.push(bad("division_keeps_the_translator", format!("cues[{}].manual_translation", named[0]), format!("{} became {}", typed(&was), typed(&is))));
    }
}

/// A background result writes only its own field of the captions it was
/// made for, and never over a person's work or into a locked lane.
fn written(out: &mut Vec<Violation>, before: &Project, after: &Project, asked: &[Id], text: bool) {
    let mut want = before.clone();
    let is: HashMap<&str, &Arc<Cue>> = after.cues.iter().map(|c| (c.id.as_str(), c)).collect();
    for c in &mut want.cues {
        let Some(now) = is.get(c.id.as_str()) else { continue };
        if !asked.contains(&c.id) || before.locked_speakers.contains(&c.speaker_id) {
            continue;
        }
        let c = Arc::make_mut(c);
        if text {
            (c.text, c.words, c.manual_text) = (now.text.clone(), now.words.clone(), now.manual_text);
        } else if !c.manual_translation {
            c.translation = now.translation.clone();
        }
    }
    want.normalize();
    whole(out, "result_writes_only_what_was_asked", &want, after);
}

/// Each clip that is not there any more, or is not what it was, must have
/// become exactly two: up to the playhead and from it.
fn razor(out: &mut Vec<Violation>, before: &Project, after: &Project, at: Ms) {
    type Part<'a> = (&'a str, Ms, Ms, Ms, Ms, i64);
    fn parts<'a>(v: impl Iterator<Item = Part<'a>>) -> Vec<Part<'a>> {
        v.collect()
    }
    let video = |p: &'_ Project| p.video_tracks.iter().map(|t| (t.id.clone(), t.clips.iter().map(|c| (c.asset_id.clone(), c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, c.rate_milli)).collect::<Vec<_>>())).collect::<Vec<_>>();
    let audio = |p: &'_ Project| p.audio_tracks.iter().map(|t| (t.id.clone(), t.clips.iter().map(|c| (c.asset_id.clone(), c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, c.rate_milli)).collect::<Vec<_>>())).collect::<Vec<_>>();
    for (kind, was, is) in [("video", video(before), video(after)), ("audio", audio(before), audio(after))] {
        if was.iter().map(|t| &t.0).ne(is.iter().map(|t| &t.0)) {
            out.push(bad("razor_keeps_lanes", format!("{kind}_tracks"), format!("{} lanes became {}", was.len(), is.len())));
            return;
        }
        for ((lane, was), (_, is)) in was.iter().zip(&is) {
            let mut left = parts(is.iter().map(|c| (c.0.as_str(), c.1, c.2, c.3, c.4, c.5)));
            for c in was {
                let c: Part = (c.0.as_str(), c.1, c.2, c.3, c.4, c.5);
                if let Some(k) = left.iter().position(|x| *x == c) {
                    left.swap_remove(k);
                    continue;
                }
                let head = left.iter().position(|x| x.0 == c.0 && x.1 == c.1 && x.2 == at && x.3 == c.3 && x.5 == c.5).map(|k| left.swap_remove(k));
                let tail = left.iter().position(|x| x.0 == c.0 && x.1 == at && x.2 == c.2 && x.4 == c.4 && x.5 == c.5 && head.is_some_and(|h| h.4 == x.3)).map(|k| left.swap_remove(k));
                if head.is_none() || tail.is_none() {
                    out.push(bad("razor_makes_two_halves", format!("{kind}_tracks[{lane}]"), format!("{c:?} at {at}: first half {head:?}, second half {tail:?}, others {:?}", left.iter().filter(|x| x.0 == c.0 && x.1 < c.2 && x.2 > c.1).collect::<Vec<_>>())));
                    return;
                }
            }
            if !left.is_empty() {
                out.push(bad("razor_makes_two_halves", format!("{kind}_tracks[{lane}]"), format!("not there before: {left:?}")));
                return;
            }
        }
    }
}

enum Taken {
    /// One stretch that ends at the playhead.
    EndsAt(Ms),
    /// One stretch that starts at the playhead.
    StartsAt(Ms),
    Known(Vec<(Ms, Ms)>),
}

fn merged(ranges: &[(Ms, Ms)]) -> Vec<(Ms, Ms)> {
    let mut r: Vec<(Ms, Ms)> = ranges.iter().map(|&(a, b)| (a.max(0), b)).filter(|(a, b)| a < b).collect();
    r.sort();
    let mut out: Vec<(Ms, Ms)> = Vec::new();
    for (a, b) in r {
        match out.last_mut() {
            Some(last) if last.1 >= a => last.1 = last.1.max(b),
            _ => out.push((a, b)),
        }
    }
    out
}

/// What a lane shows: (from, to, file, source at `from`, rate).
type Shown<'a> = Vec<(Ms, Ms, &'a str, Ms, i64)>;

/// Where a moment before the edit is afterwards; `None` when it was removed.
fn later(t: Ms, gone: &[(Ms, Ms)]) -> Option<Ms> {
    let mut shift = 0;
    for &(a, b) in gone {
        if t >= b { shift += b - a } else if t >= a { return None } else { break }
    }
    Some(t - shift)
}

/// The lane without the removed time, as pieces.
fn without<'a>(lane: &Shown<'a>, gone: &[(Ms, Ms)]) -> Shown<'a> {
    let mut out = Vec::new();
    for &(from, to, file, source, rate) in lane {
        let mut at = from;
        let mut keep = |a: Ms, b: Ms| if a < b {
            let start = later(a, gone).unwrap();
            out.push((start, start + b - a, file, source + (a - from) * rate / 1000, rate));
        };
        for &(a, b) in gone.iter().filter(|r| r.1 > from && r.0 < to) {
            keep(at, a.min(to));
            at = at.max(b);
        }
        keep(at, to);
    }
    out.sort();
    out
}

fn same_lane(want: &Shown, is: &Shown) -> bool {
    want.len() == is.len() && want.iter().zip(is).all(|(w, i)| {
        (w.0, w.1, w.2, w.4) == (i.0, i.1, i.2, i.4) && (w.3 - i.3).abs() <= rate_tolerance(w.4)
    })
}

/// Every lane is either untouched or has exactly one and the same time taken
/// out of it, and something was taken out.
fn ripple(out: &mut Vec<Violation>, before: &Project, after: &Project, taken: Taken) {
    let video = |p: &'_ Project| p.video_tracks.iter().map(|t| (t.id.clone(), t.clips.clone())).collect::<Vec<_>>();
    let audio = |p: &'_ Project| p.audio_tracks.iter().map(|t| (t.id.clone(), t.clips.clone())).collect::<Vec<_>>();
    let (bv, av, ba, aa) = (video(before), video(after), audio(before), audio(after));
    fn of_video(t: &[VideoClip]) -> Shown<'_> {
        t.iter().map(|c| (c.timeline_in_ms, c.timeline_out_ms, c.asset_id.as_str(), c.source_in_ms, c.rate_milli)).collect()
    }
    // Linked sound follows its picture; sound of its own only follows a cut
    // that was made in sound, or an empty stretch. So the two are judged apart.
    fn of_audio(t: &[AudioClip], linked: bool) -> Shown<'_> {
        t.iter().filter(|c| c.linked_video_clip_id.is_empty() != linked).map(|c| (c.timeline_in_ms, c.timeline_out_ms, c.asset_id.as_str(), c.source_in_ms, c.rate_milli)).collect()
    }
    let mut lanes: Vec<(String, Shown, Shown)> = Vec::new();
    for (id, clips) in &bv {
        let mut now = av.iter().find(|t| t.0 == *id).map(|t| of_video(&t.1)).unwrap_or_default();
        now.sort();
        lanes.push((format!("video_tracks[{id}]"), of_video(clips), now));
    }
    for (id, clips) in &ba {
        for linked in [true, false] {
            let mut now = aa.iter().find(|t| t.0 == *id).map(|t| of_audio(&t.1, linked)).unwrap_or_default();
            now.sort();
            lanes.push((format!("audio_tracks[{id}]"), of_audio(clips, linked), now));
        }
    }
    for (_, was, _) in &mut lanes {
        was.sort();
    }
    let cues: HashMap<&str, &Arc<Cue>> = after.cues.iter().map(|c| (c.id.as_str(), c)).collect();
    let wrong = |gone: &[(Ms, Ms)]| -> Option<(String, String)> {
        for (name, was, is) in &lanes {
            let want = without(was, gone);
            if !same_lane(was, is) && !same_lane(&want, is) {
                let k = (0..want.len().max(is.len())).find(|&k| want.get(k) != is.get(k)).unwrap_or(0);
                return Some((name.clone(), format!("with {gone:?} taken out, piece {k} should be {:?}, is {:?}", want.get(k), is.get(k))));
            }
        }
        for c in &before.cues {
            let still = before.locked_speakers.contains(&c.speaker_id) || before.ripple_off_speakers.contains(&c.speaker_id);
            let whole = !gone.iter().any(|&(a, b)| a < c.end_ms && b > c.start_ms);
            let inside = gone.iter().any(|&(a, b)| a <= c.start_ms && b >= c.end_ms);
            let now = cues.get(c.id.as_str());
            if still {
                continue; // `check_change` holds these to every field.
            }
            if inside {
                if now.is_some() {
                    return Some((format!("cues[{}]", c.id), format!("[{}, {}) was inside {gone:?} and is still there", c.start_ms, c.end_ms)));
                }
            } else if whole {
                let by = later(c.start_ms, gone).unwrap() - c.start_ms;
                let mut want = (**c).clone();
                (want.start_ms, want.end_ms) = (want.start_ms + by, want.end_ms + by);
                for w in &mut want.words {
                    (w.start_ms, w.end_ms) = (w.start_ms + by, w.end_ms + by);
                }
                if now.is_none_or(|x| ***x != want) {
                    return Some((format!("cues[{}]", c.id), format!("with {gone:?} taken out should be {want:?}, is {now:?}")));
                }
            } else if let Some(x) = now {
                // How much of a cut caption is left is the model's business; it can not be more than this.
                let room = c.end_ms - c.start_ms - gone.iter().map(|&(a, b)| (b.min(c.end_ms) - a.max(c.start_ms)).max(0)).sum::<Ms>();
                let from = later(c.start_ms, gone).unwrap_or_else(|| gone.iter().find(|r| r.1 > c.start_ms).and_then(|r| later(r.1, gone)).unwrap());
                if x.start_ms < from || x.end_ms > from + room {
                    return Some((format!("cues[{}]", c.id), format!("with {gone:?} taken out it can fill [{from}, {}), it is [{}, {})", from + room, x.start_ms, x.end_ms)));
                }
            } else if gone.len() == 1 {
                return Some((format!("cues[{}]", c.id), format!("[{}, {}) reaches out of {gone:?} and is gone", c.start_ms, c.end_ms)));
            }
        }
        None
    };
    let spans: Vec<(Ms, Ms)> = {
        let v = before.video_tracks.iter().flat_map(|t| &t.clips).map(|c| (c.timeline_in_ms, c.timeline_out_ms));
        v.chain(before.audio_tracks.iter().flat_map(|t| &t.clips).map(|c| (c.timeline_in_ms, c.timeline_out_ms))).collect()
    };
    // A Q or W goes to the near edge of one of the clips under the playhead,
    // or, where there is none, to the nearest clip on that side.
    let nearest = |at: Ms, back: bool| -> Vec<Vec<(Ms, Ms)>> {
        let mut e: Vec<Ms> = spans.iter().filter(|(a, b)| *a <= at && at <= *b).map(|&(a, b)| if back { a } else { b }).filter(|e| *e != at).collect();
        if e.is_empty() {
            e = if back { vec![spans.iter().map(|x| x.1).filter(|e| *e < at).max().unwrap_or(0)] } else { spans.iter().map(|x| x.0).filter(|e| *e > at).min().into_iter().collect() };
        }
        e.sort();
        e.dedup();
        e.into_iter().map(|e| vec![(e.min(at), e.max(at))]).collect()
    };
    let tries: Vec<Vec<(Ms, Ms)>> = match taken {
        Taken::Known(r) => vec![r],
        Taken::EndsAt(at) => nearest(at, true),
        Taken::StartsAt(at) => nearest(at, false),
    };
    // Something that moved, and is whole, tells how much was taken out.
    let moved = before.cues.iter().filter_map(|c| cues.get(c.id.as_str()).map(|x| (c.start_ms - x.start_ms, c.end_ms - x.end_ms)))
        .chain(before.video_tracks.iter().flat_map(|t| &t.clips).filter_map(|c| after.video_tracks.iter().flat_map(|t| &t.clips).find(|x| x.id == c.id).map(|x| (c.timeline_in_ms - x.timeline_in_ms, c.timeline_out_ms - x.timeline_out_ms))).take(400))
        .find(|(a, b)| a == b && *a > 0).map(|m| m.0);
    let mut first = None;
    for gone in tries.iter().filter(|g| tries.len() == 1 || moved.is_none_or(|m| g[0].1 - g[0].0 == m)) {
        match wrong(gone) {
            None => return,
            Some(w) => first = first.or(Some(w)),
        }
    }
    let (field, detail) = first.unwrap_or((String::new(), format!("moved by {moved:?}, which is no distance between the playhead and an edge")));
    out.push(bad("ripple_takes_one_stretch_out", field, detail));
}
