//! Only live rows + changed Arc endpoints are retained. A cursor move costs one index.
use crate::{Delta, Document, Row, Track};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, HashMap, HashSet},
    sync::Arc,
};

// Lower bound for referenced JSON payloads, counted once by Arc identity.
// The global byte meter separately counts real heap allocations.
pub(crate) fn json_heap(v: &Value) -> usize {
    size_of::<Value>()
        + match v {
            Value::String(s) => s.capacity(),
            Value::Array(items) => items.iter().map(json_heap).sum(),
            Value::Object(m) => m
                .iter()
                .map(|(k, x)| k.capacity() + size_of::<String>() + json_heap(x))
                .sum(),
            _ => 0,
        }
}

pub(crate) struct Step {
    pub(crate) delta: Delta,
    pub(crate) aligned_ripple: bool,
    // Studio's validated playhead scope, reconstructed from the command
    // when a Studio branch is replayed. Standalone history moves all lanes.
    pub(crate) fixed_audio: Vec<String>,
    pub(crate) offsets: Vec<(i64, Arc<Vec<String>>)>,
    /// What a Studio cut takes along besides rows; a standalone step has none.
    pub(crate) along: Vec<crate::model::along::Along>,
    parent: usize,
    created: usize,
    children: Vec<usize>,
}
#[derive(Default)]
pub struct History {
    nodes: Vec<Step>,
    cursor: usize,
    log: Vec<usize>,
    roots: Vec<usize>,
}
impl History {
    pub fn revision(&self) -> usize {
        self.log.len()
    }
    fn branches(&self) -> &[usize] {
        if self.cursor == 0 {
            &self.roots
        } else {
            &self.nodes[self.cursor - 1].children
        }
    }
    pub fn stats(&self) -> Value {
        let mut bytes =
            self.log.capacity() * size_of::<usize>() + self.nodes.capacity() * size_of::<Step>();
        bytes += self.roots.capacity() * size_of::<usize>();
        let mut seen = HashSet::new();
        let mut payloads = HashSet::new();
        let mut json_bytes = 0;
        for n in &self.nodes {
            bytes += n.delta.rows.capacity() * size_of::<crate::RowEdit>()
                + n.delta.tracks.capacity() * size_of::<(String, Arc<Track>, Arc<Track>)>()
                + n.offsets.capacity() * size_of::<(i64, Arc<Vec<String>>)>()
                + n.children.capacity() * size_of::<usize>();
            for (k, a, b) in &n.delta.tracks {
                bytes += k.capacity();
                for t in [a, b] {
                    if seen.insert(Arc::as_ptr(t) as usize) {
                        bytes += size_of::<Track>() + t.id.capacity() + t.kind.capacity();
                        if payloads.insert(Arc::as_ptr(&t.extra) as usize) {
                            json_bytes += json_heap(&t.extra);
                        }
                    }
                }
            }
            for (k, a, b) in &n.delta.rows {
                bytes += k.capacity();
                for row in [a, b].into_iter().flatten() {
                    if seen.insert(Arc::as_ptr(row) as usize) {
                        bytes += size_of::<Row>()
                            + row.text.capacity()
                            + row.track.capacity()
                            + row.asset.capacity()
                            + row.link.capacity()
                            + row.id.capacity()
                            + row.kind.capacity();
                        if payloads.insert(Arc::as_ptr(&row.extra) as usize) {
                            json_bytes += json_heap(&row.extra);
                        }
                        if let Some(cuts) = &row.caption_cuts
                            && seen.insert(Arc::as_ptr(cuts) as usize)
                        {
                            bytes += cuts.capacity() * size_of::<(i64, i64)>();
                        }
                        if let Some(own) = &row.caption_words
                            && payloads.insert(Arc::as_ptr(own) as usize)
                        {
                            json_bytes += own.heap();
                        }
                    }
                }
            }
            for (_, keys) in &n.offsets {
                if seen.insert(Arc::as_ptr(keys) as usize) {
                    bytes += keys
                        .iter()
                        .map(|x| x.capacity() + size_of::<String>())
                        .sum::<usize>();
                }
            }
        }
        json!({"revision":self.log.len(),"nodes":self.nodes.len(),"cursor":self.cursor,"branches":self.branches(),"history_estimate_bytes":bytes+json_bytes,"shared_payload_estimate_bytes":json_bytes})
    }
    pub fn commit(&mut self, doc: &mut Document, delta: Delta) -> Result<Value> {
        let prev = self.cursor.checked_sub(1).map(|i| &self.nodes[i]);
        let mut step = Step::prepare(doc, delta, prev)?;
        step.parent = self.cursor;
        step.created = self.log.len();
        let n = self.nodes.len() + 1;
        if self.cursor == 0 {
            self.roots.push(n)
        } else {
            self.nodes[self.cursor - 1].children.push(n)
        }
        self.nodes.push(step);
        Ok(self.transition(doc, n, true))
    }
    fn transition(&mut self, doc: &mut Document, n: usize, forward: bool) -> Value {
        let step = &self.nodes[n - 1];
        let mut result = step.apply(doc, forward);
        self.cursor = if forward { n } else { step.parent };
        self.log.push(self.cursor);
        self.status(&mut result);
        result
    }
}
impl Step {
    // Studio and the standalone editor share validation, compression and replay.
    // A Studio Step is indexed by the Studio graph, never a second History.
    pub(crate) fn prepare(doc: &Document, mut delta: Delta, prev: Option<&Self>) -> Result<Self> {
        ensure!(
            !delta.rows.is_empty() || !delta.tracks.is_empty() || delta.suffix.is_some(),
            "no changes"
        );
        if let Some((a, b)) = delta.suffix {
            ensure!(
                a >= 0
                    && b > a
                    && delta.tracks.is_empty()
                    && delta
                        .rows
                        .iter()
                        .all(|(_, r, _)| r.as_ref().is_none_or(|r| r.start < b)),
                "invalid ripple suffix"
            );
        }
        let mut seen = HashSet::new();
        let mut groups: BTreeMap<i64, Vec<String>> = BTreeMap::new();
        for (key, a, b) in &delta.rows {
            ensure!(
                seen.insert(key) && doc.rows.get(key) == a.as_ref() && a != b,
                "conflicting row {key}"
            );
            if let Some(r) = b {
                ensure!(
                    key == &format!("{}:{}", r.kind, r.id)
                        && r.stands()
                        && r.source >= 0
                        && doc.tracks.contains_key(&format!("{}:{}", r.kind, r.track)),
                    "invalid row {key}"
                );
            }
        }
        let mut lanes = HashSet::new();
        for (key, a, b) in &delta.tracks {
            ensure!(
                lanes.insert(key)
                    && doc.tracks.get(key) == Some(a)
                    && a.id == b.id
                    && a.kind == b.kind
                    && a != b,
                "conflicting lane {key}"
            );
        }
        // A shift never owns a second copy of text, effect payloads, or links.
        delta.rows.retain(|(key, a, b)| {
            if let (Some(a), Some(b)) = (a, b) {
                let by = b.start - a.start;
                if by != 0
                    && b.end - a.end == by
                    && a.track == b.track
                    && a.kind == b.kind
                    && a.source == b.source
                    && a.id == b.id
                    && a.rate == b.rate
                    && a.gain == b.gain
                    && a.asset == b.asset
                    && a.link == b.link
                    && a.text == b.text
                    && a.caption_trim_ms == b.caption_trim_ms
                    && a.caption_cuts == b.caption_cuts
                    && a.caption_words == b.caption_words
                    && a.extra == b.extra
                {
                    groups.entry(by).or_default().push(key.clone());
                    return false;
                }
            }
            true
        });
        if delta.rows.capacity() > delta.rows.len().saturating_mul(2) {
            delta.rows.shrink_to_fit();
        }
        let offsets = groups
            .into_iter()
            .map(|(by, mut keys)| {
                keys.sort_unstable();
                let ids = prev
                    .and_then(|n| n.offsets.iter().find(|(_, v)| **v == keys))
                    .map(|(_, v)| v.clone())
                    .unwrap_or_else(|| Arc::new(keys));
                (by, ids)
            })
            .collect();
        Ok(Self {
            delta,
            aligned_ripple: false,
            fixed_audio: Vec::new(),
            offsets,
            along: Vec::new(),
            parent: 0,
            created: 0,
            children: vec![],
        })
    }
    pub(crate) fn apply(&self, doc: &mut Document, forward: bool) -> Value {
        let step = self;
        doc.native_edited = true;
        for part in &step.along {
            doc.put_along(part, forward);
        }
        if step.delta.suffix.is_some()
            || !step.offsets.is_empty()
            || step.delta.rows.iter().any(|(k, old, new)| {
                k.starts_with("cue:")
                    && old.as_ref().map(|r| (r.start, r.end))
                        != new.as_ref().map(|r| (r.start, r.end))
            })
        {
            doc.invalidate_cue_ranks();
        }
        if !step.aligned_ripple
            && (step.delta.suffix.is_some()
                || !step.offsets.is_empty()
                || step
                    .delta
                    .rows
                    .iter()
                    .any(|(k, _, _)| !k.starts_with("cue:")))
        {
            doc.invalidate_media_alignment();
        }
        let mut ids = vec![];
        let mut counts = HashMap::new();
        let mut lanes = HashSet::new();
        let mut lo = i64::MAX;
        let mut hi = 0;
        let mut shifted = 0;
        if let Some((a, b)) = step.delta.suffix {
            let mut shifted_lanes = HashSet::new();
            let excluded = (!forward && step.delta.rows.len() > 8).then(|| {
                step.delta
                    .rows
                    .iter()
                    .map(|(k, _, _)| k.as_str())
                    .collect::<HashSet<_>>()
            });
            // No row spanning a cut participates twice. In particular an
            // inserted right half starts at a, but is removed on undo.
            for (key, row) in doc.rows.iter_mut() {
                if row.kind == "audio" && step.fixed_audio.contains(&row.track) {
                    continue;
                }
                if row.start < if forward { b } else { a } {
                    continue;
                }
                if !forward
                    && excluded.as_ref().map_or_else(
                        || step.delta.rows.iter().any(|(k, _, _)| **k == **key),
                        |set| set.contains(&**key),
                    )
                {
                    continue;
                }
                let row = Arc::make_mut(row);
                let by = if forward { a - b } else { b - a };
                shifted_lanes.insert((row.kind.as_str(), row.track.as_str()));
                lo = lo.min(row.start + by.min(0));
                hi = hi.max(row.end + by.max(0));
                row.start += by;
                row.end += by;
                shifted += 1;
            }
            lanes.extend(
                shifted_lanes
                    .into_iter()
                    .map(|(kind, track)| format!("{kind}:{track}")),
            );
        }
        let mut mark = |r: &Row| {
            lo = lo.min(r.start);
            hi = hi.max(r.end);
            lanes.insert(format!("{}:{}", r.kind, r.track));
        };
        for (by, keys) in &step.offsets {
            let amount = if forward { *by } else { -*by };
            if keys.len() <= 128 {
                ids.extend(keys.iter());
            }
            for k in keys.iter() {
                let row = Arc::make_mut(doc.rows.get_mut(k).expect("validated history edge"));
                mark(row);
                row.start += amount;
                row.end += amount;
                mark(row);
            }
        }
        for (k, a, b) in &step.delta.rows {
            ids.push(k);
            if a.is_none() || b.is_none() {
                let kind = &a.as_ref().or(b.as_ref()).unwrap().kind;
                *counts.entry(kind.clone()).or_insert(0i64) +=
                    if forward == b.is_some() { 1 } else { -1 };
            }
            for r in [a, b].into_iter().flatten() {
                mark(r);
            }
            let next = if forward { b } else { a };
            doc.replacing_row(k, next.as_deref());
            if let Some(r) = next {
                doc.rows.insert(k.clone(), r.clone());
            } else {
                doc.rows.remove(k);
            }
        }
        for (k, a, b) in &step.delta.tracks {
            lanes.insert(k.clone());
            doc.tracks
                .insert(k.clone(), if forward { b } else { a }.clone());
        }
        let mut result = json!({"ids":ids,"count_delta":counts,"track_change":!step.delta.tracks.is_empty(),"tracks":lanes,"range":[lo.min(hi),hi],"suffix":step.delta.suffix,"shifted":shifted+step.offsets.iter().map(|(_,k)|k.len()).sum::<usize>()});
        if let Some((a, b)) = step.delta.suffix
            && step.offsets.is_empty()
        {
            result["translate"] = if forward {
                json!([b, a - b])
            } else {
                json!([a, b - a])
            };
        }
        result
    }
}
impl History {
    pub fn status(&self, r: &mut Value) {
        r["can_undo"] = json!(self.cursor != 0);
        r["can_redo"] = json!(!self.branches().is_empty());
        r["branches"] = json!(self.branches());
    }
    pub fn undo(&mut self, doc: &mut Document) -> Result<Value> {
        ensure!(self.cursor != 0, "at migration boundary");
        Ok(self.transition(doc, self.cursor, false))
    }
    pub fn redo(&mut self, doc: &mut Document, branch: Option<usize>) -> Result<Value> {
        let n = branch
            .or_else(|| self.branches().last().copied())
            .context("nothing to redo")?;
        ensure!(self.branches().contains(&n), "invalid branch");
        Ok(self.transition(doc, n, true))
    }
    pub fn events(&self, from: usize) -> Vec<Value> {
        self.log.iter().enumerate().skip(from).map(|(i,&id)|{
      if id>0 && self.nodes[id-1].created==i{
        let s=&self.nodes[id-1];
        let rows:Vec<_>=s.delta.rows.iter().map(|(k,a,b)| {
            let mut out=serde_json::to_value(b).expect("serializable row");
            if let (Some(old),Some(new))=(a,b) && Arc::ptr_eq(&old.extra,&new.extra) {
                out["extra"]=Value::Null;
            }
            (k,out)
        }).collect();
        let tracks:Vec<_>=s.delta.tracks.iter().map(|(k,_,b)|(k,b)).collect();
        json!({"v":if s.delta.suffix.is_some(){3}else{2},"node":id,"parent":s.parent,"rows":rows,"tracks":tracks,"shift":s.offsets,"suffix":s.delta.suffix})
      }else{json!({"v":1,"cursor":id})}
    }).collect()
    }
    pub fn replay(doc: &mut Document, events: Vec<Value>) -> Result<Self> {
        let mut h = Self::default();
        for mut e in events {
            ensure!(
                e["v"] == 1 || e["v"] == 2 || e["v"] == 3,
                "unknown edit version"
            );
            if let Some(c) = e["cursor"].as_u64() {
                let c = usize::try_from(c)?;
                if h.cursor > 0 && h.nodes[h.cursor - 1].parent == c {
                    h.undo(doc)?;
                } else {
                    h.redo(doc, Some(c))?;
                }
                continue;
            }
            ensure!(
                e["parent"] == h.cursor && e["node"] == h.nodes.len() + 1,
                "broken branch"
            );
            let rows: Vec<(String, Option<Arc<Row>>)> = serde_json::from_value(e["rows"].take())?;
            let tracks: Vec<(String, Arc<Track>)> = serde_json::from_value(e["tracks"].take())?;
            let offsets: Vec<(i64, Vec<String>)> = serde_json::from_value(e["shift"].take())?;
            let mut d = Delta::default();
            if e["v"] == 3 {
                ensure!(offsets.is_empty(), "overlapping offsets");
                d.suffix = Some(serde_json::from_value(e["suffix"].take())?);
            }
            for (k, mut b) in rows {
                if let Some(r) = &mut b {
                    if let Some(old) = doc.rows.get(&k)
                        && ((e["v"] != 1 && r.extra.is_null()) || r.extra == old.extra)
                    {
                        Arc::make_mut(r).extra = old.extra.clone();
                    }
                    ensure!(r.extra.is_object(), "missing row payload");
                    // Upgrade old private parent IDs while the referenced
                    // parent is still alive, before any later deletion.
                    if r.kind == "video"
                        && r.track == "V1"
                        && r.extra["_rust_split_parent"].is_string()
                    {
                        let path = crate::ancestry::resolve(
                            &doc.rows,
                            doc.imported_lineage(),
                            &r.id,
                            &r.extra["_rust_split_parent"],
                        )?;
                        Arc::make_mut(&mut Arc::make_mut(r).extra)["_rust_split_parent"] = path;
                    }
                }
                d.rows.push((k.clone(), doc.rows.get(&k).cloned(), b));
            }
            for (k, b) in tracks {
                d.tracks.push((
                    k.clone(),
                    doc.tracks.get(&k).context("absent track")?.clone(),
                    b,
                ));
            }
            for (by, keys) in offsets {
                for k in keys {
                    let a = doc.rows.get(&k).context("absent shift target")?;
                    let mut b = (**a).clone();
                    b.start = b.start.checked_add(by).context("invalid shift")?;
                    b.end = b.end.checked_add(by).context("invalid shift")?;
                    d.rows.push((k, Some(a.clone()), Some(Arc::new(b))));
                }
            }
            h.commit(doc, d)?;
        }
        Ok(h)
    }
}

#[test]
fn ripple_tracks_survive_many_lanes_and_reverse() -> Result<()> {
    for count in [1, 4, 5, 12] {
        let tracks: Vec<_> = (0..count)
            .map(|i| {
                let clips: Vec<_> = (1..=3)
                    .map(|n| {
                        json!({"id":format!("c{i}_{n}"),"asset_id":"m",
                            "timeline_in_ms":n * 100,"source_out_ms":50})
                    })
                    .collect();
                json!({"id":format!("A{i}"),"clips":clips})
            })
            .collect();
        let data = json!({"schema_version":1,"media":{},"audio_tracks":tracks});
        let mut doc = crate::model::parse(&serde_json::to_vec(&data)?)?;
        let delta = Delta {
            suffix: Some((0, 50)),
            ..Default::default()
        };
        let step = Step::prepare(&doc, delta, None)?;
        let expected: HashSet<_> = (0..count).map(|i| format!("audio:A{i}")).collect();
        for forward in [true, false, true, false] {
            let report = step.apply(&mut doc, forward);
            assert_eq!(report["shifted"], count * 3);
            assert_eq!(report["tracks"].as_array().unwrap().len(), expected.len());
            assert_eq!(
                serde_json::from_value::<HashSet<String>>(report["tracks"].clone())?,
                expected
            );
            for i in 0..count {
                for n in 1..=3 {
                    let row = &doc.rows[&format!("audio:c{i}_{n}")];
                    let start = n * 100 - if forward { 50 } else { 0 };
                    assert_eq!((row.start, row.end), (start, start + 50));
                }
            }
        }
    }
    Ok(())
}
