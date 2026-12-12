//! What the stroke engine hands out: one [`Dab`] at a time.
//!
//! 2ByteASR: upstream's `TiledSurface` also lends tiles and reads colours back; the application only
//! needs the dabs and keeps its own tiles, so the trait is down to handing those over.

use crate::color::RgbaF32;
use crate::smudge::Smudge;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Dab {
    pub x: f32,
    pub y: f32,
    pub radius: f32,
    pub color: RgbaF32, // straight alpha at this boundary
    pub opaque: f32,
    pub hardness: f32,
    pub alpha_eraser: f32,
    pub aspect_ratio: f32,
    pub angle: f32, // degrees
    pub lock_alpha: f32,
    /// How much of the dab mixes like pigment (`paint_mode`); only smudging brushes use it here.
    pub paint: f32,
    /// How far into its event the dab was drawn, 0..1 (2ByteASR).
    pub event_fraction: f32,
}

pub trait TiledSurface {
    /// Takes one dab; returns whether any pixel was modified.
    fn draw_dab(&mut self, dab: &Dab) -> bool;

    /// Takes one dab of a brush that smudges. Its colour and `alpha_eraser` are not final yet: they
    /// come from the canvas, see [`crate::smudge::Bucket::load`]. The stroke engine itself never
    /// needs to know them, so a stroke can be planned before there is a canvas (2ByteASR).
    fn smudge_dab(&mut self, dab: &Dab, smudge: &Smudge) -> bool;
}
