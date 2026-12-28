//! Every state change a core can be asked for.

use crate::{Id, Ms};
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Selection {
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub video: Vec<Id>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub audio: Vec<Id>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub cues: Vec<Id>,
    /// Alt+click: only the named half of a linked pair. Decides what is
    /// deleted, and which sound a copy takes. A picture that is copied keeps
    /// its sound, and moving always takes both halves along.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub alone: bool,
}

impl Selection {
    pub fn is_empty(&self) -> bool {
        self.video.is_empty() && self.audio.is_empty() && self.cues.is_empty()
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum LaneKind {
    Video,
    Audio,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum JobRequest {
    /// Machine translation of the named captions.
    Translate { cues: Vec<Id>, texts: Vec<String> },
    /// Listening check: one replacement text per caption.
    Proofread { cues: Vec<Id>, texts: Vec<String> },
    /// Ranges an assistant proposes to remove.
    Cut { ranges: Vec<(Ms, Ms)> },
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Command {
    /// Q: remove from the start of the clip (or gap) under `at` up to `at`.
    RippleStart { at: Ms, #[serde(default, skip_serializing_if = "Option::is_none")] track: Option<Id> },
    /// W: remove from `at` to the end of the clip (or gap) under `at`.
    RippleEnd { at: Ms, #[serde(default, skip_serializing_if = "Option::is_none")] track: Option<Id> },
    /// Razor through every unlocked picture lane.
    SplitAt { at: Ms },
    SplitClip { track: Id, clip: Id, at: Ms },
    SplitAudio { track: Id, clip: Id, at: Ms },
    TrimClip { track: Id, clip: Id, start: Ms, end: Ms },
    MoveClips { track: Id, clip: Id, start: Ms, #[serde(default)] also: Vec<Id> },
    MoveSelection { selection: Selection, delta: Ms },
    DeleteSelection { selection: Selection },
    CopySelection { selection: Selection, delta: Ms },
    /// Put a copy of the selection on the clipboard. Changes no project data.
    ClipboardCopy { selection: Selection },
    ClipboardPaste { at: Ms },
    RippleRanges { ranges: Vec<(Ms, Ms)>, independent_audio: bool },
    MoveToTrack { from: Id, to: Id, clips: Vec<Id>, start: Ms },
    SetRate { track: Id, clip: Id, rate_milli: i64 },
    RelinkAsset { asset: Id, duration_ms: Ms },
    SetTrackLock { lane: LaneKind, track: Id, locked: bool },
    DetachAudio { track: Id, clip: Id },
    SetSpeakerLock { speaker: Id, locked: bool },
    SetCaptionRipple { speaker: Id, follows: bool },
    SetVideoKey { track: Id, clip: Id, source_ms: Ms, permille: i64 },
    DeleteVideoKey { track: Id, clip: Id, source_ms: Ms },
    SetGainKey { track: Id, time_ms: Ms, centi_db: i64 },
    DeleteGainKey { track: Id, time_ms: Ms },
    SplitCue { cue: Id, at: Ms, chars: usize },
    MergeCues { cues: Vec<Id> },
    DeleteCues { cues: Vec<Id> },
    AddCue { start: Ms, end: Ms, text: String, speaker: Id },
    /// Replace the text of one timed word.
    EditWord { cue: Id, word: usize, text: String },
    SetCueInterval { cue: Id, start: Ms, end: Ms, speaker: Id },
    ShiftCues { cues: Vec<Id>, delta: Ms },
    SetTranslation { cue: Id, text: String },
    /// Remember the inputs of a background job. Changes no project data.
    StartJob { job: u64, request: JobRequest },
    /// The result of a background job comes back.
    DeliverJob { job: u64 },
    Undo,
    Redo,
    /// Jump to the state after an earlier commit, on any branch.
    /// The number is the harness's own name for that commit.
    Checkout { node: u64 },
}

impl Command {
    pub fn name(&self) -> &'static str {
        use Command::*;
        match self {
            RippleStart { .. } => "ripple_start",
            RippleEnd { .. } => "ripple_end",
            SplitAt { .. } => "split_at",
            SplitClip { .. } => "split_clip",
            SplitAudio { .. } => "split_audio",
            TrimClip { .. } => "trim_clip",
            MoveClips { .. } => "move_clips",
            MoveSelection { .. } => "move_selection",
            DeleteSelection { .. } => "delete_selection",
            CopySelection { .. } => "copy_selection",
            ClipboardCopy { .. } => "clipboard_copy",
            ClipboardPaste { .. } => "clipboard_paste",
            RippleRanges { .. } => "ripple_ranges",
            MoveToTrack { .. } => "move_to_track",
            SetRate { .. } => "set_rate",
            RelinkAsset { .. } => "relink_asset",
            SetTrackLock { .. } => "set_track_lock",
            DetachAudio { .. } => "detach_audio",
            SetSpeakerLock { .. } => "set_speaker_lock",
            SetCaptionRipple { .. } => "set_caption_ripple",
            SetVideoKey { .. } => "set_video_key",
            DeleteVideoKey { .. } => "delete_video_key",
            SetGainKey { .. } => "set_gain_key",
            DeleteGainKey { .. } => "delete_gain_key",
            SplitCue { .. } => "split_cue",
            MergeCues { .. } => "merge_cues",
            DeleteCues { .. } => "delete_cues",
            AddCue { .. } => "add_cue",
            EditWord { .. } => "edit_word",
            SetCueInterval { .. } => "set_cue_interval",
            ShiftCues { .. } => "shift_cues",
            SetTranslation { .. } => "set_translation",
            StartJob { request: JobRequest::Translate { .. }, .. } => "start_translate",
            StartJob { request: JobRequest::Proofread { .. }, .. } => "start_proofread",
            StartJob { request: JobRequest::Cut { .. }, .. } => "start_ai_cut",
            DeliverJob { .. } => "deliver_job",
            Undo => "undo",
            Redo => "redo",
            Checkout { .. } => "checkout",
        }
    }

    pub const ALL: &'static [&'static str] = &[
        "ripple_start", "ripple_end", "split_at", "split_clip", "split_audio", "trim_clip", "move_clips",
        "move_selection", "delete_selection", "copy_selection", "clipboard_copy", "clipboard_paste",
        "ripple_ranges", "move_to_track", "set_rate", "relink_asset", "set_track_lock", "detach_audio",
        "set_speaker_lock", "set_caption_ripple", "set_video_key", "delete_video_key", "set_gain_key",
        "delete_gain_key", "split_cue", "merge_cues", "delete_cues", "add_cue", "edit_word",
        "set_cue_interval", "shift_cues", "set_translation", "start_translate", "start_proofread",
        "start_ai_cut", "deliver_job", "undo", "redo", "checkout",
    ];

    /// Commands that change no project data by themselves.
    pub fn is_silent(&self) -> bool {
        matches!(self, Command::ClipboardCopy { .. } | Command::StartJob { .. })
    }

    /// Rewrite every object identity, for example from the model's names to
    /// the core's. Track, asset and speaker names are shared and stay.
    pub fn map_ids(&self, f: &mut dyn FnMut(Obj, &str) -> Option<Id>) -> Option<Command> {
        use Command::*;
        let mut c = self.clone();
        let mut one = |kind: Obj, id: &mut Id| -> Option<()> {
            *id = f(kind, id)?;
            Some(())
        };
        match &mut c {
            SplitClip { clip, .. } | TrimClip { clip, .. } | SetRate { clip, .. } | DetachAudio { clip, .. }
            | SetVideoKey { clip, .. } | DeleteVideoKey { clip, .. } => one(Obj::Video, clip)?,
            SplitAudio { clip, .. } => one(Obj::Audio, clip)?,
            MoveClips { clip, also, .. } => {
                one(Obj::Video, clip)?;
                for id in also {
                    one(Obj::Video, id)?;
                }
            }
            MoveToTrack { clips, .. } => {
                for id in clips {
                    one(Obj::Video, id)?;
                }
            }
            MoveSelection { selection, .. } | DeleteSelection { selection } | CopySelection { selection, .. }
            | ClipboardCopy { selection } => {
                for id in &mut selection.video {
                    one(Obj::Video, id)?;
                }
                for id in &mut selection.audio {
                    one(Obj::Audio, id)?;
                }
                for id in &mut selection.cues {
                    one(Obj::Cue, id)?;
                }
            }
            SplitCue { cue, .. } | EditWord { cue, .. } | SetCueInterval { cue, .. } | SetTranslation { cue, .. } => {
                one(Obj::Cue, cue)?
            }
            MergeCues { cues } | DeleteCues { cues } | ShiftCues { cues, .. } => {
                for id in cues {
                    one(Obj::Cue, id)?;
                }
            }
            StartJob { request, .. } => match request {
                JobRequest::Translate { cues, .. } | JobRequest::Proofread { cues, .. } => {
                    for id in cues {
                        one(Obj::Cue, id)?;
                    }
                }
                JobRequest::Cut { .. } => {}
            },
            RippleStart { .. } | RippleEnd { .. } | SplitAt { .. } | ClipboardPaste { .. } | RippleRanges { .. }
            | RelinkAsset { .. } | SetTrackLock { .. } | SetSpeakerLock { .. } | SetCaptionRipple { .. }
            | SetGainKey { .. } | DeleteGainKey { .. } | AddCue { .. } | DeliverJob { .. } | Undo | Redo
            | Checkout { .. } => {}
        }
        Some(c)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Obj {
    Video,
    Audio,
    Cue,
}
