use crate::Source;
use serde_json::{Map, Value};
use ss_core::{Layer, ProjectInfo, Row, SoundEvent, Speaker, Storage};
use std::collections::HashSet;

/// `studio_sound_events.KINDS`.
const KINDS: [&str; 10] = ["laugh", "cough", "sigh", "throat", "pant", "inhale", "cry", "applause", "music", "other"];

/// A saved Studio project, read with the rules of `subtitle_text_targets.iter_text_entries`.
///
/// For files on disk only. A live document has edits that no file holds; there the Studio itself lists the rows
/// (bridge/studio_rows.py).
pub fn read_project(json: &str) -> Result<Source, String> {
    let root: Value = serde_json::from_str(json).map_err(|e| format!("not a project: {e}"))?;
    let cues = root["cues"].as_array().ok_or("not a project: no cues")?;
    let state = &root["studio_state"];
    let meta = &root["generation_metadata"];
    let string = |v: &Value| v.as_str().unwrap_or("").to_string();
    let ids = |v: &Value| -> HashSet<String> { v.as_array().into_iter().flatten().filter_map(|v| v.as_str().map(String::from)).collect() };
    let truthy = |v: &Value| !matches!(v, Value::Null | Value::Bool(false)) && v.as_str() != Some("") && v.as_i64() != Some(0);
    let (locked, locked_speakers) = (ids(&state["locked_cue_ids"]), ids(&state["locked_speakers"]));

    let language = match &meta["language"] {
        Value::Object(l) => [l.get("requested"), l.get("code")].into_iter().flatten().filter_map(Value::as_str)
            .find(|l| !l.is_empty() && !l.eq_ignore_ascii_case("auto")).unwrap_or("").to_string(),
        v => string(v),
    };
    let none = Map::new();
    let map = |v: &'_ Value| v.as_object().cloned().unwrap_or_else(|| none.clone());
    let (tracks, records, legacy) = (map(&meta["subtitle_imports"]["tracks"]), map(&meta["translation_records"]["records"]), map(&meta["translations"]));
    let target = Some(string(&meta["translation_records"]["target"])).filter(|t| !t.is_empty()).unwrap_or("zh-Hans".into());
    let short = |l: &str| l.split('-').next().unwrap_or("").to_string();

    let mut rows = Vec::with_capacity(cues.len());
    for cue in cues {
        let id = string(&cue["id"]);
        let speaker = string(&cue["speaker_id"]);
        let track = tracks.get(&speaker);
        let own = track.map_or(language.clone(), |t| string(&t["language"]));
        let role = track.map_or("", |t| t["role"].as_str().unwrap_or(""));
        let translated = role == "translation" || role == "independent" && !own.is_empty() && !language.is_empty() && short(&own) != short(&language);
        // One caption split over several clips: `id#part` is protected with `id`.
        let whole = id.split('#').next().unwrap_or(&id).to_string();
        let mut protect = Vec::new();
        if locked.contains(&id) || locked.contains(&whole) || truthy(&cue["locked"]) {
            protect.push("locked".to_string());
        }
        if locked_speakers.contains(&speaker) {
            protect.push("speaker_locked".into());
        }
        if truthy(&state["review_confirmations"][&id]) || truthy(&state["review_confirmations"][&whole]) {
            protect.push("confirmed".into());
        }
        if [&id, &whole].iter().any(|id| state["manual_caption_text"].get(id.as_str()).is_some()) {
            protect.push("manual".into());
        }
        let row = Row {
            cue_id: id.clone(), text: string(&cue["text"]), start_ms: cue["start_ms"].as_i64().unwrap_or(0), end_ms: cue["end_ms"].as_i64().unwrap_or(0),
            speaker_id: speaker.clone(), layer: if translated { Layer::Translation } else { Layer::Original }, storage: Storage::Cue,
            language: own, track_id: speaker.clone(), source: if track.is_some() { "import".into() } else { "asr".into() }, protect: protect.clone(),
        };
        // The text people see for a translation: a shared group text, the older table, or the record.
        let group = string(&cue["appearance_override"]["translation_group"]["text"]);
        let record = records.get(&id);
        let recorded = record.map_or(String::new(), |r| string(&r["text"]));
        let old = legacy.get(&id).map_or(String::new(), string);
        // An older table's text that differs from the record replaces the record, language included.
        let own_target = record.filter(|_| old.trim().is_empty() || old == recorded).map(|r| string(&r["target"]));
        let shown = [group, old, recorded].into_iter().find(|t| !t.trim().is_empty());
        if !row.text.trim().is_empty() {
            rows.push(row.clone());
        }
        if let Some(text) = shown {
            let language = own_target.filter(|t| !t.is_empty()).unwrap_or(target.clone());
            // A confirmation is about the original text. Locks hold for both.
            protect.retain(|p| p == "locked" || p == "speaker_locked");
            rows.push(Row {
                text, layer: Layer::Translation, storage: Storage::Translation, track_id: format!("translation-records:{language}"), language,
                source: "translation".into(), protect, ..row
            });
        }
    }
    let speakers = root["speakers"].as_array().into_iter().flatten()
        .map(|s| Speaker { id: string(&s["id"]), name: string(&s["name"]) }).filter(|s| !s.id.is_empty()).collect();
    let mut seen = HashSet::new();
    let events = state["sound_event_notes"].as_array().into_iter().flatten().filter_map(|e| Some(SoundEvent {
        id: e["id"].as_str().filter(|id| !id.is_empty())?.into(), kind: e["kind"].as_str().filter(|k| KINDS.contains(k))?.into(),
        start_ms: e["start_ms"].as_i64()?, end_ms: e["end_ms"].as_i64()?, confirmed: e["confirmed"] == true, speaker_id: None,
    })).filter(|e| e.start_ms >= 0 && e.end_ms > e.start_ms && seen.insert(e.id.clone())).collect();
    let project_id = Some(string(&root["project_id"])).filter(|p| !p.is_empty()).ok_or("not a project: no project_id")?;
    Ok(Source { info: ProjectInfo { project_id, speakers, events, ..Default::default() }, rows })
}
