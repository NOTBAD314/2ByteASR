//! Prepare small Studio transactions from accepted rows. No replay on the GUI
//! project. Return the ordinary reversible records, so old journal readers
//! and the existing lock, history, projection and rollback checks stay in use.
use super::*;
use anyhow::bail;

const META: &str = "generation_metadata";
const STATE: &str = "studio_state";
const TEXTS: &str = "translations";
const RECORDS: &str = "translation_records";
const REVIEW: &str = "glossary_proofread_review";
const DECISIONS: &str = "glossary_proofread_decisions";
const ISSUES: &str = "current_issue_decisions";
const VISIBILITY: &str = "subtitle_track_visibility";

fn change(out: &mut Vec<Value>, path: Value, old: Option<&Value>, new: Option<&Value>) {
    if old != new {
        out.push(json!([
            path,
            old.into_iter().collect::<Vec<_>>(),
            new.into_iter().collect::<Vec<_>>()
        ]));
    }
}

fn text<'a>(row: &'a Value, key: &str) -> Result<&'a str> {
    row[key]
        .as_str()
        .filter(|id| !id.is_empty())
        .context("invalid field identity")
}

fn items(row: &Value) -> Result<&[Value]> {
    let rows = row["rows"].as_array().context("missing field rows")?;
    let mut seen = HashSet::new();
    for item in rows {
        ensure!(seen.insert(text(item, "id")?), "duplicate field identity");
    }
    ensure!(!rows.is_empty(), "empty field intent");
    Ok(rows)
}

impl Document {
    pub(crate) fn plan_fields(&self, cmd: &Value) -> Result<Vec<Value>> {
        let mut out = Vec::new();
        match text(cmd, "kind")? {
            "style" | "appearance" => self.style_fields(cmd, &mut out)?,
            "translation" => self.translation_fields(cmd, &mut out)?,
            "visibility" => {
                let key = text(cmd, "id")?;
                let mut live = json!({"studio_state":{}});
                if let Some(bank) = self.entry(STATE, VISIBILITY) {
                    ensure!(bank.is_object(), "invalid visibility map");
                    live[STATE][VISIBILITY] = bank.clone();
                }
                self.project_speakers(&self.tracks, &mut live)?;
                let bank = live[STATE].get(VISIBILITY);
                let value = bank.and_then(|v| v.get(key));
                ensure!(
                    value.unwrap_or(&Value::Bool(true)) == &cmd["before"]
                        && cmd["after"].is_boolean(),
                    "stale subtitle visibility"
                );
                if bank.is_some() {
                    change(
                        &mut out,
                        json!([STATE, VISIBILITY, key]),
                        value,
                        Some(&cmd["after"]),
                    );
                } else {
                    change(
                        &mut out,
                        json!([STATE, VISIBILITY]),
                        None,
                        Some(&json!({(key):cmd["after"]})),
                    );
                }
            }
            "issues" | "proofread" => self.review_fields(cmd, &mut out)?,
            _ => bail!("unknown field intent"),
        }
        Ok(out)
    }

    fn style_fields(&self, cmd: &Value, out: &mut Vec<Value>) -> Result<()> {
        let appearance = cmd["kind"] == "appearance";
        for item in items(cmd)? {
            let id = text(item, "id")?;
            let rank = item["rank"].as_u64().context("invalid caption rank")? as usize;
            let key = self.cue_keys().get(rank).context("missing caption rank")?;
            let row = self.rows.get(key).context("missing caption")?;
            ensure!(id == row.id && row.kind == "cue", "stale caption rank");
            let value = self.row_json(key, row);
            let fields = item["after"].as_object().context("missing visual fields")?;
            ensure!(!fields.is_empty(), "empty visual intent");
            for (field, next) in fields {
                ensure!(
                    if appearance {
                        field == "appearance_override" && next.is_object()
                    } else {
                        matches!(
                            field.as_str(),
                            "style_id" | "effect_id" | "raw_ass_override"
                        ) && next.is_string()
                    },
                    "invalid visual field"
                );
                let old = value.get(field).context("missing visual field")?;
                ensure!(
                    item["before"].get(field) == Some(old),
                    "stale caption style"
                );
                change(out, json!(["cues", rank, field]), Some(old), Some(next));
            }
            if appearance {
                let generation = value["appearance_generation"]
                    .as_u64()
                    .and_then(|n| n.checked_add(1))
                    .context("invalid appearance generation")?;
                change(
                    out,
                    json!(["cues", rank, "appearance_generation"]),
                    value.get("appearance_generation"),
                    Some(&json!(generation)),
                );
            }
        }
        Ok(())
    }

    fn translation_fields(&self, cmd: &Value, out: &mut Vec<Value>) -> Result<()> {
        let id = text(cmd, "id")?;
        let row = self
            .rows
            .get(&format!("cue:{id}"))
            .context("missing translated caption")?;
        let bank = self.entry(META, RECORDS);
        let view = self.entry(META, TEXTS);
        let record = &cmd["record"];
        let target = text(record, "target")?;
        let words = record["text"].as_str().context("invalid translated text")?;
        ensure!(
            record["origin"] == "manual"
                && record["source_text"] == row.text
                && (record["cleared"] == true) == words.is_empty(),
            "stale manual translation"
        );
        ensure!(
            !self.tracks[&format!("cue:{}", row.track)].locked
                && !translation_locked(&self.root[STATE]),
            "locked translation"
        );
        let previous = bank.and_then(|v| v["records"].get(id));
        let old = view.and_then(|v| v.get(id));
        ensure!(
            cmd["had_records"] == bank.is_some()
                && cmd["had_view"] == view.is_some()
                && previous.unwrap_or(&Value::Null) == &cmd["before_record"]
                && old.and_then(Value::as_str).unwrap_or("") == cmd["before"]
                && view.is_none_or(Value::is_object),
            "stale translation value"
        );
        if let Some(stored) = bank {
            ensure!(
                stored["records"].is_object() && stored["target"] == target,
                "stale translation target"
            );
            change(
                out,
                json!([META, RECORDS, "records", id]),
                previous,
                Some(record),
            );
        } else {
            change(
                out,
                json!([META, RECORDS]),
                None,
                Some(&json!({
                    "version":1,"target":target,"history":[],"records":{(id):record}
                })),
            );
        }
        if view.is_some() {
            change(
                out,
                json!([META, TEXTS, id]),
                old,
                (!words.is_empty()).then_some(&record["text"]),
            );
        } else {
            let first = if words.is_empty() {
                json!({})
            } else {
                json!({(id):words})
            };
            change(out, json!([META, TEXTS]), None, Some(&first));
        }
        Ok(())
    }

    fn review_fields(&self, cmd: &Value, out: &mut Vec<Value>) -> Result<()> {
        let proof = cmd["kind"] == "proofread";
        let key = if proof { DECISIONS } else { ISSUES };
        let bank = self.entry(STATE, key);
        ensure!(bank.is_none_or(Value::is_object), "invalid decisions");
        // REVIEW is derived on the editor thread. A worker bound before an
        // answer arrived may have no copy of that answer. Never replace it.
        if proof
            && !cmd["review_present"]
                .as_bool()
                .context("missing review scope")?
        {
            change(
                out,
                json!([STATE, REVIEW]),
                None,
                Some(&json!({
                    "version":1,"round_id":text(cmd,"round_id")?,"rows":{}
                })),
            );
        }
        let mut new_bank = json!({});
        for item in items(cmd)? {
            let id = text(item, "id")?;
            let was = bank.and_then(|v| v.get(id));
            ensure!(
                was.unwrap_or(&Value::Null) == &item["before"],
                "stale decision"
            );
            let next = item.get("after").context("missing decision")?;
            ensure!(
                proof || next.is_null() || next.is_object(),
                "invalid decision"
            );
            let value = (!next.is_null()).then_some(next);
            if bank.is_some() {
                change(out, json!([STATE, key, id]), was, value);
            } else if value.is_some() {
                new_bank[id] = next.clone();
            }
            if proof && item["dismiss"] == true {
                if !item["row_present"].as_bool().context("missing row scope")? {
                    change(
                        out,
                        json!([STATE, REVIEW, "rows", id]),
                        None,
                        Some(&json!({})),
                    );
                }
                for (name, value) in [("retained", false), ("dismissed", true)] {
                    let prior = item["flags"].get(name);
                    ensure!(prior.is_none_or(Value::is_boolean), "invalid review flag");
                    change(
                        out,
                        json!([STATE, REVIEW, "rows", id, name]),
                        prior,
                        Some(&json!(value)),
                    );
                }
            }
        }
        if bank.is_none() && new_bank != json!({}) {
            change(out, json!([STATE, key]), None, Some(&new_bank));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn doc() -> Result<Document> {
        parse(&serde_json::to_vec(&json!({
            "schema_version":1,"media":{},"project_id":"w13",
            "speakers":[{"id":"s"}],"audio_tracks":[],"video_tracks":[],
            "studio_state":{},"generation_metadata":{},
            "cues":[{"id":"a","text":"line","speaker_id":"s","start_ms":0,"end_ms":100,
                     "style_id":"default","appearance_override":{},"appearance_generation":4}]
        }))?)
    }

    #[test]
    fn planning_returns_only_owned_rows_and_never_mutates_on_error() -> Result<()> {
        let doc = doc()?;
        let before = doc.studio_snapshot()?;
        let row = json!({"id":"a","rank":0,"before":{"appearance_override":{}},
            "after":{"appearance_override":{"size":37}}});
        let cmd = json!({"kind":"appearance","rows":[row]});
        let out = doc.plan_fields(&cmd)?;
        assert_eq!(
            json!(out),
            json!([
                [["cues",0,"appearance_override"],[{}],[{"size":37}]],
                [["cues",0,"appearance_generation"],[4],[5]]
            ])
        );
        for (field, value) in [
            ("id", json!("other")),
            ("rank", json!(1)),
            ("before", json!({})),
            ("after", json!({"text":"undeclared"})),
            ("after", json!({"appearance_override":"string"})),
        ] {
            let mut bad = cmd.clone();
            bad["rows"][0][field] = value;
            assert!(doc.plan_fields(&bad).is_err());
        }
        assert!(
            doc.plan_fields(&json!({"kind":"appearance","rows":[row,row]}))
                .is_err()
        );
        assert_eq!(doc.studio_snapshot()?, before);
        Ok(())
    }

    #[test]
    fn manual_clear_checks_source_and_preserves_the_receipt() -> Result<()> {
        let doc = doc()?;
        let record = json!({"text":"","source_text":"line","target":"en","origin":"manual","cleared":true,
            "previous":[{"text":"kept"}],"source_sha":"identity","manual_punctuation_epoch":1});
        let cmd = json!({"kind":"translation","id":"a","had_view":false,"had_records":false,
            "before":"","before_record":null,"record":record});
        let out = doc.plan_fields(&cmd)?;
        assert_eq!(out[0][2][0]["records"]["a"], record);
        assert_eq!(out[1][2][0], json!({}));
        for (key, value) in [
            ("source_text", json!("stale")),
            ("cleared", json!(false)),
            ("origin", json!("ai")),
        ] {
            let mut bad = cmd.clone();
            bad["record"][key] = value;
            assert!(doc.plan_fields(&bad).is_err());
        }
        Ok(())
    }

    #[test]
    fn a_stale_review_or_mixed_request_cannot_publish_a_node() -> Result<()> {
        let mut doc = doc()?;
        let before = doc.studio_snapshot()?;
        let mut graph = crate::studio::Studio::new("root".into());
        let valid = json!({"op":"studio_edit","field_intent":{"kind":"issues",
            "rows":[{"id":"one","before":null,"after":{"status":"ok"}}]},
            "publish_token":"a".repeat(32),"parent":"root","target":"item"});
        let path = std::path::Path::new("unused");
        for key in ["delta", "decision", "targets", "discard_unpublished"] {
            let mut bad = valid.clone();
            bad[key] = json!([]);
            assert!(graph.apply(&bad, &mut doc, path).is_err());
        }
        let mut bad = valid.clone();
        bad["field_intent"]["rows"][0]["before"] = json!({"status":"changed"});
        assert!(graph.apply(&bad, &mut doc, path).is_err());
        assert_eq!(graph.status()["revision"], 0);
        assert_eq!(doc.studio_snapshot()?, before);
        let (receipt, _) = graph.apply(&valid, &mut doc, path)?;
        assert_eq!(receipt["accepted_delta"][0][0], json!([STATE, ISSUES]));
        graph.apply(
            &json!({"op":"studio_checkout","parent":"item","target":"root",
            "discard_unpublished":"a".repeat(32)}),
            &mut doc,
            path,
        )?;
        assert_eq!(doc.studio_snapshot()?, before);
        assert_eq!(graph.status()["edges"], 0);
        Ok(())
    }
}
