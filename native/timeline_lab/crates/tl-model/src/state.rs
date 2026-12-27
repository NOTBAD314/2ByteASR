//! The reference project. Slow and plain on purpose.

use crate::piece::Piece;
use std::collections::BTreeSet;
use std::sync::Arc;
use tl_contract::{Asset, AudioClip, AudioTrack, Cue, GainKey, Id, Ms, Project, VideoClip, VideoKey, VideoTrack};

/// A picture clip. Its linked sound has no position of its own: it *is*
/// wherever the picture is, so the two can never disagree in the model.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Clip {
    pub id: Id,
    pub piece: Piece,
    pub audio_enabled: bool,
    pub sound: Option<Id>,
    pub keys: Vec<VideoKey>,
}

/// Sound that belongs to no picture.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Sound {
    pub id: Id,
    pub piece: Piece,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Picture {
    pub id: Id,
    pub locked: bool,
    pub clips: Vec<Arc<Clip>>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Hearing {
    pub id: Id,
    pub locked: bool,
    /// The picture lane whose linked sound is shown here.
    pub pair: Option<Id>,
    pub sounds: Vec<Arc<Sound>>,
    pub gain: Vec<GainKey>,
}

/// What a divided or joined translation came from.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Estimated {
    /// Without spaces.
    pub from: String,
    /// A person typed at least a part of it.
    pub manual: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Caption {
    pub cue: Cue,
    /// The translation was divided or joined by a local estimate. The
    /// contract does not say where it was cut, only what it was cut from.
    pub estimated: Option<Estimated>,
    /// A person took the translation away: a machine does not bring it back.
    pub cleared: bool,
    /// Time of each word before the first of them was replaced.
    pub heard: Vec<(Ms, Ms)>,
    /// The manual mark was handed down by the caption this one was divided,
    /// joined or copied from.
    pub manual_by_descent: bool,
    /// Words whose text was replaced since they were timed.
    pub replaced: BTreeSet<usize>,
}

impl Caption {
    pub fn off_its_words(&self) -> bool {
        let (c, w) = (&self.cue, &self.cue.words);
        !w.is_empty() && (w[w.len() - 1].end_ms <= c.start_ms || w[0].start_ms >= c.end_ms)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct State {
    /// Never changed by a command.
    pub language: String,
    pub assets: Vec<Asset>,
    pub pictures: Vec<Picture>,
    pub hearings: Vec<Hearing>,
    pub captions: Vec<Arc<Caption>>,
    pub ripple_off: BTreeSet<Id>,
}

impl State {
    pub fn from_project(p: &Project) -> State {
        let mut linked = std::collections::HashMap::new();
        for t in &p.audio_tracks {
            for c in t.clips.iter().filter(|c| !c.linked_video_clip_id.is_empty()) {
                linked.insert(c.linked_video_clip_id.clone(), c.id.clone());
            }
        }
        let mut s = State {
            language: p.language.clone(),
            assets: p.assets.clone(),
            pictures: p.video_tracks.iter().map(|t| Picture {
                id: t.id.clone(),
                locked: t.locked,
                clips: t.clips.iter().map(|c| Arc::new(Clip {
                    id: c.id.clone(),
                    piece: Piece::new(c.asset_id.clone(), c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, c.rate_milli),
                    audio_enabled: c.audio_enabled,
                    sound: linked.get(&c.id).cloned(),
                    keys: c.keys.clone(),
                })).collect(),
            }).collect(),
            hearings: p.audio_tracks.iter().map(|t| Hearing {
                id: t.id.clone(),
                locked: t.locked,
                pair: (!t.linked_video_track_id.is_empty()).then(|| t.linked_video_track_id.clone()),
                sounds: t.clips.iter().filter(|c| c.linked_video_clip_id.is_empty()).map(|c| Arc::new(Sound {
                    id: c.id.clone(),
                    piece: Piece::new(c.asset_id.clone(), c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, c.rate_milli),
                })).collect(),
                gain: t.gain_keys.clone(),
            }).collect(),
            captions: p.cues.iter().map(|c| Arc::new(Caption {
                cue: (**c).clone(),
                cleared: false,
                heard: Vec::new(),
                estimated: None,
                manual_by_descent: false,
                replaced: BTreeSet::new(),
            })).collect(),
            ripple_off: p.ripple_off_speakers.iter().cloned().collect(),
        };
        s.sort();
        s
    }

    pub fn sort(&mut self) {
        for t in &mut self.pictures {
            t.clips.sort_by_key(|c| (c.piece.start, c.piece.end));
        }
        for t in &mut self.hearings {
            t.sounds.sort_by_key(|c| (c.piece.start, c.piece.end));
        }
        self.captions.sort_by(|a, b| (a.cue.start_ms, a.cue.end_ms, &a.cue.speaker_id, &a.cue.text)
            .cmp(&(b.cue.start_ms, b.cue.end_ms, &b.cue.speaker_id, &b.cue.text)));
    }

    /// The state in the words of the contract.
    pub fn to_project(&self, project_id: &str, locked_speakers: &BTreeSet<Id>) -> Project {
        let mut p = Project {
            project_id: project_id.to_string(),
            language: self.language.clone(),
            assets: self.assets.clone(),
            video_tracks: self.pictures.iter().map(|t| VideoTrack {
                id: t.id.clone(),
                locked: t.locked,
                clips: t.clips.iter().map(|c| VideoClip {
                    id: c.id.clone(),
                    asset_id: c.piece.asset.clone(),
                    source_in_ms: c.piece.src_in,
                    source_out_ms: c.piece.src_out,
                    timeline_in_ms: c.piece.start,
                    timeline_out_ms: c.piece.end,
                    rate_milli: c.piece.rate_milli,
                    audio_enabled: c.audio_enabled,
                    keys: c.keys.clone(),
                }).collect(),
            }).collect(),
            audio_tracks: self.hearings.iter().map(|t| self.audio_track(t)).collect(),
            cues: self.captions.iter().map(|c| Arc::new(c.cue.clone())).collect(),
            locked_speakers: locked_speakers.iter().cloned().collect(),
            ripple_off_speakers: self.ripple_off.iter().cloned().collect(),
        };
        p.normalize();
        p
    }

    pub fn audio_track(&self, t: &Hearing) -> AudioTrack {
        let clip = |id: &Id, p: &Piece, owner: Id| AudioClip {
            id: id.clone(),
            asset_id: p.asset.clone(),
            source_in_ms: p.src_in,
            source_out_ms: p.src_out,
            timeline_in_ms: p.start,
            timeline_out_ms: p.end,
            rate_milli: p.rate_milli,
            linked_video_clip_id: owner,
        };
        let mut clips: Vec<AudioClip> = t.sounds.iter().map(|s| clip(&s.id, &s.piece, String::new())).collect();
        if let Some(lane) = t.pair.as_ref().and_then(|v| self.picture(v)) {
            clips.extend(lane.clips.iter().filter_map(|c| c.sound.as_ref().map(|s| clip(s, &c.piece, c.id.clone()))));
        }
        clips.sort_by(|a, b| (a.timeline_in_ms, a.timeline_out_ms, &a.id).cmp(&(b.timeline_in_ms, b.timeline_out_ms, &b.id)));
        AudioTrack {
            id: t.id.clone(),
            locked: t.locked,
            linked_video_track_id: t.pair.clone().unwrap_or_default(),
            clips,
            gain_keys: t.gain.clone(),
        }
    }

    pub fn picture(&self, id: &str) -> Option<&Picture> {
        self.pictures.iter().find(|t| t.id == id)
    }
    pub fn picture_mut(&mut self, id: &str) -> Option<&mut Picture> {
        self.pictures.iter_mut().find(|t| t.id == id)
    }
    pub fn hearing(&self, id: &str) -> Option<&Hearing> {
        self.hearings.iter().find(|t| t.id == id)
    }
    pub fn hearing_mut(&mut self, id: &str) -> Option<&mut Hearing> {
        self.hearings.iter_mut().find(|t| t.id == id)
    }
    /// The sound lane grouped with a picture lane.
    pub fn pair_of(&self, picture: &str) -> Option<&Hearing> {
        self.hearings.iter().find(|t| t.pair.as_deref() == Some(picture))
    }
    pub fn asset(&self, id: &str) -> Option<&Asset> {
        self.assets.iter().find(|a| a.asset_id == id)
    }
    pub fn caption(&self, id: &str) -> Option<&Arc<Caption>> {
        self.captions.iter().find(|c| c.cue.id == id)
    }

    /// Does the clip have linked sound on a locked sound lane?
    pub fn sound_is_locked(&self, lane: &str, clip: &Clip) -> bool {
        clip.sound.is_some() && self.pair_of(lane).is_some_and(|t| t.locked)
    }

    /// Every interval occupied by a clip on any lane.
    pub fn occupied(&self) -> impl Iterator<Item = (Ms, Ms)> + '_ {
        self.pictures.iter().flat_map(|t| &t.clips).map(|c| (c.piece.start, c.piece.end))
            .chain(self.hearings.iter().flat_map(|t| &t.sounds).map(|c| (c.piece.start, c.piece.end)))
    }

    pub fn lane_is_empty(&self, t: &Hearing) -> bool {
        t.sounds.is_empty() && !t.pair.as_ref().and_then(|v| self.picture(v)).is_some_and(|v| v.clips.iter().any(|c| c.sound.is_some()))
    }
}
