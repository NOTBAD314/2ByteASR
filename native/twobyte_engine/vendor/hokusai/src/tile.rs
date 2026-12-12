//! 64×64 RGBA fix15 tile — matches libmypaint's tiling so brush math, tile
//! traversal order, and rounding behaviour can be made bit-identical.

pub const TILE_SIZE: usize = 64;

/// `[y][x][rgba]` in fix15 (premultiplied alpha).
pub type TilePixels = [[[u16; 4]; TILE_SIZE]; TILE_SIZE];
