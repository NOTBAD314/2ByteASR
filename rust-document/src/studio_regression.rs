//! Minimal witnesses from tb-chaos-fuzz, through the production Studio entry.
use super::*;

fn film() -> Value {
    json!({"schema_version":1,"media":{},"project_id":"test",
        "speakers":[{"id":"S01"}],"cues":[{"id":"c","speaker_id":"S01",
        "start_ms":0,"end_ms":500,"text":"original"}],
        "generation_metadata":{"translations":{},"translation_records":{"records":{}}},
        "studio_state":{"locked_speakers":[],"manual_caption_text":{}},
        "video_tracks":[],"audio_tracks":[]})
}

#[test]
fn native_lock_is_visible_to_field_edits_and_translation_owners() -> Result<()> {
    // --seed 90194313229 --only 6,11
    let mut doc = model::parse(&serde_json::to_vec(&film())?)?;
    let mut studio = Studio::new("root".into());
    let path = Path::new("unused");
    studio.apply(
        &json!({"op":"studio_native","parent":"root","target":"locked",
        "command":{"op":"lock","id":"cue:S01","locked":true}}),
        &mut doc,
        path,
    )?;
    let locked = doc.studio_snapshot()?;
    let status = studio.status();
    for record in [
        json!([["generation_metadata", "translations", "c"], [], ["new"]]),
        json!([["generation_metadata","translation_records","records","c"],[],[{"status":"cleared"}]]),
        json!([["studio_state", "manual_caption_text", "c"], [], ["new"]]),
        json!([["cues", 0, "text"], ["original"], ["new"]]),
    ] {
        let q = json!({"op":"studio_edit","parent":"locked","target":"bad","delta":[record]});
        assert!(studio.apply(&q, &mut doc, path).is_err(), "{q}");
        assert_eq!(doc.studio_snapshot()?, locked);
        assert_eq!(studio.status(), status);
    }
    studio.apply(
        &json!({"op":"studio_checkout","parent":"locked","target":"root"}),
        &mut doc,
        path,
    )?;
    assert_eq!(doc.studio_snapshot()?, film());
    studio.apply(
        &json!({"op":"studio_edit","parent":"root","target":"ok",
        "delta":[[["generation_metadata","translations","c"],[],["new"]]]}),
        &mut doc,
        path,
    )?;
    assert_eq!(
        doc.studio_snapshot()?["generation_metadata"]["translations"]["c"],
        "new"
    );
    Ok(())
}

#[test]
fn locked_clears_keep_their_source_fingerprint() -> Result<()> {
    let mut initial = film();
    initial["generation_metadata"]["translation_records"]["records"]["c"] =
        json!({"text":"","status":"cleared","source_sha":"old"});
    initial["studio_state"]["locked_speakers"] = json!(["S01"]);
    let mut doc = model::parse(&serde_json::to_vec(&initial)?)?;
    let mut graph = Studio::new("root".into());
    let request = json!({"op":"studio_edit","parent":"root","target":"bad",
        "delta":[[["generation_metadata","translation_records","records","c","source_sha"],["old"],["new"]]]});
    assert!(
        graph
            .apply(&request, &mut doc, Path::new("unused"))
            .is_err()
    );
    assert_eq!(doc.studio_snapshot()?, initial);
    Ok(())
}

#[test]
fn renaming_after_native_lock_does_not_unlock_the_main_track() -> Result<()> {
    let initial = video_film();
    let mut doc = model::parse(&serde_json::to_vec(&initial)?)?;
    let mut graph = Studio::new("root".into());
    let path = Path::new("unused");
    for q in [
        json!({"op":"studio_native","parent":"root","target":"lock","command":{"op":"lock","id":"video:V1","locked":true}}),
        json!({"op":"studio_edit","parent":"lock","target":"renamed","delta":[[["video_tracks",0,"name"],["V1"],["other"]]]}),
        json!({"op":"studio_checkout","parent":"renamed","target":"lock"}),
        json!({"op":"studio_checkout","parent":"lock","target":"renamed"}),
    ] {
        graph.apply(&q, &mut doc, path)?;
        let snapshot = doc.studio_snapshot()?;
        assert_eq!(snapshot["video_tracks"][0]["locked"], true);
        assert_eq!(snapshot["edit_sequence"]["video_track_locked"], true);
        let split = json!({"op":"studio_native","parent":graph.head,"target":"bad",
            "command":{"op":"split","id":"video:v","at":500,"new_id":"x"}});
        assert!(graph.apply(&split, &mut doc, path).is_err());
        assert_eq!(snapshot, doc.studio_snapshot()?);
    }
    Ok(())
}

fn video_film() -> Value {
    let mut initial = film();
    initial["media"] = json!({"path":"m.mp4","duration_ms":1000});
    initial["media_pool"] = json!([{"asset_id":"m","canonical_source":"m.mp4"}]);
    initial["video_tracks"] = json!([{"id":"V1","name":"V1","locked":false,"clips":[
        {"asset_id":"m","id":"v","timeline_in_ms":0,"timeline_out_ms":1000,"source_in_ms":0,"source_out_ms":1000}]}]);
    initial["edit_sequence"] = json!({"version":1,"source_path":"m.mp4","video_track_locked":false,
        "segments":[{"id":"v","source_path":"m.mp4","timeline_in_ms":0,"timeline_out_ms":1000,"source_in_ms":0,"source_out_ms":1000}]});
    initial
}

#[test]
fn legacy_clip_change_respects_the_sequence_lock() -> Result<()> {
    let mut imported = video_film();
    imported["edit_sequence"]["video_track_locked"] = json!(true);
    let mut held = model::parse(&serde_json::to_vec(&imported)?)?;
    let attempt = json!({"op":"studio_edit","parent":"root","target":"bad",
        "delta":[[["video_tracks",0,"clips",0,"name"],[],["x"]]]});
    assert!(
        Studio::new("root".into())
            .apply(&attempt, &mut held, Path::new("unused"))
            .is_err()
    );
    assert_eq!(held.studio_snapshot()?, imported);
    Ok(())
}

#[test]
fn field_lock_preserves_a_native_visibility_change() -> Result<()> {
    let mut doc = model::parse(&serde_json::to_vec(&film())?)?;
    let mut graph = Studio::new("root".into());
    for q in [
        json!({"op":"studio_native","parent":"root","target":"hide","command":{"op":"visibility","id":"cue:S01","enabled":false}}),
        json!({"op":"studio_edit","parent":"hide","target":"locked","delta":[[["studio_state","locked_speakers"],[[]],[["S01"]]]]}),
        json!({"op":"studio_checkout","parent":"locked","target":"hide"}),
        json!({"op":"studio_checkout","parent":"hide","target":"locked"}),
    ] {
        graph.apply(&q, &mut doc, Path::new("unused"))?;
        assert_eq!(
            doc.studio_snapshot()?["studio_state"]["subtitle_track_visibility"]["S01"],
            false
        );
    }
    Ok(())
}
