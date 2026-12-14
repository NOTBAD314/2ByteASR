//! Text on a path: from a distance along the path to a place and a direction.
//!
//! The line keeps the advances it has when it is straight. A cluster sits where the middle of its
//! advance falls and turns as a whole, so a ligature stays in one piece.

use kurbo::{Affine, ParamCurve, ParamCurveDeriv, PathSeg, Point, Vec2};
use tb_vector::shapes::{self, Contour};
use tb_vector::trim::Measured;

use crate::frame::{Align, TextPath};

pub(crate) struct Track<'a> {
    measured: Measured<'a>,
    closed: bool,
    reverse: bool,
    perpendicular: bool,
    length: f64,
}

/// The path of a frame. None when it has no length to put text on.
pub(crate) fn contour(path: &TextPath) -> Option<Contour> {
    shapes::source_contour(&path.source).filter(|contour| !contour.segments.is_empty())
}

impl<'a> Track<'a> {
    pub fn new(path: &TextPath, contour: &'a Contour) -> Option<Self> {
        let measured = Measured::new(contour);
        let length = measured.length();
        (length > 0.0).then_some(Self {
            measured,
            closed: contour.closed,
            reverse: path.reverse,
            perpendicular: path.perpendicular,
            length,
        })
    }

    /// The matrix that moves the origin of a level glyph to `distance` on the path, turned to
    /// follow it if the text does. Open ends extend in the direction of their tangent.
    fn at(&self, distance: f64) -> Option<Affine> {
        let mut along = distance;
        if self.closed {
            along = along.rem_euclid(self.length);
        }
        if self.reverse {
            along = self.length - along;
        }
        let on_path = along.clamp(0.0, self.length);
        let (segment, t) = self.measured.locate(on_path)?;
        let mut direction = tangent(segment, t);
        let mut at = segment.eval(t).to_vec2();
        if along != on_path && direction.hypot() > 0.0 {
            at += direction.normalize() * (along - on_path);
        }
        let place = Affine::translate(at);
        if !self.perpendicular {
            return Some(place);
        }
        if self.reverse {
            direction = -direction;
        }
        Some(place * Affine::rotate(direction.atan2()))
    }
}

/// The direction of a segment, also where a handle of no length leaves it without a derivative.
fn tangent(segment: &PathSeg, t: f64) -> Vec2 {
    let slope = match *segment {
        PathSeg::Line(line) => line.p1 - line.p0,
        PathSeg::Quad(quad) => quad.deriv().eval(t).to_vec2(),
        PathSeg::Cubic(cubic) => cubic.deriv().eval(t).to_vec2(),
    };
    if slope.hypot() > 1e-6 {
        return slope;
    }
    let near = |t: f64| -> Point { segment.eval(t.clamp(0.0, 1.0)) };
    near(t + 1e-3) - near(t - 1e-3)
}

/// Where a line of clusters goes along the path.
pub(crate) struct Run {
    /// Distance along the path of the line's left end.
    pub start: f64,
    /// Added before each cluster after the first, to fill the path.
    pub spread: f64,
    /// On a closed path the text is shown for one round: from here to here plus the length.
    window: f64,
}

impl Run {
    /// `count` clusters that are `width` wide together.
    pub fn new(path: &TextPath, track: &Track, align: Align, width: f64, count: usize) -> Self {
        let room = track.length - path.first - path.last;
        // Once around, the last character is followed by the first, with a gap like the others.
        let gaps = if track.closed { count } else { count.saturating_sub(1) };
        let spread = if path.force && gaps > 0 { (room - width) / gaps as f64 } else { 0.0 };
        let filled = width + spread * count.saturating_sub(1) as f64;
        let start = path.offset
            + match align {
                Align::Start | Align::Justify => path.first,
                Align::Center => path.first + (room - filled) / 2.0,
                Align::End => path.first + room - filled,
            };
        let window = match align {
            Align::Start | Align::Justify => start,
            Align::Center => start + filled / 2.0 - track.length / 2.0,
            Align::End => start + filled - track.length,
        };
        Self { start, spread, window }
    }

    /// The matrix of a cluster whose advance is `advance` wide and starts at `distance`.
    pub fn place(&self, track: &Track, distance: f64, advance: f64) -> Option<Affine> {
        let middle = distance + advance / 2.0;
        if track.closed && !(self.window..self.window + track.length).contains(&middle) {
            return None;
        }
        Some(track.at(middle)? * Affine::translate((-advance / 2.0, 0.0)))
    }
}
