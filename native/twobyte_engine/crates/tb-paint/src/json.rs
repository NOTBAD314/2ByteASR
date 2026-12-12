//! Reading JSON by hand, so that every refusal names the field: `strokes[2].until: expected a
//! number, found a string`. Unknown fields are refused; a misspelt key is an error, not a default.

use std::fmt::Display;

use serde_json::{Map, Value};

use crate::Error;

/// Largest magnitude of any number: far beyond a real layer, small enough to never overflow.
const MAX_ABS: f64 = 1e9;

pub(crate) fn invalid(at: &str, what: impl Display) -> Error {
    Error::Invalid(format!("{at}: {what}"))
}

pub(crate) fn kind(value: &Value) -> &'static str {
    match value {
        Value::Null => "null",
        Value::Bool(_) => "a boolean",
        Value::Number(_) => "a number",
        Value::String(_) => "a string",
        Value::Array(_) => "an array",
        Value::Object(_) => "an object",
    }
}

pub(crate) fn parse(text: &str) -> Result<Value, Error> {
    serde_json::from_str(text).map_err(|why| Error::Json(why.to_string()))
}

pub(crate) fn object<'a>(value: &'a Value, at: &str, allowed: &[&str]) -> Result<&'a Map<String, Value>, Error> {
    let map = value.as_object().ok_or_else(|| invalid(at, format!("expected an object, found {}", kind(value))))?;
    if let Some(key) = map.keys().find(|key| !allowed.contains(&key.as_str())) {
        return Err(invalid(at, format!("unknown field {key:?} (known: {})", allowed.join(", "))));
    }
    Ok(map)
}

pub(crate) fn array<'a>(map: &'a Map<String, Value>, key: &str, at: &str, most: usize) -> Result<&'a [Value], Error> {
    let at = format!("{at}.{key}");
    let value = map.get(key).ok_or_else(|| invalid(&at, "missing"))?;
    let list = value.as_array().ok_or_else(|| invalid(&at, format!("expected an array, found {}", kind(value))))?;
    if list.len() > most {
        return Err(invalid(&at, format!("{} entries, at most {most}", list.len())));
    }
    Ok(list)
}

pub(crate) fn as_number(value: &Value, at: &str) -> Result<f64, Error> {
    let number = value.as_f64().ok_or_else(|| invalid(at, format!("expected a number, found {}", kind(value))))?;
    if !number.is_finite() || number.abs() > MAX_ABS {
        return Err(invalid(at, format!("{number} is out of range (at most {MAX_ABS:e} in magnitude)")));
    }
    Ok(number)
}

/// A number from `low` to `high`; `default` is used when the key is absent.
pub(crate) fn number(
    map: &Map<String, Value>,
    key: &str,
    at: &str,
    (low, high): (f64, f64),
    default: Option<f64>,
) -> Result<f64, Error> {
    let at = format!("{at}.{key}");
    let value = match (map.get(key), default) {
        (Some(value), _) => as_number(value, &at)?,
        (None, Some(default)) => return Ok(default),
        (None, None) => return Err(invalid(&at, "missing")),
    };
    if value < low || value > high {
        return Err(invalid(&at, format!("must be from {low} to {high}, found {value}")));
    }
    Ok(value)
}

pub(crate) fn boolean(map: &Map<String, Value>, key: &str, at: &str, default: bool) -> Result<bool, Error> {
    match map.get(key) {
        None => Ok(default),
        Some(Value::Bool(value)) => Ok(*value),
        Some(other) => Err(invalid(&format!("{at}.{key}"), format!("expected true or false, found {}", kind(other)))),
    }
}

pub(crate) fn text<'a>(map: &'a Map<String, Value>, key: &str, at: &str) -> Result<Option<&'a str>, Error> {
    match map.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(text)) => Ok(Some(text)),
        Some(other) => Err(invalid(&format!("{at}.{key}"), format!("expected a string, found {}", kind(other)))),
    }
}

/// A string field, one of `choices`; the first one is used when the key is absent.
pub(crate) fn choice<'a>(map: &Map<String, Value>, key: &str, at: &str, choices: &[&'a str]) -> Result<&'a str, Error> {
    let Some(given) = text(map, key, at)? else { return Ok(choices[0]) };
    choices
        .iter()
        .copied()
        .find(|known| *known == given)
        .ok_or_else(|| invalid(&format!("{at}.{key}"), format!("{given:?} is not one of {}", choices.join(", "))))
}

pub(crate) fn version(map: &Map<String, Value>, at: &str) -> Result<(), Error> {
    let found = map.get("v").and_then(Value::as_u64);
    if found != Some(u64::from(crate::FORMAT)) {
        return Err(invalid(&format!("{at}.v"), format!("this kernel reads version {}, found {:?}", crate::FORMAT, map.get("v"))));
    }
    Ok(())
}
