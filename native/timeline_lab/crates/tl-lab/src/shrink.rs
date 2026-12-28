//! Makes a failing sequence short and its project small.
//!
//! A candidate counts only when it fails with the same signature. Steps keep
//! their numbers, so the names of objects made by the remaining steps do not
//! change while others are taken out.

use crate::case::*;
use crate::runner::replay;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tl_contract::*;

pub struct Shrinker<'a> {
    pub core: &'a mut dyn TimelineCore,
    pub signature: String,
    pub deadline: Instant,
    pub runs: usize,
}

impl<'a> Shrinker<'a> {
    pub fn new(core: &'a mut dyn TimelineCore, signature: &str, limit: Duration) -> Shrinker<'a> {
        Shrinker { core, signature: signature.into(), deadline: Instant::now() + limit, runs: 0 }
    }

    fn fails(&mut self, project: &Project, steps: &[Step]) -> Option<Failure> {
        if Instant::now() > self.deadline {
            return None;
        }
        self.runs += 1;
        replay(self.core, project, steps).failure.filter(|f| f.signature == self.signature)
    }

    /// Returns the smallest project and sequence found, with its failure.
    pub fn shrink(&mut self, project: &Project, steps: &[Step], failure: &Failure) -> (Project, Vec<Step>, Failure) {
        let mut p = project.clone();
        let mut s: Vec<Step> = steps[..(failure.position + 1).min(steps.len())].to_vec();
        let mut f = failure.clone();
        loop {
            let size = (s.len(), p.object_count(), weight(&p, &s));
            self.steps(&p, &mut s, &mut f);
            self.objects(&mut p, &s, &mut f);
            self.inside(&p, &mut s, &mut f);
            self.numbers(&p, &mut s, &mut f);
            if (s.len(), p.object_count(), weight(&p, &s)) >= size || Instant::now() > self.deadline {
                return (p, s, f);
            }
        }
    }

    /// ddmin: take out runs of steps, long ones first.
    fn steps(&mut self, p: &Project, s: &mut Vec<Step>, f: &mut Failure) {
        let mut chunk = s.len().div_ceil(2);
        while chunk > 0 {
            let mut at = 0;
            while at < s.len() {
                let mut less = s.clone();
                less.drain(at..(at + chunk).min(s.len()));
                match self.fails(p, &less) {
                    Some(new) => {
                        less.truncate(new.position + 1);
                        (*s, *f) = (less, new);
                    }
                    None => at += chunk,
                }
            }
            chunk = if chunk == 1 { 0 } else { chunk.div_ceil(2) };
        }
    }

    fn objects(&mut self, p: &mut Project, s: &[Step], f: &mut Failure) {
        let try_it = |me: &mut Self, p: &mut Project, f: &mut Failure, less: Project| -> bool {
            match me.fails(&less, s) {
                Some(new) => { (*p, *f) = (less, new); true }
                None => false,
            }
        };
        // Captions, in halves, quarters, ... one by one.
        let mut chunk = p.cues.len();
        while chunk > 0 {
            let mut at = 0;
            while at < p.cues.len() {
                let mut less = p.clone();
                less.cues.drain(at..(at + chunk).min(p.cues.len()));
                if !try_it(self, p, f, less) {
                    at += chunk;
                }
            }
            chunk /= 2;
        }
        // Whole lanes, from the top.
        for k in (1..p.video_tracks.len()).rev() {
            let mut less = p.clone();
            let id = less.video_tracks.remove(k).id;
            less.audio_tracks.retain(|t| t.linked_video_track_id != id);
            try_it(self, p, f, less);
        }
        for k in (0..p.audio_tracks.len()).rev() {
            if p.audio_tracks[k].linked_video_track_id.is_empty() {
                let mut less = p.clone();
                less.audio_tracks.remove(k);
                try_it(self, p, f, less);
            }
        }
        for lane in 0..p.video_tracks.len() {
            let mut chunk = p.video_tracks[lane].clips.len();
            while chunk > 0 {
                let mut at = 0;
                while at < p.video_tracks[lane].clips.len() {
                    let mut less = p.clone();
                    let n = less.video_tracks[lane].clips.len();
                    let gone: Vec<Id> = less.video_tracks[lane].clips.drain(at..(at + chunk).min(n)).map(|c| c.id).collect();
                    for t in &mut less.audio_tracks {
                        t.clips.retain(|c| !gone.contains(&c.linked_video_clip_id));
                    }
                    if !try_it(self, p, f, less) {
                        at += chunk;
                    }
                }
                chunk /= 2;
            }
        }
        for lane in 0..p.audio_tracks.len() {
            for k in (0..p.audio_tracks[lane].clips.len()).rev() {
                if p.audio_tracks[lane].clips[k].linked_video_clip_id.is_empty() {
                    let mut less = p.clone();
                    less.audio_tracks[lane].clips.remove(k);
                    try_it(self, p, f, less);
                }
            }
        }
        // Everything an object carries that is not needed.
        for lane in 0..p.audio_tracks.len() {
            let mut less = p.clone();
            less.audio_tracks[lane].gain_keys.clear();
            if less != *p { try_it(self, p, f, less); }
            let mut less = p.clone();
            less.audio_tracks[lane].locked = false;
            if less != *p { try_it(self, p, f, less); }
        }
        for lane in 0..p.video_tracks.len() {
            let mut less = p.clone();
            less.video_tracks[lane].locked = false;
            if less != *p { try_it(self, p, f, less); }
            for k in 0..p.video_tracks[lane].clips.len() {
                let mut less = p.clone();
                less.video_tracks[lane].clips[k].keys.clear();
                if less != *p { try_it(self, p, f, less); }
            }
        }
        for clear in [|p: &mut Project| p.locked_speakers.clear(), |p: &mut Project| p.ripple_off_speakers.clear()] {
            let mut less = p.clone();
            clear(&mut less);
            if less != *p { try_it(self, p, f, less); }
        }
        for k in 0..p.cues.len() {
            for simpler in [
                |c: &mut Cue| { c.translation.clear(); c.manual_translation = false },
                |c: &mut Cue| c.words.clear(),
                |c: &mut Cue| if c.words.len() > 1 { // the last word goes
                    let w = c.words.pop().unwrap();
                    c.text = c.text.chars().take(w.char_start).collect();
                },
            ] {
                let mut less = p.clone();
                simpler(Arc::make_mut(&mut less.cues[k]));
                if less != *p { try_it(self, p, f, less); }
            }
        }
        let used: Vec<Id> = p.video_tracks.iter().flat_map(|t| &t.clips).map(|c| c.asset_id.clone())
            .chain(p.audio_tracks.iter().flat_map(|t| &t.clips).map(|c| c.asset_id.clone())).collect();
        let mut less = p.clone();
        less.assets.retain(|a| used.contains(&a.asset_id) || a.asset_id == "asset-0");
        if less != *p { try_it(self, p, f, less); }
    }

    /// Lists inside commands: fewer clips, captions and ranges.
    fn inside(&mut self, p: &Project, s: &mut [Step], f: &mut Failure) {
        for i in 0..s.len() {
            let mut k = 0;
            loop {
                let mut less = s.to_vec();
                if !drop_item(&mut less[i].act, k) {
                    break;
                }
                match self.fails(p, &less) {
                    Some(new) => { s.clone_from_slice(&less); *f = new; }
                    None => k += 1,
                }
            }
        }
    }

    /// Round times to plainer numbers.
    fn numbers(&mut self, p: &Project, s: &mut [Step], f: &mut Failure) {
        for i in 0..s.len() {
            for k in 0..8 {
                for unit in [1000, 100, 10] {
                    let mut less = s.to_vec();
                    let Some(x) = number(&mut less[i].act, k) else { break };
                    let plain = (*x + unit / 2).div_euclid(unit) * unit;
                    if plain == *x {
                        break;
                    }
                    *x = plain;
                    if let Some(new) = self.fails(p, &less) {
                        s.clone_from_slice(&less);
                        *f = new;
                        break;
                    }
                }
            }
        }
    }
}

fn weight(p: &Project, s: &[Step]) -> usize {
    serde_json::to_string(&(p, s)).map(|t| t.len()).unwrap_or(0)
}

fn command(act: &mut Act) -> Option<&mut Command> {
    match act {
        Act::Send { command } | Act::SendStale { command, .. } | Act::SendAhead { command } | Act::Reuse { command, .. } | Act::SendIdle { command } | Act::SendElsewhere { command } => Some(command),
        _ => None,
    }
}

fn drop_item(act: &mut Act, k: usize) -> bool {
    use Command::*;
    fn cut<T>(v: &mut Vec<T>, k: &mut usize, least: usize) -> bool {
        if *k < v.len() && v.len() > least {
            v.remove(*k);
            return true;
        }
        *k = k.saturating_sub(v.len());
        false
    }
    let mut k = k;
    match command(act) {
        Some(MoveSelection { selection, .. } | DeleteSelection { selection } | CopySelection { selection, .. } | ClipboardCopy { selection }) => {
            cut(&mut selection.video, &mut k, 0) || cut(&mut selection.audio, &mut k, 0) || cut(&mut selection.cues, &mut k, 0)
        }
        Some(MoveClips { also, .. }) => cut(also, &mut k, 0),
        Some(MoveToTrack { clips, .. }) => cut(clips, &mut k, 1),
        Some(MergeCues { cues }) => cut(cues, &mut k, 2),
        Some(DeleteCues { cues } | ShiftCues { cues, .. }) => cut(cues, &mut k, 1),
        Some(RippleRanges { ranges, .. }) => cut(ranges, &mut k, 1),
        Some(StartJob { request: command::JobRequest::Translate { cues, texts } | command::JobRequest::Proofread { cues, texts }, .. }) => {
            let mut j = k;
            cut(cues, &mut k, 1) && cut(texts, &mut j, 1)
        }
        _ => false,
    }
}

fn number(act: &mut Act, k: usize) -> Option<&mut i64> {
    use Command::*;
    let mut all: Vec<&mut i64> = match command(act)? {
        RippleStart { at, .. } | RippleEnd { at, .. } | SplitAt { at } | SplitClip { at, .. } | SplitAudio { at, .. }
        | ClipboardPaste { at } | SplitCue { at, .. } => vec![at],
        TrimClip { start, end, .. } | SetCueInterval { start, end, .. } | AddCue { start, end, .. } => vec![start, end],
        MoveClips { start, .. } | MoveToTrack { start, .. } => vec![start],
        MoveSelection { delta, .. } | CopySelection { delta, .. } | ShiftCues { delta, .. } => vec![delta],
        RippleRanges { ranges, .. } => ranges.iter_mut().flat_map(|(a, b)| [a, b]).collect(),
        RelinkAsset { duration_ms, .. } => vec![duration_ms],
        SetGainKey { time_ms, .. } => vec![time_ms],
        SetVideoKey { source_ms, .. } => vec![source_ms],
        _ => vec![],
    };
    (k < all.len()).then(|| all.swap_remove(k))
}
