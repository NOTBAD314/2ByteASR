//! One moment of a layer: which strokes, and how much of each.

use std::sync::Arc;

use serde_json::{Map, Value};

use crate::clone::Picture;
use crate::json::{self, invalid};
use crate::store::Store;
use crate::stroke::{Stroke, Tool};
use crate::{Error, MAX_STROKES, check_size};

/// How much of a stroke shows.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) enum Part {
    Whole,
    /// What had been drawn this many milliseconds after it was begun.
    Until(f64),
    /// From one fraction of its length to another.
    Between(f64, f64),
}

/// A stroke, how much of it, and for a clone stamp the picture it copies from at this moment.
#[derive(Debug)]
pub(crate) struct Entry {
    pub stroke: Arc<Stroke>,
    pub part: Part,
    pub source: Option<Arc<Picture>>,
}

#[derive(Debug)]
pub(crate) struct Frame {
    pub width: u32,
    pub height: u32,
    pub strokes: Vec<Entry>,
}

fn size(map: &Map<String, Value>) -> Result<(u32, u32), Error> {
    let list = json::array(map, "size", "frame", 2)?;
    let side = |index: usize| {
        let value = list.get(index).and_then(Value::as_f64).filter(|side| side.fract() == 0.0 && *side >= 1.0 && *side <= 1e9);
        value.map(|side| side as u32).ok_or_else(|| invalid("frame.size", "expected two whole numbers [width, height]"))
    };
    let (width, height) = (side(0)?, side(1)?);
    check_size(width, height)?;
    Ok((width, height))
}

fn strokes(map: &Map<String, Value>, at: &str, store: &Store) -> Result<Vec<Entry>, Error> {
    let list = json::array(map, "strokes", at, MAX_STROKES)?;
    let mut found = Vec::with_capacity(list.len());
    for (index, value) in list.iter().enumerate() {
        let at = || format!("{at}.strokes[{index}]");
        let (key, part, source) = match value {
            Value::String(key) => (key.as_str(), Part::Whole, None),
            _ => {
                let at = at();
                let map = json::object(value, &at, &["key", "until", "start", "end", "source"])?;
                let key = json::text(map, "key", &at)?.ok_or_else(|| invalid(&format!("{at}.key"), "missing"))?;
                let part = if map.contains_key("until") {
                    if map.contains_key("start") || map.contains_key("end") {
                        return Err(invalid(&at, "either until or start and end"));
                    }
                    Part::Until(json::number(map, "until", &at, (-1e9, 1e9), None)?)
                } else {
                    let start = json::number(map, "start", &at, (-1e9, 1e9), Some(0.0))?.clamp(0.0, 1.0);
                    let end = json::number(map, "end", &at, (-1e9, 1e9), Some(1.0))?.clamp(0.0, 1.0);
                    if start == 0.0 && end == 1.0 { Part::Whole } else { Part::Between(start, end) }
                };
                (key, part, json::text(map, "source", &at)?)
            }
        };
        let stroke = store.stroke(key).ok_or_else(|| invalid(&at(), format!("stroke {key:?} is not registered")))?;
        let source = match (&stroke.style.tool, source) {
            (Tool::Clone(_), Some(key)) => Some(picture(key, &at(), store)?),
            (Tool::Clone(_), None) => return Err(invalid(&at(), "a clone stamp needs a source")),
            (_, Some(_)) => return Err(invalid(&at(), "only a clone stamp has a source")),
            (_, None) => None,
        };
        found.push(Entry { stroke, part, source });
    }
    Ok(found)
}

pub(crate) fn picture(key: &str, at: &str, store: &Store) -> Result<Arc<Picture>, Error> {
    store.picture(key).ok_or_else(|| invalid(&format!("{at}.source"), format!("picture {key:?} is not registered")))
}

impl Frame {
    /// `{"v": 1, "size": [W, H], "strokes": [...]}`.
    pub fn parse(text: &str, store: &Store) -> Result<Self, Error> {
        let value = json::parse(text)?;
        let map = json::object(&value, "frame", &["v", "size", "strokes"])?;
        json::version(map, "frame")?;
        let (width, height) = size(map)?;
        Ok(Self { width, height, strokes: strokes(map, "frame", store)? })
    }
}

/// A neighbouring drawing shown faintly while editing.
#[derive(Debug)]
pub(crate) struct Skin {
    pub frame: Frame,
    pub opacity: f64,
    /// Red, green, blue (0..1) and how far the drawing's own colours move towards them.
    pub tint: [f64; 4],
}

/// `{"v": 1, "size": [W, H], "skins": [{"strokes": [...], "opacity": o, "tint": [r, g, b, amount]}]}`.
pub(crate) fn parse_onion(text: &str, store: &Store) -> Result<(u32, u32, Vec<Skin>), Error> {
    let value = json::parse(text)?;
    let map = json::object(&value, "frame", &["v", "size", "skins"])?;
    json::version(map, "frame")?;
    let (width, height) = size(map)?;
    let mut skins = Vec::new();
    for (index, value) in json::array(map, "skins", "frame", 64)?.iter().enumerate() {
        let at = format!("frame.skins[{index}]");
        let map = json::object(value, &at, &["strokes", "opacity", "tint"])?;
        let mut tint = [0.0; 4];
        if map.contains_key("tint") {
            let list = json::array(map, "tint", &at, 4)?;
            if list.len() != 4 {
                return Err(invalid(&format!("{at}.tint"), "expected 4 numbers [r, g, b, amount]"));
            }
            for (slot, value) in tint.iter_mut().zip(list) {
                *slot = json::as_number(value, &format!("{at}.tint"))?.clamp(0.0, 1.0);
            }
        }
        skins.push(Skin {
            frame: Frame { width, height, strokes: strokes(map, &at, store)? },
            opacity: json::number(map, "opacity", &at, (0.0, 1.0), Some(1.0))?,
            tint,
        });
    }
    Ok((width, height, skins))
}
