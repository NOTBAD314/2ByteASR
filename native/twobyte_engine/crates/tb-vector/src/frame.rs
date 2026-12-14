//! Reading the frame JSON into checked values.
//!
//! The JSON is walked by hand rather than derived so that every refusal says where it happened,
//! for example `items[2].paths[0].pts[5]: expected 6 numbers, found 4`.

use std::fmt::Display;

use kurbo::{Cap, Join};
use serde_json::{Map, Value};

use crate::operators::{self, Operator};
use crate::{Error, VERSION};

/// Largest magnitude accepted for any number. Far beyond any real layer, small enough that the
/// geometry never overflows to infinity.
pub const MAX_ABS: f64 = 1e7;

/// Widest feather, in layer pixels.
pub const MAX_FEATHER: f64 = 2000.0;

/// Smallest layer width or height.
pub const MIN_LAYER_SIDE: f64 = 0.01;

/// Most points of a star or polygon.
pub(crate) const MAX_STAR_POINTS: f64 = 1000.0;

/// Most colours of a gradient.
pub(crate) const MAX_STOPS: usize = 64;

#[derive(Debug)]
pub(crate) struct Frame {
    /// Layer pixel size; it is stretched over the output picture.
    pub width: f64,
    pub height: f64,
    pub items: Vec<Item>,
    pub shift: (f64, f64),
}

#[derive(Debug)]
pub(crate) struct Item {
    pub stroke_first: bool,
    pub paths: Vec<Source>,
    pub fill: Option<Fill>,
    pub stroke: Option<Stroke>,
    pub trim: Option<Trim>,
    /// Applied to the paths in order, before the trim.
    pub ops: Vec<Operator>,
    /// Width of the soft edge outside what the item draws; 0 is none.
    pub feather: f64,
    /// For each of `paths`, how much of the feather its vertices have (1 is all of it); empty is 1
    /// all along.
    pub factors: Vec<Vec<f64>>,
}

/// Straight alpha, 0..1.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Color(pub [f64; 4]);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Rule {
    NonZero,
    EvenOdd,
}

#[derive(Debug, Clone)]
pub(crate) enum Paint {
    Solid(Color),
    Gradient(Gradient),
}

#[derive(Debug, Clone)]
pub(crate) struct Gradient {
    pub radial: bool,
    /// Positions 0..1, never going back, with the colour there.
    pub stops: Vec<(f64, Color)>,
    /// Degrees as in CSS: 0 runs up, 90 to the right. Nothing to a radial gradient.
    pub angle: f64,
    /// `[x, y, w, h]` it spans; None for the bounds of the item's own paths.
    pub span: Option<[f64; 4]>,
}

#[derive(Debug)]
pub(crate) struct Fill {
    pub paint: Paint,
    pub rule: Rule,
}

#[derive(Debug)]
pub(crate) struct Stroke {
    pub paint: Paint,
    pub width: f64,
    pub cap: Cap,
    pub join: Join,
    pub miter: f64,
    pub dash: Vec<f64>,
    pub dash_offset: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum TrimMode {
    /// Every path is trimmed on its own length.
    Simultaneous,
    /// The item's paths are one continuous length, in order.
    Individual,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Trim {
    pub start: f64,
    pub end: f64,
    /// In turns: 1 is a whole lap.
    pub offset: f64,
    pub mode: TrimMode,
}

/// One path source of an item.
#[derive(Debug, Clone)]
pub struct Source {
    pub shape: Shape,
    pub reverse: bool,
    /// Belongs to the source before it, as a hole or another piece of one path: boolean
    /// operations and Pucker & Bloat take them together.
    pub part: bool,
}

#[derive(Debug, Clone)]
pub enum Shape {
    /// Vertices `[x, y, in_x, in_y, out_x, out_y]`, handles as absolute positions.
    Path { closed: bool, pts: Vec<[f64; 6]> },
    Rect { cx: f64, cy: f64, w: f64, h: f64, r: f64 },
    Ellipse { cx: f64, cy: f64, rx: f64, ry: f64 },
    Star(Star),
}

#[derive(Debug, Clone, Copy)]
pub struct Star {
    pub cx: f64,
    pub cy: f64,
    pub points: u32,
    pub outer: f64,
    pub inner: f64,
    pub outer_round: f64,
    pub inner_round: f64,
    /// Degrees, clockwise on screen.
    pub rotation: f64,
    pub polygon: bool,
}

/// The refusal of the value found at `at`.
pub fn invalid(at: &str, what: impl Display) -> Error {
    Error::Invalid(format!("{at}: {what}"))
}

/// What a JSON value is, for messages.
pub fn kind(value: &Value) -> &'static str {
    match value {
        Value::Null => "null",
        Value::Bool(_) => "a boolean",
        Value::Number(_) => "a number",
        Value::String(_) => "a string",
        Value::Array(_) => "an array",
        Value::Object(_) => "an object",
    }
}

/// An object with no fields but `allowed`.
pub fn object<'a>(value: &'a Value, at: &str, allowed: &[&str]) -> Result<&'a Map<String, Value>, Error> {
    let map = value.as_object().ok_or_else(|| invalid(at, format!("expected an object, found {}", kind(value))))?;
    if let Some(key) = map.keys().find(|key| !allowed.contains(&key.as_str())) {
        return Err(invalid(at, format!("unknown field {key:?} (known: {})", allowed.join(", "))));
    }
    Ok(map)
}

pub fn array<'a>(value: &'a Value, at: &str) -> Result<&'a [Value], Error> {
    value
        .as_array()
        .map(Vec::as_slice)
        .ok_or_else(|| invalid(at, format!("expected an array, found {}", kind(value))))
}

pub fn as_number(value: &Value, at: &str) -> Result<f64, Error> {
    let number = value.as_f64().ok_or_else(|| invalid(at, format!("expected a number, found {}", kind(value))))?;
    if !number.is_finite() || number.abs() > MAX_ABS {
        return Err(invalid(at, format!("{number} is out of range (at most {MAX_ABS:e} in magnitude)")));
    }
    Ok(number)
}

/// A number field; `default` is used when the key is absent.
pub fn number(map: &Map<String, Value>, key: &str, at: &str, default: Option<f64>) -> Result<f64, Error> {
    match (map.get(key), default) {
        (Some(value), _) => as_number(value, &format!("{at}.{key}")),
        (None, Some(default)) => Ok(default),
        (None, None) => Err(invalid(at, format!("missing field {key:?}"))),
    }
}

pub fn non_negative(map: &Map<String, Value>, key: &str, at: &str, default: Option<f64>) -> Result<f64, Error> {
    let value = number(map, key, at, default)?;
    if value < 0.0 {
        return Err(invalid(&format!("{at}.{key}"), format!("must not be negative, found {value}")));
    }
    Ok(value)
}

pub fn boolean(map: &Map<String, Value>, key: &str, at: &str, default: bool) -> Result<bool, Error> {
    match map.get(key) {
        None => Ok(default),
        Some(Value::Bool(value)) => Ok(*value),
        Some(other) => Err(invalid(&format!("{at}.{key}"), format!("expected true or false, found {}", kind(other)))),
    }
}

/// A string field chosen from `choices`; `default` is used when the key is absent.
pub fn choice<'a>(map: &Map<String, Value>, key: &str, at: &str, choices: &[&'a str], default: &'a str) -> Result<&'a str, Error> {
    let Some(value) = map.get(key) else { return Ok(default) };
    let text = value
        .as_str()
        .ok_or_else(|| invalid(&format!("{at}.{key}"), format!("expected a string, found {}", kind(value))))?;
    choices
        .iter()
        .copied()
        .find(|known| *known == text)
        .ok_or_else(|| invalid(&format!("{at}.{key}"), format!("{text:?} is not one of {}", choices.join(", "))))
}

/// The optional objects `fill`, `stroke` and `trim`: absent and null both mean "none".
pub fn optional<'a>(map: &'a Map<String, Value>, key: &str) -> Option<&'a Value> {
    map.get(key).filter(|value| !value.is_null())
}

/// A colour `[r, g, b, a]`.
pub fn rgba(value: &Value, at: &str) -> Result<Color, Error> {
    let parts = array(value, at)?;
    if parts.len() != 4 {
        return Err(invalid(at, format!("expected 4 numbers [r, g, b, a], found {}", parts.len())));
    }
    let mut rgba = [0.0; 4];
    for (index, part) in parts.iter().enumerate() {
        // Straight alpha in 0..1; a value slightly outside (rounding in the caller) is clamped.
        rgba[index] = as_number(part, &format!("{at}[{index}]"))?.clamp(0.0, 1.0);
    }
    Ok(Color(rgba))
}

/// `"color"` or `"gradient"`, one of them.
fn paint(map: &Map<String, Value>, at: &str) -> Result<Paint, Error> {
    let color_at = format!("{at}.color");
    match (map.get("color"), map.get("gradient")) {
        (Some(value), None) => Ok(Paint::Solid(rgba(value, &color_at)?)),
        (None, Some(value)) => Ok(Paint::Gradient(gradient(value, &format!("{at}.gradient"))?)),
        (None, None) => Err(invalid(&color_at, "missing")),
        (Some(_), Some(_)) => Err(invalid(at, "has both \"color\" and \"gradient\"")),
    }
}

fn gradient(value: &Value, at: &str) -> Result<Gradient, Error> {
    let map = object(value, at, &["type", "stops", "angle", "box"])?;
    let stops_at = format!("{at}.stops");
    let list = array(map.get("stops").ok_or_else(|| invalid(at, "missing field \"stops\""))?, &stops_at)?;
    if !(2..=MAX_STOPS).contains(&list.len()) {
        return Err(invalid(&stops_at, format!("expected 2 to {MAX_STOPS} stops, found {}", list.len())));
    }
    let mut stops: Vec<(f64, Color)> = Vec::with_capacity(list.len());
    for (index, stop) in list.iter().enumerate() {
        let stop_at = format!("{stops_at}[{index}]");
        let parts = array(stop, &stop_at)?;
        if parts.len() != 2 {
            return Err(invalid(&stop_at, format!("expected [position, [r, g, b, a]], found {} values", parts.len())));
        }
        let position = as_number(&parts[0], &format!("{stop_at}[0]"))?.clamp(0.0, 1.0);
        if stops.last().is_some_and(|last| last.0 > position) {
            return Err(invalid(&stop_at, "positions must not go back"));
        }
        stops.push((position, rgba(&parts[1], &format!("{stop_at}[1]"))?));
    }
    let span = match optional(map, "box") {
        None => None,
        Some(value) => {
            let box_at = format!("{at}.box");
            let parts = array(value, &box_at)?;
            if parts.len() != 4 {
                return Err(invalid(&box_at, format!("expected 4 numbers [x, y, w, h], found {}", parts.len())));
            }
            let mut span = [0.0; 4];
            for (index, part) in parts.iter().enumerate() {
                span[index] = as_number(part, &format!("{box_at}[{index}]"))?;
            }
            if span[2] < 0.0 || span[3] < 0.0 {
                return Err(invalid(&box_at, "the width and height must not be negative"));
            }
            Some(span)
        }
    };
    Ok(Gradient {
        radial: choice(map, "type", at, &["linear", "radial"], "linear")? == "radial",
        stops,
        angle: number(map, "angle", at, Some(90.0))?,
        span,
    })
}

fn fill(value: &Value, at: &str) -> Result<Fill, Error> {
    let map = object(value, at, &["color", "gradient", "rule"])?;
    let rule = match choice(map, "rule", at, &["nonzero", "evenodd"], "nonzero")? {
        "evenodd" => Rule::EvenOdd,
        _ => Rule::NonZero,
    };
    Ok(Fill { paint: paint(map, at)?, rule })
}

fn stroke(value: &Value, at: &str) -> Result<Stroke, Error> {
    let map = object(value, at, &["color", "gradient", "width", "cap", "join", "miter", "dash", "dash_offset"])?;
    let cap = match choice(map, "cap", at, &["butt", "round", "square"], "butt")? {
        "round" => Cap::Round,
        "square" => Cap::Square,
        _ => Cap::Butt,
    };
    let join = match choice(map, "join", at, &["miter", "round", "bevel"], "miter")? {
        "round" => Join::Round,
        "bevel" => Join::Bevel,
        _ => Join::Miter,
    };
    let mut dash = Vec::new();
    if let Some(value) = map.get("dash") {
        let dash_at = format!("{at}.dash");
        for (index, part) in array(value, &dash_at)?.iter().enumerate() {
            let length = as_number(part, &format!("{dash_at}[{index}]"))?;
            if length < 0.0 {
                return Err(invalid(&format!("{dash_at}[{index}]"), format!("must not be negative, found {length}")));
            }
            dash.push(length);
        }
    }
    Ok(Stroke {
        paint: paint(map, at)?,
        width: non_negative(map, "width", at, None)?,
        cap,
        join,
        miter: non_negative(map, "miter", at, Some(4.0))?,
        dash,
        dash_offset: number(map, "dash_offset", at, Some(0.0))?,
    })
}

fn trim(value: &Value, at: &str) -> Result<Trim, Error> {
    let map = object(value, at, &["start", "end", "offset", "mode"])?;
    read_trim(map, at)
}

pub(crate) fn read_trim(map: &Map<String, Value>, at: &str) -> Result<Trim, Error> {
    let mode = match choice(map, "mode", at, &["simultaneous", "individual"], "simultaneous")? {
        "individual" => TrimMode::Individual,
        _ => TrimMode::Simultaneous,
    };
    Ok(Trim {
        start: number(map, "start", at, Some(0.0))?,
        end: number(map, "end", at, Some(1.0))?,
        offset: number(map, "offset", at, Some(0.0))?,
        mode,
    })
}

/// A path source (`path`, `rect`, `ellipse` or `star`).
pub fn source(value: &Value, at: &str) -> Result<Source, Error> {
    read_source(value, at, None)
}

/// A path source; its `"feather"`, one factor per vertex, goes to `feather` where there is one.
fn read_source(value: &Value, at: &str, feather: Option<&mut Vec<f64>>) -> Result<Source, Error> {
    let map = value.as_object().ok_or_else(|| invalid(at, format!("expected an object, found {}", kind(value))))?;
    let kind_name = match map.get("type") {
        Some(Value::String(name)) => name.as_str(),
        Some(other) => return Err(invalid(&format!("{at}.type"), format!("expected a string, found {}", kind(other)))),
        None => return Err(invalid(at, "missing field \"type\" (path, rect, ellipse or star)")),
    };
    let shape = match kind_name {
        "path" => {
            let fields = ["type", "reverse", "part", "closed", "pts", "feather"];
            let map = object(value, at, if feather.is_some() { &fields } else { &fields[..5] })?;
            let pts_at = format!("{at}.pts");
            let list = array(map.get("pts").ok_or_else(|| invalid(at, "missing field \"pts\""))?, &pts_at)?;
            let mut pts = Vec::with_capacity(list.len());
            for (index, vertex) in list.iter().enumerate() {
                let vertex_at = format!("{pts_at}[{index}]");
                let numbers = array(vertex, &vertex_at)?;
                if numbers.len() != 6 {
                    return Err(invalid(
                        &vertex_at,
                        format!("expected 6 numbers [x, y, in_x, in_y, out_x, out_y], found {}", numbers.len()),
                    ));
                }
                let mut out = [0.0; 6];
                for (slot, number) in numbers.iter().enumerate() {
                    out[slot] = as_number(number, &format!("{vertex_at}[{slot}]"))?;
                }
                pts.push(out);
            }
            if let (Some(value), Some(feather)) = (optional(map, "feather"), feather) {
                let feather_at = format!("{at}.feather");
                let list = array(value, &feather_at)?;
                if list.len() != pts.len() {
                    return Err(invalid(&feather_at, format!("expected one number per vertex ({}), found {}", pts.len(), list.len())));
                }
                for (index, part) in list.iter().enumerate() {
                    let factor_at = format!("{feather_at}[{index}]");
                    let factor = as_number(part, &factor_at)?;
                    if factor < 0.0 {
                        return Err(invalid(&factor_at, format!("must not be negative, found {factor}")));
                    }
                    feather.push(factor);
                }
            }
            Shape::Path { closed: boolean(map, "closed", at, false)?, pts }
        }
        "rect" => {
            let map = object(value, at, &["type", "reverse", "part", "cx", "cy", "w", "h", "r"])?;
            Shape::Rect {
                cx: number(map, "cx", at, None)?,
                cy: number(map, "cy", at, None)?,
                w: non_negative(map, "w", at, None)?,
                h: non_negative(map, "h", at, None)?,
                r: non_negative(map, "r", at, Some(0.0))?,
            }
        }
        "ellipse" => {
            let map = object(value, at, &["type", "reverse", "part", "cx", "cy", "rx", "ry"])?;
            Shape::Ellipse {
                cx: number(map, "cx", at, None)?,
                cy: number(map, "cy", at, None)?,
                rx: non_negative(map, "rx", at, None)?,
                ry: non_negative(map, "ry", at, None)?,
            }
        }
        "star" => {
            let map = object(
                value,
                at,
                &[
                    "type", "reverse", "part", "cx", "cy", "points", "outer", "inner", "outer_round", "inner_round", "rotation",
                    "polygon",
                ],
            )?;
            // A fractional count is floored, as lottie-web does.
            let points = number(map, "points", at, None)?.floor();
            if !(3.0..=MAX_STAR_POINTS).contains(&points) {
                return Err(invalid(&format!("{at}.points"), format!("must be from 3 to {MAX_STAR_POINTS}, found {points}")));
            }
            Shape::Star(Star {
                cx: number(map, "cx", at, None)?,
                cy: number(map, "cy", at, None)?,
                points: points as u32,
                outer: non_negative(map, "outer", at, None)?,
                inner: non_negative(map, "inner", at, Some(0.0))?,
                outer_round: number(map, "outer_round", at, Some(0.0))?,
                inner_round: number(map, "inner_round", at, Some(0.0))?,
                rotation: number(map, "rotation", at, Some(0.0))?,
                polygon: boolean(map, "polygon", at, false)?,
            })
        }
        other => {
            return Err(invalid(&format!("{at}.type"), format!("{other:?} is not one of path, rect, ellipse, star")));
        }
    };
    Ok(Source { shape, reverse: boolean(map, "reverse", at, false)?, part: boolean(map, "part", at, false)? })
}

fn item(value: &Value, at: &str) -> Result<Item, Error> {
    let map = object(value, at, &["paths", "ops", "fill", "stroke", "trim", "feather", "paint_order"])?;
    let paths_at = format!("{at}.paths");
    let list = array(map.get("paths").ok_or_else(|| invalid(at, "missing field \"paths\""))?, &paths_at)?;
    let mut factors = vec![Vec::new(); list.len()];
    let paths = list
        .iter()
        .zip(&mut factors)
        .enumerate()
        .map(|(index, (value, factors))| read_source(value, &format!("{paths_at}[{index}]"), Some(factors)))
        .collect::<Result<Vec<_>, _>>()?;
    let feather = non_negative(map, "feather", at, Some(0.0))?;
    if feather > MAX_FEATHER {
        return Err(invalid(&format!("{at}.feather"), format!("must be at most {MAX_FEATHER}, found {feather}")));
    }
    Ok(Item {
        stroke_first: choice(map, "paint_order", at, &["fill_first", "stroke_first"], "fill_first")? == "stroke_first",
        feather,
        factors,
        paths,
        fill: optional(map, "fill").map(|value| fill(value, &format!("{at}.fill"))).transpose()?,
        stroke: optional(map, "stroke").map(|value| stroke(value, &format!("{at}.stroke"))).transpose()?,
        ops: optional(map, "ops").map_or(Ok(Vec::new()), |value| operators::parse(value, &format!("{at}.ops")))?,
        trim: optional(map, "trim").map(|value| trim(value, &format!("{at}.trim"))).transpose()?,
    })
}

pub(crate) fn parse(text: &str) -> Result<Frame, Error> {
    let root: Value = serde_json::from_str(text).map_err(|error| Error::Json(error.to_string()))?;
    let map = object(&root, "frame", &["v", "size", "items", "dx", "dy"])?;
    let version = map.get("v").ok_or_else(|| invalid("frame", "missing field \"v\""))?;
    if version.as_u64() != Some(u64::from(VERSION)) {
        return Err(invalid("frame.v", format!("version {version} is not supported; this engine reads version {VERSION}")));
    }
    let size = array(map.get("size").ok_or_else(|| invalid("frame", "missing field \"size\""))?, "frame.size")?;
    if size.len() != 2 {
        return Err(invalid("frame.size", format!("expected [width, height], found {} numbers", size.len())));
    }
    let width = as_number(&size[0], "frame.size[0]")?;
    let height = as_number(&size[1], "frame.size[1]")?;
    // Not just > 0: a vanishing layer would scale its paths beyond anything drawable.
    if width < MIN_LAYER_SIDE || height < MIN_LAYER_SIDE {
        return Err(invalid("frame.size", format!("width and height must be at least {MIN_LAYER_SIDE}, found [{width}, {height}]")));
    }
    let items = match map.get("items") {
        None => Vec::new(),
        Some(list) => array(list, "frame.items")?
            .iter()
            .enumerate()
            .map(|(index, value)| item(value, &format!("items[{index}]")))
            .collect::<Result<Vec<_>, _>>()?,
    };
    let shift = (number(map, "dx", "frame", Some(0.0))?, number(map, "dy", "frame", Some(0.0))?);
    Ok(Frame { width, height, items, shift })
}
