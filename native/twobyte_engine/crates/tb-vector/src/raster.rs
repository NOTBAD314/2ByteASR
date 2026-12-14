//! Outlines to pixels.
//!
//! Per item: contours (layer pixels) -> path operators -> trim -> fill outline, and for the stroke
//! kurbo's dashes and stroke expansion, still in layer pixels -> scaled to output pixels last ->
//! tiny-skia fills (anti-aliased, source-over, one colour or a gradient). An item a repeater made
//! copies of is painted copy by copy. A feathered outline goes through a mask: its coverage, then
//! the soft edge around it (`feather`), then the paint. The rasteriser sits behind this one file, so it can
//! be swapped without touching the geometry.

use kurbo::{Affine, BezPath, PathEl, PathSeg, Rect, StrokeOpts};
use tiny_skia::{
    BlendMode, Color as SkiaColor, FillRule, GradientStop, LinearGradient, Mask, Path, PathBuilder, Pixmap, RadialGradient, Shader,
    SpreadMode, Transform,
};

use crate::feather::{Field, Widths};
use crate::frame::{Color, Frame, Item, Paint, Rule, Stroke};
use crate::operators::{self, Copies};
use crate::shapes::{self, Contour};
use crate::{Error, trim};

/// Stroke expansion and curve fitting stay within this many output pixels of the exact curve.
const OUTPUT_TOLERANCE: f64 = 0.1;

/// Most dashes one item's stroke may be cut into: past this a pattern is too fine to be meant
/// and would take seconds to draw.
pub(crate) const MAX_DASHES: f64 = 100_000.0;

/// tiny-skia's "nearly zero" (1/4096 px): a fill this thin has nothing to cover.
const NO_AREA: f32 = 1.0 / 4096.0;

/// A gradient shorter than this (layer pixels) is all its last colour.
const NO_GRADIENT: f64 = 1e-3;

/// Two points this close (layer pixels) are one.
const SAME_POINT: f64 = 1e-6;

pub(crate) fn draw(frame: &Frame, width: u32, height: u32) -> Result<Vec<u8>, Error> {
    let mut pixmap =
        Pixmap::new(width, height).ok_or_else(|| Error::Size(format!("{width}x{height}: cannot allocate the picture")))?;
    let sx = f64::from(width) / frame.width;
    let sy = f64::from(height) / frame.height;
    let to_output = Affine::scale_non_uniform(sx, sy);
    let tolerance = OUTPUT_TOLERANCE / sx.max(sy);
    // What a feathered outline covers. One for the frame, black between two outlines.
    let mut mask: Option<Mask> = None;
    for (index, item) in frame.items.iter().enumerate() {
        let fill = item.fill.as_ref().filter(|fill| visible(&fill.paint));
        let stroke = item.stroke.as_ref().filter(|stroke| visible(&stroke.paint) && stroke.width > 0.0);
        if fill.is_none() && stroke.is_none() {
            continue;
        }
        let regions = regions(item);
        // A gradient spans the paths as they are drawn, not what the operators make of them, so it
        // stays put while those are animated.
        let bounds = regions
            .iter()
            .flatten()
            .flat_map(|contour| &contour.segments)
            .map(kurbo::Shape::bounding_box)
            .reduce(|a, b| a.union(b))
            .unwrap_or_default();
        let rule = item.fill.as_ref().map_or(Rule::NonZero, |fill| fill.rule);
        let Copies { mut list, paint } = operators::apply(regions, rule, &item.ops);
        let mut groups: Vec<Vec<Contour>> = list.iter_mut().map(|copy| std::mem::take(&mut copy.regions).concat()).collect();
        if let Some(trim) = &item.trim {
            groups = trim::apply_groups(groups, trim);
        }
        if frame.shift != (0.0, 0.0) {
            let shift = Affine::translate(frame.shift);
            for (group, copy) in groups.iter_mut().zip(&mut list) {
                for segment in group.iter_mut().flat_map(|contour| &mut contour.segments) {
                    *segment = shift * *segment;
                }
                copy.placed = shift * copy.placed;
            }
        }
        let widths = |filled: bool| (item.feather > 0.0).then(|| Widths::new(item.feather, &item.paths, &item.factors, filled, tolerance));
        let fill_widths = fill.and_then(|_| widths(true));
        let stroke_widths = stroke.and_then(|_| widths(false));
        let soft = |widths: &Widths, outline: &BezPath, placed: Affine| {
            Field::new(outline, widths, placed, tolerance, 1.0 / sx.max(sy))
        };
        // Expanding a stroke costs far more than filling it, and most copies are the first one moved.
        let mut first_stroke: Option<(usize, BezPath)> = None;
        for copy in paint {
            let (contours, placed, opacity) = (&groups[copy], list[copy].placed, list[copy].opacity);
            if contours.is_empty() || opacity <= 0.0 {
                continue;
            }
            let mut path = BezPath::new();
            for contour in contours {
                contour.push_to(&mut path);
            }
            let draw_fill = |pixmap: &mut Pixmap, mask: &mut Option<Mask>| {
                let Some(fill) = fill else { return };
                let rule = match fill.rule {
                    Rule::NonZero => FillRule::Winding,
                    Rule::EvenOdd => FillRule::EvenOdd,
                };
                if let Some(shader) = shader(&fill.paint, opacity, bounds, to_output * placed) {
                    match &fill_widths {
                        None => fill_outline(pixmap, &path, to_output, rule, shader),
                        Some(widths) => {
                            fill_soft(pixmap, mask, &path, &soft(widths, &path, placed), (sx, sy), rule, shader);
                        }
                    }
                }
            };
            if !item.stroke_first {
                draw_fill(&mut pixmap, &mut mask);
            }
            if let Some(stroke) = stroke {
                // Across a straight line a gradient has only the line's own width to run over.
                let wide = (stroke.width - bounds.width()).max(0.0) / 2.0;
                let high = (stroke.width - bounds.height()).max(0.0) / 2.0;
                if let Some(shader) = shader(&stroke.paint, opacity, bounds.inflate(wide, high), to_output * placed) {
                    let moved = first_stroke.as_ref().and_then(|(first, outline)| {
                        let by = placed * list[*first].placed.inverse();
                        is_moved(&groups[*first], contours, by).then(|| by * outline)
                    });
                    let outline = match moved {
                        Some(outline) => outline,
                        None => stroke_outline(&path, stroke, tolerance)
                            .map_err(|why| Error::Invalid(format!("items[{index}].stroke.dash: {why}")))?,
                    };
                    match &stroke_widths {
                        None => fill_outline(&mut pixmap, &outline, to_output, FillRule::Winding, shader),
                        Some(widths) => {
                            let field = soft(widths, &outline, placed);
                            fill_soft(&mut pixmap, &mut mask, &outline, &field, (sx, sy), FillRule::Winding, shader);
                        }
                    }
                    if first_stroke.is_none() && groups.len() > 1 {
                        first_stroke = Some((copy, outline));
                    }
                }
            }
            if item.stroke_first {
                draw_fill(&mut pixmap, &mut mask);
            }
        }
    }
    Ok(pixmap.take())
}

/// An item's paths, each with the parts that belong to it. One that has nothing to draw keeps its
/// place, so "the first path less the others" stays that.
pub(crate) fn regions(item: &Item) -> Vec<Vec<Contour>> {
    let mut regions: Vec<Vec<Contour>> = Vec::with_capacity(item.paths.len());
    for source in &item.paths {
        let contour = shapes::source_contour(source);
        match regions.last_mut() {
            Some(region) if source.part => region.extend(contour),
            _ => regions.push(contour.into_iter().collect()),
        }
    }
    regions
}

/// Whether `moved` is `contours` shifted, turned or mirrored by `by` and nothing else, so that its
/// stroke is theirs moved the same way. Compared point by point: what the operators did does not matter.
fn is_moved(contours: &[Contour], moved: &[Contour], by: Affine) -> bool {
    let [a, b, c, d, ..] = by.as_coeffs();
    let keeps_lengths = (a * a + b * b - 1.0).abs() < 1e-9 && (c * c + d * d - 1.0).abs() < 1e-9 && (a * c + b * d).abs() < 1e-9;
    let same = |p: kurbo::Point, q: kurbo::Point| (by * p - q).hypot2() < SAME_POINT * SAME_POINT;
    keeps_lengths
        && contours.len() == moved.len()
        && contours.iter().zip(moved).all(|(one, other)| {
            one.closed == other.closed
                && one.segments.len() == other.segments.len()
                && one.segments.iter().zip(&other.segments).all(|(s, t)| match (s, t) {
                    (PathSeg::Line(s), PathSeg::Line(t)) => same(s.p0, t.p0) && same(s.p1, t.p1),
                    (PathSeg::Quad(s), PathSeg::Quad(t)) => same(s.p0, t.p0) && same(s.p1, t.p1) && same(s.p2, t.p2),
                    (PathSeg::Cubic(s), PathSeg::Cubic(t)) => {
                        same(s.p0, t.p0) && same(s.p1, t.p1) && same(s.p2, t.p2) && same(s.p3, t.p3)
                    }
                    _ => false,
                })
        })
}

fn visible(paint: &Paint) -> bool {
    match paint {
        Paint::Solid(color) => color.0[3] > 0.0,
        Paint::Gradient(gradient) => gradient.stops.iter().any(|(_, color)| color.0[3] > 0.0),
    }
}

fn skia_color(color: Color, opacity: f64) -> SkiaColor {
    let [r, g, b, a] = color.0;
    SkiaColor::from_rgba(r as f32, g as f32, b as f32, (a * opacity) as f32).unwrap_or(SkiaColor::TRANSPARENT)
}

/// What a paint puts on the pixels; `to_output` takes the item's own layer pixels to the output.
/// None when there is nothing to paint (a copy scaled to nothing).
fn shader(paint: &Paint, opacity: f64, bounds: Rect, to_output: Affine) -> Option<Shader<'static>> {
    let gradient = match paint {
        Paint::Solid(color) => return Some(Shader::SolidColor(skia_color(*color, opacity))),
        Paint::Gradient(gradient) => gradient,
    };
    let span = gradient.span.map_or(bounds, |[x, y, w, h]| Rect::new(x, y, x + w, y + h));
    let center = span.center();
    // CSS: the line through the middle whose ends the far corners fall on.
    let (sin, cos) = gradient.angle.to_radians().sin_cos();
    let reach = if gradient.radial {
        span.width().max(span.height()) / 2.0
    } else {
        ((span.width() * sin).abs() + (span.height() * cos).abs()) / 2.0
    };
    if reach < NO_GRADIENT {
        return gradient.stops.last().map(|&(_, color)| Shader::SolidColor(skia_color(color, opacity)));
    }
    let stops: Vec<GradientStop> =
        gradient.stops.iter().map(|&(at, color)| GradientStop::new(at as f32, skia_color(color, opacity))).collect();
    let point = |p: kurbo::Point| tiny_skia::Point::from_xy(p.x as f32, p.y as f32);
    let [a, b, c, d, e, f] = to_output.as_coeffs().map(|value| value as f32);
    let transform = Transform::from_row(a, b, c, d, e, f);
    if gradient.radial {
        return RadialGradient::new(point(center), point(center), reach as f32, stops, SpreadMode::Pad, transform);
    }
    let along = kurbo::Vec2::new(sin, -cos) * reach;
    LinearGradient::new(point(center - along), point(center + along), stops, SpreadMode::Pad, transform)
}

/// The dash pattern actually used: None for a solid line (empty, or nothing but zeros); an odd
/// count is repeated once, as SVG does.
fn dash_pattern(dash: &[f64]) -> Option<Vec<f64>> {
    let period: f64 = dash.iter().sum();
    if dash.is_empty() || !(period > 0.0) {
        return None;
    }
    let mut pattern = dash.to_vec();
    if pattern.len() % 2 == 1 {
        pattern.extend_from_slice(dash);
    }
    Some(pattern)
}

/// An upper bound of a path's length: its control polygon.
fn polygon_length(path: &BezPath) -> f64 {
    let mut total = 0.0;
    let mut last = kurbo::Point::ORIGIN;
    let mut start = last;
    for element in path.elements() {
        match *element {
            PathEl::MoveTo(p) => {
                start = p;
                last = p;
            }
            PathEl::LineTo(p) => {
                total += last.distance(p);
                last = p;
            }
            PathEl::QuadTo(p1, p2) => {
                total += last.distance(p1) + p1.distance(p2);
                last = p2;
            }
            PathEl::CurveTo(p1, p2, p3) => {
                total += last.distance(p1) + p1.distance(p2) + p2.distance(p3);
                last = p3;
            }
            PathEl::ClosePath => {
                total += last.distance(start);
                last = start;
            }
        }
    }
    total
}

/// The stroke as a fill outline (nonzero), in layer pixels.
fn stroke_outline(path: &BezPath, stroke: &Stroke, tolerance: f64) -> Result<BezPath, String> {
    let style = kurbo::Stroke::new(stroke.width)
        .with_join(stroke.join)
        .with_miter_limit(stroke.miter)
        .with_caps(stroke.cap);
    let options = StrokeOpts::default();
    let Some(pattern) = dash_pattern(&stroke.dash) else {
        return Ok(kurbo::stroke(path.iter(), &style, &options, tolerance));
    };
    let period: f64 = pattern.iter().sum();
    let dashes = polygon_length(path) / period * pattern.len() as f64;
    if dashes > MAX_DASHES {
        return Err(format!(
            "the pattern would cut the stroke into about {dashes:.0} dashes (at most {MAX_DASHES:.0}); use longer dashes"
        ));
    }
    let dashed = kurbo::dash(path.iter(), stroke.dash_offset, &pattern);
    Ok(kurbo::stroke(dashed, &style, &options, tolerance))
}

/// Adds a layer-space outline, scaled to the output by `to_output`, to a path of the rasteriser.
pub fn push_outline(builder: &mut PathBuilder, outline: &BezPath, to_output: Affine) {
    let point = |p: kurbo::Point| {
        let p = to_output * p;
        (p.x as f32, p.y as f32)
    };
    for element in outline.elements() {
        match *element {
            PathEl::MoveTo(p) => {
                let (x, y) = point(p);
                builder.move_to(x, y);
            }
            PathEl::LineTo(p) => {
                let (x, y) = point(p);
                builder.line_to(x, y);
            }
            PathEl::QuadTo(p1, p2) => {
                let ((x1, y1), (x, y)) = (point(p1), point(p2));
                builder.quad_to(x1, y1, x, y);
            }
            PathEl::CurveTo(p1, p2, p3) => {
                let ((x1, y1), (x2, y2), (x, y)) = (point(p1), point(p2), point(p3));
                builder.cubic_to(x1, y1, x2, y2, x, y);
            }
            PathEl::ClosePath => builder.close(),
        }
    }
}

/// The finished path, or None when there is nothing a fill could cover.
pub fn finish_path(builder: PathBuilder) -> Option<Path> {
    let path = builder.finish()?;
    // tiny-skia skips a fill with no area anyway, but says so in the log every time.
    let bounds = path.bounds();
    (bounds.width() > NO_AREA && bounds.height() > NO_AREA).then_some(path)
}

/// Fills a layer-space outline, scaled to the output by `to_output`.
fn fill_outline(pixmap: &mut Pixmap, outline: &BezPath, to_output: Affine, rule: FillRule, shader: Shader) {
    let mut builder = PathBuilder::with_capacity(outline.elements().len(), outline.elements().len() * 3);
    push_outline(&mut builder, outline, to_output);
    let Some(path) = finish_path(builder) else { return };
    let paint = tiny_skia::Paint {
        shader,
        blend_mode: BlendMode::SourceOver,
        anti_alias: true,
        force_hq_pipeline: false,
    };
    pixmap.fill_path(&path, &paint, rule, Transform::identity(), None);
}

/// Fills a layer-space outline and the soft edge around it, scaled to the output by `scale`.
fn fill_soft(
    pixmap: &mut Pixmap,
    mask: &mut Option<Mask>,
    outline: &BezPath,
    field: &Field,
    scale: (f64, f64),
    rule: FillRule,
    shader: Shader,
) {
    let (sx, sy) = scale;
    let to_output = Affine::scale_non_uniform(sx, sy);
    let (width, height) = (pixmap.width(), pixmap.height());
    if mask.is_none() {
        *mask = Mask::new(width, height);
    }
    let Some(mask) = mask else { return };
    let mut builder = PathBuilder::with_capacity(outline.elements().len(), outline.elements().len() * 3);
    push_outline(&mut builder, outline, to_output);
    let soft = field.area(sx, sy, width, height);
    let mut area = soft;
    if let Some(path) = finish_path(builder) {
        let bounds = path.bounds();
        let cut = |value: f32, most: u32| value.clamp(0.0, most as f32) as u32;
        let [x0, y0] = [cut(bounds.left().floor(), width), cut(bounds.top().floor(), height)];
        let [x1, y1] = [cut(bounds.right().ceil(), width), cut(bounds.bottom().ceil(), height)];
        area = if soft[2] <= soft[0] || soft[3] <= soft[1] {
            [x0, y0, x1, y1]
        } else {
            [area[0].min(x0), area[1].min(y0), area[2].max(x1), area[3].max(y1)]
        };
        mask.fill_path(&path, rule, true, Transform::identity());
    }
    field.paint(mask.data_mut(), width, soft, sx, sy);
    let [x0, y0, x1, y1] = area;
    let whole = tiny_skia::Rect::from_ltrb(x0 as f32, y0 as f32, x1 as f32, y1 as f32);
    if let Some(whole) = whole {
        let paint = tiny_skia::Paint { shader, blend_mode: BlendMode::SourceOver, anti_alias: false, force_hq_pipeline: false };
        pixmap.fill_rect(whole, &paint, Transform::identity(), Some(mask));
    }
    for row in mask.data_mut().chunks_exact_mut(width as usize).take(y1 as usize).skip(y0 as usize) {
        row[x0 as usize..x1 as usize].fill(0);
    }
}

/// Multipliers for dividing by 1..=255 exactly: `n / a == (n * RECIPROCALS[a]) >> 32` for every
/// `n < 65_536` (the numerators here are at most 255 * 255 + 127).
const RECIPROCALS: [u64; 256] = {
    let mut table = [0u64; 256];
    let mut a = 1;
    while a < 256 {
        table[a] = ((1u64 << 32) + a as u64 - 1) / a as u64;
        a += 1;
    }
    table
};

/// `min(255, (c * 255 + a / 2) / a)`, or 0 when `a` is 0: straight colour from premultiplied.
#[inline]
pub(crate) fn unpremultiply(c: u8, a: u8) -> u8 {
    if a == 0 {
        return 0;
    }
    let numerator = u64::from(c) * 255 + u64::from(a / 2);
    ((numerator * RECIPROCALS[a as usize]) >> 32).min(255) as u8
}

/// Premultiplied R, G, B, A to straight B, G, R, A, in place.
pub fn premultiplied_rgba_to_straight_bgra(pixels: &mut [u8]) {
    for pixel in pixels.chunks_exact_mut(4) {
        match pixel[3] {
            0 => pixel[..3].fill(0),
            255 => pixel.swap(0, 2),
            a => {
                let (r, g, b) = (pixel[0], pixel[1], pixel[2]);
                pixel[0] = unpremultiply(b, a);
                pixel[1] = unpremultiply(g, a);
                pixel[2] = unpremultiply(r, a);
            }
        }
    }
}
