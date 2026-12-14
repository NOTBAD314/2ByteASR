//! Extra deformations keep the existing copy order and segment budgets.
use super::*;
use crate::frame::Trim;

fn transformed(copy: &Copy, matrix: Affine) -> Copy {
    let regions = copy.regions.iter().map(|region| region.iter().filter_map(|c| placed(c, matrix)).collect()).collect();
    Copy { regions, placed: matrix * copy.placed, opacity: copy.opacity }
}

impl Copies {
    pub(super) fn wave(&mut self, size: f64, wavelength: f64, phase: f64, direction: &str, waveform: &str) {
        let limit = self.parts(MAX_DETAIL);
        self.each_contour(|contour| {
            let longest = contour.segments.iter().map(|s| s.arclen(ARCLEN_ACCURACY)).fold(0.0, f64::max);
            let parts = ((longest / wavelength * 32.0).ceil() as usize).clamp(1, limit);
            let samples = resampled(contour, parts);
            let mut distance = 0.0;
            let shifts: Vec<Vec2> = samples.iter().map(|s| {
                let (along, normal) = match direction {
                    "path" => (distance, across(s.tangent)),
                    "vertical" => (s.point.y, Vec2::new(1.0, 0.0)),
                    _ => (s.point.x, Vec2::new(0.0, 1.0)),
                };
                distance += s.after;
                let t = (along / wavelength + phase).rem_euclid(1.0);
                let wave = match waveform {
                    "triangle" => 1.0 - 4.0 * ((t + 0.25).fract() - 0.5).abs(),
                    "square" => if t < 0.5 { 1.0 } else { -1.0 },
                    _ => (2.0 * PI * t).sin(),
                };
                normal * (wave * size)
            }).collect();
            moved(&samples, &shifts, contour.closed, false, 0.0)
        });
    }

    pub(super) fn roughen(&mut self, size: f64, detail: f64, seed: u64, phase: f64, smooth: bool) {
        let parts = self.parts(detail);
        let mut index = 0;
        for contour in self.list.iter_mut().flat_map(|copy| &mut copy.regions).flatten() {
            let samples = resampled(contour, parts);
            let shifts: Vec<Vec2> = samples.iter().map(|s| {
                let n = 0.55 * noise(seed, index / 4, phase) + 0.3 * noise(seed ^ 1, index / 2, phase)
                    + 0.15 * noise(seed ^ 2, index, phase);
                index += 1;
                across(s.tangent) * (size * n)
            }).collect();
            *contour = moved(&samples, &shifts, contour.closed, smooth, 1.0 / 3.0);
        }
    }

    pub(super) fn bend(&mut self, amount: f64, horizontal: f64, vertical: f64, center: Point) {
        if amount == 0.0 && horizontal == 0.0 && vertical == 0.0 {
            return;
        }
        let reach = self.contours().flat_map(|c| &c.segments).map(kurbo::Shape::bounding_box)
            .map(|b| (b.x0 - center.x).abs().max((b.x1 - center.x).abs())).fold(1.0, f64::max);
        let parts = self.parts(16.0);
        // Bow the horizontal centre line and taper towards one side. Transport all
        // contours together so holes and disjoint strokes remain in the same frame.
        let warp = |p: Point| {
            let v = p - center;
            let t = v.x / reach;
            let rise = reach * amount * (t * t - 1.0) / 2.0;
            center + Vec2::new(v.x + horizontal * v.y * t, v.y * (1.0 + vertical * t) + rise)
        };
        self.each_contour(|contour| {
            let mut segments = Vec::new();
            for segment in &contour.segments {
                let curve = segment.to_cubic();
                for i in 0..parts {
                    let c = curve.subsegment(i as f64 / parts as f64..(i + 1) as f64 / parts as f64);
                    segments.push(PathSeg::Cubic(CubicBez::new(warp(c.p0), warp(c.p1), warp(c.p2), warp(c.p3))));
                }
            }
            joined(&mut segments, contour.closed);
            Contour { segments, closed: contour.closed }
        });
    }

    pub(super) fn mirror(&mut self, angle: f64, center: Point, mode: &str, count: usize) {
        let before = self.list.len();
        if before == 0 {
            return;
        }
        let room = (MAX_COPIES / before).min(MAX_SEGMENTS / self.segments().max(1));
        let total = if mode == "radial" { count } else { 2 };
        for i in 1..total.min(room) {
            let turn = match mode {
                "radial" => Affine::rotate(2.0 * PI * i as f64 / total as f64 + angle),
                _ => {
                    let axis = angle + if mode == "vertical" { PI / 2.0 } else { 0.0 };
                    Affine::rotate(axis) * Affine::scale_non_uniform(-1.0, 1.0) * Affine::rotate(-axis)
                }
            };
            let matrix = Affine::translate(center.to_vec2()) * turn * Affine::translate(-center.to_vec2());
            for j in 0..before {
                self.list.push(transformed(&self.list[j], matrix));
                self.paint.push(i * before + self.paint[j]);
            }
        }
    }

    pub(super) fn scatter(&mut self, x: f64, y: f64, rotation: f64, scale: f64, seed: u64) {
        for (i, copy) in self.list.iter_mut().enumerate() {
            let rand = |channel| hashed(seed, i as u64, channel);
            let Some(bounds) = copy.regions.iter().flatten().flat_map(|c| &c.segments)
                .map(kurbo::Shape::bounding_box).reduce(|a, b| a.union(b)) else { continue };
            let center = bounds.center().to_vec2();
            let matrix = Affine::translate(center + Vec2::new(rand(0) * x, rand(1) * y))
                * Affine::rotate(rand(2) * rotation) * Affine::scale(1.0 + rand(3) * scale) * Affine::translate(-center);
            *copy = transformed(copy, matrix);
        }
    }

    pub(super) fn trim_paths(&mut self, trim: &Trim) {
        let groups = self.list.iter_mut().flat_map(|copy| &mut copy.regions).map(std::mem::take).collect();
        let trimmed = crate::trim::apply_groups(groups, trim);
        for (region, cut) in self.list.iter_mut().flat_map(|copy| &mut copy.regions).zip(trimmed) {
            *region = cut;
        }
    }
}
