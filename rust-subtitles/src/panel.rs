//! On-demand borrowed detail. Host supplies policy decisions and evidence;
//! suggestions are display-only and never enter an edit implicitly.
use crate::{Stamp, View};
use anyhow::{Context, Result, ensure};
use serde::Serialize;
use serde_json::Value;

#[derive(Serialize)]
pub struct Detail<'a> {
    pub stamp: &'a Stamp,
    pub row: &'a Value,
    pub source_ms: Option<(i64, i64)>,
    pub language: &'a str,
    pub translations: &'a [(&'a str, &'a str)],
    pub receipt: &'a Value,
    pub manual: Option<&'a str>,
    pub locked: bool,
    pub quality: &'a Value,
    pub suggestions: &'a [Value],
    pub history_heads: &'a [&'a str],
}
#[derive(Clone, Copy)]
pub enum Field {
    Source,
    Project,
    Speaker,
    Style,
    Original,
    Text,
    Languages,
    Words,
    Manual,
    Locked,
    Quality,
    Suggestions,
    Evidence,
    History,
}
impl View<'_> {
    pub fn panel(&self, id: &str, d: &Detail, fields: &[Field]) -> Result<Value> {
        use serde_json::json;
        let (_, c) = self.get(id).context("missing cue")?;
        ensure!(
            self.0.stamp() == d.stamp
                && d.row["id"] == id
                && d.row["text"] == c.text.as_ref()
                && d.row["start_ms"] == c.start
                && d.row["end_ms"] == c.end,
            "stale detail"
        );
        let mut out = json!({"id":id,"stamp":d.stamp});
        for f in fields {
            match f {
                Field::Source => out["source_ms"] = json!(d.source_ms),
                Field::Project => out["project_ms"] = json!([c.start, c.end]),
                Field::Speaker => out["speaker_id"] = json!(c.speaker),
                Field::Style => {
                    for name in [
                        "style_id",
                        "appearance_override",
                        "effect_id",
                        "transform",
                        "raw_ass_override",
                        "base_preset_id",
                    ] {
                        if let Some(v) = d.row.get(name) {
                            out[name] = v.clone();
                        }
                    }
                }
                Field::Original => out["original_text"] = d.row["original_text"].clone(),
                Field::Text => out["text"] = json!(c.text),
                Field::Languages => {
                    out["language"] = json!(d.language);
                    out["translations"] = json!(d.translations);
                }
                Field::Words => out["words"] = d.receipt["words"].clone(),
                Field::Manual => out["manual"] = json!(d.manual),
                Field::Locked => out["locked"] = json!(d.locked),
                Field::Quality => out["quality"] = d.quality.clone(),
                Field::Suggestions => out["suggestions"] = json!(d.suggestions),
                Field::Evidence => out["evidence_refs"] = d.row["evidence_refs"].clone(),
                Field::History => out["history_heads"] = json!(d.history_heads),
            }
        }
        Ok(out)
    }
}
