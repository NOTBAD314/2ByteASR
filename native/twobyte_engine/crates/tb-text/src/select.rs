//! Range selectors: how much of an animator every cluster gets.
//!
//! The formulas follow the range selector of Skottie (Skia, `RangeSelector.cpp`, Copyright 2019
//! Google Inc., BSD-3-Clause) and ThorVG (`tvgLottieModel.cpp`, Copyright (c) 2023-2026 ThorVG
//! project, MIT), both written against Adobe After Effects. The code is our own. Where the two
//! disagree:
//!
//! - round and smooth use the closed forms (half a circle, a raised cosine), as ThorVG does;
//!   Skottie approximates them with cubic Beziers;
//! - a square range covers a unit by how much of the unit it overlaps, so a range narrower than
//!   one unit covers it partly and an empty range covers nothing, as ThorVG does;
//! - the random order shuffles the units, as Skottie does, with a generator of our own, so the
//!   order for a seed is fixed by this file.

use crate::frame::{Animator, Basis, Range, RangeShape, Wiggle};
use crate::layout::{Cluster, Layout};

/// The share of each cluster in one animator, 0 for untouched and 1 for the animator's values.
/// Wiggle and a negative amount may leave 0..1. A cluster that is no unit (a space, where only
/// words count) gets 0.
pub(crate) fn coverage(animator: &Animator, layout: &Layout) -> Vec<f64> {
    let range = &animator.range;
    let count = match range.basis {
        Basis::Chars => layout.chars,
        Basis::CharsNoSpace => layout.solid_chars,
        Basis::Words => layout.words,
        Basis::Lines => layout.text_lines,
    };
    let order = range.random.map(|seed| shuffled(count, seed));
    let curve = Curve::new(range);
    let unit_of = |cluster: &Cluster| match range.basis {
        Basis::Chars => Some(cluster.char_unit),
        Basis::CharsNoSpace => cluster.solid_unit,
        Basis::Words => cluster.word,
        Basis::Lines => layout.lines[cluster.line].unit,
    };
    let mut known: Option<(u32, f64)> = None;
    layout
        .clusters
        .iter()
        .map(|cluster| {
            let Some(unit) = unit_of(cluster) else { return 0.0 };
            if let Some((last, value)) = known {
                if last == unit {
                    return value;
                }
            }
            let place = order.as_ref().map_or(unit, |order| order[unit as usize]);
            let mut value = curve.at(f64::from(place), f64::from(count));
            if let Some(wiggle) = &animator.wiggle {
                value *= wiggled(wiggle, unit);
            }
            known = Some((unit, value));
            value
        })
        .collect()
}

struct Curve<'a> {
    range: &'a Range,
    ease: Option<Ease>,
}

impl<'a> Curve<'a> {
    fn new(range: &'a Range) -> Self {
        let eased = range.ease_high != 0.0 || range.ease_low != 0.0;
        Self { range, ease: eased.then(|| Ease::new(range.ease_low, range.ease_high)) }
    }

    /// The share of unit `unit` of `count`.
    fn at(&self, unit: f64, count: f64) -> f64 {
        let range = self.range;
        let scale = if range.percent { count / 100.0 } else { 1.0 };
        let (mut from, mut to) = ((range.start + range.offset) * scale, (range.end + range.offset) * scale);
        if from > to {
            std::mem::swap(&mut from, &mut to);
        }
        let center = unit + 0.5;
        let mut value = shape(range, center, from, to);
        if let Some(ease) = &self.ease {
            value = ease.y(value);
        }
        value * range.amount
    }
}

fn shape(range: &Range, center: f64, from: f64, to: f64) -> f64 {
    let unit = |value: f64| value.clamp(0.0, 1.0);
    if range.shape == RangeShape::Square {
        let soft = range.smoothness;
        if soft <= 0.0 {
            return f64::from(u8::from(from <= center && center < to));
        }
        return unit((center - from) / soft + 0.5) - unit((center - to) / soft + 0.5);
    }
    let span = to - from;
    if span <= 0.0 {
        // The ramps of an empty range are steps; the other shapes have no inside.
        return match range.shape {
            RangeShape::RampUp => f64::from(u8::from(center >= from)),
            RangeShape::RampDown => f64::from(u8::from(center < from)),
            _ => 0.0,
        };
    }
    let along = (center - from) / span;
    match range.shape {
        RangeShape::Square => unreachable!("handled above"),
        RangeShape::RampUp => unit(along),
        RangeShape::RampDown => unit(1.0 - along),
        RangeShape::Triangle => unit(2.0 * along.min(1.0 - along)),
        RangeShape::Round => {
            let side = 2.0 * along - 1.0;
            (1.0 - side * side).max(0.0).sqrt()
        }
        RangeShape::Smooth if (0.0..=1.0).contains(&along) => 0.5 * (1.0 - (std::f64::consts::TAU * along).cos()),
        RangeShape::Smooth => 0.0,
    }
}

/// The easing curve: a cubic Bezier from (0, 0) to (1, 1) whose handles lie along the x axis for a
/// positive ease and along the y axis for a negative one.
struct Ease {
    p1: (f64, f64),
    p2: (f64, f64),
}

impl Ease {
    fn new(low: f64, high: f64) -> Self {
        let handle = |ease: f64| if ease >= 0.0 { (ease, 0.0) } else { (0.0, -ease) };
        let (low, high) = (handle(low), handle(high));
        Self { p1: low, p2: (1.0 - high.0, 1.0 - high.1) }
    }

    fn y(&self, x: f64) -> f64 {
        if x <= 0.0 || x >= 1.0 {
            return x.clamp(0.0, 1.0);
        }
        let bezier = |a: f64, b: f64, t: f64| {
            let s = 1.0 - t;
            3.0 * s * s * t * a + 3.0 * s * t * t * b + t * t * t
        };
        // x never falls along the curve, because both handles stay inside 0..1.
        let (mut low, mut high) = (0.0, 1.0);
        for _ in 0..48 {
            let middle = 0.5 * (low + high);
            if bezier(self.p1.0, self.p2.0, middle) < x {
                low = middle;
            } else {
                high = middle;
            }
        }
        bezier(self.p1.1, self.p2.1, 0.5 * (low + high))
    }
}

/// SplitMix64 (Sebastiano Vigna, public domain).
struct Random(u64);

impl Random {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        mix(self.0)
    }

    /// 0 up to, not including, `limit`.
    fn below(&mut self, limit: u32) -> u32 {
        ((u128::from(self.next()) * u128::from(limit)) >> 64) as u32
    }
}

fn mix(mut bits: u64) -> u64 {
    bits = (bits ^ (bits >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    bits = (bits ^ (bits >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    bits ^ (bits >> 31)
}

/// The place in the range that each unit takes: a Fisher-Yates shuffle.
pub(crate) fn shuffled(count: u32, seed: u64) -> Vec<u32> {
    let mut order: Vec<u32> = (0..count).collect();
    let mut random = Random(seed);
    for index in (1..count).rev() {
        order.swap(index as usize, random.below(index + 1) as usize);
    }
    order
}

/// The factor a wiggle gives a unit at its time: smooth noise between `min` and `max`.
///
/// Time runs along one axis of the noise and the units along the other, the closer together the
/// higher the correlation: at 100 all units read the same place and move as one.
fn wiggled(wiggle: &Wiggle, unit: u32) -> f64 {
    let noise = noise(wiggle.seed, f64::from(unit) * (1.0 - wiggle.correlation), wiggle.time * wiggle.rate);
    (wiggle.min + (wiggle.max - wiggle.min) * noise) / 100.0
}

/// Value noise, 0..1: random values on a grid, joined smoothly.
fn noise(seed: u64, x: f64, y: f64) -> f64 {
    let value = |x: i64, y: i64| {
        let bits = mix(mix(seed ^ (x as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15)) ^ (y as u64).wrapping_mul(0xC2B2_AE3D_27D4_EB4F));
        (bits >> 11) as f64 / (1u64 << 53) as f64
    };
    let smooth = |t: f64| t * t * (3.0 - 2.0 * t);
    let (left, top) = (x.floor(), y.floor());
    let (across, down) = (smooth(x - left), smooth(y - top));
    let (left, top) = (left as i64, top as i64);
    let lerp = |a: f64, b: f64, t: f64| a + (b - a) * t;
    lerp(
        lerp(value(left, top), value(left + 1, top), across),
        lerp(value(left, top + 1), value(left + 1, top + 1), across),
        down,
    )
}
