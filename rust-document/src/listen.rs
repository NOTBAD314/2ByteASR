//! Check a proposed listen macro against the authoritative pre-edit document.
use anyhow::{Context, Result, ensure};
use serde_json::Value;
use std::collections::HashMap;

fn rows(root: &Value) -> Result<HashMap<&str, &Value>> {
    let mut index = HashMap::new();
    for row in root["cues"].as_array().context("missing captions")? {
        let key = row["id"].as_str().context("invalid caption id")?;
        ensure!(index.insert(key, row).is_none(), "duplicate caption");
    }
    Ok(index)
}

fn unlocked(root: &Value, row: &Value) -> Result<()> {
    let state = &root["studio_state"];
    for (key, field) in [
        ("locked_speakers", "speaker_id"),
        ("subtitle_track_locks", "speaker_id"),
        ("locked_cue_ids", "id"),
    ] {
        ensure!(
            !state[key]
                .as_array()
                .is_some_and(|a| a.contains(&row[field])),
            "locked listen caption"
        );
    }
    ensure!(row["locked"] != true, "locked listen caption");
    Ok(())
}

fn check_fields(old: &Value, new: &Value, allowed: &[&str]) -> Result<()> {
    let a = old.as_object().context("expected object")?;
    let b = new.as_object().context("expected object")?;
    for key in a.keys().chain(b.keys()) {
        ensure!(
            allowed.contains(&key.as_str()) || a.get(key) == b.get(key),
            "unrelated listen edit: {}",
            key
        );
    }
    Ok(())
}

pub fn validate(before: &Value, after: &Value, d: &Value) -> Result<()> {
    ensure!(
        d["command"] == "apply_listen_decision"
            && d["schema_version"] == 1
            && d["origin"] == "listen_check"
            && d["made_by"] == "user",
        "invalid listen command"
    );
    ensure!(
        before["project_id"] == d["project_id"]
            && d["expected_revision"]["project_revision"].is_u64(),
        "wrong listen project"
    );
    ensure!(
        d["media_identity"] == before["generation_metadata"]["media_identity"]
            && d["media_path"] == before["media"]["path"],
        "changed listen source"
    );
    let time = d["source_time"]
        .as_array()
        .context("missing listen range")?;
    ensure!(
        time.len() == 2
            && time[0].as_f64().is_some_and(|v| v >= 0.)
            && time[1].as_f64() >= time[0].as_f64()
            && matches!(d["clock"].as_str(), Some("source" | "timeline")),
        "invalid listen clock"
    );
    let key = d["item_id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .context("missing listen item")?;
    let action = d["decision"].as_str().context("missing listen choice")?;
    ensure!(
        matches!(
            d["edit_intent"].as_str(),
            Some(
                "ASR_INSERTION"
                    | "ASR_DELETION"
                    | "ASR_SUBSTITUTION"
                    | "ASR_CORRECT_KEEP"
                    | "SEGMENTATION"
                    | "WORD_BOUNDARY"
                    | "TERMINOLOGY"
                    | "NUMBER_FORMAT"
                    | "PUNCTUATION"
                    | "SPEAKER_ASSIGNMENT"
                    | "CREATIVE_EDIT"
                    | "RIPPLE_EDIT"
                    | "CONTENT_REMOVAL"
                    | "UNKNOWN"
                    | "SKIPPED"
            )
        ),
        "unknown listen intent"
    );
    let no_edit = matches!(action, "skip" | "unsure" | "editing_choice");
    ensure!(
        no_edit
            || matches!(
                action,
                "confirm_extra" | "keep_spoken" | "correct" | "move_prev" | "move_next"
            ),
        "unknown listen choice"
    );
    if no_edit {
        ensure!(
            d["learning_eligibility"]["eligible"] == false
                && (action == "editing_choice" || d["replacement_text"].is_null())
                && d["neighbour_replacement_text"].is_null()
                && d["timing"].is_null()
                && d["insert"].is_null(),
            "non-edit decision changed captions"
        );
    }
    let prior = &before["studio_state"]["current_issue_decisions"];
    let decisions = &after["studio_state"]["current_issue_decisions"];
    let saved = &decisions[key];
    ensure!(
        d["decision_id"].as_str().is_some_and(|id| !id.is_empty())
            && prior
                .as_object()
                .is_none_or(|m| !m.values().any(|v| v["decision_id"] == d["decision_id"])),
        "duplicate listen decision"
    );
    for field in [
        "decision",
        "decision_id",
        "edit_intent",
        "made_by",
        "made_at",
    ] {
        ensure!(saved[field] == d[field], "decision stamp mismatch");
    }
    let checked = d.get("sound_checked").context("missing listen evidence")?;
    ensure!(
        (checked.is_boolean() || checked.is_null())
            && saved.get("heard") == Some(checked)
            && saved.get("reloaded") == d.get("reloaded"),
        "listen evidence mismatch"
    );
    let after_text = if d["replacement_text"].is_null() {
        &d["original_text"]
    } else {
        &d["replacement_text"]
    };
    ensure!(
        saved["text_before"] == d["original_text"] && &saved["text_after"] == after_text,
        "listen text receipt mismatch"
    );
    if let Some(other) = d["neighbour_cue_id"].as_str() {
        ensure!(
            saved["neighbour"]["cue_id"] == other
                && saved["neighbour"]["text_before"] == d["neighbour_original_text"]
                && saved["neighbour"]["text_after"] == d["neighbour_replacement_text"],
            "listen neighbour receipt mismatch"
        );
    } else {
        ensure!(
            saved.get("neighbour").is_none(),
            "unexpected listen neighbour"
        );
    }
    ensure!(
        saved["status"]
            == if action == "skip" {
                "ignored"
            } else {
                "resolved"
            },
        "wrong listen status"
    );
    let empty = serde_json::json!({});
    check_fields(
        if prior.is_null() { &empty } else { prior },
        decisions,
        &[key],
    )?;
    check_fields(before, after, &["cues", "studio_state"])?;
    check_fields(
        &before["studio_state"],
        &after["studio_state"],
        &[
            "current_issue_decisions",
            "manual_caption_text",
            "caption_timeline",
            "term_word_overrides",
            "current_issue_legacy_inputs",
        ],
    )?;
    let old = rows(before)?;
    let new = rows(after)?;
    let main = d["cue_id"].as_str();
    let other = d["neighbour_cue_id"].as_str();
    ensure!(
        main.is_some() || no_edit || !d["insert"].is_null(),
        "missing listen target"
    );
    ensure!(
        d["marked"] != true
            || (action == "correct"
                && main.is_some()
                && other.is_none()
                && d["timing"].is_null()
                && d["sound_checked"] == false),
        "invalid manual confirmation"
    );
    let ids = [main, other, d["insert"]["cue_id"].as_str()]
        .into_iter()
        .flatten()
        .filter(|id| match (old.get(id), new.get(id)) {
            (Some(a), Some(b)) => ["text", "start_ms", "end_ms"]
                .iter()
                .any(|field| a[*field] != b[*field]),
            (None, Some(_)) => true,
            _ => false,
        })
        .collect::<Vec<_>>();
    let timeline = "/studio_state/caption_timeline";
    if before.pointer(timeline) != after.pointer(timeline) {
        check_fields(
            before.pointer(timeline).unwrap_or(&empty),
            after.pointer(timeline).unwrap_or(&empty),
            &["instances"],
        )?;
    }
    for path in [
        "/studio_state/manual_caption_text",
        "/studio_state/term_word_overrides",
        "/studio_state/caption_timeline/instances",
    ] {
        let a = before.pointer(path);
        let b = after.pointer(path);
        if a != b {
            ensure!(!ids.is_empty(), "verdict changed caption metadata");
            check_fields(a.unwrap_or(&empty), b.unwrap_or(&empty), &ids)?;
        }
    }
    if let Some(inputs) = before["studio_state"].get("current_issue_legacy_inputs") {
        ensure!(
            after["studio_state"]["current_issue_legacy_inputs"] == *inputs,
            "changed review evidence"
        );
    }
    ensure!(
        other.is_none() || (main.is_some() && main != other),
        "bad listen neighbour"
    );
    let timing = &d["timing"];
    if !timing.is_null() {
        ensure!(
            matches!(action, "move_prev" | "move_next")
                && other.is_some()
                && timing.as_object().is_some_and(|m| m
                    .keys()
                    .all(|k| Some(k.as_str()) == main || Some(k.as_str()) == other)),
            "invalid listen timing"
        );
    }
    for (id, prefix) in [(main, ""), (other, "neighbour_")] {
        if let Some(id) = id {
            let row = old.get(id).context("missing listen caption")?;
            let updated = new.get(id).context("removed listen caption")?;
            ensure!(
                row["text"] == d[format!("{prefix}original_text")]
                    || (d["marked"] == true && d["replacement_text"] == row["text"]),
                "stale listen text"
            );
            let text = &d[format!("{prefix}replacement_text")];
            // Storing a verdict on a locked caption is allowed. Only a
            // requested edit needs write access, on each affected side.
            if (text.is_null() || text == &row["text"]) && timing.get(id).is_none() {
                ensure!(row == updated, "unrequested caption change");
            } else {
                unlocked(before, row)?;
            }
            ensure!(
                &updated["text"] == if text.is_null() { &row["text"] } else { text },
                "wrong listen edit"
            );
            check_fields(
                row,
                updated,
                &[
                    "text",
                    "appearance_override",
                    "appearance_generation",
                    "start_ms",
                    "end_ms",
                ],
            )?;
            if let Some(pair) = timing.get(id) {
                ensure!(
                    pair.as_array().is_some_and(|v| v.len() == 2)
                        && updated["start_ms"] == pair[0]
                        && updated["end_ms"] == pair[1]
                        && pair[0].is_u64()
                        && pair[1].as_u64() > pair[0].as_u64(),
                    "wrong listen interval"
                );
            } else {
                ensure!(
                    row["start_ms"] == updated["start_ms"] && row["end_ms"] == updated["end_ms"],
                    "undeclared listen timing"
                );
            }
        }
    }
    for (&id, row) in &old {
        if Some(id) != main && Some(id) != other {
            ensure!(new.get(id) == Some(row), "unrelated caption edit");
        }
    }
    let insert = &d["insert"];
    let original_ids = before["cues"]
        .as_array()
        .unwrap()
        .iter()
        .map(|row| &row["id"]);
    let kept_ids = after["cues"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|row| row["id"] != insert["cue_id"])
        .map(|row| &row["id"]);
    ensure!(
        original_ids.eq(kept_ids),
        "listen edit reordered existing captions"
    );
    if !insert.is_null() {
        ensure!(
            action == "correct" && main.is_none(),
            "invalid listen insertion"
        );
        let id = insert["cue_id"].as_str().context("missing insertion id")?;
        ensure!(!old.contains_key(id), "duplicate insertion id");
        let row = new.get(id).context("missing insertion")?;
        unlocked(before, row)?;
        for field in ["speaker_id", "text", "start_ms", "end_ms"] {
            ensure!(row[field] == insert[field], "incorrect listen insertion");
        }
    }
    ensure!(
        new.len() == old.len() + usize::from(!insert.is_null()),
        "wrong listen scope"
    );
    Ok(())
}

#[test]
fn locked_verdict_cannot_rewrite_caption_evidence() {
    use serde_json::json;
    let before = json!({
        "project_id":"p", "generation_metadata":{"media_identity":"m"}, "media":{"path":"x"},
        "cues":[{"id":"a","text":"keep","locked":true}],
        "studio_state":{"caption_timeline":{"version":1,"instances":{"a":{"words":[1]}}}}
    });
    let command = json!({
        "command":"apply_listen_decision","schema_version":1,"origin":"listen_check","made_by":"user",
        "project_id":"p","expected_revision":{"project_revision":0},"media_identity":"m",
        "media_path":"x","source_time":[0,1],"clock":"source","item_id":"x","decision":"skip",
        "decision_id":"d","edit_intent":"SKIPPED","cue_id":"a","sound_checked":false,
        "original_text":"keep","made_at":"now","learning_eligibility":{"eligible":false}
    });
    let mut valid = before.clone();
    valid["studio_state"]["current_issue_decisions"] = json!({"x":{
        "made_by":"user","made_at":"now","decision":"skip","decision_id":"d","edit_intent":"SKIPPED",
        "status":"ignored","heard":false,"text_before":"keep","text_after":"keep"
    }});
    validate(&before, &valid, &command).unwrap();
    for field in ["manual_caption_text", "term_word_overrides"] {
        let mut forged = valid.clone();
        forged["studio_state"][field] = json!({"a":"forged"});
        assert!(validate(&before, &forged, &command).is_err());
    }
    for field in ["version", "instances"] {
        let mut forged = valid.clone();
        forged["studio_state"]["caption_timeline"][field] = json!({});
        assert!(validate(&before, &forged, &command).is_err());
    }
}
