//! Optional time-order index. No text, proofread state, track locks or history
//! live here. The original document supplies each requested row, including
//! after a text edit that left no changed IDs in the worker receipt.
use super::*;
use tubai_subtitles::{Cue, Fold, Index, Stamp};

pub(super) struct Lookup {
    index: Option<Index>,
    enabled: bool,
    builds: usize,
    shifts: usize,
    patches: usize,
    reads: usize,
}

// Share the canonical "cue:" key. Its constant prefix preserves tie order.
fn geometry(key: &Arc<str>, r: &Row) -> Cue {
    static EMPTY: std::sync::LazyLock<Arc<str>> = std::sync::LazyLock::new(|| "".into());
    Cue {
        id: key.clone(),
        start: r.start,
        end: r.end,
        text: EMPTY.clone(),
        speaker: EMPTY.clone(),
        review: false,
        translated: false,
    }
}

fn stamp(studio: &crate::studio::Studio) -> Stamp {
    Stamp {
        revision: studio.revision as u64,
        head: studio.head_id().to_owned(),
    }
}

impl Lookup {
    pub(super) fn new() -> Self {
        Self {
            index: None,
            enabled: std::env::var("TWOBYTE_SUBTITLE_INDEX").as_deref() == Ok("1"),
            builds: 0,
            shifts: 0,
            patches: 0,
            reads: 0,
        }
    }
    pub(super) fn status(&self) -> Value {
        json!({"enabled":self.enabled,"resident":self.index.is_some(),"reads":self.reads,
               "builds":self.builds,"shifts":self.shifts,"updates":self.patches})
    }
    pub(super) fn clear(&mut self) {
        self.index = None;
    }
    pub(super) fn on_commit(
        &mut self,
        doc: &Document,
        studio: &crate::studio::Studio,
        receipt: Option<&Value>,
    ) {
        let Some(mut index) = self.index.take() else {
            return;
        };
        let base = index.stamp().clone();
        let next = stamp(studio);
        let mut removals = Vec::new();
        let mut changed = Vec::new();
        let Some(edge) = receipt else {
            // Compatibility edits (including split/merge) can use the previous
            // pinned document only when it is the exact indexed predecessor.
            let Some(old) = studio.previous_document(&base.head) else {
                return;
            };
            let Some(diff) = doc.rows.changed_bounded(&old.rows, 128) else {
                return;
            };
            for (key, now, was) in diff {
                if !key.starts_with("cue:") {
                    continue;
                }
                match (was, now) {
                    (Some(a), Some(b)) if (a.start, a.end) == (b.start, b.end) => (),
                    (_, Some(r)) => changed.push(geometry(key, r)),
                    (_, None) => removals.push(key.clone()),
                }
            }
            if index.accepted(&base, next, &removals, changed).is_ok() {
                self.index = Some(index);
                self.patches += 1;
            }
            return;
        };
        if edge["geometry_unchanged"] == true {
            if index.accepted(&base, next, &[], vec![]).is_ok() {
                self.index = Some(index);
                self.patches += 1;
            }
            return;
        }
        if edge.get("count_delta").is_none() {
            return;
        }
        let Some(ids) = edge["ids"].as_array() else {
            return;
        };
        for key in ids {
            let Some(key) = key.as_str() else { return };
            if key.starts_with("cue:") {
                if let Some((name, r)) = doc.rows.get_key_value(key) {
                    changed.push(geometry(name, r));
                } else {
                    removals.push(key.into());
                }
            }
        }
        if let Some(t) = edge["translate"].as_array() {
            let (Some(pivot), Some(by)) = (
                t.first().and_then(Value::as_i64),
                t.get(1).and_then(Value::as_i64),
            ) else {
                return;
            };
            if let Ok(updated) = index.ripple(&base, next, pivot, by, removals, changed) {
                self.index = Some(updated);
                self.shifts += 1;
            }
            return;
        } else if !edge["suffix"].is_null() || edge["shifted"].as_u64().unwrap_or(0) > 128 {
            return;
        }
        if index.accepted(&base, next, &removals, changed).is_ok() {
            self.index = Some(index);
            self.patches += 1;
        }
    }

    pub(super) fn view<'a>(
        &'a mut self,
        doc: &Document,
        studio: Option<&crate::studio::Studio>,
    ) -> Option<tubai_subtitles::View<'a>> {
        if !self.enabled {
            return None;
        }
        let wanted = stamp(studio?);
        if self.index.as_ref().is_none_or(|i| i.stamp() != &wanted) {
            self.index = None;
            let cues = doc
                .rows
                .iter()
                .filter(|(_, r)| r.kind == "cue")
                .map(|(key, r)| geometry(key, r))
                .collect();
            self.index = Index::build(wanted.clone(), cues, Fold::new([])).ok();
            self.builds += 1;
        }
        self.reads += 1;
        self.index.as_ref()?.read(&wanted).ok()
    }
}

/// Identical absolute indices and lane pagination to Session::window.
/// A partial result is never visible if a geometry check fails.
pub(super) fn rows<'a>(
    doc: &Document,
    entries: impl Iterator<Item = (usize, &'a str, i64, i64)>,
    lane: Option<&str>,
    mut skip: usize,
    limit: usize,
) -> Option<Value> {
    let mut output = Vec::new();
    for (index, key, start, end) in entries {
        if output.len() == limit {
            break;
        }
        let r = doc.rows.get(key)?;
        if (r.start, r.end) != (start, end) || r.kind != "cue" {
            return None;
        }
        if lane.is_some_and(|id| id != r.track) {
            continue;
        }
        if skip != 0 {
            skip -= 1;
            continue;
        }
        let mut value = row(r);
        value["index"] = json!(index);
        output.push(value);
    }
    Some(Value::Array(output))
}
