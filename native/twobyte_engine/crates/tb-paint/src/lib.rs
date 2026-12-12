//! Paint layers: pen strokes, stored as data, drawn into pixels on the CPU.
//!
//! The application (`twobyteasr/timeline/content_paint.py`) keeps the strokes, decides which of them
//! show at a moment and how far each has been drawn; this crate paints them. Three kinds of stroke:
//!
//! - **ink**: an outline whose width follows the pressure, with pointed ends when asked for (a port
//!   of perfect-freehand, see `ink`), filled by the rasteriser that fills shape layers;
//! - **brush**: dabs along the line, described by a MyPaint brush file (hokusai, a Rust port of
//!   libmypaint's engine, in `vendor/hokusai`); one whose file says so smudges: it takes colour up
//!   from the layer below it and carries it along (see `smudge`);
//! - **clone**: a brush or a plain round tip that copies another picture, moved by an offset, instead
//!   of painting a colour (see `clone`). The application registers that picture and names it in the
//!   frame.
//!
//! A stroke is registered once under a key the application chooses (a hash of its JSON) and named in
//! frames by that key. All lengths are layer pixels, all times milliseconds.
//!
//! ```text
//! stroke  {"v": 1, "tool": "ink" | "brush" | "clone", "color": "#rrggbb", "size": diameter, "opacity": 0..1,
//!          "blend": "normal" | "erase" | "lock_alpha", "buildup": false, "seed": 0,
//!          "brush": "<key>",                                 brush; clone: the tip, or
//!          "hardness": 0.5,                                  clone: a round tip
//!          "offset": [dx * 64, dy * 64],                     clone: from here to the source's pixel
//!          "ink": {"thinning": 0.5, "smoothing": 0.5, "streamline": 0.5,
//!                  "taper_in": 0, "taper_out": 0},           ink only
//!          "samples": [[x * 64, y * 64, pressure * 1024, tilt_x, tilt_y, rotation, dt_ms], ...]}
//! frame   {"v": 1, "size": [W, H], "strokes": [Part, ...]}          bottom first
//! Part    "<key>"                                      all of it
//!         {"key": "<key>", "until": ms}                what had been drawn that long after it was begun
//!         {"key": "<key>", "start": 0..1, "end": 0..1} from one fraction of its length to another
//!         a clone stamp also has "source": "<key of a picture>"
//! onion   {"v": 1, "size": [W, H], "skins": [{"strokes": [...], "opacity": 0..1,
//!                                             "tint": [r, g, b, amount]}, ...]}    bottom first
//! record  {"filter": "none" | "one_euro" | "string", "min_cutoff": Hz, "beta", "d_cutoff": Hz,
//!          "length": px, "catch_up": true, "pressure": "device" | "simulate"}
//! ```
//!
//! **Wash and build-up.** Normally a stroke is painted by itself and put on the layer as a whole, so
//! going over the same place in one stroke does not get past its `opacity`. With `buildup` every dab
//! goes straight onto the layer.
//!
//! **The same picture every time.** Integers for pixels, `libm` for functions, no fused multiply-add,
//! random numbers from (seed, dab number). The first part of a stroke is drawn exactly as it was when
//! the pen had got that far, and a stroke being drawn (`Session`) has the bytes of the stored one.
//! What is cached (see `layer`) only saves time.
//!
//! Everything runs on the calling thread. Knows nothing about Python.

mod blend;
mod clone;
mod frame;
mod ink;
mod json;
mod layer;
mod live;
mod output;
mod plan;
mod record;
mod smudge;
mod store;
mod stroke;

#[cfg(test)]
mod tests;
#[cfg(test)]
mod tests_sources;

use std::fmt;

pub use live::Session;
pub use plan::Rect;
pub use record::PenEvent;
pub use store::Stats;

use blend::{Blend, SIDE, blank, blend_tile, fixed};
use frame::Frame;
use layer::{Layer, Tiles};
use store::Store;
use stroke::{Preset, Stroke, Style};

/// Version of the JSON this crate reads (the `"v"` field).
pub const FORMAT: u32 = 1;

/// Changes whenever the same JSON gives other pixels than before.
pub const VERSION: &str = "1";

/// What has been added since, without changing a picture there was before.
pub const FEATURES: [&str; 2] = ["smudge", "clone"];

/// Largest side and number of pixels of a layer and of a picture, as for shape layers.
pub const MAX_SIDE: u32 = tb_vector::MAX_SIDE;
/// Largest brush diameter.
pub const MAX_BRUSH_SIZE: f64 = 2000.0;
/// Most samples of a stroke: over half an hour with a 100 Hz pen.
pub const MAX_SAMPLES: usize = 200_000;
/// Most strokes of a frame.
pub const MAX_STROKES: usize = 50_000;
/// Longest key in bytes.
pub const MAX_KEY: usize = 200;
/// Most dabs of a stroke, and most (dab, tile) pairs: a stroke that wants more ends there.
pub(crate) const MAX_DABS: u32 = 400_000;
pub(crate) const MAX_DAB_TILES: usize = 4_000_000;

/// Memory for the pictures clone stamps copy from.
pub const MAX_PICTURE_BYTES: usize = 1 << 30;

/// Memory for painted tiles unless [`Painter::set_budget`] says otherwise.
pub const DEFAULT_BUDGET: usize = 192 << 20;

/// How the output bytes are laid out. Rows run top to bottom, `width * 4` bytes per row.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Layout {
    /// B, G, R, A with straight alpha: Qt's `Format_ARGB32`, and the export's frame bytes.
    BgraStraight,
    /// R, G, B, A with premultiplied alpha.
    RgbaPremul,
    /// B, G, R, A with premultiplied alpha: Qt's `Format_ARGB32_Premultiplied`, the one it paints
    /// fastest; meant for the stroke being drawn.
    BgraPremul,
}

impl Layout {
    pub const NAMES: [&'static str; 3] = ["bgra_straight", "rgba_premul", "bgra_premul"];

    pub fn from_name(name: &str) -> Option<Self> {
        match name {
            "bgra_straight" => Some(Self::BgraStraight),
            "rgba_premul" => Some(Self::RgbaPremul),
            "bgra_premul" => Some(Self::BgraPremul),
            _ => None,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::BgraStraight => "bgra_straight",
            Self::RgbaPremul => "rgba_premul",
            Self::BgraPremul => "bgra_premul",
        }
    }
}

/// Why something could not be drawn. The message names the field.
#[derive(Clone, Debug, PartialEq)]
pub enum Error {
    /// The text is not JSON.
    Json(String),
    /// The JSON does not describe something this crate can draw.
    Invalid(String),
    /// The size is not allowed.
    Size(String),
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Json(message) => write!(f, "not valid JSON: {message}"),
            Self::Invalid(message) => write!(f, "invalid paint data: {message}"),
            Self::Size(message) => write!(f, "{message}"),
        }
    }
}

impl std::error::Error for Error {}

pub(crate) fn check_size(width: u32, height: u32) -> Result<(), Error> {
    tb_vector::check_size(width, height).map_err(|why| Error::Size(why.to_string()))
}

/// Registered brushes and strokes, and what has been painted of them.
pub struct Painter {
    store: Store,
}

impl Default for Painter {
    fn default() -> Self {
        Self { store: Store::new(DEFAULT_BUDGET) }
    }
}

impl Painter {
    /// Registers a MyPaint brush file (`.myb`). Returns JSON: `{"size": the brush's own diameter,
    /// "ignored": [settings it has that are not painted]}`. A key that is taken keeps its brush.
    pub fn register_brush(&self, key: &str, myb: &str) -> Result<String, Error> {
        store::check_key(key)?;
        if let Some(known) = self.store.brush(key) {
            return Ok(known.info.clone());
        }
        Ok(self.store.add_brush(key, Preset::parse(myb)?).info.clone())
    }

    pub fn has_brush(&self, key: &str) -> bool {
        self.store.brush(key).is_some()
    }

    /// Registers a stroke. Returns JSON: `{"duration_ms", "length", "bounds": [x0, y0, x1, y1],
    /// "dabs"}`; `bounds` is where it can have pixels. A key that is taken keeps its stroke.
    pub fn register_stroke(&self, key: &str, stroke: &str) -> Result<String, Error> {
        store::check_key(key)?;
        let stroke = match self.store.stroke(key) {
            Some(known) => known,
            None => self.store.add_stroke(key, Stroke::parse(stroke, |key| self.store.brush(key))?),
        };
        let plan = self.store.plan(&stroke);
        let Rect { x0, y0, x1, y1 } = if plan.bounds.is_empty() { Rect { x0: 0, y0: 0, x1: 0, y1: 0 } } else { plan.bounds };
        let dabs = match &plan.marks {
            plan::Marks::Dabs(dabs) => dabs.list.len(),
            plan::Marks::Ink(_) => 0,
        };
        Ok(serde_json::json!({
            "duration_ms": plan.duration(),
            "length": plan.length(),
            "bounds": [x0, y0, x1, y1],
            "dabs": dabs,
        })
        .to_string())
    }

    pub fn has_stroke(&self, key: &str) -> bool {
        self.store.stroke(key).is_some()
    }

    /// Paints a frame into `width * height * 4` bytes; the layer is stretched over the picture.
    pub fn render(&self, frame: &str, width: u32, height: u32, layout: Layout) -> Result<Vec<u8>, Error> {
        check_size(width, height)?;
        let frame = Frame::parse(frame, &self.store)?;
        let tiles = Layer::new(&frame, &self.store).paint();
        Ok(picture(&tiles, (frame.width, frame.height), (width, height), layout))
    }

    /// Paints neighbouring drawings over each other, each tinted and faded.
    pub fn render_onion(&self, skins: &str, width: u32, height: u32, layout: Layout) -> Result<Vec<u8>, Error> {
        check_size(width, height)?;
        let (layer_width, layer_height, skins) = frame::parse_onion(skins, &self.store)?;
        let mut all = Layer::new(&Frame { width: layer_width, height: layer_height, strokes: Vec::new() }, &self.store).paint();
        for skin in &skins {
            let opacity = fixed(skin.opacity);
            let amount = fixed(skin.tint[3]);
            let tint = [skin.tint[0], skin.tint[1], skin.tint[2]].map(fixed);
            let one = Layer::new(&skin.frame, &self.store).paint();
            for (below, tile) in all.tiles.iter_mut().zip(one.tiles) {
                let Some(tile) = tile else { continue };
                let mut tile = Box::new(*tile);
                if amount > 0 {
                    for pixel in tile.iter_mut().flatten() {
                        let alpha = u32::from(pixel[3]);
                        for (channel, tint) in tint.iter().enumerate() {
                            let to = tint * alpha / blend::ONE;
                            pixel[channel] = ((u32::from(pixel[channel]) * (blend::ONE - amount) + to * amount) / blend::ONE) as u16;
                        }
                    }
                }
                let mut under = below.take().map_or_else(blank, |below| Box::new(*below));
                blend_tile(&mut under, &tile, opacity, Blend::Normal);
                *below = Some(std::sync::Arc::from(under));
            }
        }
        Ok(picture(&all, (layer_width, layer_height), (width, height), layout))
    }

    /// Registers a picture clone stamps copy from: `width * height * 4` bytes, B, G, R, A with
    /// straight alpha. A key that is taken keeps its picture.
    pub fn register_picture(&self, key: &str, width: u32, height: u32, data: Vec<u8>) -> Result<(), Error> {
        store::check_key(key)?;
        self.store.add_picture(key, width, height, data)
    }

    pub fn has_picture(&self, key: &str) -> bool {
        self.store.picture(key).is_some()
    }

    /// Forgets pictures (all without `keys`); returns how many there were.
    pub fn forget_pictures(&self, keys: Option<&[String]>) -> usize {
        self.store.forget_pictures(keys)
    }

    /// Starts drawing a stroke over `base` (a frame). `stroke` is a stroke's JSON without `samples`,
    /// `record` says how pen events become samples; a clone stamp needs the key of its `source`.
    pub fn begin(&self, stroke: &str, record: &str, base: &str, source: Option<&str>, layout: Layout) -> Result<Session, Error> {
        let style = Style::parse(stroke, |key| self.store.brush(key))?;
        let source = match (&style.tool, source) {
            (stroke::Tool::Clone(_), None) => return Err(json::invalid("stroke", "a clone stamp needs a source")),
            (stroke::Tool::Clone(_), Some(key)) => Some(frame::picture(key, "stroke", &self.store)?),
            _ => None,
        };
        let recorder = record::Recorder::parse(record, style.size)?;
        let frame = Frame::parse(base, &self.store)?;
        Ok(Session::new(style, source, recorder, &frame, &self.store, layout))
    }

    /// Forgets strokes (all without `keys`); a frame that names one afterwards is refused. Returns
    /// how many there were.
    pub fn forget(&self, keys: Option<&[String]>) -> usize {
        self.store.forget(keys)
    }

    /// How many bytes painted tiles may take. Drops those kept so far.
    pub fn set_budget(&self, bytes: usize) {
        self.store.set_budget(bytes);
    }

    pub fn stats(&self) -> Stats {
        self.store.stats()
    }
}

fn picture(tiles: &Tiles, from: (u32, u32), to: (u32, u32), layout: Layout) -> Vec<u8> {
    debug_assert_eq!(tiles.columns, (from.0 as i32 + SIDE - 1) / SIDE);
    if from == to { output::same_size(tiles, to.0, to.1, layout) } else { output::scaled(tiles, from, to, layout) }
}
