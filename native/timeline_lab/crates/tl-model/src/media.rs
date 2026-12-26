//! Picture and sound edits, stated as "what is left" instead of as steps.

use crate::piece::Piece;
use crate::state::*;
use crate::{captions, Ids, Res, no, unpredicted};
use std::collections::{BTreeSet, HashSet};
use std::sync::Arc;
use tl_contract::{GAIN_LIMITS, GainKey, Id, Ms, RejectCode::*, Selection, VideoKey};

/// The time a Q or W removes and who takes part.
pub struct Cut {
    pub from: Ms,
    pub to: Ms,
    pub lanes: Vec<Id>,
    /// The clip under the playhead was sound of its own.
    pub own_sound: bool,
    /// There was no clip under the playhead: close an empty stretch.
    pub gap: bool,
}

/// Picture lanes that follow a cut starting at `from`. A lane stays put when
/// it is locked, or when a clip still playing after `from` has its linked
/// sound on a locked lane.
fn followers(s: &State, from: Ms) -> Vec<Id> {
    s.pictures.iter()
        .filter(|t| !t.locked && t.clips.iter().all(|c| c.piece.end <= from || !s.sound_is_locked(&t.id, c)))
        .map(|t| t.id.clone())
        .collect()
}

pub fn find_cut(s: &State, at: Ms, start_side: bool, prefer: Option<&Id>, quiet: &BTreeSet<Id>) -> Res<Cut> {
    // One entry per clip that touches the playhead, best first.
    let mut under: Vec<((bool, usize, usize, bool), Cut, bool)> = Vec::new();
    let mut touched = false;
    let mut consider = |lane: &Id, class: usize, order: usize, p: &Piece, owner: Option<&Id>, can_edit: bool| {
        if p.start > at || at > p.end {
            return;
        }
        touched = true;
        let (from, to) = if start_side { (p.start, at) } else { (at, p.end) };
        let lanes = followers(s, from);
        if !can_edit || owner.is_some_and(|o| !lanes.contains(o)) {
            return;
        }
        let rank = (prefer != Some(lane), class, order, at == p.end);
        under.push((rank, Cut { from, to, lanes, own_sound: owner.is_none(), gap: false }, at == p.start || at == p.end));
    };
    for (order, t) in s.pictures.iter().rev().enumerate() {
        for c in &t.clips {
            consider(&t.id, 0, order, &c.piece, Some(&t.id), !t.locked);
        }
    }
    for (order, t) in s.hearings.iter().enumerate() {
        for c in &t.sounds {
            consider(&t.id, 1, order, &c.piece, None, !t.locked);
        }
        if let Some(v) = t.pair.as_ref().and_then(|v| s.picture(v)) {
            for c in v.clips.iter().filter(|c| c.sound.is_some()) {
                consider(&t.id, 1, order, &c.piece, Some(&v.id), !t.locked);
            }
        }
    }
    under.sort_by_key(|(rank, ..)| *rank);
    if let Some((rank, ..)) = under.first() {
        let rank = *rank;
        // Two clips of one lane that overlap under the playhead: the shipping
        // core picks by random identity, so there is no right answer to state.
        if under[1..].iter().any(|(r, c, edge)| *r == rank && (c.from, c.to, c.own_sound, *edge) != (under[0].1.from, under[0].1.to, under[0].1.own_sound, under[0].2)) {
            return unpredicted("two overlapping clips on one lane under the playhead");
        }
        let (_, cut, on_edge) = under.swap_remove(0);
        if on_edge {
            return no(Boundary, "the playhead is on an edge of the clip");
        }
        return Ok(cut);
    }
    if touched {
        return no(Locked, "only locked clips are under the playhead");
    }
    let Some(next) = s.occupied().map(|(a, _)| a).filter(|a| *a > at).min() else {
        return no(Boundary, "nothing follows the playhead");
    };
    let previous = s.occupied().map(|(_, b)| b).filter(|b| *b < at).max().unwrap_or(0);
    let (from, to) = if start_side { (previous, at) } else { (at, next) };
    if from >= to {
        return no(Boundary, "the playhead is on the edge of the gap");
    }
    let later_lock = s.pictures.iter().any(|t| t.locked && t.clips.iter().any(|c| c.piece.end > from))
        || s.hearings.iter().any(|t| t.locked && s.audio_track(t).clips.iter().any(|c| c.timeline_out_ms > from));
    if later_lock {
        return no(Locked, "a locked lane has clips after the gap");
    }
    for c in &s.captions {
        let c = &c.cue;
        if (c.start_ms < to && c.end_ms > from) || (c.end_ms > from && quiet.contains(&c.speaker_id)) {
            return no(Locked, "a caption is in the gap, or a caption that may not move comes after it");
        }
    }
    let lanes = followers(s, from);
    Ok(Cut { from, to, lanes, own_sound: false, gap: true })
}

/// Take `[from, to)` out of the project and close it.
pub fn remove_time(s: &mut State, cut: &Cut, quiet: &BTreeSet<Id>, ids: &mut Ids) -> Res<()> {
    let (a, b) = (cut.from, cut.to);
    captions::remove_time(s, a, b, quiet, ids);
    for lane in &cut.lanes {
        let t = s.picture_mut(lane).expect("a follower is a lane of this project");
        let mut kept = Vec::new();
        for c in &t.clips {
            if c.piece.end <= a {
                kept.push(c.clone());
                continue;
            }
            if c.piece.start >= b {
                kept.push(Arc::new(Clip { piece: c.piece.moved(a - b), ..(**c).clone() }));
                continue;
            }
            let rest = c.piece.without(a, b);
            // A cut inside a clip must leave whole source on both sides of
            // each edge, even when one of the two sides is then removed.
            if c.piece.middle_is_uncertain(a, b) {
                return unpredicted("less than a few source milliseconds are cut out");
            }
            for edge in [a, b] {
                if c.piece.holds(edge) && c.piece.edge_is_uncertain(edge) {
                    return unpredicted("a cut within rounding distance of an edge");
                }
                if c.piece.holds(edge) && cut_is_too_close(&c.piece, edge, if edge == b && c.piece.start < a { a } else { c.piece.start }) {
                    return no(Boundary, "a cut would leave less than one source millisecond");
                }
            }
            if let Some(p) = rest.before {
                kept.push(Arc::new(Clip { piece: p, ..(**c).clone() }));
            }
            // What follows the cut is a new clip even when nothing precedes it.
            if let Some(p) = rest.after {
                kept.push(Arc::new(Clip {
                    id: ids.next(),
                    piece: p,
                    sound: c.sound.as_ref().map(|_| ids.next()),
                    ..(**c).clone()
                }));
            }
        }
        t.clips = kept;
    }
    for t in s.hearings.iter_mut().filter(|t| !t.locked) {
        if cut.own_sound {
            let mut kept = Vec::new();
            for c in &t.sounds {
                if c.piece.middle_is_uncertain(a, b) || [a, b].iter().any(|e| c.piece.holds(*e) && c.piece.edge_is_uncertain(*e)) {
                    return unpredicted("a cut within rounding distance of an edge");
                }
                let rest = c.piece.without(a, b);
                let split = rest.before.is_some() || c.piece.start < a;
                kept.extend(rest.before.map(|p| Arc::new(Sound { id: c.id.clone(), piece: p })));
                kept.extend(rest.after.map(|p| Arc::new(Sound { id: if split { ids.next() } else { c.id.clone() }, piece: p })));
            }
            t.sounds = kept;
        } else if cut.gap {
            for c in &mut t.sounds {
                if c.piece.start >= b {
                    *c = Arc::new(Sound { id: c.id.clone(), piece: c.piece.moved(a - b) });
                }
            }
        }
    }
    Ok(())
}

fn cut_is_too_close(p: &Piece, edge: Ms, from: Ms) -> bool {
    let at = p.source_at(edge);
    let low = if from > p.start { p.source_at(from) } else { p.src_in };
    !(low < at && at < p.src_out)
}

/// Cut `[a, b)` in `ranges`, latest first, on every unlocked picture lane.
pub fn remove_ranges(s: &mut State, ranges: &[(Ms, Ms)], own_sound: bool, quiet: &BTreeSet<Id>, ids: &mut Ids) -> Res<()> {
    let mut sorted: Vec<(Ms, Ms)> = ranges.iter().map(|&(a, b)| (a.max(0), b)).filter(|(a, b)| b > a).collect();
    sorted.sort();
    let mut merged: Vec<(Ms, Ms)> = Vec::new();
    for (a, b) in sorted {
        match merged.last_mut() {
            Some(last) if a <= last.1 => last.1 = last.1.max(b),
            _ => merged.push((a, b)),
        }
    }
    if merged.is_empty() {
        return no(Range, "no range to remove");
    }
    let open: Vec<Id> = s.pictures.iter().filter(|t| !t.locked).map(|t| t.id.clone()).collect();
    if open.is_empty() && !own_sound {
        return no(Locked, "every picture lane is locked");
    }
    let guarded: Vec<Id> = open.iter()
        .filter(|id| s.picture(id).unwrap().clips.iter().any(|c| s.sound_is_locked(id, c)))
        .cloned().collect();
    for (a, b) in merged.into_iter().rev() {
        let lanes: Vec<Id> = open.iter()
            .filter(|id| s.picture(id).unwrap().clips.iter().any(|c| c.piece.end > a))
            .cloned().collect();
        if lanes.iter().any(|id| guarded.contains(id)) {
            return no(Locked, "linked sound on a locked lane");
        }
        remove_time(s, &Cut { from: a, to: b, lanes, own_sound, gap: false }, quiet, ids)?;
    }
    Ok(())
}

fn cut_clip(c: &Clip, at: Ms, ids: &mut Ids) -> Res<[Arc<Clip>; 2]> {
    if !c.piece.holds(at) {
        return no(Boundary, "the cut must be inside the clip");
    }
    if c.piece.edge_is_uncertain(at) {
        return unpredicted("a cut within rounding distance of an edge");
    }
    match (c.piece.part(c.piece.start, at), c.piece.part(at, c.piece.end)) {
        (Some(l), Some(r)) => Ok([
            Arc::new(Clip { piece: l, ..c.clone() }),
            Arc::new(Clip { id: ids.next(), piece: r, sound: c.sound.as_ref().map(|_| ids.next()), ..c.clone() }),
        ]),
        _ => no(Boundary, "the cut is too close to an edge of the clip"),
    }
}

/// Razor on one lane, or through every unlocked picture lane.
pub fn split(s: &mut State, only: Option<(&Id, &Id)>, at: Ms, ids: &mut Ids) -> Res<()> {
    if let Some((lane, clip)) = only {
        let c = named_clip(s, lane, clip)?;
        if s.sound_is_locked(lane, &c) {
            return no(Locked, "linked sound on a locked lane");
        }
    }
    let hit = |lane: &Picture, c: &Clip| match only {
        Some((l, id)) => lane.id == *l && c.id == *id,
        None => !lane.locked && c.piece.holds(at),
    };
    let mut any = false;
    for t in &s.pictures {
        for c in t.clips.iter().filter(|c| hit(t, c)) {
            any = true;
            if s.sound_is_locked(&t.id, c) {
                return no(Locked, "linked sound on a locked lane");
            }
        }
    }
    if !any {
        return no(Boundary, "no clip to cut here");
    }
    for t in &mut s.pictures {
        let mut out = Vec::new();
        for c in &t.clips {
            let here = match only {
                Some((l, id)) => t.id == *l && c.id == *id,
                None => !t.locked && c.piece.holds(at),
            };
            if here { out.extend(cut_clip(c, at, ids)?) } else { out.push(c.clone()) }
        }
        t.clips = out;
    }
    Ok(())
}

pub fn named_clip(s: &State, lane: &Id, clip: &Id) -> Res<Arc<Clip>> {
    let Some(t) = s.picture(lane) else { return no(NotFound, "no such picture lane") };
    match t.clips.iter().find(|c| c.id == *clip) {
        None => no(NotFound, "no such clip on this lane"),
        Some(_) if t.locked => no(Locked, "the picture lane is locked"),
        Some(c) => Ok(c.clone()),
    }
}

pub fn split_sound(s: &mut State, lane: &Id, clip: &Id, at: Ms, ids: &mut Ids) -> Res<()> {
    let Some(t) = s.hearing(lane) else { return no(NotFound, "no such sound lane") };
    let Some(k) = t.sounds.iter().position(|c| c.id == *clip) else {
        return no(NotFound, "not independent sound of this lane");
    };
    if t.locked {
        return no(Locked, "the sound lane is locked");
    }
    let c = t.sounds[k].clone();
    if !c.piece.holds(at) {
        return no(Boundary, "the cut must be inside the clip");
    }
    if c.piece.edge_is_uncertain(at) {
        return unpredicted("a cut within rounding distance of an edge");
    }
    let (Some(l), Some(r)) = (c.piece.part(c.piece.start, at), c.piece.part(at, c.piece.end)) else {
        return no(Boundary, "the cut is too close to an edge of the clip");
    };
    let right = Arc::new(Sound { id: ids.next(), piece: r });
    s.hearing_mut(lane).unwrap().sounds.splice(k..=k, [Arc::new(Sound { id: c.id.clone(), piece: l }), right]);
    Ok(())
}

pub fn replace_clip(s: &mut State, lane: &Id, new: Clip) {
    let t = s.picture_mut(lane).unwrap();
    let k = t.clips.iter().position(|c| c.id == new.id).unwrap();
    t.clips[k] = Arc::new(new);
}

fn unlocked_clip(s: &State, lane: &Id, clip: &Id) -> Res<Arc<Clip>> {
    let c = named_clip(s, lane, clip)?;
    if s.sound_is_locked(lane, &c) {
        return no(Locked, "linked sound on a locked lane");
    }
    Ok(c)
}

pub fn trim(s: &mut State, lane: &Id, clip: &Id, start: Ms, end: Ms) -> Res<()> {
    let c = unlocked_clip(s, lane, clip)?;
    let limit = s.asset(&c.piece.asset).map_or(0, |a| a.duration_ms);
    if c.piece.trim_is_uncertain(start, end, limit) {
        return unpredicted("a trim within rounding distance of the end of the source");
    }
    match c.piece.trimmed(start, end, limit) {
        Some(piece) => replace_clip(s, lane, Clip { piece, ..(*c).clone() }),
        None => return no(Range, "outside the source, or empty"),
    }
    Ok(())
}

pub fn move_clips(s: &mut State, lane: &Id, clip: &Id, start: Ms, also: &[Id]) -> Res<()> {
    let c = unlocked_clip(s, lane, clip)?;
    if start < 0 {
        return no(Range, "before the start of the project");
    }
    let by = start - c.piece.start;
    let names: HashSet<&Id> = also.iter().chain([clip]).collect();
    for c in &mut s.picture_mut(lane).unwrap().clips {
        if names.contains(&c.id) {
            *c = Arc::new(Clip { piece: c.piece.moved(by), ..(**c).clone() });
        }
    }
    Ok(())
}

pub fn set_rate(s: &mut State, lane: &Id, clip: &Id, rate: i64) -> Res<()> {
    let c = unlocked_clip(s, lane, clip)?;
    if !(10..=8000).contains(&rate) {
        return no(Range, "rate outside 0.01-8");
    }
    if c.piece.rounded {
        return unpredicted("the length depends on how a source edge was rounded");
    }
    replace_clip(s, lane, Clip { piece: c.piece.at_rate(rate), ..(*c).clone() });
    Ok(())
}

/// Clips named by a selection, after a linked pair is taken as one thing.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Chosen {
    pub video: BTreeSet<Id>,
    /// Independent sound, and linked sound named by itself.
    pub audio: BTreeSet<Id>,
    pub cues: BTreeSet<Id>,
    pub alone: bool,
}

pub fn choose(s: &State, sel: &Selection) -> Chosen {
    let mut out = Chosen { cues: sel.cues.iter().cloned().collect(), alone: sel.alone, ..Default::default() };
    let named: HashSet<&Id> = sel.audio.iter().collect();
    for t in &s.hearings {
        if t.locked {
            continue;
        }
        out.audio.extend(t.sounds.iter().filter(|c| named.contains(&c.id)).map(|c| c.id.clone()));
    }
    for t in s.pictures.iter().filter(|t| !t.locked) {
        let heard = s.pair_of(&t.id).is_some_and(|p| !p.locked);
        for c in &t.clips {
            let sound_named = heard && c.sound.as_ref().is_some_and(|x| named.contains(x));
            let picture_named = sel.video.contains(&c.id);
            if picture_named || (sound_named && !sel.alone) {
                out.video.insert(c.id.clone());
            }
            if sound_named && sel.alone {
                out.audio.insert(c.sound.clone().unwrap());
            }
        }
    }
    if sel.alone {
        // Linked sound can be named by itself even when its picture lane is locked.
        for t in s.pictures.iter().filter(|t| t.locked && s.pair_of(&t.id).is_some_and(|p| !p.locked)) {
            out.audio.extend(t.clips.iter().filter_map(|c| c.sound.clone()).filter(|x| named.contains(x)));
        }
    }
    out
}

/// Move the chosen clips and captions together. Returns nothing to do when
/// every caption named is locked and no clip is chosen.
pub fn move_chosen(s: &mut State, sel: &Selection, by: Ms, locked: &BTreeSet<Id>) -> Res<()> {
    let chosen = choose(s, sel);
    // Linked sound lies where its picture lies. Whether asking for less is
    // refused or taken without effect is left to the core.
    if s.pictures.iter().flat_map(|t| &t.clips).any(|c| c.sound.as_ref().is_some_and(|x| chosen.audio.contains(x)) && !chosen.video.contains(&c.id)) {
        return unpredicted("linked sound does not move without its picture");
    }
    let cues: Vec<Id> = s.captions.iter().filter(|c| chosen.cues.contains(&c.cue.id) && !locked.contains(&c.cue.speaker_id))
        .map(|c| c.cue.id.clone()).collect();
    let first = s.pictures.iter().flat_map(|t| &t.clips).filter(|c| chosen.video.contains(&c.id)).map(|c| c.piece.start)
        .chain(s.hearings.iter().flat_map(|t| &t.sounds).filter(|c| chosen.audio.contains(&c.id)).map(|c| c.piece.start))
        .chain(s.captions.iter().filter(|c| cues.contains(&c.cue.id)).map(|c| c.cue.start_ms))
        .min();
    let Some(first) = first else { return no(Locked, "nothing that may move is selected") };
    let by = by.max(-first);
    for t in &mut s.pictures {
        for c in t.clips.iter_mut().filter(|c| chosen.video.contains(&c.id)) {
            *c = Arc::new(Clip { piece: c.piece.moved(by), ..(**c).clone() });
        }
    }
    for t in &mut s.hearings {
        for c in t.sounds.iter_mut().filter(|c| chosen.audio.contains(&c.id)) {
            *c = Arc::new(Sound { id: c.id.clone(), piece: c.piece.moved(by) });
        }
    }
    captions::shift(s, &cues, by);
    Ok(())
}

pub fn delete_chosen(s: &mut State, sel: &Selection, locked: &BTreeSet<Id>, ids: &mut Ids) -> Res<()> {
    let chosen = choose(s, sel);
    let gone = |c: &Caption| chosen.cues.contains(&c.cue.id) && !locked.contains(&c.cue.speaker_id);
    if chosen.video.is_empty() && chosen.audio.is_empty() && !s.captions.iter().any(|c| gone(c)) {
        return no(Locked, "nothing that may be deleted is selected");
    }
    let mut freed: Vec<(Id, Sound)> = Vec::new();
    for t in &mut s.pictures {
        let lane = t.id.clone();
        t.clips.retain(|c| {
            if !chosen.video.contains(&c.id) {
                return true;
            }
            // Alt+Delete of the picture leaves its sound behind as a clip of its own.
            if let (true, Some(sound)) = (chosen.alone, &c.sound) {
                if !chosen.audio.contains(sound) {
                    freed.push((lane.clone(), Sound { id: ids.next(), piece: c.piece.clone() }));
                }
            }
            false
        });
        for c in &mut t.clips {
            if c.sound.as_ref().is_some_and(|x| chosen.audio.contains(x)) {
                *c = Arc::new(Clip { sound: None, audio_enabled: false, ..(**c).clone() });
            }
        }
    }
    for (lane, sound) in freed {
        let t = s.hearings.iter_mut().find(|t| t.pair.as_deref() == Some(&lane)).unwrap();
        t.sounds.push(Arc::new(sound));
    }
    for t in &mut s.hearings {
        t.sounds.retain(|c| !chosen.audio.contains(&c.id));
    }
    s.captions.retain(|c| !gone(c));
    Ok(())
}

/// Things to be put down again somewhere else, each with the lane it came from.
#[derive(Clone, Debug, Default)]
pub struct Copied {
    pub clips: Vec<(Id, Arc<Clip>)>,
    pub sounds: Vec<(Id, Arc<Sound>)>,
    pub cues: Vec<Arc<Caption>>,
}

impl Copied {
    pub fn first(&self) -> Option<Ms> {
        self.clips.iter().map(|(_, c)| c.piece.start)
            .chain(self.sounds.iter().map(|(_, c)| c.piece.start))
            .chain(self.cues.iter().map(|c| c.cue.start_ms))
            .min()
    }
}

/// `chosen` as loose objects. A linked sound named alone becomes sound of its own.
pub fn lift(s: &State, chosen: &Chosen, skip: &BTreeSet<Id>) -> Copied {
    let mut out = Copied::default();
    for t in &s.pictures {
        for c in &t.clips {
            if chosen.video.contains(&c.id) {
                out.clips.push((t.id.clone(), c.clone()));
            } else if let Some(x) = c.sound.as_ref().filter(|x| chosen.audio.contains(*x)) {
                let lane = s.pair_of(&t.id).unwrap().id.clone();
                out.sounds.push((lane, Arc::new(Sound { id: x.clone(), piece: c.piece.clone() })));
            }
        }
    }
    for t in &s.hearings {
        out.sounds.extend(t.sounds.iter().filter(|c| chosen.audio.contains(&c.id)).map(|c| (t.id.clone(), c.clone())));
    }
    out.cues = s.captions.iter().filter(|c| chosen.cues.contains(&c.cue.id) && !skip.contains(&c.cue.speaker_id)).cloned().collect();
    out
}

pub fn put_down(s: &mut State, items: &Copied, by: Ms, ids: &mut Ids) -> Res<()> {
    let Some(first) = items.first() else { return no(Locked, "nothing to copy") };
    let by = by.max(-first);
    for (lane, c) in &items.clips {
        let new = Clip {
            id: ids.next(),
            piece: c.piece.moved(by),
            sound: c.sound.as_ref().map(|_| ids.next()),
            ..(**c).clone()
        };
        s.picture_mut(lane).unwrap().clips.push(Arc::new(new));
    }
    for (lane, c) in &items.sounds {
        s.hearing_mut(lane).unwrap().sounds.push(Arc::new(Sound { id: ids.next(), piece: c.piece.moved(by) }));
    }
    for c in &items.cues {
        let mut c = captions::shifted(c, by);
        c.cue.id = ids.next();
        c.manual_by_descent = c.cue.manual_text;
        s.captions.push(Arc::new(c));
    }
    Ok(())
}

/// A clipboard: copies, plus the lanes they came from in case those are gone.
#[derive(Clone, Debug)]
pub struct Clipboard {
    pub items: Copied,
    pub pictures: Vec<(usize, Picture)>,
    pub hearings: Vec<(usize, Hearing)>,
    pub independent_lanes: BTreeSet<Id>,
}

impl Clipboard {
    /// A clip on it needs more of its file than there is now.
    pub fn does_not_fit(&self, s: &State) -> bool {
        let too_long = |p: &Piece| s.asset(&p.asset).is_none_or(|a| p.src_out > a.duration_ms);
        self.items.clips.iter().any(|(_, c)| too_long(&c.piece)) || self.items.sounds.iter().any(|(_, c)| too_long(&c.piece))
    }
}

pub fn capture(s: &State, sel: &Selection, locked: &BTreeSet<Id>) -> Res<Clipboard> {
    let chosen = choose(s, sel);
    let heard: HashSet<&Id> = s.pictures.iter().flat_map(|t| &t.clips).filter(|c| chosen.video.contains(&c.id)).filter_map(|c| c.sound.as_ref()).collect();
    if sel.video.iter().any(|id| !chosen.video.contains(id)) || sel.audio.iter().any(|id| !chosen.audio.contains(id) && !heard.contains(id)) {
        return no(Locked, "the selection holds a locked or missing clip");
    }
    if s.pictures.iter().any(|t| t.clips.iter().any(|c| chosen.video.contains(&c.id) && s.sound_is_locked(&t.id, c))) {
        return no(Locked, "linked sound on a locked lane");
    }
    if chosen.video.is_empty() && chosen.audio.is_empty() {
        return no(Nothing, "select a clip first");
    }
    let found = s.captions.iter().filter(|c| chosen.cues.contains(&c.cue.id)).collect::<Vec<_>>();
    if found.len() != chosen.cues.len() || found.iter().any(|c| locked.contains(&c.cue.speaker_id)) {
        return no(Locked, "the selection holds a locked or missing caption");
    }
    let items = lift(s, &chosen, &BTreeSet::new());
    let used_v: HashSet<&Id> = items.clips.iter().map(|(l, _)| l).collect();
    let independent_lanes: BTreeSet<Id> = items.sounds.iter().map(|(l, _)| l.clone()).collect();
    let with_sound: HashSet<&Id> = items.clips.iter().filter(|(_, c)| c.sound.is_some()).map(|(l, _)| l).collect();
    let pictures = s.pictures.iter().enumerate().filter(|(_, t)| used_v.contains(&t.id))
        .map(|(k, t)| (k, Picture { clips: Vec::new(), ..t.clone() })).collect();
    let hearings = s.hearings.iter().enumerate()
        .filter(|(_, t)| independent_lanes.contains(&t.id) || t.pair.as_ref().is_some_and(|v| with_sound.contains(v)))
        .map(|(k, t)| (k, Hearing { sounds: Vec::new(), ..t.clone() })).collect();
    Ok(Clipboard { items, pictures, hearings, independent_lanes })
}

/// Paste is the one edit that refuses to lay sound over sound.
fn sound_would_overlap(before: &State, s: &State) -> bool {
    s.hearings.iter().filter(|t| before.hearing(&t.id).is_some()).any(|t| {
        let old: std::collections::HashMap<Id, (Ms, Ms)> = before.audio_track(before.hearing(&t.id).unwrap()).clips.into_iter()
            .map(|c| (c.id, (c.timeline_in_ms, c.timeline_out_ms))).collect();
        let now = s.audio_track(t).clips;
        now.iter().enumerate().any(|(i, a)| now[i + 1..].iter().take_while(|b| b.timeline_in_ms < a.timeline_out_ms).any(|b| {
            let by = a.timeline_out_ms.min(b.timeline_out_ms) - b.timeline_in_ms;
            let was = match (old.get(&a.id), old.get(&b.id)) {
                (Some(x), Some(y)) => (x.1.min(y.1) - x.0.max(y.0)).max(0),
                _ => 0,
            };
            by > was
        }))
    })
}

pub fn paste(s: &mut State, board: &Clipboard, at: Ms, quiet_locks: &BTreeSet<Id>, ids: &mut Ids) -> Res<()> {
    if board.items.cues.iter().any(|c| quiet_locks.contains(&c.cue.speaker_id)) {
        return no(Locked, "the captions on the clipboard are locked here");
    }
    for (k, t) in &board.pictures {
        if s.picture(&t.id).is_none() {
            s.pictures.insert((*k).min(s.pictures.len()), t.clone());
        }
    }
    for (k, t) in &board.hearings {
        if s.hearing(&t.id).is_none() {
            let mut t = t.clone();
            // Sound copied by itself brings back a lane by itself.
            if !board.pictures.iter().any(|(_, v)| Some(&v.id) == t.pair.as_ref()) {
                t.pair = None;
            }
            // A lane may already have another partner by now.
            if t.pair.as_ref().is_some_and(|v| s.pair_of(v).is_some()) {
                return unpredicted("the picture lane found another sound lane since the copy");
            }
            t.gain.clear();
            s.hearings.insert((*k).min(s.hearings.len()), t);
        }
    }
    for (_, t) in &board.pictures {
        if s.picture(&t.id).unwrap().locked {
            return no(Locked, "the target lane is locked");
        }
    }
    for lane in &board.independent_lanes {
        if s.hearing(lane).unwrap().locked {
            return no(Locked, "the target lane is locked");
        }
    }
    for (lane, c) in &board.items.clips {
        if c.sound.is_some() && s.pair_of(lane).is_none_or(|t| t.locked) {
            return no(Locked, "no unlocked sound lane is grouped with the target");
        }
    }
    if board.does_not_fit(s) {
        return no(Range, "the file was replaced by a shorter one since the copy");
    }
    let by = at.max(0) - board.items.first().expect("a clipboard is never empty");
    let before = s.clone();
    put_down(s, &board.items, by, ids)?;
    if sound_would_overlap(&before, s) {
        return no(Collision, "there is sound on this lane already");
    }
    Ok(())
}

pub fn move_to_track(s: &mut State, from: &Id, to: &Id, clips: &[Id], start: Ms) -> Res<()> {
    for lane in [from, to] {
        let Some(t) = s.picture(lane) else { return no(NotFound, "no such picture lane") };
        if t.locked || t.clips.iter().any(|c| s.sound_is_locked(lane, c)) {
            return no(Locked, "the lane or its linked sound is locked");
        }
    }
    let names: HashSet<&Id> = clips.iter().collect();
    let (taken, kept): (Vec<_>, Vec<_>) = s.picture(from).unwrap().clips.iter().cloned().partition(|c| names.contains(&c.id));
    if taken.len() != names.len() || taken.is_empty() {
        return no(NotFound, "a clip is no longer on this lane");
    }
    if start < 0 {
        return no(Range, "before the start of the project");
    }
    if from != to && s.pair_of(from).is_some() && s.pair_of(to).is_none() {
        return no(Invalid, "the target lane has no sound lane");
    }
    let by = start - taken.iter().map(|c| c.piece.start).min().unwrap();
    s.picture_mut(from).unwrap().clips = kept;
    s.picture_mut(to).unwrap().clips.extend(taken.iter().map(|c| Arc::new(Clip { piece: c.piece.moved(by), ..(**c).clone() })));
    Ok(())
}

pub fn relink(s: &mut State, asset: &Id, duration: Ms) -> Res<()> {
    let Some(k) = s.assets.iter().position(|a| a.asset_id == *asset) else { return no(NotFound, "no such asset") };
    if duration <= 0 {
        return no(Range, "a file needs a length");
    }
    let old = s.assets[k].duration_ms;
    let heard_until: Vec<Ms> = s.hearings.iter()
        .map(|t| s.audio_track(t).clips.iter().map(|c| c.timeline_out_ms).max().unwrap_or(0)).collect();
    let of_asset = |p: &Piece| p.asset == *asset && p.rounded;
    if s.pictures.iter().flat_map(|t| &t.clips).any(|c| of_asset(&c.piece)) || s.hearings.iter().flat_map(|t| &t.sounds).any(|c| of_asset(&c.piece)) {
        return unpredicted("the length depends on how a source edge was rounded");
    }
    s.assets[k].duration_ms = duration;
    for i in 0..s.pictures.len() {
        let last = s.pictures[i].clips.iter().map(|c| c.piece.end).max().unwrap_or(0);
        let refit = |c: &Arc<Clip>| {
            if c.piece.asset != *asset {
                return Some(c.clone());
            }
            let at_end = c.piece.src_out == old && c.piece.end == last && duration > old;
            c.piece.refitted(duration, at_end).map(|piece| Arc::new(Clip { piece, ..(**c).clone() }))
        };
        s.pictures[i].clips = s.pictures[i].clips.iter().filter_map(refit).collect();
    }
    for i in 0..s.hearings.len() {
        let last = heard_until[i];
        let refit = |c: &Arc<Sound>| {
            if c.piece.asset != *asset {
                return Some(c.clone());
            }
            let at_end = c.piece.src_out == old && c.piece.end == last && duration > old;
            c.piece.refitted(duration, at_end).map(|piece| Arc::new(Sound { id: c.id.clone(), piece }))
        };
        s.hearings[i].sounds = s.hearings[i].sounds.iter().filter_map(refit).collect();
    }
    Ok(())
}

pub fn detach(s: &mut State, lane: &Id, clip: &Id, ids: &mut Ids) -> Res<()> {
    let c = unlocked_clip(s, lane, clip)?;
    if c.sound.is_none() {
        return no(NotFound, "this clip has no linked sound");
    }
    let pair = s.pair_of(lane).unwrap().id.clone();
    s.hearing_mut(&pair).unwrap().sounds.push(Arc::new(Sound { id: ids.next(), piece: c.piece.clone() }));
    replace_clip(s, lane, Clip { sound: None, audio_enabled: false, ..(*c).clone() });
    Ok(())
}

pub fn set_key(s: &mut State, lane: &Id, clip: &Id, source_ms: Ms, value: Option<i64>) -> Res<()> {
    let c = named_clip(s, lane, clip)?;
    let mut keys = c.keys.clone();
    let place = keys.binary_search_by_key(&source_ms, |k| k.source_ms);
    match (value, place) {
        (Some(permille), Ok(i)) => keys[i].permille = permille,
        (Some(permille), Err(i)) => {
            let limit = s.asset(&c.piece.asset).map_or(0, |a| a.duration_ms);
            if source_ms < 0 || source_ms > limit {
                return no(Range, "outside the source");
            }
            keys.insert(i, VideoKey { source_ms, permille })
        }
        (None, Ok(i)) => drop(keys.remove(i)),
        (None, Err(_)) => return no(NotFound, "no key here"),
    }
    replace_clip(s, lane, Clip { keys, ..(*c).clone() });
    Ok(())
}

pub fn set_gain(s: &mut State, lane: &Id, time_ms: Ms, value: Option<i64>) -> Res<()> {
    let Some(t) = s.hearing(lane) else { return no(NotFound, "no such sound lane") };
    if t.locked || t.pair.as_ref().and_then(|v| s.picture(v)).is_some_and(|v| v.locked) {
        return no(Locked, "the sound lane is locked");
    }
    let t = s.hearing_mut(lane).unwrap();
    match (value, t.gain.binary_search_by_key(&time_ms, |k| k.time_ms)) {
        (Some(_), Ok(_)) => return no(Collision, "there is a key at this time"),
        (Some(centi_db), Err(_)) if !(GAIN_LIMITS.0..=GAIN_LIMITS.1).contains(&centi_db) => return no(Range, "louder or softer than a key can be"),
        (Some(centi_db), Err(i)) => {
            if time_ms < 0 {
                return no(Range, "negative time");
            }
            t.gain.insert(i, GainKey { time_ms, centi_db })
        }
        (None, Ok(i)) => drop(t.gain.remove(i)),
        (None, Err(_)) => return no(NotFound, "no key here"),
    }
    Ok(())
}

/// Lane upkeep after any media edit.
///
/// Every picture lane has a sound lane grouped with it, except a lane whose
/// clips all carry no sound: that one gives an empty partner back, unless a
/// person has put volume keys on it. A clip
/// that should sound and has none yet gets its linked sound.
pub fn settle(s: &mut State, ids: &mut Ids) {
    for i in 0..s.pictures.len() {
        let lane = &s.pictures[i];
        let silent = !lane.clips.is_empty() && lane.clips.iter().all(|c| !c.audio_enabled);
        let pair = s.hearings.iter().position(|t| t.pair.as_deref() == Some(&lane.id));
        match pair {
            Some(k) if silent && !s.hearings[k].locked && s.hearings[k].gain.is_empty() && s.lane_is_empty(&s.hearings[k]) => {
                s.hearings.remove(k);
                continue;
            }
            None if silent => continue,
            None => {
                let used: HashSet<&str> = s.hearings.iter().map(|t| t.id.as_str()).collect();
                let wanted = format!("A{}", i + 1);
                let id = if !used.contains(wanted.as_str()) {
                    wanted
                } else {
                    let top = s.hearings.iter().filter_map(|t| t.id.strip_prefix('A').and_then(|n| n.parse::<u64>().ok())).max().unwrap_or(0);
                    format!("A{}", top + 1)
                };
                let pair = Some(lane.id.clone());
                s.hearings.push(Hearing { id, locked: false, pair, sounds: Vec::new(), gain: Vec::new() });
            }
            Some(_) => {}
        }
        for k in 0..s.pictures[i].clips.len() {
            let c = s.pictures[i].clips[k].clone();
            if c.audio_enabled && c.sound.is_none() && s.asset(&c.piece.asset).is_some_and(|a| a.has_audio) {
                s.pictures[i].clips[k] = Arc::new(Clip { sound: Some(ids.next()), ..(*c).clone() });
            }
        }
    }
}

/// Lanes emptied by this edit go away together with their empty partner.
/// The first picture and sound lanes, locked lanes and lanes with volume
/// keys stay.
pub fn drop_emptied_lanes(before: &State, s: &mut State) {
    let had_clips = |id: &str| before.picture(id).is_some_and(|t| !t.clips.is_empty());
    let had_sound = |id: &str| before.hearing(id).is_some_and(|t| !before.lane_is_empty(t));
    let now_empty = s.pictures.iter().any(|t| had_clips(&t.id) && t.clips.is_empty())
        || s.hearings.iter().any(|t| had_sound(&t.id) && s.lane_is_empty(t));
    if !now_empty {
        return;
    }
    let spare = |t: &Hearing| s.lane_is_empty(t) && !t.locked && t.id != "A1" && t.gain.is_empty();
    let mut pictures: HashSet<Id> = HashSet::new();
    let mut hearings: HashSet<Id> = HashSet::new();
    for t in &s.pictures {
        let partner = s.pair_of(&t.id);
        if t.clips.is_empty() && !t.locked && t.id != "V1" && had_clips(&t.id) && partner.is_none_or(spare) {
            pictures.insert(t.id.clone());
            hearings.extend(partner.map(|p| p.id.clone()));
        }
    }
    for t in s.hearings.iter().filter(|t| t.pair.is_none()) {
        if spare(t) && had_sound(&t.id) {
            hearings.insert(t.id.clone());
        }
    }
    s.pictures.retain(|t| !pictures.contains(&t.id));
    s.hearings.retain(|t| !hearings.contains(&t.id));
}

/// Replacing a file and releasing sound work on the lanes that are there;
/// neither takes a lane away.
pub fn drop_emptied_lanes_unless(before: &State, s: &mut State, command: &tl_contract::Command) {
    use tl_contract::Command::*;
    if !matches!(command, RelinkAsset { .. } | DetachAudio { .. } | SetRate { .. }) {
        drop_emptied_lanes(before, s);
    }
}
