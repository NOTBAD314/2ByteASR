//! Expectations are derived from the pre-edit rows, not the patch the worker emitted.
use super::{Op, Turn};
use anyhow::{Result, ensure};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use twobyte_timeline::{Clip, Timeline};

pub fn rows<'a>(root: &'a Value, field: &str) -> &'a [Value] {
    root[field].as_array().map(Vec::as_slice).unwrap_or(&[])
}

pub fn ms(row: &Value, key: &str) -> i64 {
    row[key].as_i64().unwrap_or(-1)
}

pub fn id(row: &Value) -> &str {
    row["id"].as_str().unwrap_or_default()
}

pub fn clips<'a>(root: &'a Value, group: &str, lane: usize) -> &'a [Value] {
    rows(&root[group][lane], "clips")
}

pub fn locked(root: &Value, speaker: &str) -> bool {
    ["locked_speakers", "subtitle_track_locks"]
        .into_iter()
        .any(|name| {
            rows(&root["studio_state"], name)
                .iter()
                .any(|s| s == speaker)
        })
}

fn by_id<'a>(list: &'a [Value], name: &str) -> Option<&'a Value> {
    list.iter().find(|r| id(r) == name)
}

fn same_place(v: &Value, a: &Value) -> bool {
    [
        "source_in_ms",
        "source_out_ms",
        "timeline_in_ms",
        "timeline_out_ms",
        "asset_id",
    ]
    .iter()
    .all(|&f| v[f] == a[f])
        && v["playback_rate"].as_f64().unwrap_or(1.) == a["playback_rate"].as_f64().unwrap_or(1.)
}

// I01-I04. The generated film has disjoint cues and one-to-one linked A/V.
pub fn shape(root: &Value) -> Result<()> {
    let mut ids = BTreeSet::new();
    let mut last = 0;
    for cue in rows(root, "cues") {
        let (start, end) = (ms(cue, "start_ms"), ms(cue, "end_ms"));
        ensure!(
            !id(cue).is_empty() && ids.insert(id(cue)),
            "I01 duplicate cue: {cue}"
        );
        ensure!(
            start >= last && end > start,
            "I02 invalid cue clock: {last}, {cue}"
        );
        last = end;
    }
    for group in ["video_tracks", "audio_tracks"] {
        let mut keys = BTreeSet::new();
        for lane in rows(root, group) {
            last = 0;
            for row in rows(lane, "clips") {
                ensure!(
                    !id(row).is_empty() && keys.insert(id(row)),
                    "I01 duplicate clip: {row}"
                );
                let (a, b) = (ms(row, "timeline_in_ms"), ms(row, "timeline_out_ms"));
                let (x, y) = (ms(row, "source_in_ms"), ms(row, "source_out_ms"));
                let rate = row["playback_rate"].as_f64().unwrap_or(1.);
                ensure!(
                    a >= last
                        && a < b
                        && x >= 0
                        && x < y
                        && rate.is_finite()
                        && rate > 0.
                        && ((y - x) as f64 / rate).round_ties_even() as i64 == b - a,
                    "I03 invalid clip time: {last} {row}"
                );
                last = b;
            }
        }
    }
    let (video, audio) = (
        clips(root, "video_tracks", 0),
        clips(root, "audio_tracks", 0),
    );
    ensure!(
        video.len() == audio.len()
            && video
                .iter()
                .zip(audio)
                .all(|(v, a)| a["linked_video_clip_id"] == v["id"] && same_place(v, a)),
        "I04 linked A/V drift: {video:?} {audio:?}"
    );
    Ok(())
}

// I05-I07. An unlock changes the lock bit only. Checkout intentionally changes policies.
pub fn retained(old: &Value, new: &Value, op: Op) -> Result<()> {
    for group in ["video_tracks", "audio_tracks"] {
        for (i, track) in rows(old, group).iter().enumerate() {
            ensure!(
                track["locked"] != true || track["clips"] == new[group][i]["clips"],
                "I05 changed locked media: {}",
                id(track)
            );
        }
    }
    let bank = |r: &Value| r["generation_metadata"]["translations"].clone();
    let (before, after) = (bank(old), bank(new));
    for c in rows(old, "cues") {
        let key = id(c);
        let next = by_id(rows(new, "cues"), key);
        if locked(old, c["speaker_id"].as_str().unwrap_or("")) {
            ensure!(
                next == Some(c)
                    && before[key] == after[key]
                    && old["generation_metadata"]["translation_records"]["records"][key]
                        == new["generation_metadata"]["translation_records"]["records"][key]
                    && old["studio_state"]["manual_caption_text"][key]
                        == new["studio_state"]["manual_caption_text"][key],
                "I05 changed locked cue: {key}"
            );
        }
        if let Some(row) = next {
            let said = &old["studio_state"]["manual_caption_text"][key];
            // A split alone can temporarily project a different string. Joining
            // the unedited halves back to their base is not a user's text edit.
            let typed = c["appearance_override"]["manual_punctuation_epoch"].is_u64();
            if typed || key == "c0" || (!said.is_null() && !matches!(op, Op::Merge | Op::Divide)) {
                ensure!(
                    new["studio_state"]["manual_caption_text"][key] == row["text"],
                    "I06 lost manual wording: {key} {said} -> {}",
                    row["text"]
                );
            }
            if op != Op::Translate {
                ensure!(
                    before[key] == after[key]
                        && old["generation_metadata"]["translation_records"]["records"][key]
                            == new["generation_metadata"]["translation_records"]["records"][key],
                    "I07 lost translation or manual clear: {key}"
                );
            }
        }
    }
    let records = &new["generation_metadata"]["translation_records"]["records"];
    for key in [&after, records]
        .into_iter()
        .flat_map(|bank| bank.as_object().into_iter().flat_map(|m| m.keys()))
    {
        ensure!(
            by_id(rows(new, "cues"), key).is_some(),
            "I07 orphan translation: {key}"
        );
    }
    Ok(())
}

pub fn edited(old: &Value, new: &Value, cmd: &Value, op: Op) -> Result<()> {
    let before = rows(old, "cues");
    let after = rows(new, "cues");
    if op == Op::Lock {
        let media = match cmd["id"].as_str() {
            Some("video:V1") => Some(&new["video_tracks"][0]),
            Some("audio:A1") => Some(&new["audio_tracks"][0]),
            Some("audio:A2") => Some(&new["audio_tracks"][1]),
            _ => None,
        };
        if let Some(track) = media {
            ensure!(
                track["locked"] == cmd["locked"],
                "I05 media lock not applied: {cmd}"
            );
        }
    }
    if op == Op::Visibility {
        ensure!(
            (new["studio_state"]["subtitle_track_visibility"]["S01"] != false)
                == (cmd["enabled"] == true),
            "I05 visibility mismatch: {cmd}"
        );
    }
    if let Some(key) = cmd["id"].as_str().and_then(|s| s.strip_prefix("cue:")) {
        if op == Op::Text {
            ensure!(
                new["studio_state"]["manual_caption_text"][key] == cmd["text"]
                    && by_id(after, key).is_some_and(|r| r["text"] == cmd["text"]
                        && r["appearance_override"]["manual_punctuation_epoch"] == 0),
                "I06 missing manual flag: {key}"
            );
        }
        if op == Op::Lock {
            ensure!(
                Some(locked(new, key)) == cmd["locked"].as_bool(),
                "I05 lock not applied: {key}"
            );
        }
    }
    if op == Op::Ripple || op == Op::Highlight {
        let (a, b) = (ms(cmd, "start"), ms(cmd, "end"));
        let clock = |t: i64| t - (t - a).clamp(0, b - a);
        let mut expected = 0;
        for c in before {
            let (x, y) = (clock(ms(c, "start_ms")), clock(ms(c, "end_ms")));
            let result = by_id(after, id(c));
            if x == y {
                ensure!(result.is_none(), "I08 deleted cue came back: {}", id(c));
            } else {
                expected += 1;
                ensure!(
                    result.is_some_and(|r| (ms(r, "start_ms"), ms(r, "end_ms")) == (x, y)
                        && r["text"] == c["text"]
                        && r["speaker_id"] == c["speaker_id"]),
                    "I08 ripple clock drift: {} wanted {x}..{y}, got {result:?}",
                    id(c)
                );
            }
        }
        ensure!(expected == after.len(), "I08 unexpected caption count");
    }
    match op {
        Op::Divide | Op::Merge => {
            let text = |items: &[Value]| -> String {
                items.iter().filter_map(|r| r["text"].as_str()).collect()
            };
            let count = if op == Op::Divide {
                before.len() + 1
            } else {
                before.len() - 1
            };
            ensure!(
                after.len() == count && text(before) == text(after),
                "I09 caption splice lost text"
            );
        }
        Op::Text => (),
        Op::Ripple | Op::Highlight => (),
        _ => ensure!(before == after, "I09 unrequested caption edit"),
    }
    Ok(())
}

/// Compare actual split/ripple geometry and both history directions to Studio. The
/// second audio lane can be retimed, so direct source arithmetic is tested on V1/A1.
pub fn timeline(old: &Value, new: &Value, turn: Turn, native: Option<&Value>) -> Result<()> {
    let mut keys = BTreeMap::new();
    let mut project = |root: &Value| {
        let mut result = Vec::new();
        for (track, group) in [(1, "video_tracks"), (2, "audio_tracks")] {
            for r in clips(root, group, 0) {
                let fresh = keys.len() as i64 + 1;
                result.push(Clip {
                    id: *keys.entry((track, id(r).to_owned())).or_insert(fresh),
                    track,
                    start: ms(r, "timeline_in_ms"),
                    end: ms(r, "timeline_out_ms"),
                    source: ms(r, "source_in_ms"),
                });
            }
        }
        result.sort_by_key(|c| c.key());
        result
    };
    let before = project(old);
    let after = project(new);
    let mut index = Timeline::default();
    let err = |code| anyhow::anyhow!("I10 timeline refusal: {code}");
    index.apply(&before, &[], false).map_err(err)?;
    match native {
        Some(cmd) if cmd["op"] == "ripple" => {
            let (a, b) = (ms(cmd, "start"), ms(cmd, "end"));
            let mut pairs = vec![];
            for row in before.iter().filter(|c| c.start < a && c.end > b) {
                let right = after
                    .iter()
                    .find(|c| c.track == row.track && c.start == a)
                    .ok_or_else(|| anyhow::anyhow!("I10 missing right side: {row:?}"))?;
                pairs.push([row.id, right.id]);
            }
            index.ripple(a, b, &[1, 2], &pairs).map_err(err)?;
        }
        Some(cmd) if cmd["op"] == "split" && turn.op == Op::Split => {
            let at = ms(cmd, "at");
            for row in before.iter().filter(|c| c.start < at && c.end > at) {
                let right = after
                    .iter()
                    .find(|c| c.track == row.track && c.start == at)
                    .ok_or_else(|| anyhow::anyhow!("I10 missing split side: {row:?}"))?;
                index.split(row.id, at, right.id).map_err(err)?;
            }
        }
        _ => {
            let gone: Vec<_> = before
                .iter()
                .filter(|r| !after.iter().any(|n| n.id == r.id))
                .map(|r| r.id)
                .collect();
            index.apply(&after, &gone, true).map_err(err)?;
        }
    }
    let all = |t: &Timeline| t.query(0, 0, i64::MAX);
    ensure!(
        all(&index) == after,
        "I10 geometry mismatch: {:?} vs {after:?}",
        all(&index)
    );
    let at = turn.pick(12001) as i64;
    for track in [0, 1, 2] {
        let active: Vec<_> = after
            .iter()
            .copied()
            .filter(|c| track == 0 || c.track == track)
            .collect();
        let present: Vec<_> = active
            .iter()
            .copied()
            .filter(|c| c.start <= at && c.end > at)
            .collect();
        let closest = active
            .iter()
            .flat_map(|c| [c.start, c.end])
            .filter(|&n| n.abs_diff(at) <= 125)
            .min_by_key(|&n| (n.abs_diff(at), n));
        ensure!(
            index.query(track, at, at + 1) == present && index.snap(track, at, 125, -1) == closest,
            "I10 query or snap: {track} @ {at}"
        );
    }
    let depth = index.history_stats()[0];
    for _ in 0..depth {
        index.history(false).map_err(err)?;
    }
    ensure!(all(&index) == before, "I10 timeline undo");
    for _ in 0..depth {
        index.history(true).map_err(err)?;
    }
    ensure!(all(&index) == after, "I10 timeline redo");
    Ok(())
}
