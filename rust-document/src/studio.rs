//! One Rust branch graph for full Studio. Only legacy edges materialize schema-1 JSON.
use crate::model::{self, Document, Touched};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet},
    path::Path,
    sync::Arc,
};

#[path = "studio_native.rs"]
mod native;
pub(crate) use native::Native;
#[cfg(test)]
#[path = "studio_two_ways.rs"]
mod two_ways;
#[cfg(test)]
#[path = "studio_regression.rs"]
mod regression;

enum Change {
    Legacy(Value),
    Fields(Value),
    Native(Box<Native>),
}
struct Edge {
    parent: String,
    change: Change,
}

/// Append a checksum only when admitting an edge. Freeze takes one Arc;
/// no UI request walks, clones or decompresses the undo graph.
#[derive(Clone, Default)]
pub(crate) struct HistoryProof {
    edges: Arc<Vec<Arc<(String, Value)>>>,
    native: bool,
}

impl HistoryProof {
    fn record(&mut self, node: &str, edge: &Edge) {
        let digest = match &edge.change {
            Change::Native(n) => {
                self.native = true;
                let marker = [(["@studio_native"], [(); 0], [&n.wire])];
                model::field_digest(&(&edge.parent, false, marker))
            }
            Change::Fields(delta) => model::field_digest(&(&edge.parent, true, delta)),
            Change::Legacy(delta) => model::field_digest(&(&edge.parent, false, delta)),
        };
        // A malformed value can never produce a matching Python checksum.
        // Do not report a failed edit after the document has already changed.
        let entry = Arc::new((node.to_owned(), digest.unwrap_or(Value::Null)));
        Arc::make_mut(&mut self.edges).push(entry);
    }

    pub(crate) fn attach(&self, projection: &mut Value) {
        let proof = &mut projection["persistence_sha256"];
        proof["journal"] = Value::Object(self.edges.iter().map(|e| (**e).clone()).collect());
        proof["native"] = Value::Bool(self.native);
    }
}

pub struct Studio {
    initial: String,
    anchor: Option<Document>,
    previous: Option<(String, Document)>,
    head: String,
    root: String,
    pub revision: usize,
    history_bytes: usize,
    edges: HashMap<String, Edge>,
    pub(crate) history_proof: HistoryProof,
    // Only the latest as-yet unpublished leaf can be revoked. Do not retain
    // a second document or history vector on the normal commit path.
    provisional: Option<(String, usize, bool, Option<String>)>,
    decisions: HashSet<String>,
}

struct Action<'a> {
    node: &'a str,
    parent: &'a str,
    reverse: bool,
    delta: Option<&'a Value>,
    fields: bool,
}

pub(crate) fn locked(root: &Value, row: &Value) -> bool {
    let state = &root["studio_state"];
    let key = row["id"].as_str().unwrap_or("");
    let speaker = row["speaker_id"].as_str().unwrap_or("S00");
    let translated =
        key.ends_with("#tr") || row["transform"]["_language_materialized"] == "translation";
    ["locked_speakers", "subtitle_track_locks"].iter().any(|k| {
        state[*k].as_array().is_some_and(|a| {
            a.iter()
                .any(|t| t == speaker || (translated && t == "translation"))
        })
    }) || state["locked_cue_ids"].as_array().is_some_and(|a| {
        a.iter()
            .any(|t| t == key || t == key.split('#').next().unwrap_or(key))
    })
}
fn cues(root: &Value) -> Result<&Vec<Value>> {
    root["cues"].as_array().context("missing cues")
}
fn by_id(root: &Value) -> Result<HashMap<&Value, &Value>> {
    Ok(cues(root)?.iter().map(|c| (&c["id"], c)).collect())
}

/// The same words. What they were made from may be noted anew: the original is not locked with them.
fn same_translation(before: Option<&Value>, after: Option<&Value>) -> bool {
    match (before, after) {
        (Some(Value::Object(a)), Some(Value::Object(b))) => {
            let source = |key: &String| key == "source_text" || key == "source_sha";
            a.iter()
                .all(|(key, value)| source(key) || b.get(key) == Some(value))
                && b.keys().all(|key| source(key) || a.contains_key(key))
        }
        _ => before == after,
    }
}

// `with_captions` hands over only what is read here: add a field there as well.
// An explicit unlock can retire a default lane that has no audio. Verify the
// exact three records, including the removed link, before accepting this case.
// A delete on its own, a populated lane or any other change stays locked.
fn retires_empty_link(root: &Value, delta: &Value) -> bool {
    let Some([unlock, remove, unlink]) = delta.as_array().map(Vec::as_slice) else {
        return false;
    };
    let Some(index) = unlock[0][1].as_u64() else { return false; };
    if *unlock != json!([["audio_tracks", index, "locked"], [true], [false]]) {
        return false;
    }
    let Some(lane) = root["audio_tracks"].get(index as usize) else { return false; };
    let (Some(id), Some(video)) = (lane["id"].as_str(), lane["linked_video_track_id"].as_str()) else {
        return false;
    };
    let Some(links) = root["av_track_groups"].as_array() else { return false; };
    let mut pairs = links.iter().enumerate().filter(|(_, link)| link["audio_track_id"] == id);
    let Some((rank, link)) = pairs.next() else { return false; };
    let mut empty = lane.clone();
    empty["locked"] = json!(false);
    let state = &root["studio_state"];
    !id.is_empty() && !video.is_empty() && lane["locked"] == true
        && state["audio_master_track_id"] != id
        && state["audio_track_gain_db"].get(id).is_none()
        && state["audio_keyframes"].get(id).is_none()
        && lane["clips"].as_array().is_some_and(Vec::is_empty)
        && lane["name"] == id && lane["enabled"] == true
        && lane["muted"] != true && lane["soloed"] != true
        && lane["stream_ordinal"].as_i64().unwrap_or(-1) < 0
        && pairs.next().is_none() && link["video_track_id"] == video && link["linked"] == true
        && link["id"] == format!("av-{}-{}", video.to_lowercase(), id.to_lowercase())
        && *remove == json!([["audio_tracks"], [empty], [], index])
        && *unlink == json!([["av_track_groups"], [link], [], rank])
}

pub(crate) fn translation_record<'a>(root: &'a Value, key: &str) -> Option<&'a Value> {
    let bank = &root["generation_metadata"]["translation_records"];
    // An id such as "records" or "target" is not the entire modern header.
    bank.get("records").filter(|rows| rows.is_object()).unwrap_or(bank).get(key)
}

pub(crate) fn validate_locks(old: &Value, new: &Value) -> Result<()> {
    let existing = by_id(old)?;
    let updated = by_id(new)?;
    if ["locked_speakers", "subtitle_track_locks"]
        .iter()
        .any(|key| {
            old["studio_state"][*key]
                .as_array()
                .is_some_and(|a| a.iter().any(|t| t == "translation"))
        })
    {
        // A caption that is cut, joined or removed takes its translation along.
        // Every other one must keep the locked words.
        let reshaped = |id: &str| {
            let id = json!(id);
            match (existing.get(&id), updated.get(&id)) {
                (Some(a), Some(b)) => {
                    existing.len() != updated.len()
                        && ["start_ms", "end_ms"].iter().any(|k| a[*k] != b[*k])
                }
                (None, None) => false,
                _ => true,
            }
        };
        let caption = |id: &str| {
            let id = json!(id);
            existing.contains_key(&id) || updated.contains_key(&id)
        };
        for path in [
            "/translations",
            "/translation_records/records",
            "/translation_records",
        ] {
            let words = |root: &Value| {
                root["generation_metadata"]
                    .pointer(path)
                    .and_then(Value::as_object)
                    .cloned()
                    .unwrap_or_default()
            };
            let (before, after) = (words(old), words(new));
            for id in before.keys().chain(after.keys()) {
                // Beside the oldest records, by caption, stand the headers of the newer form.
                ensure!(
                    same_translation(before.get(id), after.get(id))
                        || reshaped(id)
                        || path == "/translation_records" && !caption(id),
                    "locked translation layer"
                );
            }
        }
    }
    // In the order of the file: of two reasons to refuse, always the same one is named.
    for id in cues(old)?.iter().map(|c| &c["id"]) {
        let c = existing[id];
        if locked(old, c) {
            ensure!(updated.get(id) == Some(&c), "locked caption");
            let key = id.as_str().unwrap_or("");
            ensure!(
                old["studio_state"]["manual_caption_text"].get(key)
                    == new["studio_state"]["manual_caption_text"].get(key),
                "locked manual caption"
            );
            ensure!(translation_record(old, key) == translation_record(new, key), "locked translation record");
            ensure!(
                old["generation_metadata"]["translations"].get(key)
                    == new["generation_metadata"]["translations"].get(key),
                "locked translation"
            );
        }
    }
    for id in cues(new)?.iter().map(|c| &c["id"]) {
        let c = updated[id];
        ensure!(
            !locked(old, c) || existing.get(id) == Some(&c),
            "locked destination"
        );
    }
    for key in ["audio_tracks", "video_tracks"] {
        for track in old[key]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|t| t["locked"] == true || (key == "video_tracks"
                && t["id"] == "V1" && old["edit_sequence"]["video_track_locked"] == true))
        {
            let other = new[key]
                .as_array()
                .and_then(|ts| ts.iter().find(|t| t["id"] == track["id"]));
            ensure!(
                other.is_some_and(|t| t["clips"] == track["clips"]),
                "locked media lane"
            );
        }
    }
    Ok(())
}

/// The saved content of a document. Qt paint counters are not persisted user edits.
fn content(doc: &Document) -> Result<Value> {
    Ok(model::content(doc.studio_snapshot()?))
}

// Larger than any tidying seen on opening. Beyond it the older steps are given up instead.
const TIDY_LIMIT: usize = 32 * 1024 * 1024;

/// The captions of a document that the records of one step have met so far.
#[derive(Default)]
struct Met {
    seen: HashSet<usize>,
    splices: Vec<(usize, usize, usize)>,
}

impl Met {
    /// The place in the document before the step, for a caption no earlier record of the step has touched.
    fn first(&mut self, mut place: usize) -> Option<usize> {
        for &(start, removed, added) in self.splices.iter().rev() {
            if place >= start + added {
                place = place - added + removed;
            } else if place >= start {
                return None;
            }
        }
        self.seen.insert(place).then_some(place)
    }

    fn spliced(&mut self, start: usize, removed: usize, added: usize) {
        self.splices.push((start, removed, added));
    }
}

impl Studio {
    #[cfg(feature = "in-process")]
    pub(crate) fn with_anchor(doc: &Document) -> Self {
        let mut studio = Self::new("root".into());
        studio.anchor = Some(doc.pin_studio());
        studio
    }

    pub fn new(head: String) -> Self {
        Self {
            initial: head.clone(),
            root: head.clone(),
            anchor: None,
            previous: None,
            head,
            revision: 0,
            history_bytes: 0,
            edges: HashMap::new(),
            history_proof: HistoryProof::default(),
            provisional: None,
            decisions: HashSet::new(),
        }
    }
    pub(crate) fn previous_document(&self, head: &str) -> Option<&Document> {
        self.previous.as_ref().filter(|(id, _)| id == head).map(|(_, doc)| doc)
    }

    pub(crate) fn head_id(&self) -> &str {
        &self.head
    }

    pub fn status(&self) -> Value {
        json!({"head":self.head,"revision":self.revision,"edges":self.edges.len(),
            "authority":"rust-studio","history_bytes":self.history_bytes})
    }

    fn known(&self, node: &str) -> bool {
        self.root == node || self.edges.contains_key(node)
    }

    fn insert(&mut self, node: String, edge: Edge) {
        self.history_proof.record(&node, &edge);
        // Portable journal bytes. Process heap is measured independently.
        self.history_bytes += match &edge.change {
            Change::Native(n) => n.wire.len(),
            Change::Legacy(records) | Change::Fields(records) => crate::history::json_heap(records),
        };
        if node == self.root {
            self.root.clone_from(&edge.parent);
        }
        self.edges.insert(node, edge);
    }

    fn route<'a>(&'a self, from: &'a str, to: &'a str) -> Result<Vec<Action<'a>>> {
        let action = |node, reverse| {
            let edge = &self.edges[node];
            Action {
                node,
                parent: &edge.parent,
                reverse,
                delta: None,
                fields: matches!(edge.change, Change::Fields(_)),
            }
        };
        if from == to {
            return Ok(Vec::new());
        }
        if self.edges.get(from).is_some_and(|e| e.parent == to) {
            return Ok(vec![action(from, true)]);
        }
        if self.edges.get(to).is_some_and(|e| e.parent == from) {
            return Ok(vec![action(to, false)]);
        }
        ensure!(
            self.known(to) && self.known(from),
            "outside current Rust history"
        );
        let mut path = Vec::new();
        let mut ancestors = HashMap::from([(from, 0)]);
        let mut node = from;
        while let Some(edge) = self.edges.get(node) {
            path.push(action(node, true));
            node = &edge.parent;
            ancestors.insert(node, path.len());
        }
        let mut down = Vec::new();
        node = to;
        while !ancestors.contains_key(node) {
            down.push(action(node, false));
            node = &self.edges[node].parent;
        }
        path.truncate(ancestors[node]);
        path.extend(down.into_iter().rev());
        Ok(path)
    }

    fn imported_route<'a>(&self, route: &'a Value, target: &str) -> Result<Vec<Action<'a>>> {
        let mut position = self.head.as_str();
        let mut seen = HashSet::from([position]);
        let mut actions = Vec::new();
        for step in route.as_array().context("invalid checkout route")? {
            let parent = step["parent"].as_str().context("missing parent")?;
            let node = step["node"].as_str().context("missing node")?;
            let reverse = step["reverse"].as_bool().context("missing direction")?;
            let (from, to) = if reverse {
                (node, parent)
            } else {
                (parent, node)
            };
            ensure!(
                !to.is_empty() && from == position && seen.insert(to),
                "disconnected or cyclic checkout"
            );
            if let Some(edge) = self.edges.get(node) {
                ensure!(edge.parent == parent, "conflicting parent");
                if let Change::Native(native) = &edge.change {
                    ensure!(
                        native::marker(&step["delta"])? == Some(&native.wire),
                        "conflicting native marker"
                    );
                } else if let Change::Legacy(records) | Change::Fields(records) = &edge.change {
                    ensure!(&step["delta"] == records, "conflicting legacy records");
                }
            } else {
                ensure!(!self.known(to), "conflicting checkout branch");
                ensure!(
                    step["delta"].as_array().is_some_and(|v| !v.is_empty()),
                    "empty imported edit"
                );
            }
            actions.push(Action {
                node,
                parent,
                reverse,
                delta: Some(&step["delta"]),
                fields: step["rust_fields_v1"] == true,
            });
            position = to;
        }
        ensure!(position == target, "incorrect checkout endpoint");
        Ok(actions)
    }

    fn legacy(doc: &Document, records: &Value, reverse: bool) -> Result<Document> {
        doc.with_records(records, reverse)
    }

    // Reconstruct the original row clocks and missing fields if a cold branch
    // jump crosses a legacy rebase. Adjacent undo uses the one-entry cache.
    fn rebuild(&self, target: &str, path: &Path) -> Result<Document> {
        let mut doc = match &self.anchor {
            Some(anchor) => anchor.pin_studio(),
            None => model::parse(&std::fs::read(path)?)?,
        };
        for action in self.route(&self.initial, target)? {
            match &self.edges[action.node].change {
                Change::Native(n) => {
                    n.step.apply(&mut doc, !action.reverse);
                }
                Change::Fields(d) => ensure!(
                    doc.apply_fields(d, action.reverse, false)?,
                    "incompatible field history"
                ),
                Change::Legacy(d) => doc = Self::legacy(&doc, d, action.reverse)?,
            }
        }
        Ok(doc)
    }

    /// Old readers can delete a row without updating a newer journal. An
    /// external rank plus the old word alone cannot distinguish two equal cues.
    /// This runs only on previously unknown steps, never on live editing.
    fn check_imported_words(doc: &Document, records: &Value, reverse: bool) -> Result<()> {
        let mut wanted = HashSet::new();
        for row in records.as_array().context("invalid history records")? {
            let Some(path) = row[0].as_array() else { continue };
            if path.len() == 3 && path[0] == "cues" && path[1].is_u64() && path[2] == "text"
                && let Some(text) = row[if reverse { 2 } else { 1 }][0].as_str()
            {
                wanted.insert(text);
            }
        }
        if !wanted.is_empty() {
            let mut seen = HashSet::new();
            for cue in doc.rows.values().filter(|r| r.kind == "cue") {
                if wanted.contains(cue.text.as_str()) {
                    ensure!(seen.insert(cue.text.as_str()), "ambiguous imported caption rank");
                }
            }
        }
        Ok(())
    }

    fn checkout(
        &mut self,
        current: &mut Document,
        target: &str,
        route: Option<&Value>,
        from_saved_anchor: bool,
        known_order: bool,
        path: &Path,
    ) -> Result<(Vec<Value>, Option<Value>)> {
        let actions = match route {
            Some(route) => self.imported_route(route, target)?,
            None => self.route(&self.head, target)?,
        };
        let mut patches = Vec::new();
        let mut update = None;
        if let [a] = actions.as_slice()
            && let Some(Edge {
                change: Change::Fields(records),
                ..
            }) = self.edges.get(a.node)
        {
            ensure!(
                current.apply_fields(records, a.reverse, false)?,
                "incompatible field history"
            );
            return Ok((
                vec![json!({"op":"studio_edit","reverse":a.reverse,"delta":records})],
                Some(json!({"ids":[],"geometry_unchanged":true})),
            ));
        }
        let direct = actions.iter().all(|a| {
            self.edges
                .get(a.node)
                .is_some_and(|edge| matches!(edge.change, Change::Native(_)))
        });
        if direct {
            // Validated Steps do not fail after their patch has been produced.
            // Roll back earlier steps if a later projection failed.
            for (index, a) in actions.iter().enumerate() {
                let Change::Native(n) = &self.edges[a.node].change else {
                    unreachable!()
                };
                // A client may still have this precise parent's immutable file
                // order. Only one direct reversal can acknowledge that lease.
                let reuse = (known_order && actions.len() == 1 && a.reverse && a.parent == target)
                    .then_some(target);
                match n.apply(current, a.reverse, None, reuse) {
                    Ok((patch, receipt)) => {
                        patches.push(patch);
                        if actions.len() == 1 {
                            update = Some(receipt);
                        }
                    }
                    Err(error) => {
                        for prev in actions[..index].iter().rev() {
                            let Change::Native(n) = &self.edges[prev.node].change else {
                                unreachable!()
                            };
                            n.step.apply(current, prev.reverse);
                        }
                        return Err(error);
                    }
                }
            }
            return Ok((patches, update));
        }
        if actions.len() == 1
            && self.edges.contains_key(actions[0].node)
            && self.previous.as_ref().is_some_and(|(id, _)| id == target)
        {
            let reverse = actions[0].reverse;
            let Change::Legacy(delta) = &self.edges[actions[0].node].change else {
                anyhow::bail!("invalid history cache");
            };
            let (id, doc) = self.previous.as_mut().unwrap();
            id.clone_from(&self.head);
            std::mem::swap(current, doc);
            return Ok((
                vec![json!({"op":"studio_edit","reverse":reverse,"delta":delta})],
                None,
            ));
        }
        // Unknown records are untrusted. Publish neither edges nor rows until
        // every precondition, checksum and schema check on this path succeeds.
        let mut staged = current.pin_studio();
        let mut additions = Vec::new();
        for a in &actions {
            let mut prepared = None;
            let edge = match self.edges.get(a.node) {
                Some(edge) => edge,
                None => {
                    let records = a.delta.context("missing imported edge")?;
                    if !from_saved_anchor {
                        Self::check_imported_words(&staged, records, a.reverse)?;
                    }
                    let change = if let Some(wire) = native::marker(records)? {
                        ensure!(!a.reverse, "native history requires its original anchor");
                        let (native, patch) = Native::restore(&staged, a.parent, a.node, wire)?;
                        prepared = Some(patch);
                        Change::Native(Box::new(native))
                    } else if a.fields {
                        Change::Fields(records.clone())
                    } else {
                        Change::Legacy(records.clone())
                    };
                    additions.push((
                        a.node.to_owned(),
                        Edge {
                            parent: a.parent.to_owned(),
                            change,
                        },
                    ));
                    &additions.last().unwrap().1
                }
            };
            match &edge.change {
                Change::Native(n) => patches.push(n.apply(&mut staged, a.reverse, prepared, None)?.0),
                Change::Fields(records) => {
                    ensure!(
                        staged.apply_fields(records, a.reverse, false)?,
                        "incompatible field history"
                    );
                    patches.push(json!({"op":"studio_edit","reverse":a.reverse,"delta":records}));
                }
                Change::Legacy(records) => {
                    let next = Self::legacy(&staged, records, a.reverse)?;
                    staged = if a.reverse
                        && self.edges.get(a.parent).is_some_and(|edge| {
                            matches!(edge.change, Change::Native(_) | Change::Fields(_))
                        }) {
                        let mut restored = self.rebuild(a.parent, path)?;
                        restored.restore_view(&next, &HashSet::new())?;
                        ensure!(
                            restored.same_content(&next)?,
                            "legacy rebase mismatch"
                        );
                        restored
                    } else {
                        next
                    };
                    patches.push(json!({"op":"studio_edit","reverse":a.reverse,"delta":records}));
                }
            }
        }
        for (node, edge) in additions {
            self.insert(node, edge);
        }
        // Steps from before this session may step over a note of the program. The way back then
        // leads to what they recorded, not to the document as it was opened.
        let before = std::mem::replace(current, staged);
        self.previous = route.is_none().then(|| (self.head.clone(), before));
        Ok((patches, None))
    }

    /// Keep the version before, one step back. Nobody waits for the memory of the one before that.
    fn step(&mut self, before: Document) {
        let older = self.previous.replace((self.head.clone(), before));
        crate::beside::run(move || drop(older));
    }

    pub fn restore(&mut self, q: &Value, current: &mut Document, path: &Path) -> Result<Value> {
        ensure!(
            self.revision == 0 && self.anchor.is_none() && self.edges.is_empty(),
            "history already bound"
        );
        let anchor = &q["anchor"];
        let head = anchor["head"]
            .as_str()
            .filter(|s| !s.is_empty())
            .context("missing anchor head")?;
        let mut restored = Self::new(head.to_owned());
        let mut staged = native::anchor(anchor)?;
        staged.inherit_save_time(current);
        let preferences = staged.preference_baseline(
            &q["path_edges"],
            anchor["defaults_tracked"] == true,
            current,
        )?;
        restored.anchor = Some(staged.pin_studio());
        restored.checkout(&mut staged, &self.head, Some(&q["path_edges"]), true, false, path)?;
        staged.restore_view(current, &preferences)?;
        let mut records = Vec::new();
        if !staged.same_content(current)? {
            model::differences(
                &content(&staged)?,
                &content(current)?,
                &mut Vec::new(),
                &mut records,
            );
        }
        restored.previous = None;
        restored.head.clone_from(&self.head);
        if records.is_empty() {
            *self = restored;
            *current = staged;
            return Ok(self.status());
        }
        if q["accepted"] == true {
            // A worker that takes over from a lost one. Only accepted steps are the project: what
            // the window shows beyond them was never confirmed, so it is reported and not adopted.
            let paths: Vec<_> = records.iter().take(20).map(|r| r[0].clone()).collect();
            *self = restored;
            *current = staged;
            let mut result = self.status();
            result["unpublished"] = json!({"count": records.len(), "paths": paths});
            return Ok(result);
        }
        // The file is what the user saved, so the file wins. Opening tidies it, and older
        // versions wrote some of it without a step: note the difference as one more step.
        let node = q["tidy"]
            .as_str()
            .filter(|s| !s.is_empty() && !restored.known(s))
            .context("the history does not lead to the saved content")?;
        let records = Value::Array(records);
        ensure!(
            crate::history::json_heap(&records) <= TIDY_LIMIT,
            "the history is too far from the saved content"
        );
        let next = current.with_records(&json!([]), false)?;
        restored.insert(
            node.to_owned(),
            Edge {
                parent: self.head.clone(),
                change: Change::Legacy(records.clone()),
            },
        );
        restored.previous = Some((self.head.clone(), staged));
        node.clone_into(&mut restored.head);
        *self = restored;
        *current = next;
        let mut result = self.status();
        result["tidied"] = records;
        Ok(result)
    }

    pub fn apply(
        &mut self,
        q: &Value,
        current: &mut Document,
        path: &Path,
    ) -> Result<(Value, Option<Value>)> {
        ensure!(q["parent"] == self.head, "stale Studio parent");
        if let Some(intent) = q.get("field_intent") {
            ensure!(q["op"] == "studio_edit" && q.get("delta").is_none()
                && q.get("targets").is_none() && q.get("decision").is_none()
                && q.get("discard_unpublished").is_none()
                && q["target"].as_str().is_some_and(|s| !s.is_empty() && !self.known(s))
                && q["publish_token"].as_str().is_some_and(|s| s.len()==32), "invalid field intent envelope");
            let delta = current.plan_fields(intent)?;
            if delta.is_empty() {
                let mut status = self.status();
                status["accepted_delta"] = json!([]);
                return Ok((status, Some(json!({"ids":[],"geometry_unchanged":true}))));
            }
            // Same admission, history format, lock checks and provisional rollback
            // as a local field edit. The GUI projects these exact accepted records.
            let mut request = json!({"op":"studio_edit","parent":self.head,"target":q["target"],
                "publish_token":q["publish_token"]});
            request["delta"] = Value::Array(delta);
            let (mut result,update)=self.apply(&request,current,path)?;
            result["accepted_delta"] = request["delta"].take();
            return Ok((result,update));
        }
        let target = q["target"]
            .as_str()
            .filter(|s| !s.is_empty())
            .context("missing target")?;
        let mut fields = false;
        let mut wire = None;
        let mut normalized = Vec::new();
        let rollback = q
            .get("discard_unpublished")
            .map(|value| {
                let (token, bytes, native, decision) =
                    self.provisional.as_ref().context("no unpublished edge")?;
                ensure!(
                    q["op"] == "studio_checkout"
                        && value == token
                        && q.get("route").is_none()
                        && self
                            .edges
                            .get(&self.head)
                            .is_some_and(|edge| edge.parent == target)
                        && self
                            .history_proof
                            .edges
                            .last()
                            .is_some_and(|edge| edge.0 == self.head),
                    "invalid unpublished edge"
                );
                Ok::<_, anyhow::Error>((*bytes, *native, decision.clone()))
            })
            .transpose()?;
        let provisional = q
            .get("publish_token")
            .map(|value| {
                ensure!(
                    matches!(
                        q["op"].as_str(),
                        Some("studio_native" | "studio_edit" | "apply_listen_decision")
                    ),
                    "invalid provisional operation"
                );
                let token = value
                    .as_str()
                    .filter(|s| s.len() == 32)
                    .context("invalid publish token")?;
                Ok::<_, anyhow::Error>((
                    token.to_owned(),
                    self.history_bytes,
                    self.history_proof.native,
                    q["decision"]["decision_id"].as_str().map(str::to_owned),
                ))
            })
            .transpose()?;
        let (mut patches, update) = if q["op"] == "studio_checkout" {
            let reuse = q.get("route").is_none() && rollback.is_none() && q["known_order"] == target;
            self.checkout(current, target, q.get("route"), false, reuse, path)?
        } else {
            ensure!(!self.known(target), "duplicate Studio node");
            if q["op"] == "studio_native" {
                let (native, patch) = Native::prepare(current, &self.head, target, &q["command"])?;
                let (patch, receipt) = native.apply(current, false, Some(patch), None)?;
                wire = Some(native.wire.clone());
                self.insert(
                    target.to_owned(),
                    Edge {
                        parent: self.head.clone(),
                        change: Change::Native(Box::new(native)),
                    },
                );
                (vec![patch], Some(receipt))
            } else {
                current.validate_targets(&q["targets"])?;
                let delta = &q["delta"];
                if q["op"] == "studio_edit"
                    && delta.as_array().is_some_and(|v| !v.is_empty())
                    && current.apply_fields(delta, false, true)?
                {
                    fields = true;
                    self.insert(
                        target.to_owned(),
                        Edge {
                            parent: self.head.clone(),
                            change: Change::Fields(delta.clone()),
                        },
                    );
                    (Vec::new(), Some(json!({"ids":[],"geometry_unchanged":true})))
                } else {
                    self.compat(q, current, target, &mut normalized)?;
                    (Vec::new(), None)
                }
            }
        };
        if let Some((bytes, native, decision)) = rollback {
            if let Some(id) = decision {
                self.decisions.remove(&id);
            }
            self.edges.remove(&self.head);
            Arc::make_mut(&mut self.history_proof.edges).pop();
            self.history_bytes = bytes;
            self.history_proof.native = native;
            self.previous = None;
        }
        self.provisional = provisional;
        self.head = target.to_owned();
        self.revision += 1;
        let mut result = self.status();
        if fields {
            result["rust_fields_v1"] = json!(true);
        }
        if !normalized.is_empty() {
            result["normalized_paint"] = Value::Array(normalized);
        }
        if let Some(wire) = wire {
            result["wire"] = Value::String(wire);
        }
        if patches.len() == 1 {
            result["patch"] = patches.pop().unwrap();
        } else if !patches.is_empty() {
            result["patches"] = Value::Array(patches);
        }
        Ok((result, update))
    }

    fn compat(
        &mut self,
        q: &Value,
        current: &mut Document,
        target: &str,
        normalized: &mut Vec<Value>,
    ) -> Result<()> {
        ensure!(
            q["delta"].as_array().is_some_and(|a| !a.is_empty()),
            "empty Studio edit"
        );
        // A listening decision is compared with everything around it.
        let mut touched = if q["op"] == "apply_listen_decision" {
            Touched::every()
        } else {
            Touched::by(&q["delta"])
        };
        let mut delta = q["delta"].clone();
        // QUndoCommand increments the local paint generation even when
        // returning to a historical node. Rebase this counter alone, and only
        // where a caption is met first: what follows in the same step goes on
        // from what the record before it left.
        let mut met = Met::default();
        for (index, entry) in delta.as_array_mut().unwrap().iter_mut().enumerate() {
            if entry[0][0] == "cues"
                && entry[0][2] == "appearance_generation"
                && entry[0].as_array().is_some_and(|p| p.len() == 3)
                && let Some(i) = entry[0][1].as_u64()
                && let Some(prev) = met
                    .first(i as usize)
                    .and_then(|i| current.appearance_generation(i))
                && entry[1][0].as_u64().is_some_and(|v| v > prev)
            {
                normalized.push(json!([index, prev]));
                entry[1][0] = json!(prev);
            }
            // The same for whole captions that are cut, joined or taken out.
            if entry[0] == json!(["cues"])
                && let Some(start) = entry[3].as_u64()
                && let Some(rows) = entry[1].as_array_mut()
            {
                let removed = rows.len();
                for (offset, row) in rows.iter_mut().enumerate() {
                    if let Some(prev) = met
                        .first(start as usize + offset)
                        .and_then(|i| current.appearance_generation(i))
                        && row["appearance_generation"].as_u64().is_some_and(|v| v != prev)
                    {
                        normalized.push(json!([index, prev, offset]));
                        row["appearance_generation"] = json!(prev);
                    }
                }
                let added = entry[2].as_array().map_or(0, Vec::len);
                met.spliced(start as usize, removed, added);
            }
        }
        // Most edits change a few captions: only those are written out and read again.
        if q["op"] == "studio_edit"
            && let Some(doc) = current.with_captions(&delta, false, false, Some(&|root, next| {
                validate_locks(root, next)?;
                for key in ["audio_track_gain_db", "audio_keyframes"] {
                    current.check_audio_control(key, &next["studio_state"][key])?;
                }
                Ok(())
            }))
        {
            self.insert(
                target.to_owned(),
                Edge {
                    parent: self.head.clone(),
                    change: Change::Legacy(delta),
                },
            );
            self.step(std::mem::replace(current, doc));
            return Ok(());
        }
        let root = current.light_snapshot(&mut touched)?;
        let mut next = root.clone();
        model::apply_studio_delta(&mut next, &delta, false, false)?;
        if q["op"] == "studio_edit" && retires_empty_link(&root, &delta) {
            let mut unlocked = root.clone();
            let rank = delta[0][0][1].as_u64().context("missing audio lane")? as usize;
            unlocked["audio_tracks"][rank]["locked"] = json!(false);
            validate_locks(&root, &unlocked)?;
            validate_locks(&unlocked, &next)?;
        } else {
            validate_locks(&root, &next)?;
        }
        for key in ["audio_track_gain_db", "audio_keyframes"] {
            current.check_audio_control(key, &next["studio_state"][key])?;
        }
        let decision = if q["op"] == "apply_listen_decision" {
            let d = &q["decision"];
            ensure!(
                d["rust_revision"] == self.revision && d["head"] == self.head,
                "stale listening decision"
            );
            let id = d["decision_id"]
                .as_str()
                .filter(|s| !s.is_empty())
                .context("missing decision")?;
            if self.decisions.contains(id) {
                anyhow::bail!("duplicate decision");
            }
            crate::listen::validate(&root, &next, d)?;
            Some(id.to_owned())
        } else {
            None
        };
        let doc = Document::from_light(next, current, &touched)?;
        if let Some(id) = decision {
            self.decisions.insert(id);
        }

        self.insert(
            target.to_owned(),
            Edge {
                parent: self.head.clone(),
                change: Change::Legacy(delta),
            },
        );
        self.step(std::mem::replace(current, doc));
        Ok(())
    }
}

#[cfg(test)]
mod retirement_checks {
    use super::*;

    #[test]
    fn only_a_complete_empty_link_unlock_may_retire_a_locked_lane() {
        let lane = json!({"id":"A1","name":"A1","linked_video_track_id":"V1","enabled":true,
                          "locked":true,"clips":[],"stream_ordinal":-1});
        let link = json!({"id":"av-v1-a1","audio_track_id":"A1","video_track_id":"V1","linked":true});
        let root = json!({"audio_tracks":[lane],"av_track_groups":[link],"studio_state":{}});
        let mut empty = lane.clone();
        empty["locked"] = json!(false);
        let delta = json!([[["audio_tracks",0,"locked"],[true],[false]],
                           [["audio_tracks"],[empty],[],0],[["av_track_groups"],[link],[],0]]);
        assert!(retires_empty_link(&root, &delta));
        for key in ["audio_keyframes", "audio_track_gain_db"] {
            let mut protected = root.clone();
            protected["studio_state"][key] = json!({"A1":1});
            assert!(!retires_empty_link(&protected, &delta));
        }
        let mut busy = root.clone();
        busy["audio_tracks"][0]["clips"] = json!([{"id":"present"}]);
        assert!(!retires_empty_link(&busy, &delta));
        let mut incomplete = delta.clone();
        incomplete[0] = json!([["audio_tracks",0,"muted"],[true],[false]]);
        assert!(!retires_empty_link(&root, &incomplete));
        assert!(!retires_empty_link(&root, &json!([delta[1],delta[2]])));
    }
}
