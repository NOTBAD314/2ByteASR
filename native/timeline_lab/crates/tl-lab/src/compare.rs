//! Model against core, object by object.
//!
//! The two sides invent their own names for new clips and captions. The map
//! below ties them together once, by content, when they first appear. From
//! then on an object must keep its name through every later command, undo,
//! redo, jump and reopening.

use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use tl_contract::command::Obj;
use tl_contract::invariants::rate_tolerance;
use tl_contract::*;
use tl_model::state::Estimated;

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Diff {
    /// First wrong field, with the core's names.
    pub field: String,
    pub expected: String,
    pub actual: String,
}

#[derive(Clone, Default)]
pub struct IdMap {
    to_core: HashMap<(Obj, Id), Id>,
    to_model: HashMap<(Obj, Id), Id>,
}

impl IdMap {
    pub fn same_names(p: &Project) -> IdMap {
        let mut m = IdMap::default();
        for c in p.video_tracks.iter().flat_map(|t| &t.clips) {
            m.tie(Obj::Video, &c.id, &c.id);
        }
        for c in p.audio_tracks.iter().flat_map(|t| &t.clips) {
            m.tie(Obj::Audio, &c.id, &c.id);
        }
        for c in &p.cues {
            m.tie(Obj::Cue, &c.id, &c.id);
        }
        m
    }

    fn tie(&mut self, kind: Obj, model: &str, core: &str) {
        self.to_core.insert((kind, model.into()), core.into());
        self.to_model.insert((kind, core.into()), model.into());
    }

    pub fn core(&self, kind: Obj, model: &str) -> Option<&Id> {
        self.to_core.get(&(kind, model.to_string()))
    }

    /// Tie new objects that lie at the same place with the same content.
    pub fn meet(&mut self, model: &Project, core: &Project) {
        for (kind, a, b) in [
            (Obj::Video, new_clips(model, |id| self.to_core.contains_key(&(Obj::Video, id.into()))), new_clips(core, |id| self.to_model.contains_key(&(Obj::Video, id.into())))),
            (Obj::Audio, new_sounds(model, |id| self.to_core.contains_key(&(Obj::Audio, id.into()))), new_sounds(core, |id| self.to_model.contains_key(&(Obj::Audio, id.into())))),
            (Obj::Cue, new_cues(model, |id| self.to_core.contains_key(&(Obj::Cue, id.into()))), new_cues(core, |id| self.to_model.contains_key(&(Obj::Cue, id.into())))),
        ] {
            for (x, y) in a.iter().zip(&b) {
                self.tie(kind, &x.1, &y.1);
            }
        }
    }
}

type Key = (String, Ms, Ms, Ms, String);

fn new_clips(p: &Project, known: impl Fn(&str) -> bool) -> Vec<(Key, Id)> {
    let mut v: Vec<(Key, Id)> = p.video_tracks.iter().flat_map(|t| t.clips.iter().map(move |c| (t, c))).filter(|(_, c)| !known(&c.id))
        .map(|(t, c)| ((t.id.clone(), c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.asset_id.clone()), c.id.clone())).collect();
    v.sort();
    v
}
fn new_sounds(p: &Project, known: impl Fn(&str) -> bool) -> Vec<(Key, Id)> {
    let mut v: Vec<(Key, Id)> = p.audio_tracks.iter().flat_map(|t| t.clips.iter().map(move |c| (t, c))).filter(|(_, c)| !known(&c.id))
        .map(|(t, c)| ((t.id.clone(), c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, format!("{}{}", c.linked_video_clip_id.is_empty(), c.asset_id)), c.id.clone())).collect();
    v.sort();
    v
}
fn new_cues(p: &Project, known: impl Fn(&str) -> bool) -> Vec<(Key, Id)> {
    let mut v: Vec<(Key, Id)> = p.cues.iter().filter(|c| !known(&c.id))
        .map(|c| ((c.speaker_id.clone(), c.start_ms, c.end_ms, c.words.len() as Ms, c.text.clone()), c.id.clone())).collect();
    v.sort();
    v
}

fn differ(field: String, expected: impl std::fmt::Debug, actual: impl std::fmt::Debug) -> Option<Diff> {
    Some(Diff { field, expected: format!("{expected:?}"), actual: format!("{actual:?}") })
}

macro_rules! same {
    ($at:expr, $e:expr, $a:expr; $($f:ident),+) => {
        $( if $e.$f != $a.$f { return differ(format!("{}.{}", $at, stringify!($f)), &$e.$f, &$a.$f); } )+
    };
}

/// The first field in which the core's project is not the model's.
/// All sets hold the model's names. `open`: captions whose translation was
/// divided or joined, and what it can come from.
/// `unmarked`: captions whose mark of a person's text is not compared.
/// `rounded`: clips whose source edges may differ by the rounding.
pub fn compare(model: &Project, core: &Project, open: &HashMap<Id, Estimated>, unmarked: &HashSet<Id>, rounded: &HashSet<Id>, ids: &IdMap) -> Option<Diff> {
    if model.project_id != core.project_id {
        return differ("project_id".into(), &model.project_id, &core.project_id);
    }
    same!("project", model, core; language);
    if model.assets != core.assets {
        return differ("assets".into(), &model.assets, &core.assets);
    }
    let lanes = |p: &Project| -> (Vec<Id>, Vec<Id>) {
        (p.video_tracks.iter().map(|t| t.id.clone()).collect(), p.audio_tracks.iter().map(|t| t.id.clone()).collect())
    };
    let (m, c) = (lanes(model), lanes(core));
    if m.0 != c.0 {
        return differ("video_tracks".into(), m.0, c.0);
    }
    if m.1 != c.1 {
        return differ("audio_tracks".into(), m.1, c.1);
    }
    let none = String::new();
    for (e, a) in model.video_tracks.iter().zip(&core.video_tracks) {
        let lane = format!("video_tracks[{}]", e.id);
        same!(lane, e, a; locked);
        let by_id: HashMap<&str, &VideoClip> = a.clips.iter().map(|c| (c.id.as_str(), c)).collect();
        for x in &e.clips {
            let id = ids.core(Obj::Video, &x.id).unwrap_or(&none);
            let Some(y) = by_id.get(id.as_str()) else {
                return differ(format!("{lane}.clips"), x, format!("no clip {id:?}; lane holds {:?}", brief(&a.clips)));
            };
            let at = format!("{lane}.clips[{id}]");
            same!(at, x, y; timeline_in_ms, timeline_out_ms, rate_milli, asset_id, audio_enabled, keys);
            if let Some(d) = source(&at, (x.source_in_ms, x.source_out_ms), (y.source_in_ms, y.source_out_ms), if rounded.contains(&x.id) { rate_tolerance(x.rate_milli) } else { 0 }) {
                return Some(d);
            }
        }
        if e.clips.len() != a.clips.len() {
            return differ(format!("{lane}.clips.len"), brief(&e.clips), brief(&a.clips));
        }
    }
    for (e, a) in model.audio_tracks.iter().zip(&core.audio_tracks) {
        let lane = format!("audio_tracks[{}]", e.id);
        same!(lane, e, a; locked, linked_video_track_id, gain_keys);
        let by_id: HashMap<&str, &AudioClip> = a.clips.iter().map(|c| (c.id.as_str(), c)).collect();
        for x in &e.clips {
            let id = ids.core(Obj::Audio, &x.id).unwrap_or(&none);
            let Some(y) = by_id.get(id.as_str()) else {
                return differ(format!("{lane}.clips"), x, format!("no clip {id:?}; lane holds {:?}", a.clips));
            };
            let at = format!("{lane}.clips[{id}]");
            let owner = if x.linked_video_clip_id.is_empty() { &none } else { ids.core(Obj::Video, &x.linked_video_clip_id).unwrap_or(&none) };
            if *owner != y.linked_video_clip_id {
                return differ(format!("{at}.linked_video_clip_id"), owner, &y.linked_video_clip_id);
            }
            same!(at, x, y; timeline_in_ms, timeline_out_ms, rate_milli, asset_id);
            if let Some(d) = source(&at, (x.source_in_ms, x.source_out_ms), (y.source_in_ms, y.source_out_ms), if rounded.contains(&x.id) { rate_tolerance(x.rate_milli) } else { 0 }) {
                return Some(d);
            }
        }
        if e.clips.len() != a.clips.len() {
            return differ(format!("{lane}.clips.len"), &e.clips, &a.clips);
        }
    }
    let by_id: HashMap<&str, &Cue> = core.cues.iter().map(|c| (c.id.as_str(), &**c)).collect();
    for x in &model.cues {
        let id = ids.core(Obj::Cue, &x.id).unwrap_or(&none);
        let Some(y) = by_id.get(id.as_str()) else {
            return differ("cues".into(), x, format!("no caption {id:?}; {} captions", core.cues.len()));
        };
        let at = format!("cues[{id}]");
        same!(at, x, y; start_ms, end_ms, text, speaker_id, words);
        if !unmarked.contains(&x.id) {
            same!(at, x, y; manual_text);
        }
        match open.get(&x.id) {
            None => { same!(at, x, y; translation, manual_translation); }
            Some(e) => {
                let mut rest = e.from.chars();
                if !y.translation.chars().filter(|c| !c.is_whitespace()).all(|c| rest.any(|r| r == c)) {
                    return differ(format!("{at}.translation"), format!("a part of {:?}", e.from), &y.translation);
                }
                if y.manual_translation && !e.manual {
                    return differ(format!("{at}.manual_translation"), e.manual, y.manual_translation);
                }
            }
        }
    }
    if model.cues.len() != core.cues.len() {
        let known: HashSet<&Id> = model.cues.iter().filter_map(|c| ids.core(Obj::Cue, &c.id)).collect();
        return differ("cues.len".into(), model.cues.len(), core.cues.iter().find(|c| !known.contains(&c.id)));
    }
    same!("project", model, core; locked_speakers, ripple_off_speakers);
    None
}

fn source(at: &str, e: (Ms, Ms), a: (Ms, Ms), slack: Ms) -> Option<Diff> {
    if (e.0 - a.0).abs() > slack {
        return differ(format!("{at}.source_in_ms"), e.0, a.0);
    }
    if (e.1 - a.1).abs() > slack {
        return differ(format!("{at}.source_out_ms"), e.1, a.1);
    }
    None
}

/// Clips whose picture this step did not touch in the model must show exactly
/// what they showed before in the core too, rounding or not.
pub fn untouched(model: (&Project, &Project), core: (&Project, &Project), ids: &IdMap) -> Option<Diff> {
    type Shown = (Ms, Ms, Ms, i64);
    fn clips(p: &Project) -> HashMap<(Obj, &str), Shown> {
        let v = p.video_tracks.iter().flat_map(|t| &t.clips).map(|c| ((Obj::Video, c.id.as_str()), (c.source_in_ms, c.source_out_ms, c.timeline_out_ms - c.timeline_in_ms, c.rate_milli)));
        let a = p.audio_tracks.iter().flat_map(|t| &t.clips).map(|c| ((Obj::Audio, c.id.as_str()), (c.source_in_ms, c.source_out_ms, c.timeline_out_ms - c.timeline_in_ms, c.rate_milli)));
        v.chain(a).collect()
    }
    let (was, is, theirs_was, theirs_is) = (clips(model.0), clips(model.1), clips(core.0), clips(core.1));
    for (key, shown) in is {
        if shown.3 == 1000 || was.get(&key) != Some(&shown) {
            continue;
        }
        let Some(id) = ids.core(key.0, key.1) else { continue };
        let (Some(x), Some(y)) = (theirs_was.get(&(key.0, id.as_str())), theirs_is.get(&(key.0, id.as_str()))) else { continue };
        if x != y {
            let lane = if key.0 == Obj::Video { "video_tracks" } else { "audio_tracks" };
            return differ(format!("{lane}[].clips[{id}].source"), x, y);
        }
    }
    None
}

fn brief(clips: &[VideoClip]) -> Vec<(String, Ms, Ms)> {
    clips.iter().take(12).map(|c| (c.id.clone(), c.timeline_in_ms, c.timeline_out_ms)).collect()
}
