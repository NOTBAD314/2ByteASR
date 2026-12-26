//! Reference model of the timeline core.
//!
//! Written to be read, not to be fast. Every commit keeps a complete copy of
//! the project, so undo, redo and branches need no inverse operations and
//! cannot be wrong in the way a real core's can. Nothing here was ported from
//! a core: positions are computed from "what is left after this time is taken
//! out", linked sound has no position of its own, and source times come from
//! one exact rational line per clip.
//!
//! The rules themselves are in `CONTRACT.md`, each with its origin.

pub mod captions;
pub mod media;
pub mod piece;
pub mod state;

use state::*;
use std::collections::{BTreeSet, HashMap, HashSet};
use std::sync::Arc;
use tl_contract::command::{JobRequest, LaneKind};
use tl_contract::{Command, Cue, Envelope, Id, Project, Reject, RejectCode, RejectCode::*};

pub type Res<T> = Result<T, Reject>;

pub fn no<T>(code: RejectCode, message: &str) -> Res<T> {
    Err(Reject::new(code, message))
}

/// The contract gives no answer here; the harness skips such a command.
pub fn unpredicted<T>(message: &str) -> Res<T> {
    no(Unpredicted, message)
}

/// Names for new objects: `n{step}-{k}`. They depend only on the step that
/// made them, so taking other steps out of a failing run renames nothing.
pub struct Ids {
    step: u64,
    k: u32,
}

impl Ids {
    pub fn next(&mut self) -> Id {
        self.k += 1;
        format!("n{}-{}", self.step, self.k)
    }
}

pub const UNDO_LIMIT: usize = 500;

#[derive(Clone, Debug)]
struct Job {
    revision: u64,
    request: JobRequest,
    /// What each caption looked like when the job started.
    seen: HashMap<Id, Seen>,
}

#[derive(Clone, Debug)]
struct Seen {
    cue: Cue,
    around: Around,
}

/// The caption with up to three neighbours on each side, in order of time: a
/// translation is made from all of them.
#[derive(Clone, Debug, PartialEq)]
struct Around {
    rows: Vec<(Id, String, Id, i64, i64)>,
    /// Captions of the same time have no order of their own. Where such a
    /// group reaches over the edge, `rows` holds all of it and this is false.
    sure: bool,
}

fn around(s: &State, id: &Id) -> Around {
    let mut rows: Vec<&Cue> = s.captions.iter().map(|c| &c.cue).filter(|c| !c.text.trim().is_empty()).collect();
    rows.sort_by(|a, b| (a.start_ms, a.end_ms, &a.id).cmp(&(b.start_ms, b.end_ms, &b.id)));
    let Some(k) = rows.iter().position(|c| c.id == *id) else { return Around { rows: vec![], sure: true } };
    let same = |a: usize, b: usize| (rows[a].start_ms, rows[a].end_ms) == (rows[b].start_ms, rows[b].end_ms);
    // The first and the last place this caption can have among its equals.
    let first = (0..=k).rev().take_while(|&i| same(i, k)).last().unwrap();
    let last = (k..rows.len()).take_while(|&i| same(i, k)).last().unwrap();
    let (near, far) = (first.saturating_sub(3), (last + 3).min(rows.len() - 1));
    let low = (0..=near).rev().take_while(|&i| same(i, near)).last().unwrap();
    let high = (far..rows.len()).take_while(|&i| same(i, far)).last().unwrap();
    Around {
        rows: rows[low..=high].iter().map(|c| (c.id.clone(), c.text.clone(), c.speaker_id.clone(), c.start_ms, c.end_ms)).collect(),
        sure: first == last && low == near && high == far,
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Reply {
    Committed,
    Duplicate,
    /// Accepted, and the project is unchanged by design (a copy, a job start).
    Silent,
}

#[derive(Clone)]
pub struct Model {
    pub project_id: Id,
    pub state: Arc<State>,
    /// Workspace switch outside undo; see the contract.
    pub locked_speakers: BTreeSet<Id>,
    pub revision: u64,
    /// The state after each commit, by the step that made it. 0 is the start.
    nodes: HashMap<u64, Arc<State>>,
    /// Undo positions, oldest first, as commit names.
    stack: Vec<u64>,
    at: usize,
    /// What was committed under each request id.
    done: HashMap<Id, Command>,
    jobs: HashMap<u64, Job>,
    /// The revision that last changed each caption or its translation. Undo
    /// is a change too: it does not make an old result fresh again.
    touched: HashMap<Id, u64>,
    clipboard: Option<Arc<media::Clipboard>>,
}

impl Model {
    pub fn open(p: &Project) -> Model {
        let mut state = State::from_project(p);
        // Opening materialises missing linked sound, as every edit does.
        media::settle(&mut state, &mut Ids { step: 0, k: 0 });
        state.sort();
        let state = Arc::new(state);
        Model {
            project_id: p.project_id.clone(),
            state: state.clone(),
            locked_speakers: p.locked_speakers.iter().cloned().collect(),
            revision: 0,
            nodes: HashMap::from([(0, state)]),
            stack: vec![0],
            at: 0,
            done: HashMap::new(),
            jobs: HashMap::new(),
            touched: HashMap::new(),
            clipboard: None,
        }
    }

    pub fn view(&self) -> Project {
        self.state.to_project(&self.project_id, &self.locked_speakers)
    }

    /// Clips whose source edges came from rounding at another speed.
    pub fn rounded(&self) -> HashSet<Id> {
        let s = &self.state;
        s.pictures.iter().flat_map(|t| &t.clips).filter(|c| c.piece.rounded).flat_map(|c| [Some(c.id.clone()), c.sound.clone()]).flatten()
            .chain(s.hearings.iter().flat_map(|t| &t.sounds).filter(|c| c.piece.rounded).map(|c| c.id.clone())).collect()
    }

    /// Captions whose translation was divided or joined by an estimate.
    pub fn estimated(&self) -> HashMap<Id, Estimated> {
        self.state.captions.iter().filter_map(|c| c.estimated.clone().map(|e| (c.cue.id.clone(), e))).collect()
    }

    /// Captions whose manual mark was handed down by another caption.
    pub fn manual_by_descent(&self) -> HashSet<Id> {
        self.state.captions.iter().filter(|c| c.manual_by_descent).map(|c| c.cue.id.clone()).collect()
    }
    pub fn clipboard(&self) -> Option<&media::Clipboard> {
        self.clipboard.as_deref()
    }

    pub fn head(&self) -> u64 {
        self.stack[self.at]
    }
    /// The state that redo would bring back.
    pub fn undone(&self) -> Option<u64> {
        self.stack.get(self.at + 1).copied()
    }
    pub fn can_undo(&self) -> bool {
        self.at > 0
    }
    pub fn can_redo(&self) -> bool {
        self.at + 1 < self.stack.len()
    }
    pub fn node_names(&self) -> Vec<u64> {
        let mut names: Vec<u64> = self.nodes.keys().copied().collect();
        names.sort();
        names
    }
    pub fn node_state(&self, name: u64) -> Option<&Arc<State>> {
        self.nodes.get(&name)
    }
    pub fn has_clipboard(&self) -> bool {
        self.clipboard.is_some()
    }
    /// The captions a background job was started for.
    pub fn job_captions(&self, job: u64) -> &[Id] {
        match self.jobs.get(&job).map(|j| &j.request) {
            Some(JobRequest::Translate { cues, .. } | JobRequest::Proofread { cues, .. }) => cues,
            _ => &[],
        }
    }
    pub fn is_proofread(&self, job: u64) -> bool {
        matches!(self.jobs.get(&job).map(|j| &j.request), Some(JobRequest::Proofread { .. }))
    }
    pub fn job_revision(&self, job: u64) -> Option<u64> {
        self.jobs.get(&job).map(|j| j.revision)
    }

    /// Save, close, open: undo starts over, branches and the project stay,
    /// jobs and the clipboard belong to the closed window.
    pub fn reopen(&mut self) {
        self.stack = vec![self.head()];
        self.at = 0;
        self.jobs.clear();
        self.clipboard = None;
    }

    pub fn submit(&mut self, step: u64, envelope: &Envelope) -> Res<Reply> {
        if envelope.project_id != self.project_id {
            return no(WrongProject, "sent to another project");
        }
        match self.done.get(&envelope.request_id) {
            Some(c) if *c == envelope.command => return Ok(Reply::Duplicate),
            Some(_) => return no(Invalid, "this request id belongs to another command"),
            None => {}
        }
        if envelope.base_revision != self.revision {
            return no(Stale, "the project has changed since");
        }
        let reply = self.apply(step, &envelope.command)?;
        self.done.insert(envelope.request_id.clone(), envelope.command.clone());
        Ok(reply)
    }

    /// What would happen, without doing it. For choosing test inputs.
    pub fn probe(&self, command: &Command) -> Res<()> {
        use Command::*;
        match command {
            Undo => if self.at == 0 { no(Nothing, "") } else { Ok(()) },
            Redo => if self.can_redo() { Ok(()) } else { no(Nothing, "") },
            Checkout { node } if !self.nodes.contains_key(node) => unpredicted("not the name of a state"),
            Checkout { node } => if *node == self.head() { no(Nothing, "") } else { Ok(()) },
            ClipboardCopy { selection } => media::capture(&self.state, selection, &self.locked_speakers).map(|_| ()),
            StartJob { .. } => Ok(()),
            SetSpeakerLock { speaker, locked } => if self.locked_speakers.contains(speaker) == *locked { unpredicted("no change") } else { Ok(()) },
            _ => {
                self.after(u64::MAX, command).map(|_| ())
            }
        }
    }

    fn after(&self, step: u64, command: &Command) -> Res<State> {
        let mut next = (*self.state).clone();
        self.edit(&mut next, step, command)?;
        next.sort();
        if next == *self.state {
            return unpredicted("no change");
        }
        if next.captions.iter().any(|c| c.cue.words.iter().any(|w| w.start_ms < 0)) {
            return unpredicted("a word outside its caption would start before the project");
        }
        if next.captions.iter().any(|c| !c.replaced.is_empty() && c.off_its_words()) {
            return unpredicted("a corrected caption away from all of its words");
        }
        Ok(next)
    }

    /// For a core that is known to lose the word times of a caption at this
    /// point: go on from what it has.
    pub fn forget_words(&mut self, id: &Id) {
        self.adopt_words(id, &[]);
    }

    /// The words this caption was heard with, on its present clock.
    pub fn heard(&self, id: &Id) -> Vec<(tl_contract::Ms, tl_contract::Ms)> {
        self.state.caption(id).map_or_else(Vec::new, |c| c.heard.clone())
    }

    /// Go on with the word times a core has, where it is known to differ.
    pub fn adopt_words(&mut self, id: &Id, words: &[tl_contract::Word]) {
        let mut state = (*self.state).clone();
        let Some(k) = state.captions.iter().position(|c| c.cue.id == *id) else { return };
        let mut c = (*state.captions[k]).clone();
        c.cue.words = words.to_vec();
        c.replaced.clear();
        state.captions[k] = Arc::new(c);
        self.state = Arc::new(state);
        self.nodes.insert(self.head(), self.state.clone());
    }

    fn quiet(&self, s: &State) -> BTreeSet<Id> {
        self.locked_speakers.union(&s.ripple_off).cloned().collect()
    }

    fn apply(&mut self, step: u64, command: &Command) -> Res<Reply> {
        use Command::*;
        match command {
            Undo if self.at == 0 => return no(Nothing, "nothing to undo"),
            Undo => self.at -= 1,
            Redo if self.at + 1 == self.stack.len() => return no(Nothing, "nothing to redo"),
            Redo => self.at += 1,
            Checkout { node } if !self.nodes.contains_key(node) => return unpredicted("not the name of a state"),
            Checkout { node } if *node == self.head() => return no(Nothing, "already there"),
            Checkout { node } => self.push(*node),
            ClipboardCopy { selection } => {
                self.clipboard = Some(Arc::new(media::capture(&self.state, selection, &self.locked_speakers)?));
                return Ok(Reply::Silent);
            }
            StartJob { job, request } => {
                let mut seen = HashMap::new();
                if let JobRequest::Translate { cues, texts } | JobRequest::Proofread { cues, texts } = request {
                    if cues.is_empty() || cues.len() != texts.len() {
                        return no(Invalid, "one text per caption");
                    }
                    for id in cues {
                        let Some(c) = self.state.caption(id) else { return no(NotFound, "no such caption") };
                        seen.insert(id.clone(), Seen { cue: c.cue.clone(), around: around(&self.state, id) });
                    }
                }
                self.jobs.insert(*job, Job { revision: self.revision, request: request.clone(), seen });
                return Ok(Reply::Silent);
            }
            SetSpeakerLock { speaker, locked } => {
                let changed = if *locked { self.locked_speakers.insert(speaker.clone()) } else { self.locked_speakers.remove(speaker) };
                if !changed {
                    return unpredicted("no change");
                }
                self.revision += 1;
                return Ok(Reply::Committed);
            }
            _ => {
                let next = self.after(step, command)?;
                self.nodes.insert(step, Arc::new(next));
                self.push(step);
            }
        }
        let next = self.nodes[&self.head()].clone();
        let before = std::mem::replace(&mut self.state, next);
        self.revision += 1;
        self.note_changes(&before);
        Ok(Reply::Committed)
    }

    fn note_changes(&mut self, before: &State) {
        let old: HashMap<&Id, &Arc<Caption>> = before.captions.iter().map(|c| (&c.cue.id, c)).collect();
        for c in &self.state.captions {
            let same = old.get(&c.cue.id).is_some_and(|o| Arc::ptr_eq(o, c) || o.cue == c.cue);
            if !same {
                self.touched.insert(c.cue.id.clone(), self.revision);
            }
        }
    }

    fn push(&mut self, node: u64) {
        self.stack.truncate(self.at + 1);
        self.stack.push(node);
        if self.stack.len() > UNDO_LIMIT + 1 {
            self.stack.remove(0);
        }
        self.at = self.stack.len() - 1;
    }

    fn edit(&self, s: &mut State, step: u64, command: &Command) -> Res<()> {
        use Command::*;
        let ids = &mut Ids { step, k: 0 };
        let locked = &self.locked_speakers;
        let quiet = &self.quiet(s);
        let is_media = match command {
            RippleStart { at, track } | RippleEnd { at, track } => {
                let cut = media::find_cut(s, *at, matches!(command, RippleStart { .. }), track.as_ref(), quiet)?;
                media::remove_time(s, &cut, quiet, ids)?;
                true
            }
            RippleRanges { ranges, independent_audio } => {
                media::remove_ranges(s, ranges, *independent_audio, quiet, ids)?;
                true
            }
            SplitAt { at } => { media::split(s, None, *at, ids)?; true }
            SplitClip { track, clip, at } => { media::split(s, Some((track, clip)), *at, ids)?; true }
            SplitAudio { track, clip, at } => { media::split_sound(s, track, clip, *at, ids)?; true }
            TrimClip { track, clip, start, end } => { media::trim(s, track, clip, *start, *end)?; true }
            MoveClips { track, clip, start, also } => { media::move_clips(s, track, clip, *start, also)?; true }
            MoveSelection { selection, delta } => { media::move_chosen(s, selection, *delta, locked)?; true }
            DeleteSelection { selection } => { media::delete_chosen(s, selection, locked, ids)?; true }
            CopySelection { selection, delta } => {
                let items = media::lift(s, &media::choose(s, selection), locked);
                media::put_down(s, &items, *delta, ids)?;
                true
            }
            ClipboardPaste { at } => {
                let Some(board) = self.clipboard.clone() else { return no(Nothing, "the clipboard is empty") };
                media::paste(s, &board, *at, locked, ids)?;
                true
            }
            MoveToTrack { from, to, clips, start } => { media::move_to_track(s, from, to, clips, *start)?; true }
            SetRate { track, clip, rate_milli } => { media::set_rate(s, track, clip, *rate_milli)?; true }
            RelinkAsset { asset, duration_ms } => { media::relink(s, asset, *duration_ms)?; true }
            DetachAudio { track, clip } => { media::detach(s, track, clip, ids)?; true }
            SetVideoKey { track, clip, source_ms, permille } => { media::set_key(s, track, clip, *source_ms, Some(*permille))?; false }
            DeleteVideoKey { track, clip, source_ms } => { media::set_key(s, track, clip, *source_ms, None)?; false }
            SetGainKey { track, time_ms, centi_db } => { media::set_gain(s, track, *time_ms, Some(*centi_db))?; false }
            DeleteGainKey { track, time_ms } => {
                media::set_gain(s, track, *time_ms, None)?;
                // Without its last key, an empty lane of silent pictures is a spare one again.
                media::settle(s, ids);
                false
            }
            SetTrackLock { lane: LaneKind::Video, track, locked } => {
                let Some(t) = s.picture_mut(track) else { return no(NotFound, "no such picture lane") };
                t.locked = *locked;
                if let Some(p) = s.hearings.iter_mut().find(|t| t.pair.as_ref() == Some(track)) {
                    p.locked = *locked;
                }
                if !locked { media::settle(s, ids) }
                false
            }
            SetTrackLock { lane: LaneKind::Audio, track, locked } => {
                let Some(t) = s.hearing_mut(track) else { return no(NotFound, "no such sound lane") };
                t.locked = *locked;
                // Unlocked, an empty lane of silent pictures is a spare one again.
                if !locked { media::settle(s, ids) }
                false
            }
            SetCaptionRipple { speaker, follows } => {
                if *follows { s.ripple_off.remove(speaker) } else { s.ripple_off.insert(speaker.clone()) };
                false
            }
            SplitCue { cue, at, chars } => { captions::split(s, cue, *at, *chars, locked, ids)?; false }
            MergeCues { cues } => { captions::merge(s, cues, locked)?; false }
            DeleteCues { cues } => { captions::delete(s, cues, locked)?; false }
            AddCue { start, end, text, speaker } => {
                if *start < 0 || end <= start || text.trim().is_empty() {
                    return no(Range, "a caption needs text and time");
                }
                if locked.contains(speaker) {
                    return no(Locked, "the caption lane is locked");
                }
                s.captions.push(Arc::new(Caption {
                    cue: tl_contract::Cue {
                        id: ids.next(), start_ms: *start, end_ms: *end, text: text.clone(), speaker_id: speaker.clone(),
                        manual_text: false, words: Vec::new(), translation: String::new(), manual_translation: false,
                    },
                    estimated: None, cleared: false, heard: Vec::new(),
                    manual_by_descent: false,
                    replaced: BTreeSet::new(),
                }));
                false
            }
            EditWord { cue, word, text } => { captions::edit_word(s, cue, *word, text, locked)?; false }
            SetCueInterval { cue, start, end, speaker } => { captions::set_interval(s, cue, *start, *end, speaker, locked)?; false }
            ShiftCues { cues, delta } => {
                if cues.iter().any(|id| s.caption(id).is_none()) {
                    return no(NotFound, "no such caption");
                }
                let selection = tl_contract::Selection { cues: cues.clone(), ..Default::default() };
                media::move_chosen(s, &selection, *delta, locked)?;
                false
            }
            SetTranslation { cue, text } => {
                match s.caption(cue) {
                    None => return no(NotFound, "no such caption"),
                    Some(c) if locked.contains(&c.cue.speaker_id) => return no(Locked, "the caption lane is locked"),
                    Some(_) => {}
                }
                // Lines are trimmed, blank ones dropped; no text at all takes the translation away.
                if text.trim().is_empty() && s.caption(cue).is_some_and(|c| c.estimated.is_some()) {
                    return unpredicted("this part of a divided translation may be empty already");
                }
                if text.trim().is_empty() && s.caption(cue).is_some_and(|c| c.cue.translation.is_empty()) {
                    return no(Nothing, "there is no translation to take away");
                }
                let text: Vec<&str> = text.lines().map(str::trim).filter(|l| !l.is_empty()).collect();
                write_translation(s, cue, &text.join("\n"), true);
                false
            }
            DeliverJob { job } => {
                let Some(job) = self.jobs.get(job).cloned() else { return no(NotFound, "no such job") };
                deliver(s, &job, self.revision, &self.touched, locked, quiet, ids)?
            }
            _ => unreachable!("handled before"),
        };
        if is_media {
            media::settle(s, ids);
            s.sort();
            check_result(&self.state, s)?;
            media::drop_emptied_lanes_unless(&self.state, s, command);
            media::settle(s, ids);
        }
        Ok(())
    }
}

fn write_translation(s: &mut State, cue: &Id, text: &str, manual: bool) {
    let k = s.captions.iter().position(|c| c.cue.id == *cue).unwrap();
    let mut c = (*s.captions[k]).clone();
    c.cue.translation = text.to_string();
    c.cue.manual_translation = manual && !text.is_empty();
    c.cleared = manual && text.is_empty();
    c.estimated = None;
    s.captions[k] = Arc::new(c);
}

/// A result is written only where its input is still what it was. What a
/// person did in the meantime always wins. Returns whether media changed.
fn deliver(s: &mut State, job: &Job, revision: u64, touched: &HashMap<Id, u64>, locked: &BTreeSet<Id>, quiet: &BTreeSet<Id>, ids: &mut Ids) -> Res<bool> {
    let mut written = 0;
    match &job.request {
        JobRequest::Cut { ranges } => {
            if job.revision != revision {
                return no(Stale, "the timeline changed since the proposal");
            }
            media::remove_ranges(s, ranges, false, quiet, ids)?;
            return Ok(true);
        }
        JobRequest::Translate { cues, texts } => {
            for (id, text) in cues.iter().zip(texts) {
                let Some(c) = s.caption(id).cloned() else { continue };
                let untouched = touched.get(id).is_none_or(|r| *r <= job.revision);
                if !untouched && job.seen[id].cue == c.cue && job.seen[id].around == around(s, id) {
                    return unpredicted("whether a result still counts after a change was taken back");
                }
                if !untouched || locked.contains(&c.cue.speaker_id) || c.cue.manual_translation || c.cleared {
                    continue;
                }
                let (then, now) = (&job.seen[id].around, around(s, id));
                if then.rows != now.rows && !(then.sure && now.sure) {
                    return unpredicted("which of several captions of one time the translation was made from");
                }
                let current = then.rows == now.rows;
                if current && c.estimated.as_ref().is_some_and(|e| e.manual) {
                    return unpredicted("whether this part of a person's divided translation is empty and may be filled");
                }
                if current {
                    write_translation(s, id, text, false);
                    written += 1;
                }
            }
        }
        JobRequest::Proofread { cues, texts } => {
            for (id, text) in cues.iter().zip(texts) {
                let Some(c) = s.caption(id).cloned() else { continue };
                let (was, is) = (&job.seen[id].cue, &c.cue);
                let same = (&was.text, was.start_ms, was.end_ms, &was.speaker_id) == (&is.text, is.start_ms, is.end_ms, &is.speaker_id);
                if !same || locked.contains(&c.cue.speaker_id) || c.cue.text == *text {
                    continue;
                }
                let mut c = (*c).clone();
                match replaced_word(&c, text) {
                    Some((word, new)) => captions::put_word(&mut c, word, &new),
                    None => return unpredicted("the correction is not one replaced word"),
                }
                // Adopting a correction is a person's decision about this text.
                c.cue.manual_text = true;
                c.manual_by_descent = false;
                let k = s.captions.iter().position(|x| x.cue.id == *id).unwrap();
                s.captions[k] = Arc::new(c);
                written += 1;
            }
        }
    }
    if written == 0 { no(Stale, "nothing the result was made for is left") } else { Ok(false) }
}

/// Which single word was replaced, and by what.
fn replaced_word(c: &Caption, text: &str) -> Option<(usize, String)> {
    let (old, new): (Vec<char>, Vec<char>) = (c.cue.text.chars().collect(), text.chars().collect());
    c.cue.words.iter().enumerate().find_map(|(i, w)| {
        let tail = old.len() - w.char_end;
        let fits = new.len() > w.char_start + tail && new[..w.char_start] == old[..w.char_start] && new[new.len() - tail..] == old[w.char_end..];
        fits.then(|| (i, new[w.char_start..new.len() - tail].iter().collect()))
    })
}

/// What no media edit may produce, whatever it was.
fn check_result(before: &State, s: &State) -> Res<()> {
    // Clips that already overlapped on their lane may go on doing so.
    let old: HashMap<&Id, (&Id, &Clip)> = before.pictures.iter().flat_map(|t| t.clips.iter().map(|c| (&c.id, (&t.id, &**c)))).collect();
    for t in &s.pictures {
        for (i, c) in t.clips.iter().enumerate() {
            if c.piece.start < 0 {
                return no(Range, "before the start of the project");
            }
            for d in t.clips[i + 1..].iter().take_while(|d| d.piece.start < c.piece.end) {
                let now = c.piece.end.min(d.piece.end) - d.piece.start;
                let was = match (old.get(&c.id), old.get(&d.id)) {
                    (Some((l, x)), Some((m, y))) if l == m => (x.piece.end.min(y.piece.end) - x.piece.start.max(y.piece.start)).max(0),
                    _ => 0,
                };
                if now > was {
                    return no(Collision, "there is a clip on this lane already");
                }
            }
        }
    }
    if s.hearings.iter().flat_map(|t| &t.sounds).any(|c| c.piece.start < 0) {
        return no(Range, "before the start of the project");
    }
    for t in before.pictures.iter().filter(|t| t.locked) {
        if s.picture(&t.id) != Some(t) {
            return no(Locked, "a locked picture lane would change");
        }
    }
    for t in before.hearings.iter().filter(|t| t.locked) {
        if s.hearing(&t.id).map(|x| s.audio_track(x)) != Some(before.audio_track(t)) {
            return no(Locked, "a locked sound lane would change");
        }
    }
    Ok(())
}
