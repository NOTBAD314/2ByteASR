//! A placed scene to pixels.
//!
//! The text is drawn from coverage masks, not by painting over: mask 0 covers the inside of all
//! glyphs together, mask 1 that and the first stroke around it, and so on outwards. A stroke's
//! share of a pixel is its mask less the mask inside it, the fill's share is mask 0. The shares
//! add up, so there is no seam between a stroke and the fill, nothing shows through a translucent
//! fill, and a stroke without a fill is hollow, however the glyphs overlap. Clusters that differ
//! in opacity or colour get masks of their own, joined by the larger coverage.
//!
//! Shadow and glow blur the opacity of the finished text. Everything is limited to the pixels the
//! text reaches, and worked through row by row.

use std::rc::Rc;

use kurbo::{Affine, BezPath, Join, Rect};
use tb_vector::frame::{Shape, Source};
use tb_vector::raster::{finish_path, premultiplied_rgba_to_straight_bgra, push_outline};
use tb_vector::shapes;
use tiny_skia::{FillRule, Mask, PathBuilder, Transform};

use crate::frame::{Color, Frame, Gradient, Paint, Plate, Space};
use crate::layout::{Layout, PlacedGlyph};
use crate::place::{char_box, plate_boxes, style_color, Scene, Tint};
use crate::{Error, PixelLayout};

/// Stroke outlines stay within this many output pixels of the exact curve.
const OUTPUT_TOLERANCE: f64 = 0.1;

/// Colours along a gradient.
const RAMP: usize = 1024;

/// More pixels than this are not drawn outside the picture only to be blurred.
const LARGE: usize = 1 << 24;

/// Pixels of the output, the far edges not included. May reach outside the picture.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Bounds {
    x0: i32,
    y0: i32,
    x1: i32,
    y1: i32,
}

impl Bounds {
    /// The pixels a rectangle touches. Held to a range in which sums cannot overflow.
    fn around(rect: Rect) -> Self {
        let whole = |value: f64| value.clamp(-1e8, 1e8) as i32;
        Self { x0: whole(rect.x0.floor()), y0: whole(rect.y0.floor()), x1: whole(rect.x1.ceil()), y1: whole(rect.y1.ceil()) }
    }

    fn intersect(self, other: Self) -> Self {
        Self { x0: self.x0.max(other.x0), y0: self.y0.max(other.y0), x1: self.x1.min(other.x1), y1: self.y1.min(other.y1) }
    }

    fn union(self, other: Self) -> Self {
        if self.is_empty() {
            return other;
        }
        if other.is_empty() {
            return self;
        }
        Self { x0: self.x0.min(other.x0), y0: self.y0.min(other.y0), x1: self.x1.max(other.x1), y1: self.y1.max(other.y1) }
    }

    fn is_empty(self) -> bool {
        self.x0 >= self.x1 || self.y0 >= self.y1
    }

    fn width(self) -> usize {
        (self.x1 - self.x0).max(0) as usize
    }

    fn height(self) -> usize {
        (self.y1 - self.y0).max(0) as usize
    }

    fn area(self) -> usize {
        self.width() * self.height()
    }
}

/// Coverage, 0..255, of the pixels in `bounds`.
struct Plane {
    bounds: Bounds,
    mask: Mask,
}

impl Plane {
    fn new(bounds: Bounds) -> Option<Self> {
        if bounds.is_empty() {
            return None;
        }
        Some(Self { bounds, mask: Mask::new(bounds.width() as u32, bounds.height() as u32)? })
    }

    fn row(&self, y: i32) -> Option<&[u8]> {
        let row = usize::try_from(y - self.bounds.y0).ok().filter(|&row| row < self.bounds.height())?;
        let width = self.bounds.width();
        Some(&self.mask.data()[row * width..(row + 1) * width])
    }
}

/// One cluster with something to draw.
struct Piece<'a> {
    cluster: usize,
    line: usize,
    glyphs: &'a [PlacedGlyph],
    /// From pixels around the cluster's origin to the output.
    matrix: Affine,
    opacity: f64,
    tint: Tint,
    color: Option<Color>,
    /// The ink's bounding box in the output.
    ink: Rect,
}

/// The glyphs grown outwards: the inside of the text (nothing), or the outer edge of a stroke.
struct Level<'a> {
    /// Pixels of the layer.
    grow: f64,
    join: Join,
    paint: Option<&'a Paint>,
    /// The fill is the one that clusters may colour on their own.
    is_fill: bool,
}

/// A colour for every pixel, premultiplied, 0..1.
#[derive(Clone)]
enum Shade {
    Nothing,
    Solid([f32; 4]),
    /// Colours along `x * across + y * down + from`, from 0 to 1.
    Ramp { colors: Rc<Vec<[f32; 4]>>, across: f64, down: f64, from: f64 },
}

/// What makes two clusters of a level look alike apart from where they are.
#[derive(Clone, Copy, PartialEq)]
struct Look {
    color: Option<Color>,
    /// The line or the cluster a gradient of its own belongs to.
    owner: usize,
    tint: Option<Tint>,
}

struct Tile {
    plane: Plane,
    opacity: f32,
    shade: Shade,
}

struct Drawn {
    tiles: Vec<Tile>,
    /// Set when all tiles have the same colours, so only coverage has to be joined.
    shade: Option<Shade>,
    /// The most opaque its colours get.
    strongest: f32,
}

pub(crate) fn draw(
    frame: &Frame,
    layout: &Layout,
    scene: &Scene,
    width: u32,
    height: u32,
    pixels: PixelLayout,
) -> Result<Vec<u8>, Error> {
    let mut out = vec![0u8; width as usize * height as usize * 4];
    let picture = Bounds { x0: 0, y0: 0, x1: width as i32, y1: height as i32 };
    if frame.paint.opacity <= 0.0 {
        return Ok(out);
    }
    let scale = (f64::from(width) / frame.width, f64::from(height) / frame.height);
    let painter = Painter { frame, scene, layout, scale, picture };
    let touched = painter.draw(&mut out);
    if pixels == PixelLayout::BgraStraight && !touched.is_empty() {
        let stride = width as usize * 4;
        for y in touched.y0 as usize..touched.y1 as usize {
            let row = &mut out[y * stride..(y + 1) * stride];
            premultiplied_rgba_to_straight_bgra(&mut row[touched.x0 as usize * 4..touched.x1 as usize * 4]);
        }
    }
    Ok(out)
}

struct Painter<'a> {
    frame: &'a Frame,
    scene: &'a Scene,
    layout: &'a Layout,
    /// Output pixels per layer pixel.
    scale: (f64, f64),
    picture: Bounds,
}

impl Painter<'_> {
    /// Draws the frame as premultiplied RGBA and returns the pixels that may have changed.
    fn draw(&self, out: &mut [u8]) -> Bounds {
        let paint = &self.frame.paint;
        let pieces = self.pieces();
        let levels = self.levels();
        let shadow = paint.shadow.filter(|shadow| shadow.color.0[3] > 0.0);
        let glow = paint.glow.filter(|glow| glow.color.0[3] > 0.0);
        let spread = glow.filter(|glow| glow.spread > 0.0).map(|glow| Level {
            grow: levels.last().map_or(0.0, |level| level.grow) + glow.spread,
            join: Join::Round,
            paint: None,
            is_fill: false,
        });
        let outermost = spread.iter().chain(levels.last()).next();
        let reach = outermost.map_or(self.empty(), |level| {
            pieces.iter().map(|piece| self.bounds(piece, level)).reduce(Bounds::union).unwrap_or(self.empty())
        });

        // Text has to be drawn in the picture, and as far outside as its shadow or glow reaches
        // back in. Where that is far off or very large, they get a drawing of their own.
        let mut region = reach.intersect(self.picture);
        let mut join = |radius: f64, (dx, dy): (f64, f64)| {
            let (x, y) = self.blur(radius);
            let (x, y) = (f64::from(x.reach()), f64::from(y.reach()));
            let casting = reach.intersect(self.picture_with(x + dx, y + dy, x - dx, y - dy));
            let joined = if region.is_empty() { casting } else { region.union(casting) };
            let joins = casting.is_empty()
                || (joined.area() <= LARGE.max(region.area() + region.area() / 4)
                    && joined.area() <= 2 * (region.area() + casting.area()));
            if joins && !casting.is_empty() {
                region = joined;
            }
            (!joins).then_some(casting)
        };
        let throw = shadow.map_or((0.0, 0.0), |shadow| (shadow.dx * self.scale.0, shadow.dy * self.scale.1));
        let glow_apart = glow.and_then(|glow| join(glow.blur, (0.0, 0.0)));
        let shadow_apart = shadow.and_then(|shadow| join(shadow.blur, throw));

        let drawn: Vec<Drawn> = levels.iter().map(|level| self.rasterise(&pieces, level, region)).collect();
        let halo = spread.as_ref().filter(|_| glow_apart.is_none()).map(|level| self.rasterise(&pieces, level, region));
        let plate = paint.plate.and_then(|plate| self.plate(&plate));
        let layered = plate.is_some() || shadow.is_some() || glow.is_some();
        let opacity = paint.opacity as f32;
        let text = compose(
            out,
            self.picture,
            region,
            &drawn,
            halo.as_ref(),
            shadow.is_some() || glow.is_some(),
            if layered { 1.0 } else { opacity },
        );
        let mut touched = region.intersect(self.picture);
        if !layered {
            return if touched.is_empty() { self.empty() } else { touched };
        }

        let mut under: Vec<(Underlay, [f32; 4])> = Vec::new();
        if let Some((plane, color)) = plate {
            touched = touched.union(plane.bounds);
            under.push((Underlay::Sharp(plane), color));
        }
        let soft = |source: Option<&Plane>, apart: Option<Bounds>, spread: Option<&Level>, radius: f64, shift: (f64, f64)| match apart {
            Some(region) => self.soft_apart(region, spread, radius, shift),
            None => source.map(|source| Soft::new(source, self.blur(radius), shift)),
        };
        if let Some(shadow) = shadow {
            let cast = soft(text.alpha.as_ref(), shadow_apart, None, shadow.blur, throw);
            under.extend(cast.map(|cast| (Underlay::Soft(cast), premultiplied(shadow.color))));
        }
        if let Some(glow) = glow {
            let cast = soft(text.halo.as_ref().or(text.alpha.as_ref()), glow_apart, spread.as_ref(), glow.blur, (0.0, 0.0));
            under.extend(cast.map(|cast| (Underlay::Soft(cast), premultiplied(glow.color))));
        }
        for (underlay, _) in &under {
            touched = touched.union(underlay.bounds().intersect(self.picture));
        }
        if touched.is_empty() {
            return self.empty();
        }
        put_under(out, self.picture, touched, &under, opacity);
        touched
    }

    /// A shadow or glow from a drawing of its own. A wide blur averages whole cells of pixels
    /// anyway, so where the drawing would be large, its pixels are as large as a cell may be.
    fn soft_apart(&self, region: Bounds, spread: Option<&Level>, radius: f64, shift: (f64, f64)) -> Option<Soft> {
        let (across, down) = self.blur(radius);
        let mut coarse = 1usize;
        while coarse < across.cell.min(down.cell) && region.area() / (coarse * coarse) > LARGE / 8 {
            coarse *= 2;
        }
        let size = coarse as f64;
        let painter = Painter { scale: (self.scale.0 / size, self.scale.1 / size), picture: self.empty(), ..*self };
        let region = Bounds::around(Rect::new(
            f64::from(region.x0) / size,
            f64::from(region.y0) / size,
            f64::from(region.x1) / size,
            f64::from(region.y1) / size,
        ));
        let pieces = painter.pieces();
        let drawn: Vec<Drawn> = painter.levels().iter().map(|level| painter.rasterise(&pieces, level, region)).collect();
        let halo = spread.map(|level| painter.rasterise(&pieces, level, region));
        let text = compose(&mut [], painter.picture, region, &drawn, halo.as_ref(), true, 1.0);
        let source = text.halo.or(text.alpha)?;
        Some(Soft::new(&source, painter.blur(radius), (shift.0 / size, shift.1 / size)).enlarged(coarse))
    }

    fn empty(&self) -> Bounds {
        Bounds { x0: 0, y0: 0, x1: 0, y1: 0 }
    }

    /// The picture with room on every side.
    fn picture_with(&self, left: f64, top: f64, right: f64, bottom: f64) -> Bounds {
        Bounds::around(Rect::new(
            -left,
            -top,
            f64::from(self.picture.x1) + right,
            f64::from(self.picture.y1) + bottom,
        ))
    }

    /// A blur radius as in CSS: a Gaussian whose deviation is half of it.
    fn blur(&self, radius: f64) -> (BoxBlur, BoxBlur) {
        (BoxBlur::new(radius / 2.0 * self.scale.0), BoxBlur::new(radius / 2.0 * self.scale.1))
    }

    fn pieces(&self) -> Vec<Piece<'_>> {
        let to_output = Affine::scale_non_uniform(self.scale.0, self.scale.1);
        let mut pieces = Vec::new();
        for (index, (cluster, placed)) in self.layout.clusters.iter().zip(&self.scene.clusters).enumerate() {
            let Some(matrix) = placed.matrix else { continue };
            let matrix = to_output * matrix;
            let glyphs = &self.layout.glyphs[cluster.glyphs.clone()];
            let ink = (glyphs.iter())
                .filter_map(|glyph| Some(glyph.matrix(matrix).transform_rect_bbox(glyph.glyph.ink?)))
                .reduce(|all, one| all.union(one));
            let Some(ink) = ink else { continue };
            // Scaled to nothing, or thrown out of every number's range by an extreme scale.
            if placed.opacity <= 0.0 || matrix.determinant().abs() < 1e-12 || !ink.is_finite() {
                continue;
            }
            pieces.push(Piece {
                cluster: index,
                line: cluster.line,
                glyphs,
                matrix,
                opacity: placed.opacity,
                tint: placed.tint,
                color: style_color(self.frame, cluster),
                ink,
            });
        }
        pieces
    }

    /// The fill, then the strokes from the inside out.
    fn levels(&self) -> Vec<Level<'_>> {
        let paint = &self.frame.paint;
        // Strokes that show nothing take up their width, except outside of all the others.
        let visible = |paint: &Paint| strongest(paint) > 0.0;
        let count = paint.strokes.iter().rposition(|stroke| stroke.width > 0.0 && visible(&stroke.paint)).map_or(0, |last| last + 1);
        let mut grow = 0.0;
        let mut levels = vec![Level { grow, join: Join::Round, paint: paint.fill.as_ref(), is_fill: true }];
        for stroke in paint.strokes[..count].iter().filter(|stroke| stroke.width > 0.0) {
            grow += stroke.width;
            levels.push(Level { grow, join: stroke.join, paint: Some(&stroke.paint), is_fill: false });
        }
        levels
    }

    /// The pixels a cluster may cover at a level.
    fn bounds(&self, piece: &Piece, level: &Level) -> Bounds {
        let [a, b, c, d, _, _] = piece.matrix.as_coeffs();
        // A mitred corner reaches out further than the stroke is wide.
        let reach = level.grow * if level.join == Join::Miter { 4.0 } else { 1.0 };
        Bounds::around(piece.ink.inflate(reach * a.hypot(c) + 1.0, reach * b.hypot(d) + 1.0))
    }

    /// The masks of one level. Clusters that look alike share one.
    fn rasterise(&self, pieces: &[Piece], level: &Level, region: Bounds) -> Drawn {
        let visible: Vec<(&Piece, Bounds, Look)> = pieces
            .iter()
            .filter_map(|piece| {
                let bounds = self.bounds(piece, level).intersect(region);
                (!bounds.is_empty()).then(|| (piece, bounds, self.look(piece, level)))
            })
            .collect();
        let Some(&(_, _, first_look)) = visible.first() else {
            return Drawn { tiles: Vec::new(), shade: Some(Shade::Nothing), strongest: 0.0 };
        };
        let one_look = visible.iter().all(|(_, _, look)| *look == first_look);
        let alike = |a: &(&Piece, Bounds, Look), b: &(&Piece, Bounds, Look)| a.0.opacity == b.0.opacity && a.2 == b.2;
        let mut tiles = Vec::new();
        for group in visible.chunk_by(alike) {
            let bounds = group.iter().map(|(_, bounds, _)| *bounds).reduce(Bounds::union).unwrap_or(region);
            let Some(plane) = self.mask(group.iter().map(|(piece, _, _)| *piece), level, bounds) else { continue };
            let (piece, _, look) = &group[0];
            tiles.push(Tile { plane, opacity: piece.opacity as f32, shade: self.shade(piece, level, look) });
        }
        let strongest = tiles.iter().map(|tile| tile.shade.strongest()).fold(0.0, f32::max);
        let shade = one_look.then(|| tiles.first().map_or(Shade::Nothing, |tile| tile.shade.clone()));
        Drawn { tiles, shade, strongest }
    }

    /// Coverage of some clusters, grown to `level`, as one shape.
    fn mask<'p>(&self, pieces: impl Iterator<Item = &'p Piece<'p>>, level: &Level, bounds: Bounds) -> Option<Plane> {
        let mut builder = PathBuilder::new();
        let to_mask = Affine::translate((-f64::from(bounds.x0), -f64::from(bounds.y0)));
        for piece in pieces {
            let [a, b, c, d, _, _] = piece.matrix.as_coeffs();
            // Never coarser than at rest, so that an animation that shrinks reuses its outlines.
            let stretch = a.hypot(b).max(c.hypot(d)).max(self.scale.0).max(self.scale.1);
            let tolerance = (OUTPUT_TOLERANCE / stretch).log2().floor().exp2();
            let mirrored = piece.matrix.determinant() < 0.0;
            let mut add = |outline: &BezPath, matrix: Affine| {
                // Outlines of opposite winding would cut holes into each other.
                if mirrored {
                    push_outline(&mut builder, &outline.reverse_subpaths(), matrix);
                } else {
                    push_outline(&mut builder, outline, matrix);
                }
            };
            for glyph in piece.glyphs {
                add(&glyph.glyph.path, to_mask * glyph.matrix(piece.matrix));
                if level.grow > 0.0 {
                    let ring = glyph.glyph.ring(glyph.scale, 2.0 * level.grow, level.join, tolerance);
                    add(&ring, glyph.place(to_mask * piece.matrix));
                }
            }
        }
        fill(builder, bounds)
    }

    fn look(&self, piece: &Piece, level: &Level) -> Look {
        let own = if level.is_fill { piece.color } else { None };
        let owner = match (own, level.paint) {
            (None, Some(Paint::Gradient(gradient))) => match gradient.space {
                Space::Block => 0,
                Space::Line => piece.line,
                Space::Char => piece.cluster,
            },
            _ => 0,
        };
        Look { color: own, owner, tint: level.is_fill.then_some(piece.tint) }
    }

    fn shade(&self, piece: &Piece, level: &Level, look: &Look) -> Shade {
        let tint = look.tint.filter(|tint| tint.keep < 1.0);
        match (look.color, level.paint) {
            (Some(color), _) => Shade::solid(color, tint),
            (None, Some(Paint::Solid(color))) => Shade::solid(*color, tint),
            (None, Some(Paint::Gradient(gradient))) => self.ramp(piece, gradient, tint),
            // An animator's colour fades in where there is no fill.
            (None, None) => tint.map_or(Shade::Nothing, |tint| {
                let share = (1.0 - tint.keep).max(1e-9);
                Shade::Solid(premultiplied(Color([tint.add[0] / share, tint.add[1] / share, tint.add[2] / share, tint.add[3]])))
            }),
        }
    }

    fn ramp(&self, piece: &Piece, gradient: &Gradient, tint: Option<Tint>) -> Shade {
        let to_output = Affine::scale_non_uniform(self.scale.0, self.scale.1);
        let cluster = &self.layout.clusters[piece.cluster];
        let (area, matrix) = match gradient.space {
            Space::Block => (self.scene.block, to_output),
            Space::Line => (self.scene.line_boxes[piece.line], to_output),
            Space::Char => (Some(char_box(self.layout, cluster)), piece.matrix),
        };
        let colors = Rc::new(ramp_colors(gradient, tint));
        let area = area.unwrap_or(Rect::ZERO);
        let (sin, cos) = gradient.angle.to_radians().sin_cos();
        let length = (area.width() * cos).abs() + (area.height() * sin).abs();
        if !(length > 1e-9) {
            return Shade::Solid(colors[RAMP / 2]);
        }
        // Along the gradient: 0 and 1 where its line through the centre leaves the box's corners.
        let [a, b, c, d, e, f] = matrix.inverse().as_coeffs();
        let center = area.center();
        Shade::Ramp {
            colors,
            across: (a * cos + b * sin) / length,
            down: (c * cos + d * sin) / length,
            from: ((e - center.x) * cos + (f - center.y) * sin) / length + 0.5,
        }
    }

    /// The box behind the text and its colour.
    fn plate(&self, plate: &Plate) -> Option<(Plane, [f32; 4])> {
        if plate.color.0[3] <= 0.0 {
            return None;
        }
        let boxes = plate_boxes(self.frame, self.layout, self.scene, plate.per_line);
        let to_output = Affine::scale_non_uniform(self.scale.0, self.scale.1);
        let mut path = BezPath::new();
        let mut bounds: Option<Rect> = None;
        for area in boxes {
            let area = area.inflate(plate.pad_x, plate.pad_y);
            let center = area.center();
            let shape = Shape::Rect { cx: center.x, cy: center.y, w: area.width(), h: area.height(), r: plate.r };
            if let Some(contour) = shapes::source_contour(&Source { shape, reverse: false, part: false }) {
                contour.push_to(&mut path);
                bounds = Some(bounds.map_or(area, |all| all.union(area)));
            }
        }
        let bounds = Bounds::around(to_output.transform_rect_bbox(bounds?)).intersect(self.picture);
        if bounds.is_empty() {
            return None;
        }
        let mut builder = PathBuilder::new();
        push_outline(&mut builder, &path, Affine::translate((-f64::from(bounds.x0), -f64::from(bounds.y0))) * to_output);
        Some((fill(builder, bounds)?, premultiplied(plate.color)))
    }
}

/// Fills a path, anti-aliased and nonzero, into a mask over `bounds`.
fn fill(builder: PathBuilder, bounds: Bounds) -> Option<Plane> {
    let path = finish_path(builder)?;
    let mut plane = Plane::new(bounds)?;
    plane.mask.fill_path(&path, FillRule::Winding, true, Transform::identity());
    Some(plane)
}

// ---- Colours ---------------------------------------------------------------------------------

fn premultiplied(color: Color) -> [f32; 4] {
    let [r, g, b, a] = color.0;
    [(r * a) as f32, (g * a) as f32, (b * a) as f32, a as f32]
}

fn tinted(color: Color, tint: Option<Tint>) -> Color {
    let Some(tint) = tint else { return color };
    let mut mixed = color.0;
    for (channel, add) in mixed.iter_mut().zip(tint.add) {
        *channel = (*channel * tint.keep + add).clamp(0.0, 1.0);
    }
    Color(mixed)
}

/// The most opaque a paint gets.
fn strongest(paint: &Paint) -> f64 {
    match paint {
        Paint::Solid(color) => color.0[3],
        Paint::Gradient(gradient) => gradient.stops.iter().map(|(_, color)| color.0[3]).fold(0.0, f64::max),
    }
}

impl Shade {
    fn solid(color: Color, tint: Option<Tint>) -> Self {
        Self::Solid(premultiplied(tinted(color, tint)))
    }

    fn strongest(&self) -> f32 {
        match self {
            Self::Nothing => 0.0,
            Self::Solid(color) => color[3],
            Self::Ramp { colors, .. } => colors.iter().map(|color| color[3]).fold(0.0, f32::max),
        }
    }

    /// Calls `put` with the colour of every pixel of a row, from `x0` on.
    #[inline(always)]
    fn row(&self, x0: i32, y: i32, count: usize, mut put: impl FnMut(usize, [f32; 4])) {
        match self {
            Self::Nothing => (0..count).for_each(|index| put(index, [0.0; 4])),
            Self::Solid(color) => (0..count).for_each(|index| put(index, *color)),
            Self::Ramp { colors, across, down, from } => {
                let last = (RAMP - 1) as f64;
                let start = (from + (f64::from(y) + 0.5) * down + (f64::from(x0) + 0.5) * across) * last + 0.5;
                let step = across * last;
                for index in 0..count {
                    let at = (start + index as f64 * step).clamp(0.0, last) as usize;
                    put(index, colors[at]);
                }
            }
        }
    }
}

/// The colours of a gradient at evenly spaced places, premultiplied between the stops.
fn ramp_colors(gradient: &Gradient, tint: Option<Tint>) -> Vec<[f32; 4]> {
    let stops: Vec<(f64, [f64; 4])> = (gradient.stops.iter())
        .map(|(place, color)| {
            let [r, g, b, a] = tinted(*color, tint).0;
            (*place, [r * a, g * a, b * a, a])
        })
        .collect();
    let mut next = 0;
    (0..RAMP)
        .map(|index| {
            let at = index as f64 / (RAMP - 1) as f64;
            while next < stops.len() && stops[next].0 <= at {
                next += 1;
            }
            let color = match (next.checked_sub(1).map(|index| stops[index]), stops.get(next)) {
                (Some((from, a)), Some((to, b))) => {
                    let share = (at - from) / (to - from);
                    [0, 1, 2, 3].map(|channel| a[channel] + (b[channel] - a[channel]) * share)
                }
                (Some((_, color)), None) => color,
                (None, Some((_, color))) => *color,
                (None, None) => [0.0; 4],
            };
            color.map(|channel| channel as f32)
        })
        .collect()
}

// ---- Composing the text ----------------------------------------------------------------------

/// The opacity of the finished text, where something blurs it.
struct Silhouette {
    alpha: Option<Plane>,
    /// With the glow's spread around it.
    halo: Option<Plane>,
}

/// Four rows of colour channels, 0..255.
struct Row {
    channels: [Vec<f32>; 4],
}

impl Row {
    fn new(width: usize) -> Self {
        Self { channels: std::array::from_fn(|_| vec![0.0; width]) }
    }

    fn clear(&mut self) {
        self.channels.iter_mut().for_each(|channel| channel.fill(0.0));
    }
}

fn to_byte(value: f32) -> u8 {
    (value + 0.5) as u8
}

/// Adds up the shares of fill and strokes into the picture and the silhouette.
fn compose(
    out: &mut [u8],
    picture: Bounds,
    region: Bounds,
    levels: &[Drawn],
    halo: Option<&Drawn>,
    keep_alpha: bool,
    opacity: f32,
) -> Silhouette {
    let plane = |wanted: bool| wanted.then(|| Plane::new(region)).flatten();
    let mut silhouette = Silhouette { alpha: plane(keep_alpha), halo: plane(halo.is_some()) };
    if region.is_empty() {
        return silhouette;
    }
    let width = region.width();
    let shown = region.intersect(picture);
    let stride = picture.width() * 4;
    let (mut inside, mut cover) = (vec![0.0f32; width], vec![0.0f32; width]);
    let (mut sum, mut mix) = (Row::new(width), Row::new(width));
    let outer = levels.last().map_or(0.0, |level| level.strongest);
    for (row, y) in (region.y0..region.y1).enumerate() {
        sum.clear();
        inside.fill(0.0);
        for level in levels {
            cover.fill(0.0);
            match &level.shade {
                Some(shade) => {
                    join_coverage(&mut cover, &inside, level, region, y);
                    add_share(&mut sum, &cover, &inside, shade, region.x0, y);
                }
                None => {
                    mix_tiles(&mut mix, &mut cover, level, region, y);
                    add_mixed_share(&mut sum, &mut cover, &inside, &mix);
                }
            }
            std::mem::swap(&mut inside, &mut cover);
        }
        let [reds, greens, blues, alphas] = &sum.channels;
        if let Some(plane) = &mut silhouette.alpha {
            let target = &mut plane.mask.data_mut()[row * width..(row + 1) * width];
            for (byte, alpha) in target.iter_mut().zip(alphas) {
                *byte = to_byte(*alpha);
            }
        }
        if let (Some(level), Some(plane)) = (halo, &mut silhouette.halo) {
            cover.fill(0.0);
            join_coverage(&mut cover, &inside, level, region, y);
            let target = &mut plane.mask.data_mut()[row * width..(row + 1) * width];
            for (index, byte) in target.iter_mut().enumerate() {
                *byte = to_byte(alphas[index] + (cover[index] - inside[index]) * outer);
            }
        }
        // Text outside the picture is only drawn for what it casts into it.
        if shown.is_empty() || y < shown.y0 || y >= shown.y1 {
            continue;
        }
        let from = (shown.x0 - region.x0) as usize;
        let count = shown.width();
        let target = &mut out[y as usize * stride + shown.x0 as usize * 4..][..count * 4];
        let (reds, greens) = (&reds[from..from + count], &greens[from..from + count]);
        let (blues, alphas) = (&blues[from..from + count], &alphas[from..from + count]);
        for (index, pixel) in target.chunks_exact_mut(4).enumerate() {
            let alpha = to_byte(alphas[index] * opacity);
            if alpha > 0 {
                pixel.copy_from_slice(&[
                    to_byte(reds[index] * opacity).min(alpha),
                    to_byte(greens[index] * opacity).min(alpha),
                    to_byte(blues[index] * opacity).min(alpha),
                    alpha,
                ]);
            }
        }
    }
    silhouette
}

/// The part of a tile's row inside the region: where it starts there, and its coverage.
fn tile_row(tile: &Tile, region: Bounds, y: i32) -> Option<(usize, &[u8])> {
    // Tiles were cut to the region when they were drawn.
    Some(((tile.plane.bounds.x0 - region.x0) as usize, tile.plane.row(y)?))
}

/// The larger coverage of all tiles of a level, and never less than what lies inside it.
fn join_coverage(cover: &mut [f32], inside: &[f32], level: &Drawn, region: Bounds, y: i32) {
    for tile in &level.tiles {
        if let Some((from, row)) = tile_row(tile, region, y) {
            for (cover, &byte) in cover[from..from + row.len()].iter_mut().zip(row) {
                let value = f32::from(byte) * tile.opacity;
                *cover = if value > *cover { value } else { *cover };
            }
        }
    }
    for (cover, &inner) in cover.iter_mut().zip(inside) {
        *cover = if inner > *cover { inner } else { *cover };
    }
}

/// Adds the coverage a level has beyond what lies inside it, in its colours.
fn add_share(sum: &mut Row, cover: &[f32], inside: &[f32], shade: &Shade, x0: i32, y: i32) {
    match shade {
        Shade::Nothing => {}
        Shade::Solid(color) => {
            for (channel, value) in sum.channels.iter_mut().zip(color) {
                for ((sum, cover), inner) in channel.iter_mut().zip(cover).zip(inside) {
                    *sum += (cover - inner) * value;
                }
            }
        }
        Shade::Ramp { .. } => shade.row(x0, y, cover.len(), |index, color| {
            let share = cover[index] - inside[index];
            if share > 0.0 {
                for (channel, value) in sum.channels.iter_mut().zip(color) {
                    channel[index] += share * value;
                }
            }
        }),
    }
}

/// Joins tiles of different colours. `mix` gets each pixel's colour times its coverage: a later
/// tile covers as much of the earlier ones as it covers of the pixel, and where it covers less
/// than they did, they keep the rest.
fn mix_tiles(mix: &mut Row, cover: &mut [f32], level: &Drawn, region: Bounds, y: i32) {
    mix.clear();
    for tile in &level.tiles {
        let Some((from, row)) = tile_row(tile, region, y) else { continue };
        let draw = |index: usize, color: [f32; 4]| {
            let value = f32::from(row[index]) * tile.opacity;
            if value <= 0.0 {
                return;
            }
            let at = from + index;
            let before = cover[at];
            let after = before.max(value);
            let kept = if before > 0.0 { (after - value) / before } else { 0.0 };
            for (channel, add) in mix.channels.iter_mut().zip(color) {
                channel[at] = channel[at] * kept + add * value;
            }
            cover[at] = after;
        };
        tile.shade.row(tile.plane.bounds.x0, y, row.len(), draw);
    }
}

fn add_mixed_share(sum: &mut Row, cover: &mut [f32], inside: &[f32], mix: &Row) {
    for (channel, mix) in sum.channels.iter_mut().zip(&mix.channels) {
        for (index, sum) in channel.iter_mut().enumerate() {
            let share = cover[index] - inside[index];
            if share > 0.0 {
                *sum += mix[index] / cover[index] * share;
            }
        }
    }
    for (cover, &inner) in cover.iter_mut().zip(inside) {
        *cover = cover.max(inner);
    }
}

// ---- Plate, shadow and glow ------------------------------------------------------------------

enum Underlay {
    Sharp(Plane),
    Soft(Soft),
}

impl Underlay {
    fn bounds(&self) -> Bounds {
        match self {
            Self::Sharp(plane) => plane.bounds,
            Self::Soft(soft) => soft.bounds(),
        }
    }

    /// Coverage, 0..255, of the pixels from `x0` on in row `y`.
    fn row(&self, x0: i32, y: i32, target: &mut [f32], scratch: &mut Vec<f32>) -> bool {
        match self {
            Self::Sharp(plane) => {
                let Some(row) = plane.row(y) else { return false };
                target.fill(0.0);
                let from = (plane.bounds.x0 - x0) as usize;
                for (value, &byte) in target[from..from + row.len()].iter_mut().zip(row) {
                    *value = f32::from(byte);
                }
                true
            }
            Self::Soft(soft) => soft.row(x0, y, target, scratch),
        }
    }
}

/// Draws the underlays in order behind the text already in the picture, and applies the opacity of
/// the whole.
fn put_under(out: &mut [u8], picture: Bounds, touched: Bounds, under: &[(Underlay, [f32; 4])], opacity: f32) {
    let width = touched.width();
    let stride = picture.width() * 4;
    let (mut behind, mut cover, mut scratch) = (Row::new(width), vec![0.0f32; width], Vec::new());
    for y in touched.y0..touched.y1 {
        behind.clear();
        let mut any = false;
        for (underlay, color) in under {
            if !underlay.row(touched.x0, y, &mut cover, &mut scratch) {
                continue;
            }
            any = true;
            let alpha = color[3] / 255.0;
            for (channel, value) in behind.channels.iter_mut().zip(color) {
                for (behind, cover) in channel.iter_mut().zip(&cover) {
                    *behind = *behind * (1.0 - cover * alpha) + cover * value;
                }
            }
        }
        if !any && opacity >= 1.0 {
            continue;
        }
        let target = &mut out[y as usize * stride + touched.x0 as usize * 4..][..width * 4];
        let [reds, greens, blues, alphas] = &behind.channels;
        let (reds, greens, blues, alphas) = (&reds[..width], &greens[..width], &blues[..width], &alphas[..width]);
        for (index, pixel) in target.chunks_exact_mut(4).enumerate() {
            let rest = 1.0 - f32::from(pixel[3]) / 255.0;
            let over = |text: u8, behind: f32| to_byte((f32::from(text) + behind * rest) * opacity);
            let alpha = over(pixel[3], alphas[index]);
            pixel.copy_from_slice(&[
                over(pixel[0], reds[index]).min(alpha),
                over(pixel[1], greens[index]).min(alpha),
                over(pixel[2], blues[index]).min(alpha),
                alpha,
            ]);
        }
    }
}

/// A Gaussian along one axis as three box averages of the same width, with a partial weight at the
/// ends of the box so that every deviation can be met exactly ("extended box blur", Gwosdek et al.
/// 2011). A wide one runs on cells of several pixels, where it costs less and looks the same.
#[derive(Clone, Copy, Debug)]
struct BoxBlur {
    /// Pixels per cell, a power of two.
    cell: usize,
    /// Whole cells to either side, and the weight of the next one. None leaves the cells alone.
    kernel: Option<(usize, f32)>,
}

impl BoxBlur {
    fn new(deviation: f64) -> Self {
        let mut cell = 1usize;
        // At least three cells to a deviation: between such cells a straight line is within one
        // part in 255 of the curve.
        while deviation / (2 * cell) as f64 >= 3.0 {
            cell *= 2;
        }
        let size = cell as f64;
        // Averaging into cells and drawing lines between them blur a little themselves.
        let own = if cell > 1 { (size * size - 1.0) / 12.0 + size * size / 6.0 } else { 0.0 };
        let variance = (deviation * deviation - own) / (size * size) / 3.0;
        if variance < 1e-6 {
            return Self { cell, kernel: None };
        }
        let radius = (((12.0 * variance + 1.0).sqrt() - 1.0) / 2.0).floor();
        let weight = (2.0 * radius + 1.0) * (radius * (radius + 1.0) - 3.0 * variance)
            / (6.0 * (variance - (radius + 1.0) * (radius + 1.0)));
        Self { cell, kernel: Some((radius as usize, weight.clamp(0.0, 1.0) as f32)) }
    }

    /// Cells by which a shape grows on each side.
    fn margin(&self) -> usize {
        self.kernel.map_or(0, |(radius, _)| 3 * (radius + 1))
    }

    /// Pixels by which a shape grows on each side, and one cell for a shift by part of one.
    fn reach(&self) -> i32 {
        ((self.margin() + 1) * self.cell) as i32
    }
}

/// A blurred and shifted copy of a plane.
struct Soft {
    cells: Vec<f32>,
    columns: usize,
    rows: usize,
    /// Pixels per cell, and where the first cell starts in the output.
    cell: (usize, usize),
    origin: (f64, f64),
}

impl Soft {
    fn new(source: &Plane, (across, down): (BoxBlur, BoxBlur), shift: (f64, f64)) -> Self {
        let (margin_x, margin_y) = (across.margin(), down.margin());
        let (width, height) = (source.bounds.width(), source.bounds.height());
        let columns = width.div_ceil(across.cell) + 2 * margin_x;
        let rows = height.div_ceil(down.cell) + 2 * margin_y;
        let mut cells = vec![0.0f32; columns * rows];
        let share = 1.0 / (across.cell * down.cell) as f32;
        for (y, line) in source.mask.data().chunks_exact(width).enumerate() {
            let row = &mut cells[(margin_y + y / down.cell) * columns..][margin_x..columns - margin_x];
            if across.cell == 1 {
                for (cell, &byte) in row.iter_mut().zip(line) {
                    *cell += f32::from(byte) * share;
                }
            } else {
                for (cell, bytes) in row.iter_mut().zip(line.chunks(across.cell)) {
                    *cell += bytes.iter().map(|&byte| u32::from(byte)).sum::<u32>() as f32 * share;
                }
            }
        }
        if let Some(kernel) = down.kernel {
            blur_columns(&mut cells, columns, kernel);
        }
        if let Some(kernel) = across.kernel {
            let mut turned = transposed(&cells, columns, rows);
            blur_columns(&mut turned, rows, kernel);
            cells = transposed(&turned, rows, columns);
        }
        let origin = (
            f64::from(source.bounds.x0) - (margin_x * across.cell) as f64 + shift.0,
            f64::from(source.bounds.y0) - (margin_y * down.cell) as f64 + shift.1,
        );
        Self { cells, columns, rows, cell: (across.cell, down.cell), origin }
    }

    /// The same for an output with `times` as many pixels each way.
    fn enlarged(mut self, times: usize) -> Self {
        self.cell = (self.cell.0 * times, self.cell.1 * times);
        self.origin = (self.origin.0 * times as f64, self.origin.1 * times as f64);
        self
    }

    fn bounds(&self) -> Bounds {
        let (x, y) = self.origin;
        // Lines between cells run out half a cell beyond the last.
        let (cell_x, cell_y) = (self.cell.0 as f64, self.cell.1 as f64);
        Bounds::around(Rect::new(
            x - cell_x,
            y - cell_y,
            x + (self.columns + 1) as f64 * cell_x,
            y + (self.rows + 1) as f64 * cell_y,
        ))
    }

    fn row(&self, x0: i32, y: i32, target: &mut [f32], scratch: &mut Vec<f32>) -> bool {
        // Between the centres of two cells, the line from one to the other.
        let place = (f64::from(y) + 0.5 - self.origin.1) / self.cell.1 as f64 - 0.5;
        let upper = place.floor();
        if upper < -1.0 || upper >= self.rows as f64 {
            return false;
        }
        let share = (place - upper) as f32;
        let upper = upper as isize;
        let line = |row: isize| {
            let row = usize::try_from(row).ok().filter(|&row| row < self.rows)?;
            Some(&self.cells[row * self.columns..(row + 1) * self.columns])
        };
        // One empty cell on the left and two on the right, so that reading beyond is reading 0.
        scratch.clear();
        scratch.resize(self.columns + 3, 0.0);
        let middle = &mut scratch[1..=self.columns];
        for (row, weight) in [(upper, 1.0 - share), (upper + 1, share)] {
            if let (true, Some(cells)) = (weight > 0.0, line(row)) {
                for (value, cell) in middle.iter_mut().zip(cells) {
                    *value += cell * weight;
                }
            }
        }
        let size = self.cell.0;
        let start = (f64::from(x0) + 0.5 - self.origin.0) / size as f64 + 0.5;
        // The places repeat with every cell, shifted by one: work through them side by side.
        target.fill(0.0);
        for phase in 0..size.min(target.len()) {
            let place = start + phase as f64 / size as f64;
            let left = place.floor();
            let share = (place - left) as f32;
            let left = left as isize;
            // Pixels before the first cell and after the last stay 0.
            let skip = usize::try_from(-left).unwrap_or(0);
            let Some(cells) = scratch.get((left + skip as isize) as usize..) else { continue };
            let pixels = target[phase..].iter_mut().step_by(size).skip(skip);
            for (pixel, pair) in pixels.zip(cells.windows(2)) {
                *pixel = pair[0] + (pair[1] - pair[0]) * share;
            }
        }
        true
    }
}

/// Three box averages down every column, with nothing outside.
fn blur_columns(cells: &mut Vec<f32>, columns: usize, (radius, weight): (usize, f32)) {
    let rows = cells.len() / columns;
    let scale = 1.0 / ((2 * radius + 1) as f32 + 2.0 * weight);
    let blank = vec![0.0f32; columns];
    let mut target = vec![0.0f32; cells.len()];
    let mut sums = vec![0.0f32; columns];
    for _ in 0..3 {
        let line = |row: isize| -> &[f32] {
            match usize::try_from(row) {
                Ok(row) if row < rows => &cells[row * columns..(row + 1) * columns],
                _ => &blank,
            }
        };
        sums.fill(0.0);
        for row in 0..radius {
            for (sum, value) in sums.iter_mut().zip(line(row as isize)) {
                *sum += value;
            }
        }
        for (row, target) in target.chunks_exact_mut(columns).enumerate() {
            let row = row as isize;
            let (far, radius) = (radius as isize + 1, radius as isize);
            // The box gained `row + radius` and lost `row - far`, which is also its upper end.
            let (enters, above, below) = (line(row + radius), line(row - far), line(row + far));
            let inputs = enters.iter().zip(above).zip(below);
            for ((target, sum), ((enters, above), below)) in target.iter_mut().zip(&mut sums).zip(inputs) {
                *sum += enters - above;
                *target = (*sum + (above + below) * weight) * scale;
            }
        }
        std::mem::swap(cells, &mut target);
    }
}

fn transposed(cells: &[f32], columns: usize, rows: usize) -> Vec<f32> {
    const BLOCK: usize = 16;
    let mut turned = vec![0.0f32; cells.len()];
    for top in (0..rows).step_by(BLOCK) {
        for left in (0..columns).step_by(BLOCK) {
            for row in top..(top + BLOCK).min(rows) {
                for column in left..(left + BLOCK).min(columns) {
                    turned[column * rows + row] = cells[row * columns + column];
                }
            }
        }
    }
    turned
}
