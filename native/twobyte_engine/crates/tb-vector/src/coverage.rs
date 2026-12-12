//! The bare coverage of a filled outline, for layers that blend by rules of their own (tb-paint's
//! ink strokes): the same rasteriser as shapes and text, without a colour.

use kurbo::{Affine, BezPath};
use tiny_skia::{FillRule, Mask, PathBuilder, Transform};

use crate::raster::{finish_path, push_outline};

/// How much of each pixel `outline` (nonzero) covers, 0..=255, for the `side` x `side` pixels whose
/// top left corner is `(x, y)`; `None` when it covers none of them.
///
/// Coordinates lose their last digits when they are moved to the block, so a caller that wants the
/// same bytes every time asks for the same blocks. Curves come out a little differently in a block the
/// outline reaches past than in one that holds all of it; straight lines do not.
pub fn coverage(outline: &BezPath, x: i32, y: i32, side: u32) -> Option<Vec<u8>> {
    let mut builder = PathBuilder::with_capacity(outline.elements().len(), outline.elements().len() * 3);
    push_outline(&mut builder, outline, Affine::translate((-f64::from(x), -f64::from(y))));
    let path = finish_path(builder)?;
    let (bounds, edge) = (path.bounds(), side as f32);
    if bounds.right() <= 0.0 || bounds.bottom() <= 0.0 || bounds.left() >= edge || bounds.top() >= edge {
        return None;
    }
    let mut mask = Mask::new(side, side)?;
    mask.fill_path(&path, FillRule::Winding, true, Transform::identity());
    mask.data().iter().any(|value| *value != 0).then(|| mask.data().to_vec())
}
