//! One stroke as the application stores it: what it was drawn with and its samples.

use std::sync::{Arc, Mutex};

use hokusai::{Brush, BrushSetting};
use serde_json::{Map, Value};

use crate::blend::{Blend, fingerprint};
use crate::json::{self, invalid, kind};
use crate::plan::Plan;
use crate::{Error, MAX_BRUSH_SIZE, MAX_SAMPLES};

/// Pen samples are integers: positions in 1/64 px, pressure in 1/1024.
pub(crate) const POSITION: f64 = 64.0;
pub(crate) const PRESSURE: f64 = 1024.0;

/// `[x64, y64, p1024, tilt_x, tilt_y, rotation, dt_ms]`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Sample {
    pub x64: i32,
    pub y64: i32,
    pub p1024: i16,
    /// Degrees, -90..=90.
    pub tilt_x: i16,
    pub tilt_y: i16,
    /// Degrees, 0..=359.
    pub rotation: i16,
    /// Milliseconds since the sample before; 0 for the first.
    pub dt_ms: u32,
}

impl Sample {
    pub fn x(&self) -> f64 {
        f64::from(self.x64) / POSITION
    }

    pub fn y(&self) -> f64 {
        f64::from(self.y64) / POSITION
    }

    pub fn pressure(&self) -> f64 {
        f64::from(self.p1024) / PRESSURE
    }

    fn words(&self) -> [u64; 2] {
        [
            (u64::from(self.x64 as u32) << 32) | u64::from(self.y64 as u32),
            (u64::from(self.dt_ms) << 32)
                ^ (u64::from(self.p1024 as u16) << 48)
                ^ (u64::from(self.tilt_x as u16) << 24)
                ^ (u64::from(self.tilt_y as u16) << 12)
                ^ u64::from(self.rotation as u16),
        ]
    }
}

/// A MyPaint brush the application handed over.
#[derive(Debug)]
pub(crate) struct Preset {
    pub brush: Brush,
    pub content: u128,
    /// It takes colour up from the layer.
    pub smudges: bool,
    /// What to tell the application about it, as JSON.
    pub info: String,
}

/// Settings that decide what a dab does to the layer. The stroke says that itself (`blend`), so a
/// preset's own are put aside. A brush that smudges keeps the first two: they are part of how it
/// carries paint along.
const PUT_ASIDE: [BrushSetting; 4] =
    [BrushSetting::Eraser, BrushSetting::LockAlpha, BrushSetting::Colorize, BrushSetting::Posterize];

impl Preset {
    pub fn parse(text: &str) -> Result<Self, Error> {
        if text.len() > 1 << 20 {
            return Err(invalid("brush", format!("{} bytes, at most 1 MiB", text.len())));
        }
        let mut brush = hokusai::myb::from_str(text).map_err(|why| Error::Json(why.to_string()))?;
        let in_use = |brush: &Brush, setting: BrushSetting| {
            let value = brush.get(setting);
            value.base_value != 0.0 || !value.inputs.is_empty()
        };
        let smudges = hokusai::smudge::smudges(&brush);
        for value in brush.settings() {
            let numbers = value.inputs.iter().flat_map(|input| input.points.iter().flat_map(|(x, y)| [*x, *y]));
            if std::iter::once(value.base_value).chain(numbers).any(|number| !number.is_finite() || number.abs() > 1e6) {
                return Err(invalid("brush.settings", "a number is out of range"));
            }
        }
        let mut ignored: Vec<String> = brush.unknown_settings.keys().cloned().collect();
        for setting in PUT_ASIDE.into_iter().skip(if smudges { 2 } else { 0 }) {
            if in_use(&brush, setting) {
                ignored.push(setting.cname().to_owned());
                brush.set(setting, Default::default());
            }
        }
        let size = 2.0 * libm::exp(f64::from(brush.get(BrushSetting::Radius).base_value));
        let content = fingerprint(u128::from(text.len() as u64), text.as_bytes().chunks(8).map(|chunk| {
            let mut word = [0; 8];
            word[..chunk.len()].copy_from_slice(chunk);
            u64::from_le_bytes(word)
        }));
        let info = serde_json::json!({
            "size": (size.min(MAX_BRUSH_SIZE) * 100.0).round() / 100.0,
            "ignored": ignored,
            "smudge": smudges,
        });
        Ok(Self { brush, content, smudges, info: info.to_string() })
    }
}

/// How the ink pen turns samples into an outline (perfect-freehand's options).
#[derive(Clone, Copy, Debug)]
pub(crate) struct InkStyle {
    /// How much pressure changes the width, -1..1.
    pub thinning: f64,
    /// How much the outline is evened out, 0..1.
    pub smoothing: f64,
    /// How much the line itself is evened out, 0..1.
    pub streamline: f64,
    /// Over how many pixels the ends run to a point; 0 for a round end.
    pub taper_in: f64,
    pub taper_out: f64,
}

/// A clone stamp: the shape of its tip and how far away it copies from.
#[derive(Clone, Debug)]
pub(crate) struct CloneStyle {
    /// A brush whose dabs are the mask, or a plain round tip of this hardness.
    pub tip: Option<Arc<Preset>>,
    pub hardness: f64,
    /// From the layer's pixel to the source's, in 1/64 px.
    pub offset: [i32; 2],
}

#[derive(Clone, Debug)]
pub(crate) enum Tool {
    Ink(InkStyle),
    Brush(Arc<Preset>),
    Clone(CloneStyle),
}

/// Everything about a stroke except its samples.
#[derive(Clone, Debug)]
pub(crate) struct Style {
    pub tool: Tool,
    pub color: [u8; 3],
    /// Diameter in layer pixels.
    pub size: f64,
    pub opacity: f64,
    pub blend: Blend,
    pub buildup: bool,
    pub seed: u64,
}

const FIELDS: [&str; 13] = [
    "v", "tool", "brush", "color", "size", "opacity", "blend", "buildup", "seed", "ink", "hardness", "offset", "samples",
];

/// The round tip of a clone stamp: dabs close enough together for an even line.
const ROUND_TIP: &str = r#"{"version": 3, "settings": {"opaque": {"base_value": 1, "inputs": {}}, "opaque_multiply": {"base_value": 1, "inputs": {}},
    "dabs_per_actual_radius": {"base_value": 4, "inputs": {}}, "anti_aliasing": {"base_value": 1, "inputs": {}}}}"#;

impl Style {
    fn read(map: &Map<String, Value>, at: &str, preset: impl Fn(&str) -> Option<Arc<Preset>>) -> Result<Self, Error> {
        json::version(map, at)?;
        let named = |key: &str| preset(key).ok_or_else(|| invalid(&format!("{at}.brush"), format!("brush {key:?} is not registered")));
        let brush = json::text(map, "brush", at)?;
        let tool = match json::choice(map, "tool", at, &["ink", "brush", "clone"])? {
            "brush" => Tool::Brush(named(brush.ok_or_else(|| invalid(&format!("{at}.brush"), "missing"))?)?),
            "clone" => {
                let tip = brush.map(named).transpose()?;
                if tip.as_ref().is_some_and(|tip| tip.smudges) {
                    return Err(invalid(&format!("{at}.brush"), "a brush that smudges cannot be the tip of a clone stamp"));
                }
                Tool::Clone(CloneStyle {
                    tip,
                    hardness: json::number(map, "hardness", at, (0.0, 1.0), Some(0.5))?,
                    offset: offset(map, at)?,
                })
            }
            _ => {
                let empty = Value::Object(Map::new());
                let at = format!("{at}.ink");
                let ink = map.get("ink").filter(|value| !value.is_null()).unwrap_or(&empty);
                let ink = json::object(ink, &at, &["thinning", "smoothing", "streamline", "taper_in", "taper_out"])?;
                Tool::Ink(InkStyle {
                    thinning: json::number(ink, "thinning", &at, (-1.0, 1.0), Some(0.5))?,
                    smoothing: json::number(ink, "smoothing", &at, (0.0, 1.0), Some(0.5))?,
                    streamline: json::number(ink, "streamline", &at, (0.0, 1.0), Some(0.5))?,
                    taper_in: json::number(ink, "taper_in", &at, (0.0, 1e5), Some(0.0))?,
                    taper_out: json::number(ink, "taper_out", &at, (0.0, 1e5), Some(0.0))?,
                })
            }
        };
        let seed_at = format!("{at}.seed");
        let seed = match map.get("seed") {
            None => 0,
            Some(value) => value
                .as_u64()
                .filter(|seed| *seed < 1 << 53)
                .ok_or_else(|| invalid(&seed_at, format!("expected a whole number from 0 to 2^53, found {value}")))?,
        };
        let blend = match json::choice(map, "blend", at, &["normal", "erase", "lock_alpha"])? {
            "erase" if matches!(tool, Tool::Clone(_)) => {
                return Err(invalid(&format!("{at}.blend"), "a clone stamp copies; it cannot erase"));
            }
            "erase" => Blend::Erase,
            "lock_alpha" => Blend::LockAlpha,
            _ => Blend::Normal,
        };
        Ok(Self {
            tool,
            color: color(json::text(map, "color", at)?.unwrap_or("#000000"), at)?,
            size: json::number(map, "size", at, (0.5, MAX_BRUSH_SIZE), None)?,
            opacity: json::number(map, "opacity", at, (0.0, 1.0), Some(1.0))?,
            blend,
            buildup: json::boolean(map, "buildup", at, false)?,
            seed,
        })
    }

    /// A stroke about to be drawn: the same JSON without `samples`.
    pub fn parse(text: &str, preset: impl Fn(&str) -> Option<Arc<Preset>>) -> Result<Self, Error> {
        let value = json::parse(text)?;
        let map = json::object(&value, "stroke", &FIELDS)?;
        if map.contains_key("samples") {
            return Err(invalid("stroke.samples", "a stroke about to be drawn has none"));
        }
        Self::read(map, "stroke", preset)
    }

    /// The colour in fix15.
    pub fn ink(&self) -> [u32; 3] {
        self.color.map(|channel| (u32::from(channel) * crate::blend::ONE + 127) / 255)
    }

    /// The brush whose dabs the stroke is made of, with the stroke's size and colour in place of its
    /// own. Not for ink.
    pub fn brush(&self) -> Brush {
        let mut brush = match &self.tool {
            Tool::Brush(preset) | Tool::Clone(CloneStyle { tip: Some(preset), .. }) => preset.brush.clone(),
            Tool::Clone(CloneStyle { hardness, .. }) => {
                let mut brush = hokusai::myb::from_str(ROUND_TIP).unwrap_or_default();
                brush.get_mut(BrushSetting::Hardness).base_value = *hardness as f32;
                brush
            }
            Tool::Ink(_) => Brush::default(),
        };
        brush.get_mut(BrushSetting::Radius).base_value = libm::log(self.size / 2.0) as f32;
        let [r, g, b] = self.color.map(|channel| f32::from(channel) / 255.0);
        let hsv = hokusai::color::rgb_to_hsv(r, g, b);
        brush.get_mut(BrushSetting::ColorH).base_value = hsv.h;
        brush.get_mut(BrushSetting::ColorS).base_value = hsv.s;
        brush.get_mut(BrushSetting::ColorV).base_value = hsv.v;
        brush
    }

    fn content(&self) -> u128 {
        let tool = match &self.tool {
            Tool::Ink(ink) => fingerprint(
                1,
                [ink.thinning, ink.smoothing, ink.streamline, ink.taper_in, ink.taper_out].map(f64::to_bits),
            ),
            Tool::Brush(preset) => fingerprint(2, [preset.content as u64, (preset.content >> 64) as u64]),
            Tool::Clone(clone) => {
                let tip = clone.tip.as_ref().map_or(clone.hardness.to_bits().into(), |tip| tip.content);
                let offset = (u64::from(clone.offset[0] as u32) << 32) | u64::from(clone.offset[1] as u32);
                fingerprint(3, [u64::from(clone.tip.is_some()), tip as u64, (tip >> 64) as u64, offset])
            }
        };
        let [r, g, b] = self.color.map(u64::from);
        fingerprint(
            tool,
            [
                (r << 16) | (g << 8) | b,
                self.size.to_bits(),
                self.opacity.to_bits(),
                self.blend as u64,
                u64::from(self.buildup),
                self.seed,
            ],
        )
    }
}

/// `"offset": [dx * 64, dy * 64]`, whole numbers.
fn offset(map: &Map<String, Value>, at: &str) -> Result<[i32; 2], Error> {
    let at = format!("{at}.offset");
    let wrong = || invalid(&at, "expected two whole numbers [dx64, dy64]");
    let list = map.get("offset").ok_or_else(|| invalid(&at, "missing"))?.as_array().filter(|list| list.len() == 2).ok_or_else(wrong)?;
    let mut offset = [0; 2];
    for (slot, value) in offset.iter_mut().zip(list) {
        *slot = value.as_i64().filter(|value| value.abs() <= RANGES[0].1).ok_or_else(wrong)? as i32;
    }
    Ok(offset)
}

fn color(text: &str, at: &str) -> Result<[u8; 3], Error> {
    let digits = text.strip_prefix('#').filter(|digits| digits.len() == 6 && digits.bytes().all(|d| d.is_ascii_hexdigit()));
    let digits = digits.ok_or_else(|| invalid(&format!("{at}.color"), format!("expected \"#rrggbb\", found {text:?}")))?;
    let value = u32::from_str_radix(digits, 16).unwrap_or(0);
    Ok([(value >> 16) as u8, (value >> 8) as u8, value as u8])
}

/// A finished stroke, registered by the application.
#[derive(Debug)]
pub(crate) struct Stroke {
    pub style: Style,
    pub samples: Vec<Sample>,
    /// Fingerprint of everything that decides the stroke's pixels.
    pub content: u128,
    /// Worked out when needed, dropped when many are held (see `store`).
    pub plan: Mutex<Option<Arc<Plan>>>,
}

impl Stroke {
    pub fn new(style: Style, samples: Vec<Sample>) -> Self {
        let content = fingerprint(style.content(), samples.iter().flat_map(Sample::words));
        Self { style, samples, content, plan: Mutex::new(None) }
    }

    pub fn parse(text: &str, preset: impl Fn(&str) -> Option<Arc<Preset>>) -> Result<Self, Error> {
        let value = json::parse(text)?;
        let map = json::object(&value, "stroke", &FIELDS)?;
        let style = Style::read(map, "stroke", preset)?;
        let list = json::array(map, "samples", "stroke", MAX_SAMPLES)?;
        if list.is_empty() {
            return Err(invalid("stroke.samples", "a stroke needs at least one sample"));
        }
        let mut samples = Vec::with_capacity(list.len());
        for (index, value) in list.iter().enumerate() {
            samples.push(sample(value).map_err(|what| invalid(&format!("stroke.samples[{index}]"), what))?);
        }
        samples[0].dt_ms = 0;
        Ok(Self::new(style, samples))
    }
}

/// Bounds of each number of a sample.
const RANGES: [(i64, i64); 7] = [
    (-64_000_000, 64_000_000),
    (-64_000_000, 64_000_000),
    (0, 1024),
    (-90, 90),
    (-90, 90),
    (0, 359),
    (0, 3_600_000),
];

fn sample(value: &Value) -> Result<Sample, String> {
    let list = value.as_array().ok_or_else(|| format!("expected an array, found {}", kind(value)))?;
    if list.len() != 7 {
        return Err(format!("expected 7 whole numbers [x64, y64, p1024, tilt_x, tilt_y, rot, dt_ms], found {}", list.len()));
    }
    let mut numbers = [0i64; 7];
    for (index, (value, (low, high))) in list.iter().zip(RANGES).enumerate() {
        let number = value.as_i64().ok_or_else(|| format!("[{index}] expected a whole number, found {value}"))?;
        if number < low || number > high {
            return Err(format!("[{index}] must be from {low} to {high}, found {number}"));
        }
        numbers[index] = number;
    }
    let [x64, y64, p1024, tilt_x, tilt_y, rotation, dt_ms] = numbers;
    Ok(Sample {
        x64: x64 as i32,
        y64: y64 as i32,
        p1024: p1024 as i16,
        tilt_x: tilt_x as i16,
        tilt_y: tilt_y as i16,
        rotation: rotation as i16,
        dt_ms: dt_ms as u32,
    })
}
