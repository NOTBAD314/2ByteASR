//! The fonts the application registered, and their glyphs as outlines.

use std::collections::HashMap;
use std::sync::{Arc, LazyLock, Mutex, MutexGuard};

use kurbo::{Affine, BezPath, Join, Rect, Shape, StrokeOpts};
use linebender_resource_handle::{Blob, FontData};
use serde_json::json;
use skrifa::instance::{LocationRef, NormalizedCoord, Size};
use skrifa::outline::{DrawSettings, OutlinePen};
use skrifa::string::StringId;
use skrifa::{FontRef, GlyphId, MetadataProvider};

use crate::frame::{Frame, MAX_KEY_BYTES};
use crate::{woff, Error};

/// One face, exactly as registered.
pub(crate) struct Face {
    pub font: FontData,
    /// What `register_font` answers.
    description: String,
}

#[derive(Default)]
struct Registry {
    faces: HashMap<String, Arc<Face>>,
}

static REGISTRY: LazyLock<Mutex<Registry>> = LazyLock::new(Mutex::default);

/// A lock that outlives a panic elsewhere: what it guards is only ever replaced whole.
pub(crate) fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn broken<T>(why: impl Into<String>) -> Result<T, Error> {
    Err(Error::Font(why.into()))
}

/// Registers a font (TTF, OTF, TTC, WOFF or WOFF2) under `key` and describes it as JSON:
/// `family`, `style`, `upem`, `weight` and `axes`.
///
/// A key that is taken keeps the face it has; only the description is returned.
pub fn register_font(key: &str, data: &[u8], index: u32) -> Result<String, Error> {
    if key.is_empty() || key.len() > MAX_KEY_BYTES {
        return broken(format!("key: expected 1 to {MAX_KEY_BYTES} bytes, found {}", key.len()));
    }
    if let Some(face) = lock(&REGISTRY).faces.get(key) {
        return Ok(face.description.clone());
    }
    let unpacked = woff::to_sfnt(data).map_err(Error::Font)?;
    let bytes: &[u8] = unpacked.as_deref().unwrap_or(data);
    let description = describe(bytes, index)?;
    let mut registry = lock(&REGISTRY);
    if let Some(face) = registry.faces.get(key) {
        return Ok(face.description.clone());
    }
    // Faces of one file (a collection, or a font under two keys) share its bytes.
    let shared = registry.faces.values().find(|face| face.font.data.data() == bytes).map(|face| face.font.data.clone());
    let blob = shared.unwrap_or_else(|| Blob::from(bytes.to_vec()));
    let (source, _) = blob.clone().into_raw_parts();
    if harfrust::Font::new(source, index).is_none() {
        return broken("the font's tables cannot be read");
    }
    let face = Face { font: FontData::new(blob, index), description: description.clone() };
    registry.faces.insert(key.to_owned(), Arc::new(face));
    Ok(description)
}

pub fn font_registered(key: &str) -> bool {
    lock(&REGISTRY).faces.contains_key(key)
}

/// WOFF and WOFF2 as TTF / OTF; a font that already is one comes back as None.
pub fn font_to_sfnt(data: &[u8]) -> Result<Option<Vec<u8>>, Error> {
    woff::to_sfnt(data).map_err(Error::Font)
}

fn describe(bytes: &[u8], index: u32) -> Result<String, Error> {
    let count = match skrifa::raw::FileRef::new(bytes) {
        Ok(skrifa::raw::FileRef::Collection(collection)) => collection.len(),
        Ok(skrifa::raw::FileRef::Font(_)) => 1,
        Err(error) => return broken(format!("the font cannot be read: {error}")),
    };
    if index >= count {
        return broken(format!("index: the file has {count} font(s), found index {index}"));
    }
    let font = match FontRef::from_index(bytes, index) {
        Ok(font) => font,
        Err(error) => return broken(format!("the font cannot be read: {error}")),
    };
    if font.outline_glyphs().format().is_none() {
        return broken("the font has no outlines (a bitmap font cannot be drawn at any size)");
    }
    if !font.charmap().has_map() {
        return broken("the font has no character map");
    }
    let upem = font.metrics(Size::unscaled(), LocationRef::default()).units_per_em;
    if upem == 0 {
        return broken("the font has no units per em");
    }
    let name = |ids: [StringId; 2]| -> String {
        ids.into_iter()
            .find_map(|id| font.localized_strings(id).english_or_first())
            .map(|string| string.chars().collect())
            .unwrap_or_default()
    };
    let axes: Vec<_> = font
        .axes()
        .iter()
        .map(|axis| {
            json!({"tag": axis.tag().to_string(), "min": axis.min_value(), "default": axis.default_value(), "max": axis.max_value()})
        })
        .collect();
    Ok(json!({
        "family": name([StringId::TYPOGRAPHIC_FAMILY_NAME, StringId::FAMILY_NAME]),
        "style": name([StringId::TYPOGRAPHIC_SUBFAMILY_NAME, StringId::SUBFAMILY_NAME]),
        "upem": upem,
        "weight": font.attributes().weight.value(),
        "axes": axes,
    })
    .to_string())
}

/// The faces a frame names, by key. A key nobody registered is an error naming its field.
pub(crate) fn resolve(frame: &Frame) -> Result<HashMap<&str, Arc<Face>>, Error> {
    let registry = lock(&REGISTRY);
    let mut faces = HashMap::new();
    for (at, key) in &frame.font_fields {
        let Some(face) = registry.faces.get(key) else {
            return Err(Error::Invalid(format!("{at}: no font is registered under {key:?}")));
        };
        faces.insert(key.as_str(), face.clone());
    }
    Ok(faces)
}

// ---- Glyphs ----------------------------------------------------------------------------------

/// Which glyph, of which font, at which place on the font's axes.
#[derive(Clone, PartialEq, Eq, Hash)]
struct GlyphKey {
    blob: u64,
    index: u32,
    glyph: u32,
    coords: Vec<i16>,
}

/// One glyph's outline, in ems, y down, from its origin on the baseline.
///
/// Filled nonzero; turned so that the inside winds [`RING_WINDING`], whichever way the font draws
/// its contours, because glyphs and stroke rings are filled together as one path.
pub(crate) struct Glyph {
    pub path: BezPath,
    /// None for a glyph without ink.
    pub ink: Option<Rect>,
    rings: Mutex<Vec<(RingKey, Arc<BezPath>)>>,
}

#[derive(Clone, Copy, PartialEq)]
struct RingKey {
    scale: (f64, f64),
    width: f64,
    join: Join,
    tolerance: f64,
}

/// Rings kept per glyph: a title uses one per stroke and a glow.
const MAX_RINGS: usize = 12;
/// Glyphs kept; an outline takes a few KiB.
const MAX_GLYPHS: usize = 8192;

/// The winding number inside the outlines kurbo's stroker makes.
pub(crate) const RING_WINDING: i32 = 1;

static GLYPHS: LazyLock<Mutex<HashMap<GlyphKey, Arc<Glyph>>>> = LazyLock::new(Mutex::default);

struct Pen {
    path: BezPath,
    scale: f64,
}

impl Pen {
    fn at(&self, x: f32, y: f32) -> (f64, f64) {
        (f64::from(x) * self.scale, -f64::from(y) * self.scale)
    }
}

impl OutlinePen for Pen {
    fn move_to(&mut self, x: f32, y: f32) {
        self.path.move_to(self.at(x, y));
    }

    fn line_to(&mut self, x: f32, y: f32) {
        self.path.line_to(self.at(x, y));
    }

    fn quad_to(&mut self, cx0: f32, cy0: f32, x: f32, y: f32) {
        self.path.quad_to(self.at(cx0, cy0), self.at(x, y));
    }

    fn curve_to(&mut self, cx0: f32, cy0: f32, cx1: f32, cy1: f32, x: f32, y: f32) {
        self.path.curve_to(self.at(cx0, cy0), self.at(cx1, cy1), self.at(x, y));
    }

    fn close(&mut self) {
        self.path.close_path();
    }
}

impl Glyph {
    fn new(path: BezPath) -> Self {
        let ink = path.bounding_box();
        let has_ink = !path.is_empty() && ink.width() > 0.0 && ink.height() > 0.0;
        let turned = path.area().signum() as i32 == -RING_WINDING;
        Self {
            path: if turned { path.reverse_subpaths() } else { path },
            ink: has_ink.then_some(ink),
            rings: Mutex::default(),
        }
    }

    /// The outline of a pen of `width` pixels drawn along this glyph at `scale` pixels per em.
    /// `tolerance` in pixels.
    pub fn ring(&self, scale: (f64, f64), width: f64, join: Join, tolerance: f64) -> Arc<BezPath> {
        let key = RingKey { scale, width, join, tolerance };
        let mut rings = lock(&self.rings);
        if let Some(found) = rings.iter().position(|(known, _)| *known == key) {
            let entry = rings.remove(found);
            let ring = entry.1.clone();
            rings.push(entry);
            return ring;
        }
        drop(rings);
        let outline = Affine::scale_non_uniform(scale.0, scale.1) * &self.path;
        let style = kurbo::Stroke::new(width).with_join(join).with_miter_limit(4.0).with_caps(kurbo::Cap::Round);
        let ring = Arc::new(kurbo::stroke(outline.iter(), &style, &StrokeOpts::default(), tolerance));
        rings = lock(&self.rings);
        if rings.len() >= MAX_RINGS {
            rings.remove(0);
        }
        rings.push((key, ring.clone()));
        ring
    }
}

/// Reads glyph outlines of one font at one place on its axes.
pub(crate) struct GlyphSource<'a> {
    font: &'a FontData,
    coords: Vec<i16>,
}

impl<'a> GlyphSource<'a> {
    pub fn new(font: &'a FontData, coords: Vec<i16>) -> Self {
        Self { font, coords }
    }

    pub fn glyph(&self, id: u32) -> Arc<Glyph> {
        let key = GlyphKey { blob: self.font.data.id(), index: self.font.index, glyph: id, coords: self.coords.clone() };
        if let Some(glyph) = lock(&GLYPHS).get(&key) {
            return glyph.clone();
        }
        let glyph = Arc::new(Glyph::new(self.outline(id)));
        let mut glyphs = lock(&GLYPHS);
        if glyphs.len() >= MAX_GLYPHS {
            glyphs.clear();
        }
        glyphs.entry(key).or_insert(glyph).clone()
    }

    /// A glyph the font describes wrongly is drawn as far as it could be read: one bad glyph must
    /// not take the whole title with it.
    fn outline(&self, id: u32) -> BezPath {
        let Ok(font) = FontRef::from_index(self.font.data.data(), self.font.index) else { return BezPath::new() };
        let coords: Vec<NormalizedCoord> = self.coords.iter().map(|&bits| NormalizedCoord::from_bits(bits)).collect();
        let upem = font.metrics(Size::unscaled(), LocationRef::default()).units_per_em;
        let mut pen = Pen { path: BezPath::new(), scale: 1.0 / f64::from(upem.max(1)) };
        if let Some(outline) = font.outline_glyphs().get(GlyphId::new(id)) {
            let _ = outline.draw(DrawSettings::unhinted(Size::unscaled(), LocationRef::new(&coords)), &mut pen);
        }
        pen.path
    }
}
