//! Whose word counts for each entry of a project. The table is the one Python reads.
use serde_json::Value;
use std::{
    collections::{HashMap, HashSet},
    sync::LazyLock,
};

const TABLE: &str = include_str!("../../twobyteasr/projects/project_fields.json");
pub(crate) const GROUPS: [&str; 2] = ["studio_state", "generation_metadata"];

struct Table {
    root: Vec<String>,
    formal: HashMap<&'static str, HashSet<String>>,
    listed: HashMap<&'static str, HashSet<String>>,
    unrecorded: HashMap<&'static str, HashSet<String>>,
    observed: HashSet<String>,
    record_notes: HashSet<String>,
}

static FIELDS: LazyLock<Table> = LazyLock::new(|| {
    let table: Value = serde_json::from_str(TABLE).expect("field table");
    let names = |list: &Value| -> HashSet<String> {
        list.as_array()
            .expect("field list")
            .iter()
            .map(|v| v.as_str().expect("field name").to_owned())
            .collect()
    };
    Table {
        root: serde_json::from_value(table["root"]["formal"].clone()).expect("formal roots"),
        formal: GROUPS
            .map(|g| (g, &names(&table[g]["formal"]) | &names(&table[g]["history"])))
            .into(),
        listed: GROUPS
            .map(|g| {
                let kinds = ["formal", "view", "derived", "history"];
                (g, kinds.iter().flat_map(|k| names(&table[g][k])).collect())
            })
            .into(),
        unrecorded: GROUPS
            .map(|g| (g, names(&table[g]["unrecorded"])))
            .into(),
        observed: names(&table["media_pool"]["derived"]),
        record_notes: names(&table["generation_metadata"]["record_notes"]),
    }
});

/// Stable display order, shared with the Python snapshot and version browser.
pub(crate) fn formal_roots() -> &'static [String] {
    &FIELDS.root
}

/// Only a command changes a formal entry. The editor owns every other one, listed or not.
pub(crate) fn formal(group: &str, key: &str) -> bool {
    FIELDS.formal.get(group).is_none_or(|keys| keys.contains(key))
}

/// The value in the file counts on opening: older versions also wrote it without a step.
pub(crate) fn saved_value_counts(group: &str, key: &str) -> bool {
    !formal(group, key) || FIELDS.unrecorded[group].contains(key)
}

/// What a look at a media file says about it. Never a change of the project.
pub(crate) fn observed_media() -> &'static HashSet<String> {
    &FIELDS.observed
}

/// What the program notes beside a translation. Opening a project may note it again.
pub(crate) fn record_note(key: &str) -> bool {
    FIELDS.record_notes.contains(key)
}

pub(crate) fn formal_media(row: &Value) -> Value {
    let mut row = row.clone();
    if let Some(fields) = row.as_object_mut() {
        fields.retain(|key, _| !observed_media().contains(key));
    }
    row
}

/// `row`, with what was last seen of its file.
pub(crate) fn observed(row: &Value, seen: &Value) -> Value {
    let mut row = formal_media(row);
    if let Some(fields) = row.as_object_mut() {
        for key in observed_media() {
            if let Some(value) = seen.get(key) {
                fields.insert(key.clone(), value.clone());
            }
        }
    }
    row
}

/// An entry this version does not know: a later one may have added it. What it holds is never written over.
pub(crate) fn unlisted(path: &[Value]) -> bool {
    let part = |i: usize| path.get(i).and_then(Value::as_str);
    match (part(0), part(1)) {
        (Some(group), Some(key)) => FIELDS.listed.get(group).is_some_and(|keys| !keys.contains(key)),
        _ => false,
    }
}

pub(crate) fn owned_by_editor(path: &[Value]) -> bool {
    let part = |i: usize| path.get(i).and_then(Value::as_str);
    match part(0) {
        Some(group) if GROUPS.contains(&group) => part(1).is_some_and(|key| !formal(group, key)),
        Some("media_pool") => part(2).is_some_and(|key| observed_media().contains(key)),
        _ => false,
    }
}
