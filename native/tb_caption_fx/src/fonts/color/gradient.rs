//! COLRv1 brushes that tiny-skia cannot express directly. Rasterize the
//! clipped tile at atlas admission, never the frame or an entire atlas.
use super::*;

fn phase(angle: f32, start: f32, end: f32) -> f32 {
    if start == end {
        if angle < start { 0. } else { 1. }
    } else {
        (angle - start) / (end - start)
    }
}

/// Find the last circle of the two-centre cone through the sample. Only
/// nonnegative radii paint. A cylinder (equal radii) is a valid moving fill.
fn cone(p: sk::Point, a: sk::Point, r: f32, b: sk::Point, s: f32) -> Option<f32> {
    let d = b - a;
    let q = p - a;
    let dr = s - r;
    let aa = d.dot(d) - dr * dr;
    let bb = q.dot(d) + r * dr;
    let cc = q.dot(q) - r * r;
    let valid = |t: &f32| t.is_finite() && r + dr * t >= 0.;
    if aa.abs() <= f32::EPSILON {
        return Some(cc / (2. * bb)).filter(valid);
    }
    let det = bb * bb - aa * cc;
    if det < 0. {
        return None;
    }
    let delta = det.sqrt();
    [(bb + delta) / aa, (bb - delta) / aa]
        .into_iter()
        .filter(valid)
        .max_by(f32::total_cmp)
}

fn sample(colors: &[(f32, [f32; 4])], extend: Extend, t: f32) -> [u8; 4] {
    let t = match extend {
        Extend::Repeat => t.rem_euclid(1.),
        Extend::Reflect => 1. - (t.rem_euclid(2.) - 1.).abs(),
        _ => t.clamp(0., 1.),
    };
    let i = colors.partition_point(|(offset, _)| *offset <= t);
    let (a, from) = colors[i.saturating_sub(1)];
    let (b, to) = colors[i.min(colors.len() - 1)];
    let k = if b > a { (t - a) / (b - a) } else { 0. };
    std::array::from_fn(|c| ((from[c] + k * (to[c] - from[c])) * 255.).round() as u8)
}

impl Painter<'_> {
    pub(super) fn gradient(&mut self, brush: Brush<'_>, transform: Transform) -> Option<()> {
        let (stops, extend) = match brush {
            Brush::SweepGradient {
                color_stops,
                extend,
                ..
            }
            | Brush::RadialGradient {
                color_stops,
                extend,
                ..
            } => (color_stops, extend),
            _ => return None,
        };
        if stops.is_empty() || stops.len() > 256 || extend == Extend::Unknown {
            return None;
        }
        let inv = transform.invert()?;
        let colors: Vec<_> = stops
            .iter()
            .map(|s| {
                let c = self.color(s.palette_index, s.alpha)?.premultiply();
                Some((s.offset, [c.red(), c.green(), c.blue(), c.alpha()]))
            })
            .collect::<Option<Vec<_>>>()?;
        let w = self.canvas.width();
        let mut tile = image(w, self.canvas.height()).ok()?;
        let mask = self.clips.last();
        for (i, px) in tile
            .data_mut()
            .as_chunks_mut::<4>()
            .0
            .iter_mut()
            .enumerate()
        {
            if mask.is_some_and(|m| m.data()[i] == 0) {
                continue;
            }
            let mut p =
                sk::Point::from_xy((i as u32 % w) as f32 + 0.5, (i as u32 / w) as f32 + 0.5);
            inv.map_point(&mut p);
            let t = match brush {
                Brush::SweepGradient {
                    c0,
                    start_angle,
                    end_angle,
                    ..
                } => {
                    let v = p - point(c0);
                    let angle = v.y.atan2(v.x).to_degrees().rem_euclid(360.);
                    phase(angle, start_angle, end_angle)
                }
                Brush::RadialGradient { c0, r0, c1, r1, .. } => {
                    let Some(t) = cone(p, point(c0), r0, point(c1), r1) else {
                        continue;
                    };
                    t
                }
                _ => return None,
            };
            *px = sample(&colors, extend, t);
        }
        self.canvas.draw_pixmap(
            0,
            0,
            tile.as_ref(),
            &Default::default(),
            Transform::identity(),
            mask,
        );
        Some(())
    }
}

#[test]
fn sweep_extend_and_moving_circles() {
    let red_blue = [(0., [1., 0., 0., 1.]), (1., [0., 0., 1., 1.])];
    assert_eq!(
        sample(&red_blue, Extend::Pad, phase(90., 0., 360.)),
        [191, 0, 64, 255]
    );
    assert_eq!(sample(&red_blue, Extend::Reflect, 1.25), [64, 0, 191, 255]);
    assert_eq!(sample(&red_blue, Extend::Repeat, -0.75), [191, 0, 64, 255]);
    let a = sk::Point::from_xy(0., 0.);
    let b = sk::Point::from_xy(10., 0.);
    assert_eq!(cone(sk::Point::from_xy(3., 0.), a, 2., b, 2.), Some(0.5));
    assert_eq!(cone(sk::Point::from_xy(3., 4.), a, 2., b, 2.), None);
    assert_eq!(cone(sk::Point::from_xy(3., 4.), a, -5., a, 15.), Some(0.5));
}
