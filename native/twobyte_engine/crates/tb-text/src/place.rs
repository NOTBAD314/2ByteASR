//! From a layout to where every cluster stands in the layer at this moment, how opaque it is and
//! what its colour is mixed with.
//!
//! Per cluster, from the inside out: the glyphs in pixels from their origin on the baseline; the
//! animators' scale and rotation around the cluster's own centre; its place on the line or the
//! path; scale and rotation around the centre of its word, its line and the block; and last the
//! animators' movement, which on a path runs along and across the path.

use kurbo::{Affine, BezPath, PathEl, Point, Rect, Shape, Vec2};
use serde_json::{json, Value};

use crate::follow::{self, Run, Track};
use crate::frame::{Align, Animator, Color, Frame, Pivot, Props, VAlign};
use crate::layout::{Cluster, Layout, Line, EM_ASCENT, EM_DESCENT};
use crate::select;
use crate::vertical::Sits;

pub(crate) struct Scene {
    /// One per cluster of the layout.
    pub clusters: Vec<Placed>,
    /// The em boxes of the lines at rest; None for a line without text.
    pub line_boxes: Vec<Option<Rect>>,
    /// All of them together.
    pub block: Option<Rect>,
    /// Left end and top of every line, of a column too. On a path, the distance along it, with the
    /// baseline at 0.
    line_origins: Vec<(f64, f64)>,
}

#[derive(Clone, Copy)]
pub(crate) struct Placed {
    /// From pixels around the cluster's origin to the layer. None when it is off the path.
    pub matrix: Option<Affine>,
    /// 0..1.
    pub opacity: f64,
    pub tint: Tint,
}

/// What animators did to a colour: `rgba * keep + add`, straight alpha.
#[derive(Clone, Copy, PartialEq)]
pub(crate) struct Tint {
    pub keep: f64,
    pub add: [f64; 4],
}

impl Tint {
    const NONE: Self = Self { keep: 1.0, add: [0.0; 4] };

    fn towards(&mut self, color: Color, share: f64) {
        let share = share.clamp(0.0, 1.0);
        self.keep *= 1.0 - share;
        for (sum, channel) in self.add.iter_mut().zip(color.0) {
            *sum = *sum * (1.0 - share) + channel * share;
        }
    }
}

/// Every cluster at rest, without the animators.
pub(crate) fn resting(frame: &Frame, layout: &Layout) -> Scene {
    place(frame, layout, &[])
}

pub(crate) fn animated(frame: &Frame, layout: &Layout) -> Scene {
    let neutral = |animator: &Animator| {
        let Props { x, y, scale_x, scale_y, rotation, opacity, tracking, color } = animator.props;
        [x, y, rotation, tracking].iter().all(|&value| value == 0.0)
            && [scale_x, scale_y, opacity].iter().all(|&value| value == 1.0)
            && color.is_none()
    };
    let active: Vec<(&Animator, Vec<f64>)> = (frame.animators.iter())
        .filter(|animator| !neutral(animator))
        .map(|animator| (animator, select::coverage(animator, layout)))
        .collect();
    place(frame, layout, &active)
}

fn place(frame: &Frame, layout: &Layout, animators: &[(&Animator, Vec<f64>)]) -> Scene {
    let shifts = tracking_shifts(frame, layout, animators);
    let mut line_origins: Vec<(f64, f64)> = Vec::with_capacity(layout.lines.len());
    let mut matrices: Vec<Option<Affine>> = Vec::with_capacity(layout.clusters.len());
    let mut line_boxes: Vec<Option<Rect>> = vec![None; layout.lines.len()];

    if let Some(path) = &frame.path {
        let contour = follow::contour(path);
        let track = contour.as_ref().and_then(|contour| Track::new(path, contour));
        let line = &layout.lines[0];
        let mut origin = (0.0, -line.baseline);
        if let Some(track) = &track {
            let visible: Vec<usize> = line.visual.iter().copied().filter(|&index| !layout.clusters[index].hangs).collect();
            let run = Run::new(path, track, frame.align, line.width, visible.len());
            origin.0 = run.start;
            let mut spread = vec![0.0; layout.clusters.len()];
            for (order, &index) in visible.iter().enumerate() {
                spread[index] = run.spread * order as f64;
            }
            for (index, cluster) in layout.clusters.iter().enumerate() {
                let distance = run.start + cluster.origin + spread[index];
                let at_rest = run.place(track, distance, cluster.advance);
                if let Some(matrix) = at_rest {
                    let em = matrix.transform_rect_bbox(em_box(cluster));
                    line_boxes[0] = Some(line_boxes[0].map_or(em, |boxed: Rect| boxed.union(em)));
                }
                matrices.push(if shifts[index] == 0.0 { at_rest } else { run.place(track, distance + shifts[index], cluster.advance) });
            }
        } else {
            matrices.resize(layout.clusters.len(), None);
        }
        line_origins.push(origin);
    } else {
        for (index, line) in layout.lines.iter().enumerate() {
            let origin = line_origin(frame, layout, index);
            line_origins.push(origin);
            if line.unit.is_some() && layout.vertical {
                let center = origin.0 + line.height / 2.0;
                line_boxes[index] =
                    Some(Rect::new(center - line.size / 2.0, origin.1, center + line.size / 2.0, origin.1 + line.width));
            } else if line.unit.is_some() {
                let baseline = origin.1 + line.baseline - line.top;
                line_boxes[index] = Some(Rect::new(
                    origin.0,
                    baseline - EM_ASCENT * line.size,
                    origin.0 + line.width,
                    baseline + EM_DESCENT * line.size,
                ));
            }
        }
        for (cluster, shift) in layout.clusters.iter().zip(&shifts) {
            let (x, y) = line_origins[cluster.line];
            let line = &layout.lines[cluster.line];
            if layout.vertical {
                matrices.push(Some(Affine::translate((x + line.height / 2.0, y + cluster.origin + shift))));
                continue;
            }
            matrices.push(Some(Affine::translate((x + cluster.origin + shift, y + line.baseline - line.top))));
        }
    }

    let block = line_boxes.iter().flatten().copied().reduce(|all, one| all.union(one));
    let em_box = if layout.vertical { em_cell } else { em_box };
    let pivots = Pivots::new(layout, animators, &matrices, &line_boxes, block, em_box);
    let clusters = (layout.clusters.iter().zip(&matrices))
        .enumerate()
        .map(|(index, (cluster, matrix))| animate(index, cluster, *matrix, &pivots, animators, em_box(cluster).center()))
        .collect();
    Scene { clusters, line_boxes, block, line_origins }
}

fn em_box(cluster: &Cluster) -> Rect {
    let (top, bottom) = (-EM_ASCENT * cluster.size - cluster.rise, EM_DESCENT * cluster.size - cluster.rise);
    Rect::new(0.0, top, cluster.advance, bottom)
}

/// The same in a column, where the origin is on the centre line at the cluster's upper end.
fn em_cell(cluster: &Cluster) -> Rect {
    Rect::new(cluster.rise - cluster.size / 2.0, 0.0, cluster.rise + cluster.size / 2.0, cluster.advance)
}

/// The em box of a cluster around its origin, for a gradient that moves with it.
pub(crate) fn char_box(layout: &Layout, cluster: &Cluster) -> Rect {
    if layout.vertical { em_cell(cluster) } else { em_box(cluster) }
}

/// Left end and top of a line in the layer.
fn line_origin(frame: &Frame, layout: &Layout, index: usize) -> (f64, f64) {
    let (place, line) = (&frame.place, &layout.lines[index]);
    if layout.vertical {
        return column_origin(frame, layout, line);
    }
    let rtl = line.rtl;
    let x = match (place.w, frame.align) {
        // The lines justification does not fill start where their paragraph starts.
        (Some(w), Align::Justify) if rtl => place.x + w - line.width,
        (_, Align::Start | Align::Justify) => place.x,
        (None, Align::Center) => place.x - line.width / 2.0,
        (None, Align::End) => place.x - line.width,
        (Some(w), Align::Center) => place.x + (w - line.width) / 2.0,
        (Some(w), Align::End) => place.x + w - line.width,
    };
    let room = match (place.w, place.h) {
        // The anchor of point text is a box without height.
        (None, _) => 0.0,
        (Some(_), Some(h)) => h,
        (Some(_), None) => layout.height,
    };
    let top = match place.valign {
        VAlign::Top => place.y,
        VAlign::Middle => place.y + (room - layout.height) / 2.0,
        VAlign::Bottom => place.y + room - layout.height,
    };
    (x, top + line.top)
}

/// Left edge and upper end of a column in the layer. The frame's height is what columns wrap at, and
/// `valign` moves the block from its right edge (top) to its left edge (bottom).
fn column_origin(frame: &Frame, layout: &Layout, line: &Line) -> (f64, f64) {
    let place = &frame.place;
    let y = match (place.h, frame.align) {
        (Some(h), Align::Justify) if line.rtl => place.y + h - line.width,
        (_, Align::Start | Align::Justify) => place.y,
        (None, Align::Center) => place.y - line.width / 2.0,
        (None, Align::End) => place.y - line.width,
        (Some(h), Align::Center) => place.y + (h - line.width) / 2.0,
        (Some(h), Align::End) => place.y + h - line.width,
    };
    // Without a width of its own the block hangs on the anchor, whether its columns wrap or not.
    let (left, room) = match (place.w, place.h) {
        (Some(w), Some(_)) => (place.x, w),
        _ => (place.x, 0.0),
    };
    let right = match place.valign {
        VAlign::Top => left + room,
        VAlign::Middle => left + (room + layout.height) / 2.0,
        VAlign::Bottom => left + layout.height,
    };
    (right - line.top - line.height, y)
}

/// How far the animators' tracking moves each cluster along its line. What is added after the
/// clusters before it, less what keeps the line aligned as it was.
fn tracking_shifts(frame: &Frame, layout: &Layout, animators: &[(&Animator, Vec<f64>)]) -> Vec<f64> {
    let mut shifts = vec![0.0; layout.clusters.len()];
    if animators.iter().all(|(animator, _)| animator.props.tracking == 0.0) {
        return shifts;
    }
    let added = |index: usize| {
        let cluster = &layout.clusters[index];
        let share: f64 = animators.iter().map(|(animator, coverage)| animator.props.tracking * coverage[index]).sum();
        share / 1000.0 * cluster.size * cluster.stretch
    };
    for line in &layout.lines {
        let mut total = 0.0;
        for (at, &index) in line.visual.iter().enumerate() {
            shifts[index] = total;
            let Some(&next) = line.visual.get(at + 1) else { break };
            let (left, right) = (&layout.clusters[index], &layout.clusters[next]);
            if !left.hangs && !right.hangs && !(left.joined && right.joined) {
                total += added(if left.rtl && right.rtl { next } else { index });
            }
        }
        let back = match frame.align {
            Align::Start | Align::Justify => 0.0,
            Align::Center => total / 2.0,
            Align::End => total,
        };
        if back != 0.0 {
            line.visual.iter().for_each(|&index| shifts[index] -= back);
        }
    }
    shifts
}

/// The centres words, lines and the block turn and grow around.
struct Pivots {
    words: Vec<Point>,
    lines: Vec<Point>,
    block: Point,
}

impl Pivots {
    fn new(
        layout: &Layout,
        animators: &[(&Animator, Vec<f64>)],
        matrices: &[Option<Affine>],
        line_boxes: &[Option<Rect>],
        block: Option<Rect>,
        em_box: fn(&Cluster) -> Rect,
    ) -> Self {
        let center = |rect: &Option<Rect>| rect.map_or(Point::ORIGIN, |rect| rect.center());
        let mut words = Vec::new();
        if animators.iter().any(|(animator, _)| animator.pivot == Pivot::Word) {
            let mut boxes: Vec<Option<Rect>> = vec![None; layout.words as usize];
            for (cluster, matrix) in layout.clusters.iter().zip(matrices) {
                if let (Some(word), Some(matrix)) = (cluster.word, matrix) {
                    let em = matrix.transform_rect_bbox(em_box(cluster));
                    let boxed = &mut boxes[word as usize];
                    *boxed = Some(boxed.map_or(em, |boxed| boxed.union(em)));
                }
            }
            words = boxes.iter().map(center).collect();
        }
        Self { words, lines: line_boxes.iter().map(center).collect(), block: center(&block) }
    }
}

fn animate(
    index: usize,
    cluster: &Cluster,
    matrix: Option<Affine>,
    pivots: &Pivots,
    animators: &[(&Animator, Vec<f64>)],
    center: Point,
) -> Placed {
    let mut placed = Placed { matrix, opacity: 1.0, tint: Tint::NONE };
    let Some(matrix) = matrix else { return placed };
    if animators.is_empty() {
        return placed;
    }
    let mut movement = Vec2::ZERO;
    // Scale and rotation around the cluster, its word, its line and the block.
    let mut turns = [((1.0, 1.0), 0.0); 4];
    for (animator, coverage) in animators {
        let share = coverage[index];
        let props = &animator.props;
        if share == 0.0 {
            continue;
        }
        movement += Vec2::new(props.x, props.y) * share;
        let ((scale_x, scale_y), rotation) = &mut turns[match animator.pivot {
            Pivot::Char => 0,
            Pivot::Word => 1,
            Pivot::Line => 2,
            Pivot::Block => 3,
        }];
        *scale_x *= 1.0 + (props.scale_x - 1.0) * share;
        *scale_y *= 1.0 + (props.scale_y - 1.0) * share;
        *rotation += props.rotation * share;
        placed.opacity *= (1.0 + (props.opacity - 1.0) * share).clamp(0.0, 1.0);
        if let Some(color) = props.color {
            placed.tint.towards(color, share);
        }
    }
    let turn = |level: usize, center: Point| {
        let ((scale_x, scale_y), rotation) = turns[level];
        if scale_x == 1.0 && scale_y == 1.0 && rotation == 0.0 {
            return Affine::IDENTITY;
        }
        Affine::translate(center.to_vec2())
            * Affine::rotate(rotation.to_radians())
            * Affine::scale_non_uniform(scale_x, scale_y)
            * Affine::translate(-center.to_vec2())
    };
    let word = cluster.word.and_then(|word| pivots.words.get(word as usize));
    // On a path, right and down mean along the path and away from it.
    let [a, b, c, d, _, _] = matrix.as_coeffs();
    let moved = Vec2::new(a * movement.x + c * movement.y, b * movement.x + d * movement.y);
    placed.matrix = Some(
        Affine::translate(moved)
            * turn(3, pivots.block)
            * turn(2, pivots.lines[cluster.line])
            * word.map_or(Affine::IDENTITY, |&center| turn(1, center))
            * matrix
            * turn(0, center),
    );
    placed
}

// ---- JSON ------------------------------------------------------------------------------------

/// A number as JSON, without the digits that only rounding made.
fn rounded(value: f64, unit: f64) -> Value {
    let value = (value * unit).round() / unit;
    json!(if value == 0.0 { 0.0 } else { value })
}

fn micro(value: f64) -> Value {
    rounded(value, 1e6)
}

/// The colour a cluster's style gives it.
pub(crate) fn style_color(frame: &Frame, cluster: &Cluster) -> Option<Color> {
    let tile = frame.colors.partition_point(|(end, _)| *end <= cluster.start);
    frame.colors.get(tile).and_then(|(_, color)| *color)
}

/// The block as `layout_text` reports it: the lines in their full height, empty ones included, or
/// on a path what the text covers.
fn reported_block(frame: &Frame, layout: &Layout, scene: &Scene) -> Rect {
    if frame.path.is_some() {
        return scene.block.unwrap_or(Rect::ZERO);
    }
    if layout.vertical {
        let boxes = (layout.lines.iter().zip(&scene.line_origins)).map(|(line, &origin)| column_box(line, origin));
        return boxes.reduce(|all, one| all.union(one)).unwrap_or_default();
    }
    let top = scene.line_origins[0].1;
    let spans = (layout.lines.iter().zip(&scene.line_origins)).map(|(line, &(x, _))| (x, x + line.width));
    let (left, right) = spans.reduce(|all, one| (all.0.min(one.0), all.1.max(one.1))).unwrap_or_default();
    Rect::new(left, top, right, top + layout.height)
}

fn column_box(line: &Line, (x, y): (f64, f64)) -> Rect {
    Rect::new(x, y, x + line.height, y + line.width)
}

/// What a plate lies behind, before its padding. These are the boxes `layout_text` reports, so that
/// a caller can put a shape exactly where the plate is.
pub(crate) fn plate_boxes(frame: &Frame, layout: &Layout, scene: &Scene, per_line: bool) -> Vec<Rect> {
    let filled = |line: &Line| line.end > line.start;
    if !layout.lines.iter().any(filled) || (frame.path.is_some() && scene.block.is_none()) {
        return Vec::new();
    }
    if !per_line || frame.path.is_some() {
        return vec![reported_block(frame, layout, scene)];
    }
    (layout.lines.iter().zip(&scene.line_origins))
        .filter(|(line, _)| filled(line))
        .map(|(line, &(x, y))| {
            if layout.vertical { column_box(line, (x, y)) } else { Rect::new(x, y, x + line.width, y + line.height) }
        })
        .collect()
}

pub(crate) fn layout_json(frame: &Frame, layout: &Layout, scene: &Scene) -> String {
    let lines: Vec<Value> = (layout.lines.iter().zip(&scene.line_origins))
        .map(|(line, &(x, y))| {
            if layout.vertical {
                return json!({
                    "start": line.start, "end": line.end, "x": micro(x), "y": micro(y), "w": micro(line.height),
                    "h": micro(line.width), "baseline": micro(x + line.height / 2.0),
                });
            }
            json!({
                "start": line.start, "end": line.end, "x": micro(x), "y": micro(y), "w": micro(line.width),
                "h": micro(line.height), "baseline": micro(y + line.baseline - line.top),
            })
        })
        .collect();
    let clusters: Vec<Value> = (layout.clusters.iter())
        .map(|cluster| {
            if layout.vertical {
                return cell_json(cluster, layout, scene);
            }
            json!({
                "start": cluster.start, "end": cluster.end, "line": cluster.line,
                "x": micro(scene.line_origins[cluster.line].0 + cluster.x), "w": micro(cluster.w), "rtl": cluster.rtl,
            })
        })
        .collect();
    let ink = (layout.clusters.iter().zip(&scene.clusters))
        .filter_map(|(cluster, placed)| Some((cluster, placed.matrix?)))
        .flat_map(|(cluster, matrix)| layout.glyphs[cluster.glyphs.clone()].iter().map(move |glyph| glyph.matrix(matrix) * &glyph.glyph.path))
        .map(|path| path.bounding_box())
        .reduce(|all, one| all.union(one));
    let block = reported_block(frame, layout, scene);
    let mut answer = json!({
        "block": [micro(block.x0), micro(block.y0), micro(block.width()), micro(block.height())],
        "ink": ink.map(|ink| [ink.x0, ink.y0, ink.x1, ink.y1].map(micro)),
        "lines": lines,
        "clusters": clusters,
        "missing": layout.missing.iter().map(char::to_string).collect::<Vec<_>>(),
    });
    if layout.vertical {
        answer["dir"] = json!("vertical");
    }
    answer.to_string()
}

/// A cluster of a column: its upper end and its height, how it stands, and in a combined cell the
/// places between its characters from left to right.
fn cell_json(cluster: &Cluster, layout: &Layout, scene: &Scene) -> Value {
    let (x, y) = scene.line_origins[cluster.line];
    let mut cell = json!({
        "start": cluster.start, "end": cluster.end, "line": cluster.line,
        "y": micro(y + cluster.x), "h": micro(cluster.w), "rtl": cluster.rtl,
        "sits": match cluster.sits {
            Sits::Along => "turned",
            Sits::Upright => "upright",
            Sits::Combined => "combined",
        },
    });
    if cluster.sits == Sits::Combined {
        let center = x + layout.lines[cluster.line].height / 2.0;
        cell["stops"] = cluster.stops.iter().map(|stop| micro(center + stop)).collect();
    }
    cell
}

/// A straight box as `[x, y, w, h]`.
fn sides(area: Rect) -> [Value; 4] {
    [area.x0, area.y0, area.width(), area.height()].map(micro)
}

/// The em box of a cluster where it rests: as it would be straight, and how far it is turned around
/// its middle, in degrees to the right. Only a path turns it.
fn turned_box(layout: &Layout, cluster: &Cluster, matrix: Affine) -> ([Value; 4], Value) {
    let area = char_box(layout, cluster);
    let [a, b, ..] = matrix.as_coeffs();
    let moved = matrix * area.center() - area.center();
    (sides(area + moved), micro(b.atan2(a).to_degrees()))
}

pub(crate) fn outline_json(frame: &Frame, layout: &Layout, scene: &Scene) -> String {
    let mut clusters = Vec::new();
    for (cluster, placed) in layout.clusters.iter().zip(&scene.clusters) {
        let Some(matrix) = placed.matrix else { continue };
        let paths: Vec<Value> = (layout.glyphs[cluster.glyphs.clone()].iter())
            .flat_map(|glyph| contours(&(glyph.matrix(matrix) * &glyph.glyph.path)))
            .map(|pts| {
                let pts: Vec<Value> = pts.iter().map(|vertex| json!(vertex.map(|value| rounded(value, 1e4)))).collect();
                json!({"closed": true, "pts": pts})
            })
            .collect();
        if paths.is_empty() {
            continue;
        }
        let (area, turn) = turned_box(layout, cluster, matrix);
        clusters.push(json!({
            "start": cluster.start, "end": cluster.end, "word": cluster.word, "line": cluster.line,
            "box": area, "turn": turn,
            "color": style_color(frame, cluster).map(|color| color.0),
            "paths": paths,
        }));
    }
    // What gradients run across: the em boxes of all the text and of every line (null when empty).
    let lines: Vec<Value> = scene.line_boxes.iter().map(|area| json!(area.map(sides))).collect();
    json!({ "clusters": clusters, "block": scene.block.map(sides), "lines": lines }).to_string()
}

/// The subpaths of a glyph as the pen tool's vertices: a point with the handles arriving at it and
/// leaving it, as absolute positions.
fn contours(path: &BezPath) -> Vec<Vec<[f64; 6]>> {
    let mut all: Vec<Vec<[f64; 6]>> = Vec::new();
    let corner = |p: Point| [p.x, p.y, p.x, p.y, p.x, p.y];
    let curve = |pts: &mut Vec<[f64; 6]>, p1: Point, p2: Point, p: Point| {
        if let Some(last) = pts.last_mut() {
            (last[4], last[5]) = (p1.x, p1.y);
        }
        pts.push([p.x, p.y, p2.x, p2.y, p.x, p.y]);
    };
    for element in path.elements() {
        match *element {
            PathEl::MoveTo(p) => all.push(vec![corner(p)]),
            PathEl::ClosePath => {}
            _ => {
                let Some(pts) = all.last_mut() else { continue };
                match *element {
                    PathEl::LineTo(p) => pts.push(corner(p)),
                    PathEl::QuadTo(c, p) => {
                        let from = pts.last().map_or(c, |last| Point::new(last[0], last[1]));
                        curve(pts, from.lerp(c, 2.0 / 3.0), p.lerp(c, 2.0 / 3.0), p);
                    }
                    PathEl::CurveTo(p1, p2, p) => curve(pts, p1, p2, p),
                    PathEl::MoveTo(_) | PathEl::ClosePath => {}
                }
            }
        }
    }
    for pts in &mut all {
        // A contour that came back to its start has that point once, with the last handle.
        if let [first, .., last] = pts.as_mut_slice() {
            if (first[0] - last[0]).abs() < 1e-6 && (first[1] - last[1]).abs() < 1e-6 {
                (first[2], first[3]) = (last[2], last[3]);
                pts.pop();
            }
        }
    }
    all.retain(|pts| pts.len() > 1);
    all
}
