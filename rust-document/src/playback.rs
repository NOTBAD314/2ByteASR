//! Immutable source-clock decisions for preview. No decoder ownership.
use crate::Row;
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};

fn source_tick(row: &Row, ms: i64, units_per_ms: i128) -> Result<i64> {
    ensure!(row.start <= ms && ms < row.end, "not inside source range");
    let scale = 1_000_000_000i128;
    let rate = (row.rate * scale as f64).round_ties_even() as i128;
    ensure!(rate > 0 && rate <= scale * 1000, "invalid playback rate");
    let elapsed = (ms - row.start) as i128;
    let value = elapsed * rate * units_per_ms;
    let (q, rem) = (value / scale, value % scale);
    let floor = row.source as i128 * units_per_ms + q;
    i64::try_from(floor + i128::from(2 * rem > scale || (2 * rem == scale && floor % 2 == 1)))
        .context("source time overflow")
}

pub fn sample(keys: &Value, ms: i64) -> Option<f64> {
    let keys = keys.as_array()?;
    if keys.is_empty() {
        return None;
    }
    let n = keys.partition_point(|k| k[0].as_i64().is_some_and(|t| t <= ms));
    let left = &keys[n.saturating_sub(1)];
    let a = left[1].as_f64()?;
    if n == 0 || n == keys.len() {
        return Some(a);
    }
    let next = &keys[n];
    let lo = left[0].as_i64()?;
    let hi = next[0].as_i64()?;
    if hi <= lo {
        return None;
    }
    let t = (ms - lo) as f64 / (hi - lo) as f64;
    let f = match left[2].as_str()? {
        "linear" => t,
        "hold" => 0.0,
        "ease-in" => t * t,
        "ease-out" => t * (2.0 - t),
        "ease-in-out" => {
            if t < 0.5 {
                2.0 * t * t
            } else {
                1.0 - 2.0 * (1.0 - t).powi(2)
            }
        }
        _ => return None,
    };
    Some(a + (next[1].as_f64()? - a) * f)
}

pub fn describe(r: &Row, at: i64, mut v: Value) -> Result<Value> {
    if r.kind == "cue" {
        return Ok(v);
    }
    let us = source_tick(r, at, 1000)?;
    v["source_us"] = json!(us);
    if r.kind == "audio" {
        v["sample_48k"] = json!(source_tick(r, at, 48)?);
    } else {
        let mut transform = r.extra["transform"].clone();
        if !transform.is_object() {
            transform = json!({});
        }
        if let Some(fields) = r
            .extra
            .pointer("/effects/video_keyframes")
            .and_then(Value::as_object)
        {
            for (k, keys) in fields {
                if let Some(value) = sample(keys, source_tick(r, at, 1)?) {
                    transform[k] = json!(value);
                } else {
                    v["requires_compositor"] = json!(true);
                }
            }
        }
        v["transform"] = transform;
    }
    Ok(v)
}

pub fn set_keyframe(row: &mut Row, cmd: &Value) -> Result<()> {
    ensure!(row.kind == "video", "expected video");
    let field = cmd["field"].as_str().context("keyframe field required")?;
    let (lo, hi) = match field {
        "scale_x" | "scale_y" => (0.01, 20.),
        "position_x" | "position_y" => (-4., 5.),
        "rotation" => (-36000., 36000.),
        "opacity" => (0., 1.),
        _ => anyhow::bail!("unsupported keyframe field"),
    };
    let t = cmd["source_ms"].as_i64().context("source_ms required")?;
    ensure!(
        t >= row.source && ((t - row.source) as f64) < (row.end - row.start) as f64 * row.rate,
        "key outside clip"
    );
    let effects = std::sync::Arc::make_mut(&mut row.extra)
        .as_object_mut()
        .context("invalid row")?
        .entry("effects")
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .context("invalid effects")?;
    let fields = effects
        .entry("video_keyframes")
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .context("invalid animation")?;
    let keys = fields
        .entry(field)
        .or_insert_with(|| json!([]))
        .as_array_mut()
        .context("invalid curve")?;
    ensure!(
        keys.iter()
            .all(|k| k.as_array().is_some_and(|a| a.len() == 3)
                && k[0].as_i64().is_some()
                && k[1].as_f64().is_some()
                && k[2].is_string())
            && keys.windows(2).all(|p| p[0][0].as_i64() < p[1][0].as_i64()),
        "unsupported existing curve"
    );
    let i = keys.partition_point(|k| k[0].as_i64().unwrap() < t);
    let existing = keys.get(i).is_some_and(|k| k[0] == t);
    if cmd["remove"] == true {
        ensure!(existing, "missing key");
        keys.remove(i);
        if keys.is_empty() {
            fields.remove(field);
        }
        if fields.is_empty() {
            effects.remove("video_keyframes");
        }
    } else {
        let value = cmd["value"].as_f64().context("value required")?;
        ensure!((lo..=hi).contains(&value), "invalid keyframe value");
        let curve = cmd
            .get("curve")
            .map(|v| v.as_str().context("invalid curve"))
            .transpose()?
            .unwrap_or_else(|| {
                if existing {
                    keys[i][2].as_str().unwrap_or("")
                } else {
                    "linear"
                }
            });
        ensure!(
            (existing && cmd.get("curve").is_none())
                || matches!(
                    curve,
                    "hold" | "linear" | "ease-in" | "ease-out" | "ease-in-out"
                ),
            "unknown curve"
        );
        let key = json!([t, value, curve]);
        if existing {
            keys[i] = key;
        } else {
            keys.insert(i, key);
        }
    }
    Ok(())
}
