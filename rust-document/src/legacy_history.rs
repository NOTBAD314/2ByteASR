//! Read-only navigation of the imported journal. Only an explicit checkout
//! traverses legacy deltas. Current edits remain untouched, even on failure.
use super::{Document, JOURNAL, write_open_object};
use crate::fields;
use anyhow::{Context, Result, bail, ensure};
use blake2::Digest as _;
use serde::Deserialize;
use serde_json::{Value, json, value::RawValue};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashSet};
use std::io::Read;

const ROOT: &str = "root";
#[derive(Deserialize)]
struct Graph<'a> {
    head: String,
    #[serde(borrow)]
    nodes: BTreeMap<String, Node<'a>>,
}
#[derive(Deserialize)]
struct Node<'a> {
    parent: String,
    #[serde(default)]
    label: String,
    #[serde(default)]
    time: String,
    #[serde(borrow)]
    delta: &'a RawValue,
}

fn ancestors(graph: &Graph, id: &str) -> Result<Vec<String>> {
    let mut route = vec![];
    let mut seen = HashSet::new();
    let mut key = id.to_owned();
    while key != ROOT {
        ensure!(seen.insert(key.clone()), "cyclic legacy history");
        let node = graph
            .nodes
            .get(&key)
            .context("missing legacy history node")?;
        route.push(key);
        key = node.parent.clone();
    }
    route.push(ROOT.to_string());
    Ok(route)
}
fn index(v: &Value) -> Result<usize> {
    Ok(usize::try_from(v.as_u64().context("invalid array index")?)?)
}
fn field<'a>(value: &'a mut Value, part: &Value) -> Result<&'a mut Value> {
    if let Some(key) = part.as_str() {
        value.get_mut(key).context("missing field")
    } else {
        value.get_mut(index(part)?).context("missing array member")
    }
}
// Formal Studio saves omit just these unset speaker fields. Older deltas
// captured a dataclass including its defaults. Never coerce null or zero.
fn unset_speaker_style(key: &str, value: Option<&Value>) -> bool {
    match key {
        "name_font" | "name_color" => value.is_none_or(|v| v == ""),
        "name_bold" => value.is_none_or(|v| v == false),
        _ => false,
    }
}

fn canonical_speaker(mut row: Value) -> Value {
    if let Some(obj) = row.as_object_mut() {
        obj.retain(|key, v| !unset_speaker_style(key, Some(v)));
    }
    row
}

#[derive(Clone, Copy, PartialEq)]
enum Replay {
    Live,
    Past,
    Legacy,
    LegacyCompact,
}

impl Replay {
    fn imported(project: &Value) -> Self {
        // Choose once, including when a splice removes the last speaker.
        // If even one default was explicit, keep the original strict layout.
        if project["speakers"].as_array().is_some_and(|rows| {
            rows.iter().all(|row| {
                row.as_object()
                    .is_some_and(|obj| !obj.iter().any(|(k, v)| unset_speaker_style(k, Some(v))))
            })
        }) {
            Self::LegacyCompact
        } else {
            Self::Legacy
        }
    }
}

/// Follow a record of something the editor owns as far as it still applies.
fn settle(
    root: &mut Value,
    path: &[Value],
    old: &[Value],
    new: &[Value],
    rank: Option<&Value>,
) -> Result<()> {
    let (last, parents) = path.split_last().context("empty path")?;
    let mut target = root;
    for p in parents {
        target = field(target, p)?;
    }
    if let Some(rank) = rank {
        let start = index(rank)?;
        let array = field(target, last)?.as_array_mut().context("no list")?;
        let stop = start.checked_add(old.len()).context("invalid splice")?;
        ensure!(array.get(start..stop) == Some(old), "moved on");
        array.splice(start..stop, new.iter().cloned());
    } else if let (Some(key), Some(obj)) = (last.as_str(), target.as_object_mut()) {
        // A later version may have added it, and something else changed it since: it stays as it is.
        ensure!(
            !fields::unlisted(path) || obj.get(key) == old.first(),
            "moved on"
        );
        match new.first() {
            Some(value) => {
                obj.insert(key.into(), value.clone());
            }
            None => {
                obj.remove(key);
            }
        }
    } else if let Some(value) = new.first() {
        let held = field(target, last)?;
        ensure!(
            !fields::unlisted(path) || Some(&*held) == old.first(),
            "moved on"
        );
        *held = value.clone();
    }
    Ok(())
}

const RECORDS: [&str; 3] = ["generation_metadata", "translation_records", "records"];
const RECEIPTS: [&str; 3] = ["studio_state", "caption_timeline", "instances"];
const LOG: &str = "history";
const EPOCH: &str = "appearance_generation";

fn within(path: &[Value], place: &[&str]) -> bool {
    path.len() >= place.len() && path.iter().zip(place).all(|(a, b)| a == b)
}

/// Whether the document still holds what a step says, apart from the program's own notes:
/// it writes some when a project opens, and those say nothing about a caption or its translation.
fn as_recorded(path: &[Value], held: &Value, recorded: &Value) -> bool {
    if held == recorded {
        return true;
    }
    let cue = path.first().is_some_and(|v| v == "cues");
    if cue && path.last().is_some_and(|v| v == EPOCH) {
        return true;
    }
    let (Some(a), Some(b)) = (held.as_object(), recorded.as_object()) else {
        return false;
    };
    let same = |skip: &dyn Fn(&str) -> bool| {
        a.iter().all(|(k, v)| skip(k) || b.get(k) == Some(v))
            && b.keys().all(|k| skip(k) || a.contains_key(k))
    };
    if cue && path.len() == 2 {
        return same(&|k| k == EPOCH);
    }
    if within(path, &RECEIPTS) && path.len() == 4 {
        let clock = "word_clock_offset_ms";
        let by = |row: &serde_json::Map<String, Value>| row.get(clock).and_then(Value::as_i64);
        return same(&|k| k == "display_interval" || k == clock)
            && by(a).unwrap_or(0) == by(b).unwrap_or(0);
    }
    if within(path, &RECORDS) && path.len() == 4 {
        return same(&fields::record_note);
    }
    if within(path, &RECORDS[..2]) && path.len() <= 3 {
        return a.len() == b.len()
            && a.iter().all(|(key, value)| {
                let mut inner = path.to_vec();
                inner.push(Value::String(key.clone()));
                b.get(key).is_some_and(|other| {
                    path.len() == 2 && key == LOG || as_recorded(&inner, value, other)
                })
            });
    }
    false
}

/// A step of the history about one of those notes, or true when it is about something else.
fn follow_note(
    root: &mut Value,
    path: &[Value],
    old: &[Value],
    new: &[Value],
    rank: Option<&Value>,
) -> bool {
    let named = |i: usize| path.get(i).and_then(Value::as_str);
    if within(path, &RECORDS[..2]) && path.len() == 3 && named(2) == Some(LOG) && rank.is_some() {
        let _ = settle(root, path, old, new, rank);
        return true;
    }
    let record = within(path, &RECORDS) && named(4).is_some_and(fields::record_note);
    let interval = within(path, &RECEIPTS) && named(4) == Some("display_interval");
    if !record && !interval {
        return false;
    }
    if path.len() == 5 && rank.is_none() {
        let _ = settle(root, path, old, new, rank);
        return true;
    }
    // Part of a note: put in where the note still reads as recorded, else left out.
    let mut held: &Value = root;
    for part in path {
        let next = match (part.as_str(), part.as_u64()) {
            (Some(key), _) => held.get(key),
            (_, Some(at)) => held.get(at as usize),
            _ => None,
        };
        let Some(value) = next else {
            if old.is_empty() && rank.is_none() {
                let _ = settle(root, path, old, new, rank);
            }
            return true;
        };
        held = value;
    }
    if rank.is_some() || old.first() == Some(held) {
        let _ = settle(root, path, old, new, rank);
    }
    true
}

/// A step can carry the whole of a group. Its formal entries must still be as recorded.
fn replace_group(root: &mut Value, name: &str, old: &Value, new: &Value) -> Result<()> {
    let formal = |group: &Value| -> Result<serde_json::Map<String, Value>> {
        let mut group = group.as_object().context("expected object")?.clone();
        group.retain(|key, _| fields::formal(name, key));
        Ok(group)
    };
    let held = root.get_mut(name).context("missing field")?;
    ensure!(formal(held)? == formal(old)?, "field conflict");
    let mut next = formal(new)?;
    for (key, value) in held.as_object().context("expected object")? {
        if !fields::formal(name, key) {
            next.insert(key.clone(), value.clone());
        }
    }
    *held = Value::Object(next);
    Ok(())
}

/// Whole media rows. What was last seen of a file stays with the row, whatever step is replayed.
fn replace_media(
    target: &mut Value,
    last: &Value,
    old: &[Value],
    new: &[Value],
    rank: Option<&Value>,
) -> Result<()> {
    let same = |held: &[Value], old: &[Value]| {
        held.len() == old.len()
            && held.iter().zip(old).all(|(a, b)| {
                a == b || a.is_object() && fields::formal_media(a) == fields::formal_media(b)
            })
    };
    let install = |held: &[Value], new: &[Value]| -> Vec<Value> {
        new.iter()
            .map(|row| {
                let seen = held
                    .iter()
                    .find(|v| v.is_object() && v["asset_id"] == row["asset_id"]);
                seen.map_or_else(|| row.clone(), |seen| fields::observed(row, seen))
            })
            .collect()
    };
    if last.is_u64() || rank.is_some() {
        let (array, start) = if let Some(rank) = rank {
            (field(target, last)?, index(rank)?)
        } else {
            ensure!(old.len() == 1 && new.len() == 1, "invalid field delta");
            (target, index(last)?)
        };
        let array = array.as_array_mut().context("non-array splice")?;
        let stop = start.checked_add(old.len()).context("invalid splice")?;
        let held = array.get(start..stop).context("splice conflict")?;
        ensure!(same(held, old), "splice conflict");
        let rows = install(held, new);
        array.splice(start..stop, rows);
    } else {
        let ([old], [new]) = (old, new) else {
            bail!("invalid field delta");
        };
        let (Some(old), Some(new)) = (old.as_array(), new.as_array()) else {
            bail!("invalid media list");
        };
        let rows = field(target, last)?
            .as_array_mut()
            .context("missing media")?;
        ensure!(same(rows, old), "field conflict");
        *rows = install(rows, new);
    }
    Ok(())
}

fn replay(root: &mut Value, record: &Value, reverse: bool, mode: Replay) -> Result<()> {
    let imported = matches!(mode, Replay::Legacy | Replay::LegacyCompact);
    let rec = record.as_array().context("invalid journal record")?;
    ensure!(matches!(rec.len(), 3 | 4), "unknown legacy record layout");
    let path = rec[0].as_array().context("missing field path")?;
    let (last, parents) = path.split_last().context("empty path")?;
    let name = path[0].as_str().context("not a project field")?;
    ensure!(
        matches!(
            name,
            "cues"
                | "media"
                | "media_pool"
                | "video_tracks"
                | "audio_tracks"
                | "styles"
                | "effects"
                | "speakers"
                | "style_recipes"
                | "render_settings"
                | "studio_state"
                | "generation_metadata"
                | "glossary_ids"
                | "edit_sequence"
                | "av_track_groups"
                | "edit_history"
                | "original_outputs"
                | "report_path"
                | "asr_evidence"
        ),
        "unsupported history field {name}"
    );
    ensure!(
        name != "asr_evidence"
            || root
                .pointer("/recognition_evidence_files/fields/asr_evidence")
                .is_none(),
        "cannot replace external evidence from an inline history delta"
    );
    ensure!(
        !(name == "studio_state" && path.get(1).is_some_and(|v| v == JOURNAL)),
        "recursive history"
    );
    let old = rec[if reverse { 2 } else { 1 }]
        .as_array()
        .context("invalid old array")?;
    let new = rec[if reverse { 1 } else { 2 }]
        .as_array()
        .context("invalid new array")?;
    let unrecorded = mode == Replay::Past
        && matches!(path.as_slice(), [_, Value::String(key), ..]
            if fields::GROUPS.contains(&name) && fields::saved_value_counts(name, key));
    if !imported && (unrecorded || fields::owned_by_editor(path)) {
        // The editor may have moved on since. What it shows is what the file gets.
        let _ = settle(root, path, old, new, rec.get(3));
        return Ok(());
    }
    if !imported
        && fields::GROUPS.contains(&name)
        && path.len() == 1
        && rec.len() == 3
        && let ([old], [new]) = (old.as_slice(), new.as_slice())
    {
        return replace_group(root, name, old, new);
    }
    let past = mode == Replay::Past || !imported && within(path, &RECEIPTS);
    if past && follow_note(root, path, old, new, rec.get(3)) {
        return Ok(());
    }
    let mut target = root;
    for p in parents {
        target = field(target, p)?;
    }
    if !imported && name == "media_pool" && path.len() <= 2 {
        return replace_media(target, last, old, new, rec.get(3));
    }
    if rec.get(3).is_some_and(|x| x == "speaker_fields_v1") {
        ensure!(
            path.len() == 1 && name == "cues" && old.len() == new.len(),
            "bad speaker delta"
        );
        let cues = field(target, last)?
            .as_array_mut()
            .context("missing captions")?;
        for (o, n) in old.iter().zip(new) {
            let a = o.as_array().context("bad speaker row")?;
            let b = n.as_array().context("bad speaker row")?;
            ensure!(
                matches!(a.len(), 3 | 5) && a.len() == b.len() && a[..2] == b[..2],
                "speaker rank mismatch"
            );
            let cue = cues.get_mut(index(&a[0])?).context("missing speaker row")?;
            ensure!(
                cue.is_object() && cue["id"] == a[1] && cue["speaker_id"] == a[2],
                "speaker conflict"
            );
            if a.len() == 5 {
                ensure!(
                    cue["end_ms"] == a[3] && cue["transform"]["display_handoff"] == a[4],
                    "handoff conflict"
                );
                cue["end_ms"] = b[3].clone();
                let t = cue["transform"]
                    .as_object_mut()
                    .context("invalid cue transform")?;
                if b[4].is_null() {
                    t.remove("display_handoff");
                } else {
                    t.insert("display_handoff".into(), b[4].clone());
                }
            }
            cue["speaker_id"] = b[2].clone();
        }
    } else if rec.len() == 4 {
        let start = index(&rec[3])?;
        let stop = start.checked_add(old.len()).context("invalid splice")?;
        let array = field(target, last)?
            .as_array_mut()
            .context("non-array splice")?;
        if imported && name == "audio_tracks" && path.len() == 1 {
            // Studio omits stream_ordinal=-1 from the formal file. It is
            // present on a dataclass serialized into an older splice.
            let canonical = |mut track: Value| {
                if track.get("stream_ordinal").is_some_and(|value| value == -1) {
                    track.as_object_mut().unwrap().remove("stream_ordinal");
                }
                track
            };
            let actual = array.get(start..stop).context("audio splice bounds")?;
            ensure!(
                actual
                    .iter()
                    .cloned()
                    .map(canonical)
                    .eq(old.iter().cloned().map(canonical)),
                "audio track splice conflict"
            );
            array.splice(start..stop, new.iter().cloned().map(canonical));
        } else if mode == Replay::LegacyCompact && name == "speakers" && path.len() == 1 {
            let actual = array.get(start..stop).context("speaker splice bounds")?;
            ensure!(
                actual
                    .iter()
                    .cloned()
                    .map(canonical_speaker)
                    .eq(old.iter().cloned().map(canonical_speaker)),
                "speaker splice conflict"
            );
            array.splice(start..stop, new.iter().cloned().map(canonical_speaker));
        } else {
            let mut row = path.clone();
            row.push(Value::Null);
            ensure!(
                array.get(start..stop).is_some_and(|held| held == old
                    || past && held.iter().zip(old).all(|(a, b)| as_recorded(&row, a, b))),
                "splice conflict"
            );
            array.splice(start..stop, new.iter().cloned());
        }
    } else {
        ensure!(old.len() <= 1 && new.len() <= 1, "invalid field delta");
        if let Some(key) = last.as_str() {
            let obj = target.as_object_mut().context("expected object")?;
            // The same omitted sentinel as the imported track splices above.
            // In particular, ordinal zero is a real stream, never "unset".
            if imported
                && name == "audio_tracks"
                && path.len() == 3
                && path[1].is_u64()
                && key == "stream_ordinal"
                && [obj.get(key), old.first(), new.first()]
                    .into_iter()
                    .all(|v| v.is_none_or(|value| value == -1))
            {
                return Ok(());
            }
            if imported
                && name == "speakers"
                && path.len() == 3
                && path[1].is_u64()
                && matches!(key, "name_font" | "name_color" | "name_bold")
            {
                let actual_unset = unset_speaker_style(key, obj.get(key));
                let old_unset = unset_speaker_style(key, old.first());
                let new_unset = unset_speaker_style(key, new.first());
                if actual_unset && old_unset && new_unset {
                    return Ok(());
                }
                if mode == Replay::LegacyCompact && (old_unset || new_unset) {
                    ensure!(
                        obj.get(key) == old.first() || actual_unset && old_unset,
                        "speaker style conflict"
                    );
                    ensure!(
                        old.iter().chain(new).all(|v| if key == "name_bold" {
                            v.is_boolean()
                        } else {
                            v.is_string()
                        }),
                        "invalid speaker style"
                    );
                    if new_unset {
                        obj.remove(key);
                    } else {
                        obj.insert(key.into(), new[0].clone());
                    }
                    return Ok(());
                }
            }
            // A legacy relink can journal the container index, then persist
            // the track-local ordinal. Both denote the only stream here.
            // Never guess for ambiguous or missing streams.
            if imported
                && name == "media_pool"
                && path.len() == 4
                && path[2] == "audio_metadata"
                && key == "stream_index"
                && old.len() == 1
                && new.len() == 1
                && let Some([stream]) = obj
                    .get("streams")
                    .and_then(Value::as_array)
                    .map(Vec::as_slice)
                && let Some(ordinal) = stream["ordinal"].as_u64()
                && let Some(index) = stream["index"].as_u64()
                && obj.get(key).and_then(Value::as_u64) == Some(ordinal)
                && [old[0].as_u64(), new[0].as_u64()]
                    .into_iter()
                    .all(|v| v == Some(index) || v == Some(ordinal))
            {
                return Ok(());
            }
            if past && obj.get(key) != old.first() {
                let held = obj.get(key);
                let zero = |v: Option<&Value>| v.is_none_or(|v| v == 0);
                if name == "cues"
                    && key == EPOCH
                    && let (Some(held), Some(next)) = (
                        held.and_then(Value::as_i64),
                        new.first().and_then(Value::as_i64),
                    )
                {
                    // A picture counter never goes back.
                    obj.insert(key.into(), serde_json::json!(held.max(next) + 1));
                    return Ok(());
                }
                let migrated = within(path, &RECORDS[..2])
                    && path.len() == 2
                    && old.is_empty()
                    && held.is_some_and(|v| {
                        v[LOG]
                            .as_array()
                            .is_none_or(|log| log.iter().all(|row| row["kind"] == "migrate"))
                    });
                ensure!(
                    migrated
                        || within(path, &RECEIPTS)
                            && path.len() == 5
                            && key == "word_clock_offset_ms"
                            && zero(held)
                            && zero(old.first())
                        || held
                            .zip(old.first())
                            .is_some_and(|(a, b)| as_recorded(path, a, b)),
                    "field conflict"
                );
            } else if obj.get(key) != old.first() {
                if matches!(key, "word_alignment" | "word_base_alignment") {
                    let tag = |value: Option<&Value>| {
                        value
                            .and_then(Value::as_str)
                            .unwrap_or("<missing or not a string>")
                            .chars()
                            .take(96)
                            .collect::<String>()
                    };
                    bail!(
                        "field conflict: expected {:?}, actual {:?}",
                        tag(old.first()),
                        tag(obj.get(key))
                    );
                }
                bail!("field conflict");
            }
            if let Some(v) = new.first() {
                obj.insert(key.into(), v.clone());
            } else {
                obj.remove(key);
            }
        } else {
            let val = field(target, last)?;
            ensure!(
                old.first() == Some(&*val) && new.len() == 1,
                "array entry conflict"
            );
            *val = new[0].clone();
        }
    }
    Ok(())
}
/// The caller owns an unpublished, disposable transaction candidate.
/// No journal or history-specific normalization in a live Studio transaction.
/// `admitted`: a step of the history. Its author checked it against the document of that time.
pub(crate) fn apply_studio_delta(
    root: &mut Value,
    records: &Value,
    reverse: bool,
    admitted: bool,
) -> Result<()> {
    apply_records(
        root,
        records.as_array().context("invalid Studio delta")?,
        reverse,
        if admitted { Replay::Past } else { Replay::Live },
    )
}

fn apply_records(root: &mut Value, records: &[Value], reverse: bool, mode: Replay) -> Result<()> {
    for i in 0..records.len() {
        let pos = if reverse { records.len() - 1 - i } else { i };
        replay(root, &records[pos], reverse, mode)
            .with_context(|| format!("record {pos} at {}", records[pos][0]))?;
    }
    Ok(())
}
type Repairs = BTreeMap<String, Vec<Value>>;

// Older readers could regenerate a display cache from evidence on load,
// outside the edit journal. Certify the *entire* cache against the old word
// lists and a recorded clock. In particular a zero-length splice alone cannot
// prove that an existing word array may be discarded.
fn recovered_cache(root: &Value, records: &[Value]) -> Result<Vec<Value>> {
    const EXACT: &str = "exact_token_text";
    const ESTIMATE: &str = "legacy_uniform_display_estimate_not_acoustic";
    let mut bridge = vec![];
    for record in records {
        let Some(path) = record[0].as_array() else {
            continue;
        };
        if path.len() != 5
            || path[4] != "word_base_alignment"
            || path[0] != "studio_state"
            || path[1] != "caption_timeline"
            || path[2] != "instances"
            || record[1][0] != EXACT
            || record[2][0] != ESTIMATE
        {
            continue;
        }
        let id = path[3].as_str().context("invalid recovery ID")?;
        let instance = &root["studio_state"]["caption_timeline"]["instances"][id];
        if instance["word_base_alignment"] != EXACT {
            continue;
        }
        let mut parts = BTreeMap::new();
        for r in records {
            if let Some(q) = r[0].as_array()
                && q.len() >= 5
                && q[..4] == path[..4]
                && q[4] != "word_base_interval"
                && (q.len() != 5
                    || parts
                        .insert(q[4].as_str().context("invalid recovery key")?, r)
                        .is_some())
            {
                // A previously bridged copy has repeated fields. The
                // original journal already holds all the preconditions.
                parts.clear();
                break;
            }
        }
        if parts.len() != 5 {
            continue;
        }
        let get = |field: &str| {
            parts
                .get(field)
                .copied()
                .context("incomplete cache transition")
        };
        let recovery = &instance["word_recovery"];
        ensure!(
            instance["word_alignment"] == EXACT
                && instance["word_clock_offset_ms"] == 0
                && instance["source_cue_id"] == id
                && instance.get("acoustic_word_observation").is_none()
                && recovery["source"] == "project_asr_evidence"
                && recovery["previous_alignment"] == EXACT,
            "alignment conflict: no proven recovery for {id}"
        );
        let clock = get("evidence_clock_offset_ms")?;
        let base = number(&clock[1][0])?;
        let actual = number(&instance["evidence_clock_offset_ms"])?;
        ensure!(
            number(&clock[2][0])? == actual,
            "alignment conflict: evidence clock for {id}"
        );
        let words = get("words")?;
        let rows = words[1].as_array().context("missing original words")?;
        let held = instance["words"]
            .as_array()
            .context("missing restored words")?;
        let refs = instance["evidence_refs"]
            .as_array()
            .context("missing evidence references")?;
        ensure!(
            !rows.is_empty()
                && rows.len() == held.len()
                && instance["word_base_words"] == instance["words"],
            "alignment conflict: recovered list length for {id}"
        );
        let shift = number(&held[0]["start_ms"])?
            .checked_sub(number(&rows[0]["start_ms"])?)
            .context("word shift overflow")?;
        let projected = base.checked_add(shift).context("clock overflow")?;
        ensure!(
            projected == number(&recovery["clock_offset_ms"])? || projected == actual,
            "alignment conflict: unproven word clock for {id}"
        );
        for (old, current) in rows.iter().zip(held) {
            let mut expected = old.clone();
            for k in ["start_ms", "end_ms"] {
                expected[k] = json!(
                    number(&old[k])?
                        .checked_add(shift)
                        .context("word overflow")?
                );
            }
            ensure!(
                old["evidence_ref"].is_string()
                    && refs.contains(&old["evidence_ref"])
                    && &expected == current,
                "alignment conflict: recovered word differs for {id}"
            );
        }
        for key in ["word_alignment", "word_base_alignment"] {
            let change = get(key)?;
            ensure!(
                change[1] == json!([EXACT]) && change[2] == json!([ESTIMATE]),
                "alignment conflict for {id}"
            );
            bridge.push(json!([change[0], [ESTIMATE], [EXACT]]));
        }
        for key in ["words", "word_base_words"] {
            let change = get(key)?;
            ensure!(
                change[1] == words[1] && change[2] == json!([]) && change[3] == 0,
                "word splice conflict for {id}"
            );
            bridge.push(json!([change[0], [[]], [instance[key]]]));
        }
    }
    Ok(bridge)
}

fn apply_node(
    root: &mut Value,
    key: &str,
    node: &Node,
    reverse: bool,
    shelf: &Shelf,
    repairs: &mut Repairs,
    mode: Replay,
) -> Result<()> {
    let records: Vec<Value> = serde_json::from_str(node.delta.get())?;
    if let [record] = records.as_slice()
        && record[0] == json!(["@packed"])
    {
        return apply_records(root, &shelf.unpack(record)?, reverse, mode);
    }
    if reverse
        && node
            .delta
            .get()
            .contains("legacy_uniform_display_estimate_not_acoustic")
    {
        let bridge = recovered_cache(root, &records)?;
        if !bridge.is_empty() {
            apply_records(root, &bridge, true, Replay::Live)?;
            repairs.insert(key.to_owned(), bridge);
        }
    }
    apply_records(root, &records, reverse, mode)?;
    if !reverse && let Some(bridge) = repairs.get(key) {
        apply_records(root, bridge, false, Replay::Live)?;
    }
    Ok(())
}

// Only a newly checked-out copy receives the additional ordinary records.
// Untouched node values and the original delta bytes are copied verbatim.
fn write_nodes(bytes: &mut Vec<u8>, raw: &RawValue, repairs: &Repairs) -> Result<()> {
    let nodes: BTreeMap<String, &RawValue> = serde_json::from_str(raw.get())?;
    bytes.push(b'{');
    for (i, (key, node)) in nodes.into_iter().enumerate() {
        if i > 0 {
            bytes.push(b',');
        }
        serde_json::to_writer(&mut *bytes, &key)?;
        bytes.push(b':');
        if let Some(bridge) = repairs.get(&key) {
            let n: Node = serde_json::from_str(node.get())?;
            let cut = n.delta.get().as_ptr() as usize - node.get().as_ptr() as usize
                + n.delta.get().len()
                - 1;
            ensure!(
                node.get().as_bytes().get(cut) == Some(&b']'),
                "bad delta boundary"
            );
            bytes.extend_from_slice(&node.get().as_bytes()[..cut]);
            for r in bridge {
                bytes.push(b',');
                serde_json::to_writer(&mut *bytes, r)?;
            }
            bytes.extend_from_slice(&node.get().as_bytes()[cut..]);
        } else {
            bytes.extend_from_slice(node.get().as_bytes());
        }
    }
    bytes.push(b'}');
    Ok(())
}
// Wire format of projects/compact_history.py. Keep the original bytes for
// save/checkout. Only decode the steps traversed, using names across branches.
const LIMIT: usize = 128 << 20;
const MAX_ITEMS: usize = 1_000_000;

fn b85(text: &str) -> Result<Vec<u8>> {
    const DIGITS: &[u8] =
        b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!#$%&()*+-;<=>?@^_`{|}~";
    let mut table = [u8::MAX; 256];
    for (i, &digit) in DIGITS.iter().enumerate() {
        table[digit as usize] = i as u8;
    }
    ensure!(
        text.len() <= LIMIT && text.len() % 5 != 1,
        "bad packed length"
    );
    let mut data = Vec::with_capacity(text.len() / 5 * 4);
    for chunk in text.as_bytes().chunks(5) {
        let mut number = 0u64;
        for i in 0..5 {
            let digit = chunk.get(i).map_or(84, |&b| table[b as usize]);
            ensure!(digit < 85, "bad packed digit");
            number = number * 85 + u64::from(digit);
        }
        data.extend_from_slice(&u32::try_from(number)?.to_be_bytes()[..chunk.len() - 1]);
    }
    Ok(data)
}

fn inflate(bytes: &[u8]) -> Result<String> {
    let mut decoder = flate2::read::ZlibDecoder::new(bytes);
    let mut text = String::new();
    decoder
        .by_ref()
        .take(LIMIT as u64 + 1)
        .read_to_string(&mut text)?;
    ensure!(
        text.len() <= LIMIT && decoder.total_in() == bytes.len() as u64,
        "bad packed block"
    );
    Ok(text)
}

fn number(v: &Value) -> Result<i64> {
    v.as_i64().context("invalid packed integer")
}
fn sums(v: &Value) -> Result<Vec<i64>> {
    let rows = v.as_array().context("missing packed differences")?;
    ensure!(rows.len() <= MAX_ITEMS, "too many packed differences");
    let mut acc = 0i64;
    rows.iter()
        .map(|item| {
            acc = acc
                .checked_add(number(item)?)
                .context("packed sum overflow")?;
            Ok(acc)
        })
        .collect()
}

#[derive(Deserialize)]
struct Step(Vec<String>, (String, String, Vec<String>), [usize; 1]);
struct Shelf(BTreeMap<String, Vec<u8>>);

impl Shelf {
    fn collect(g: &Graph) -> Result<Self> {
        let mut shelf = BTreeMap::new();
        for node in g.nodes.values() {
            let text = node.delta.get();
            // A packed node's first path is ["@packed"]. Don't materialize
            // millions of ordinary JSON records while locating the shelf.
            if !text
                .split('"')
                .nth(1)
                .is_some_and(|s| s == "@packed" || s.contains('\\'))
            {
                continue;
            }
            let Ok([Step(path, (_, own, _), _)]) = serde_json::from_str::<[Step; 1]>(text) else {
                continue;
            };
            if path != ["@packed"] || own.is_empty() {
                continue;
            }
            let bytes = b85(&own)?;
            let digest = blake2::Blake2b::<blake2::digest::consts::U9>::digest(&bytes);
            let key = digest
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect::<String>();
            if let Some(existing) = shelf.get(&key) {
                ensure!(*existing == bytes, "inconsistent packed shapes");
            } else {
                shelf.insert(key, bytes);
            }
        }
        Ok(Self(shelf))
    }

    fn unpack(&self, record: &Value) -> Result<Vec<Value>> {
        let Step(_, (data, _, sources), [count]) = serde_json::from_value(record.clone())?;
        ensure!(
            count <= MAX_ITEMS && sources.len() <= 25,
            "packed size outside limits"
        );
        let mut budget = LIMIT;
        let mut blocks = vec![];
        for key in sources {
            let text = inflate(self.0.get(&key).context("missing packed shape source")?)?;
            budget = budget
                .checked_sub(text.len())
                .context("packed shapes too large")?;
            blocks.push(text);
        }
        let mut shapes = vec![];
        for line in blocks.iter().flat_map(|text| text.split('\n')) {
            ensure!(shapes.len() < MAX_ITEMS, "too many packed shapes");
            shapes.push(line);
        }
        let mut shape = |i: i64| -> Result<Value> {
            let line = shapes
                .get(usize::try_from(i)?)
                .context("invalid packed shape reference")?;
            budget = budget
                .checked_sub(line.len())
                .context("packed expansion too large")?;
            Ok(serde_json::from_str(line)?)
        };
        let parts: Vec<Value> = serde_json::from_str(&inflate(&b85(&data)?)?)?;
        let mut records = Vec::new();
        for part in parts {
            let p = part.as_array().context("bad packed part")?;
            match p.first().and_then(Value::as_str) {
                Some("r") if p.len() == 2 => {
                    records.extend(p[1].as_array().context("bad raw records")?.iter().cloned());
                }
                Some("l") if p.len() == 5 => {
                    let mut row = vec![p[1].clone()];
                    for side in &p[3..] {
                        ensure!(
                            side.as_array().is_some_and(|s| s.len() == 2),
                            "bad packed side"
                        );
                        let places = sums(&side[0])?;
                        let bases = sums(&side[1])?;
                        ensure!(places.len() == bases.len(), "bad packed item count");
                        let mut items = vec![];
                        for (place, base) in places.into_iter().zip(bases) {
                            let mut item = shape(place)?;
                            ensure!(item.is_object(), "invalid packed list item");
                            for key in ["start_ms", "end_ms", "timeline_in_ms", "timeline_out_ms"] {
                                if let Some(offset) = item[key].as_i64() {
                                    item[key] = json!(
                                        base.checked_add(offset)
                                            .context("packed clock overflow")?
                                    );
                                }
                            }
                            items.push(item);
                        }
                        row.push(Value::Array(items));
                    }
                    row.push(p[2].clone());
                    records.push(Value::Array(row));
                }
                Some("s") if p.len() == 6 => {
                    let family = p[1].as_array().context("bad packed path")?;
                    ensure!(family.len() <= 4, "invalid packed path length");
                    let by = number(&p[2])?;
                    let places = sums(&p[3])?;
                    let bases = sums(&p[4])?;
                    let ranks = (!p[5].is_null()).then(|| sums(&p[5])).transpose()?;
                    ensure!(
                        places.len() == bases.len()
                            && ranks.as_ref().is_none_or(|v| v.len() == bases.len()),
                        "bad packed move count"
                    );
                    for (i, (place, base)) in places.into_iter().zip(bases).enumerate() {
                        let row = shape(place)?;
                        ensure!(
                            row.as_array().is_some_and(|v| v.len() == 2),
                            "bad packed shift"
                        );
                        let rank = ranks
                            .as_ref()
                            .map_or_else(|| row[0].clone(), |r| json!(r[i]));
                        for pair in row[1].as_array().context("bad packed tails")? {
                            ensure!(
                                pair.as_array().is_some_and(|v| v.len() == 2),
                                "bad packed tail"
                            );
                            let mut path = family.clone();
                            path.push(rank.clone());
                            path.extend(
                                pair[0]
                                    .as_array()
                                    .context("bad packed suffix")?
                                    .iter()
                                    .cloned(),
                            );
                            let old = base
                                .checked_add(number(&pair[1])?)
                                .context("packed clock overflow")?;
                            let new = old.checked_add(by).context("packed move overflow")?;
                            ensure!(records.len() < count, "packed count exceeded");
                            records.push(json!([path, [old], [new]]));
                        }
                    }
                }
                _ => bail!("unknown packed part"),
            }
            ensure!(records.len() <= count, "packed count exceeded");
        }
        ensure!(records.len() == count, "wrong packed count");
        Ok(records)
    }
}

impl Document {
    fn graph(&self) -> Result<Graph<'_>> {
        let raw = self.journal.as_ref().context("no imported history")?;
        let g: Graph = serde_json::from_str(raw.get())?;
        ensure!(!g.nodes.contains_key(ROOT), "ambiguous root");
        ancestors(&g, &g.head)?;
        Ok(g)
    }
    pub(crate) fn imported_history(&self) -> Result<Value> {
        if self.journal.is_none() {
            return Ok(json!({"head":"root","nodes":[]}));
        }
        let g = self.graph()?;
        let rows: Vec<_> = g
            .nodes
            .iter()
            .map(|(key, n)| json!({"id":key,"parent":n.parent,"time":n.time,"label":n.label}))
            .collect();
        Ok(json!({"head":g.head,"nodes":rows}))
    }
    pub(crate) fn checkout_copy(&self, id: &str) -> Result<Vec<u8>> {
        let graph = self.graph()?;
        let shelf = Shelf::collect(&graph)?;
        let mut repairs = Repairs::new();
        let backward = ancestors(&graph, &graph.head)?;
        let forward = ancestors(&graph, id)?;
        let destinations: HashSet<_> = forward.iter().collect();
        let common = backward
            .iter()
            .find(|k| destinations.contains(*k))
            .context("unrelated histories")?;
        let mut p = self.project(&self.base_rows, &self.base_tracks)?;
        let mode = Replay::imported(&p);
        for key in backward.iter().take_while(|k| *k != common) {
            apply_node(
                &mut p,
                key,
                &graph.nodes[key],
                true,
                &shelf,
                &mut repairs,
                mode,
            )
            .with_context(|| format!("cannot reverse {key}"))?;
        }
        for key in forward
            .iter()
            .take_while(|k| *k != common)
            .collect::<Vec<_>>()
            .into_iter()
            .rev()
        {
            apply_node(
                &mut p,
                key,
                &graph.nodes[key],
                false,
                &shelf,
                &mut repairs,
                mode,
            )
            .with_context(|| format!("cannot apply {key}"))?;
        }
        let raw = self.journal.as_ref().unwrap();
        let fields: BTreeMap<String, &RawValue> = serde_json::from_str(raw.get())?;
        let state = p
            .as_object_mut()
            .unwrap()
            .remove("studio_state")
            .context("missing state")?;
        ensure!(
            state.is_object() && state.get(JOURNAL).is_none(),
            "invalid history projection"
        );
        let mut bytes = Vec::with_capacity(raw.get().len() + 1024);
        write_open_object(&mut bytes, &p)?;
        bytes.extend_from_slice(br#""studio_state":"#);
        write_open_object(&mut bytes, &state)?;
        serde_json::to_writer(&mut bytes, JOURNAL)?;
        bytes.extend_from_slice(br#":{"head":"#);
        serde_json::to_writer(&mut bytes, id)?;
        for (key, v) in fields {
            if key == "head" {
                continue;
            }
            bytes.push(b',');
            serde_json::to_writer(&mut bytes, &key)?;
            bytes.push(b':');
            if key == "nodes" && !repairs.is_empty() {
                write_nodes(&mut bytes, v, &repairs)?;
            } else {
                bytes.extend_from_slice(v.get().as_bytes());
            }
        }
        bytes.extend_from_slice(b"}}}");
        super::parse(&bytes).context("restored state cannot be opened")?;
        Ok(bytes)
    }
    pub(crate) fn audit_legacy(&self) -> Result<Value> {
        self.walk_legacy(false)
    }
    pub(crate) fn audit_legacy_nodes(&self) -> Result<Value> {
        self.walk_legacy(true)
    }
    fn walk_legacy(&self, detailed: bool) -> Result<Value> {
        let g = self.graph()?;
        let shelf = Shelf::collect(&g)?;
        let mut repairs = Repairs::new();
        let mut links: BTreeMap<&str, Vec<(&str, &str, bool)>> = BTreeMap::new();
        for (key, node) in &g.nodes {
            links
                .entry(&node.parent)
                .or_default()
                .push((key, key, false));
            links
                .entry(key)
                .or_default()
                .push((&node.parent, key, true));
        }
        let mut p = self.project(&self.base_rows, &self.base_tracks)?;
        let mode = Replay::imported(&p);
        let mut visited = HashSet::new();
        let mut results = BTreeMap::new();
        let mut states = 0;
        let mut failures = 0;
        type Visit<'a> = (&'a str, Option<(&'a str, bool)>, bool, Option<&'a str>);
        let mut tasks: Vec<Visit<'_>> = vec![(g.head.as_str(), None, false, None)];
        // Stack contains only node references. Large delta arrays are freed
        // before visiting the next node instead of accumulating along the path.
        while let Some((id, edge, returning, mut blocked)) = tasks.pop() {
            if returning {
                let (key, reverse) = edge.context("missing inverse")?;
                apply_node(
                    &mut p,
                    key,
                    &g.nodes[key],
                    reverse,
                    &shelf,
                    &mut repairs,
                    mode,
                )
                .with_context(|| format!("inverse failed: {key}"))?;
                continue;
            }
            if !visited.insert(id) {
                bail!("cycle while traversing {id}");
            }
            if let Some(key) = blocked {
                results.insert(id, json!({"status":"blocked","by":key}));
            } else {
                // An interrupted edge can modify some records. Only detailed
                // mode continues to siblings and needs a disposable candidate.
                let mut copy = (detailed && edge.is_some()).then(|| p.clone());
                let dest = copy.as_mut().unwrap_or(&mut p);
                let attempt = (|| -> Result<Vec<u8>> {
                    if let Some((key, reverse)) = edge {
                        apply_node(
                            dest,
                            key,
                            &g.nodes[key],
                            reverse,
                            &shelf,
                            &mut repairs,
                            mode,
                        )
                        .with_context(|| {
                            format!("node {key}, reverse={reverse}, verified={states}")
                        })?;
                    }
                    let bytes = serde_json::to_vec(dest)?;
                    super::parse(&bytes).with_context(|| format!("invalid state {id}"))?;
                    Ok(bytes)
                })();
                match attempt {
                    Ok(bytes) => {
                        states += 1;
                        if let Some(data) = copy {
                            p = data;
                        }
                        if let Some((key, reverse)) = edge {
                            tasks.push((id, Some((key, !reverse)), true, None));
                        }
                        if detailed {
                            results.insert(
                                id,
                                json!({"status":"restored",
                                "sha256":format!("{:x}",Sha256::digest(&bytes))}),
                            );
                        }
                    }
                    Err(err) if detailed && edge.is_some() => {
                        if let Some((key, _)) = edge {
                            repairs.remove(key);
                        }
                        failures += 1;
                        blocked = Some(id);
                        results.insert(id, json!({"status":"failed","error":format!("{err:#}")}));
                    }
                    Err(err) => return Err(err),
                }
            }
            if let Some(adjacent) = links.get(id) {
                for &(to, key, reverse) in adjacent {
                    if !visited.contains(to) {
                        tasks.push((to, Some((key, reverse)), false, blocked));
                    }
                }
            }
        }
        ensure!(
            visited.len() == g.nodes.len() + 1 && visited.contains(ROOT),
            "disconnected journal"
        );
        ensure!(
            p == self.project(&self.base_rows, &self.base_tracks)?,
            "round trip mismatch"
        );
        let mut report = json!({"nodes":g.nodes.len(),"states":states,"head":g.head,"replayed_edges":2*(states-1)});
        if detailed {
            report["results"] = json!(results);
            report["failures"] = json!(failures);
            report["cache_bridges"] = json!(repairs.keys().collect::<Vec<_>>());
        }
        Ok(report)
    }
}

#[cfg(test)]
mod speaker_history_tests {
    use super::*;

    #[test]
    fn omitted_audio_ordinal_is_never_stream_zero() {
        let record = json!([["audio_tracks", 0, "stream_ordinal"], [], [-1]]);
        let mut doc = json!({"audio_tracks":[{"id":"a"}]});
        let initial = doc.clone();
        assert!(replay(&mut doc, &record, true, Replay::Live).is_err());
        replay(&mut doc, &record, true, Replay::Legacy).unwrap();
        replay(&mut doc, &record, false, Replay::Legacy).unwrap();
        assert_eq!(doc, initial);
        for value in [json!(0), json!(1), json!("-1"), Value::Null] {
            doc["audio_tracks"][0]["stream_ordinal"] = value;
            let before = doc.clone();
            assert!(replay(&mut doc, &record, true, Replay::Legacy).is_err());
            assert_eq!(doc, before);
        }
    }

    #[test]
    fn imported_unset_style_roundtrips_without_mutating_live_records() {
        for (key, default) in [
            ("name_font", json!("")),
            ("name_color", json!("")),
            ("name_bold", json!(false)),
        ] {
            let mut doc = json!({"speakers":[{"id":"s"}]});
            let before = doc.clone();
            let delta = json!([["speakers", 0, key], [], [default]]);
            let mode = Replay::imported(&doc);
            assert!(replay(&mut doc, &delta, true, Replay::Live).is_err());
            replay(&mut doc, &delta, true, mode).unwrap();
            replay(&mut doc, &delta, false, mode).unwrap();
            assert_eq!(before, doc);
            for value in [json!("Font"), json!(true), json!(0), Value::Null] {
                doc["speakers"][0][key] = value;
                let saved = doc.clone();
                assert!(replay(&mut doc, &delta, true, mode).is_err());
                assert_eq!(doc, saved);
            }
        }
    }

    #[test]
    fn omitted_defaults_can_be_edited_and_undone() {
        for (key, default, explicit) in [
            ("name_bold", json!(false), json!(true)),
            ("name_font", json!(""), json!("Font")),
            ("name_color", json!(""), json!("#ffffff")),
        ] {
            let mut doc = json!({"speakers":[{"id":"s"}]});
            let before = doc.clone();
            let delta = json!([["speakers", 0, key], [default], [explicit]]);
            let mode = Replay::imported(&doc);
            replay(&mut doc, &delta, false, mode).unwrap();
            assert_eq!(doc["speakers"][0][key], explicit);
            assert!(replay(&mut doc, &delta, false, mode).is_err());
            replay(&mut doc, &delta, true, mode).unwrap();
            assert_eq!(doc, before);
        }
    }

    #[test]
    fn imported_speaker_splice_checks_every_other_field() {
        let mut doc = json!({"speakers":[{"id":"s"}]});
        let before = doc.clone();
        let delta = json!([["speakers"],[{"id":"s","name_bold":false}],[],0]);
        let mode = Replay::imported(&doc);
        assert!(replay(&mut doc, &delta, false, Replay::Live).is_err());
        replay(&mut doc, &delta, false, mode).unwrap();
        replay(&mut doc, &delta, true, mode).unwrap();
        assert_eq!(before, doc);
        doc["speakers"][0]["name_color"] = json!("#ffffff");
        assert!(replay(&mut doc, &delta, false, mode).is_err());
        doc["speakers"][0] = json!({"id":"other"});
        assert!(replay(&mut doc, &delta, false, mode).is_err());
    }

    #[test]
    fn explicit_defaults_survive_deleting_and_restoring_last_speaker() {
        let mut doc = json!({"speakers":[{"id":"s","name_bold":false}]});
        let before = doc.clone();
        let delta = json!([["speakers"],[{"id":"s","name_bold":false}],[],0]);
        let mode = Replay::imported(&doc);
        replay(&mut doc, &delta, false, mode).unwrap();
        replay(&mut doc, &delta, true, mode).unwrap();
        assert_eq!(before, doc);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn an_entry_of_a_later_version_is_never_written_over() -> Result<()> {
        let step = json!([["studio_state", "of_a_later_version"], [1], [2]]);
        let mut project = json!({"studio_state": {"of_a_later_version": 2}});
        for mode in [Replay::Live, Replay::Past] {
            replay(&mut project, &step, true, mode)?;
            assert_eq!(project["studio_state"]["of_a_later_version"], 1);
            replay(&mut project, &step, false, mode)?;
            assert_eq!(project["studio_state"]["of_a_later_version"], 2);
            // Something else changed it: the step goes on, and the entry stays.
            let mut changed = json!({"studio_state": {"of_a_later_version": 7}});
            replay(&mut changed, &step, true, mode)?;
            assert_eq!(changed["studio_state"]["of_a_later_version"], 7);
        }
        Ok(())
    }
}
