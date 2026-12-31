//! Freeze V1 ancestry at the split, while every intermediate parent still exists.
use crate::{Document, Row};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    collections::HashSet,
};

const PARENT: &str = "_rust_split_parent";

pub fn capture(doc: &Document, parent: &Row, child: &str) -> Result<Value> {
    if parent.kind != "video" || parent.track != "V1" {
        return Ok(json!(parent.id));
    }
    let imported = doc.imported_lineage();
    // A removed ancestor is still a live reference. A sibling Undo branch,
    // in contrast, has its own set of rows and may reuse a generated ID.
    let mentions =
        |v: &Value| v == child || v.as_array().is_some_and(|a| a.iter().any(|x| x == child));
    ensure!(
        imported.get(child).is_none()
            && !imported
                .as_object()
                .is_some_and(|m| m.values().any(mentions))
            && !doc.rows.values().any(|r| {
                r.kind == "video" && r.track == "V1" && r.extra.get(PARENT).is_some_and(mentions)
            }),
        "reserved ancestor id {child}"
    );
    resolve(&doc.rows, imported, child, &json!(parent.id))
}

// Older native events hold an immediate parent string. New events hold
// the entire path in the same private field, stripped from legacy clips.
pub fn resolve<'a>(
    rows: &'a crate::model::Rows,
    imported: &Value,
    child: &str,
    mut value: &'a Value,
) -> Result<Value> {
    let mut seen = HashSet::from([child.to_owned()]);
    let mut path = Vec::new();
    let mut add = |id: &str| -> Result<()> {
        ensure!(
            !id.is_empty() && seen.insert(id.to_owned()),
            "cyclic split metadata"
        );
        path.push(json!(id));
        Ok(())
    };
    loop {
        if let Some(ancestors) = value.as_array() {
            ensure!(!ancestors.is_empty(), "empty split metadata");
            for ancestor in ancestors {
                add(ancestor.as_str().context("invalid ancestor id")?)?;
            }
            break;
        }
        let id = value.as_str().context("invalid split metadata")?;
        add(id)?;
        if let Some(next) = rows
            .get(&format!("video:{id}"))
            .and_then(|r| r.extra.get(PARENT))
        {
            value = next;
            continue;
        }
        if let Some(ancestors) = imported.get(id) {
            for ancestor in ancestors.as_array().context("invalid segment lineage")? {
                add(ancestor.as_str().context("invalid ancestor id")?)?;
            }
        }
        break;
    }
    Ok(Value::Array(path))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{edit, history::History, model};

    fn apply(h: &mut History, doc: &mut Document, cmd: Value) -> Result<()> {
        let d = edit::prepare(doc, &cmd)?;
        doc.check_edit(&cmd, &d.rows)?;
        h.commit(doc, d)?;
        Ok(())
    }

    #[test]
    fn deleted_parent_retains_ancestry_across_branches_and_replay() -> Result<()> {
        let raw = serde_json::to_vec(&json!({
            "schema_version":1, "media":{"path":"v.mp4","duration_ms":1000},
            "video_tracks":[{"id":"V1","clips":[{"id":"A","asset_id":"m","source_out_ms":1000}]}],
            "edit_sequence":{"segment_lineage":{"A":["origin"]}}
        }))?;
        let mut doc = model::parse(&raw)?;
        let mut h = History::default();
        let split = |id: &str, at: i64, new_id: &str| {
            json!({
                "op":"split","id":format!("video:{id}"),"at":at,"new_id":new_id
            })
        };
        let delete = |id: &str| json!({"op":"delete","ids":[format!("video:{id}")]});
        apply(&mut h, &mut doc, split("A", 100, "B"))?;
        apply(&mut h, &mut doc, delete("A"))?;
        assert!(apply(&mut h, &mut doc, split("B", 300, "A")).is_err());
        assert_eq!(h.revision(), 2);
        h.undo(&mut doc)?;
        h.undo(&mut doc)?;
        apply(&mut h, &mut doc, split("A", 200, "B"))?;
        apply(&mut h, &mut doc, split("B", 300, "C"))?;
        apply(&mut h, &mut doc, delete("B"))?;
        assert!(apply(&mut h, &mut doc, split("A", 50, "B")).is_err());
        assert!(apply(&mut h, &mut doc, split("C", 600, "origin")).is_err());
        let mut reopened = model::parse(&raw)?;
        let mut replay = History::replay(&mut reopened, h.events(0))?;
        assert_eq!(replay.revision(), 7);
        for _ in 0..2 {
            let legacy: Value = serde_json::from_slice(&reopened.legacy()?)?;
            assert_eq!(
                legacy["edit_sequence"]["segment_lineage"]["C"],
                json!(["B", "A", "origin"])
            );
            assert!(legacy["video_tracks"][0]["clips"][1].get(PARENT).is_none());
            assert_eq!(reopened.render()?["edit_sequence"], legacy["edit_sequence"]);
            replay.undo(&mut reopened)?;
            replay.redo(&mut reopened, None)?;
        }
        Ok(())
    }
}
