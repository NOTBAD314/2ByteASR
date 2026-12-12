//! Trim paths, with the semantics of Lottie / Skottie's TrimPath.
//!
//! Start and end are fractions of the length (clamped to 0..1, swapped if reversed), the offset
//! is in turns. A range that reaches past the end wraps round to the start. A trimmed closed
//! contour becomes open, so a stroke gets caps at its new ends; where a closed contour keeps both
//! its end and its start, the two pieces are joined across the seam so the stroke turns the
//! corner there.
//!
//! Lengths come from kurbo's `arclen` and cut points from `inv_arclen`, both at a fixed accuracy
//! in layer pixels, so the result does not depend on the output size.

use kurbo::{ParamCurve, ParamCurveArclen, PathSeg};

use crate::frame::{Trim, TrimMode};
use crate::shapes::Contour;

/// Accuracy of arc lengths and cut points, in layer pixels.
pub(crate) const ARCLEN_ACCURACY: f64 = 1e-3;

/// Pieces shorter than this (layer pixels) are dropped, so a range that ends exactly where a
/// path ends does not leave a dot of round cap at the start of the next.
const MIN_PIECE: f64 = 1e-9;

/// What a trim keeps, as fractions of the length.
#[derive(Clone, Debug, PartialEq)]
pub(crate) enum Ranges {
    All,
    Nothing,
    /// One or two `(from, to)` pieces with `0 <= from < to <= 1`; two when the range wraps.
    Parts(Vec<(f64, f64)>),
}

pub(crate) fn ranges(trim: &Trim) -> Ranges {
    let mut start = trim.start.clamp(0.0, 1.0);
    let mut end = trim.end.clamp(0.0, 1.0);
    if start > end {
        std::mem::swap(&mut start, &mut end);
    }
    if end - start >= 1.0 {
        return Ranges::All;
    }
    if end == start {
        return Ranges::Nothing;
    }
    let mut shift = trim.offset - trim.offset.floor();
    if !(shift < 1.0) {
        // A tiny negative offset rounds to exactly 1.
        shift = 0.0;
    }
    start += shift;
    end += shift;
    if start >= 1.0 {
        start -= 1.0;
        end -= 1.0;
    }
    if end <= 1.0 {
        Ranges::Parts(vec![(start, end)])
    } else {
        Ranges::Parts(vec![(start, 1.0), (0.0, end - 1.0)])
    }
}

/// A contour with the arc length of each segment.
pub struct Measured<'a> {
    contour: &'a Contour,
    /// `ends[i]` is the length from the start to the end of segment `i`.
    ends: Vec<f64>,
}

impl<'a> Measured<'a> {
    pub fn new(contour: &'a Contour) -> Self {
        let mut total = 0.0;
        let ends = contour
            .segments
            .iter()
            .map(|segment| {
                total += segment.arclen(ARCLEN_ACCURACY);
                total
            })
            .collect();
        Self { contour, ends }
    }

    pub fn length(&self) -> f64 {
        self.ends.last().copied().unwrap_or(0.0)
    }

    fn start_of(&self, index: usize) -> f64 {
        if index == 0 { 0.0 } else { self.ends[index - 1] }
    }

    /// The parameter on segment `index` at distance `along` from the contour's start.
    fn parameter(&self, index: usize, along: f64) -> f64 {
        let segment = &self.contour.segments[index];
        let (from, to) = (self.start_of(index), self.ends[index]);
        if along <= from {
            0.0
        } else if along >= to {
            1.0
        } else {
            segment.inv_arclen(along - from, ARCLEN_ACCURACY).clamp(0.0, 1.0)
        }
    }

    /// The segment and the parameter on it at distance `along` from the contour's start, held
    /// within the contour. None when the contour has no segments.
    pub fn locate(&self, along: f64) -> Option<(&'a PathSeg, f64)> {
        let last = self.contour.segments.len().checked_sub(1)?;
        let index = self.ends.partition_point(|&end| end < along).min(last);
        Some((&self.contour.segments[index], self.parameter(index, along)))
    }

    /// The segments between distances `from` and `to` (`0 <= from < to <= length`).
    fn piece(&self, from: f64, to: f64, out: &mut Vec<PathSeg>) {
        let segments = &self.contour.segments;
        let count = segments.len();
        // The first segment that ends after `from`, and the last that starts before `to`, so a
        // cut exactly on a vertex does not add an empty segment.
        let first = self.ends.partition_point(|&end| end <= from).min(count - 1);
        let last = (0..count).take_while(|&index| self.start_of(index) < to).last().unwrap_or(0).max(first);
        let t0 = self.parameter(first, from);
        let t1 = self.parameter(last, to);
        if first == last {
            if t1 > t0 {
                out.push(cut(&segments[first], t0, t1));
            }
            return;
        }
        if t0 < 1.0 {
            out.push(cut(&segments[first], t0, 1.0));
        }
        out.extend_from_slice(&segments[first + 1..last]);
        if t1 > 0.0 {
            out.push(cut(&segments[last], 0.0, t1));
        }
    }
}

/// Part of a segment; the segment itself when nothing is cut off, so untouched geometry stays
/// bit for bit the same.
fn cut(segment: &PathSeg, t0: f64, t1: f64) -> PathSeg {
    if t0 <= 0.0 && t1 >= 1.0 { *segment } else { segment.subsegment(t0..t1) }
}

/// What remains of one contour when the pieces `[from, to]` (in its own length, already
/// clipped to it) are kept.
fn keep(measured: &Measured, pieces: &[(f64, f64)], out: &mut Vec<Contour>) {
    let length = measured.length();
    if pieces.iter().any(|&(from, to)| from <= 0.0 && to >= length) {
        out.push(measured.contour.clone());
        return;
    }
    let reaches_end = pieces.iter().position(|&(_, to)| to >= length);
    let from_start = pieces.iter().position(|&(from, _)| from <= 0.0);
    let mut joined = None;
    if measured.contour.closed {
        if let (Some(tail), Some(head)) = (reaches_end, from_start) {
            if tail != head {
                joined = Some((tail, head));
            }
        }
    }
    for (index, &(from, to)) in pieces.iter().enumerate() {
        let mut segments = Vec::new();
        match joined {
            Some((_, head)) if index == head => continue,
            Some((tail, head)) if index == tail => {
                // The end of the contour, then on across the seam into its start.
                measured.piece(from, to, &mut segments);
                measured.piece(pieces[head].0, pieces[head].1, &mut segments);
            }
            _ => measured.piece(from, to, &mut segments),
        }
        if !segments.is_empty() {
            out.push(Contour { segments, closed: false });
        }
    }
}

/// Clips the pieces `[from, to]` (in a length that runs from `start` to `end`) to that span and
/// makes them relative to `start`. A piece that reaches a span's end gets exactly its length.
fn clip(pieces: &[(f64, f64)], start: f64, end: f64, length: f64) -> Vec<(f64, f64)> {
    pieces
        .iter()
        .filter_map(|&(from, to)| {
            let from = if from <= start { 0.0 } else { from - start };
            let to = if to >= end { length } else { to - start };
            (to - from > MIN_PIECE).then_some((from, to))
        })
        .collect()
}

/// What the trim leaves of an item's paths.
#[cfg(test)]
pub(crate) fn apply(contours: Vec<Contour>, trim: &Trim) -> Vec<Contour> {
    apply_groups(vec![contours], trim).remove(0)
}

/// What the trim leaves of each group (the copies of a repeated item): one after another is one
/// after another through all of them.
pub(crate) fn apply_groups(groups: Vec<Vec<Contour>>, trim: &Trim) -> Vec<Vec<Contour>> {
    let parts = match ranges(trim) {
        Ranges::All => return groups,
        Ranges::Nothing => return vec![Vec::new(); groups.len()],
        Ranges::Parts(parts) => parts,
    };
    let measured: Vec<Vec<Measured>> = groups.iter().map(|contours| contours.iter().map(Measured::new).collect()).collect();
    let mut out = vec![Vec::new(); groups.len()];
    match trim.mode {
        TrimMode::Simultaneous => {
            for (contours, out) in measured.iter().zip(&mut out) {
                for contour in contours {
                    let length = contour.length();
                    let pieces: Vec<(f64, f64)> = parts.iter().map(|&(from, to)| (from * length, to * length)).collect();
                    keep(contour, &clip(&pieces, 0.0, length, length), out);
                }
            }
        }
        TrimMode::Individual => {
            let total: f64 = measured.iter().flatten().map(Measured::length).sum();
            let pieces: Vec<(f64, f64)> = parts.iter().map(|&(from, to)| (from * total, to * total)).collect();
            let mut start = 0.0;
            for (contours, out) in measured.iter().zip(&mut out) {
                for contour in contours {
                    let length = contour.length();
                    let end = start + length;
                    keep(contour, &clip(&pieces, start, end, length), out);
                    start = end;
                }
            }
        }
    }
    out
}

/// Total arc length of contours, as the trim measures it.
#[cfg(test)]
pub(crate) fn length(contours: &[Contour]) -> f64 {
    contours.iter().map(|contour| Measured::new(contour).length()).sum()
}
