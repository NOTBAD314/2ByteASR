//! Native color glyphs are rasterized once, in glyph space. Keep premultiplied
//! RGBA for the face and the same coverage for outline, shadow and glow.
mod gradient;

use super::{Bitmap, Mask, Pen};
use sk::{FillRule, Pixmap, Transform};
use skrifa::font::glyph::{
    bitmap::{BitmapGlyph, Origin, Pixels},
    color::{Brush, Color, ColorGlyph, ColorStop, ColorVersion, CompositeMode, Extend, PaintSink},
};
use skrifa::raw::types::{BoundingBox, Matrix, Point};
use skrifa::{DrawMemory, GlyphId, ScalerFont};
use std::cell::Cell;
use std::sync::Arc;
use tiny_skia as sk;

const MAX_SIDE: u32 = 2048;

pub(super) fn raster(
    scaler: &ScalerFont,
    glyph: GlyphId,
    id: u64,
) -> Result<Option<Bitmap>, String> {
    let font = scaler.font();
    let size = scaler.ppem().ok_or("missing caption size")?;
    let scale = size / font.units_per_em().max(1) as f32;
    let colors = font.color_glyphs();
    if let Some(layered) = colors.get(glyph) {
        // Preserve the v0 palette fallback for fonts that also provide a
        // complex v1 graph. Never paint only a prefix of an unsupported graph.
        let result = paint(scaler, &layered, scale, id);
        if result.is_ok() || layered.version() == ColorVersion::V0 {
            return result.map(Some);
        }
        if let Some(plain) = colors.get_with_version(glyph, ColorVersion::V0) {
            return paint(scaler, &plain, scale, id).map(Some);
        }
        return result.map(Some);
    }
    if let Some(strike) = font.bitmap_strikes().select_bitmap(glyph, Some(size)) {
        return bitmap(strike, scale, size, id).map(Some);
    }
    Ok(None)
}

fn image(w: u32, h: u32) -> Result<Pixmap, String> {
    if w > MAX_SIDE || h > MAX_SIDE {
        return Err("oversize color glyph".into());
    }
    Pixmap::new(w, h).ok_or_else(|| "invalid color glyph dimensions".into())
}

fn finish(pixels: Pixmap, left: f32, top: f32, id: u64, color: bool) -> Result<Bitmap, String> {
    let (width, height) = (pixels.width(), pixels.height());
    let alpha: Vec<_> = pixels.pixels().iter().map(|p| p.alpha()).collect();
    if alpha.iter().all(|&a| a == 0) {
        return Err("empty color caption glyph".into());
    }
    Ok(Bitmap {
        left,
        top,
        mask: Arc::new(Mask {
            id,
            width,
            height,
            alpha,
            rgba: color.then(|| pixels.take()),
            foreground: None,
        }),
    })
}

fn bitmap(g: BitmapGlyph<'_>, scale: f32, px: f32, id: u64) -> Result<Bitmap, String> {
    let (w, h) = (g.width(), g.height());
    if !(1..=MAX_SIDE).contains(&w) || !(1..=MAX_SIDE).contains(&h) {
        return Err("invalid strike size".into());
    }
    let source = match g.pixels() {
        Pixels::Png(bytes) => {
            // Check the actual IHDR before decoder allocation. A CBDT strike's
            // metrics and its embedded image can disagree in a malformed font.
            if bytes.get(16..20) != Some(&w.to_be_bytes())
                || bytes.get(20..24) != Some(&h.to_be_bytes())
            {
                return Err("caption bitmap dimensions disagree".into());
            }
            Pixmap::decode_png(bytes).map_err(|e| format!("caption PNG: {e}"))?
        }
        Pixels::Bgra(data) => {
            let mut src = image(w, h)?;
            for (dst, bgra) in src
                .data_mut()
                .as_chunks_mut::<4>()
                .0
                .iter_mut()
                .zip(data.data().as_chunks::<4>().0)
            {
                let [b, g, r, a] = *bgra;
                dst.copy_from_slice(&[r.min(a), g.min(a), b.min(a), a]);
            }
            src
        }
        Pixels::Mask(data) => {
            let mut src = image(w, h)?;
            for (dst, a) in src
                .data_mut()
                .as_chunks_mut::<4>()
                .0
                .iter_mut()
                .zip(data.pixels())
            {
                dst.fill(a);
            }
            src
        }
    };
    let sx = px / g.ppem_x() as f32;
    let sy = px / g.ppem_y() as f32;
    let left = g.x_bearing() as f32 * scale + g.inner_x_bearing() as f32 * sx;
    let top = -g.y_bearing() as f32 * scale
        - g.inner_y_bearing() as f32 * sy
        - if g.origin() == Origin::BottomLeft {
            h as f32 * sy
        } else {
            0.
        };
    let width = (w as f32 * sx).round().max(1.) as u32;
    let height = (h as f32 * sy).round().max(1.) as u32;
    let dest = if (w, h) == (width, height) {
        source
    } else {
        let mut dest = image(width, height)?;
        dest.draw_pixmap(
            0,
            0,
            source.as_ref(),
            &sk::PixmapPaint {
                quality: sk::FilterQuality::Bilinear,
                ..Default::default()
            },
            Transform::from_scale(width as f32 / w as f32, height as f32 / h as f32),
            None,
        );
        dest
    };
    finish(dest, left, top, id, !matches!(g.pixels(), Pixels::Mask(_)))
}

pub(super) fn paint(
    scaler: &ScalerFont,
    glyph: &ColorGlyph<'_>,
    scale: f32,
    id: u64,
) -> Result<Bitmap, String> {
    let ext = glyph
        .extents()
        .map_err(|e| format!("invalid COLR bounds: {e}"))?;
    let left = (ext.x_bearing * scale).floor();
    let top = (-ext.y_bearing * scale).floor();
    let w = (((ext.x_bearing + ext.width) * scale).ceil() - left) as u32;
    let h = ((-(ext.y_bearing - ext.height) * scale).ceil() - top) as u32;
    let mut sink = Painter {
        font: ScalerFont::unhinted(scaler.font().clone(), None),
        palette: scaler
            .font()
            .palettes()
            .get(0)
            .ok_or("missing CPAL")?
            .colors(),
        canvas: image(w, h)?,
        transform: Transform::from_row(scale, 0., 0., scale, -left, -top),
        transforms: vec![],
        clips: vec![],
        layers: vec![],
        failure: None,
        budget: 1024,
        foreground: 0,
        used_foreground: Cell::new(false),
        nonlinear: false,
    };
    glyph
        .paint(&mut sink)
        .map_err(|e| format!("COLR paint failed: {e}"))?;
    if let Some(error) = sink.failure {
        return Err(error.into());
    }
    if !sink.used_foreground.get() {
        return finish(sink.canvas, left, top, id, true);
    }
    if sink.nonlinear {
        return Err("nonlinear COLR foreground blend".into());
    }
    // Source-over and the other Porter-Duff operations are affine in the
    // foreground RGB when the glyph's coverage is fixed. Recover its weight
    // once at atlas admission. Per-frame gradients and animated text colors
    // stay on the GPU. Never bake a particular paint into the glyph key.
    let black = std::mem::replace(&mut sink.canvas, image(w, h)?);
    sink.foreground = 255;
    sink.budget = 1024;
    glyph
        .paint(&mut sink)
        .map_err(|e| format!("COLR foreground failed: {e}"))?;
    if let Some(error) = sink.failure {
        return Err(error.into());
    }
    let mut weight = Vec::with_capacity(black.pixels().len());
    let mut only_foreground = true;
    for (a, b) in black
        .data()
        .as_chunks::<4>()
        .0
        .iter()
        .zip(sink.canvas.data().as_chunks::<4>().0)
    {
        let diff = [0, 1, 2].map(|i| b[i] as i32 - a[i] as i32);
        if a[3] != b[3] || diff.iter().any(|v| *v < -1 || (*v - diff[0]).abs() > 2) {
            return Err("unsupported COLR foreground response".into());
        }
        let k = ((diff.iter().sum::<i32>() + 1) / 3).clamp(0, i32::from(a[3])) as u8;
        only_foreground &= a[..3] == [0; 3] && k == a[3];
        weight.push(k);
    }
    let mut result = finish(black, left, top, id, !only_foreground)?;
    if !only_foreground {
        Arc::get_mut(&mut result.mask).unwrap().foreground = Some(weight);
    }
    Ok(result)
}

struct Painter<'a> {
    font: ScalerFont,
    palette: &'a [Color],
    canvas: Pixmap,
    transform: Transform,
    transforms: Vec<Transform>,
    clips: Vec<sk::Mask>,
    layers: Vec<(Pixmap, sk::BlendMode)>,
    failure: Option<&'static str>,
    budget: usize,
    foreground: u8,
    used_foreground: Cell<bool>,
    nonlinear: bool,
}

fn point(p: Point<f32>) -> sk::Point {
    sk::Point::from_xy(p.x, -p.y)
}

fn matrix(m: Matrix<f32>) -> Transform {
    // The outline sink converts Y upwards in the font to Y down on screen.
    Transform::from_row(m.xx, -m.yx, -m.xy, m.yy, m.dx, -m.dy)
}

fn spread(extend: Extend) -> Option<sk::SpreadMode> {
    Some(match extend {
        Extend::Pad => sk::SpreadMode::Pad,
        Extend::Repeat => sk::SpreadMode::Repeat,
        Extend::Reflect => sk::SpreadMode::Reflect,
        _ => return None,
    })
}

fn blend(mode: CompositeMode) -> Option<sk::BlendMode> {
    use CompositeMode::*;
    use sk::BlendMode as B;
    Some(match mode {
        Clear => B::Clear,
        Src => B::Source,
        Dest => B::Destination,
        SrcOver => B::SourceOver,
        DestOver => B::DestinationOver,
        SrcIn => B::SourceIn,
        DestIn => B::DestinationIn,
        SrcOut => B::SourceOut,
        DestOut => B::DestinationOut,
        SrcAtop => B::SourceAtop,
        DestAtop => B::DestinationAtop,
        Xor => B::Xor,
        Plus => B::Plus,
        Screen => B::Screen,
        Overlay => B::Overlay,
        Darken => B::Darken,
        Lighten => B::Lighten,
        ColorDodge => B::ColorDodge,
        ColorBurn => B::ColorBurn,
        HardLight => B::HardLight,
        SoftLight => B::SoftLight,
        Difference => B::Difference,
        Exclusion => B::Exclusion,
        Multiply => B::Multiply,
        HslHue => B::Hue,
        HslSaturation => B::Saturation,
        HslColor => B::Color,
        HslLuminosity => B::Luminosity,
        _ => return None,
    })
}

impl Painter<'_> {
    fn reserve(&mut self) -> bool {
        if self.failure.is_some() {
            return false;
        }
        if self.budget == 0
            || (self.layers.len() * 4 + self.clips.len() + 8) * self.canvas.pixels().len()
                > 48 << 20
        {
            self.failure = Some("COLR glyph exceeds layer budget");
            return false;
        }
        self.budget -= 1;
        true
    }

    fn color(&self, index: u16, opacity: f32) -> Option<sk::Color> {
        let [r, g, b, a] = if index == 0xffff {
            self.used_foreground.set(true);
            [self.foreground, self.foreground, self.foreground, 255]
        } else {
            let c = self.palette.get(index as usize)?;
            [c.red, c.green, c.blue, c.alpha]
        };
        Some(sk::Color::from_rgba8(
            r,
            g,
            b,
            (a as f32 * opacity.clamp(0., 1.)).round() as u8,
        ))
    }

    fn stops(&self, stops: &[ColorStop], start: f32, end: f32) -> Option<Vec<sk::GradientStop>> {
        if stops.is_empty() || stops.len() > 256 {
            return None;
        }
        let mut colors = stops
            .iter()
            .map(|s| {
                let color = self.color(s.palette_index, s.alpha)?;
                Some(sk::GradientStop::new(
                    start + (end - start) * s.offset,
                    color,
                ))
            })
            .collect::<Option<Vec<_>>>()?;
        if start > end {
            colors.reverse();
        }
        Some(colors)
    }

    fn shader(&self, brush: Brush<'_>, tf: Transform) -> Option<sk::Shader<'static>> {
        match brush {
            Brush::Solid {
                palette_index,
                alpha,
            } => Some(sk::Shader::SolidColor(self.color(palette_index, alpha)?)),
            Brush::LinearGradient {
                p0,
                p1,
                color_stops,
                extend,
            } => sk::LinearGradient::new(
                point(p0),
                point(p1),
                self.stops(color_stops, 0., 1.)?,
                spread(extend)?,
                tf,
            ),
            Brush::RadialGradient {
                c0,
                r0,
                c1,
                r1,
                color_stops,
                extend,
            } => {
                // Extrapolate the moving centre to radius zero. Remap stops
                // into the visible interval of the cone.
                if r0 == r1 || r0.min(r1) < 0. || (r0.min(r1) > 0. && extend != Extend::Pad) {
                    return None;
                }
                let outer = r0.max(r1);
                let mut zero = point(c0);
                zero.x -= (c1.x - c0.x) * r0 / (r1 - r0);
                zero.y += (c1.y - c0.y) * r0 / (r1 - r0);
                sk::RadialGradient::new(
                    zero,
                    point(if r0 > r1 { c0 } else { c1 }),
                    outer,
                    self.stops(color_stops, r0 / outer, r1 / outer)?,
                    spread(extend)?,
                    tf,
                )
            }
            Brush::SweepGradient { .. } => None,
        }
    }

    fn outline(&self, glyph: GlyphId) -> Option<sk::Path> {
        let mut pen = Pen::default();
        self.font
            .outline(glyph)?
            .draw(DrawMemory::Scratch, &mut pen)
            .ok()?;
        pen.0.finish()
    }

    fn clip(&mut self, path: Option<sk::Path>) {
        if !self.reserve() {
            return;
        }
        let mut mask = if let Some(old) = self.clips.last() {
            old.clone()
        } else {
            sk::Mask::new(self.canvas.width(), self.canvas.height()).unwrap()
        };
        if let Some(path) = path {
            if self.clips.is_empty() {
                mask.fill_path(&path, FillRule::Winding, true, self.transform);
            } else {
                mask.intersect_path(&path, FillRule::Winding, true, self.transform);
            }
        } else {
            mask.clear();
        }
        self.clips.push(mask);
    }
}

impl PaintSink for Painter<'_> {
    fn push_transform(&mut self, m: Matrix<f32>) {
        self.transforms.push(self.transform);
        self.transform = self.transform.pre_concat(matrix(m));
    }
    fn pop_transform(&mut self) {
        if let Some(m) = self.transforms.pop() {
            self.transform = m;
        }
    }
    fn push_clip_glyph(&mut self, glyph: GlyphId) {
        self.clip(self.outline(glyph));
    }
    fn push_clip_box(&mut self, b: BoundingBox<f32>) {
        self.clip(
            sk::Rect::from_ltrb(b.x_min, -b.y_max, b.x_max, -b.y_min)
                .map(sk::PathBuilder::from_rect),
        );
    }
    fn pop_clip(&mut self) {
        self.clips.pop();
    }
    fn fill(&mut self, brush: Brush<'_>) {
        if !self.reserve() {
            return;
        }
        let Some(shader) = self.shader(brush.clone(), self.transform) else {
            if self.gradient(brush, self.transform).is_none() {
                self.failure = Some("invalid COLR brush");
            }
            return;
        };
        let rect = sk::Rect::from_xywh(
            0.,
            0.,
            self.canvas.width() as f32,
            self.canvas.height() as f32,
        )
        .unwrap();
        self.canvas.fill_rect(
            rect,
            &sk::Paint {
                shader,
                ..Default::default()
            },
            Transform::identity(),
            self.clips.last(),
        );
    }
    fn fill_glyph(
        &mut self,
        glyph: GlyphId,
        brush_transform: Option<Matrix<f32>>,
        brush: Brush<'_>,
    ) {
        if !self.reserve() {
            return;
        }
        let Some(path) = self.outline(glyph) else {
            return;
        };
        // tiny-skia transforms both path and shader by the canvas transform.
        let tf = brush_transform.map(matrix).unwrap_or_default();
        let Some(shader) = self.shader(brush.clone(), tf) else {
            self.clip(Some(path));
            if self
                .gradient(brush, self.transform.pre_concat(tf))
                .is_none()
            {
                self.failure = Some("invalid COLR glyph brush");
            }
            self.pop_clip();
            return;
        };
        self.canvas.fill_path(
            &path,
            &sk::Paint {
                shader,
                ..Default::default()
            },
            FillRule::Winding,
            self.transform,
            self.clips.last(),
        );
    }
    fn push_layer(&mut self, mode: CompositeMode) {
        if !self.reserve() {
            return;
        }
        self.nonlinear |= mode as u8 > CompositeMode::Xor as u8;
        let Some(mode) = blend(mode) else {
            self.failure = Some("invalid COLR composite mode");
            return;
        };
        let blank = Pixmap::new(self.canvas.width(), self.canvas.height()).unwrap();
        self.layers
            .push((std::mem::replace(&mut self.canvas, blank), mode));
    }
    fn pop_layer(&mut self) {
        if let Some((mut previous, blend_mode)) = self.layers.pop() {
            previous.draw_pixmap(
                0,
                0,
                self.canvas.as_ref(),
                &sk::PixmapPaint {
                    blend_mode,
                    ..Default::default()
                },
                Transform::identity(),
                None,
            );
            self.canvas = previous;
        }
    }
}
