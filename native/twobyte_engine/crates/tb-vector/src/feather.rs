//! Feather: a soft edge outside an outline, of one width or of a width that varies along it.
//!
//! The outline keeps its full strength up to its own edge; from there it fades to nothing at the
//! feather's width, following [`fade`]. With `w(s)` the width at the point `s` of the outline, the
//! strength at a point `p` outside is `fade(min over s of |p - s| / w(s))`: the strongest of what
//! every point of the outline gives. For one width that is the distance to the outline; where
//! widths differ it stays continuous, also across a narrow gap, which "the width at the nearest
//! point" does not.
//!
//! The minimum is exact for a line whose width runs evenly from end to end ([`Segment::nearest`]),
//! so curves are flattened first. Only a few lines matter to any one pixel: [`Field::paint`] halves
//! the picture again and again and hands each part the lines that can still be the nearest there.
//! A large one is shared out to threads in bands of rows; the bytes do not depend on how many.

use std::sync::{Mutex, PoisonError};

use kurbo::{Affine, BezPath, PathEl, PathSeg, Point, Shape as _};

use crate::frame::{MAX_FEATHER, Source};
use crate::shapes;

/// Side of the squares (output pixels) whose pixels are worked out one by one.
const LEAF: u32 = 8;

/// Rows of a band, which one thread paints at a time: whole squares of every size asked about in
/// [`Painter::is_covered`].
const BAND: u32 = LEAF * 8;

/// Fewest pixels worth starting threads for.
const SHARED: u32 = 256 * 256;

/// Most threads for one outline. Half the machine at most: the rest is busy with the video.
const MOST_THREADS: usize = 6;

/// Longest piece, in output pixels, of an outline whose width varies: the width of a piece runs
/// evenly from end to end.
const PIECE: f64 = 4.0;

/// Pieces between two vertices whose widths differ: the width eases in and out along them.
const EASE_PIECES: usize = 32;

/// Most comparisons made to find the widths of one outline; past it the search looks at every
/// second, third… piece of the original.
const MOST_LOOKUPS: usize = 30_000_000;

/// Strength `x` of the way (0..1) from the edge to the end of the feather: smoothstep, which leaves
/// the edge and arrives at nothing without a visible line.
#[inline]
fn fade(x: f32) -> f32 {
    let left = 1.0 - x.clamp(0.0, 1.0);
    left * left * (3.0 - 2.0 * left)
}

/// `value` held in `0..=most` (two compares: what one SIMD instruction does).
#[inline(always)]
fn clamped(value: f32, most: f32) -> f32 {
    let value = if value > 0.0 { value } else { 0.0 };
    if value < most { value } else { most }
}

/// A piece of an outline as a line, with the width of the feather along it. Layer pixels.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Segment {
    x: f32,
    y: f32,
    /// Unit direction.
    along_x: f32,
    along_y: f32,
    length: f32,
    width: f32,
    /// How much the width grows per layer pixel.
    growth: f32,
    widest: f32,
}

impl Segment {
    fn new(a: Point, b: Point, width_a: f64, width_b: f64) -> Option<Self> {
        let length = a.distance(b);
        if !(length > 1e-9) || (width_a <= 0.0 && width_b <= 0.0) {
            return None;
        }
        Some(Self {
            x: a.x as f32,
            y: a.y as f32,
            along_x: ((b.x - a.x) / length) as f32,
            along_y: ((b.y - a.y) / length) as f32,
            length: length as f32,
            width: width_a as f32,
            growth: ((width_b - width_a) / length) as f32,
            widest: width_a.max(width_b) as f32,
        })
    }

    /// Distance to the line.
    #[inline(always)]
    fn distance(&self, px: f32, py: f32) -> f32 {
        let (dx, dy) = (px - self.x, py - self.y);
        let x = dx * self.along_x + dy * self.along_y;
        let y = dy * self.along_x - dx * self.along_y;
        let off = x - x.max(0.0).min(self.length);
        (off * off + y * y).sqrt()
    }

    /// Distance to the point of the line that gives the most at `(px, py)`, and the width there, by
    /// [`best_along`].
    #[inline(always)]
    fn nearest(&self, px: f32, py: f32) -> (f32, f32) {
        let (dx, dy) = (px - self.x, py - self.y);
        let (ratio, width) =
            self.best_along(dx * self.along_x + dy * self.along_y, dy * self.along_x - dx * self.along_y);
        (ratio.sqrt() * width, width)
    }

    /// The least `(distance / width)²` along the line for a point `x` along and `y` across it, and
    /// the width there.
    /// With `x` along and `y` across the line, `(x - t)² + y²` over `(w + g t)²` is least at
    /// `t = x + g y² / (w + g x)`.
    #[inline(always)]
    fn best_along(&self, x: f32, y: f32) -> (f32, f32) {
        let here = self.width + self.growth * x;
        let end = if self.growth > 0.0 { self.length } else { 0.0 };
        let inside = x + self.growth * y * y / here;
        let t = clamped(if here > 0.0 { inside } else { end }, self.length);
        let off = x - t;
        let width = self.width + self.growth * t;
        let width = if width > 1e-6 { width } else { 1e-6 };
        ((off * off + y * y) / (width * width), width)
    }
}

/// The widths along an item's own paths, as its vertices give them.
pub(crate) struct Widths {
    /// One width all along.
    pub even: Option<f64>,
    pieces: Vec<(Point, Point, f64, f64)>,
}

impl Widths {
    /// For an item `width` wide. With `filled` the straight line that closes an open path counts too.
    pub fn new(width: f64, paths: &[Source], factors: &[Vec<f64>], filled: bool, tolerance: f64) -> Self {
        let segments: Vec<(PathSeg, f64, f64)> =
            paths.iter().zip(factors).flat_map(|(source, factors)| shapes::factors(source, factors, filled)).collect();
        let first = segments.first().map_or(1.0, |(_, from, _)| *from);
        let wide = |factor: f64| (width * factor).min(MAX_FEATHER);
        if segments.iter().all(|&(_, from, to)| from == first && to == first) {
            return Self { even: Some(wide(first)), pieces: Vec::new() };
        }
        let mut pieces = Vec::new();
        for (segment, from, to) in &segments {
            eased(segment, wide(*from), wide(*to), tolerance, &mut pieces);
        }
        Self { even: None, pieces }
    }

    /// The width at the point of the item's own outline nearest to `point`.
    fn at(&self, point: Point, step: usize) -> f64 {
        let mut best = (f64::INFINITY, 0.0);
        for &(a, b, width_a, width_b) in self.pieces.iter().step_by(step) {
            let along = b - a;
            let t = ((point - a).dot(along) / along.hypot2()).clamp(0.0, 1.0);
            let far = (a + along * t - point).hypot2();
            if far < best.0 {
                best = (far, width_a + (width_b - width_a) * t);
            }
        }
        best.1
    }
}

/// A segment as lines with their widths. Between two widths the change eases in and out over the
/// length of the segment, so the feather's outer edge has no corner at a vertex.
fn eased(segment: &PathSeg, from: f64, to: f64, tolerance: f64, pieces: &mut Vec<(Point, Point, f64, f64)>) {
    let mut points = Vec::new();
    kurbo::flatten(segment.path_elements(tolerance), tolerance, |element| match element {
        PathEl::MoveTo(p) | PathEl::LineTo(p) => points.push(p),
        _ => {}
    });
    let total: f64 = points.windows(2).map(|pair| pair[0].distance(pair[1])).sum();
    if !(total > 0.0) {
        return;
    }
    let width = |done: f64| {
        let s = (done / total).clamp(0.0, 1.0);
        from + (to - from) * s * s * (3.0 - 2.0 * s)
    };
    let longest = if from == to { f64::INFINITY } else { total / EASE_PIECES as f64 };
    let mut done = 0.0;
    for pair in points.windows(2) {
        let length = pair[0].distance(pair[1]);
        if !(length > 0.0) {
            continue;
        }
        let parts = (length / longest).ceil().max(1.0);
        for part in 0..parts as usize {
            let (s, t) = (part as f64 / parts, (part as f64 + 1.0) / parts);
            pieces.push((pair[0].lerp(pair[1], s), pair[0].lerp(pair[1], t), width(done + length * s), width(done + length * t)));
        }
        done += length;
    }
}

/// Fewer lines for the same outline: neighbours are joined while every point they leave out stays
/// within `tolerance` of the line, and its width (closer still) of the width there. What expands a stroke makes far
/// more lines than its shape needs.
fn joined(lines: &[(Point, Point, f64, f64)], tolerance: f64) -> Vec<(Point, Point, f64, f64)> {
    const AHEAD: usize = 48;
    let mut found = Vec::with_capacity(lines.len() / 2 + 1);
    let mut from = 0;
    while from < lines.len() {
        let (start, _, width, _) = lines[from];
        let mut to = from;
        'longer: while to + 1 < lines.len() && to + 1 - from < AHEAD && lines[to + 1].0 == lines[to].1 {
            let (_, end, _, width_end) = lines[to + 1];
            let along = end - start;
            let length = along.hypot2();
            if !(length > 0.0) {
                break;
            }
            for &(_, point, _, width_there) in &lines[from..=to] {
                let t = (point - start).dot(along) / length;
                let off = (point - start - along * t).hypot();
                if !(0.0..=1.0).contains(&t) || off > tolerance || (width + (width_end - width) * t - width_there).abs() > tolerance * 0.3 {
                    break 'longer;
                }
            }
            to += 1;
        }
        found.push((start, lines[to].1, width, lines[to].3));
        from = to + 1;
    }
    found
}

/// A finished outline with its widths, ready to soften a picture of it.
pub(crate) struct Field {
    segments: Vec<Segment>,
    /// The width all along, when it is the same.
    even: Option<f32>,
    /// Layer pixels: what the feather reaches.
    bounds: kurbo::Rect,
}

impl Field {
    /// `outline` is in layer pixels, each subpath taken as closed (a fill closes it); `placed` says
    /// where the repeaters moved it. The width goes by the item's own outline, like the width of a
    /// stroke: a copy made smaller does not get a narrower feather.
    pub fn new(outline: &BezPath, widths: &Widths, placed: Affine, tolerance: f64, pixel: f64) -> Self {
        let mut lines: Vec<(Point, Point)> = Vec::new();
        let (mut start, mut last) = (Point::ORIGIN, Point::ORIGIN);
        let longest = if widths.even.is_some() { f64::INFINITY } else { PIECE * pixel };
        let mut line = |from: Point, to: Point| {
            let parts = (from.distance(to) / longest).ceil().clamp(1.0, 4096.0);
            for part in 0..parts as usize {
                lines.push((from.lerp(to, part as f64 / parts), from.lerp(to, (part as f64 + 1.0) / parts)));
            }
        };
        kurbo::flatten(outline.iter(), tolerance, |element| match element {
            PathEl::MoveTo(p) => {
                line(last, start);
                (start, last) = (p, p);
            }
            PathEl::LineTo(p) => {
                line(last, p);
                last = p;
            }
            PathEl::ClosePath => {
                line(last, start);
                last = start;
            }
            _ => {}
        });
        line(last, start);
        let back = placed.inverse();
        let step = (lines.len().saturating_mul(widths.pieces.len()) / MOST_LOOKUPS + 1).max(1);
        let width_at = |point: Point| match widths.even {
            Some(width) => width,
            None => {
                let own = back * point;
                if own.x.is_finite() && own.y.is_finite() { widths.at(own, step) } else { 0.0 }
            }
        };
        let mut before: Option<(Point, f64)> = None;
        let mut pieces = Vec::with_capacity(lines.len());
        for (a, b) in lines {
            let width_a = before.filter(|(point, _)| *point == a).map_or_else(|| width_at(a), |(_, width)| width);
            let width_b = width_at(b);
            before = Some((b, width_b));
            pieces.push((a, b, width_a, width_b));
        }
        let mut segments = Vec::with_capacity(pieces.len());
        let mut bounds: Option<kurbo::Rect> = None;
        for (a, b, width_a, width_b) in joined(&pieces, tolerance) {
            if let Some(segment) = Segment::new(a, b, width_a, width_b) {
                let reach = width_a.max(width_b);
                let around = kurbo::Rect::from_points(a, b).inflate(reach, reach);
                bounds = Some(bounds.map_or(around, |bounds| bounds.union(around)));
                segments.push(segment);
            }
        }
        Self { segments, even: widths.even.map(|width| width as f32), bounds: bounds.unwrap_or_default() }
    }

    /// What the feather reaches, in whole output pixels `[x0, y0, x1, y1)` inside the picture.
    pub fn area(&self, sx: f64, sy: f64, width: u32, height: u32) -> [u32; 4] {
        if self.segments.is_empty() {
            return [0; 4];
        }
        let cut = |value: f64, most: u32| value.clamp(0.0, f64::from(most)) as u32;
        [
            cut((self.bounds.x0 * sx).floor(), width),
            cut((self.bounds.y0 * sy).floor(), height),
            cut((self.bounds.x1 * sx).ceil(), width),
            cut((self.bounds.y1 * sy).ceil(), height),
        ]
    }

    /// Adds the feather to `mask`, which holds the outline's own coverage (0..255), `width` per row.
    pub fn paint(&self, mask: &mut [u8], width: u32, area: [u32; 4], sx: f64, sy: f64) {
        let [x0, y0, x1, y1] = area;
        if x1 <= x0 || y1 <= y0 {
            return;
        }
        let bands = (y1 - y0).div_ceil(BAND) as usize;
        let threads = if (x1 - x0).saturating_mul(y1 - y0) < SHARED {
            1
        } else {
            std::thread::available_parallelism().map_or(1, |count| count.get() / 2).clamp(1, MOST_THREADS).min(bands)
        };
        self.paint_on(threads, mask, width, area, sx, sy);
    }

    /// [`Self::paint`] on so many threads, this one among them.
    pub(crate) fn paint_on(&self, threads: usize, mask: &mut [u8], width: u32, area: [u32; 4], sx: f64, sy: f64) {
        let [x0, y0, x1, y1] = area;
        let stride = width as usize;
        // Whole squares of a power of two: every part ends in squares of LEAF. Each band asks the
        // squares it belongs to from the largest down, so it goes by the same lines as the whole would.
        let side = (x1 - x0).max(y1 - y0).max(BAND).next_power_of_two();
        let rows = mask[y0 as usize * stride..y1 as usize * stride].chunks_mut(BAND as usize * stride);
        let waiting = Mutex::new(rows.zip((y0..y1).step_by(BAND as usize)));
        let work = || {
            let mut painter = Painter {
                field: self,
                mask: &mut [],
                top: 0,
                stride,
                step: ((1.0 / sx) as f32, (1.0 / sy) as f32),
                pixel: (1.0 / (sx * sy).sqrt()) as f32,
                lines: (0..self.segments.len() as u32).collect(),
                reach: Vec::new(),
            };
            loop {
                // Held only for the next band; a thread that panicked elsewhere is passed on by the scope.
                let next = waiting.lock().unwrap_or_else(PoisonError::into_inner).next();
                let Some((rows, top)) = next else { break };
                (painter.mask, painter.top) = (rows, top);
                painter.part([x0, top, x1, (top + BAND).min(y1)], x0, y0, side, 0);
            }
        };
        std::thread::scope(|scope| {
            for _ in 1..threads {
                // A thread the system refuses only leaves more bands to the others.
                let _ = std::thread::Builder::new().name("tb-feather".to_owned()).spawn_scoped(scope, work);
            }
            work();
        });
    }
}

struct Painter<'a> {
    field: &'a Field,
    /// The rows of the band being painted, from the row `top` of the picture.
    mask: &'a mut [u8],
    top: u32,
    stride: usize,
    /// Layer pixels per output pixel.
    step: (f32, f32),
    pixel: f32,
    /// The lines still in question, one list after the other: a part of the picture reads the list
    /// of the part it belongs to and puts its own behind it.
    lines: Vec<u32>,
    reach: Vec<f32>,
}

impl Painter<'_> {
    fn part(&mut self, area: [u32; 4], x: u32, y: u32, side: u32, from: usize) {
        if x >= area[2] || y >= area[3] || y + side <= area[1] || self.is_covered(area, x, y, side) {
            return;
        }
        let half = side as f32 / 2.0;
        let (cx, cy) = ((x as f32 + half) * self.step.0, (y as f32 + half) * self.step.1);
        let (hx, hy) = (half * self.step.0, half * self.step.1);
        let around = (hx * hx + hy * hy).sqrt() * 1.001 + 1e-3;
        // At most this far into its feather is every point of the part, by the line that does best
        // at its middle; a line that cannot do better anywhere in it is out.
        let end = self.lines.len();
        self.reach.clear();
        let mut most = 1.0f32;
        for &index in &self.lines[from..end] {
            let line = &self.field.segments[index as usize];
            let (far, width) = line.nearest(cx, cy);
            most = most.min((far + around) / width);
            let apart = line.distance(cx, cy);
            let least = ((apart - around) / line.widest).max(far / width * (1.0 - around / apart.max(1e-6)) * 0.999);
            self.reach.push(least);
        }
        for offset in 0..end - from {
            if self.reach[offset] <= most {
                self.lines.push(self.lines[from + offset]);
            }
        }
        if self.lines.len() > end {
            if side <= LEAF {
                self.pixels(area, x, y, end);
            } else {
                let next = side / 2;
                for (dx, dy) in [(0, 0), (next, 0), (0, next), (next, next)] {
                    self.part(area, x + dx, y + dy, next, end);
                }
            }
        }
        self.lines.truncate(end);
    }

    /// Nothing to add: the outline covers every pixel. Only asked of small parts, where it is cheap.
    fn is_covered(&self, area: [u32; 4], x: u32, y: u32, side: u32) -> bool {
        side <= LEAF * 4
            && (y..(y + side).min(area[3])).all(|row| {
                let start = (row - self.top) as usize * self.stride;
                self.mask[start + x as usize..start + (x + side).min(area[2]) as usize].iter().all(|&value| value == 255)
            })
    }

    fn pixels(&mut self, area: [u32; 4], x: u32, y: u32, from: usize) {
        let count = (x + LEAF).min(area[2]) - x;
        for row in y..(y + LEAF).min(area[3]) {
            let start = (row - self.top) as usize * self.stride + x as usize;
            let mask = &mut self.mask[start..start + count as usize];
            if mask.iter().all(|&value| value == 255) {
                continue;
            }
            let py = (row as f32 + 0.5) * self.step.1;
            let mut px = [0.0f32; LEAF as usize];
            for (column, px) in px.iter_mut().enumerate() {
                *px = ((x + column as u32) as f32 + 0.5) * self.step.0;
            }
            // Squared: the distance (one width) or the distance over the width.
            let mut best = [f32::INFINITY; LEAF as usize];
            let mut widths = [1.0f32; LEAF as usize];
            for &index in &self.lines[from..] {
                let line = &self.field.segments[index as usize];
                let dy = py - line.y;
                if self.field.even.is_some() {
                    for (best, px) in best.iter_mut().zip(&px) {
                        let dx = px - line.x;
                        let x = dx * line.along_x + dy * line.along_y;
                        let y = dy * line.along_x - dx * line.along_y;
                        let off = x - clamped(x, line.length);
                        let far = off * off + y * y;
                        *best = if far < *best { far } else { *best };
                    }
                } else {
                    for ((best, widest), px) in best.iter_mut().zip(&mut widths).zip(&px) {
                        let dx = px - line.x;
                        let (ratio, width) =
                            line.best_along(dx * line.along_x + dy * line.along_y, dy * line.along_x - dx * line.along_y);
                        let better = ratio < *best;
                        *widest = if better { width } else { *widest };
                        *best = if better { ratio } else { *best };
                    }
                }
            }
            for (value, (&squared, &width)) in mask.iter_mut().zip(best.iter().zip(&widths)) {
                if *value == 255 {
                    continue;
                }
                let (far, width) = match self.field.even {
                    Some(even) => (squared.sqrt(), even),
                    None => (squared.sqrt() * width, width),
                };
                // The part of the pixel the outline leaves open fades by its mean distance from the
                // edge, so a feather narrowed to nothing ends in the plain edge.
                let covered = f32::from(*value) / 255.0;
                let open = if *value == 0 { far.max(self.pixel / 2.0) } else { (1.0 - covered) * self.pixel / 2.0 };
                let soft = fade(open / width);
                *value = ((covered + (1.0 - covered) * soft) * 255.0 + 0.5) as u8;
            }
        }
    }
}
