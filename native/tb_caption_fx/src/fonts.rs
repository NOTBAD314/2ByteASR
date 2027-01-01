//! Explicit SFNT files only. A face's shaping and outline share the same font
//! instance (including its variation coordinates). No OS font registration.

mod color;
mod files;
#[cfg(test)]
mod tests;

use files::{Catalog, Instance, Run};
use harfrust::{Buffer, BufferFlags, Direction, Feature, ShapeOptions, ShaperFont};
use skrifa::{DrawMemory, GlyphId, PathSink, ScalerFont, Tag};
use std::collections::HashMap;
use std::sync::Arc;
use tiny_skia::{FillRule, LineJoin, PathBuilder, Stroke, Transform};

const MAX_MASK_BYTES: usize = 32 << 20;
const MAX_GLYPHS: usize = 4096;

/// Unpremultiplied coverage. A transparent spacer still has an advance.
#[derive(Debug)]
pub struct Mask {
    pub id: u64,
    pub width: u32,
    pub height: u32,
    pub alpha: Vec<u8>,
    /// Premultiplied RGBA for intrinsic colors; effects use only alpha.
    pub rgba: Option<Vec<u8>>,
    /// Contribution of the text brush in a mixed CPAL / foreground glyph.
    pub foreground: Option<Vec<u8>>,
}

impl Mask {
    pub fn bytes(&self) -> usize {
        self.alpha.len()
            + self.rgba.as_ref().map_or(0, Vec::len)
            + self.foreground.as_ref().map_or(0, Vec::len)
    }
}

/// One visual run inside a logical paragraph. Context around style and font
/// boundaries is still available to joining and contextual substitutions.
pub struct Segment<'a> {
    pub line: &'a str,
    pub range: std::ops::Range<usize>,
    pub rtl: bool,
    pub independent_clusters: bool,
}

#[derive(Clone, Debug)]
pub struct Glyph {
    /// UTF-8 byte offset of the originating cluster in the input line.
    pub cluster: usize,
    /// Mask origin measured from the left baseline, positive down.
    pub x: f32,
    pub y: f32,
    pub advance: f32,
    pub mask: Arc<Mask>,
}

#[derive(Clone, Debug, Default)]
pub struct Shaped {
    pub width: f32,
    /// Nonnegative distances from the baseline.
    pub ascent: f32,
    pub descent: f32,
    pub glyphs: Vec<Glyph>,
}

pub struct Fonts {
    catalog: Catalog,
    masks: MaskCache,
}

impl Fonts {
    /// Use supplied fonts in order, plus the embedded regional flag fallback.
    pub fn new(dirs: &[String]) -> Result<Self, String> {
        Ok(Self {
            catalog: Catalog::new(dirs)?,
            masks: MaskCache::default(),
        })
    }

    /// Shape one left-to-right line. Keep graphemes together across fallback
    /// faces and shape adjacent clusters together to retain kerning and GSUB.
    #[cfg(test)]
    pub fn shape(
        &mut self,
        text: &str,
        family: &str,
        bold: bool,
        px: f32,
        spacing: f32,
    ) -> Result<Shaped, String> {
        self.shape_run(
            Segment {
                line: text,
                range: 0..text.len(),
                rtl: false,
                independent_clusters: false,
            },
            family,
            bold,
            px,
            spacing,
        )
    }

    pub fn shape_run(
        &mut self,
        segment: Segment<'_>,
        family: &str,
        bold: bool,
        px: f32,
        spacing: f32,
    ) -> Result<Shaped, String> {
        let Segment {
            line,
            range,
            rtl,
            independent_clusters,
        } = segment;
        let text = &line[range.clone()];
        if text.len() > 16384
            || family.len() > 1024
            || text.chars().any(char::is_control)
            || !(0.5..=1024.).contains(&px)
            || !(-1024.0..=1024.0).contains(&spacing)
        {
            return Err("invalid caption line, font size or spacing".into());
        }
        let runs = self.catalog.runs(text, family, bold)?;
        let mut out = Shaped::default();
        let mut buffer = Buffer::new();
        let tracking = [
            Feature::new(Tag::new(b"liga"), 0, ..),
            Feature::new(Tag::new(b"clig"), 0, ..),
        ];
        let mut bytes = 0;
        let mut indices: Vec<_> = (0..runs.len()).collect();
        if rtl {
            indices.reverse();
        }
        for i in indices {
            let &Run {
                face,
                script,
                start,
                text_only,
                emoji,
            } = &runs[i];
            let end = runs.get(i + 1).map_or(text.len(), |run| run.start);
            let Instance {
                font,
                variant_bold,
                synthetic,
            } = self.catalog.instance(face, bold)?;
            let scale = px / f32::from(font.units_per_em().max(1));
            let scaler = ScalerFont::unhinted(font.clone(), Some(px));
            let metrics = scaler
                .metrics()
                .h_line()
                .ok_or("font has no line metrics")?;
            out.ascent = out.ascent.max(metrics.ascender);
            out.descent = out.descent.max(-metrics.descender);
            buffer.clear();
            buffer.set_flags(BufferFlags::REMOVE_DEFAULT_IGNORABLES);
            buffer.push_str(&text[start..end]);
            buffer.set_pre_context(&line[..range.start + start]);
            buffer.set_post_context(&line[range.start + end..]);
            buffer.set_script(Some(script));
            buffer.set_direction(if rtl {
                Direction::RightToLeft
            } else {
                Direction::LeftToRight
            });
            buffer.guess_segment_properties();
            let features = if emoji || (spacing == 0.0 && !independent_clusters) {
                &[][..]
            } else {
                &tracking[..]
            };
            harfrust::shape(
                &ShaperFont::new(&font),
                &mut buffer,
                ShapeOptions::new().features(features),
            )
            .map_err(|e| format!("caption shaping failed: {e:?}"))?;
            if out.glyphs.len() + buffer.glyph_infos().len() > MAX_GLYPHS {
                return Err("caption line too long".into());
            }
            for (info, pos) in buffer.glyph_infos().iter().zip(buffer.glyph_positions()) {
                let cluster = start + info.cluster as usize;
                if info.glyph_id == 0
                    || info.glyph_id > 0x00ff_ffff
                    || cluster >= end
                    || !text.is_char_boundary(cluster)
                {
                    return Err("font returned an unmapped caption glyph".into());
                }
                let key = MaskKey {
                    face,
                    glyph: info.glyph_id,
                    px: px.to_bits(),
                    bold: variant_bold,
                    text_only,
                };
                let bitmap = self.masks.get(key, &scaler, synthetic)?;
                if bitmap.mask.alpha == [0] && !text[cluster..].starts_with(char::is_whitespace) {
                    return Err(format!("no caption outline at byte {cluster}"));
                }
                bytes += bitmap.mask.bytes();
                if bytes > MAX_MASK_BYTES {
                    return Err("caption line exceeds glyph memory budget".into());
                }
                if let Some(prev) = out.glyphs.last_mut().filter(|prev| prev.cluster != cluster) {
                    prev.advance += spacing;
                    out.width += spacing;
                }
                let advance = pos.x_advance as f32 * scale;
                out.glyphs.push(Glyph {
                    cluster,
                    x: out.width + pos.x_offset as f32 * scale + bitmap.left,
                    y: bitmap.top - pos.y_offset as f32 * scale,
                    advance,
                    mask: bitmap.mask.clone(),
                });
                out.width += advance;
            }
        }
        Ok(out)
    }
}

#[derive(Clone, Copy, Hash, PartialEq, Eq)]
struct MaskKey {
    face: usize,
    glyph: u32,
    px: u32,
    bold: bool,
    text_only: bool,
}

struct Bitmap {
    mask: Arc<Mask>,
    left: f32,
    top: f32,
}

#[derive(Default)]
struct MaskCache {
    bytes: usize,
    items: HashMap<MaskKey, Bitmap>,
}

impl MaskCache {
    fn get(
        &mut self,
        key: MaskKey,
        scaler: &ScalerFont,
        synthetic: bool,
    ) -> Result<&Bitmap, String> {
        if !self.items.contains_key(&key) {
            // Stable even if the CPU cache is cleared before a GPU atlas:
            // 9 face bits including the flag fallback, 24 glyph bits,
            // 29 bits for [0.5, 1024] px, bold and text presentation.
            let id = (key.face as u64) << 55
                | u64::from(key.glyph) << 31
                | u64::from(key.px - 0.5_f32.to_bits()) << 2
                | u64::from(key.text_only) << 1
                | u64::from(key.bold);
            let glyph = GlyphId::new(key.glyph);
            let bitmap = if key.text_only {
                outline(scaler, glyph, id, synthetic)?
            } else {
                raster(scaler, glyph, id, synthetic)?
            };
            let cost = bitmap.mask.bytes();
            if self.bytes + cost > MAX_MASK_BYTES || self.items.len() >= MAX_GLYPHS {
                // Live layouts retain their masks through Arc.
                self.items.clear();
                self.bytes = 0;
            }
            self.bytes += cost;
            self.items.insert(key, bitmap);
        }
        self.items
            .get(&key)
            .ok_or_else(|| "missing rasterized glyph".into())
    }
}

#[derive(Default)]
struct Pen(PathBuilder);
impl PathSink for Pen {
    fn move_to(&mut self, x: f32, y: f32) {
        self.0.move_to(x, -y);
    }
    fn line_to(&mut self, x: f32, y: f32) {
        self.0.line_to(x, -y);
    }
    fn quad_to(&mut self, cx: f32, cy: f32, x: f32, y: f32) {
        self.0.quad_to(cx, -cy, x, -y);
    }
    fn curve_to(&mut self, x0: f32, y0: f32, x1: f32, y1: f32, x: f32, y: f32) {
        self.0.cubic_to(x0, -y0, x1, -y1, x, -y);
    }
    fn close(&mut self) {
        self.0.close();
    }
}

fn raster(scaler: &ScalerFont, glyph: GlyphId, id: u64, synthetic: bool) -> Result<Bitmap, String> {
    if let Some(pixels) = color::raster(scaler, glyph, id)? {
        return Ok(pixels);
    }
    outline(scaler, glyph, id, synthetic)
}

fn outline(
    scaler: &ScalerFont,
    glyph: GlyphId,
    id: u64,
    synthetic: bool,
) -> Result<Bitmap, String> {
    let outline = scaler
        .outline(glyph)
        .ok_or("no outline or supported glyph strike")?;
    let mut pen = Pen::default();
    outline
        .draw(DrawMemory::Scratch, &mut pen)
        .map_err(|e| format!("invalid caption outline: {e}"))?;
    let Some(path) = pen.0.finish() else {
        return Ok(Bitmap {
            left: 0.,
            top: 0.,
            mask: Arc::new(Mask {
                id,
                width: 1,
                height: 1,
                alpha: vec![0],
                rgba: None,
                foreground: None,
            }),
        });
    };
    let stroke = if synthetic {
        scaler.ppem().unwrap_or_default() / 28.
    } else {
        0.
    };
    let bounds = path.bounds();
    let left = (bounds.left() - stroke * 0.5).floor();
    let top = (bounds.top() - stroke * 0.5).floor();
    let width = ((bounds.right() + stroke * 0.5).ceil() - left) as u32;
    let height = ((bounds.bottom() + stroke * 0.5).ceil() - top) as u32;
    if width > 2048 || height > 2048 {
        return Err("caption glyph bounds too large".into());
    }
    let mut mask = tiny_skia::Mask::new(width, height).ok_or("invalid caption glyph bounds")?;
    let transform = Transform::from_translate(-left, -top);
    mask.fill_path(&path, FillRule::Winding, true, transform);
    if stroke > 0.0 {
        let style = Stroke {
            width: stroke,
            line_join: LineJoin::Round,
            ..Default::default()
        };
        if let Some(ring) = path.stroke(&style, 1.) {
            mask.fill_path(&ring, FillRule::Winding, true, transform);
        }
    }
    Ok(Bitmap {
        left,
        top,
        mask: Arc::new(Mask {
            id,
            width,
            height,
            alpha: mask.data().to_vec(),
            rgba: None,
            foreground: None,
        }),
    })
}

#[cfg(test)]
pub(crate) fn test_palette_mask(scaler: &ScalerFont, glyph: GlyphId) -> Arc<Mask> {
    raster(scaler, glyph, 71, false).unwrap().mask
}
