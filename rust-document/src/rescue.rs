use anyhow::{Result, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{self, Write},
};

// Only live block references enter a backup. Do not retain prior append frames.
fn manifest(index: &Value) -> Result<Value> {
    let mut keys = BTreeSet::new();
    let mut add = |v: &Value| -> Result<()> {
        let s = v.as_str().unwrap_or_default();
        ensure!(
            s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()),
            "invalid backup block"
        );
        keys.insert(s.to_owned());
        Ok(())
    };
    for v in index["cues"]
        .as_array()
        .ok_or_else(|| anyhow::anyhow!("missing cues"))?
    {
        add(v)?
    }
    for name in [
        "fields",
        "studio_state",
        "generation_metadata",
        "nodes",
        "journal",
    ]
    .into_iter()
    .chain(
        index["foreign"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str),
    ) {
        if let Some(group) = index[name].as_object() {
            for v in group.values() {
                add(v)?
            }
        }
    }
    ensure!(!keys.is_empty(), "empty project");
    let mut zip = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::fast());
    serde_json::to_writer(&mut zip, index)?;
    let data = zip.finish()?;
    let receipt = json!({"keys":keys,"sha":format!("{:x}",Sha256::digest(&data))});
    let mut out = io::stdout().lock();
    writeln!(out, "{receipt}")?;
    out.write_all(&data)?;
    Ok(Value::Null)
}

fn rows(v: &Value) -> BTreeMap<&str, &Value> {
    v.as_array()
        .into_iter()
        .flatten()
        .filter_map(|r| Some((r["id"].as_str()?, r)))
        .collect()
}
fn category(path: &str) -> &'static str {
    for (needle, name) in [
        ("translat", "译文"),
        ("speaker", "说话人"),
        ("keyframe", "关键帧"),
        ("gain", "音量"),
        ("volume", "音量"),
        ("style", "样式"),
        ("appearance", "样式"),
        ("effect", "效果"),
        ("rough_cut", "AI 粗剪"),
        ("ai_", "AI 操作"),
        ("asset", "素材"),
        ("media", "素材"),
        ("clips", "剪辑片段"),
        ("tracks", "轨道状态"),
        ("text", "字幕文字"),
        ("start_ms", "时间"),
        ("end_ms", "时间"),
        ("transform", "变换"),
        ("edit_sequence", "剪辑序列"),
    ] {
        if path.contains(needle) {
            return name;
        }
    }
    "其他"
}
fn walk(a: &Value, b: &Value, path: &str, out: &mut Vec<Value>) {
    if path.ends_with("/appearance_generation")
        || path.ends_with("/manual_punctuation_epoch")
        || path.ends_with("/text_alignment")
    {
        return;
    }
    if a == b {
        return;
    }
    if let (Some(x), Some(y)) = (a.as_object(), b.as_object()) {
        for k in x.keys().chain(y.keys()).collect::<BTreeSet<_>>() {
            walk(&a[k], &b[k], &format!("{path}/{k}"), out);
        }
    } else if a.is_array()
        && b.is_array()
        && rows(a).len() == a.as_array().unwrap().len()
        && rows(b).len() == b.as_array().unwrap().len()
    {
        let (x, y) = (rows(a), rows(b));
        for k in x.keys().chain(y.keys()).collect::<BTreeSet<_>>() {
            walk(
                x.get(k).unwrap_or(&&Value::Null),
                y.get(k).unwrap_or(&&Value::Null),
                &format!("{path}/{k}"),
                out,
            );
        }
        if x.keys().eq(y.keys())
            && a.as_array().unwrap().iter().map(|v| &v["id"]).ne(b
                .as_array()
                .unwrap()
                .iter()
                .map(|v| &v["id"]))
        {
            out.push(json!([category(path), path, "顺序变化"]));
        }
    } else {
        let brief = |v: &Value| v.to_string().chars().take(150).collect::<String>();
        out.push(json!([category(path), path, brief(a), brief(b)]));
    }
}
fn diff(a: &Value, b: &Value) -> Vec<Value> {
    let mut out = vec![];
    let (x, y) = (rows(&a["cues"]), rows(&b["cues"]));
    let mut sorted: Vec<_> = x.values().copied().collect();
    sorted.sort_by_key(|r| r["start_ms"].as_i64());
    let mut run: Option<(i64, i64, i64, usize)> = None;
    let flush = |r: &mut Option<(i64, i64, i64, usize)>, out: &mut Vec<Value>| {
        if let Some((d, s, e, n)) = r.take() {
            out.push(json!([
                "时间平移",
                format!("{s}–{e} ms"),
                format!("{n} 条"),
                format!("{d:+} ms")
            ]))
        }
    };
    for old in sorted {
        let id = old["id"].as_str().unwrap();
        let new = y.get(id).copied().unwrap_or(&Value::Null);
        let time = |r: &Value, k: &str| r[k].as_i64().unwrap_or(0);
        let (s, e) = (time(old, "start_ms"), time(old, "end_ms"));
        let d = time(new, "start_ms").saturating_sub(s);
        let shift = !new.is_null() && d != 0 && time(new, "end_ms").saturating_sub(e) == d;
        if !shift || run.is_some_and(|r| r.0 != d) {
            flush(&mut run, &mut out)
        }
        if new.is_null() {
            out.push(json!(["删除字幕", id, s, e]));
            continue;
        }
        if shift {
            let r = run.get_or_insert((d, s, e, 0));
            r.2 = r.2.max(e);
            r.3 += 1;
        }
        if old != new {
            let (mut u, mut v) = (old.clone(), new.clone());
            if shift {
                for k in ["start_ms", "end_ms"] {
                    u[k] = Value::Null;
                    v[k] = Value::Null
                }
            }
            walk(&u, &v, &format!("字幕/{id}"), &mut out)
        }
    }
    flush(&mut run, &mut out);
    for (id, r) in y {
        if !x.contains_key(id) {
            out.push(json!(["新增字幕", id, r["start_ms"], r["end_ms"]]))
        }
    }
    for k in [
        "media",
        "media_pool",
        "speakers",
        "video_tracks",
        "audio_tracks",
        "av_track_groups",
        "styles",
        "effects",
        "style_recipes",
        "edit_sequence",
        "studio_state",
        "generation_metadata",
        "edit_history",
    ] {
        walk(&a[k], &b[k], k, &mut out)
    }
    out
}
pub fn serve() -> Result<()> {
    let q: Value = serde_json::from_reader(io::stdin().lock())?;
    if q["op"] == "manifest" {
        manifest(&q["index"])?;
    } else {
        ensure!(q["op"] == "diff", "unknown request");
        serde_json::to_writer(io::stdout().lock(), &diff(&q["a"], &q["b"]))?;
    }
    Ok(())
}
