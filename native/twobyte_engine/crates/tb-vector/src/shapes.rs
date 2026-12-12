//! Path sources to contours, in layer pixels.
//!
//! Every source becomes one contour. Parametric shapes keep the start point and direction of
//! Lottie / After Effects, because trim paths measure from there: on screen (y down) they all run
//! clockwise; a rectangle starts at its top-right corner and goes down the right edge first, an
//! ellipse starts at its top point, a star or polygon at its first outer point, which points up
//! before rotation.

use std::f64::consts::PI;

use kurbo::{BezPath, CubicBez, Line, ParamCurve, PathSeg, Point};

use crate::frame::{Shape, Source, Star};

/// Handle length of a cubic quarter circle, as a fraction of the radius.
pub(crate) const KAPPA: f64 = 0.551_915_024_493_510_570_743_562_7;

/// One vertex: the point, and the handles of the segments arriving at and leaving it, as
/// absolute positions (the pen tool's `[x, y, in_x, in_y, out_x, out_y]`).
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Vertex {
    pub point: Point,
    pub incoming: Point,
    pub outgoing: Point,
}

impl Vertex {
    fn corner(point: Point) -> Self {
        Self { point, incoming: point, outgoing: point }
    }

    fn new(point: (f64, f64), incoming: (f64, f64), outgoing: (f64, f64)) -> Self {
        Self { point: point.into(), incoming: incoming.into(), outgoing: outgoing.into() }
    }
}

/// A source as vertices, before it is turned into segments.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Outline {
    pub vertices: Vec<Vertex>,
    pub closed: bool,
}

/// One subpath as segments. A closed contour's last segment ends where its first starts.
#[derive(Clone, Debug, PartialEq)]
pub struct Contour {
    pub segments: Vec<PathSeg>,
    pub closed: bool,
}

impl Contour {
    pub fn push_to(&self, path: &mut BezPath) {
        let Some(first) = self.segments.first() else { return };
        path.move_to(first.start());
        for segment in &self.segments {
            match *segment {
                PathSeg::Line(line) => path.line_to(line.p1),
                PathSeg::Quad(quad) => path.quad_to(quad.p1, quad.p2),
                PathSeg::Cubic(cubic) => path.curve_to(cubic.p1, cubic.p2, cubic.p3),
            }
        }
        if self.closed {
            path.close_path();
        }
    }
}

pub(crate) fn outline(shape: &Shape) -> Outline {
    match shape {
        Shape::Path { closed, pts } => Outline {
            vertices: pts
                .iter()
                .map(|v| Vertex::new((v[0], v[1]), (v[2], v[3]), (v[4], v[5])))
                .collect(),
            closed: *closed,
        },
        &Shape::Rect { cx, cy, w, h, r } => rect(cx, cy, w, h, r),
        &Shape::Ellipse { cx, cy, rx, ry } => ellipse(cx, cy, rx, ry),
        Shape::Star(star) => self::star(star),
    }
}

/// The same curve run the other way. A closed outline keeps its start point.
pub(crate) fn reversed(mut outline: Outline) -> Outline {
    for vertex in &mut outline.vertices {
        std::mem::swap(&mut vertex.incoming, &mut vertex.outgoing);
    }
    if outline.closed && !outline.vertices.is_empty() {
        outline.vertices[1..].reverse();
    } else {
        outline.vertices.reverse();
    }
    outline
}

/// The segment from `a` to `b`: a line when both handles sit on their points, else a cubic.
/// None when all four points coincide (it has no length and no direction).
fn segment(a: &Vertex, b: &Vertex) -> Option<PathSeg> {
    if a.outgoing == a.point && b.incoming == b.point {
        if a.point == b.point {
            return None;
        }
        return Some(PathSeg::Line(Line::new(a.point, b.point)));
    }
    Some(PathSeg::Cubic(CubicBez::new(a.point, a.outgoing, b.incoming, b.point)))
}

pub(crate) fn contour(outline: &Outline) -> Contour {
    let vertices = &outline.vertices;
    let mut segments = Vec::with_capacity(vertices.len());
    for pair in vertices.windows(2) {
        segments.extend(segment(&pair[0], &pair[1]));
    }
    if outline.closed && vertices.len() >= 2 {
        segments.extend(segment(&vertices[vertices.len() - 1], &vertices[0]));
    }
    Contour { segments, closed: outline.closed }
}

/// A contour as vertices in the pen tool's `[x, y, in_x, in_y, out_x, out_y]`.
pub(crate) fn rows(contour: &Contour) -> Vec<[f64; 6]> {
    let corner = |p: Point| [p.x, p.y, p.x, p.y, p.x, p.y];
    let mut rows: Vec<[f64; 6]> = contour.segments.first().map(|segment| corner(segment.start())).into_iter().collect();
    for segment in &contour.segments {
        let (leaving, arriving) = match segment {
            PathSeg::Line(line) => (line.p0, line.p1),
            curve => {
                let c = curve.to_cubic();
                (c.p1, c.p2)
            }
        };
        if let Some(last) = rows.last_mut() {
            (last[4], last[5]) = (leaving.x, leaving.y);
        }
        let mut next = corner(segment.end());
        (next[2], next[3]) = (arriving.x, arriving.y);
        rows.push(next);
    }
    // A closed contour ends where it starts: one vertex, not two.
    if contour.closed && rows.len() > 1 {
        if let Some(end) = rows.pop() {
            (rows[0][2], rows[0][3]) = (end[2], end[3]);
        }
    }
    rows
}

/// A source as a contour; None when it has nothing to draw (fewer than two distinct points).
pub fn source_contour(source: &Source) -> Option<Contour> {
    let mut outline = outline(&source.shape);
    if source.reverse {
        outline = reversed(outline);
    }
    let contour = contour(&outline);
    (!contour.segments.is_empty()).then_some(contour)
}

/// A source's segments, each with the feather factors of the two vertices it joins; with `filled`
/// also the straight line a fill closes an open path with. `feather` has one for each vertex of a
/// path, in its stored order, or nothing.
pub(crate) fn factors(source: &Source, feather: &[f64], filled: bool) -> Vec<(PathSeg, f64, f64)> {
    let mut outline = outline(&source.shape);
    let mut factors = feather.to_vec();
    factors.resize(outline.vertices.len(), 1.0);
    if source.reverse {
        // As `reversed` reorders the vertices.
        let from = usize::from(outline.closed).min(factors.len());
        factors[from..].reverse();
        outline = reversed(outline);
    }
    let count = outline.vertices.len();
    let mut found = Vec::with_capacity(count);
    for at in 0..count.saturating_sub(1) {
        found.extend(segment(&outline.vertices[at], &outline.vertices[at + 1]).map(|segment| (segment, factors[at], factors[at + 1])));
    }
    if let (Some(first), Some(last)) = (outline.vertices.first(), outline.vertices.last()) {
        let closing = if outline.closed {
            segment(last, first)
        } else if filled && first.point != last.point {
            Some(PathSeg::Line(Line::new(last.point, first.point)))
        } else {
            None
        };
        found.extend(closing.map(|segment| (segment, factors[count - 1], factors[0])));
    }
    found
}

/// Lottie's rectangle (lottie-web `RectShapeProperty.convertRectToPath`, direction 1).
fn rect(cx: f64, cy: f64, w: f64, h: f64, r: f64) -> Outline {
    let (half_w, half_h) = (w / 2.0, h / 2.0);
    let (left, right, top, bottom) = (cx - half_w, cx + half_w, cy - half_h, cy + half_h);
    let r = r.min(half_w.min(half_h)).max(0.0);
    let vertices = if r > 0.0 {
        // The handle of a corner arc sits KAPPA * r from its end, along the edge.
        let c = r * (1.0 - KAPPA);
        vec![
            Vertex::new((right, top + r), (right, top + c), (right, top + r)),
            Vertex::new((right, bottom - r), (right, bottom - r), (right, bottom - c)),
            Vertex::new((right - r, bottom), (right - c, bottom), (right - r, bottom)),
            Vertex::new((left + r, bottom), (left + r, bottom), (left + c, bottom)),
            Vertex::new((left, bottom - r), (left, bottom - c), (left, bottom - r)),
            Vertex::new((left, top + r), (left, top + r), (left, top + c)),
            Vertex::new((left + r, top), (left + c, top), (left + r, top)),
            Vertex::new((right - r, top), (right - r, top), (right - c, top)),
        ]
    } else {
        vec![
            Vertex::corner(Point::new(right, top)),
            Vertex::corner(Point::new(right, bottom)),
            Vertex::corner(Point::new(left, bottom)),
            Vertex::corner(Point::new(left, top)),
        ]
    };
    Outline { vertices, closed: true }
}

/// Lottie's ellipse (lottie-web `EllShapeProperty.convertEllToPath`, direction 1): top, right,
/// bottom, left.
fn ellipse(cx: f64, cy: f64, rx: f64, ry: f64) -> Outline {
    let (kx, ky) = (rx * KAPPA, ry * KAPPA);
    let vertices = vec![
        Vertex::new((cx, cy - ry), (cx - kx, cy - ry), (cx + kx, cy - ry)),
        Vertex::new((cx + rx, cy), (cx + rx, cy - ky), (cx + rx, cy + ky)),
        Vertex::new((cx, cy + ry), (cx + kx, cy + ry), (cx - kx, cy + ry)),
        Vertex::new((cx - rx, cy), (cx - rx, cy + ky), (cx - rx, cy - ky)),
    ];
    Outline { vertices, closed: true }
}

/// Lottie's star and polygon, ported from lottie-web `StarShapeProperty.convertStarToPath` and
/// `convertPolygonToPath` (MIT, Copyright (c) 2015 Bodymovin; direction 1). Roundness is a
/// tangent handle of `roundness * perimeter_segment` on each side of a vertex, where the
/// perimeter segment is the circle's circumference over four times the number of points.
fn star(star: &Star) -> Outline {
    let count = if star.polygon { star.points } else { star.points * 2 };
    let step = PI * 2.0 / f64::from(count);
    // lottie-web: 2 * PI * radius / (numPts * 2), numPts being the vertex count (doubled for a
    // star), and 2 * PI * radius / (points * 4) for a polygon: the same quarter-per-point rule.
    let perimeter = |radius: f64| PI * 2.0 * radius / (f64::from(star.points) * 4.0);
    let mut angle = -PI / 2.0 + star.rotation * PI / 180.0;
    let mut vertices = Vec::with_capacity(count as usize);
    for index in 0..count {
        let outer = star.polygon || index % 2 == 0;
        let (radius, roundness) = if outer { (star.outer, star.outer_round) } else { (star.inner, star.inner_round) };
        let x = radius * angle.cos();
        let y = radius * angle.sin();
        let (ox, oy) = if x == 0.0 && y == 0.0 {
            (0.0, 0.0)
        } else {
            let length = (x * x + y * y).sqrt();
            (y / length, -x / length)
        };
        let handle = perimeter(radius) * roundness;
        let (px, py) = (star.cx + x, star.cy + y);
        vertices.push(Vertex::new((px, py), (px + ox * handle, py + oy * handle), (px - ox * handle, py - oy * handle)));
        angle += step;
    }
    Outline { vertices, closed: true }
}
