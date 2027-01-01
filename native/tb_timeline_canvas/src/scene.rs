//! A retained, read-only projection. Only the geometry and source mappings
//! cross the bridge at bind time. Text is requested when it has room to show.
use crate::{
    atlas::*,
    index::{Index, Span},
    wave::Wave,
};
use std::{
    collections::{BTreeMap, HashMap, HashSet},
    sync::Arc,
};

#[derive(Default)]
pub struct Scene {
    pub lanes: HashMap<Arc<str>, Lane>,
    pub waves: HashMap<String, Wave>,
    pub markers: BTreeMap<(i64, Arc<str>), u32>,
    pub selection: Selection,
    pub playing: Vec<String>,
    pub grips: Vec<(String, bool)>,
    pub updated: usize,
}

#[derive(Default)]
pub struct Selection {
    pub all_captions: bool,
    pub active: String,
    pub ids: [HashSet<String>; 5],
}

#[derive(Default)]
pub struct Lane {
    pub index: Index,
    pub sources: HashMap<Arc<str>, Source>,
    pub curve: Vec<(i64, f32)>,
    pub selected: [Vec<(i64, i64)>; 2],
}

impl Lane {
    // Selection doesn't change as the view scrolls. Keep chronological
    // boundaries for subpixel highlights, separate from document ownership.
    pub fn index_selection(&mut self, selection: &Selection) {
        for (pos, kind) in [ORIGINAL, TRANSLATION].into_iter().enumerate() {
            let selected = &mut self.selected[pos];
            selected.clear();
            let ids = &selection.ids[kind as usize];
            if ids.len() > 128 {
                selected.extend(ids.iter().filter_map(|id| {
                    let span = self.index.get(id)?;
                    (kind == ORIGINAL || span.translated).then_some((span.start, span.end))
                }));
                selected.sort_unstable();
            }
        }
    }
}

pub struct Source {
    pub asset: Arc<str>,
    pub start: f64,
    pub end: f64,
    pub gain: f32,
}

pub type BlockUpdate = (String, i64, i64, bool);
pub type SourceUpdate = (String, String, f64, f64, f32);
pub type RowInput = (String, u8, f32, f32, f32, f32, f32, [u32; 4]);

#[derive(Clone)]
pub struct Row {
    pub key: Arc<str>,
    pub kind: u8,
    pub top: f32,
    pub height: f32,
    pub clip: [f32; 2],
    pub gain: f32,
    // Ground, fill, border, ink
    pub colors: [u32; 4],
}

impl Row {
    pub fn parse(
        (key, kind, top, height, a, b, gain, colors): RowInput,
    ) -> Result<Self, &'static str> {
        if !matches!(kind, ORIGINAL | TRANSLATION | VIDEO | AUDIO)
            || height <= 0.
            || [top, height, a, b, gain].iter().any(|n| !n.is_finite())
        {
            return Err("invalid timeline lane");
        }
        Ok(Self {
            key: key.into(),
            kind,
            top,
            height,
            clip: [a, b],
            gain,
            colors,
        })
    }
}

impl Scene {
    pub fn count(&self) -> usize {
        self.lanes.values().map(|l| l.index.len()).sum()
    }

    pub fn update(
        &mut self,
        name: String,
        changes: Vec<BlockUpdate>,
        deletes: Vec<String>,
        sources: Vec<SourceUpdate>,
        replace: bool,
        atlas: &mut Atlas,
    ) -> Result<(), &'static str> {
        // Validate the entire message before touching the previous projection.
        if changes
            .iter()
            .any(|(id, a, b, _)| id.is_empty() || *a < 0 || b <= a)
            || sources
                .iter()
                .any(|(_, _, a, b, g)| !a.is_finite() || !b.is_finite() || !g.is_finite() || a >= b)
        {
            return Err("invalid timeline interval");
        }
        let lane: Arc<str> = name.into();
        if replace {
            self.drop_lane(&lane, atlas);
        }
        let track = self.lanes.entry(lane.clone()).or_default();
        self.updated += changes.len() + deletes.len();
        for id in deletes {
            track.index.remove(&id);
            track.sources.remove(id.as_str());
            invalidate_title(atlas, &lane, &Arc::from(id));
        }
        for (id, start, end, translated) in changes {
            let id: Arc<str> = id.into();
            if !replace {
                invalidate_title(atlas, &lane, &id);
            }
            track.index.put(Span {
                id,
                start,
                end,
                translated,
            });
        }
        for (id, asset, start, end, gain) in sources {
            let id: Arc<str> = id.into();
            invalidate_title(atlas, &lane, &id);
            track.sources.insert(
                id,
                Source {
                    asset: asset.into(),
                    start,
                    end,
                    gain,
                },
            );
        }
        track.index_selection(&self.selection);
        Ok(())
    }

    pub fn drop_lane(&mut self, name: &str, atlas: &mut Atlas) {
        self.lanes.remove(name);
        atlas.remove_lane(name);
    }

    pub fn mark(&mut self, markers: Vec<(i64, String, u32)>, atlas: &mut Atlas) {
        atlas.invalidate(MARKER);
        self.markers = markers
            .into_iter()
            .map(|(t, k, c)| ((t, k.into()), c))
            .collect();
    }

    pub fn curve(&mut self, name: String, points: Vec<(i64, f32)>) -> Result<(), &'static str> {
        if !points.iter().all(|(_, value)| (0.0..=1.).contains(value))
            || points.windows(2).any(|p| p[0].0 >= p[1].0)
        {
            return Err("keyframes must be increasing with normalized heights");
        }
        self.lanes.entry(name.into()).or_default().curve = points;
        Ok(())
    }
}

pub fn invalidate_title(atlas: &mut Atlas, lane: &Arc<str>, id: &Arc<str>) {
    for kind in [ORIGINAL, TRANSLATION, VIDEO, AUDIO] {
        atlas.remove(&Key(kind, lane.clone(), id.clone(), 0, 0));
    }
}

/// Qt clamps the result to Studio's current allowed scroll range. Retain
/// subpixel time until the last operation; do not round the anchor twice.
pub fn zoom(start: i64, span: i64, ratio: f64, factor: f64, maximum: i64) -> (i64, i64) {
    let target = ((span as f64 * factor).round() as i64).clamp(1000, maximum.max(1000));
    let next = start as f64 + (span as f64 - target as f64) * ratio.clamp(0., 1.);
    (next.round() as i64, target)
}

/// Exact integral of exponential decay. Independent of Qt timer jitter.
pub fn coast(velocity: f64, elapsed: f64) -> (f64, f64) {
    let next = velocity * (-elapsed.clamp(0., 0.1) / 0.15).exp();
    (
        (velocity - next) * 0.15,
        if next.abs() < 6. { 0. } else { next },
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_splice_keeps_other_lanes_and_rejects_malformed_updates() {
        let mut s = Scene::default();
        let mut a = Atlas::default();
        for key in ["one", "two"] {
            s.update(
                key.into(),
                vec![("cue".into(), 10, 200, true)],
                vec![],
                vec![],
                true,
                &mut a,
            )
            .unwrap();
        }
        assert!(
            s.update(
                "two".into(),
                vec![("oops".into(), 20, 1, false)],
                vec!["cue".into()],
                vec![],
                true,
                &mut a
            )
            .is_err()
        );
        assert_eq!(s.count(), 2);
        s.update(
            "one".into(),
            vec![("cue".into(), 10, 30, false), ("cut".into(), 30, 200, true)],
            vec![],
            vec![],
            false,
            &mut a,
        )
        .unwrap();
        assert_eq!(s.count(), 3);
        assert_eq!(s.lanes["two"].index.get("cue").unwrap().end, 200);
        assert_eq!(s.lanes["one"].index.get("cue").unwrap().end, 30);
        assert!(!s.lanes["one"].index.get("cue").unwrap().translated);
        s.update(
            "one".into(),
            vec![],
            vec!["cut".into()],
            vec![],
            false,
            &mut a,
        )
        .unwrap();
        assert_eq!(s.count(), 2);
    }

    #[test]
    fn zoom_and_pan_are_pointer_anchored_and_rate_independent() {
        let (s, d) = zoom(7210000, 30000, 0.75, 0.8, 21600000);
        assert_eq!(s + d * 3 / 4, 7210000 + 22500);
        assert_eq!(zoom(0, 1001, 0.5, 0.1, 9000).1, 1000);
        let (dx, v) = coast(-530., 0.05);
        let (a, u) = coast(-530., 0.02);
        let (b, w) = coast(u, 0.03);
        assert!((a + b - dx).abs() < 1e-10 && (v - w).abs() < 1e-10);
    }
}
