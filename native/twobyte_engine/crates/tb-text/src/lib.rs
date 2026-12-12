//! Text layers: one moment of a text layer, described by the application as JSON, laid out and
//! drawn into pixels on the CPU.
//!
//! The application evaluates keyframes and hands over a static description of one frame. Fonts
//! come only as bytes through [`register_font`]: nothing here looks at the fonts of the system, so
//! the same frame gives the same picture on every machine. A font key stands for exactly the face
//! it was registered with, whatever else is registered and in whatever order.
//!
//! From text to pixels: Parley's engine crate finds graphemes, bidi levels and break opportunities
//! (ICU4X) and shapes with HarfRust; `layout` breaks lines, squeezes punctuation and places
//! clusters, the smallest pieces of text that can move on their own (a ligature is one); `select`
//! gives every cluster its share of each animator; `place` turns that into a matrix, an opacity and
//! a colour per cluster, on a path if there is one (`follow`); `paint` fills the outlines (skrifa,
//! unhinted) with tiny-skia and composites plate, shadow, glow, strokes and fill. Animators never
//! reshape the text.
//!
//! Vertical text (`para.dir`) goes the same way, along columns instead of lines: `layout` works on
//! distances along the line, `vertical` says which characters stand upright and shapes those, and
//! `place` puts the columns side by side from right to left.
//!
//! The frame format is in `docs/exec-plans/`, plan "motion-workbench-m2", and `frame.rs` reads it.
//! All lengths are layer pixels, colours straight alpha 0..1, positions in the text code points.
//! Unknown fields are refused, so a misspelt key is an error rather than a default.
//!
//! Everything runs on the calling thread, without fused multiply-add or fast-math of its own.
//! Caches only save work: a picture never depends on what was drawn before. Knows nothing about
//! Python.

mod follow;
mod fonts;
mod frame;
mod layout;
mod paint;
mod place;
mod select;
mod vertical;
mod woff;

#[cfg(test)]
mod tests;

use std::fmt;

pub use fonts::{font_registered, font_to_sfnt, register_font};
pub use tb_vector::{check_size, Layout as PixelLayout, MAX_SIDE};

/// Version of the frame description this crate reads (the `"v"` field).
pub const VERSION: u32 = 1;

/// Changes whenever the same frame may give another picture, for caches of finished pictures.
pub const TEXT_VERSION: &str = "1";

/// Why something could not be done. The message names the field.
#[derive(Clone, Debug, PartialEq)]
pub enum Error {
    /// The text is not JSON.
    Json(String),
    /// The JSON does not describe a frame this crate can draw.
    Invalid(String),
    /// The output size is not allowed.
    Size(String),
    /// The bytes are not a font this crate can use, or the key is not a key.
    Font(String),
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Json(message) => write!(f, "the text frame is not valid JSON: {message}"),
            Self::Invalid(message) => write!(f, "invalid text frame: {message}"),
            Self::Size(message) => write!(f, "invalid output size: {message}"),
            Self::Font(message) => write!(f, "invalid font: {message}"),
        }
    }
}

impl std::error::Error for Error {}

impl From<tb_vector::Error> for Error {
    fn from(error: tb_vector::Error) -> Self {
        match error {
            tb_vector::Error::Json(message) => Self::Json(message),
            tb_vector::Error::Invalid(message) => Self::Invalid(message),
            tb_vector::Error::Size(message) => Self::Size(message),
        }
    }
}

/// Draws one frame of a text layer into `width * height * 4` bytes laid out as `pixels`.
///
/// The layer's `"size"` is stretched over the output, so the output scale may differ in x and y.
pub fn render(frame_json: &str, width: u32, height: u32, pixels: PixelLayout) -> Result<Vec<u8>, Error> {
    check_size(width, height)?;
    let frame = frame::parse(frame_json)?;
    let layout = layout::of(&frame)?;
    let scene = place::animated(&frame, &layout);
    paint::draw(&frame, &layout, &scene, width, height, pixels)
}

/// The layout of a frame without its animators, as JSON.
pub fn layout_json(frame_json: &str) -> Result<String, Error> {
    let frame = frame::parse(frame_json)?;
    let layout = layout::of(&frame)?;
    Ok(place::layout_json(&frame, &layout, &place::resting(&frame, &layout)))
}

/// The outline of every cluster of a frame without its animators, strokes and shadows, as JSON, with
/// the boxes a gradient runs across: `"block"` and `"lines"` for the whole text and for every line,
/// and for a cluster its `"box"`, turned by `"turn"` degrees around its middle (on a path).
pub fn outline_json(frame_json: &str) -> Result<String, Error> {
    let frame = frame::parse(frame_json)?;
    let layout = layout::of(&frame)?;
    Ok(place::outline_json(&frame, &layout, &place::resting(&frame, &layout)))
}
