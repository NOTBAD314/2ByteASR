//! Path operators: what After Effects' "Add" menu does to the paths of an item before it is
//! trimmed and painted. They run in order, each on what the one before left.
//!
//! Round Corners, Zig Zag, Pucker & Bloat, Twist and Wiggle Paths are ported from EffectCraft
//! (`crates/path/src/ops.rs`), and the Repeater's matrices, opacities and stacking from its
//! `crates/render/src/shapes.rs` (MIT OR Apache-2.0, Copyright (c) 2026 ArtCraft Team and the
//! EffectCraft contributors). Pucker & Bloat agrees with lottie-web (MIT, Copyright (c) 2015
//! Bodymovin), the Repeater with Skottie (BSD-3-Clause, Copyright (c) Google Inc.): copy `i` of
//! `n` is `i / n` of the way to the end opacity.
//!
//! What was changed from EffectCraft: an item's holes travel with the path they belong to
//! ([`Copy::regions`]), negative scales take fractional steps, and the limits are smaller and
//! counted over the whole item.

mod effects;

use std::f64::consts::PI;

use kurbo::{Affine, CubicBez, Join, Line, ParamCurve, ParamCurveArclen, ParamCurveDeriv, PathSeg, Point, Vec2};
use serde_json::{Map, Value};

use crate::Error;
use crate::boolean::{self, Mode, Region};
use crate::frame::{Rule, array, as_number, boolean, choice, invalid, non_negative, number, object};
use crate::shapes::Contour;
use crate::trim::ARCLEN_ACCURACY;

/// Most copies an item is drawn in, all its repeaters together.
pub const MAX_COPIES: usize = 1000;

/// Most segments an operator makes of an item: it subdivides less finely, or makes fewer copies,
/// rather than pass this. (An item drawn with more than this passes through unchanged.)
pub(crate) const MAX_SEGMENTS: usize = 100_000;

/// Most operators on one item.
const MAX_OPERATORS: usize = 64;

/// Most ridges or wiggle points between two vertices.
const MAX_DETAIL: f64 = 1000.0;

/// Copies that end up this far out (layer pixels) are not drawn.
const FAR: f64 = 1e9;

/// Names accepted as an operator's `"type"`.
pub const NAMES: [&str; 14] = [
    "repeater", "offset", "round", "zigzag", "pucker", "twist", "wiggle", "wave", "roughen", "bend", "mirror", "scatter", "trim_op", "merge",
];

#[derive(Clone, Debug)]
pub(crate) enum Operator {
    Repeater(Repeater),
    Offset { amount: f64, join: Join, miter: f64, copies: f64 },
    Round { radius: f64 },
    ZigZag { size: f64, ridges: f64, smooth: bool },
    /// -1 (spikes) to 1 (bulges).
    Pucker { amount: f64 },
    /// Degrees at the farthest point, about `center`.
    Twist { angle: f64, center: Point },
    Wiggle(Wiggle),
    Wave { size: f64, wavelength: f64, phase: f64, direction: &'static str, waveform: &'static str },
    Roughen { size: f64, detail: f64, seed: u64, phase: f64, smooth: bool },
    Bend { amount: f64, horizontal: f64, vertical: f64, center: Point },
    Mirror { angle: f64, center: Point, mode: &'static str, count: usize },
    Scatter { x: f64, y: f64, rotation: f64, scale: f64, seed: u64 },
    Trim(crate::frame::Trim),
    /// None collects the paths into one without a boolean operation.
    Merge { mode: Option<Mode> },
}

#[derive(Clone, Debug)]
pub(crate) struct Repeater {
    copies: f64,
    offset: f64,
    anchor: Point,
    position: Vec2,
    scale: Vec2,
    rotation: f64,
    start_opacity: f64,
    end_opacity: f64,
    /// Later copies are painted over earlier ones.
    above: bool,
}

#[derive(Clone, Debug)]
pub(crate) struct Wiggle {
    size: f64,
    detail: f64,
    /// Wiggles per second.
    speed: f64,
    /// 0..1: how much the points move together.
    correlation: f64,
    /// Degrees; 360 is one wiggle.
    phase: f64,
    seed: f64,
    smooth: bool,
    /// Seconds.
    time: f64,
}

/// The item once: what the repeaters multiply.
#[derive(Clone, Debug)]
pub(crate) struct Copy {
    /// Each is one path with the holes that belong to it; boolean operations take them one by one.
    pub regions: Vec<Vec<Contour>>,
    /// Where the repeaters put this copy (for a gradient, which goes along).
    pub placed: Affine,
    pub opacity: f64,
}

/// An item's copies in the order they were made, and the order they are painted in.
#[derive(Clone, Debug)]
pub(crate) struct Copies {
    pub list: Vec<Copy>,
    pub paint: Vec<usize>,
}

// ---------------------------------------------------------------------------- reading

fn fraction(map: &Map<String, Value>, key: &str, at: &str, default: f64) -> Result<f64, Error> {
    Ok(number(map, key, at, Some(default))?.clamp(0.0, 1.0))
}

fn pair(map: &Map<String, Value>, key: &str, at: &str, default: (f64, f64)) -> Result<(f64, f64), Error> {
    let Some(value) = map.get(key) else { return Ok(default) };
    let at = format!("{at}.{key}");
    let parts = array(value, &at)?;
    if parts.len() != 2 {
        return Err(invalid(&at, format!("expected 2 numbers [x, y], found {}", parts.len())));
    }
    Ok((as_number(&parts[0], &format!("{at}[0]"))?, as_number(&parts[1], &format!("{at}[1]"))?))
}

pub(crate) fn parse(value: &Value, at: &str) -> Result<Vec<Operator>, Error> {
    let list = array(value, at)?;
    if list.len() > MAX_OPERATORS {
        return Err(invalid(at, format!("{} operators (at most {MAX_OPERATORS})", list.len())));
    }
    list.iter().enumerate().map(|(index, value)| operator(value, &format!("{at}[{index}]"))).collect()
}

fn operator(value: &Value, at: &str) -> Result<Operator, Error> {
    let name = match value.get("type") {
        Some(Value::String(name)) => name.as_str(),
        _ => return Err(invalid(at, format!("expected an object with a \"type\" ({})", NAMES.join(", ")))),
    };
    let fields = |allowed: &[&str]| object(value, at, &[&["type"], allowed].concat());
    Ok(match name {
        "repeater" => {
            let map = fields(&["copies", "offset", "anchor", "position", "scale", "rotation", "start_opacity", "end_opacity", "above"])?;
            Operator::Repeater(Repeater {
                copies: non_negative(map, "copies", at, None)?,
                offset: number(map, "offset", at, Some(0.0))?,
                anchor: pair(map, "anchor", at, (0.0, 0.0))?.into(),
                position: pair(map, "position", at, (0.0, 0.0))?.into(),
                scale: pair(map, "scale", at, (1.0, 1.0))?.into(),
                rotation: number(map, "rotation", at, Some(0.0))?,
                start_opacity: fraction(map, "start_opacity", at, 1.0)?,
                end_opacity: fraction(map, "end_opacity", at, 1.0)?,
                above: boolean(map, "above", at, false)?,
            })
        }
        "offset" => {
            let map = fields(&["amount", "join", "miter", "copies"])?;
            let join = match choice(map, "join", at, &["miter", "round", "bevel"], "miter")? {
                "round" => Join::Round,
                "bevel" => Join::Bevel,
                _ => Join::Miter,
            };
            Operator::Offset {
                amount: number(map, "amount", at, None)?,
                join,
                miter: non_negative(map, "miter", at, Some(4.0))?,
                copies: non_negative(map, "copies", at, Some(1.0))?,
            }
        }
        "round" => Operator::Round { radius: non_negative(fields(&["radius"])?, "radius", at, None)? },
        "zigzag" => {
            let map = fields(&["size", "ridges", "smooth"])?;
            Operator::ZigZag {
                size: number(map, "size", at, None)?,
                ridges: non_negative(map, "ridges", at, None)?,
                smooth: boolean(map, "smooth", at, false)?,
            }
        }
        "pucker" => Operator::Pucker { amount: number(fields(&["amount"])?, "amount", at, None)?.clamp(-1.0, 1.0) },
        "twist" => {
            let map = fields(&["angle", "center"])?;
            Operator::Twist { angle: number(map, "angle", at, None)?, center: pair(map, "center", at, (0.0, 0.0))?.into() }
        }
        "wiggle" => {
            let map = fields(&["size", "detail", "speed", "correlation", "phase", "seed", "smooth", "time"])?;
            Operator::Wiggle(Wiggle {
                size: number(map, "size", at, None)?,
                detail: non_negative(map, "detail", at, None)?,
                speed: number(map, "speed", at, Some(0.0))?,
                correlation: fraction(map, "correlation", at, 0.5)?,
                phase: number(map, "phase", at, Some(0.0))?,
                seed: number(map, "seed", at, Some(0.0))?,
                smooth: boolean(map, "smooth", at, true)?,
                time: number(map, "time", at, Some(0.0))?,
            })
        }
        "wave" => {
            let map = fields(&["size", "wavelength", "phase", "direction", "waveform", "speed", "time"])?;
            Operator::Wave {
                size: non_negative(map, "size", at, None)?,
                wavelength: non_negative(map, "wavelength", at, None)?.max(0.1),
                phase: number(map, "phase", at, Some(0.0))? / 360.0
                    + number(map, "speed", at, Some(0.0))? * number(map, "time", at, Some(0.0))?,
                direction: choice(map, "direction", at, &["horizontal", "vertical", "path"], "horizontal")?,
                waveform: choice(map, "waveform", at, &["sine", "triangle", "square"], "sine")?,
            }
        }
        "roughen" => {
            let map = fields(&["size", "detail", "seed", "phase", "smooth"])?;
            Operator::Roughen {
                size: non_negative(map, "size", at, None)?,
                detail: non_negative(map, "detail", at, Some(12.0))?,
                seed: non_negative(map, "seed", at, Some(0.0))?.round() as u64,
                phase: number(map, "phase", at, Some(0.0))? / 360.0,
                smooth: boolean(map, "smooth", at, false)?,
            }
        }
        "bend" => {
            let map = fields(&["amount", "horizontal", "vertical", "center"])?;
            Operator::Bend {
                amount: number(map, "amount", at, None)?.clamp(-1.0, 1.0),
                horizontal: number(map, "horizontal", at, Some(0.0))?.clamp(-1.0, 1.0),
                vertical: number(map, "vertical", at, Some(0.0))?.clamp(-1.0, 1.0),
                center: pair(map, "center", at, (0.0, 0.0))?.into(),
            }
        }
        "mirror" => {
            let map = fields(&["angle", "center", "mode", "count"])?;
            Operator::Mirror {
                angle: number(map, "angle", at, Some(0.0))?.to_radians(),
                center: pair(map, "center", at, (0.0, 0.0))?.into(),
                mode: choice(map, "mode", at, &["horizontal", "vertical", "radial"], "horizontal")?,
                count: number(map, "count", at, Some(6.0))?.round().clamp(2.0, 100.0) as usize,
            }
        }
        "scatter" => {
            let map = fields(&["x", "y", "rotation", "scale", "seed"])?;
            Operator::Scatter {
                x: non_negative(map, "x", at, Some(0.0))?,
                y: non_negative(map, "y", at, Some(0.0))?,
                rotation: non_negative(map, "rotation", at, Some(0.0))?.to_radians(),
                scale: fraction(map, "scale", at, 0.0)?,
                seed: non_negative(map, "seed", at, Some(0.0))?.round() as u64,
            }
        }
        "trim_op" => {
            let map = fields(&["start", "end", "offset", "mode"])?;
            Operator::Trim(crate::frame::read_trim(map, at)?)
        }
        "merge" => {
            let mode = choice(fields(&["mode"])?, "mode", at, &["merge", "add", "subtract", "intersect", "exclude"], "add")?;
            Operator::Merge {
                mode: match mode {
                    "add" => Some(Mode::Add),
                    "subtract" => Some(Mode::Subtract),
                    "intersect" => Some(Mode::Intersect),
                    "exclude" => Some(Mode::Exclude),
                    _ => None,
                },
            }
        }
        other => return Err(invalid(&format!("{at}.type"), format!("{other:?} is not one of {}", NAMES.join(", ")))),
    })
}

// ---------------------------------------------------------------------------- applying

pub(crate) fn apply(regions: Vec<Vec<Contour>>, rule: Rule, operators: &[Operator]) -> Copies {
    let mut state = Copies { list: vec![Copy { regions, placed: Affine::IDENTITY, opacity: 1.0 }], paint: vec![0] };
    for operator in operators {
        match operator {
            Operator::Repeater(repeater) => state = repeated(&state, repeater),
            &Operator::Offset { amount, join, miter, copies } => state.offset(rule, amount, join, miter, copies),
            &Operator::Round { radius } if radius > 0.0 => state.each_contour(|contour| round(contour, radius)),
            &Operator::ZigZag { size, ridges, smooth } if size != 0.0 => {
                let parts = state.parts(ridges + 1.0);
                state.each_contour(|contour| zigzag(contour, size, parts, smooth));
            }
            &Operator::Pucker { amount } if amount != 0.0 => state.each_region(|region| pucker(region, amount)),
            &Operator::Twist { angle, center } => state.twist(angle, center),
            Operator::Wiggle(wiggle) if wiggle.size != 0.0 => state.wiggle(wiggle),
            &Operator::Wave { size, wavelength, phase, direction, waveform } if size > 0.0 => {
                state.wave(size, wavelength, phase, direction, waveform);
            }
            &Operator::Roughen { size, detail, seed, phase, smooth } if size > 0.0 => state.roughen(size, detail, seed, phase, smooth),
            &Operator::Bend { amount, horizontal, vertical, center } => state.bend(amount, horizontal, vertical, center),
            &Operator::Mirror { angle, center, mode, count } => state.mirror(angle, center, mode, count),
            &Operator::Scatter { x, y, rotation, scale, seed } => state.scatter(x, y, rotation, scale, seed),
            Operator::Trim(trim) => state.trim_paths(trim),
            Operator::Merge { mode } => state.merge(rule, *mode),
            _ => {}
        }
    }
    state
}

impl Copies {
    fn contours(&self) -> impl Iterator<Item = &Contour> {
        self.list.iter().flat_map(|copy| &copy.regions).flatten()
    }

    fn segments(&self) -> usize {
        self.contours().map(|contour| contour.segments.len()).sum()
    }

    /// `wanted` pieces per segment, or as many as [`MAX_SEGMENTS`] allows.
    fn parts(&self, wanted: f64) -> usize {
        (wanted.round().clamp(1.0, MAX_DETAIL + 1.0) as usize).min(MAX_SEGMENTS / self.segments().max(1)).max(1)
    }

    fn each_region(&mut self, change: impl Fn(&mut Vec<Contour>)) {
        self.list.iter_mut().flat_map(|copy| &mut copy.regions).for_each(change);
    }

    fn each_contour(&mut self, change: impl Fn(&Contour) -> Contour) {
        self.each_region(|region| {
            for contour in region.iter_mut() {
                *contour = change(contour);
            }
            region.retain(|contour| !contour.segments.is_empty());
        });
    }

    /// Copy `i` of the outline is `i` times the amount out; with several, one inside the other.
    fn offset(&mut self, rule: Rule, amount: f64, join: Join, miter: f64, copies: f64) {
        let copies = copies.round().min(MAX_COPIES as f64) as usize;
        let room = MAX_SEGMENTS / self.list.iter().map(|copy| copy.regions.len()).sum::<usize>().max(1);
        self.each_region(|region| {
            let mut out: Vec<Contour> = Vec::new();
            let mut made = 0;
            for index in 1..=copies {
                let copy = boolean::offset(region, rule, amount * index as f64, join, miter);
                // What it took counts too: many lines grown into one outline are no less work.
                made += region.iter().chain(&copy).map(|contour| contour.segments.len()).sum::<usize>();
                let far = amount.abs() * index as f64 > boolean::MAX_OFFSET;
                if copy.is_empty() || (index > 1 && (made > room || far)) {
                    break;
                }
                out.extend(copy);
            }
            *region = out;
        });
    }

    fn twist(&mut self, degrees: f64, center: Point) {
        let reach = self
            .contours()
            .flat_map(|contour| &contour.segments)
            .flat_map(|segment| [segment.start(), segment.end()])
            .fold(0.0_f64, |most, p| most.max(p.distance(center)));
        let angle = degrees.to_radians();
        if angle == 0.0 || reach <= 1e-9 {
            return;
        }
        // The pieces a segment needs to stay smooth; held to one number only past the limit.
        let wanted = |length: f64| ((angle.abs() * length / reach) / 0.15 + length / 50.0).ceil().clamp(1.0, 64.0) as usize;
        let asked: usize =
            self.contours().flat_map(|contour| &contour.segments).map(|segment| wanted(segment.arclen(ARCLEN_ACCURACY))).sum();
        let most = if asked <= MAX_SEGMENTS { 64 } else { self.parts(64.0) };
        let per_pixel = angle / reach;
        let turned = |v: Vec2, angle: f64| {
            let (sin, cos) = angle.sin_cos();
            Vec2::new(v.x * cos - v.y * sin, v.x * sin + v.y * cos)
        };
        let warp = |p: Point| {
            let v = p - center;
            center + turned(v, per_pixel * v.hypot())
        };
        // The warp's derivative at `p`, applied to a handle.
        let carried = |p: Point, handle: Vec2| {
            let v = p - center;
            let distance = v.hypot();
            let mut moved = handle;
            if distance > 1e-12 {
                moved += across(v) * (per_pixel * v.dot(handle) / distance);
            }
            turned(moved, per_pixel * distance)
        };
        self.each_contour(|contour| {
            let mut segments = Vec::new();
            for segment in &contour.segments {
                let curve = segment.to_cubic();
                let parts = wanted(segment.arclen(ARCLEN_ACCURACY)).min(most);
                for part in 0..parts {
                    let c = curve.subsegment(part as f64 / parts as f64..(part + 1) as f64 / parts as f64);
                    let (p0, p3) = (warp(c.p0), warp(c.p3));
                    let (out, back) = (p0 + carried(c.p0, c.p1 - c.p0), p3 + carried(c.p3, c.p2 - c.p3));
                    segments.push(PathSeg::Cubic(CubicBez::new(p0, out, back, p3)));
                }
            }
            joined(&mut segments, contour.closed);
            Contour { segments, closed: contour.closed }
        });
    }

    fn wiggle(&mut self, wiggle: &Wiggle) {
        let parts = self.parts(wiggle.detail + 1.0);
        let seed = wiggle.seed.round() as i64 as u64;
        let time = wiggle.time * wiggle.speed + wiggle.phase / 360.0;
        let together = Vec2::new(noise(seed, u64::MAX, time), noise(seed, u64::MAX - 1, time));
        let mut index: u64 = 0;
        for contour in self.list.iter_mut().flat_map(|copy| &mut copy.regions).flatten() {
            let samples = resampled(contour, parts);
            let moves: Vec<Vec2> = samples
                .iter()
                .map(|_| {
                    let own = Vec2::new(
                        noise(seed, index * 2, time + index as f64 * 0.37),
                        noise(seed, index * 2 + 1, time + index as f64 * 0.61),
                    );
                    index += 1;
                    (together * wiggle.correlation + own * (1.0 - wiggle.correlation)) * wiggle.size
                })
                .collect();
            *contour = moved(&samples, &moves, contour.closed, wiggle.smooth, 1.0 / 3.0);
        }
    }

    /// All paths of all copies become one, with one opacity: the repeaters above no longer show
    /// in the paint.
    fn merge(&mut self, rule: Rule, mode: Option<Mode>) {
        let regions: Vec<Vec<Contour>> = self.list.drain(..).flat_map(|copy| copy.regions).collect();
        let merged = match mode {
            None => regions.into_iter().flatten().collect(),
            Some(mode) => {
                let inputs: Vec<Region> = regions.iter().map(|contours| Region { contours, rule }).collect();
                boolean::combine(&inputs, mode).unwrap_or_else(|| regions.concat())
            }
        };
        self.list.push(Copy { regions: vec![merged], placed: Affine::IDENTITY, opacity: 1.0 });
        self.paint = vec![0];
    }
}

// ---------------------------------------------------------------------------- repeater

/// `scale` to the power `steps`; a mirrored scale mirrors every other whole step.
fn scaled(scale: f64, steps: f64) -> f64 {
    let size = scale.abs().powf(steps);
    if scale < 0.0 && (steps.round() as i64) % 2 != 0 { -size } else { size }
}

impl Repeater {
    fn matrix(&self, steps: f64) -> Affine {
        Affine::translate(self.position * steps)
            * Affine::translate(self.anchor.to_vec2())
            * Affine::rotate((self.rotation * steps).to_radians())
            * Affine::scale_non_uniform(scaled(self.scale.x, steps), scaled(self.scale.y, steps))
            * Affine::translate(-self.anchor.to_vec2())
    }
}

fn repeated(state: &Copies, repeater: &Repeater) -> Copies {
    let before = state.list.len().max(1);
    let wanted = repeater.copies.ceil().min(MAX_COPIES as f64) as usize;
    let room = (MAX_COPIES / before).min(MAX_SEGMENTS / state.segments().max(1)).max(1);
    let copies = wanted.min(room);
    let last_part = if copies as f64 == repeater.copies.ceil() && repeater.copies.fract() > 0.0 { repeater.copies.fract() } else { 1.0 };
    let mut list = Vec::with_capacity(copies * before);
    for index in 0..copies {
        let matrix = repeater.matrix(index as f64 + repeater.offset);
        let along = index as f64 / repeater.copies;
        let mut opacity = repeater.start_opacity + (repeater.end_opacity - repeater.start_opacity) * along;
        if index + 1 == copies {
            opacity *= last_part;
        }
        for copy in &state.list {
            let regions = copy.regions.iter().map(|region| region.iter().filter_map(|contour| placed(contour, matrix)).collect()).collect();
            list.push(Copy { regions, placed: matrix * copy.placed, opacity: copy.opacity * opacity });
        }
    }
    let mut paint = Vec::with_capacity(list.len());
    for step in 0..copies {
        let index = if repeater.above { step } else { copies - 1 - step };
        paint.extend(state.paint.iter().map(|inner| index * before + inner));
    }
    Copies { list, paint }
}

/// A contour under a matrix; None when nothing is left of it, or it is out of any picture.
fn placed(contour: &Contour, matrix: Affine) -> Option<Contour> {
    let mut segments: Vec<PathSeg> = contour.segments.iter().map(|segment| matrix * *segment).collect();
    let near = |p: Point| p.x.abs() <= FAR && p.y.abs() <= FAR;
    let fine = segments.iter().all(|segment| {
        let c = segment.to_cubic();
        near(c.p0) && near(c.p1) && near(c.p2) && near(c.p3)
    });
    segments.retain(|segment| !is_point(segment));
    (fine && !segments.is_empty()).then_some(Contour { segments, closed: contour.closed })
}

fn is_point(segment: &PathSeg) -> bool {
    let c = segment.to_cubic();
    c.p0 == c.p3 && c.p0 == c.p1 && c.p0 == c.p2
}

// ---------------------------------------------------------------------------- pucker & bloat

/// Vertices toward the middle of the path's vertices by `amount` of the way, handles away from
/// it by as much.
fn pucker(region: &mut [Contour], amount: f64) {
    let mut sum = Vec2::ZERO;
    let mut count = 0.0;
    for contour in region.iter() {
        let end = if contour.closed { None } else { contour.segments.last().map(PathSeg::end) };
        for p in contour.segments.iter().map(PathSeg::start).chain(end) {
            sum += p.to_vec2();
            count += 1.0;
        }
    }
    if count == 0.0 {
        return;
    }
    let middle = (sum / count).to_point();
    let vertex = |p: Point| p + (middle - p) * amount;
    let handle = |p: Point| p + (p - middle) * amount;
    for segment in region.iter_mut().flat_map(|contour| &mut contour.segments) {
        // A straight side's handles sit on its ends: they part from them, so it bends.
        let c = match *segment {
            PathSeg::Line(line) => CubicBez::new(line.p0, line.p0, line.p1, line.p1),
            curve => curve.to_cubic(),
        };
        *segment = PathSeg::Cubic(CubicBez::new(vertex(c.p0), handle(c.p1), handle(c.p2), vertex(c.p3)));
    }
}

// ---------------------------------------------------------------------------- round corners

/// Every corner becomes an arc that starts and ends `radius` along its two sides, at most half
/// the shorter one; smooth vertices and the ends of open paths stay. (lottie-web stops at half of
/// each side by itself, which makes a large radius lopsided on a rectangle instead of a pill.)
fn round(contour: &Contour, radius: f64) -> Contour {
    let segments = &contour.segments;
    let count = segments.len();
    let lengths: Vec<f64> = segments.iter().map(|segment| segment.arclen(ARCLEN_ACCURACY)).collect();
    // What is cut off on both sides of vertex i (the start of segment i), and how far it turns.
    let (mut cut, mut turn) = (vec![0.0; count], vec![0.0; count]);
    for index in usize::from(!contour.closed)..count {
        let before = (index + count - 1) % count;
        let (arriving, leaving) = (end_tangent(&segments[before]), start_tangent(&segments[index]));
        let angle = arriving.cross(leaving).atan2(arriving.dot(leaving)).abs();
        if (1e-3..=PI - 1e-3).contains(&angle) {
            cut[index] = radius.min(lengths[before] / 2.0).min(lengths[index] / 2.0);
            turn[index] = angle;
        }
    }
    // Each side between its cuts, with the directions it had there.
    let sides: Vec<(PathSeg, Vec2, Vec2)> = (0..count)
        .map(|index| {
            let from = cut[index];
            let to = if contour.closed || index + 1 < count { cut[(index + 1) % count] } else { 0.0 };
            let side = &segments[index];
            if from <= 0.0 && to <= 0.0 {
                return (*side, start_tangent(side), end_tangent(side));
            }
            let t0 = if from > 0.0 { side.inv_arclen(from, ARCLEN_ACCURACY) } else { 0.0 };
            let t1 = if to > 0.0 { side.inv_arclen((lengths[index] - to).max(0.0), ARCLEN_ACCURACY) } else { 1.0 }.max(t0);
            (side.subsegment(t0..t1), tangent_at(side, t0), tangent_at(side, t1))
        })
        .collect();
    let arc = |index: usize| {
        let (before, after) = (&sides[(index + count - 1) % count], &sides[index]);
        let (p, q, corner) = (before.0.end(), after.0.start(), segments[index].start());
        let handle = 4.0 / 3.0 * (turn[index] / 4.0).tan() / (turn[index] / 2.0).tan();
        PathSeg::Cubic(CubicBez::new(p, p + before.2 * (p.distance(corner) * handle), q - after.1 * (q.distance(corner) * handle), q))
    };
    let mut out = Vec::with_capacity(count * 2);
    for index in 0..count {
        if index > 0 && cut[index] > 0.0 {
            out.push(arc(index));
        }
        if sides[index].0.arclen(1e-9) > 1e-9 {
            out.push(sides[index].0);
        }
    }
    if cut[0] > 0.0 {
        out.push(arc(0));
    }
    joined(&mut out, contour.closed);
    Contour { segments: out, closed: contour.closed }
}

/// Makes each segment end exactly where the next one starts.
fn joined(segments: &mut [PathSeg], closed: bool) {
    let count = segments.len();
    for index in 0..count {
        if index + 1 == count && !closed {
            break;
        }
        let next = segments[(index + 1) % count].start();
        match &mut segments[index] {
            PathSeg::Line(line) => line.p1 = next,
            PathSeg::Quad(quad) => quad.p2 = next,
            PathSeg::Cubic(cubic) => cubic.p3 = next,
        }
    }
}

// ---------------------------------------------------------------------------- zig zag, wiggle

/// A point a contour is pushed at.
struct Sample {
    point: Point,
    tangent: Vec2,
    /// Lengths of the pieces before and after it.
    before: f64,
    after: f64,
}

/// Every segment in `parts` pieces of equal length. A vertex gets the direction between the two
/// it joins, so a corner is pushed along its bisector.
fn resampled(contour: &Contour, parts: usize) -> Vec<Sample> {
    let segments = &contour.segments;
    let count = segments.len();
    let lengths: Vec<f64> = segments.iter().map(|segment| segment.arclen(ARCLEN_ACCURACY)).collect();
    let mut out = Vec::with_capacity(count * parts + 1);
    for (index, segment) in segments.iter().enumerate() {
        let piece = lengths[index] / parts as f64;
        let leaving = start_tangent(segment);
        let previous = (contour.closed || index > 0).then(|| (index + count - 1) % count);
        out.push(Sample {
            point: segment.start(),
            tangent: previous.and_then(|previous| unit(end_tangent(&segments[previous]) + leaving)).unwrap_or(leaving),
            before: previous.map_or(0.0, |previous| lengths[previous] / parts as f64),
            after: piece,
        });
        for part in 1..parts {
            let t = segment.inv_arclen(piece * part as f64, ARCLEN_ACCURACY);
            out.push(Sample { point: segment.eval(t), tangent: tangent_at(segment, t), before: piece, after: piece });
        }
    }
    if !contour.closed {
        if let Some(last) = segments.last() {
            out.push(Sample { point: last.end(), tangent: end_tangent(last), before: lengths[count - 1] / parts as f64, after: 0.0 });
        }
    }
    out
}

/// The samples, moved, joined by lines or (smooth) by curves with handles of `handle` times the
/// piece they point into.
fn moved(samples: &[Sample], moves: &[Vec2], closed: bool, smooth: bool, handle: f64) -> Contour {
    let count = samples.len();
    let at = |index: usize| samples[index].point + moves[index];
    let segments = (0..if closed { count } else { count.saturating_sub(1) })
        .map(|index| {
            let next = (index + 1) % count;
            if !smooth {
                return PathSeg::Line(Line::new(at(index), at(next)));
            }
            let (a, b) = (&samples[index], &samples[next]);
            let (out, back) = (at(index) + a.tangent * (a.after * handle), at(next) - b.tangent * (b.before * handle));
            PathSeg::Cubic(CubicBez::new(at(index), out, back, at(next)))
        })
        .filter(|segment| !is_point(segment))
        .collect();
    Contour { segments, closed }
}

/// Points pushed `size` to one side and the other in turn.
fn zigzag(contour: &Contour, size: f64, parts: usize, smooth: bool) -> Contour {
    let samples = resampled(contour, parts);
    let moves: Vec<Vec2> =
        samples.iter().enumerate().map(|(index, sample)| across(sample.tangent) * if index % 2 == 0 { size } else { -size }).collect();
    moved(&samples, &moves, contour.closed, smooth, 0.36)
}

fn splitmix(x: u64) -> u64 {
    let x = x.wrapping_add(0x9e37_79b9_7f4a_7c15);
    let x = (x ^ (x >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    let x = (x ^ (x >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    x ^ (x >> 31)
}

/// -1 to 1, always the same for the same three numbers.
fn hashed(seed: u64, index: u64, step: i64) -> f64 {
    let bits = splitmix(splitmix(splitmix(seed) ^ index) ^ step as u64);
    (bits >> 11) as f64 / (1u64 << 53) as f64 * 2.0 - 1.0
}

/// Smooth noise, -1 to 1: a Catmull-Rom curve through one hashed value per whole `time`.
fn noise(seed: u64, index: u64, time: f64) -> f64 {
    let step = time.floor();
    let f = time - step;
    let at = |k: i64| hashed(seed, index, (step as i64).wrapping_add(k));
    let (a, b, c, d) = (at(-1), at(0), at(1), at(2));
    let value = 0.5 * (2.0 * b + (c - a) * f + (2.0 * a - 5.0 * b + 4.0 * c - d) * f * f + (3.0 * b - a - 3.0 * c + d) * f * f * f);
    value.clamp(-1.0, 1.0)
}

// ---------------------------------------------------------------------------- directions

fn unit(v: Vec2) -> Option<Vec2> {
    let length = v.hypot();
    (length > 1e-9).then(|| v / length)
}

fn across(v: Vec2) -> Vec2 {
    Vec2::new(-v.y, v.x)
}

/// Direction of a segment at its start, also where the handle sits on the vertex.
fn start_tangent(segment: &PathSeg) -> Vec2 {
    let c = segment.to_cubic();
    unit(c.p1 - c.p0).or_else(|| unit(c.p2 - c.p0)).or_else(|| unit(c.p3 - c.p0)).unwrap_or(Vec2::new(1.0, 0.0))
}

fn end_tangent(segment: &PathSeg) -> Vec2 {
    let c = segment.to_cubic();
    unit(c.p3 - c.p2).or_else(|| unit(c.p3 - c.p1)).or_else(|| unit(c.p3 - c.p0)).unwrap_or(Vec2::new(1.0, 0.0))
}

fn tangent_at(segment: &PathSeg, t: f64) -> Vec2 {
    if t <= 1e-9 {
        start_tangent(segment)
    } else if t >= 1.0 - 1e-9 {
        end_tangent(segment)
    } else {
        unit(segment.to_cubic().deriv().eval(t).to_vec2()).unwrap_or_else(|| start_tangent(segment))
    }
}
