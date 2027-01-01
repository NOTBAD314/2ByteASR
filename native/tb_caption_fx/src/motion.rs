//! Pure functions of local integer time, with no history or step integrator.
use crate::scene::{Cycle, Track, Unit};
use std::f32::consts::{PI, TAU};

#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Pose {
    pub opacity: f32,
    pub x: f32,
    pub y: f32,
    pub sx: f32,
    pub sy: f32,
    pub rotation: f32,
    pub blur: f32,
    pub halo: f32,
    pub ink: f32,
    pub reveal: f32,
    pub cut: f32,
    pub flash: f32,
    pub shine: f32,
    pub skew: f32,
    pub caret: f32,
    pub pixel: f32,
    pub clip_y: f32,
}

impl Default for Pose {
    fn default() -> Self {
        Self {
            opacity: 1.,
            x: 0.,
            y: 0.,
            sx: 1.,
            sy: 1.,
            rotation: 0.,
            blur: 0.,
            halo: 0.,
            ink: 0.,
            reveal: 1.,
            cut: 0.,
            flash: 0.,
            shine: -9.,
            skew: 0.,
            caret: 0.,
            pixel: 1.,
            clip_y: 1.,
        }
    }
}

fn bounce(t: f32) -> f32 {
    let (x, add) = if t < 1. / 2.75 {
        (t, 0.)
    } else if t < 2. / 2.75 {
        (t - 1.5 / 2.75, 0.75)
    } else if t < 2.5 / 2.75 {
        (t - 2.25 / 2.75, 0.9375)
    } else {
        (t - 2.625 / 2.75, 0.984375)
    };
    7.5625 * x * x + add
}

pub fn ease(name: &str, p: f32) -> Option<f32> {
    let p = p.clamp(0., 1.);
    if name == "none" {
        return Some(p);
    }
    if let Some(n) = name
        .strip_prefix("steps(")
        .and_then(|n| n.strip_suffix(')'))
    {
        let n = n.parse::<u32>().ok()?;
        if !(1..=32).contains(&n) {
            return None;
        }
        return Some((p * n as f32).floor() / n as f32);
    }
    if name == "spring" {
        return Some(1. - (-6. * p).exp() * (12. * p).cos());
    }
    if name == "impact" {
        return Some(1. + 3.075 * (p - 1.).powi(3) + 2.075 * (p - 1.).powi(2));
    }
    let (family, kind) = name.split_once('.')?;
    let curve = |t: f32| {
        Some(match family {
            "power1" => t * t,
            "power2" => t * t * t,
            "power3" => t.powi(4),
            "power4" => t.powi(5),
            "sine" => 1. - (t * PI * 0.5).cos(),
            "expo" => {
                if t == 0. {
                    0.
                } else {
                    2_f32.powf(10. * t - 10.)
                }
            }
            "circ" => 1. - (1. - t * t).sqrt(),
            "bounce" => 1. - bounce(1. - t),
            "back" => {
                let k = if kind == "out(1.7)" { 1.7 } else { 1.70158 };
                t * t * ((k + 1.) * t - k)
            }
            "elastic" => {
                if t == 0. || t == 1. {
                    t
                } else {
                    -2_f32.powf(10. * t - 10.) * ((10. * t - 10.75) * TAU / 3.).sin()
                }
            }
            _ => return None,
        })
    };
    match kind {
        "in" => curve(p),
        "out" | "out(1.7)" => Some(1. - curve(1. - p)?),
        "inOut" => {
            if p < 0.5 {
                Some(0.5 * curve(2. * p)?)
            } else {
                Some(1. - 0.5 * curve(2. - 2. * p)?)
            }
        }
        _ => None,
    }
}

fn loop_pose(p: &mut Pose, c: &Cycle, us: i64, index: usize) {
    if us <= c.start || us >= c.end {
        return;
    }
    let period = c.period as f64;
    let ramp = (4. * (us - c.start).min(c.end - us) as f64 / period).min(1.) as f32;
    let amount = c.amount * ramp;
    let fraction = ((us - c.start) as f64 / period).fract() as f32;
    let phase = fraction * TAU;
    let wave = (1. - phase.cos()) * 0.5;
    let mid = (c.a + c.b) * 0.5;
    match c.kind.as_str() {
        "loop_breathe" => {
            let scale = 1. + 0.065 * wave * amount;
            p.sx *= scale;
            p.sy *= scale;
        }
        "loop_float" => p.y -= 0.18 * wave * amount,
        "loop_sway" => p.x += 0.18 * phase.sin() * amount,
        "loop_swing" => p.rotation += 5. * phase.sin() * amount,
        "loop_wave" => p.y -= 0.14 * (phase - TAU * 0.85 * mid).sin() * amount,
        "loop_heartbeat" => {
            let gauss = |v: f32| (-(v * v)).exp();
            let beat = gauss((fraction - 0.08) / 0.045) + 0.65 * gauss((fraction - 0.27) / 0.045);
            p.sx *= 1. + 0.085 * beat * amount;
            p.sy *= 1. + 0.085 * beat * amount;
        }
        "loop_bounce" => {
            let ph = (fraction - 0.6 * mid).rem_euclid(1.);
            if ph < 0.32 {
                p.y -= 0.26 * (PI * ph / 0.32).sin().powi(2) * amount;
            }
        }
        "loop_shake" => {
            let t = (us as f64 / period * 1200.) as f32;
            let i = index as f32;
            p.x += 0.045
                * ((t * 0.0372 + i * 1.7).sin() + 0.6 * (t * 0.0911 + i * 0.9).sin())
                * amount;
            p.y +=
                0.04 * ((t * 0.0433 + i * 2.3).sin() + 0.6 * (t * 0.0797 + i * 0.4).sin()) * amount;
        }
        "loop_halo" => p.halo = p.halo.max((0.3 + 0.5 * wave) * amount),
        "loop_shine" if fraction < 0.55 => {
            p.shine = (-0.35 + 1.7 * fraction / 0.55 - c.a) / (c.b - c.a).max(0.001)
        }
        "loop_flicker" => {
            if (0.62..0.66).contains(&fraction) || (0.72..0.745).contains(&fraction) {
                p.opacity *= 1. - 0.55 * amount;
            } else {
                p.halo = p.halo.max(0.25 * amount);
            }
        }
        _ => (),
    }
}

pub(crate) fn unit_pose(unit: &Unit, us: i64, index: usize) -> Pose {
    let frames = &unit.frames;
    let hi = frames.partition_point(|f| f.0 < us);
    let a = frames[hi.saturating_sub(1)];
    let b = frames[hi.min(frames.len() - 1)];
    let v = if a.0 == b.0 || us == b.0 {
        b.1
    } else {
        let k = (us - a.0) as f64 / (b.0 - a.0) as f64;
        std::array::from_fn(|i| (a.1[i] as f64 * (1. - k) + b.1[i] as f64 * k) as f32)
    };
    let [
        opacity,
        x,
        y,
        sx,
        sy,
        rotation,
        blur,
        halo,
        ink,
        reveal,
        cut,
        flash,
        shine,
        skew,
        caret,
    ] = v;
    let mut pose = Pose {
        opacity,
        x,
        y,
        sx,
        sy,
        rotation,
        blur,
        halo,
        ink,
        reveal,
        cut,
        flash,
        shine,
        skew,
        caret,
        ..Default::default()
    };
    if let Some(c) = &unit.cycle {
        loop_pose(&mut pose, c, us, index);
    }
    pose
}

fn track_value(t: &Track, us: i64, i: usize, count: usize) -> Option<f32> {
    let mut start = t.begin;
    let mut end = t.end;
    if t.stagger > 0 && count > t.group {
        let last = (count - 1) / t.group;
        let group = i / t.group;
        // Center order is a stable sort by distance, ties go left first.
        let rank = match t.order.as_str() {
            "reverse" => last - group,
            "center" if 2 * group < last => last - 2 * group - 1,
            "center" => 2 * group - last,
            _ => group,
        };
        let k = rank as f64 / last as f64;
        let total = t.stagger.min((end - start) * 4 / 10);
        start += (total as f64 * k).round() as i64;
        end = start + (t.end - t.begin - total);
    }
    if us < start {
        return t.initial.then_some(t.v0);
    }
    let elapsed = us.min(end) - start;
    let progress = if t.cycle > 0 {
        elapsed as f64 / t.cycle as f64
    } else if start == end {
        1.
    } else {
        elapsed as f64 * (1. + t.repeat as f64) / (end - start) as f64
    };
    let cycle = (progress.floor() as u32).min(t.repeat);
    let mut u = ((progress - cycle as f64) as f32).clamp(0., 1.);
    if t.yoyo && cycle % 2 == 1 {
        u = 1. - u;
    }
    let f = if u == 0. || u == 1. {
        u
    } else {
        ease(&t.ease, u)?
    };
    Some(t.v0 + (t.v1 - t.v0) * f)
}

pub(crate) fn track_pose(tracks: &[Track], target: &str, us: i64, i: usize, count: usize) -> Pose {
    let mut p = Pose::default();
    let mut scale = 1.;
    for track in tracks.iter().filter(|t| t.target == target) {
        let Some(v) = track_value(track, us, i, count) else {
            continue;
        };
        match track.prop.as_str() {
            "x" => p.x = v,
            "y" => p.y = v,
            "opacity" => p.opacity = v,
            "scale" => scale = v,
            "sx" => p.sx = v,
            "sy" => p.sy = v,
            "rotation" => p.rotation = v,
            "blur" => p.blur = v,
            "reveal" => p.reveal = v,
            "shine" => p.shine = v,
            "halo" => p.halo = v,
            "ink" => p.ink = v,
            "skew" => p.skew = v,
            "pixel" => p.pixel = v,
            "clip_y" => p.clip_y = v,
            _ => unreachable!("validated track"),
        }
    }
    p.sx *= scale;
    p.sy *= scale;
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn deterministic_non_monotonic_seek_and_exact_keys() {
        let mut a = [0.; 15];
        a[3] = 1.;
        a[4] = 1.;
        let mut b = a;
        b[0] = 1.;
        b[1] = 0.8;
        let mut unit = Unit {
            start: 0,
            end: 1,
            frames: vec![(0, a), (800000, b)],
            cycle: None,
        };
        let middle = unit_pose(&unit, 400000, 0);
        assert_eq!(middle.opacity, 0.5);
        assert_eq!(middle.x, 0.4);
        assert_eq!(unit_pose(&unit, 800000, 0).opacity, 1.);
        assert_eq!(unit_pose(&unit, 400000, 0), middle);
        unit.cycle = Some(Cycle {
            kind: "loop_wave".into(),
            period: 500000,
            start: 0,
            end: 800000,
            amount: 1.,
            a: 0.,
            b: 0.5,
        });
        let second = unit_pose(&unit, 400000, 0);
        assert_ne!(second.y, middle.y);
        assert_eq!(unit_pose(&unit, 0, 0).y, 0.);
        assert_eq!(unit_pose(&unit, 400000, 0), second);
        assert!(ease("back.out", 0.7).unwrap() > 1.);
        assert_eq!(ease("steps(2)", 0.6), Some(0.5));
        assert!(ease("expression()", 0.5).is_none());
    }
}

#[test]
fn four_letters_stagger_from_center_with_left_tie_and_forty_percent_budget() {
    let t = Track {
        target: "words".into(),
        prop: "opacity".into(),
        begin: 0,
        end: 100000,
        v0: 0.,
        v1: 1.,
        ease: "none".into(),
        repeat: 0,
        yoyo: false,
        cycle: 0,
        initial: true,
        stagger: 120000,
        group: 1,
        order: "center".into(),
    };
    let v: Vec<_> = (0..4)
        .map(|i| track_value(&t, 40000, i, 4).unwrap())
        .collect();
    assert!(v[1] > v[2] && v[2] > v[0] && v[0] > v[3]);
    assert!((v[1] - 2. / 3.).abs() < 0.00001);
    assert_eq!(v[3], 0.);
}
