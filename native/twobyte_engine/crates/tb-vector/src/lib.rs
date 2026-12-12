//! Shape layers: one moment of a shape layer, described by the application as JSON, drawn into
//! pixels on the CPU.
//!
//! The application (`twobyteasr/timeline/content_shapes.py`) evaluates keyframes and hands over a
//! static description of one frame; this crate only draws it. Geometry is done with kurbo:
//! parametric shapes become paths (start point and direction as in Lottie / After Effects), then
//! the path operators (`operators`, with i_overlay for the boolean ones), trim, dashes and stroke expansion, all in layer pixels. tiny-skia only fills the finished
//! outlines, anti-aliased, source-over, after they are scaled to the output size.
//!
//! The frame format (all lengths in layer pixels, colours straight alpha 0..1):
//!
//! ```text
//! {"v": 1, "size": [W, H],
//!  "items": [{"paths": [PathSource, ...],
//!             "ops": [Operator, ...],
//!             "fill": null | {PAINT, "rule": "nonzero" | "evenodd"},
//!             "stroke": null | {PAINT, "width": w, "cap": "butt" | "round" | "square",
//!                               "join": "miter" | "round" | "bevel", "miter": 4.0,
//!                               "dash": [on, off, ...], "dash_offset": d},
//!             "trim": null | {"start": s, "end": e, "offset": turns,
//!                             "mode": "simultaneous" | "individual"},
//!             "feather": w}]}
//! PAINT is one of
//!  "color": [r,g,b,a]
//!  "gradient": {"type": "linear" | "radial", "stops": [[position 0..1, [r,g,b,a]], ...],
//!               "angle": degrees as in CSS (90 runs left to right), "box": null | [x, y, w, h]}
//!   over the box, or the bounds of the item's paths; a radial one fills a circle round its
//!   middle, half its longer side in radius
//! Operator, applied to the paths in order, before the trim:
//!  {"type": "repeater", "copies", "offset", "anchor": [x, y], "position": [x, y],
//!   "scale": [x, y] (1 is no change), "rotation" (degrees), "start_opacity", "end_opacity",
//!   "above": bool}
//!  {"type": "offset", "amount", "join", "miter", "copies"}
//!  {"type": "round", "radius"}
//!  {"type": "zigzag", "size", "ridges", "smooth": bool}
//!  {"type": "pucker", "amount": -1..1 (above 0 bulges)}
//!  {"type": "twist", "angle" (degrees), "center": [x, y]}
//!  {"type": "wiggle", "size", "detail", "speed", "correlation": 0..1, "phase" (degrees),
//!   "seed", "smooth": bool, "time" (seconds)}
//!  {"type": "merge", "mode": "merge" | "add" | "subtract" | "intersect" | "exclude"}
//! PathSource, each with an optional "reverse": true, and "part": true when it belongs to the
//! path before it (a hole in a letter):
//!  {"type": "path", "closed": bool, "pts": [[x, y, in_x, in_y, out_x, out_y], ...],
//!   "feather": [factor of the item's feather at each vertex, ...] (absent: 1 everywhere)}
//!  {"type": "rect", "cx", "cy", "w", "h", "r"}
//!  {"type": "ellipse", "cx", "cy", "rx", "ry"}
//!  {"type": "star", "cx", "cy", "points", "outer", "inner", "outer_round", "inner_round",
//!   "rotation" (degrees), "polygon": bool}
//! ```
//!
//! An item is drawn in at most [`MAX_COPIES`] copies; further ones are left out.
//!
//! The feather (`feather`) is a soft edge outside the finished outline, after the operators and the
//! trim: the fill and the stroke keep their full strength up to their own edge and fade to nothing
//! `w` layer pixels from it. A point of the finished outline takes the width of the nearest point
//! of the item's own paths, so a width set on a vertex stays with it through an operator or a trim.
//!
//! Items are painted in order, later on top; within an item the fill is painted first and the
//! stroke on top. Unknown fields are refused, so a misspelt key is an error rather than a default.
//!
//! Everything runs on the calling thread, without fused multiply-add or fast-math of its own,
//! so the same input gives the same bytes with the same build. Knows nothing about Python.
//!
//! The modules are public for `tb-text`, which reads path sources, measures paths, fills outlines
//! and converts pixels with the same code.

mod boolean;
mod coverage;
mod feather;
pub mod frame;
mod operators;
pub mod raster;
pub mod shapes;
pub mod trim;

#[cfg(test)]
mod feather_tests;
#[cfg(test)]
mod operator_tests;
#[cfg(test)]
mod tests;

use std::fmt;

pub use coverage::coverage;
pub use frame::MAX_FEATHER;
pub use operators::{MAX_COPIES, NAMES as OPERATORS};

/// Version of the frame description this crate reads (the `"v"` field).
pub const VERSION: u32 = 1;

/// Largest width or height of an output picture.
pub const MAX_SIDE: u32 = 16_384;

/// Largest number of pixels in an output picture (8192 x 8192, 256 MiB of pixels).
pub const MAX_PIXELS: u64 = 67_108_864;

/// How the output bytes are laid out. Rows run top to bottom, `width * 4` bytes per row.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Layout {
    /// B, G, R, A with straight (not premultiplied) alpha: Qt's `Format_ARGB32` on a
    /// little-endian machine, and the frame bytes the export hooks take.
    BgraStraight,
    /// R, G, B, A with premultiplied alpha: what tiny-skia draws natively.
    RgbaPremul,
}

impl Layout {
    pub const NAMES: [&'static str; 2] = ["bgra_straight", "rgba_premul"];

    pub fn from_name(name: &str) -> Option<Self> {
        match name {
            "bgra_straight" => Some(Self::BgraStraight),
            "rgba_premul" => Some(Self::RgbaPremul),
            _ => None,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::BgraStraight => "bgra_straight",
            Self::RgbaPremul => "rgba_premul",
        }
    }
}

/// Why a frame could not be drawn. The message names the item, path and field.
#[derive(Clone, Debug, PartialEq)]
pub enum Error {
    /// The text is not JSON.
    Json(String),
    /// The JSON does not describe a frame this crate can draw.
    Invalid(String),
    /// The output size is not allowed.
    Size(String),
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Json(message) => write!(f, "the shape frame is not valid JSON: {message}"),
            Self::Invalid(message) => write!(f, "invalid shape frame: {message}"),
            Self::Size(message) => write!(f, "invalid output size: {message}"),
        }
    }
}

impl std::error::Error for Error {}

/// Checks an output size against [`MAX_SIDE`] and [`MAX_PIXELS`].
pub fn check_size(width: u32, height: u32) -> Result<(), Error> {
    if width == 0 || height == 0 {
        return Err(Error::Size(format!("{width}x{height}: width and height must be at least 1")));
    }
    if width > MAX_SIDE || height > MAX_SIDE {
        return Err(Error::Size(format!("{width}x{height}: width and height must be at most {MAX_SIDE}")));
    }
    if u64::from(width) * u64::from(height) > MAX_PIXELS {
        return Err(Error::Size(format!("{width}x{height}: more than {MAX_PIXELS} pixels")));
    }
    Ok(())
}

/// Draws one frame of a shape layer into `width * height * 4` bytes laid out as `layout`.
///
/// The layer's `"size"` is stretched over the output, so the output scale may differ in x and y.
pub fn render(frame_json: &str, width: u32, height: u32, layout: Layout) -> Result<Vec<u8>, Error> {
    check_size(width, height)?;
    let frame = frame::parse(frame_json)?;
    let mut pixels = raster::draw(&frame, width, height)?;
    if layout == Layout::BgraStraight {
        raster::premultiplied_rgba_to_straight_bgra(&mut pixels);
    }
    Ok(pixels)
}

/// What the path operators make of each item, before its trim: JSON
/// `[[{"opacity": o, "regions": [[{"closed": bool, "pts": [[x, y, in_x, in_y, out_x, out_y], ...]},
/// ...], ...]}, ...], ...]`, per item its copies in painting order, per copy its paths, per path
/// its parts. For turning an operator's result into ordinary paths, and for tests.
pub fn outlines(frame_json: &str) -> Result<String, Error> {
    let frame = frame::parse(frame_json)?;
    let mut items = Vec::with_capacity(frame.items.len());
    for item in &frame.items {
        let rule = item.fill.as_ref().map_or(frame::Rule::NonZero, |fill| fill.rule);
        let copies = operators::apply(raster::regions(item), rule, &item.ops);
        let path = |contour: &shapes::Contour| serde_json::json!({"closed": contour.closed, "pts": shapes::rows(contour)});
        let copy = |&index: &usize| {
            let copy = &copies.list[index];
            let regions: Vec<Vec<serde_json::Value>> = copy.regions.iter().map(|region| region.iter().map(path).collect()).collect();
            serde_json::json!({"opacity": copy.opacity, "regions": regions})
        };
        items.push(copies.paint.iter().map(copy).collect::<Vec<_>>());
    }
    serde_json::to_string(&items).map_err(|error| Error::Invalid(error.to_string()))
}
