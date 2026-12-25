//! Chooses the next step from what the project looks like now.
//!
//! A command is only sent when the model says it changes something, or, now
//! and then, when it says the command must be refused. Commands that would do
//! nothing are thrown away before they are sent and never counted, except for
//! a few at the very end of a sequence that must leave the project alone.

use crate::case::{Act, Step};
use crate::project_gen::{Scenario, Style};
use crate::rng::Rng;
use crate::stats::Stats;
use std::collections::{HashSet, VecDeque};
use tl_contract::command::{JobRequest, LaneKind};
use tl_contract::*;
use tl_model::state::{Caption, Clip, Hearing, Picture, State};
use tl_model::Model;

pub struct Generator {
    pub rng: Rng,
    scenario: Scenario,
    connected: HashSet<String>,
    known: HashSet<String>,
    persistence: bool,
    copies: bool,
    /// Kinds still to come from a recipe.
    queue: VecDeque<&'static str>,
    /// Where the last edit happened. Combinations need edits that meet.
    focus: Ms,
    jobs: Vec<u64>,
    sent: Vec<u64>,
    has_copy: bool,
    speakers: Vec<Id>,
    style: Style,
    revision: u64,
    /// A translation was typed, divided or joined since the project was opened.
    typed_translation: bool,
    /// History before this step cannot be reached any more (CLOSED_HISTORY).
    closed_before: u64,
    /// Steps that typed text, and whether one was undone since.
    typed: HashSet<u64>,
    text_undone: bool,
    /// A correction was adopted.
    adopted: bool,
}

/// Names of differences a core may declare as already reported. REPORT.md
/// describes each; the regression tests prove each on its own.
pub const REPLACED_WORDS: &str = "adjacent_replaced_words";
pub const MAIN_GROWS: &str = "main_asset_takes_timeline_length";
pub const CLOSED_HISTORY: &str = "history_closed_after_manual_translation_and_reopen";
pub const HISTORY_WITHOUT_ADOPTED: &str = "history_misses_adopted_corrections";
pub const HISTORY_AFTER_UNDO: &str = "history_closed_after_undone_text_edit";
pub const LOCKED_RESULTS: &str = "background_results_on_locked_captions";
pub const LOCKED_DETACH: &str = "detach_changes_locked_sound_lane";
pub const LOCKED_RELINK: &str = "relink_changes_locked_lanes";
pub const STALE_CLIPBOARD: &str = "paste_past_the_end_of_a_replaced_file";
pub const JOINED_WORDS: &str = "joining_moved_captions_loses_word_times";
pub const MANUAL_LOST: &str = "manual_mark_lost_when_captions_divide_or_join";

/// Commands that are only interesting one after the other.
const RECIPES: &[&[&str]] = &[
    &["split_at", "ripple_start", "undo", "redo"],
    &["split_at", "split_at", "delete_selection", "ripple_end"],
    &["ripple_start", "ripple_end", "undo", "undo", "ripple_end", "checkout"],
    &["split_cue", "ripple_start", "merge_cues"],
    &["split_cue", "edit_word", "merge_cues", "undo"],
    &["edit_word", "ripple_end", "shift_cues", "split_cue"],
    &["start_translate", "edit_word", "deliver_job"],
    &["start_translate", "set_translation", "deliver_job", "undo", "deliver_job"],
    &["start_translate", "split_cue", "deliver_job", "undo"],
    &["start_translate", "merge_cues", "deliver_job"],
    &["start_proofread", "ripple_start", "deliver_job"],
    &["start_proofread", "deliver_job", "ripple_end", "undo", "undo"],
    &["start_ai_cut", "deliver_job", "undo", "redo"],
    &["start_ai_cut", "trim_clip", "deliver_job"],
    &["start_ai_cut", "ripple_start", "undo", "deliver_job"],
    &["clipboard_copy", "ripple_start", "clipboard_paste", "undo"],
    &["clipboard_copy", "delete_selection", "clipboard_paste", "ripple_end"],
    &["clipboard_copy", "relink_asset", "clipboard_paste"],
    &["detach_audio", "move_clips", "ripple_start", "split_audio"],
    &["detach_audio", "delete_selection", "undo", "clipboard_paste"],
    &["detach_audio", "split_at", "move_to_track", "undo"],
    &["set_track_lock", "ripple_start", "set_track_lock", "ripple_start"],
    &["set_speaker_lock", "ripple_end", "set_speaker_lock", "undo"],
    &["set_caption_ripple", "ripple_start", "undo", "undo"],
    &["set_rate", "split_at", "ripple_start", "trim_clip"],
    &["set_rate", "split_at", "split_at", "split_at", "undo", "set_rate"],
    &["set_video_key", "split_at", "ripple_start", "delete_video_key"],
    &["set_gain_key", "ripple_start", "delete_gain_key", "undo"],
    &["relink_asset", "trim_clip", "undo", "undo"],
    &["trim_clip", "split_at", "trim_clip", "trim_clip"],
    &["move_to_track", "undo", "copy_selection", "delete_selection"],
    &["undo", "undo", "add_cue", "checkout", "redo"],
    &["undo", "split_at", "checkout", "undo", "checkout"],
    &["ripple_start", "reopen", "checkout", "undo"],
    &["split_cue", "reopen", "merge_cues", "checkout"],
    &["ripple_ranges", "resend", "undo", "resend"],
    &["copy_project", "ripple_start", "edit_word", "check_copy"],
    &["ripple_end", "stale_revision", "undo", "stale_revision"],
    &["merge_cues", "ripple_ranges", "undo", "undo", "redo", "redo"],
    &["move_selection", "ripple_start", "ripple_start", "undo", "redo"],
];

fn weights(s: Scenario) -> &'static [(&'static str, u32)] {
    const BASE: &[(&str, u32)] = &[
        ("ripple_start", 8), ("ripple_end", 8), ("split_at", 7), ("split_clip", 4), ("split_audio", 2), ("trim_clip", 6),
        ("move_clips", 4), ("move_selection", 4), ("delete_selection", 3), ("copy_selection", 4), ("clipboard_copy", 3),
        ("clipboard_paste", 4), ("ripple_ranges", 4), ("move_to_track", 4), ("set_rate", 1), ("relink_asset", 1),
        ("set_track_lock", 2), ("detach_audio", 2), ("set_speaker_lock", 1), ("set_caption_ripple", 1), ("set_video_key", 2),
        ("delete_video_key", 1), ("set_gain_key", 2), ("delete_gain_key", 1), ("split_cue", 5), ("merge_cues", 4),
        ("delete_cues", 1), ("add_cue", 3), ("edit_word", 5), ("set_cue_interval", 4), ("shift_cues", 3), ("set_translation", 2),
        ("start_translate", 2), ("start_proofread", 2), ("start_ai_cut", 1), ("deliver_job", 5), ("undo", 12), ("redo", 7),
        ("checkout", 4), ("reopen", 1), ("copy_project", 1), ("check_copy", 1), ("resend", 1), ("stale_revision", 1), ("wrong_project", 1),
        ("future_revision", 1), ("reused_request_id", 1),
    ];
    const RIPPLE: &[(&str, u32)] = &[
        ("ripple_start", 20), ("ripple_end", 20), ("ripple_ranges", 14), ("split_at", 8), ("split_cue", 5), ("merge_cues", 4),
        ("set_cue_interval", 5), ("shift_cues", 3), ("move_clips", 6), ("trim_clip", 5), ("copy_selection", 6), ("add_cue", 4),
        ("clipboard_copy", 3), ("clipboard_paste", 5), ("set_caption_ripple", 2), ("detach_audio", 2), ("undo", 16), ("redo", 8),
        ("checkout", 5), ("reopen", 1), ("edit_word", 4),
    ];
    const CAPTIONS: &[(&str, u32)] = &[
        ("split_cue", 14), ("merge_cues", 12), ("edit_word", 14), ("set_cue_interval", 10), ("shift_cues", 8), ("add_cue", 6),
        ("delete_cues", 3), ("set_translation", 6), ("ripple_start", 5), ("ripple_end", 5), ("ripple_ranges", 5), ("copy_selection", 3),
        ("start_translate", 4), ("start_proofread", 4), ("deliver_job", 8), ("undo", 14), ("redo", 8), ("checkout", 5), ("reopen", 1),
        ("move_selection", 4),
    ];
    const LOCKS: &[(&str, u32)] = &[
        ("set_track_lock", 14), ("set_speaker_lock", 8), ("set_caption_ripple", 5), ("detach_audio", 8), ("ripple_start", 12),
        ("ripple_end", 12), ("ripple_ranges", 8), ("split_at", 6), ("split_audio", 4), ("move_selection", 6), ("delete_selection", 5),
        ("copy_selection", 5), ("move_to_track", 5), ("trim_clip", 5), ("move_clips", 5), ("relink_asset", 3), ("clipboard_copy", 3),
        ("clipboard_paste", 4), ("set_gain_key", 3), ("set_video_key", 3), ("edit_word", 3), ("split_cue", 3), ("shift_cues", 3),
        ("start_translate", 2), ("start_ai_cut", 2), ("deliver_job", 4), ("undo", 12), ("redo", 7), ("checkout", 4),
    ];
    const RATES: &[(&str, u32)] = &[
        ("set_rate", 12), ("split_at", 14), ("split_clip", 8), ("trim_clip", 14), ("ripple_start", 12), ("ripple_end", 12),
        ("ripple_ranges", 6), ("move_clips", 5), ("move_to_track", 4), ("copy_selection", 6), ("detach_audio", 4), ("split_audio", 4),
        ("relink_asset", 3), ("clipboard_copy", 3), ("clipboard_paste", 4), ("undo", 12), ("redo", 7), ("checkout", 4), ("reopen", 1),
        ("set_video_key", 2),
    ];
    const BRANCHES: &[(&str, u32)] = &[
        ("undo", 26), ("redo", 14), ("checkout", 18), ("ripple_start", 5), ("ripple_end", 5), ("split_at", 5), ("split_cue", 4),
        ("merge_cues", 4), ("edit_word", 4), ("set_track_lock", 2), ("set_speaker_lock", 1), ("copy_selection", 3), ("detach_audio", 2),
        ("clipboard_copy", 2), ("clipboard_paste", 3), ("move_to_track", 2), ("delete_selection", 2), ("reopen", 3), ("set_translation", 3),
        ("start_translate", 2), ("deliver_job", 3), ("set_gain_key", 2), ("set_video_key", 2), ("relink_asset", 1), ("add_cue", 3),
        ("resend", 1), ("stale_revision", 1), ("copy_project", 1), ("check_copy", 1), ("trim_clip", 3),
    ];
    const JOBS: &[(&str, u32)] = &[
        ("start_translate", 12), ("start_proofread", 10), ("start_ai_cut", 8), ("deliver_job", 28), ("edit_word", 8), ("split_cue", 5),
        ("merge_cues", 4), ("set_translation", 6), ("ripple_start", 5), ("ripple_end", 5), ("shift_cues", 3), ("undo", 10), ("redo", 5),
        ("checkout", 4), ("wrong_project", 3), ("stale_revision", 3), ("resend", 2), ("add_cue", 3), ("copy_selection", 3), ("set_speaker_lock", 1),
        ("delete_cues", 2), ("future_revision", 2), ("reused_request_id", 2),
    ];
    const LANES: &[(&str, u32)] = &[
        ("move_to_track", 14), ("move_selection", 10), ("delete_selection", 10), ("copy_selection", 10), ("clipboard_copy", 7),
        ("clipboard_paste", 14), ("detach_audio", 7), ("split_audio", 4), ("split_at", 5), ("move_clips", 6), ("trim_clip", 4),
        ("ripple_start", 5), ("ripple_end", 5), ("set_gain_key", 3), ("delete_gain_key", 2), ("set_track_lock", 2), ("relink_asset", 2),
        ("undo", 14), ("redo", 8), ("checkout", 5), ("reopen", 1), ("copy_project", 1), ("check_copy", 1),
    ];
    match s {
        Scenario::Mixed => BASE,
        Scenario::Ripple => RIPPLE,
        Scenario::Captions => CAPTIONS,
        Scenario::Locks => LOCKS,
        Scenario::Rates => RATES,
        Scenario::Branches => BRANCHES,
        Scenario::Jobs => JOBS,
        Scenario::Lanes => LANES,
        Scenario::Texts => CAPTIONS,
    }
}

impl Generator {
    pub fn new(rng: Rng, scenario: Scenario, c: &Capabilities, project: &Project) -> Generator {
        let mut speakers: Vec<Id> = project.cues.iter().map(|c| c.speaker_id.clone()).collect();
        speakers.sort();
        speakers.dedup();
        if speakers.is_empty() {
            speakers.push("spk0".into());
        }
        let style = match project.language.as_str() { "" => Style::Plain, "zh" => Style::Chinese, _ => Style::English };
        Generator {
            style, rng, scenario, connected: c.commands.iter().cloned().collect(), known: c.known_differences.iter().cloned().collect(),
            persistence: c.persistence, copies: c.copies, queue: VecDeque::new(), focus: 0, jobs: vec![], sent: vec![],
            has_copy: false, speakers, revision: 0, typed_translation: false, closed_before: 0,
            typed: HashSet::new(), text_undone: false, adopted: false,
        }
    }

    /// The harness steers around a difference that is already reported.
    fn avoid(&self, name: &str, stats: &mut Stats, hit: bool) -> bool {
        let yes = hit && self.known.contains(name);
        if yes {
            stats.steer(name);
        }
        yes
    }

    /// The next step, or `None` when nothing fits this project any more.
    pub fn step(&mut self, model: &Model, n: u64, stats: &mut Stats) -> Option<Step> {
        self.revision = model.revision;
        for _ in 0..60 {
            let kind = match self.queue.pop_front() {
                Some(k) => k,
                None if self.rng.chance(12) => {
                    let r = RECIPES[self.rng.below(RECIPES.len())];
                    self.queue.extend(&r[1..]);
                    r[0]
                }
                None => {
                    let w = weights(self.scenario);
                    let k = self.rng.weighted(&w.iter().map(|x| x.1).collect::<Vec<_>>());
                    w[k].0
                }
            };
            let act = match kind {
                "reopen" if self.avoid(MAIN_GROWS, stats, main_is_short(&model.state)) => None,
                "reopen" => self.persistence.then_some(Act::Reopen),
                "copy_project" => self.copies.then_some(Act::Copy),
                "check_copy" => self.has_copy.then_some(Act::CheckCopy),
                "resend" => self.sent.last().copied().map(|last| Act::Resend { of: if self.rng.chance(50) { last } else { self.sent[self.rng.below(self.sent.len())] } }),
                "stale_revision" => self.valid_command(model, stats, 0).filter(|_| self.revision > 0).map(|command| Act::SendStale { command, behind: self.rng.between(1, (self.revision as i64).min(5)) as u64 }),
                "future_revision" => self.valid_command(model, stats, 0).map(|command| Act::SendAhead { command }),
                "reused_request_id" => match self.rng.pick(&self.sent).copied() {
                    Some(of) => self.valid_command(model, stats, 0).map(|command| Act::Reuse { of, command }),
                    None => None,
                },
                "wrong_project" => self.valid_command(model, stats, 0).map(|command| Act::SendElsewhere { command }),
                _ if !self.connected.contains(kind) => None,
                _ => {
                    let refusals = if self.scenario == Scenario::Locks { 14 } else { 7 };
                    self.command(kind, model, n, stats, refusals).map(|command| Act::Send { command })
                }
            };
            if let Some(act) = act {
                self.note(&act, n, model);
                return Some(Step { step: n, act });
            }
        }
        None
    }

    fn note(&mut self, act: &Act, n: u64, model: &Model) {
        self.typed_translation |= !model.estimated().is_empty();
        if let Act::Send { command } = act {
            match command {
                Command::EditWord { .. } => drop(self.typed.insert(n)),
                Command::Undo => self.text_undone |= self.typed.contains(&model.head()),
                Command::Redo => self.text_undone |= model.undone().is_some_and(|x| self.typed.contains(&x)),
                Command::DeliverJob { job } => self.adopted |= model.is_proofread(*job),
                _ => {}
            }
        }
        self.typed_translation |= matches!(act, Act::Send { command: Command::SetTranslation { .. } });
        match act {
            Act::Send { command: Command::StartJob { job, .. } } => self.jobs.push(*job),
            Act::Send { command } if !command.is_silent() => self.sent.push(n),
            Act::Reopen => {
                if self.typed_translation && self.known.contains(CLOSED_HISTORY) {
                    self.closed_before = n;
                }
                self.typed_translation = false;
                self.jobs.clear();
                self.sent.clear();
            }
            Act::Copy => self.has_copy = true,
            Act::CheckCopy => self.has_copy = false,
            _ => {}
        }
        if self.jobs.len() > 6 {
            self.jobs.remove(0);
        }
    }

    /// A command that has nothing to do here, for the end of a sequence.
    pub fn idle(&mut self, model: &Model) -> Option<Command> {
        let s = &*model.state;
        for _ in 0..20 {
            let c = match self.rng.below(6) {
                0 => { let (t, c) = self.clip(s)?; Command::MoveClips { track: t.id.clone(), clip: c.id.clone(), start: c.piece.start, also: vec![] } }
                1 => { let (t, c) = self.clip(s)?; Command::TrimClip { track: t.id.clone(), clip: c.id.clone(), start: c.piece.start, end: c.piece.end } }
                2 => { let q = self.cue(s)?; Command::ShiftCues { cues: vec![q.cue.id.clone()], delta: 0 } }
                3 => { let q = self.cue(s)?; Command::SetCueInterval { cue: q.cue.id.clone(), start: q.cue.start_ms, end: q.cue.end_ms, speaker: q.cue.speaker_id.clone() } }
                4 => { let t = self.rng.pick(&s.pictures)?; Command::SetTrackLock { lane: LaneKind::Video, track: t.id.clone(), locked: t.locked } }
                _ => {
                    let q = self.cue(s)?;
                    if q.estimated.is_some() { continue }
                    Command::SetTranslation { cue: q.cue.id.clone(), text: q.cue.translation.clone() }
                }
            };
            if self.connected.contains(c.name()) && model.probe(&c).is_err_and(|r| r.message == "no change") {
                return Some(c);
            }
        }
        None
    }

    /// The last command was not accepted: it cannot be sent a second time.
    pub fn was_refused(&mut self, n: u64) {
        if self.sent.last() == Some(&n) {
            self.sent.pop();
        }
    }

    fn valid_command(&mut self, model: &Model, stats: &mut Stats, refusals: u32) -> Option<Command> {
        for _ in 0..10 {
            let w = weights(Scenario::Mixed);
            let k = w[self.rng.weighted(&w.iter().map(|x| x.1).collect::<Vec<_>>())].0;
            if !self.connected.contains(k) || k.starts_with("start_") || k == "clipboard_copy" {
                continue;
            }
            if let Some(c) = self.command(k, model, 0, stats, refusals) {
                return Some(c);
            }
        }
        None
    }

    fn command(&mut self, kind: &str, model: &Model, n: u64, stats: &mut Stats, refusals: u32) -> Option<Command> {
        for _ in 0..6 {
            let c = self.propose(kind, model, n)?;
            if self.steered(&c, model, stats) {
                continue;
            }
            match model.probe(&c) {
                Ok(()) => return Some(c),
                Err(r) if r.code == RejectCode::Unpredicted => {
                    if r.message != "no change" {
                        stats.steer(&format!("unpredicted: {}", r.message));
                    }
                }
                Err(_) if self.rng.chance(refusals) => return Some(c),
                Err(_) => {}
            }
        }
        None
    }

    /// Inputs on which this core is already known to leave the contract.
    fn steered(&mut self, c: &Command, model: &Model, stats: &mut Stats) -> bool {
        let s = &*model.state;
        match c {
            Command::RelinkAsset { asset, duration_ms } => {
                let main = s.assets.first().is_some_and(|a| a.asset_id == *asset);
                let locked = s.pictures.iter().any(|t| t.locked && t.clips.iter().any(|c| c.piece.asset == *asset))
                    || s.hearings.iter().any(|t| t.locked && s.audio_track(t).clips.iter().any(|c| c.asset_id == *asset));
                self.avoid(MAIN_GROWS, stats, main && *duration_ms < 4 * Self::end(s)) || self.avoid(LOCKED_RELINK, stats, locked)
            }
            Command::DetachAudio { track, .. } => {
                let hit = s.pair_of(track).is_some_and(|t| t.locked);
                self.avoid(LOCKED_DETACH, stats, hit)
            }
            Command::ClipboardPaste { .. } => {
                let hit = model.clipboard().is_some_and(|b| b.does_not_fit(s));
                self.avoid(STALE_CLIPBOARD, stats, hit)
            }
            Command::Checkout { node } => {
                self.avoid(CLOSED_HISTORY, stats, *node < self.closed_before) || self.avoid(HISTORY_AFTER_UNDO, stats, self.text_undone)
                    || self.avoid(HISTORY_WITHOUT_ADOPTED, stats, self.adopted)
            }
            Command::DeliverJob { job } => {
                let hit = model.job_captions(*job).iter().any(|id| s.caption(id).is_some_and(|c| model.locked_speakers.contains(&c.cue.speaker_id)));
                self.avoid(LOCKED_RESULTS, stats, hit)
            }
            _ => false,
        }
    }

    // ---- places in the project ----

    fn lane<'m>(&mut self, s: &'m State) -> Option<&'m Picture> {
        let filled: Vec<&Picture> = s.pictures.iter().filter(|t| !t.clips.is_empty()).collect();
        self.rng.pick(&filled).copied()
    }

    /// A clip, with a preference for the place of the last edit.
    fn clip<'m>(&mut self, s: &'m State) -> Option<(&'m Picture, &'m Clip)> {
        let t = self.lane(s)?;
        if self.rng.chance(45) {
            let at = self.focus;
            if let Some(c) = t.clips.iter().min_by_key(|c| (c.piece.start - at).abs().min((c.piece.end - at).abs())) {
                return Some((t, c));
            }
        }
        Some((t, self.rng.pick(&t.clips)?))
    }

    fn own_sound<'m>(&mut self, s: &'m State) -> Option<(&'m Hearing, &'m tl_model::state::Sound)> {
        let filled: Vec<&Hearing> = s.hearings.iter().filter(|t| !t.sounds.is_empty()).collect();
        let t = *self.rng.pick(&filled)?;
        Some((t, self.rng.pick(&t.sounds)?))
    }

    fn cue<'m>(&mut self, s: &'m State) -> Option<&'m Caption> {
        if s.captions.is_empty() {
            return None;
        }
        if self.rng.chance(45) {
            let k = s.captions.partition_point(|c| c.cue.start_ms < self.focus);
            let k = (k + self.rng.below(3)).saturating_sub(1).min(s.captions.len() - 1);
            return Some(&s.captions[k]);
        }
        self.rng.pick(&s.captions).map(|c| &**c)
    }

    fn end(s: &State) -> Ms {
        s.occupied().map(|(_, b)| b).chain(s.captions.iter().map(|c| c.cue.end_ms)).max().unwrap_or(0)
    }

    /// A time worth testing: near an edge of something, near the last edit,
    /// or anywhere.
    fn time(&mut self, s: &State) -> Ms {
        let off = *self.rng.pick(&[0, 0, 0, 1, -1, 2, -2, 10, -10, 40, -40]).unwrap();
        let t = match self.rng.below(10) {
            0..=1 => self.focus + off,
            2..=3 => match self.clip(s) {
                Some((_, c)) => (if self.rng.chance(50) { c.piece.start } else { c.piece.end }) + off,
                None => off,
            },
            4 => match self.clip(s) {
                Some((_, c)) => self.rng.between(c.piece.start, c.piece.end),
                None => 0,
            },
            5 => match self.cue(s) {
                Some(q) => (if self.rng.chance(50) { q.cue.start_ms } else { q.cue.end_ms }) + off,
                None => off,
            },
            6 => match self.cue(s) {
                Some(q) if !q.cue.words.is_empty() => {
                    let w = &q.cue.words[self.rng.below(q.cue.words.len())];
                    (if self.rng.chance(50) { w.start_ms } else { w.end_ms }) + off
                }
                _ => off,
            },
            7 => match self.own_sound(s) {
                Some((_, c)) => (if self.rng.chance(50) { c.piece.start } else { c.piece.end }) + off,
                None => off,
            },
            _ => {
                let end = Self::end(s).max(1);
                self.rng.between(0, end)
            }
        };
        t.max(0)
    }

    fn some_cues(&mut self, s: &State, most: usize) -> Option<Vec<Id>> {
        let first = self.cue(s)?.cue.id.clone();
        let mut out = vec![first.clone()];
        let k = s.captions.iter().position(|c| c.cue.id == first).unwrap();
        for j in 1..=self.rng.below(most) {
            let next = if self.rng.chance(70) { s.captions.get(k + j) } else { self.rng.pick(&s.captions) };
            if let Some(c) = next {
                if !out.contains(&c.cue.id) {
                    out.push(c.cue.id.clone());
                }
            }
        }
        Some(out)
    }

    fn selection(&mut self, s: &State) -> Selection {
        let mut out = Selection::default();
        for _ in 0..self.rng.below(3) + 1 {
            match self.rng.below(5) {
                0..=1 => if let Some((_, c)) = self.clip(s) {
                    if self.rng.chance(25) && c.sound.is_some() { out.audio.extend(c.sound.clone()) } else { out.video.push(c.id.clone()) }
                },
                2 => if let Some((_, c)) = self.own_sound(s) { out.audio.push(c.id.clone()) },
                _ => if let Some(c) = self.cue(s) { out.cues.push(c.cue.id.clone()) },
            }
        }
        for v in [&mut out.video, &mut out.audio, &mut out.cues] {
            v.sort();
            v.dedup();
        }
        out
    }

    /// Whole-lane offsets keep pasted groups off their originals often enough.
    fn distance(&mut self, s: &State) -> Ms {
        let end = Self::end(s);
        match self.rng.below(6) {
            0 => end + self.rng.between(0, 500),
            1 => -self.rng.between(1, end.max(1)),
            2 => self.rng.between(1, 60),
            3 => -self.rng.between(1, 60),
            _ => self.rng.between(-(end / 2) - 1, end.max(1)),
        }
    }

    fn propose(&mut self, kind: &str, model: &Model, n: u64) -> Option<Command> {
        let s = &*model.state;
        let c = match kind {
            "ripple_start" | "ripple_end" => {
                let at = self.time(s);
                let track = if self.rng.chance(35) {
                    let k = self.rng.below(s.pictures.len() + s.hearings.len());
                    Some(s.pictures.get(k).map(|t| t.id.clone()).unwrap_or_else(|| s.hearings[k - s.pictures.len()].id.clone()))
                } else {
                    None
                };
                self.focus = at;
                if kind == "ripple_start" { Command::RippleStart { at, track } } else { Command::RippleEnd { at, track } }
            }
            "split_at" => {
                let at = self.time(s);
                self.focus = at;
                Command::SplitAt { at }
            }
            "split_clip" => {
                let (t, c) = self.clip(s)?;
                let at = if self.rng.chance(20) { self.time(s) } else { self.rng.between(c.piece.start, c.piece.end) };
                self.focus = at;
                Command::SplitClip { track: t.id.clone(), clip: c.id.clone(), at }
            }
            "split_audio" => {
                let (t, c) = self.own_sound(s)?;
                let at = self.rng.between(c.piece.start, c.piece.end);
                self.focus = at;
                Command::SplitAudio { track: t.id.clone(), clip: c.id.clone(), at }
            }
            "trim_clip" => {
                let (t, c) = self.clip(s)?;
                let (a, b) = (c.piece.start, c.piece.end);
                let near = self.rng.chance(40);
                let move_edge = |g: &mut Self, x: Ms| if near { x + g.rng.between(-50, 50) } else { x + g.rng.between(-(b - a), b - a) };
                let (start, end) = match self.rng.below(3) {
                    0 => (move_edge(self, a), b),
                    1 => (a, move_edge(self, b)),
                    _ => (move_edge(self, a), move_edge(self, b)),
                };
                self.focus = if start != a { start.max(0) } else { end };
                Command::TrimClip { track: t.id.clone(), clip: c.id.clone(), start, end }
            }
            "move_clips" => {
                let (t, c) = self.clip(s)?;
                let start = if self.rng.chance(50) { self.time(s) } else { c.piece.start + self.distance(s) };
                let also = if self.rng.chance(35) { t.clips.iter().filter(|x| x.id != c.id && x.piece.start >= c.piece.start).take(4).map(|x| x.id.clone()).collect() } else { vec![] };
                self.focus = start.max(0);
                Command::MoveClips { track: t.id.clone(), clip: c.id.clone(), start, also }
            }
            "move_selection" => Command::MoveSelection { selection: self.selection(s), delta: self.distance(s) },
            "copy_selection" => {
                let mut selection = self.selection(s);
                selection.alone = self.rng.chance(12);
                Command::CopySelection { selection, delta: self.distance(s) }
            }
            "delete_selection" => {
                let mut selection = self.selection(s);
                selection.alone = self.rng.chance(35);
                Command::DeleteSelection { selection }
            }
            "clipboard_copy" => Command::ClipboardCopy { selection: self.selection(s) },
            "clipboard_paste" if !model.has_clipboard() => return None,
            "clipboard_paste" => {
                let at = if self.rng.chance(50) { Self::end(s) + self.rng.between(0, 400) } else { self.time(s) };
                self.focus = at;
                Command::ClipboardPaste { at }
            }
            "ripple_ranges" => {
                let ranges = self.ranges(s);
                Command::RippleRanges { ranges, independent_audio: self.rng.chance(40) }
            }
            "move_to_track" => {
                let (t, c) = self.clip(s)?;
                let to = self.rng.pick(&s.pictures)?.id.clone();
                let mut clips = vec![c.id.clone()];
                if self.rng.chance(40) {
                    clips.extend(t.clips.iter().filter(|x| x.id != c.id).take(2).map(|x| x.id.clone()));
                }
                let start = match self.rng.below(3) { 0 => c.piece.start, 1 => self.time(s), _ => s.picture(&to)?.clips.iter().map(|x| x.piece.end).max().unwrap_or(0) + self.rng.between(0, 200) };
                self.focus = start;
                Command::MoveToTrack { from: t.id.clone(), to, clips, start }
            }
            "set_rate" => {
                let (t, c) = self.clip(s)?;
                let rate_milli = *self.rng.pick(&[1000, 500, 750, 1250, 1500, 2000, 4000, 333, 1001, 8000]).unwrap();
                Command::SetRate { track: t.id.clone(), clip: c.id.clone(), rate_milli }
            }
            "relink_asset" => {
                let a = self.rng.pick(&s.assets)?.clone();
                let duration_ms = match self.rng.below(4) {
                    0 => self.rng.between((a.duration_ms / 2).max(1), a.duration_ms),
                    1 => a.duration_ms + self.rng.between(1, 5000),
                    2 => (a.duration_ms + self.rng.between(-20, 20)).max(1),
                    _ => self.rng.between(1000.min(a.duration_ms), a.duration_ms + 10_000),
                };
                Command::RelinkAsset { asset: a.asset_id, duration_ms }
            }
            "set_track_lock" => {
                let k = self.rng.below(s.pictures.len() + s.hearings.len());
                // Locks are taken off more often than put on, or nothing could be edited.
                let (lane, track, locked) = match s.pictures.get(k) {
                    Some(t) => (LaneKind::Video, t.id.clone(), t.locked),
                    None => (LaneKind::Audio, s.hearings[k - s.pictures.len()].id.clone(), s.hearings[k - s.pictures.len()].locked),
                };
                if !locked && self.rng.chance(40) {
                    return None;
                }
                Command::SetTrackLock { lane, track, locked: !locked }
            }
            "detach_audio" => {
                let (t, c) = self.clip(s)?;
                self.focus = c.piece.start;
                Command::DetachAudio { track: t.id.clone(), clip: c.id.clone() }
            }
            "set_speaker_lock" => {
                let speaker = self.rng.pick(&self.speakers)?.clone();
                let locked = !model.locked_speakers.contains(&speaker);
                if locked && self.rng.chance(40) {
                    return None;
                }
                Command::SetSpeakerLock { speaker, locked }
            }
            "set_caption_ripple" => {
                let speaker = self.rng.pick(&self.speakers)?.clone();
                let follows = s.ripple_off.contains(&speaker);
                Command::SetCaptionRipple { speaker, follows }
            }
            "set_video_key" => {
                let (t, c) = self.clip(s)?;
                let source_ms = if !c.keys.is_empty() && self.rng.chance(30) { self.rng.pick(&c.keys)?.source_ms } else { self.rng.between(c.piece.src_in, c.piece.src_out) };
                Command::SetVideoKey { track: t.id.clone(), clip: c.id.clone(), source_ms, permille: self.rng.between(0, 1000) }
            }
            "delete_video_key" => {
                let keyed: Vec<(&Picture, &Clip)> = s.pictures.iter().flat_map(|t| t.clips.iter().map(move |c| (t, &**c))).filter(|(_, c)| !c.keys.is_empty()).collect();
                let (t, c) = *self.rng.pick(&keyed)?;
                Command::DeleteVideoKey { track: t.id.clone(), clip: c.id.clone(), source_ms: self.rng.pick(&c.keys)?.source_ms }
            }
            "set_gain_key" => {
                let t = self.rng.pick(&s.hearings)?.id.clone();
                Command::SetGainKey { track: t, time_ms: self.time(s), centi_db: if self.rng.chance(4) { *self.rng.pick(&[-6001, 2401, -6000, 2400, 10_000]).unwrap() } else { self.rng.between(-30, 12) * 100 } }
            }
            "delete_gain_key" => {
                let keyed: Vec<&Hearing> = s.hearings.iter().filter(|t| !t.gain.is_empty()).collect();
                let t = *self.rng.pick(&keyed)?;
                Command::DeleteGainKey { track: t.id.clone(), time_ms: self.rng.pick(&t.gain)?.time_ms }
            }
            "split_cue" => {
                let q = self.cue(s)?;
                let len = q.cue.text.chars().count();
                if len < 2 {
                    return None;
                }
                let chars = if q.cue.words.len() > 1 && self.rng.chance(75) { q.cue.words[self.rng.below(q.cue.words.len() - 1) + 1].char_start } else { self.rng.between(1, len as i64 - 1) as usize };
                // A person divides the text where it was said: between two
                // words, or inside the word that holds the place.
                let w = &q.cue.words;
                let at = match w.iter().position(|w| w.char_end > chars) {
                    Some(k) if w[k].char_start == chars && k > 0 && self.rng.chance(90) => match self.rng.below(3) {
                        0 => w[k].start_ms,
                        1 => w[k - 1].end_ms,
                        _ => self.rng.between(w[k - 1].end_ms.min(w[k].start_ms), w[k].start_ms),
                    },
                    Some(k) => self.rng.between(w[k].start_ms, w[k].end_ms),
                    None => self.rng.between(q.cue.start_ms, q.cue.end_ms),
                };
                self.focus = at;
                Command::SplitCue { cue: q.cue.id.clone(), at, chars }
            }
            "merge_cues" => {
                let q = self.cue(s)?;
                self.focus = q.cue.start_ms;
                let same: Vec<Id> = s.captions.iter().filter(|c| c.cue.speaker_id == q.cue.speaker_id && c.cue.start_ms >= q.cue.start_ms).take(self.rng.below(2) + 2).map(|c| c.cue.id.clone()).collect();
                Command::MergeCues { cues: if self.rng.chance(85) { same } else { self.some_cues(s, 3)? } }
            }
            "delete_cues" => Command::DeleteCues { cues: self.some_cues(s, 3)? },
            "add_cue" => {
                let start = self.time(s);
                self.focus = start;
                let n = self.rng.between(1, 4) as usize;
                let (body, tail) = self.style.sentence(&mut self.rng, n);
                let text = body.iter().map(|(gap, w)| format!("{gap}{w}")).collect::<String>() + &tail;
                Command::AddCue { start, end: start + self.rng.between(50, 4000), text, speaker: self.rng.pick(&self.speakers)?.clone() }
            }
            "edit_word" => {
                let q = self.cue(s)?;
                if q.cue.words.is_empty() {
                    return None;
                }
                let word = self.rng.below(q.cue.words.len());
                self.focus = q.cue.words[word].start_ms.max(0);
                Command::EditWord { cue: q.cue.id.clone(), word, text: self.fresh_word(q) }
            }
            "set_cue_interval" => {
                let q = self.cue(s)?;
                let (a, b) = (q.cue.start_ms, q.cue.end_ms);
                let (start, end) = match self.rng.below(4) {
                    0 => { let d = self.rng.between(-800, 800); (a + d, b + d) }
                    1 => (a + self.rng.between(-400, 400), b),
                    2 => (a, b + self.rng.between(-400, 400)),
                    _ => (a + self.rng.between(-400, 400), b + self.rng.between(-400, 400)),
                };
                self.focus = start.max(0);
                let speaker = if self.rng.chance(15) { self.rng.pick(&self.speakers)?.clone() } else { q.cue.speaker_id.clone() };
                Command::SetCueInterval { cue: q.cue.id.clone(), start, end, speaker }
            }
            "shift_cues" => Command::ShiftCues { cues: self.some_cues(s, 4)?, delta: if self.rng.chance(60) { self.rng.between(-900, 900) } else { self.distance(s) } },
            "set_translation" => Command::SetTranslation { cue: self.cue(s)?.cue.id.clone(), text: match self.rng.below(12) { 0 => String::new(), 1 => format!(" m{n} \n\n b "), _ => format!("m{n}") } },
            "start_translate" => {
                let cues = self.some_cues(s, 5)?;
                let texts = (0..cues.len()).map(|k| format!("a{n}.{k}")).collect();
                Command::StartJob { job: n, request: JobRequest::Translate { cues, texts } }
            }
            "start_proofread" => {
                let (mut cues, mut texts) = (vec![], vec![]);
                for id in self.some_cues(s, 4)? {
                    let mut q = (**s.caption(&id)?).clone();
                    if q.cue.words.is_empty() {
                        continue;
                    }
                    let k = self.rng.below(q.cue.words.len());
                    let new = self.fresh_word(&q);
                    tl_model::captions::put_word(&mut q, k, &new);
                    cues.push(id);
                    texts.push(q.cue.text);
                }
                if cues.is_empty() {
                    return None;
                }
                Command::StartJob { job: n, request: JobRequest::Proofread { cues, texts } }
            }
            "start_ai_cut" => Command::StartJob { job: n, request: JobRequest::Cut { ranges: self.ranges(s) } },
            "deliver_job" => Command::DeliverJob { job: *self.rng.pick(&self.jobs)? },
            "undo" => Command::Undo,
            "redo" => Command::Redo,
            "checkout" => {
                let names = model.node_names();
                let node = if self.rng.chance(60) { names[names.len() - 1 - self.rng.below(names.len().min(8))] } else { *self.rng.pick(&names)? };
                Command::Checkout { node }
            }
            other => panic!("no generator for {other}"),
        };
        Some(c)
    }

    fn ranges(&mut self, s: &State) -> Vec<(Ms, Ms)> {
        (0..self.rng.below(3) + 1).map(|_| {
            let a = self.time(s);
            self.focus = a;
            (a, a + if self.rng.chance(50) { self.rng.between(1, 120) } else { self.rng.between(100, 3000) })
        }).collect()
    }

    /// Characters the caption does not hold yet, so that its words stay distinct.
    fn fresh_word(&mut self, q: &Caption) -> String {
        loop {
            let w = self.style.word(&mut self.rng);
            if if self.style == Style::Plain { !w.chars().any(|c| q.cue.text.contains(c)) } else { q.cue.words.iter().all(|x| x.text != w) } {
                return w;
            }
        }
    }
}

fn main_is_short(s: &State) -> bool {
    s.assets.first().is_some_and(|a| a.duration_ms < Generator::end(s))
}
