//! Reading fields without trusting them, and JSON text that hashes the same as Python's.
use crate::{Error, LATEST_MS, Result, need};
use serde_json::{Map, Number, Value};
use sha2::{Digest, Sha256};

pub type Object = Map<String, Value>;

/// `json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))`
pub fn canonical(value: &Value) -> String {
    let mut out = String::new();
    write(value, &mut out);
    out
}

fn write(value: &Value, out: &mut String) {
    match value {
        Value::Number(n) => out.push_str(&number(n)),
        Value::Array(rows) => {
            out.push('[');
            for (i, row) in rows.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write(row, out);
            }
            out.push(']');
        }
        Value::Object(map) => {
            // Sorted here: another crate may have turned on serde_json's preserve_order.
            let mut rows: Vec<_> = map.iter().collect();
            rows.sort_by(|a, b| a.0.cmp(b.0));
            out.push('{');
            for (i, (key, row)) in rows.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                out.push_str(&Value::from(key.as_str()).to_string());
                out.push(':');
                write(row, out);
            }
            out.push('}');
        }
        plain => out.push_str(&plain.to_string()),
    }
}

fn number(n: &Number) -> String {
    let text = n.to_string();
    if text.contains(['.', 'e', 'E']) {
        text.parse().map_or(text, float)
    } else if text == "-0" {
        "0".into()
    } else {
        text
    }
}

/// Python's `repr(float)`: the same shortest digits as Rust, another way to write the exponent.
fn float(x: f64) -> String {
    if x.is_infinite() {
        return if x > 0.0 { "Infinity" } else { "-Infinity" }.into(); // as json.dumps has it
    }
    let short = format!("{x:e}");
    let (digits, power) = short.split_once('e').unwrap_or((&short, "0"));
    let power: i32 = power.parse().unwrap_or(0);
    if (-4..16).contains(&power) {
        let plain = x.to_string();
        return if plain.contains('.') {
            plain
        } else {
            plain + ".0"
        };
    }
    let sign = if power < 0 { '-' } else { '+' };
    format!("{digits}e{sign}{:02}", power.abs())
}

/// The first `length` hex digits of the SHA-256.
pub fn sha(text: &str, length: usize) -> String {
    let mut hex: String = Sha256::digest(text)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    hex.truncate(length);
    hex
}

pub fn time(value: Option<&Value>, class: &'static str, name: &str) -> Result<i64> {
    value
        .and_then(Value::as_i64)
        .filter(|t| (0..=LATEST_MS).contains(t))
        .ok_or_else(|| Error::new(class, format!("{name} is not a time")))
}

pub fn object(value: Value, class: &'static str, name: &str) -> Result<Object> {
    match value {
        Value::Object(map) => Ok(map),
        _ => Err(Error::new(class, format!("{name} is not an object"))),
    }
}

pub fn take_time(map: &mut Object, key: &str, class: &'static str) -> Result<i64> {
    time(map.remove(key).as_ref(), class, key)
}

pub fn take_text(map: &mut Object, key: &str, class: &'static str) -> Result<String> {
    match map.remove(key) {
        Some(Value::String(text)) => Ok(text),
        _ => Err(Error::new(class, format!("{key} is not a text"))),
    }
}

pub fn versioned(map: &Object, schema: &str, what: &str) -> Result<()> {
    need(
        map.get("schema").and_then(Value::as_str) == Some(schema),
        "schema",
        format!("not a {what}"),
    )?;
    let version = map.get("version").unwrap_or(&Value::Null);
    need(
        version.as_i64() == Some(crate::VERSION),
        "version",
        format!("{what} version {version}, this program reads version 1"),
    )
}

/// What Python calls true.
pub fn truthy(value: Option<&Value>) -> bool {
    match value {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64() != Some(0.0),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(m)) => !m.is_empty(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn floats_read_like_python() {
        for (x, want) in [
            (0.0, "0.0"),
            (-0.0, "-0.0"),
            (1.0, "1.0"),
            (0.35, "0.35"),
            (0.0001, "0.0001"),
            (0.00001, "1e-05"),
            (1.5e-7, "1.5e-07"),
            (1e15, "1000000000000000.0"),
            (1e16, "1e+16"),
            (-2.5e120, "-2.5e+120"),
            (5e-324, "5e-324"),
            (f64::INFINITY, "Infinity"),
        ] {
            assert_eq!(float(x), want);
        }
    }

    #[test]
    fn text_and_order_like_python() -> serde_json::Result<()> {
        let v: Value =
            serde_json::from_str("{\"b\":[1.50,-0,1E2],\"a\":\"\\u0001\\u007f/\\\"\\n字\"}")?;
        assert_eq!(
            canonical(&v),
            "{\"a\":\"\\u0001\u{7f}/\\\"\\n字\",\"b\":[1.5,0,100.0]}"
        );
        Ok(())
    }
}
