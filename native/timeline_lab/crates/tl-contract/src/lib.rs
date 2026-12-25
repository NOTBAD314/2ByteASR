//! The data contract between a timeline core and everything that checks it.
//!
//! Field names follow the project file written by the shipping application
//! (`twobyteasr/projects/studio_project.py`). Every rule is listed in
//! `CONTRACT.md` with the production line it was read from, or marked
//! ASSUMED when no shipping code decides it yet.
//!
//! Times are integer milliseconds and intervals are half open: `[start, end)`.

pub mod command;
pub mod core;
pub mod effects;
pub mod invariants;

use serde::{Deserialize, Serialize};
use std::sync::Arc;

pub use command::{Command, Selection};
pub use core::{Capabilities, CoreFault, Envelope, Outcome, Reject, RejectCode, TimelineCore};

pub type Ms = i64;
pub type Id = String;

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Asset {
    pub asset_id: Id,
    pub duration_ms: Ms,
    pub has_audio: bool,
}

/// One keyed value of a clip's picture. The clock is the source file's, so a
/// key keeps naming the same frame when its clip moves or is cut.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct VideoKey {
    pub source_ms: Ms,
    /// Opacity in thousandths; integers keep the comparison exact.
    pub permille: i64,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct VideoClip {
    pub id: Id,
    pub asset_id: Id,
    pub source_in_ms: Ms,
    pub source_out_ms: Ms,
    pub timeline_in_ms: Ms,
    pub timeline_out_ms: Ms,
    /// Playback rate in thousandths (1000 = normal speed).
    pub rate_milli: i64,
    pub audio_enabled: bool,
    pub keys: Vec<VideoKey>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct VideoTrack {
    pub id: Id,
    pub locked: bool,
    pub clips: Vec<VideoClip>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct AudioClip {
    pub id: Id,
    pub asset_id: Id,
    pub source_in_ms: Ms,
    pub source_out_ms: Ms,
    pub timeline_in_ms: Ms,
    pub timeline_out_ms: Ms,
    pub rate_milli: i64,
    /// Empty for independent sound.
    pub linked_video_clip_id: Id,
}

/// A volume key. The clock is the project's, so it does not follow a clip.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct GainKey {
    pub time_ms: Ms,
    pub centi_db: i64,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct AudioTrack {
    pub id: Id,
    pub locked: bool,
    /// The picture lane this lane is grouped with; empty for a lane on its own.
    pub linked_video_track_id: Id,
    pub clips: Vec<AudioClip>,
    pub gain_keys: Vec<GainKey>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Word {
    pub text: String,
    pub char_start: usize,
    pub char_end: usize,
    pub start_ms: Ms,
    pub end_ms: Ms,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Cue {
    pub id: Id,
    pub start_ms: Ms,
    pub end_ms: Ms,
    pub text: String,
    pub speaker_id: Id,
    /// A person typed this text: machine results may not replace it.
    pub manual_text: bool,
    pub words: Vec<Word>,
    pub translation: String,
    /// A person typed this translation.
    pub manual_translation: bool,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Project {
    pub project_id: Id,
    /// The spoken language as a two letter code; empty when nobody said.
    /// Joined captions of a language that writes spaces keep one between them.
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub language: String,
    pub assets: Vec<Asset>,
    /// Bottom lane first, as stored.
    pub video_tracks: Vec<VideoTrack>,
    pub audio_tracks: Vec<AudioTrack>,
    pub cues: Vec<Arc<Cue>>,
    /// Speakers whose captions are locked. A workspace switch: it is saved
    /// with the project and is not part of undo.
    pub locked_speakers: Vec<Id>,
    /// Speakers whose captions do not follow a ripple. Undoable.
    pub ripple_off_speakers: Vec<Id>,
}

/// Languages in which a space stands between two joined captions.
pub const SPACED: &[&str] = &["en", "ko", "es", "de", "fr", "pt", "it", "ru"];

/// Volume keys and their limits, in hundredths of a decibel.
pub const GAIN_LIMITS: (i64, i64) = (-6000, 2400);

impl Project {
    pub fn duration_ms(&self) -> Ms {
        let v = self.video_tracks.iter().flat_map(|t| &t.clips).map(|c| c.timeline_out_ms);
        let a = self.audio_tracks.iter().flat_map(|t| &t.clips).map(|c| c.timeline_out_ms);
        let q = self.cues.iter().map(|c| c.end_ms);
        v.chain(a).chain(q).max().unwrap_or(0)
    }

    pub fn object_count(&self) -> usize {
        self.video_tracks.iter().map(|t| t.clips.len()).sum::<usize>()
            + self.audio_tracks.iter().map(|t| t.clips.len()).sum::<usize>()
            + self.cues.len()
    }

    pub fn asset(&self, id: &str) -> Option<&Asset> {
        self.assets.iter().find(|a| a.asset_id == id)
    }

    /// Lanes store clips and captions in time order; equal times in order of
    /// content, and equal content in order of identity.
    pub fn normalize(&mut self) {
        for t in &mut self.video_tracks {
            t.clips.sort_by(|x, y| vkey(x).cmp(&vkey(y)));
        }
        for t in &mut self.audio_tracks {
            t.clips.sort_by(|x, y| akey(x).cmp(&akey(y)));
        }
        self.cues.sort_by(|x, y| ckey(x).cmp(&ckey(y)));
        self.locked_speakers.sort();
        self.ripple_off_speakers.sort();
    }
}

fn vkey(c: &VideoClip) -> (Ms, Ms, Ms, Ms, &str, &str) {
    (c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, &c.asset_id, &c.id)
}
fn akey(c: &AudioClip) -> (Ms, Ms, Ms, Ms, &str, bool, &str) {
    (c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, &c.asset_id, c.linked_video_clip_id.is_empty(), &c.id)
}
fn ckey(c: &Cue) -> (Ms, Ms, &str, &str, &str) {
    (c.start_ms, c.end_ms, &c.speaker_id, &c.text, &c.id)
}
