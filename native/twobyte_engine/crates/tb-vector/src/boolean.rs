//! Merge Paths and Offset Paths: which parts of the plane several outlines cover together, with
//! the curves kept.
//!
//! Where the outlines cross is worked out on finely flattened copies in whole numbers by
//! `i_overlay` (MIT OR Apache-2.0); every flattened piece remembers which input segment it came
//! from and where on it. The result is then written back as exact parts of those input segments,
//! so a circle cut by a square stays a few cubics, not a few hundred lines. The cut points
//! are then moved onto where the curves themselves cross; where they only graze each other they
//! keep the flattening error, [`FLATTEN`] layer pixels for anything of sane size.
//!
//! Why not `linesweeper` 0.5 (which sweeps the curves themselves): tried on 2026-12-11 against
//! winding numbers of the inputs, it filled a cubic with a loop wrongly and got 62 of 300 random
//! pairs of curved outlines wrong, where `i_overlay` at a coarser tolerance than here missed 7;
//! it was also three to ten times slower, though it needed no flattening and fewer crates.
//!
//! [`offset`] follows EffectCraft's `crates/path/src/offset.rs` (MIT OR Apache-2.0, Copyright (c)
//! 2026 ArtCraft Team and the EffectCraft contributors): the region grown by the stroke of its
//! outline, or cut by it, and what the stroker left over inside a tight curve dropped.

use i_overlay::core::edge_data::{EdgeDataMerge, OverlayEdgeData};
use i_overlay::core::edge_overlay::{EdgeOverlay, InputEdge};
use i_overlay::core::fill_rule::FillRule;
use i_overlay::core::overlay::ShapeType;
use i_overlay::core::overlay_rule::OverlayRule;
use i_overlay::i_float::int::point::IntPoint;
use i_overlay::segm::boolean::ShapeCountBoolean;
use kurbo::{BezPath, CubicBez, Join, Line, ParamCurve, ParamCurveDeriv, ParamCurveNearest, PathSeg, Point, Shape as _, StrokeOpts};

use crate::frame::Rule;
use crate::shapes::Contour;

/// A flattened curve stays this close to the exact one, in layer pixels.
pub(crate) const FLATTEN: f64 = 0.01;

/// Flattened pieces one operation aims to stay under: past this it would take seconds, so the
/// curves are flattened less finely instead.
const MAX_PIECES: f64 = 150_000.0;

/// Most crossings of flattened pieces worth working out (by an estimate from their boxes). The
/// time and memory of an operation grow with them, and a path drawn all over itself has as many
/// as the square of its pieces; such an operation is not done.
const MAX_CROSSINGS: f64 = 2_000_000.0;

/// Most pieces of one segment.
const MAX_SPLIT: f64 = 4096.0;

/// Stroke expansion of an offset stays this close to the exact curve, in layer pixels, or this
/// part of its size and distance when that is more: at millions of pixels, a fixed closeness
/// would take more memory than there is.
const OFFSET_TOLERANCE: f64 = 1e-3;
const OFFSET_PRECISION: f64 = 1e-7;

/// Most pairs of a result contour and an outline segment looked at for leftovers.
const MAX_CHECKS: usize = 2_000_000;

/// An offset goes no further than this, in layer pixels.
pub(crate) const MAX_OFFSET: f64 = 1e6;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Mode {
    /// Covered by any input.
    Add,
    /// Covered by the first input and by none of the others.
    Subtract,
    /// Covered by every input.
    Intersect,
    /// Covered by an odd number of inputs.
    Exclude,
}

/// One input: its contours filled by one rule (an open contour is filled as if closed).
pub(crate) struct Region<'a> {
    pub contours: &'a [Contour],
    pub rule: Rule,
}

/// The flattened piece an edge of the integer overlay lies on.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Piece(u32);

impl OverlayEdgeData for Piece {
    type Store = ();

    /// Two inputs share this stretch: it is written back from the earlier one, always.
    fn merge(ctx: EdgeDataMerge<ShapeCountBoolean, Self>, (): &mut ()) -> Self {
        Piece(ctx.lhs_data.0.min(ctx.rhs_data.0))
    }
}

type Edge = InputEdge<i32, Piece>;

/// Piece `part` of `parts` equal parameter steps of segment `segment`.
#[derive(Clone, Copy)]
struct Origin {
    segment: u32,
    part: u32,
    parts: u32,
    from: IntPoint<i32>,
    to: IntPoint<i32>,
}

struct Flattened {
    scale: f64,
    /// How far a chord may stray, in layer pixels.
    tolerance: f64,
    segments: Vec<PathSeg>,
    pieces: Vec<Origin>,
}

impl Flattened {
    fn int(&self, p: Point) -> IntPoint<i32> {
        IntPoint::new((p.x * self.scale).round() as i32, (p.y * self.scale).round() as i32)
    }

    fn point(&self, p: IntPoint<i32>) -> Point {
        Point::new(f64::from(p.x) / self.scale, f64::from(p.y) / self.scale)
    }

    /// Adds one segment; its pieces go to `edges`.
    fn push(&mut self, segment: PathSeg, edges: &mut Vec<Edge>) {
        let parts = split_count(&segment, self.tolerance);
        let index = self.segments.len() as u32;
        let mut from = self.int(segment.start());
        for part in 0..parts {
            let end = if part + 1 == parts { segment.end() } else { segment.eval(f64::from(part + 1) / f64::from(parts)) };
            let to = self.int(end);
            if from != to {
                edges.push(InputEdge { a: from, b: to, data: Piece(self.pieces.len() as u32) });
            }
            self.pieces.push(Origin { segment: index, part, parts, from, to });
            from = to;
        }
        self.segments.push(segment);
    }

    /// All contours of a region, each closed.
    fn region(&mut self, contours: &[Contour]) -> Vec<Edge> {
        let mut edges = Vec::new();
        for contour in contours {
            let (Some(first), Some(last)) = (contour.segments.first(), contour.segments.last()) else { continue };
            for segment in &contour.segments {
                self.push(*segment, &mut edges);
            }
            if last.end() != first.start() {
                self.push(PathSeg::Line(Line::new(last.end(), first.start())), &mut edges);
            }
        }
        edges
    }

    /// Where on its input segment a result point on piece `origin` sits, 0..1.
    fn parameter(&self, origin: &Origin, p: IntPoint<i32>) -> f64 {
        let along = if p == origin.from {
            0.0
        } else if p == origin.to {
            1.0
        } else {
            let (dx, dy) = (f64::from(origin.to.x) - f64::from(origin.from.x), f64::from(origin.to.y) - f64::from(origin.from.y));
            let (px, py) = (f64::from(p.x) - f64::from(origin.from.x), f64::from(p.y) - f64::from(origin.from.y));
            ((px * dx + py * dy) / (dx * dx + dy * dy)).clamp(0.0, 1.0)
        };
        (f64::from(origin.part) + along) / f64::from(origin.parts)
    }
}

/// How many equal parameter steps keep a segment's chords within `tolerance` of it.
fn split_count(segment: &PathSeg, tolerance: f64) -> u32 {
    let bend = match segment {
        PathSeg::Line(_) => return 1,
        PathSeg::Quad(q) => (q.p0.to_vec2() - 2.0 * q.p1.to_vec2() + q.p2.to_vec2()).hypot() * 2.0,
        PathSeg::Cubic(c) => {
            let first = (c.p0.to_vec2() - 2.0 * c.p1.to_vec2() + c.p2.to_vec2()).hypot();
            let second = (c.p1.to_vec2() - 2.0 * c.p2.to_vec2() + c.p3.to_vec2()).hypot();
            6.0 * first.max(second)
        }
    };
    // A chord over a step h strays at most |second derivative| * h * h / 8.
    (bend / (8.0 * tolerance)).sqrt().ceil().clamp(1.0, MAX_SPLIT) as u32
}

/// A run of result edges along one input segment.
struct Run {
    segment: u32,
    from: f64,
    to: f64,
    start: IntPoint<i32>,
    end: IntPoint<i32>,
}

fn overlay(subject: &[Edge], clip: &[Edge], rule: OverlayRule, fill: FillRule) -> Vec<Vec<Vec<Edge>>> {
    let mut overlay = EdgeOverlay::<i32, Piece>::new(subject.len() + clip.len());
    overlay.add_edges(subject.iter().copied(), ShapeType::Subject);
    overlay.add_edges(clip.iter().copied(), ShapeType::Clip);
    overlay
        .build_vector_shapes(rule, fill)
        .into_iter()
        .map(|shape| {
            shape
                .into_iter()
                .map(|contour| contour.into_iter().map(|edge| InputEdge { a: edge.a, b: edge.b, data: edge.data }).collect())
                .collect()
        })
        .collect()
}

fn flat(shapes: Vec<Vec<Vec<Edge>>>) -> Vec<Edge> {
    shapes.into_iter().flatten().flatten().collect()
}

fn fill_rule(rule: Rule) -> FillRule {
    match rule {
        Rule::NonZero => FillRule::NonZero,
        Rule::EvenOdd => FillRule::EvenOdd,
    }
}

/// What the regions cover together under `mode`, as closed contours: outer ones clockwise on
/// screen, holes the other way, so they fill the same under either rule. None when the outlines
/// cross each other too often to work it out ([`MAX_CROSSINGS`]).
pub(crate) fn combine(regions: &[Region], mode: Mode) -> Option<Vec<Contour>> {
    let reach = regions
        .iter()
        .flat_map(|region| region.contours)
        .flat_map(|contour| &contour.segments)
        .map(|segment| {
            let b = segment.to_cubic();
            [b.p0, b.p1, b.p2, b.p3].iter().fold(0.0_f64, |m, p| m.max(p.x.abs()).max(p.y.abs()))
        })
        .fold(1.0_f64, f64::max);
    if !reach.is_finite() {
        return Some(Vec::new());
    }
    let pieces: f64 = regions
        .iter()
        .flat_map(|region| region.contours)
        .flat_map(|contour| &contour.segments)
        .map(|segment| f64::from(split_count(segment, FLATTEN)))
        .sum();
    let tolerance = FLATTEN * (pieces / MAX_PIECES).max(1.0).powi(2);
    // A power of two, so coordinates go there and back without rounding of their own; i_overlay
    // takes i32 up to 2^30.
    let scale = 2.0_f64.powf((f64::from(1 << 29) / reach).log2().floor()).min(65_536.0);
    let mut flattened = Flattened { scale, tolerance, segments: Vec::new(), pieces: Vec::new() };
    let mut inputs = Vec::with_capacity(regions.len());
    for region in regions {
        inputs.push((flattened.region(region.contours), region.rule));
    }
    if crossings(inputs.iter().flat_map(|(edges, _)| edges)) > MAX_CROSSINGS {
        return None;
    }
    let shapes = match inputs.as_slice() {
        [] => return Some(Vec::new()),
        [(only, rule)] => overlay(only, &[], OverlayRule::Subject, fill_rule(*rule)),
        [(first, one), (second, other)] if one == other => {
            let rule = match mode {
                Mode::Add => OverlayRule::Union,
                Mode::Subtract => OverlayRule::Difference,
                Mode::Intersect => OverlayRule::Intersect,
                Mode::Exclude => OverlayRule::Xor,
            };
            overlay(first, second, rule, fill_rule(*one))
        }
        _ => {
            // Each input on its own first: afterwards it winds once everywhere it covers.
            let clean: Vec<Vec<Edge>> =
                inputs.iter().map(|(edges, rule)| flat(overlay(edges, &[], OverlayRule::Subject, fill_rule(*rule)))).collect();
            let rest = || clean[1..].concat();
            match mode {
                Mode::Add => overlay(&clean.concat(), &[], OverlayRule::Subject, FillRule::NonZero),
                Mode::Exclude => overlay(&clean.concat(), &[], OverlayRule::Subject, FillRule::EvenOdd),
                Mode::Subtract => overlay(&clean[0], &rest(), OverlayRule::Difference, FillRule::NonZero),
                Mode::Intersect => {
                    let mut left = clean[0].clone();
                    for next in &clean[1..] {
                        left = flat(overlay(&left, next, OverlayRule::Intersect, FillRule::NonZero));
                    }
                    overlay(&left, &[], OverlayRule::Subject, FillRule::NonZero)
                }
            }
        }
    };
    let mut out: Vec<(f64, Contour)> =
        shapes.into_iter().flatten().filter_map(|edges| restore(&flattened, &edges)).collect();
    // In the order of the inputs the contours come from, whatever order the sweep met them in.
    out.sort_by(|a, b| a.0.total_cmp(&b.0));
    Some(out.into_iter().map(|(_, contour)| contour).collect())
}

/// About how many pairs of edges could cross: the boxes of some, spread evenly over the list,
/// against the boxes of all.
fn crossings<'a>(edges: impl Iterator<Item = &'a Edge>) -> f64 {
    const TRIED: usize = 256;
    let boxes: Vec<[i32; 4]> =
        edges.map(|e| [e.a.x.min(e.b.x), e.a.y.min(e.b.y), e.a.x.max(e.b.x), e.a.y.max(e.b.y)]).collect();
    if (boxes.len() as f64).powi(2) / 2.0 <= MAX_CROSSINGS {
        return 0.0;
    }
    let tried: Vec<&[i32; 4]> = boxes.iter().step_by(boxes.len().div_ceil(TRIED)).collect();
    let met: usize = tried
        .iter()
        .map(|a| boxes.iter().filter(|b| a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]).count())
        .sum();
    met as f64 / tried.len() as f64 * boxes.len() as f64 / 2.0
}

/// A result contour written back as parts of the input segments, starting at the earliest of
/// them, with its place among the inputs; None for a sliver.
fn restore(flattened: &Flattened, edges: &[Edge]) -> Option<(f64, Contour)> {
    if edges.len() < 2 {
        return None;
    }
    // Narrower than the flattening on average: two copies of one line it set apart, nothing drawn.
    let (mut area, mut around) = (0.0, 0.0);
    for edge in edges {
        let (a, b) = (flattened.point(edge.a), flattened.point(edge.b));
        area += a.x * b.y - a.y * b.x;
        around += a.distance(b);
    }
    if area.abs() < 4.0 * flattened.tolerance * around {
        return None;
    }
    let mut runs: Vec<Run> = Vec::new();
    for edge in edges {
        let origin = &flattened.pieces[edge.data.0 as usize];
        let run = Run {
            segment: origin.segment,
            from: flattened.parameter(origin, edge.a),
            to: flattened.parameter(origin, edge.b),
            start: edge.a,
            end: edge.b,
        };
        match runs.last_mut() {
            Some(last) if continues(flattened, last, &run) => {
                last.to = run.to;
                last.end = run.end;
            }
            _ => runs.push(run),
        }
    }
    if runs.len() > 1 && continues(flattened, &runs[runs.len() - 1], &runs[0]) {
        let last = runs.pop().expect("more than one run");
        runs[0].from = last.from;
        runs[0].start = last.start;
    }
    // A closed curve the operation left alone starts where it started: trims and dashes on the
    // result do not jump. A run the overlay walked backwards starts at its later end.
    let place = |run: &Run| f64::from(run.segment) + if run.to >= run.from { run.from } else { 1.0 };
    let first = (0..runs.len()).min_by(|&a, &b| place(&runs[a]).total_cmp(&place(&runs[b])))?;
    let order = place(&runs[first]);
    runs.rotate_left(first);

    let count = runs.len();
    let joints: Vec<Point> = (0..count)
        .map(|index| {
            let before = (index + count - 1) % count;
            if let Some(end) = exact_end(flattened, runs[index].segment, runs[index].from) {
                return end;
            }
            if let Some(end) = exact_end(flattened, runs[before].segment, runs[before].to) {
                return end;
            }
            let near = flattened.point(runs[index].start);
            let (one, other) = (flattened.segments[runs[before].segment as usize], flattened.segments[runs[index].segment as usize]);
            let Some((t, u, p)) = crossing(&one, &other, runs[before].to, runs[index].from, near, 8.0 * flattened.tolerance) else {
                return near;
            };
            runs[before].to = t;
            runs[index].from = u;
            p
        })
        .collect();
    let mut segments: Vec<PathSeg> = Vec::with_capacity(runs.len());
    for (index, run) in runs.iter().enumerate() {
        let (a, b) = (joints[index], joints[(index + 1) % joints.len()]);
        let part = match flattened.segments[run.segment as usize] {
            PathSeg::Line(_) => PathSeg::Line(Line::new(a, b)),
            curve => {
                let whole = curve.to_cubic();
                let (low, high) = (run.from.min(run.to), run.from.max(run.to));
                let mut sub = if low <= 0.0 && high >= 1.0 { whole } else { whole.subsegment(low..high) };
                if run.to < run.from {
                    sub = CubicBez::new(sub.p3, sub.p2, sub.p1, sub.p0);
                }
                PathSeg::Cubic(CubicBez::new(a, sub.p1 + (a - sub.p0), sub.p2 + (b - sub.p3), b))
            }
        };
        if let (Some(PathSeg::Line(last)), PathSeg::Line(line)) = (segments.last_mut(), part) {
            if straight_on(last.p0, last.p1, line.p1) {
                last.p1 = line.p1;
                continue;
            }
        }
        if part.start() != part.end() || matches!(part, PathSeg::Cubic(_)) {
            segments.push(part);
        }
    }
    // The side the contour started on in the middle.
    if let [PathSeg::Line(first), .., PathSeg::Line(last)] = segments.as_slice() {
        if straight_on(last.p0, last.p1, first.p1) {
            let whole = PathSeg::Line(Line::new(last.p0, first.p1));
            segments.pop();
            segments[0] = whole;
        }
    }
    (!segments.is_empty()).then_some((order, Contour { segments, closed: true }))
}

/// Where two segments cross, starting from `t` and `u` on them, when that is within `reach` of
/// `near`: the flattening only knows it roughly. None where they run along each other.
fn crossing(one: &PathSeg, other: &PathSeg, t: f64, u: f64, near: Point, reach: f64) -> Option<(f64, f64, Point)> {
    let (a, b) = (one.to_cubic(), other.to_cubic());
    let (da, db) = (a.deriv(), b.deriv());
    let (mut t, mut u) = (t, u);
    for _ in 0..8 {
        let (va, vb) = (da.eval(t).to_vec2(), db.eval(u).to_vec2());
        let across = va.cross(vb);
        if across.abs() < 1e-3 * va.hypot() * vb.hypot() {
            return None;
        }
        let gap = b.eval(u) - a.eval(t);
        t += gap.cross(vb) / across;
        u += gap.cross(va) / across;
        if !((-1e-3..=1.001).contains(&t) && (-1e-3..=1.001).contains(&u)) {
            return None;
        }
    }
    (t, u) = (t.clamp(0.0, 1.0), u.clamp(0.0, 1.0));
    let p = a.eval(t);
    (p.distance(b.eval(u)) < 1e-6 && p.distance(near) < reach).then_some((t, u, p))
}

/// The end of an input segment, exactly, when the run reaches it.
fn exact_end(flattened: &Flattened, segment: u32, t: f64) -> Option<Point> {
    let segment = &flattened.segments[segment as usize];
    if t <= 0.0 {
        Some(segment.start())
    } else if t >= 1.0 {
        Some(segment.end())
    } else {
        None
    }
}

/// Whether `next` goes on along the same input segment in the same direction as `last`.
fn continues(flattened: &Flattened, last: &Run, next: &Run) -> bool {
    if last.segment != next.segment || last.end != next.start {
        return false;
    }
    let forward = last.to > last.from;
    if forward != (next.to > next.from) {
        return false;
    }
    // Two pieces' own ideas of their shared point may differ by the rounding to whole numbers.
    let parts = f64::from(split_count(&flattened.segments[next.segment as usize], flattened.tolerance));
    (last.to - next.from).abs() * parts < 0.5
}

/// Whether `b` lies on the line from `a` on to `c`.
fn straight_on(a: Point, b: Point, c: Point) -> bool {
    let (whole, part) = (c - a, b - a);
    let length = whole.hypot();
    length > 0.0 && (part.cross(whole) / length).abs() < 1e-6 && part.dot(c - b) > 0.0
}

// ---------------------------------------------------------------------------- offset

/// The contours grown (`amount` > 0) or shrunk by `amount` layer pixels. Closed contours count as
/// the area `rule` fills; an open one becomes the outline of a band of `2 * |amount|` around it
/// (nothing when shrinking). Too tangled a path ([`combine`]) stays as it is.
pub(crate) fn offset(contours: &[Contour], rule: Rule, amount: f64, join: Join, miter: f64) -> Vec<Contour> {
    if amount == 0.0 {
        return contours.to_vec();
    }
    let distance = amount.abs().min(MAX_OFFSET);
    let size = contours.iter().flat_map(|contour| &contour.segments).map(PathSeg::bounding_box).reduce(|a, b| a.union(b));
    let size = size.map_or(0.0, |b| b.width().max(b.height()));
    let tolerance = OFFSET_TOLERANCE.max(OFFSET_PRECISION * (size + distance));
    let (closed, open): (Vec<Contour>, Vec<Contour>) = contours.iter().cloned().partition(|contour| contour.closed);
    let band = |contours: &[Contour]| -> Vec<Contour> {
        let mut path = BezPath::new();
        for contour in contours {
            contour.push_to(&mut path);
        }
        let style = kurbo::Stroke::new(2.0 * distance).with_join(join).with_miter_limit(miter.max(1.0)).with_caps(kurbo::Cap::Butt);
        contours_of(&kurbo::stroke(path.iter(), &style, &StrokeOpts::default(), tolerance))
    };
    let ring = if closed.is_empty() { Vec::new() } else { band(&closed) };
    let filled = Region { contours: &closed, rule };
    let around = Region { contours: &ring, rule: Rule::NonZero };
    let found = if amount < 0.0 {
        combine(&[filled, around], Mode::Subtract)
    } else {
        let strip = if open.is_empty() { Vec::new() } else { band(&open) };
        combine(&[filled, around, Region { contours: &strip, rule: Rule::NonZero }], Mode::Add)
    };
    found.map_or_else(|| contours.to_vec(), |found| without_leftovers(found, &closed, distance, amount > 0.0))
}

/// The stroker's inner side turns inside out where the curve is tighter than the distance, which
/// leaves holes (growing) or islands (shrinking) that are really within `distance` of the outline.
fn without_leftovers(found: Vec<Contour>, outline: &[Contour], distance: f64, growing: bool) -> Vec<Contour> {
    let paths: Vec<BezPath> = found
        .iter()
        .map(|contour| {
            let mut path = BezPath::new();
            contour.push_to(&mut path);
            path
        })
        .collect();
    // Every candidate is held against the whole outline; with thousands of both, specks smaller
    // than they are worth looking for would cost minutes.
    if found.len() * outline.iter().map(|contour| contour.segments.len()).sum::<usize>() > MAX_CHECKS {
        return found;
    }
    let left_over: Vec<bool> = paths
        .iter()
        .map(|path| {
            let outer = path.area() > 0.0;
            outer != growing && deep_point(path).is_some_and(|p| nearer_than(outline, p, distance * (1.0 - 1e-4) - 2.0 * FLATTEN))
        })
        .collect();
    if !left_over.contains(&true) {
        return found;
    }
    let inside_left_over = |index: usize| {
        let start = found[index].segments[0].start();
        left_over.iter().zip(&paths).enumerate().any(|(other, (&dropped, path))| dropped && other != index && path.winding(start) != 0)
    };
    let keep: Vec<bool> = (0..found.len()).map(|index| !left_over[index] && !inside_left_over(index)).collect();
    found.into_iter().zip(keep).filter_map(|(contour, keep)| keep.then_some(contour)).collect()
}

/// A point well inside a closed contour: the middle of its widest span on three level lines.
fn deep_point(path: &BezPath) -> Option<Point> {
    let bounds = path.bounding_box();
    if !(bounds.width() > 0.0 && bounds.height() > 0.0) {
        return None;
    }
    let mut lines: Vec<(Point, Point)> = Vec::new();
    for segment in path.segments() {
        let parts = split_count(&segment, FLATTEN).min(64);
        let mut from = segment.start();
        for part in 1..=parts {
            let to = segment.eval(f64::from(part) / f64::from(parts));
            lines.push((from, to));
            from = to;
        }
    }
    let mut best: Option<(f64, Point)> = None;
    for level in [0.5, 0.3, 0.7] {
        let y = bounds.y0 + bounds.height() * level;
        let mut crossings: Vec<f64> = lines
            .iter()
            .filter(|(a, b)| (a.y <= y) != (b.y <= y))
            .map(|(a, b)| a.x + (y - a.y) / (b.y - a.y) * (b.x - a.x))
            .collect();
        crossings.sort_by(f64::total_cmp);
        for pair in crossings.chunks_exact(2) {
            let span = pair[1] - pair[0];
            if best.is_none_or(|(widest, _)| span > widest) {
                best = Some((span, Point::new((pair[0] + pair[1]) / 2.0, y)));
            }
        }
    }
    best.map(|(_, p)| p)
}

fn nearer_than(outline: &[Contour], p: Point, distance: f64) -> bool {
    distance > 0.0
        && outline.iter().flat_map(|contour| &contour.segments).any(|segment| {
            let box_ = segment.bounding_box();
            let (dx, dy) = ((box_.x0 - p.x).max(p.x - box_.x1).max(0.0), (box_.y0 - p.y).max(p.y - box_.y1).max(0.0));
            dx * dx + dy * dy < distance * distance && segment.nearest(p, 1e-6).distance_sq < distance * distance
        })
}

/// The subpaths of a kurbo path as contours; a closed one ends where it starts.
pub(crate) fn contours_of(path: &BezPath) -> Vec<Contour> {
    path.subpaths()
        .filter_map(|elements| {
            let closed = matches!(elements.last(), Some(kurbo::PathEl::ClosePath));
            let segments: Vec<PathSeg> =
                kurbo::segments(elements.iter().copied()).filter(|s| !(matches!(s, PathSeg::Line(_)) && s.start() == s.end())).collect();
            (!segments.is_empty()).then_some(Contour { segments, closed })
        })
        .collect()
}
