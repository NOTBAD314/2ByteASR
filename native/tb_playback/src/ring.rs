//! The cache records *observed* [PTS, next PTS) intervals. After two random
//! seeks, neighbouring entries in the map need not be neighbouring pictures.
use crate::decoder::Frame;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

const MAX_PICTURES: usize = 128;
const MAX_BYTES: usize = 384 * 1024 * 1024;

struct Entry {
    picture: Arc<Frame>,
    end: Option<i64>,
    bytes: usize,
}

#[derive(Default)]
pub struct Ring {
    frames: BTreeMap<i64, Entry>,
    starts: BTreeSet<i64>,
    bytes: usize,
    first_pts: Option<i64>,
}

impl Ring {
    pub fn find(&self, t: i64) -> Option<Arc<Frame>> {
        let (&start, e) = self.frames.range(..=t).next_back()?;
        if start == t || e.end.is_some_and(|end| t < end) {
            Some(e.picture.clone())
        } else {
            None
        }
    }

    /// Decoded array slices are a scarce MF-owned resource. Return obsolete
    /// ones promptly. Copied blocks remain usable for reverse and random seek.
    #[cfg(windows)]
    pub fn retire_direct(&mut self, target: i64, reverse: bool) {
        self.frames.retain(|&pts, e| {
            if !matches!(&e.picture.pixels, crate::decoder::Pixels::Shared(s) if !s.copied || s.isolated()) {
                return true;
            }
            if pts == target || pts < target && e.end.is_some_and(|end| target < end) {
                return true; // long VFR hold, including a last picture
            }
            let discard = if reverse {
                pts > target || pts < target - 700_000
            } else {
                e.end.is_some_and(|end| end <= target)
                    || pts > target + 350_000
                    || (e.end.is_none() && pts < target - 400_000)
            };
            if discard {
                self.bytes -= e.bytes;
            }
            !discard
        });
    }

    /// Forward preroll needs the last picture and its successor only. If the
    /// next observed PTS is still <= target, the preceding interval is known
    /// not to contain the demand. Release that slice before decoding again.
    pub fn discard_preroll(&mut self, previous: Option<i64>, pts: i64, target: i64) {
        if let Some(prev) = previous
            && prev < pts
            && pts <= target
            && let Some(entry) = self.frames.remove(&prev)
        {
            self.bytes -= entry.bytes;
        }
    }

    pub fn before_first(&self, t: i64) -> bool {
        self.first_pts.is_some_and(|first| t < first)
    }

    pub fn finish(&mut self, last: i64) {
        if let Some(e) = self.frames.get_mut(&last) {
            e.end = Some(i64::MAX);
        }
    }

    /// A decoded GOP may be larger than the cache. Keep the demanded region,
    /// evicting by distance instead of dropping the block needed next in reverse.
    pub fn put(&mut self, picture: Frame, previous: Option<i64>, first: bool, target: i64) {
        let pts = picture.pts_us;
        if first {
            self.first_pts = Some(pts);
        }
        if picture.keyframe {
            self.starts.insert(pts);
            if self.starts.len() > 8192 {
                self.starts.pop_first();
            }
        }
        if let Some(p) = previous
            && p < pts
            && let Some(e) = self.frames.get_mut(&p)
        {
            e.end = Some(pts);
        }
        if self.frames.contains_key(&pts) {
            return;
        }
        let bytes = picture.width as usize * picture.height as usize * 3 / 2;
        self.bytes += bytes;
        self.frames.insert(
            pts,
            Entry {
                picture: Arc::new(picture),
                end: None,
                bytes,
            },
        );
        while self.frames.len() > MAX_PICTURES || self.bytes > MAX_BYTES && self.frames.len() > 2 {
            let first = *self.frames.first_key_value().unwrap().0;
            let last = *self.frames.last_key_value().unwrap().0;
            let old = if first.abs_diff(target) >= last.abs_diff(target) {
                self.frames.pop_first()
            } else {
                self.frames.pop_last()
            };
            self.bytes -= old.unwrap().1.bytes;
        }
    }

    pub(crate) fn pts_extent(&self) -> Option<(i64, i64)> {
        Some((
            *self.frames.first_key_value()?.0,
            *self.frames.last_key_value()?.0,
        ))
    }

    pub fn bytes(&self) -> usize {
        self.bytes
    }
    pub fn len(&self) -> usize {
        self.frames.len()
    }
    pub fn is_empty(&self) -> bool {
        self.frames.is_empty()
    }

    /// Walk only a contiguous run. When the left edge is close, decode the
    /// preceding GOP forward into the cache while presenting this one backward.
    pub fn reverse_start(&self, t: i64, lookahead: i64) -> Option<i64> {
        let mut edge = self.find(t)?.pts_us;
        if edge == 0 || self.first_pts == Some(edge) {
            return None;
        }
        for (&pts, frame) in self.frames.range(..edge).rev() {
            if frame.end != Some(edge) {
                break;
            }
            edge = pts;
            if t - edge >= lookahead {
                return None;
            }
        }
        if edge <= 0 || self.first_pts == Some(edge) {
            return None;
        }
        // Ask the demuxer to find the previous random access point. A long
        // GOP is consumed in blocks, never retained as an unbounded vector.
        let wanted = (edge - lookahead.max(120_000)).max(0);
        Some(
            self.starts
                .range(..=wanted)
                .next_back()
                .copied()
                .filter(|&k| wanted - k < 300_000)
                .unwrap_or(wanted),
        )
    }

    pub fn enough_forward(&self, t: i64, lookahead: i64) -> bool {
        let Some(hit) = self.find(t) else {
            return self.before_first(t);
        };
        let mut next = hit.pts_us;
        for (&pts, frame) in self.frames.range(next..) {
            if pts != next {
                return false;
            }
            let Some(end) = frame.end else {
                return false;
            };
            if end == i64::MAX || end > t + lookahead {
                return true;
            }
            next = end;
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::decoder::Pixels;

    fn picture(pts: i64, key: bool) -> Frame {
        Frame {
            pts_us: pts,
            duration_us: 1,
            keyframe: key,
            width: 64,
            height: 64,
            bt709: true,
            full_range: false,
            pixels: Pixels::Nv12(vec![]),
        }
    }

    #[test]
    fn vfr_holes_are_not_adjacent() {
        let mut r = Ring::default();
        r.put(picture(21_333, true), None, true, 0);
        r.put(picture(55_500, false), Some(21_333), false, 0);
        r.put(picture(300_000, true), None, false, 300_000);
        assert!(r.before_first(4));
        assert_eq!(r.find(55_499).unwrap().pts_us, 21_333);
        assert_eq!(r.find(55_500).unwrap().pts_us, 55_500);
        assert!(r.find(299_999).is_none());
        assert!(!r.enough_forward(40_000, 80_000));
        r.finish(300_000);
        assert!(r.enough_forward(300_001, 500_000));
    }

    #[test]
    fn forward_preroll_does_not_retain_a_whole_4k_gop() {
        let mut ring = Ring::default();
        let mut last = None;
        for t in (0..=1_000_000).step_by(10_000) {
            let mut frame = picture(t, t == 0);
            (frame.width, frame.height) = (3840, 2160);
            ring.put(frame, last, last.is_none(), 990_500);
            ring.discard_preroll(last, t, 990_500);
            last = Some(t);
        }
        assert_eq!(ring.len(), 2);
        assert_eq!(ring.find(990_500).unwrap().pts_us, 990_000);
    }

    #[test]
    fn previous_gop_is_prefetched_and_budget_holds() {
        let mut r = Ring::default();
        let mut last = None;
        for n in 30..=60 {
            let pts = n * 16_666;
            r.put(picture(pts, n % 30 == 0), last, false, 650_000);
            last = Some(pts);
        }
        assert!(r.reverse_start(550_000, 200_000).unwrap() < 30 * 16_666);
        assert!(r.reverse_start(950_000, 200_000).is_none());
        for n in (0..30).chain(61..500) {
            let pts = n * 16_666;
            r.put(picture(pts, n % 30 == 0), Some(pts - 16_666), n == 0, pts);
        }
        assert_eq!(r.len(), MAX_PICTURES);
        assert!(r.find(0).is_none());
        for n in (400..499).rev() {
            assert_eq!(r.find(n * 16_666 + 502).unwrap().pts_us, n * 16_666);
        }
    }
}
