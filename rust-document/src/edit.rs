//! Plan a transaction against one immutable revision. No live row is mutated here.
use crate::{Delta, Document, Row};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet},
    sync::Arc,
};

fn string<'a>(v: &'a Value, k: &str) -> Result<&'a str> {
    v[k].as_str()
        .with_context(|| format!("expected string {k}"))
}
fn ms(v: &Value, k: &str) -> Result<i64> {
    v[k].as_i64()
        .with_context(|| format!("expected integer {k}"))
}
fn lookup<'a>(doc: &'a Document, id: &str) -> Result<&'a Arc<Row>> {
    doc.rows
        .get(id)
        .with_context(|| format!("missing row {id}"))
}
fn unlocked(doc: &Document, r: &Row) -> Result<()> {
    let lane = format!("{}:{}", r.kind, r.track);
    ensure!(
        !doc.tracks.get(&lane).context("missing track")?.locked,
        "locked track {lane}"
    );
    Ok(())
}
fn change(d: &mut Delta, r: &Arc<Row>, next: Option<Row>) {
    if next.as_ref() != Some(r.as_ref()) {
        d.rows.push((
            format!("{}:{}", r.kind, r.id),
            Some(r.clone()),
            next.map(Arc::new),
        ));
    }
}
fn shift(t: i64, by: i64) -> Result<i64> {
    t.checked_add(by)
        .filter(|x| *x >= 0)
        .context("time outside timeline")
}

// A move may translate a linked group but never overwrites a neighbour.
// Within a lane, original precedence of stationary clips is unchanged.
fn validate_destinations(doc: &Document, d: &Delta) -> Result<()> {
    let mut moving = HashSet::new();
    let mut lanes = HashSet::new();
    for (key, _, after) in &d.rows {
        if let Some(row) = after
            && row.kind != "cue"
        {
            moving.insert(key.as_str());
            lanes.insert((row.kind.as_str(), row.track.as_str()));
        }
    }
    if moving.is_empty() {
        return Ok(());
    }
    let mut ordered = Vec::new();
    for (k, r) in doc.rows.iter() {
        if !moving.contains(&**k) && lanes.contains(&(r.kind.as_str(), r.track.as_str())) {
            ordered.push((&r.kind, &r.track, r.start, r.end, false));
        }
    }
    for (_, _, after) in &d.rows {
        if let Some(r) = after
            && r.kind != "cue"
        {
            ordered.push((&r.kind, &r.track, r.start, r.end, true));
        }
    }
    ordered.sort_unstable();
    let mut lane = None;
    let mut last = [0; 2];
    for (ty, track, start, end, moved) in ordered {
        if lane != Some((ty, track)) {
            last = [0; 2];
            lane = Some((ty, track));
        }
        ensure!(
            start >= last[usize::from(!moved)],
            "move overlaps another clip on {track}"
        );
        if moved {
            ensure!(
                start >= last[1],
                "selected clips overlap on destination {track}"
            );
        }
        last[usize::from(moved)] = last[usize::from(moved)].max(end);
    }
    Ok(())
}
fn trim(r: &Row, a: i64, b: i64) -> Result<Row> {
    ensure!(0 <= a && a < b, "invalid interval");
    let mut n = r.clone();
    if r.kind != "cue" {
        ensure!(r.start <= a && b <= r.end, "outside source interval");
        ensure!(r.rate == 1.0, "variable speed cut unsupported");
        n.source = shift(r.source, a - r.start)?;
        shift(n.source, b - a)?;
    } else {
        n.adjust_caption_trim(a, b)?;
    }
    n.start = a;
    n.end = b;
    Ok(n)
}
// A detached group may retain a historical video ID for reconnection.
fn follows(doc: &Document, r: &Row) -> bool {
    r.kind == "audio" && !r.link.is_empty() && !doc.detached(&r.track)
}

// Expand both directions once per batch. Explicit selection of both halves
// must not move, delete or split the same row twice.
fn expand<'a>(doc: &'a Document, ids: &[&str]) -> Result<Vec<&'a Arc<Row>>> {
    let mut selected = HashMap::new();
    let mut videos = HashSet::new();
    for id in ids {
        let r = lookup(doc, id)?;
        selected.insert((r.kind.as_str(), r.id.as_str()), r);
        if r.kind == "video" {
            videos.insert(r.id.as_str());
        }
        if follows(doc, r) {
            let v = lookup(doc, &format!("video:{}", r.link))?;
            selected.insert(("video", v.id.as_str()), v);
            videos.insert(v.id.as_str());
        }
    }
    if !videos.is_empty() {
        for r in doc.rows.values() {
            if videos.contains(r.link.as_str()) && follows(doc, r) {
                selected.insert(("audio", r.id.as_str()), r);
            }
        }
    }
    let mut rows: Vec<_> = selected.into_values().collect();
    rows.sort_unstable_by_key(|r| (&r.kind, &r.id));
    for r in &rows {
        unlocked(doc, r)?;
    }
    Ok(rows)
}
fn insert(d: &mut Delta, doc: &Document, parent: &Row, mut child: Row, id: &str) -> Result<()> {
    ensure!(
        !id.is_empty() && id.trim() == id && !id.chars().any(char::is_control),
        "invalid new id"
    );
    let key = format!("{}:{}", child.kind, id);
    ensure!(
        !doc.rows.contains_key(&key) && !doc.imported_id(&key),
        "duplicate id {key}"
    );
    let lineage = crate::ancestry::capture(doc, parent, id)?;
    child.id = id.to_owned();
    Arc::make_mut(&mut child.extra)
        .as_object_mut()
        .context("invalid extra")?
        .insert("_rust_split_parent".into(), lineage);
    d.rows.push((key, None, Some(Arc::new(child))));
    Ok(())
}
fn split(doc: &Document, d: &mut Delta, cmd: &Value, id: &str) -> Result<()> {
    let at = ms(cmd, "at")?;
    let new = string(cmd, "new_id")?;
    let target = lookup(doc, id)?;
    let rows = expand(doc, &[id])?;
    for r in rows {
        let mut left = trim(r, r.start, at)?;
        let mut right = trim(r, at, r.end)?;
        if r.kind == "cue" {
            let count = r.text.chars().count();
            ensure!(count >= 2, "caption has fewer than two characters");
            let offset = if cmd.get("offset").is_some() {
                usize::try_from(ms(cmd, "offset")?)?
            } else {
                (((count as i128 * (at - r.start) as i128) / (r.end - r.start) as i128) as usize)
                    .clamp(1, count - 1)
            };
            let (byte, _) = r
                .text
                .char_indices()
                .nth(offset)
                .context("invalid split offset")?;
            ensure!(byte > 0, "empty left caption");
            right.text = left.text.split_off(byte);
            if let Some(original) = r.extra["original_text"].as_str().filter(|s| !s.is_empty()) {
                ensure!(
                    original == r.text,
                    "original caption requires a separate split offset"
                );
                Arc::make_mut(&mut left.extra)["original_text"] = json!(left.text);
                Arc::make_mut(&mut right.extra)["original_text"] = json!(right.text);
            }
        } else if follows(doc, r) {
            right.link = new.into();
        } else if !r.link.is_empty() {
            bail!("cannot split a detached audio reference")
        }
        let child = if Arc::ptr_eq(r, target) || r.kind == "video" {
            new.to_owned()
        } else {
            format!("{new}-{}", r.id)
        };
        insert(d, doc, r, right, &child)?;
        change(d, r, Some(left));
    }
    Ok(())
}
// Remove [a,b). A media clip straddling both endpoints needs a second
// source interval. A caption straddling both retains its complete text.
fn ripple(
    doc: &Document,
    d: &mut Delta,
    a: i64,
    b: i64,
    token: Option<&str>,
    fixed_audio: &[String],
    measured: Option<&Value>,
    settled: Option<&Value>,
    takes: impl Fn(&str) -> bool,
) -> Result<()> {
    ensure!(a >= 0 && b > a, "invalid ripple interval");
    let settled = match settled {
        None => None,
        Some(plans) => Some(plans.as_object().context("invalid settled captions")?),
    };
    for (caption, plan) in settled.into_iter().flatten() {
        let key = format!("cue:{caption}");
        let r = lookup(doc, &key)?;
        unlocked(doc, r)?;
        for (id, piece) in crate::words::settled(r, plan, doc.manual_wording(&key, r), a, b)? {
            match id {
                None => change(d, r, Some(piece)),
                Some(id) => insert(d, doc, r, piece, &id)?,
            }
        }
    }
    let measured = measured.filter(|_| doc.keeps_receipts());
    let by = a - b;
    // A uniform suffix is one reversible interval. Boundary fragments still
    // take the rich row path, and mixed policies use per-object validation.
    let compact = doc.can_translate_suffix(takes);
    let suffix = |id: &str| match token {
        Some(node) => format!("{id}-r{node}"),
        None => format!("{id}-r{a}-{b}"),
    };
    for (key, r) in doc.rows.iter().filter(|(_, r)| r.end > a) {
        if r.kind == "audio" && fixed_audio.contains(&r.track)
            || r.kind == "cue" && settled.is_some_and(|plans| plans.contains_key(&r.id))
        {
            continue;
        }
        if compact && r.start >= b {
            doc.check_suffix_clock(key, r, by)?;
            d.suffix = Some((a, b));
            continue;
        }
        unlocked(doc, r)?;
        let mut n = if r.start >= b {
            let mut moved = (**r).clone();
            moved.start += by;
            moved.end += by;
            moved
        } else if r.start >= a && r.end <= b {
            change(d, r, None);
            continue;
        } else if let Some(unmeasured) = measured.filter(|_| r.kind == "cue") {
            let mut pieces = crate::words::cut(r, doc.receipt(key, r)?, unmeasured, a, b)?;
            change(d, r, Some(pieces.remove(0)));
            for piece in pieces {
                let id = format!("{}-part-{}", r.id, token.unwrap_or_default());
                insert(d, doc, r, piece, &id)?;
            }
            continue;
        } else if r.kind == "cue" {
            let end = if r.end > b { r.end + by } else { a };
            let mut cut = trim(r, r.start.min(a), end)?;
            cut.adjust_caption_ripple(r, a, b)?;
            cut
        } else if r.start < a {
            if r.end > b {
                let mut child = trim(r, b, r.end)?;
                child.start = a;
                child.end += by;
                if follows(doc, r) {
                    let video = lookup(doc, &format!("video:{}", r.link))?;
                    ensure!(video.start < a && video.end > b, "misaligned linked split");
                    child.link = suffix(&r.link);
                } else if !r.link.is_empty() {
                    bail!("cannot split a detached audio reference")
                }
                insert(d, doc, r, child, &suffix(&r.id))?;
            }
            trim(r, r.start, a)?
        } else {
            let mut right = trim(r, b, r.end)?;
            right.start = a;
            right.end += by;
            right
        };
        if follows(doc, r) {
            let video = lookup(doc, &format!("video:{}", r.link))?;
            ensure!(
                video.start < a || video.end > b,
                "ripple would orphan audio"
            );
            if r.start >= a && video.start < a && video.end > b {
                n.link = suffix(&r.link);
            }
        }
        change(d, r, Some(n));
    }
    Ok(())
}
fn transform(n: &mut Row, patch: &Value) -> Result<()> {
    ensure!(n.kind == "video", "expected video");
    let fields = patch.as_object().context("invalid transform")?;
    ensure!(!fields.is_empty(), "empty transform");
    let dest = Arc::make_mut(&mut n.extra)
        .as_object_mut()
        .context("invalid extra")?
        .entry("transform")
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .context("invalid existing transform")?;
    for (key, v) in fields {
        let number = |lo: f64, hi: f64| {
            v.as_f64()
                .is_some_and(|x| x.is_finite() && (lo..=hi).contains(&x))
        };
        let valid = match key.as_str() {
            "position_x" | "position_y" => number(-4., 5.),
            "scale_x" | "scale_y" => number(0.01, 20.),
            "opacity" | "anchor_x" | "anchor_y" => number(0., 1.),
            "rotation" => number(f64::MIN, f64::MAX),
            "fit_mode" => matches!(v.as_str(), Some("contain" | "cover" | "stretch")),
            _ => false,
        };
        ensure!(valid, "invalid transform {key}");
        dest.insert(key.clone(), v.clone());
    }
    Ok(())
}
fn merge(doc: &Document, d: &mut Delta, n: &mut Row, other: &str) -> Result<()> {
    let r = lookup(doc, other)?;
    unlocked(doc, r)?;
    ensure!(
        n.kind == "cue" && r.kind == "cue" && n.track == r.track && n.end <= r.start,
        "expected ordered cues on one lane"
    );
    ensure!(
        !doc.rows.values().any(|x| x.kind == "cue"
            && x.track == n.track
            && x.id != n.id
            && x.id != r.id
            && x.start < r.end
            && x.end > n.start),
        "non-adjacent cues"
    );
    let dest = Arc::make_mut(&mut n.extra)
        .as_object_mut()
        .context("invalid extra")?;
    ensure!(
        dest.keys().all(|k| matches!(
            k.as_str(),
            "_rust_split_parent" | "original_text" | "evidence_refs"
        ) || r.extra.get(k).is_some()),
        "different caption metadata"
    );
    if dest.contains_key("original_text") || r.extra.get("original_text").is_some() {
        let original = |row: &Row| {
            row.extra["original_text"]
                .as_str()
                .filter(|s| !s.is_empty())
                .unwrap_or(&row.text)
                .to_string()
        };
        let first = dest
            .get("original_text")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .unwrap_or(&n.text);
        dest.insert(
            "original_text".into(),
            json!(format!("{first}{}", original(r))),
        );
    }
    for (k, v) in r.extra.as_object().context("invalid extra")? {
        match k.as_str() {
            "_rust_split_parent" | "original_text" => (),
            "evidence_refs" => {
                let refs = dest
                    .entry(k.clone())
                    .or_insert_with(|| json!([]))
                    .as_array_mut()
                    .context("invalid evidence")?;
                for item in v.as_array().context("invalid evidence")? {
                    if !refs.contains(item) {
                        refs.push(item.clone());
                    }
                }
            }
            _ => ensure!(dest.get(k) == Some(v), "different caption metadata: {k}"),
        }
    }
    n.text.push_str(&r.text);
    n.end = r.end;
    change(d, r, None);
    Ok(())
}

fn manual_text(row: &mut Row, cmd: &Value) -> Result<()> {
    ensure!(
        cmd["_studio_node"].is_string()
            && cmd
                .as_object()
                .is_some_and(|fields| fields.keys().all(|k| matches!(
                    k.as_str(),
                    "op" | "id" | "original" | "text" | "epoch" | "_studio_node"
                ))),
        "expected a direct Studio manual text edit"
    );
    ensure!(
        string(cmd, "original")? == row.text,
        "stale original caption text"
    );
    let text = string(cmd, "text")?;
    ensure!(
        !text.trim().is_empty() && !text.contains('\0') && text != row.text,
        "invalid or unchanged manual text"
    );
    let epoch = cmd["epoch"].as_u64().context("invalid punctuation epoch")?;
    let fields = Arc::make_mut(&mut row.extra)
        .as_object_mut()
        .context("invalid cue metadata")?;
    let generation = fields
        .get("appearance_generation")
        .map_or(Some(0), Value::as_u64)
        .and_then(|n| n.checked_add(1))
        .context("invalid appearance generation")?;
    ensure!(
        fields.get("transform").is_none_or(Value::is_object)
            && fields.get("original_text").is_none_or(Value::is_string),
        "invalid caption source metadata"
    );
    let appearance = fields
        .entry("appearance_override")
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .context("invalid appearance override")?;
    ensure!(
        appearance
            .get("text_alignment")
            .is_none_or(Value::is_object)
            && appearance
                .get("manual_punctuation_epoch")
                .is_none_or(Value::is_u64)
            && appearance.get("original").is_none_or(Value::is_object),
        "invalid text metadata"
    );
    appearance.insert("manual_punctuation_epoch".into(), json!(epoch));
    appearance.insert(
        "text_alignment".into(),
        json!({"text":text,"status":"needs_alignment"}),
    );
    fields.insert("appearance_generation".into(), json!(generation));
    row.text = text.to_owned();
    row.manual_text = true;
    Ok(())
}

pub fn prepare(doc: &Document, cmd: &Value) -> Result<Delta> {
    prepare_scoped(doc, cmd, &[])
}

pub(crate) fn prepare_scoped(doc: &Document, cmd: &Value, fixed_audio: &[String]) -> Result<Delta> {
    let mut d = Delta::default();
    let op = string(cmd, "op")?;
    match op {
        "lock" | "visibility" => {
            let id = string(cmd, "id")?;
            let t = doc.tracks.get(id).context("missing track")?;
            let mut n = (**t).clone();
            if op == "lock" {
                n.locked = cmd["locked"].as_bool().context("expected locked")?;
            } else {
                ensure!(!t.locked, "locked track {id}");
                n.enabled = cmd["enabled"].as_bool().context("expected enabled")?;
            }
            ensure!(n != **t, "no changes");
            d.tracks.push((id.into(), t.clone(), Arc::new(n)));
        }
        "move" | "delete" => {
            let ids = cmd["ids"]
                .as_array()
                .context("expected ids")?
                .iter()
                .map(|v| v.as_str().context("invalid id"))
                .collect::<Result<Vec<_>>>()?;
            for r in expand(doc, &ids)? {
                let n = if op == "move" {
                    let by = ms(cmd, "by")?;
                    let mut n = (**r).clone();
                    n.start = shift(n.start, by)?;
                    n.end = shift(n.end, by)?;
                    if let Some(to) = cmd.get("target_track") {
                        let target = to.as_str().context("invalid destination")?;
                        ensure!(
                            r.kind == "cue"
                                || (r.kind == "audio"
                                    && r.link.is_empty()
                                    && doc.audio_owner(&r.track).is_none()
                                    && doc.audio_owner(target).is_none())
                                || (r.kind == "video"
                                    && !doc.rows.values().any(|a| a.link == r.id)),
                            "moving linked media between tracks requires explicit relinking"
                        );
                        n.track = target.to_owned();
                        unlocked(doc, &n)?;
                    }
                    Some(n)
                } else {
                    None
                };
                change(&mut d, r, n);
            }
        }
        "ripple" => ripple(
            doc,
            &mut d,
            ms(cmd, "start")?,
            ms(cmd, "end")?,
            cmd["_studio_node"].as_str(),
            fixed_audio,
            cmd.get("unmeasured"),
            cmd.get("settled"),
            |field| crate::model::along::takes(cmd, field),
        )?,
        "q" | "w" => {
            let r = lookup(doc, string(cmd, "id")?)?;
            let at = ms(cmd, "at")?;
            ensure!(r.start < at && at < r.end, "cut outside row");
            let (a, b) = if op == "q" {
                (r.start, at)
            } else {
                (at, r.end)
            };
            let node = cmd["_studio_node"].as_str();
            ripple(doc, &mut d, a, b, node, fixed_audio, None, None, |_| false)?;
        }
        "split" => split(doc, &mut d, cmd, string(cmd, "id")?)?,
        "timing" | "trim_start" | "trim_end" => {
            let id = string(cmd, "id")?;
            for r in expand(doc, &[id])? {
                let (a, b) = match op {
                    "trim_start" => (ms(cmd, "at")?, r.end),
                    "trim_end" => (r.start, ms(cmd, "at")?),
                    _ => (ms(cmd, "start")?, ms(cmd, "end")?),
                };
                change(&mut d, r, Some(trim(r, a, b)?));
            }
        }
        _ => {
            let r = lookup(doc, string(cmd, "id")?)?;
            unlocked(doc, r)?;
            let mut n = (**r).clone();
            match op {
                "text" if r.kind == "cue" => n.text = string(cmd, "text")?.into(),
                "manual_text" if r.kind == "cue" => manual_text(&mut n, cmd)?,
                "merge" => merge(doc, &mut d, &mut n, string(cmd, "other")?)?,
                "style" if r.kind == "cue" => {
                    let style = string(cmd, "style_id")?;
                    ensure!(!style.trim().is_empty(), "empty style");
                    Arc::make_mut(&mut n.extra)
                        .as_object_mut()
                        .context("invalid extra")?
                        .insert("style_id".into(), json!(style));
                }
                "transform" => transform(&mut n, &cmd["transform"])?,
                "keyframe" => crate::playback::set_keyframe(&mut n, cmd)?,
                "gain" if r.kind == "audio" => {
                    n.gain = cmd["gain"].as_f64().context("invalid gain")?;
                    ensure!((-60.0..=24.0).contains(&n.gain), "gain outside range");
                }
                "link" if r.kind == "audio" => {
                    n.link = string(cmd, "link")?.into();
                    ensure!(n.link != r.link, "no changes");
                    ensure!(
                        !doc.detached(&r.track),
                        "detached group needs track-level relinking"
                    );
                    let lane = &doc.tracks[&format!("audio:{}", r.track)];
                    ensure!(
                        lane.extra["stream_ordinal"].as_i64().unwrap_or(-1) < 0,
                        "cannot relink a stream lane"
                    );
                    let group = doc.group_id(&r.track);
                    for (link, enable) in [(&r.link, false), (&n.link, true)] {
                        if link.is_empty() {
                            continue;
                        }
                        let v = lookup(doc, &format!("video:{link}"))?;
                        unlocked(doc, v)?;
                        ensure!(
                            doc.audio_owner(&r.track).is_none_or(|t| t == v.track),
                            "wrong video lane"
                        );
                        ensure!(
                            !doc.rows.values().any(|x| x.kind == "audio"
                                && x.id != r.id
                                && x.link == *link
                                && follows(doc, x)),
                            "multiple audio streams"
                        );
                        if enable {
                            ensure!(
                                v.asset == r.asset
                                    && v.start == r.start
                                    && v.end == r.end
                                    && v.source == r.source
                                    && v.rate == r.rate,
                                "linked audio requires matching media and intervals"
                            );
                        }
                        let mut owner = (**v).clone();
                        if owner.extra["audio_enabled"].as_bool().unwrap_or(true) != enable {
                            Arc::make_mut(&mut owner.extra)["audio_enabled"] = json!(enable);
                            change(&mut d, v, Some(owner));
                        }
                    }
                    Arc::make_mut(&mut n.extra)["link_group_id"] = json!(if n.link.is_empty() {
                        ""
                    } else {
                        group.unwrap_or("")
                    });
                }
                _ => bail!("unsupported {op} on {}", r.kind),
            }
            change(&mut d, r, Some(n));
        }
    }
    if op == "move" {
        validate_destinations(doc, &d)?;
    }
    ensure!(
        d.suffix.is_some() || !d.rows.is_empty() || !d.tracks.is_empty(),
        "no changes"
    );
    Ok(d)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn linked_locked_and_detached() -> Result<()> {
        let mut data = json!({"schema_version":1,"media":{},
          "av_track_groups":[{"video_track_id":"V1","audio_track_id":"A1","linked":true,"id":"g"}],
          "video_tracks":[{"id":"V1","clips":[{"id":"v","asset_id":"m","source_out_ms":100,"effects":{"opaque":[1]}}]}],
          "audio_tracks":[{"id":"A1","locked":true,"clips":[{"id":"a","asset_id":"m","source_out_ms":100,"linked_video_clip_id":"v","link_group_id":"g"}]}]});
        let split = json!({"op":"split","id":"video:v","at":50,"new_id":"x"});
        for (linked, locked, count) in [(true, true, 0), (false, true, 2), (true, false, 4)] {
            data["av_track_groups"][0]["linked"] = json!(linked);
            data["audio_tracks"][0]["locked"] = json!(locked);
            let doc = crate::model::parse(&serde_json::to_vec(&data)?)?;
            let result = prepare(&doc, &split);
            assert_eq!(doc.rows["video:v"].end, 100);
            if count == 0 {
                assert!(result.is_err());
                continue;
            }
            let delta = result?;
            assert_eq!(delta.rows.len(), count);
            let child = delta
                .rows
                .iter()
                .find(|x| x.0 == "video:x")
                .unwrap()
                .2
                .as_ref()
                .unwrap();
            assert_eq!(child.source, 50);
            assert_eq!(child.extra["effects"]["opaque"], json!([1]));
        }
        Ok(())
    }
}
