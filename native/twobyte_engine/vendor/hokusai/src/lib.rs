//! Pure Rust brush engine inspired by libmypaint: brush settings and inputs, the stroke engine that
//! turns pen events into dabs, and libmypaint's fixed-point dab painting.
//!
//! A trimmed copy of <https://github.com/reearth/hokusai> kept inside 2ByteASR; ../README.md says
//! which commit and what differs.

#![allow(clippy::all)]

pub mod brush;
pub mod brushmodes;
pub mod color;
pub mod evaluator;
pub mod fix15;
pub mod input;
pub mod mapping;
pub mod math;
pub mod myb;
pub mod rng;
pub mod setting;
pub mod smudge;
pub mod spectral;
pub mod state;
pub mod stroke;
pub mod surface;
pub mod tile;

pub use brush::Brush;
pub use input::{BrushInput, NUM_INPUTS};
pub use mapping::{InputMapping, SettingValue};
pub use setting::{BrushSetting, NUM_SETTINGS};
pub use smudge::{Bucket, Canvas, Smudge};
pub use state::BrushState;
pub use surface::{Dab, TiledSurface};
pub use tile::{TilePixels, TILE_SIZE};
