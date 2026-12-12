//! The ink pen: samples to a filled outline whose width follows the pressure.
//!
//! A port of perfect-freehand <https://github.com/steveruizok/perfect-freehand> (commit
//! 176e00f2399f4969e1b0965c5921d96a3e50ce9f, `packages/perfect-freehand/src`):
//!
//! > MIT License, Copyright (c) 2021 Stephen Ruiz Ltd
//! >
//! > Permission is hereby granted, free of charge, to any person obtaining a copy of this software
//! > and associated documentation files (the "Software"), to deal in the Software without
//! > restriction, including without limitation the rights to use, copy, modify, merge, publish,
//! > distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
//! > Software is furnished to do so, subject to the following conditions:
//! >
//! > The above copyright notice and this permission notice shall be included in all copies or
//! > substantial portions of the Software.
//! >
//! > THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
//! > BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
//! > NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
//! > DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
//! > OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
//!
//! Left out: pressure made up from speed (done once, while recording, see `record`), flat caps, and
//! easings to choose. A stroke of two samples keeps their pressure (the original loses it), and one
//! shorter than half its width has round ends whatever its style, so that a tap shows. With a pointed
//! start the first points are not left out (`hold`), which made a notch there. A stroke is always drawn as a finished one (`last`), so what is seen while
//! drawing is what its first samples give later. Added: cutting off the start. `sin`, `cos` and
//! `hypot` come from `libm`, the same on every machine.

use kurbo::{BezPath, Point, Vec2};

use crate::stroke::InkStyle;

/// PI with a tiny offset: exact half turns made some renderers drop the cap.
const FIXED_PI: f64 = std::f64::consts::PI + 0.0001;
const START_CAP: usize = 13;
const END_CAP: usize = 29;
const CORNER_CAP: usize = 13;
/// Points this close to the end only add noise to it.
const END_NOISE: f64 = 3.0;
const MIN_RADIUS: f64 = 0.01;
/// How far the drawn lines may be from the curve, in pixels.
const FLATNESS: f64 = 0.04;

fn length(v: Vec2) -> f64 {
    libm::hypot(v.x, v.y)
}

/// A quarter turn.
fn per(v: Vec2) -> Vec2 {
    Vec2::new(v.y, -v.x)
}

fn rotated(point: Point, center: Point, turn: f64) -> Point {
    let (sin, cos) = (libm::sin(turn), libm::cos(turn));
    let v = point - center;
    Point::new(v.x * cos - v.y * sin + center.x, v.x * sin + v.y * cos + center.y)
}

/// `step, 2 * step, ...` summed up while `within`, as the original's loops do.
fn turns(steps: usize, within: impl Fn(f64) -> bool) -> impl Iterator<Item = f64> {
    let step = 1.0 / steps as f64;
    std::iter::successors(Some(step), move |t| Some(t + step)).take_while(move |t| within(*t))
}

/// A sample as the outline sees it.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Raw {
    pub at: Point,
    pub pressure: f64,
}

/// A point of the evened-out line.
#[derive(Clone, Copy, Debug)]
pub(crate) struct LinePoint {
    at: Point,
    pressure: f64,
    /// Unit vector back to the point before.
    back: Vec2,
    running: f64,
}

/// Walks along the samples, each point pulled only part of the way to the next sample.
pub(crate) struct Streamline {
    pull: f64,
    size: f64,
    pub prev: Point,
    running: f64,
    started: bool,
}

impl Streamline {
    /// `hold`: leave out what comes before the line is `size` long, where a round end hides it.
    pub fn new(first: Point, streamline: f64, size: f64, hold: bool) -> Self {
        Self { pull: 0.15 + (1.0 - streamline) * 0.85, size, prev: first, running: 0.0, started: !hold }
    }

    /// The next point, `None` while the line has not left its first point.
    pub fn step(&mut self, raw: Raw, last: bool) -> Option<LinePoint> {
        let at = if last { raw.at } else { self.prev + (raw.at - self.prev) * self.pull };
        if at == self.prev {
            return None;
        }
        let back = self.prev - at;
        let distance = length(back);
        self.running += distance;
        if !last && !self.started {
            if self.running < self.size {
                return None;
            }
            self.started = true;
        }
        self.prev = at;
        Some(LinePoint { at, pressure: raw.pressure, back: back / distance, running: self.running })
    }
}

/// `getStrokePoints`, of a finished stroke.
pub(crate) fn line(samples: &[Raw], streamline: f64, size: f64, hold: bool) -> Vec<LinePoint> {
    let Some(first) = samples.first() else { return Vec::new() };
    // Two samples get points between them, one gets a neighbour: there has to be a line.
    let extra: Vec<Raw>;
    let samples = match samples {
        [only] => {
            extra = vec![*only, Raw { at: only.at + Vec2::new(1.0, 1.0), ..*only }];
            &extra[..]
        }
        [from, to] => {
            let between = (1..5).map(|step| Raw {
                at: from.at + (to.at - from.at) * (f64::from(step) / 4.0),
                pressure: from.pressure + (to.pressure - from.pressure) * (f64::from(step) / 4.0),
            });
            extra = std::iter::once(*from).chain(between).collect();
            &extra[..]
        }
        _ => samples,
    };
    let mut walk = Streamline::new(first.at, streamline, size, hold);
    let mut points = vec![LinePoint { at: first.at, pressure: first.pressure, back: Vec2::new(1.0, 1.0), running: 0.0 }];
    for (index, raw) in samples.iter().enumerate().skip(1) {
        points.extend(walk.step(*raw, index == samples.len() - 1));
    }
    points[0].back = points.get(1).map_or(Vec2::ZERO, |next| next.back);
    points
}

/// Cuts off the first `from` (0..1) of the line's length.
pub(crate) fn cut_start(points: &mut Vec<LinePoint>, from: f64) {
    let total = points.last().map_or(0.0, |point| point.running);
    let cut = from * total;
    if cut <= 0.0 || points.len() < 2 {
        return;
    }
    let next = points.partition_point(|point| point.running <= cut).min(points.len() - 1);
    let (a, b) = (points[next - 1], points[next]);
    let t = if b.running > a.running { (cut - a.running) / (b.running - a.running) } else { 0.0 };
    points.drain(..next - 1);
    points[0] = LinePoint {
        at: a.at + (b.at - a.at) * t,
        pressure: a.pressure + (b.pressure - a.pressure) * t,
        back: b.back,
        running: cut,
    };
    for point in points.iter_mut() {
        point.running -= cut;
    }
}

/// The two sides of a stroke and its ends, before they are joined.
#[derive(Clone, Debug, Default)]
pub(crate) struct Outline {
    left: Vec<Point>,
    right: Vec<Point>,
    end: Vec<Point>,
    start: Vec<Point>,
}

/// `getStrokeOutlinePoints`.
pub(crate) fn outline(points: &[LinePoint], size: f64, style: &InkStyle) -> Outline {
    let mut out = Outline::default();
    let (Some(first), Some(last)) = (points.first(), points.last()) else { return out };
    let total = last.running;
    // Too short to come to a point at both ends: pointed, nothing of it would be left.
    let dot = InkStyle { taper_in: 0.0, taper_out: 0.0, ..*style };
    let style = if total < size / 2.0 { &dot } else { style };
    let min_distance = (size * style.smoothing) * (size * style.smoothing);
    let radius_at = |pressure: f64| {
        if style.thinning == 0.0 { size / 2.0 } else { size * (0.5 - style.thinning * (0.5 - pressure)) }
    };
    if points.len() == 1 {
        let start = first.at + per(Vec2::new(-1.0, -1.0)) / length(Vec2::new(1.0, 1.0)) * -radius_at(first.pressure).max(MIN_RADIUS);
        out.left.extend(turns(START_CAP, |t| t <= 1.0).map(|t| rotated(start, first.at, FIXED_PI * 2.0 * t)));
        return out;
    }
    let mut radius = radius_at(last.pressure);
    let mut prev_back = first.back;
    let (mut prev_left, mut prev_right) = (first.at, first.at);
    let mut was_corner = false;
    for (index, point) in points.iter().enumerate() {
        let is_last = index == points.len() - 1;
        if !is_last && total - point.running < END_NOISE {
            continue;
        }
        radius = radius_at(point.pressure);
        let from_start = if point.running < style.taper_in {
            let t = point.running / style.taper_in;
            t * (2.0 - t)
        } else {
            1.0
        };
        let left_over = total - point.running;
        let from_end = if left_over < style.taper_out {
            let t = left_over / style.taper_out - 1.0;
            t * t * t + 1.0
        } else {
            1.0
        };
        radius = (radius * from_start.min(from_end)).max(MIN_RADIUS);

        let next_back = if is_last { point.back } else { points[index + 1].back };
        let next_dot = if is_last { 1.0 } else { point.back.dot(next_back) };
        let is_corner = point.back.dot(prev_back) < 0.0 && !was_corner;
        let before_corner = next_dot < 0.0;
        if is_corner || before_corner {
            // A sharp turn: a round cap here, then on with the next point.
            let offset = per(prev_back) * radius;
            let (mut left, mut right) = (prev_left, prev_right);
            for t in std::iter::once(0.0).chain(turns(CORNER_CAP, |t| t <= 1.0)) {
                left = rotated(point.at - offset, point.at, FIXED_PI * t);
                right = rotated(point.at + offset, point.at, FIXED_PI * -t);
                out.left.push(left);
                out.right.push(right);
            }
            (prev_left, prev_right) = (left, right);
            if before_corner {
                was_corner = true;
            }
            continue;
        }
        was_corner = false;
        if is_last {
            let offset = per(point.back) * radius;
            out.left.push(point.at - offset);
            out.right.push(point.at + offset);
            continue;
        }
        let offset = per(next_back + (point.back - next_back) * next_dot) * radius;
        let (left, right) = (point.at - offset, point.at + offset);
        if index <= 1 || (prev_left - left).hypot2() > min_distance {
            out.left.push(left);
            prev_left = left;
        }
        if index <= 1 || (prev_right - right).hypot2() > min_distance {
            out.right.push(right);
            prev_right = right;
        }
        prev_back = point.back;
    }
    if style.taper_in == 0.0 {
        let from = out.right.first().copied().unwrap_or(first.at);
        out.start.extend(turns(START_CAP, |t| t <= 1.0).map(|t| rotated(from, first.at, FIXED_PI * t)));
    }
    if style.taper_out > 0.0 {
        out.end.push(last.at);
        out.end.push(last.at); // twice: `path` rounds every corner off, and this one is the tip
    } else {
        // One and a half turns, which handles a sharp turn right at the end.
        let from = last.at + per(-last.back) * radius;
        out.end.extend(turns(END_CAP, |t| t < 1.0).map(|t| rotated(from, last.at, FIXED_PI * 3.0 * t)));
    }
    out
}

impl Outline {
    /// The points in the order they go around the stroke.
    pub fn points(&self) -> impl Iterator<Item = Point> + Clone + '_ {
        self.left.iter().chain(&self.end).chain(self.right.iter().rev()).chain(&self.start).copied()
    }

    /// The closed outline: the points are handles, the curve goes through the middles between them
    /// (as the original's readme draws it), given as short straight lines.
    ///
    /// Lines because the rasteriser treats a curve a little differently once its outline reaches past
    /// the block being filled, and then a stroke growing at one end changes pixels at the other.
    pub fn path(&self) -> BezPath {
        let points: Vec<Point> = self.points().collect();
        let mut path = BezPath::new();
        let Some(last) = points.last() else { return path };
        let mut from = last.midpoint(points[0]);
        path.move_to(from);
        for (index, point) in points.iter().enumerate() {
            let to = point.midpoint(points[(index + 1) % points.len()]);
            // A quadratic cut into n equal steps is at most |from - 2 handle + to| / 4n^2 off.
            let bend = length((from - *point) + (to - *point));
            let steps = (bend / (4.0 * FLATNESS)).sqrt().ceil().clamp(1.0, 64.0) as u32;
            for step in 1..steps {
                let t = f64::from(step) / f64::from(steps);
                let (a, b) = (from + (*point - from) * t, *point + (to - *point) * t);
                path.line_to(a + (b - a) * t);
            }
            path.line_to(to);
            from = to;
        }
        path.close_path();
        path
    }

    /// The box `(x0, y0, x1, y1)` everything that differs between two outlines of one stroke lies in;
    /// `None` when they are the same.
    ///
    /// Where both agree on the first points of either side, the outlines only differ by the loop made
    /// of the rest, and nothing outside that loop's box is filled differently.
    pub fn difference(&self, other: &Outline) -> Option<[f64; 4]> {
        let same = |a: &[Point], b: &[Point]| a.iter().zip(b).take_while(|(a, b)| a == b).count();
        let (left, right) = (same(&self.left, &other.left), same(&self.right, &other.right));
        let grown = |one: &Outline| left < one.left.len() || right < one.right.len();
        if !grown(self) && !grown(other) && self.end == other.end && self.start == other.start {
            return None;
        }
        // The curve between two handles depends on both, so the loop starts two points earlier.
        let (left, right) = (left.saturating_sub(2), right.saturating_sub(2));
        let mut bounds = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
        for one in [self, other] {
            let rest = one.left[left.min(one.left.len())..].iter().chain(&one.right[right.min(one.right.len())..]);
            let start = if left == 0 || right == 0 { &one.start[..] } else { &[] };
            for point in rest.chain(&one.end).chain(start) {
                bounds = [bounds[0].min(point.x), bounds[1].min(point.y), bounds[2].max(point.x), bounds[3].max(point.y)];
            }
        }
        Some(bounds)
    }
}
