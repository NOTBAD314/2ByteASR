//! Reading the text frame JSON into checked values.
//!
//! Walked by hand with tb-vector's helpers, so every refusal names the field, for example
//! `spans[1].size: must not be negative, found -3`. What decides the layout ([`TextSpec`]) is kept
//! apart from what only decides colours and places, because layouts are cached by it.

use kurbo::Join;
use serde_json::{Map, Value};
use tb_vector::frame::{array, as_number, boolean, choice, invalid, kind, non_negative, number, object, optional, rgba, source};
pub(crate) use tb_vector::frame::{Color, Source};

use crate::{Error, VERSION};

/// Longest text, in code points. A title has tens; this is where one frame would take seconds.
pub(crate) const MAX_CHARS: usize = 20_000;
pub(crate) const MAX_SPANS: usize = 2_000;
pub(crate) const MAX_FALLBACK: usize = 32;
pub(crate) const MAX_ANIMATORS: usize = 32;
pub(crate) const MAX_STROKES: usize = 16;
pub(crate) const MAX_STOPS: usize = 64;
/// Most entries of one `axes` or `features` object.
pub(crate) const MAX_SETTINGS: usize = 64;
pub(crate) const MAX_KEY_BYTES: usize = 1024;
/// Largest stroke width, spread, padding and blur, in layer pixels.
pub(crate) const MAX_REACH: f64 = 4096.0;
/// Largest font size, in layer pixels.
pub(crate) const MAX_FONT_SIZE: f64 = 100_000.0;
/// Largest glyph scale, of a style or an animator.
pub(crate) const MAX_SCALE: f64 = 1000.0;

#[derive(Debug)]
pub(crate) struct Frame {
    pub width: f64,
    pub height: f64,
    pub spec: TextSpec,
    /// Fill colours by position: `(end, colour)` tiles, in code points. None uses the paint.
    pub colors: Vec<(usize, Option<Color>)>,
    pub align: Align,
    pub place: Place,
    pub path: Option<TextPath>,
    pub paint: TextPaint,
    pub animators: Vec<Animator>,
    /// Every font the frame names: `(field, key)`.
    pub font_fields: Vec<(String, String)>,
}

/// Everything the layout depends on. Positions inside it are relative to the block.
#[derive(Debug, Clone, PartialEq)]
pub(crate) struct TextSpec {
    pub text: String,
    /// Styles by position: `(end, style)` tiles, in code points; neighbours differ.
    pub styles: Vec<(usize, Style)>,
    /// The frame's own style, for lines without characters.
    pub base: Style,
    pub fallback: Vec<String>,
    pub leading: f64,
    pub space: f64,
    pub indent: f64,
    pub kinsoku: Kinsoku,
    pub squeeze: bool,
    /// Wrapping width.
    pub wrap: Option<f64>,
    pub justify: bool,
    /// Columns from right to left instead of lines from top to bottom. `wrap` is their length.
    pub vertical: bool,
    /// In columns, the longest number whose digits stand side by side in one cell.
    pub combine: usize,
    /// Text on a path: line breaks count as spaces.
    pub one_line: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub(crate) struct Style {
    pub font: String,
    pub axes: Vec<([u8; 4], f64)>,
    pub features: Vec<([u8; 4], u16)>,
    pub size: f64,
    /// Thousandths of an em after each cluster.
    pub tracking: f64,
    /// Pixels, up.
    pub baseline: f64,
    pub scale_x: f64,
    pub scale_y: f64,
    /// In columns: these characters share one cell, or never do. None leaves it to `TextSpec::combine`.
    pub combine: Option<bool>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Align {
    Start,
    Center,
    End,
    Justify,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Kinsoku {
    Strict,
    Normal,
    Loose,
    Off,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum VAlign {
    Top,
    Middle,
    Bottom,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Place {
    pub x: f64,
    pub y: f64,
    /// Box width and height; point text without a width.
    pub w: Option<f64>,
    pub h: Option<f64>,
    pub valign: VAlign,
}

#[derive(Debug)]
pub(crate) struct TextPath {
    pub source: Source,
    pub offset: f64,
    pub first: f64,
    pub last: f64,
    pub reverse: bool,
    pub perpendicular: bool,
    pub force: bool,
}

#[derive(Debug)]
pub(crate) struct TextPaint {
    pub fill: Option<Paint>,
    pub opacity: f64,
    pub strokes: Vec<Stroke>,
    pub shadow: Option<Shadow>,
    pub glow: Option<Glow>,
    pub plate: Option<Plate>,
}

#[derive(Debug, Clone, PartialEq)]
pub(crate) enum Paint {
    Solid(Color),
    Gradient(Gradient),
}

#[derive(Debug, Clone, PartialEq)]
pub(crate) struct Gradient {
    /// Positions 0..1, never going back.
    pub stops: Vec<(f64, Color)>,
    /// Degrees, clockwise on screen: 0 runs left to right, 90 top to bottom.
    pub angle: f64,
    pub space: Space,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Space {
    Block,
    Line,
    Char,
}

#[derive(Debug)]
pub(crate) struct Stroke {
    pub width: f64,
    pub paint: Paint,
    pub join: Join,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Shadow {
    pub color: Color,
    pub dx: f64,
    pub dy: f64,
    pub blur: f64,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Glow {
    pub color: Color,
    pub blur: f64,
    pub spread: f64,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Plate {
    pub color: Color,
    pub pad_x: f64,
    pub pad_y: f64,
    pub r: f64,
    pub per_line: bool,
}

#[derive(Debug)]
pub(crate) struct Animator {
    pub range: Range,
    pub wiggle: Option<Wiggle>,
    pub pivot: Pivot,
    pub props: Props,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Basis {
    Chars,
    CharsNoSpace,
    Words,
    Lines,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum RangeShape {
    Square,
    RampUp,
    RampDown,
    Triangle,
    Round,
    Smooth,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Range {
    pub basis: Basis,
    pub percent: bool,
    pub shape: RangeShape,
    pub start: f64,
    pub end: f64,
    pub offset: f64,
    /// -1..1.
    pub amount: f64,
    /// -1..1.
    pub ease_high: f64,
    pub ease_low: f64,
    /// 0..1.
    pub smoothness: f64,
    /// Seed of the random order, when there is one.
    pub random: Option<u64>,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Wiggle {
    /// Percent.
    pub min: f64,
    pub max: f64,
    /// Per second.
    pub rate: f64,
    /// 0..1.
    pub correlation: f64,
    pub seed: u64,
    pub time: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Pivot {
    Char,
    Word,
    Line,
    Block,
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Props {
    pub x: f64,
    pub y: f64,
    pub scale_x: f64,
    pub scale_y: f64,
    /// Degrees, clockwise on screen.
    pub rotation: f64,
    pub opacity: f64,
    /// Thousandths of an em.
    pub tracking: f64,
    pub color: Option<Color>,
}

type Result<T> = std::result::Result<T, Error>;
type Fields = Map<String, Value>;

fn refuse<T>(at: &str, what: impl std::fmt::Display) -> Result<T> {
    Err(invalid(at, what).into())
}

/// A number from 0 to `most`.
fn up_to(map: &Fields, key: &str, at: &str, default: Option<f64>, most: f64) -> Result<f64> {
    let value = non_negative(map, key, at, default)?;
    if value > most {
        return refuse(&format!("{at}.{key}"), format!("must be at most {most}, found {value}"));
    }
    Ok(value)
}

/// A share in percent, held to -100..100 or 0..100, as a fraction.
fn percent(map: &Fields, key: &str, at: &str, default: f64, least: f64) -> Result<f64> {
    Ok(number(map, key, at, Some(default))?.clamp(least, 100.0) / 100.0)
}

/// A seed: any whole number, of either sign.
fn seed(map: &Fields, at: &str) -> Result<u64> {
    let Some(value) = map.get("seed") else { return Ok(0) };
    if let Some(seed) = value.as_i64() {
        return Ok(seed as u64);
    }
    match (value.as_u64(), value.as_f64()) {
        (Some(seed), _) => Ok(seed),
        (None, Some(float)) if float.fract() == 0.0 && float.abs() < 1e15 => Ok(float as i64 as u64),
        (None, Some(float)) => refuse(&format!("{at}.seed"), format!("expected a whole number, found {float}")),
        _ => refuse(&format!("{at}.seed"), format!("expected a whole number, found {}", kind(value))),
    }
}

fn limited<'a>(value: &'a Value, at: &str, most: usize, what: &str) -> Result<&'a [Value]> {
    let list = array(value, at)?;
    if list.len() > most {
        return refuse(at, format!("has {} {what} (at most {most})", list.len()));
    }
    Ok(list)
}

/// A font key. Whether it is registered is checked when the text is laid out.
pub(crate) fn font_key(value: &Value, at: &str) -> Result<String> {
    let Some(key) = value.as_str() else {
        return refuse(at, format!("expected a font key, found {}", kind(value)));
    };
    if key.is_empty() || key.len() > MAX_KEY_BYTES {
        return refuse(at, format!("a font key has 1 to {MAX_KEY_BYTES} bytes, found {}", key.len()));
    }
    Ok(key.to_owned())
}

fn tag(name: &str, at: &str) -> Result<[u8; 4]> {
    match <[u8; 4]>::try_from(name.as_bytes()) {
        Ok(tag) if tag.iter().all(|byte| (0x20..0x7F).contains(byte)) => Ok(tag),
        _ => refuse(at, format!("{name:?} is not an OpenType tag (4 ASCII characters)")),
    }
}

fn settings<T>(value: &Value, at: &str, read: impl Fn(&Value, &str) -> Result<T>) -> Result<Vec<([u8; 4], T)>> {
    let Some(map) = value.as_object() else {
        return refuse(at, format!("expected an object, found {}", kind(value)));
    };
    if map.len() > MAX_SETTINGS {
        return refuse(at, format!("has {} entries (at most {MAX_SETTINGS})", map.len()));
    }
    let mut entries = Vec::with_capacity(map.len());
    for (name, value) in map {
        entries.push((tag(name, at)?, read(value, &format!("{at}.{name}"))?));
    }
    // The order of the keys in the JSON has no meaning and must not change the cache key.
    entries.sort_by_key(|(tag, _)| *tag);
    Ok(entries)
}

const STYLE_FIELDS: [&str; 10] =
    ["font", "axes", "features", "size", "color", "tracking", "baseline", "scale_x", "scale_y", "tcy"];

/// Reads the style fields present in `map` over `style` and `color`.
fn style_fields(map: &Fields, at: &str, style: &mut Style, color: &mut Option<Color>) -> Result<()> {
    if let Some(value) = map.get("font") {
        style.font = font_key(value, &format!("{at}.font"))?;
    }
    if let Some(value) = map.get("axes") {
        style.axes = settings(value, &format!("{at}.axes"), |value, at| Ok(as_number(value, at)?))?;
    }
    if let Some(value) = map.get("features") {
        style.features = settings(value, &format!("{at}.features"), |value, at| match value {
            Value::Bool(on) => Ok(u16::from(*on)),
            _ => match value.as_u64().and_then(|value| u16::try_from(value).ok()) {
                Some(value) => Ok(value),
                None => refuse(at, "expected a whole number from 0 to 65535, or true or false"),
            },
        })?;
    }
    if let Some(value) = map.get("color") {
        *color = if value.is_null() { None } else { Some(rgba(value, &format!("{at}.color"))?) };
    }
    style.size = up_to(map, "size", at, Some(style.size), MAX_FONT_SIZE)?;
    style.tracking = number(map, "tracking", at, Some(style.tracking))?;
    style.baseline = number(map, "baseline", at, Some(style.baseline))?;
    style.scale_x = up_to(map, "scale_x", at, Some(style.scale_x), MAX_SCALE)?;
    style.scale_y = up_to(map, "scale_y", at, Some(style.scale_y), MAX_SCALE)?;
    if map.contains_key("tcy") {
        style.combine = optional(map, "tcy").map(|_| boolean(map, "tcy", at, false)).transpose()?;
    }
    Ok(())
}

fn position(map: &Fields, key: &str, at: &str) -> Result<usize> {
    let Some(value) = map.get(key) else { return refuse(at, format!("missing field {key:?}")) };
    let at = format!("{at}.{key}");
    let number = as_number(value, &at)?;
    if number < 0.0 || number.fract() != 0.0 {
        return refuse(&at, format!("expected a position in the text (a whole number), found {number}"));
    }
    Ok(number as usize)
}

/// Appends a tile, or extends the last one when nothing changes there.
fn push_tile<T: PartialEq>(tiles: &mut Vec<(usize, T)>, end: usize, value: T) {
    if tiles.last().map_or(0, |(last, _)| *last) == end {
        return;
    }
    match tiles.last_mut() {
        Some((last, same)) if *same == value => *last = end,
        _ => tiles.push((end, value)),
    }
}

type Tiles<T> = Vec<(usize, T)>;

fn spans(
    value: Option<&Value>,
    count: usize,
    style: &Style,
    color: Option<Color>,
    font_fields: &mut Vec<(String, String)>,
) -> Result<(Tiles<Style>, Tiles<Option<Color>>)> {
    let (mut styles, mut colors) = (Vec::new(), Vec::new());
    let mut reached = 0;
    let list = match value {
        Some(value) => limited(value, "spans", MAX_SPANS, "entries")?,
        None => &[],
    };
    let mut allowed = vec!["start", "end"];
    allowed.extend(STYLE_FIELDS);
    for (index, value) in list.iter().enumerate() {
        let at = format!("spans[{index}]");
        let map = object(value, &at, &allowed)?;
        let (start, end) = (position(map, "start", &at)?, position(map, "end", &at)?);
        if start >= end || end > count {
            return refuse(&at, format!("covers {start}..{end}, but the text has {count} characters"));
        }
        if start < reached {
            return refuse(&at, format!("starts at {start}, before the previous span ends at {reached}"));
        }
        let (mut own, mut own_color) = (style.clone(), color);
        style_fields(map, &at, &mut own, &mut own_color)?;
        if map.contains_key("font") {
            font_fields.push((format!("{at}.font"), own.font.clone()));
        }
        push_tile(&mut styles, start, style.clone());
        push_tile(&mut colors, start, color);
        push_tile(&mut styles, end, own);
        push_tile(&mut colors, end, own_color);
        reached = end;
    }
    push_tile(&mut styles, count, style.clone());
    push_tile(&mut colors, count, color);
    Ok((styles, colors))
}

fn text_path(value: &Value) -> Result<TextPath> {
    let at = "path";
    let map = object(value, at, &["source", "offset", "first", "last", "reverse", "perpendicular", "force"])?;
    let Some(shape) = map.get("source") else { return refuse(at, "missing field \"source\"") };
    Ok(TextPath {
        source: source(shape, "path.source")?,
        offset: number(map, "offset", at, Some(0.0))?,
        first: number(map, "first", at, Some(0.0))?,
        last: number(map, "last", at, Some(0.0))?,
        reverse: boolean(map, "reverse", at, false)?,
        perpendicular: boolean(map, "perpendicular", at, true)?,
        force: boolean(map, "force", at, false)?,
    })
}

fn paint(value: &Value, at: &str) -> Result<Paint> {
    let map = object(value, at, &["color", "gradient"])?;
    match (map.get("color"), map.get("gradient")) {
        (Some(color), None) => Ok(Paint::Solid(rgba(color, &format!("{at}.color"))?)),
        (None, Some(gradient)) => Ok(Paint::Gradient(read_gradient(gradient, &format!("{at}.gradient"))?)),
        _ => refuse(at, "expected either \"color\" or \"gradient\""),
    }
}

fn read_gradient(value: &Value, at: &str) -> Result<Gradient> {
    let map = object(value, at, &["stops", "angle", "space"])?;
    let Some(list) = map.get("stops") else { return refuse(at, "missing field \"stops\"") };
    let stops_at = format!("{at}.stops");
    let list = limited(list, &stops_at, MAX_STOPS, "stops")?;
    if list.is_empty() {
        return refuse(&stops_at, "expected at least one stop");
    }
    let mut stops: Vec<(f64, Color)> = Vec::with_capacity(list.len());
    for (index, value) in list.iter().enumerate() {
        let at = format!("{stops_at}[{index}]");
        let [place, color] = array(value, &at)? else {
            return refuse(&at, "expected [position, [r, g, b, a]]");
        };
        let place = as_number(place, &format!("{at}[0]"))?.clamp(0.0, 1.0);
        if stops.last().is_some_and(|last| last.0 > place) {
            return refuse(&at, "stops must be in order of their position");
        }
        stops.push((place, rgba(color, &format!("{at}[1]"))?));
    }
    let space = match choice(map, "space", at, &["block", "line", "char"], "block")? {
        "line" => Space::Line,
        "char" => Space::Char,
        _ => Space::Block,
    };
    Ok(Gradient { stops, angle: number(map, "angle", at, Some(90.0))?, space })
}

fn effect_color(map: &Fields, at: &str) -> Result<Color> {
    match map.get("color") {
        Some(value) => Ok(rgba(value, &format!("{at}.color"))?),
        None => refuse(at, "missing field \"color\""),
    }
}

fn text_paint(value: Option<&Value>) -> Result<TextPaint> {
    let at = "paint";
    let empty = Fields::new();
    let map = match value {
        Some(value) => object(value, at, &["fill", "opacity", "strokes", "shadow", "glow", "plate"])?,
        None => &empty,
    };
    let mut strokes = Vec::new();
    if let Some(value) = map.get("strokes") {
        for (index, value) in limited(value, "paint.strokes", MAX_STROKES, "strokes")?.iter().enumerate() {
            let at = format!("paint.strokes[{index}]");
            let map = object(value, &at, &["width", "paint", "join"])?;
            let Some(own) = map.get("paint") else { return refuse(&at, "missing field \"paint\"") };
            let join = match choice(map, "join", &at, &["round", "miter", "bevel"], "round")? {
                "miter" => Join::Miter,
                "bevel" => Join::Bevel,
                _ => Join::Round,
            };
            strokes.push(Stroke {
                width: up_to(map, "width", &at, None, MAX_REACH)?,
                paint: paint(own, &format!("{at}.paint"))?,
                join,
            });
        }
    }
    let shadow = optional(map, "shadow").map(|value| -> Result<Shadow> {
        let at = "paint.shadow";
        let map = object(value, at, &["color", "dx", "dy", "blur"])?;
        Ok(Shadow {
            color: effect_color(map, at)?,
            dx: number(map, "dx", at, Some(0.0))?,
            dy: number(map, "dy", at, Some(0.0))?,
            blur: up_to(map, "blur", at, Some(0.0), MAX_REACH)?,
        })
    });
    let glow = optional(map, "glow").map(|value| -> Result<Glow> {
        let at = "paint.glow";
        let map = object(value, at, &["color", "blur", "spread"])?;
        Ok(Glow {
            color: effect_color(map, at)?,
            blur: up_to(map, "blur", at, Some(0.0), MAX_REACH)?,
            spread: up_to(map, "spread", at, Some(0.0), MAX_REACH)?,
        })
    });
    let plate = optional(map, "plate").map(|value| -> Result<Plate> {
        let at = "paint.plate";
        let map = object(value, at, &["color", "pad_x", "pad_y", "r", "mode"])?;
        Ok(Plate {
            color: effect_color(map, at)?,
            pad_x: up_to(map, "pad_x", at, Some(0.0), MAX_REACH)?,
            pad_y: up_to(map, "pad_y", at, Some(0.0), MAX_REACH)?,
            r: non_negative(map, "r", at, Some(0.0))?,
            per_line: choice(map, "mode", at, &["block", "line"], "block")? == "line",
        })
    });
    Ok(TextPaint {
        fill: optional(map, "fill").map(|value| paint(value, "paint.fill")).transpose()?,
        opacity: number(map, "opacity", at, Some(1.0))?.clamp(0.0, 1.0),
        strokes,
        shadow: shadow.transpose()?,
        glow: glow.transpose()?,
        plate: plate.transpose()?,
    })
}

fn range(value: Option<&Value>, at: &str) -> Result<Range> {
    let empty = Fields::new();
    let map = match value {
        Some(value) => object(
            value,
            at,
            &[
                "based_on", "units", "shape", "start", "end", "offset", "amount", "ease_high", "ease_low", "smoothness",
                "random", "seed",
            ],
        )?,
        None => &empty,
    };
    let basis = match choice(map, "based_on", at, &["chars", "chars_no_space", "words", "lines"], "chars")? {
        "chars_no_space" => Basis::CharsNoSpace,
        "words" => Basis::Words,
        "lines" => Basis::Lines,
        _ => Basis::Chars,
    };
    let shape = match choice(map, "shape", at, &["square", "ramp_up", "ramp_down", "triangle", "round", "smooth"], "square")? {
        "ramp_up" => RangeShape::RampUp,
        "ramp_down" => RangeShape::RampDown,
        "triangle" => RangeShape::Triangle,
        "round" => RangeShape::Round,
        "smooth" => RangeShape::Smooth,
        _ => RangeShape::Square,
    };
    let percentages = choice(map, "units", at, &["percent", "index"], "percent")? == "percent";
    let seed = seed(map, at)?;
    Ok(Range {
        basis,
        percent: percentages,
        shape,
        start: number(map, "start", at, Some(0.0))?,
        // Every unit, in either kind of unit.
        end: number(map, "end", at, Some(if percentages { 100.0 } else { MAX_CHARS as f64 }))?,
        offset: number(map, "offset", at, Some(0.0))?,
        amount: percent(map, "amount", at, 100.0, -100.0)?,
        ease_high: percent(map, "ease_high", at, 0.0, -100.0)?,
        ease_low: percent(map, "ease_low", at, 0.0, -100.0)?,
        smoothness: percent(map, "smoothness", at, 100.0, 0.0)?,
        random: boolean(map, "random", at, false)?.then_some(seed),
    })
}

fn animator(value: &Value, at: &str) -> Result<Animator> {
    let map = object(value, at, &["range", "wiggle", "pivot", "props"])?;
    let wiggle = optional(map, "wiggle").map(|value| -> Result<Wiggle> {
        let at = format!("{at}.wiggle");
        let map = object(value, &at, &["min", "max", "rate", "correlation", "seed", "time"])?;
        Ok(Wiggle {
            min: number(map, "min", &at, Some(-100.0))?,
            max: number(map, "max", &at, Some(100.0))?,
            rate: number(map, "rate", &at, Some(2.0))?,
            correlation: percent(map, "correlation", &at, 50.0, 0.0)?,
            seed: seed(map, &at)?,
            time: number(map, "time", &at, Some(0.0))?,
        })
    });
    let pivot = match choice(map, "pivot", at, &["char", "word", "line", "block"], "char")? {
        "word" => Pivot::Word,
        "line" => Pivot::Line,
        "block" => Pivot::Block,
        _ => Pivot::Char,
    };
    let empty = Fields::new();
    let props_at = format!("{at}.props");
    let props = match map.get("props") {
        Some(value) => object(
            value,
            &props_at,
            &["x", "y", "scale_x", "scale_y", "rotation", "opacity", "tracking", "color"],
        )?,
        None => &empty,
    };
    let scale = |key: &str| -> Result<f64> {
        let value = number(props, key, &props_at, Some(1.0))?;
        if value.abs() > MAX_SCALE {
            return refuse(&format!("{props_at}.{key}"), format!("must be at most {MAX_SCALE} in magnitude, found {value}"));
        }
        Ok(value)
    };
    let color = match optional(props, "color") {
        Some(value) => Some(rgba(value, &format!("{props_at}.color"))?),
        None => None,
    };
    Ok(Animator {
        range: range(optional(map, "range"), &format!("{at}.range"))?,
        wiggle: wiggle.transpose()?,
        pivot,
        props: Props {
            x: number(props, "x", &props_at, Some(0.0))?,
            y: number(props, "y", &props_at, Some(0.0))?,
            scale_x: scale("scale_x")?,
            scale_y: scale("scale_y")?,
            rotation: number(props, "rotation", &props_at, Some(0.0))?,
            opacity: number(props, "opacity", &props_at, Some(1.0))?,
            tracking: number(props, "tracking", &props_at, Some(0.0))?,
            color,
        },
    })
}

fn size(value: &Value) -> Result<(f64, f64)> {
    let sides = array(value, "size")?;
    let [width, height] = sides else {
        return refuse("size", format!("expected [width, height], found {} values", sides.len()));
    };
    let mut pair = [0.0; 2];
    for (index, side) in [width, height].into_iter().enumerate() {
        let at = format!("size[{index}]");
        pair[index] = as_number(side, &at)?;
        if pair[index] < tb_vector::frame::MIN_LAYER_SIDE {
            return refuse(&at, format!("must be at least {}, found {}", tb_vector::frame::MIN_LAYER_SIDE, pair[index]));
        }
    }
    Ok((pair[0], pair[1]))
}

const FRAME_FIELDS: [&str; 11] =
    ["v", "size", "text", "fallback", "style", "spans", "para", "frame", "path", "paint", "animators"];

pub(crate) fn parse(text: &str) -> Result<Frame> {
    let value: Value = serde_json::from_str(text).map_err(|error| Error::Json(error.to_string()))?;
    let map = object(&value, "the frame", &FRAME_FIELDS)?;
    match map.get("v") {
        None => return refuse("the frame", "missing field \"v\""),
        Some(version) if version.as_u64() != Some(u64::from(VERSION)) => {
            return refuse("v", format!("version {version} is not supported; this engine reads version {VERSION}"));
        }
        Some(_) => {}
    }
    let Some(sides) = map.get("size") else { return refuse("the frame", "missing field \"size\"") };
    let (width, height) = size(sides)?;

    let string = match map.get("text") {
        Some(Value::String(string)) => string.clone(),
        Some(other) => return refuse("text", format!("expected a string, found {}", kind(other))),
        None => return refuse("the frame", "missing field \"text\""),
    };
    let count = string.chars().count();
    if count > MAX_CHARS {
        return refuse("text", format!("has {count} characters (at most {MAX_CHARS})"));
    }

    let mut base = Style {
        font: String::new(),
        axes: Vec::new(),
        features: Vec::new(),
        size: 0.0,
        tracking: 0.0,
        baseline: 0.0,
        scale_x: 1.0,
        scale_y: 1.0,
        combine: None,
    };
    let mut base_color = None;
    let Some(style) = map.get("style") else { return refuse("the frame", "missing field \"style\"") };
    let style = object(style, "style", &STYLE_FIELDS)?;
    for key in ["font", "size"] {
        if !style.contains_key(key) {
            return refuse("style", format!("missing field {key:?}"));
        }
    }
    style_fields(style, "style", &mut base, &mut base_color)?;
    let mut font_fields = vec![("style.font".to_owned(), base.font.clone())];
    let (mut styles, colors) = spans(map.get("spans"), count, &base, base_color, &mut font_fields)?;

    let mut fallback = Vec::new();
    if let Some(value) = map.get("fallback") {
        for (index, value) in limited(value, "fallback", MAX_FALLBACK, "fonts")?.iter().enumerate() {
            let at = format!("fallback[{index}]");
            let key = font_key(value, &at)?;
            font_fields.push((at, key.clone()));
            fallback.push(key);
        }
    }

    let empty = Fields::new();
    let para = match map.get("para") {
        Some(value) => object(value, "para", &["align", "leading", "space", "indent", "kinsoku", "squeeze", "dir", "tcy"])?,
        None => &empty,
    };
    let align = match choice(para, "align", "para", &["start", "center", "end", "justify"], "start")? {
        "center" => Align::Center,
        "end" => Align::End,
        "justify" => Align::Justify,
        _ => Align::Start,
    };
    let kinsoku = match choice(para, "kinsoku", "para", &["strict", "normal", "loose", "off"], "strict")? {
        "normal" => Kinsoku::Normal,
        "loose" => Kinsoku::Loose,
        "off" => Kinsoku::Off,
        _ => Kinsoku::Strict,
    };

    let frame = match map.get("frame") {
        Some(value) => object(value, "frame", &["x", "y", "w", "h", "valign"])?,
        None => &empty,
    };
    let side = |key: &str| -> Result<Option<f64>> {
        optional(frame, key).map(|_| Ok(non_negative(frame, key, "frame", None)?)).transpose()
    };
    let place = Place {
        x: number(frame, "x", "frame", Some(0.0))?,
        y: number(frame, "y", "frame", Some(0.0))?,
        w: side("w")?,
        h: side("h")?,
        valign: match choice(frame, "valign", "frame", &["top", "middle", "bottom"], "top")? {
            "middle" => VAlign::Middle,
            "bottom" => VAlign::Bottom,
            _ => VAlign::Top,
        },
    };

    let path = optional(map, "path").map(text_path).transpose()?;
    // A path has a direction of its own, so text on it is a horizontal line.
    let vertical = choice(para, "dir", "para", &["horizontal", "vertical"], "horizontal")? == "vertical" && path.is_none();
    let combine = number(para, "tcy", "para", Some(2.0))?;
    if ![0.0, 2.0, 3.0, 4.0].contains(&combine) {
        return refuse("para.tcy", format!("expected 0, 2, 3 or 4 digits, found {combine}"));
    }
    if !vertical {
        // Says nothing about a line, so it must not cut one into pieces that are shaped apart.
        base.combine = None;
        let given = std::mem::take(&mut styles);
        for (end, style) in given {
            push_tile(&mut styles, end, Style { combine: None, ..style });
        }
    }
    let wrap = match (path.is_some(), vertical) {
        (true, _) => None,
        (_, true) => place.h,
        (_, false) => place.w,
    };
    let spec = TextSpec {
        text: string,
        styles,
        base,
        fallback,
        leading: up_to(para, "leading", "para", Some(1.2), MAX_SCALE)?,
        space: number(para, "space", "para", Some(0.0))?,
        indent: number(para, "indent", "para", Some(0.0))?,
        kinsoku,
        squeeze: boolean(para, "squeeze", "para", true)?,
        wrap,
        justify: align == Align::Justify && wrap.is_some(),
        one_line: path.is_some(),
        vertical,
        combine: if vertical { combine as usize } else { 0 },
    };
    let paint = text_paint(map.get("paint"))?;
    let mut animators = Vec::new();
    if let Some(value) = map.get("animators") {
        for (index, value) in limited(value, "animators", MAX_ANIMATORS, "entries")?.iter().enumerate() {
            animators.push(animator(value, &format!("animators[{index}]"))?);
        }
    }
    Ok(Frame { width, height, spec, colors, align, place, path, paint, animators, font_fields })
}
