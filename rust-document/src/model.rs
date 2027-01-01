//! Studio schema 1. Only cold fields are kept as JSON. Rows and tracks form
//! the mutable head; the imported Arc references are the immutable merge base.
use crate::fields;
use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json, value::RawValue};
use std::collections::{HashMap, HashSet};
use std::sync::{Arc, OnceLock};

const JOURNAL: &str = "editor_branch_journal_v1";
#[path = "legacy_history.rs"]
mod legacy_history;
#[path = "studio_fields.rs"]
mod studio_fields;
#[path = "studio_commands.rs"]
mod studio_commands;
pub(crate) use legacy_history::apply_studio_delta;
const PARENT: &str = "_rust_split_parent";

#[path = "caption_edit.rs"]
mod caption_edit;
#[path = "shared.rs"]
mod shared;
#[path = "along.rs"]
pub(crate) mod along;
#[path = "shelves.rs"]
mod shelves;
use shared::Shared;
pub(crate) use shelves::Shelves;
use shelves::{QuickMap, QuickSet};
pub(crate) use shared::{Touched, content};
#[cfg(test)]
pub(crate) use caption_edit::{long_way, receipts_written, rows_read, short_edits};
#[cfg(test)]
pub(crate) use shared::exactly;

#[path = "studio_bytes.rs"]
mod bytes;
pub(crate) use bytes::{CueCache, pack};
type Object = Map<String, Value>;
pub(crate) type Rows = Shelves<Arc<Row>>;
type Missing = Shelves<Vec<&'static str>>;
type Tracks = HashMap<String, Arc<Track>>;

/// An exact identity for the three immutable media fields of a storage ticket.
/// Weak references prevent allocator address reuse without retaining old payloads.
pub(crate) struct MediaKey {
    sequence: Option<std::sync::Weak<shared::Sequence>>,
    media: Value,
    base_tracks: std::sync::Weak<Tracks>,
    order: std::sync::Weak<Vec<Arc<str>>>,
    track_order: std::sync::Weak<Vec<String>>,
    missing: std::sync::Weak<Missing>,
    sources: std::sync::Weak<HashMap<String, String>>,
    imported_lock: bool,
    /// Each clip and sound, and what it was in the file.
    rows: Vec<(Arc<str>, std::sync::Weak<Row>, Option<std::sync::Weak<Row>>)>,
    tracks: Vec<(String, std::sync::Weak<Track>)>,
}

impl MediaKey {
    pub(crate) fn new(doc: &Document) -> Self {
        Self {
            sequence: doc.shared.sequence().map(Arc::downgrade),
            media: doc.root["media"].clone(),
            base_tracks: Arc::downgrade(&doc.base_tracks),
            order: Arc::downgrade(&doc.media_order),
            track_order: Arc::downgrade(&doc.track_order),
            missing: Arc::downgrade(&doc.missing),
            sources: Arc::downgrade(&doc.sources),
            imported_lock: doc.imported_v1_lock,
            rows: doc
                .rows
                .iter()
                .filter(|(_, v)| v.kind != "cue")
                .map(|(k, v)| (k.clone(), Arc::downgrade(v), doc.base_rows.get(k).map(Arc::downgrade)))
                .collect(),
            tracks: doc
                .tracks
                .iter()
                .map(|(k, v)| (k.clone(), Arc::downgrade(v)))
                .collect(),
        }
    }
    pub(crate) fn matches(&self, doc: &Document) -> bool {
        let same = |held: &Option<std::sync::Weak<_>>, now: Option<&Arc<_>>| match (held, now) {
            (Some(held), Some(now)) => held.as_ptr() == Arc::as_ptr(now),
            (None, None) => true,
            _ => false,
        };
        self.media == doc.root["media"]
            && match (&self.sequence, doc.shared.sequence()) {
                (Some(held), Some(now)) => held.as_ptr() == Arc::as_ptr(now),
                (None, None) => true,
                _ => false,
            }
            && self.base_tracks.as_ptr() == Arc::as_ptr(&doc.base_tracks)
            && self.order.as_ptr() == Arc::as_ptr(&doc.media_order)
            && self.track_order.as_ptr() == Arc::as_ptr(&doc.track_order)
            && self.missing.as_ptr() == Arc::as_ptr(&doc.missing)
            && self.sources.as_ptr() == Arc::as_ptr(&doc.sources)
            && self.imported_lock == doc.imported_v1_lock
            && self.tracks.len() == doc.tracks.len()
            && self.tracks.iter().all(|(k, t)| {
                doc.tracks
                    .get(k)
                    .is_some_and(|v| Arc::as_ptr(v) == t.as_ptr())
            })
            && self.rows.len() == doc.rows.values().filter(|r| r.kind != "cue").count()
            && self.rows.iter().all(|(k, r, base)| {
                doc.rows
                    .get(k)
                    .is_some_and(|v| Arc::as_ptr(v) == r.as_ptr())
                    && same(base, doc.base_rows.get(k))
            })
    }
}
type Change = (String, Option<Arc<Row>>, Option<Arc<Row>>);

/// A weak key cannot keep a previous document alive. Arc::make_mut detaches
/// even when this is the last weak reference to the current allocation.
#[derive(Default)]
pub(crate) struct ProofCache {
    source: std::sync::Weak<Value>,
    proof: Value,
    shared: HashMap<(&'static str, String), (std::sync::Weak<Value>, Value)>,
}

pub(crate) fn field_digest<T: Serialize>(value: &T) -> Result<Value> {
    use sha2::{Digest, Sha256};
    use std::io::{BufWriter, Write};
    // Compact UTF-8 JSON in sorted key order, like the orjson sender. Stream
    // directly to the digest: ASR archives can be larger than the live rows.
    let mut hash = Sha256::new();
    {
        let mut writer = BufWriter::new(&mut hash);
        serde_json::to_writer(&mut writer, value)?;
        writer.flush()?;
    }
    Ok(Value::String(format!("{:x}", hash.finalize())))
}

// These are precisely the state maps project_into can change.
const PROJECTED_STATE: [&str; 6] = [
    "manual_caption_text",
    "cue_statuses",
    "caption_timeline",
    "subtitle_track_visibility",
    "locked_speakers",
    "subtitle_track_locks",
];

impl ProofCache {
    fn static_fields(&mut self, doc: &Document) -> Result<Value> {
        let mut proof = self.live_fields(&doc.root)?;
        let mut kept = HashMap::new();
        for (group, name, value) in doc.shared.parts() {
            let place = if group.is_empty() {
                &mut proof
            } else if fields::GROUPS.contains(&group) {
                &mut proof[group]
            } else {
                continue;
            };
            let id = (group, name.to_owned());
            let source = Arc::downgrade(value);
            let digest = match self.shared.remove(&id) {
                Some((held, digest)) if held.ptr_eq(&source) => digest,
                _ => field_digest(value)?,
            };
            place[name] = digest.clone();
            kept.insert(id, (source, digest));
        }
        self.shared = kept;
        Ok(proof)
    }

    fn live_fields(&mut self, root: &Arc<Value>) -> Result<Value> {
        let key = Arc::downgrade(root);
        if self.source.ptr_eq(&key) {
            return Ok(self.proof.clone());
        }
        let mut proof = json!({"studio_state":{}, "generation_metadata":{}});
        for group in ["generation_metadata", "studio_state"] {
            if let Some(fields) = root.get(group) {
                for (name, value) in fields.as_object().context("invalid Studio fields")? {
                    if group != "studio_state"
                        || (name != JOURNAL && !PROJECTED_STATE.contains(&name.as_str()))
                    {
                        proof[group][name] = field_digest(value)?;
                    }
                }
            }
        }
        self.source = key;
        self.proof = proof.clone();
        Ok(proof)
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Row {
    pub id: String,
    pub kind: String,
    pub track: String,
    pub start: i64,
    pub end: i64,
    pub source: i64,
    pub text: String,
    // Explicitly retyping the import text is still a manual decision. The
    // journal restores this bit independently of the original ASR evidence.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub(crate) manual_text: bool,
    pub asset: String,
    pub link: String,
    pub gain: f64,
    pub rate: f64,
    // A trim changes the display envelope. Only a rigid translation moves
    // the evidence clock. Keep this distinction through save and replay.
    #[serde(default, skip_serializing_if = "zero")]
    pub caption_trim_ms: i64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) caption_cuts: Option<Arc<Vec<(i64, i64)>>>,
    // What a cut left of a caption with measured words: its own words, on its own clock.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) caption_words: Option<Arc<crate::words::Measured>>,
    pub extra: Arc<Value>,
}

fn zero(n: &i64) -> bool {
    *n == 0
}

impl Row {
    /// A length above zero; or a piece of a file whose length nobody could read yet (moved away,
    /// damaged). Such a piece takes no time on the film and gets its length when the file is read.
    pub(crate) fn stands(&self) -> bool {
        let unread = || {
            let out = self.extra["source_out_ms"].as_i64().unwrap_or(self.source);
            self.kind != "cue" && self.end == self.start && out <= self.source
        };
        self.start >= 0 && (self.end > self.start || unread())
    }

    pub(crate) fn adjust_caption_trim(&mut self, start: i64, end: i64) -> Result<()> {
        if end - start != self.end - self.start {
            self.caption_trim_ms = self
                .caption_trim_ms
                .checked_add(start - self.start)
                .context("caption trim overflow")?;
        }
        Ok(())
    }

    pub(crate) fn adjust_caption_ripple(&mut self, parent: &Row, a: i64, b: i64) -> Result<()> {
        // Cuts are relative to the original cue's translated origin so later
        // rigid moves can still share the history offset representation.
        let origin = parent
            .start
            .checked_sub(parent.caption_trim_ms)
            .context("caption clock overflow")?;
        let rel = |t: i64| t.checked_sub(origin).context("caption cut overflow");
        Arc::make_mut(self.caption_cuts.get_or_insert_with(Default::default))
            .push((rel(a)?, rel(b)?));
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Track {
    pub id: String,
    pub kind: String,
    pub locked: bool,
    pub enabled: bool,
    pub extra: Arc<Value>,
}

/// Only row-owned values contribute. Explicit (even empty) imported maps
/// are checked separately because undo must distinguish absent and empty.
#[derive(Clone, Copy, Default, Debug, PartialEq)]
struct CaptionCounts {
    wording: usize,
    receipt: usize,
}

#[derive(Default, Clone)]
pub struct Document {
    pub rows: Rows,
    pub tracks: Tracks,
    // Shared immutable import references, also used for the v1 journal bridge.
    base_rows: Arc<Rows>,
    base_tracks: Arc<Tracks>,
    /// The captions in the order of the file, and the clips and sounds, track by track.
    cue_order: Arc<Vec<Arc<str>>>,
    media_order: Arc<Vec<Arc<str>>>,
    // Imported in an order that is not simply by time.
    cues_beside_time: bool,
    cue_keys: OnceLock<Arc<Vec<Arc<str>>>>,
    caption_counts: OnceLock<CaptionCounts>,
    pub(crate) native_edited: bool,
    track_order: Arc<Vec<String>>,
    // Optional fields which the original writer omitted. Do not turn a
    // round-trip into a schema migration by filling every dataclass default.
    missing: Arc<Missing>,
    sources: Arc<HashMap<String, String>>,
    offline: Arc<HashSet<String>>,
    audio_owner: Arc<HashMap<String, String>>,
    // The legacy sequence and the track can each carry a V1 lock.
    // Preserve their original spelling until the user explicitly changes it.
    imported_v1_lock: bool,
    sequence_issue: Option<String>,
    aligned_media: OnceLock<bool>,
    // A sufficient (never necessary) bound for all simple imported clocks.
    safe_caption_origin: Option<i64>,
    /// The entries edits work on. See `shared` for the others.
    root: Arc<Value>,
    shared: Shared,
    journal: Option<Arc<RawValue>>,
}

// Separate the journal *during* deserialization. serde_json skips this value
// without creating any historical arrays, maps or per-node allocations.
struct Import<'a, const STATE: bool> {
    journal: Option<&'a RawValue>,
    rest: Object,
}

// serde(flatten) buffers *every* unknown value before converting it back
// to JSON. Decode each ordinary field once, retaining the journal verbatim.
impl<'de, const STATE: bool> Deserialize<'de> for Import<'de, STATE> {
    fn deserialize<D: serde::Deserializer<'de>>(decoder: D) -> Result<Self, D::Error> {
        struct Fields<const STATE: bool>;
        impl<'de, const STATE: bool> serde::de::Visitor<'de> for Fields<STATE> {
            type Value = Import<'de, STATE>;

            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a Studio object")
            }
            fn visit_map<A: serde::de::MapAccess<'de>>(
                self,
                mut map: A,
            ) -> Result<Self::Value, A::Error> {
                let mut rest = Object::new();
                let mut journal = None;
                let mut seen = false;
                let special = if STATE { JOURNAL } else { "studio_state" };
                while let Some(key) = map.next_key::<String>()? {
                    if key != special {
                        rest.insert(key, map.next_value()?);
                        continue;
                    }
                    if seen {
                        return Err(serde::de::Error::duplicate_field(special));
                    }
                    seen = true;
                    if STATE {
                        journal = map.next_value()?;
                    } else if let Some(state) = map.next_value::<Option<Import<'de, true>>>()? {
                        journal = state.journal;
                        rest.insert(key, Value::Object(state.rest));
                    }
                }
                Ok(Import { rest, journal })
            }
        }
        decoder.deserialize_map(Fields::<STATE>)
    }
}

fn array<'a>(v: &'a Value, name: &str) -> Result<&'a [Value]> {
    match v.get(name) {
        None => Ok(&[]),
        Some(Value::Array(a)) => Ok(a),
        _ => anyhow::bail!("{name} must be an array"),
    }
}
fn take_array(v: &mut Value, name: &str) -> Result<Vec<Value>> {
    match v.as_object_mut().context("invalid record")?.remove(name) {
        None => Ok(Vec::new()),
        Some(Value::Array(a)) => Ok(a),
        _ => anyhow::bail!("{name} must be an array"),
    }
}
fn required<'a>(v: &'a Value, name: &str) -> Result<&'a str> {
    v[name]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .with_context(|| format!("missing {name}"))
}
fn pop<T: serde::de::DeserializeOwned>(v: &mut Value, name: &str, default: Option<T>) -> Result<T> {
    match v.as_object_mut().context("invalid record")?.remove(name) {
        Some(x) => serde_json::from_value(x).with_context(|| format!("invalid {name}")),
        None => default.with_context(|| format!("missing {name}")),
    }
}
fn remember(doc: &mut Document, key: &str, obj: &Value, names: &[&'static str]) {
    let omitted: Vec<_> = names.iter().copied().filter(|k| obj.get(*k).is_none()).collect();
    if !omitted.is_empty() {
        let missing = Arc::make_mut(&mut doc.missing);
        match missing.get_mut(key) {
            Some(held) => held.extend(omitted),
            None => {
                missing.insert(key, omitted);
            }
        }
    }
}

pub fn parse(bytes: &[u8]) -> Result<Document> {
    let Import::<false> { journal, rest } =
        serde_json::from_slice(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes))?;
    from_fields(Value::Object(rest), journal.map(|j| Arc::from(j.to_owned())))
}

pub(crate) fn from_fields(root: Value, journal: Option<Arc<RawValue>>) -> Result<Document> {
    read_fields(root, journal, None)
}

/// `kept`: `root` holds only some captions, and perhaps no media. The rest is taken over as it stands.
fn read_fields(
    root: Value,
    journal: Option<Arc<RawValue>>,
    mut kept: Option<caption_edit::Kept>,
) -> Result<Document> {
    let mut doc = Document {
        root: Arc::new(root),
        journal,
        ..Default::default()
    };
    let p = Arc::make_mut(&mut doc.root);
    ensure!(
        p.get("_render_snapshot_only").is_none_or(|v| v == false),
        "render snapshot cannot be opened as an editable project"
    );
    ensure!(
        p["schema_version"].as_u64() == Some(1),
        "unsupported project schema_version"
    );
    ensure!(p["media"].is_object(), "missing project media");
    for a in array(p, "media_pool")? {
        let key = required(a, "asset_id")?.to_owned();
        if a["offline"] == true {
            Arc::make_mut(&mut doc.offline).insert(key.clone());
        }
        let source = a["canonical_source"]
            .as_str()
            .context("invalid asset source")?
            .to_owned();
        ensure!(
            Arc::make_mut(&mut doc.sources)
                .insert(key, source)
                .is_none(),
            "duplicate asset ID"
        );
    }
    let mut grouped_audio = HashSet::new();
    for g in array(p, "av_track_groups")? {
        let audio = required(g, "audio_track_id")?;
        ensure!(grouped_audio.insert(audio), "ambiguous audio group {audio}");
        if g.get("linked")
            .map_or(Some(true), Value::as_bool)
            .context("invalid A/V group link")?
        {
            let video = required(g, "video_track_id")?;
            ensure!(
                Arc::make_mut(&mut doc.audio_owner)
                    .insert(audio.into(), video.into())
                    .is_none(),
                "ambiguous audio owner"
            );
        }
    }
    let s = &p["studio_state"];
    let mut locked = HashSet::new();
    for field in ["locked_speakers", "subtitle_track_locks"] {
        for id in array(s, field)? {
            locked.insert(id.as_str().context("invalid speaker lock")?.to_string());
        }
    }
    let mut speakers = HashSet::new();
    let mut hidden = HashSet::new();
    for speaker in array(p, "speakers")? {
        let id = required(speaker, "id")?;
        if speaker["hidden"] == true {
            hidden.insert(id.to_owned());
        }
        ensure!(speakers.insert(id.to_owned()), "duplicate speaker ID");
    }
    for c in array(p, "cues")? {
        speakers.insert(
            c.get("speaker_id")
                .map_or(Some("S00"), Value::as_str)
                .context("invalid speaker")?
                .to_owned(),
        );
    }
    if let Some(kept) = &kept {
        kept.add_speakers(&mut speakers);
    }
    for id in speakers {
        let roles = &s["speaker_roles"];
        let secondary = roles["grouped"] == true
            && roles["manual"]
                .get(&id)
                .or_else(|| roles["auto"].get(&id))
                .is_some_and(|role| role == "secondary");
        let masked = s["subtitle_track_visibility"]
            .get(format!("speaker:{id}"))
            .is_some_and(|v| v == false)
            || (secondary && s["subtitle_track_visibility"]["@secondary"] == false);
        let enabled = s["subtitle_track_visibility"]
            .get(&id)
            .map_or(Some(true), Value::as_bool)
            .context("invalid visibility")?;
        let t = Track {
            locked: locked.contains(&id),
            enabled,
            id: id.clone(),
            kind: "cue".into(),
            extra: Arc::new(json!({"hidden":hidden.contains(&id),"masked":masked})),
        };
        doc.tracks.insert(format!("cue:{id}"), Arc::new(t));
    }
    let root_shape: Vec<_> = ["cues", "video_tracks", "audio_tracks"]
        .into_iter()
        .filter(|k| kept.is_none() && p.get(k).is_none())
        .collect();
    Arc::make_mut(&mut doc.missing).insert("", root_shape);
    let cues = take_array(p, "cues")?;
    doc.cue_order = Arc::new(
        cues.iter()
            .map(|c| format!("cue:{}", c["id"].as_str().unwrap_or("")).into())
            .collect(),
    );
    for c in cues {
        doc.insert_row(c, "cue", "")?;
    }
    match &kept {
        Some(kept) => kept.add_captions(&mut doc)?,
        None => {
            doc.cues_beside_time = doc
                .cue_order
                .windows(2)
                .any(|pair| caption_place(&doc.rows[&pair[0]]) > caption_place(&doc.rows[&pair[1]]));
        }
    }
    doc.cue_keys = OnceLock::from(doc.cue_order.clone());
    for (field, kind) in [("video_tracks", "video"), ("audio_tracks", "audio")] {
        for mut t in take_array(Arc::make_mut(&mut doc.root), field)? {
            let id = required(&t, "id")?.to_owned();
            let key = format!("{kind}:{id}");
            ensure!(!doc.tracks.contains_key(&key), "duplicate track {key}");
            remember(
                &mut doc,
                &format!("track:{key}"),
                &t,
                &["clips", "locked", "enabled"],
            );
            t.as_object_mut().unwrap().remove("id");
            for clip in take_array(&mut t, "clips")? {
                doc.insert_row(clip, kind, &id)?;
            }
            let mut locked = pop(&mut t, "locked", Some(false))?;
            if key == "video:V1" {
                doc.imported_v1_lock = locked;
                if let Some(flag) = doc.root["edit_sequence"].get("video_track_locked") {
                    locked |= flag.as_bool().context("invalid V1 sequence lock")?;
                }
            }
            let enabled = pop(&mut t, "enabled", Some(true))?;
            Arc::make_mut(&mut doc.track_order).push(key.clone());
            doc.tracks.insert(
                key,
                Arc::new(Track {
                    id,
                    kind: kind.into(),
                    enabled,
                    locked,
                    extra: Arc::new(t),
                }),
            );
        }
    }
    if let Some(kept) = &mut kept {
        kept.add_media(&mut doc)?;
    }
    doc.base_rows = Arc::new(doc.rows.clone());
    doc.base_tracks = Arc::new(doc.tracks.clone());
    doc.shared = Shared::split(Arc::make_mut(&mut doc.root));
    // Cache the one-time compatibility check, never rescan all segments on Q/W.
    if kept.as_ref().is_none_or(|kept| !kept.media) {
        doc.sequence_issue = doc.validate_sequence().err().map(|e| e.to_string());
    }
    if kept.is_none() {
        doc.safe_caption_origin = doc.caption_origin_limit();
    }
    // This read establishes a new base. Kept::add_captions only carries
    // untouched or only_moved rows. It re-reads every manual override and
    // every row with its own word clocks after projecting them into the
    // imported maps. Neither a split nor its undo needs a deferred recount.
    #[cfg(test)]
    assert!(doc.rows.iter().all(|(key, r)| doc.contribution(key, r) == CaptionCounts::default()));
    doc.caption_counts = OnceLock::from(CaptionCounts::default());
    Ok(doc)
}

impl Document {
    pub(crate) fn evidence_descriptor(&self) -> &Value {
        &self.root["recognition_evidence_files"]
    }
    pub(crate) fn active_layer(&self, r: &Row, at: i64) -> bool {
        if r.extra["enabled"] == false || r.end <= at || r.start > at {
            return false;
        }
        let lane = &self.tracks[&format!("{}:{}", r.kind, r.track)];
        if r.kind == "cue" {
            if lane.extra["masked"] == true {
                return false;
            }
            if is_translation(r) {
                let visibility = &self.root["studio_state"]["subtitle_track_visibility"];
                let target = self
                    .entry("generation_metadata", "translation_records")
                    .and_then(|bank| bank["target"].as_str())
                    .unwrap_or("zh-Hans");
                return visibility
                    .get(format!("translation:{target}"))
                    .or_else(|| visibility.get("translation"))
                    .is_none_or(|v| v != false);
            }
            return lane.enabled && lane.extra["hidden"] != true;
        }
        if !lane.enabled {
            return false;
        }
        if self.sources.is_empty()
            && r.kind == "video"
            && (r.track != "V1" || self.sequence_issue.is_some())
        {
            return false;
        }
        if self.offline.contains(&r.asset)
            || (!self.sources.is_empty() && !self.sources.contains_key(&r.asset))
        {
            return false;
        }
        if let Some(out) = r.extra["source_out_ms"].as_i64()
            && ((at - r.start) as f64) * r.rate >= (out - r.source) as f64
        {
            return false;
        }
        if r.kind == "video" {
            return true;
        }
        if lane.extra["muted"] == true {
            return false;
        }
        let mut solo = lane.extra["soloed"] == true;
        if !r.link.is_empty() && !self.detached(&r.track) {
            let Some(v) = self.rows.get(&format!("video:{}", r.link)) else {
                return false;
            };
            let t = &self.tracks[&format!("video:{}", v.track)];
            if !self.active_layer(v, at)
                || v.extra["audio_enabled"] == false
                || t.extra["muted"] == true
            {
                return false;
            }
            solo |= t.extra["soloed"] == true;
        }
        let selected = self.root["studio_state"]["audio_solo_track_ids"].as_array();
        if selected.is_some_and(|v| !v.is_empty()) {
            solo |= selected.unwrap().iter().any(|k| {
                k == &r.track || self.audio_owner(&r.track).is_some_and(|owner| k == owner)
            });
        }
        solo || (!self.tracks.values().any(|t| t.extra["soloed"] == true)
            && selected.is_none_or(Vec::is_empty))
    }
    /// `takes`: whether the command itself says what becomes of this field.
    pub(crate) fn can_translate_suffix(&self, takes: impl Fn(&str) -> bool) -> bool {
        let state = &self.root["studio_state"];
        let empty = |field: &str| match state.get(field) {
            None | Some(Value::Null) => true,
            Some(Value::Array(v)) => v.is_empty(),
            Some(Value::Object(v)) => v.is_empty(),
            _ => false,
        };
        self.tracks.values().all(|t| !t.locked)
            && state["caption_timeline"]
                .get("instances")
                .is_none_or(Value::is_object)
            && empty("locked_cue_ids")
            && !translation_locked(state)
            && (empty("audio_keyframes") || takes("audio_keyframes"))
            && empty("term_word_overrides")
            && (empty("clip_transitions") || takes("clip_transitions"))
            && self.check_sequence().is_ok()
            && *self.aligned_media.get_or_init(|| self.media_aligned())
    }

    pub(crate) fn invalidate_media_alignment(&mut self) {
        self.aligned_media.take();
    }

    fn media_aligned(&self) -> bool {
        self.rows.values().all(|r| {
            if r.kind == "cue" {
                return true;
            }
            if r.rate != 1.0
                || r.extra["source_out_ms"]
                    .as_i64()
                    .is_none_or(|end| end < r.source || end - r.source < r.end - r.start)
            {
                return false;
            }
            if r.kind != "audio" || r.link.is_empty() || self.detached(&r.track) {
                return true;
            }
            self.rows
                .get(&format!("video:{}", r.link))
                .is_some_and(|video| {
                    video.start == r.start
                        && video.end == r.end
                        && self.audio_owner(&r.track).is_none_or(|t| t == video.track)
                })
        })
    }
    pub(crate) fn imported_lineage(&self) -> &Value {
        &self.sequence()["segment_lineage"]
    }
    pub(crate) fn imported_id(&self, key: &str) -> bool {
        self.base_rows.contains_key(key)
    }

    fn validate_sequence(&self) -> Result<()> {
        // A pool-less, single-source v1 project can use media.path. In a
        // multi-asset project that fallback would silently select another file.
        let mut single = None;
        for clip in self
            .base_rows
            .values()
            .filter(|r| r.kind == "video" && r.track == "V1")
        {
            if self.sources.is_empty() {
                ensure!(
                    *single.get_or_insert(clip.asset.as_str()) == clip.asset.as_str(),
                    "multiple V1 assets without media pool"
                );
            } else {
                ensure!(
                    self.sources
                        .get(&clip.asset)
                        .is_some_and(|s| !s.trim().is_empty()),
                    "unresolved V1 asset {}",
                    clip.asset
                );
            }
        }
        let seq = self.sequence();
        if seq.is_null() {
            return Ok(());
        }
        ensure!(seq.is_object(), "invalid edit_sequence");
        ensure!(
            seq.get("version").is_none_or(|v| v == 1),
            "unsupported sequence version"
        );
        ensure!(
            seq.get("segment_lineage").is_none_or(Value::is_object),
            "invalid segment lineage"
        );
        let mut seen = HashSet::new();
        for segment in array(seq, "segments")? {
            let id = required(segment, "id")?;
            ensure!(seen.insert(id), "duplicate sequence segment {id}");
            let clip = self
                .base_rows
                .get(&format!("video:{id}"))
                .filter(|r| r.track == "V1")
                .with_context(|| format!("sequence segment {id} has no matching V1 clip"))?;
            if let Some(path) = segment.get("source_path") {
                let actual = path.as_str().context("invalid segment source")?;
                let expected = self
                    .sources
                    .get(&clip.asset)
                    .map(String::as_str)
                    .or_else(|| self.root["media"]["path"].as_str())
                    .context("missing sequence media path")?;
                ensure!(
                    actual == expected
                        || (cfg!(windows)
                            && actual
                                .replace('\\', "/")
                                .eq_ignore_ascii_case(&expected.replace('\\', "/"))),
                    "sequence source differs from V1 clip {id}"
                );
            }
        }
        Ok(())
    }

    fn check_sequence(&self) -> Result<()> {
        if let Some(issue) = &self.sequence_issue {
            anyhow::bail!("V1 edit requires sequence migration: {issue}");
        }
        Ok(())
    }

    fn insert_row(&mut self, mut obj: Value, kind: &str, track: &str) -> Result<()> {
        #[cfg(test)]
        caption_edit::count_row();
        let id = required(&obj, "id")?.to_owned();
        let key = format!("{kind}:{id}");
        ensure!(
            obj.get(PARENT).is_none(),
            "reserved split metadata in {key}"
        );
        ensure!(!self.rows.contains_key(&key), "duplicate {key}");
        obj.as_object_mut().unwrap().remove("id");
        let mut r = Row {
            id,
            kind: kind.into(),
            track: track.into(),
            start: 0,
            end: 0,
            source: 0,
            text: String::new(),
            manual_text: false,
            asset: String::new(),
            link: String::new(),
            gain: 0.,
            rate: 1.,
            caption_trim_ms: 0,
            caption_cuts: None,
            caption_words: None,
            extra: Arc::new(Value::Null),
        };
        if kind == "cue" {
            remember(self, &key, &obj, &["speaker_id"]);
            r.track = pop(&mut obj, "speaker_id", Some("S00".to_string()))?;
            r.start = pop(&mut obj, "start_ms", None)?;
            r.end = pop(&mut obj, "end_ms", None)?;
            r.text = pop(&mut obj, "text", None)?;
        } else {
            remember(
                self,
                &key,
                &obj,
                &[
                    "playback_rate",
                    "source_in_ms",
                    "timeline_in_ms",
                    "timeline_out_ms",
                ],
            );
            r.asset = pop(&mut obj, "asset_id", None)?;
            r.source = pop(&mut obj, "source_in_ms", Some(0))?;
            r.start = pop(&mut obj, "timeline_in_ms", Some(0))?;
            r.rate = pop(&mut obj, "playback_rate", Some(1.))?;
            ensure!(
                r.rate.is_finite() && r.rate > 0. && r.source >= 0,
                "bad source/rate on {key}"
            );
            let out = obj["source_out_ms"].as_i64().unwrap_or(r.source);
            ensure!(out >= r.source, "negative source range on {key}");
            let end = r
                .start
                .saturating_add((((out - r.source) as f64) / r.rate).round_ties_even() as i64);
            r.end = pop(&mut obj, "timeline_out_ms", Some(end))?;
            if kind == "audio" {
                remember(self, &key, &obj, &["linked_video_clip_id", "gain_db"]);
                r.link = pop(&mut obj, "linked_video_clip_id", Some(String::new()))?;
                r.gain = pop(&mut obj, "gain_db", Some(0.))?;
                ensure!(r.gain.is_finite(), "invalid gain on {key}");
            }
        }
        r.extra = Arc::new(obj);
        ensure!(
            r.stands() && !r.track.trim().is_empty(),
            "bad interval/track on {key}"
        );
        let key: Arc<str> = key.into();
        if kind != "cue" {
            Arc::make_mut(&mut self.media_order).push(key.clone());
        }
        self.rows.insert(key, Arc::new(r));
        Ok(())
    }

    pub fn audio_owner(&self, track_id: &str) -> Option<&str> {
        self.audio_owner.get(track_id).map(String::as_str)
    }
    pub fn detached(&self, track_id: &str) -> bool {
        self.root["av_track_groups"]
            .as_array()
            .is_some_and(|groups| {
                groups
                    .iter()
                    .any(|g| g["audio_track_id"] == track_id && g["linked"] == false)
            })
    }
    pub fn group_id(&self, track_id: &str) -> Option<&str> {
        self.audio_owner(track_id)?;
        self.root["av_track_groups"]
            .as_array()?
            .iter()
            .find(|g| g["audio_track_id"] == track_id && g["linked"] != false)?["id"]
            .as_str()
    }
    pub fn info(&self) -> Value {
        let m = &self.root["media"];
        let pool = &self.root["media_pool"];
        let video = pool
            .as_array()
            .and_then(|a| {
                a.iter()
                    .find(|v| v["canonical_source"] == m["path"])
                    .or_else(|| a.first())
            })
            .map(|v| &v["video_metadata"])
            .unwrap_or(&Value::Null);
        let size = |k: &str| {
            m[k].as_u64()
                .filter(|v| *v > 0)
                .or_else(|| video[k].as_u64())
                .unwrap_or(0)
        };
        let end = self.rows.values().map(|r| r.end).max().unwrap_or(0);
        let styles: Vec<_> = self.root["styles"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|s| {
                s["id"]
                    .as_str()
                    .map(|id| json!({"id":id,"name":s.get("name")}))
            })
            .collect();
        json!({"schema_version":1,"project_id":self.root["project_id"],"media":m,"media_pool":pool,
            "width":size("width"),"height":size("height"),"fps":video["fps"].as_f64().unwrap_or(0.0),
            "duration_ms":end,"styles":styles})
    }

    // Validate only the affected records. Rich material stays readable even
    // if the command would require a specialized translator/automation editor.
    pub fn check_edit(&self, cmd: &Value, rows: &[Change]) -> Result<()> {
        let s = &self.root["studio_state"];
        let bank = |name: &str| self.entry("generation_metadata", name);
        let (translations, records) = (bank("translations"), bank("translation_records"));
        let op = cmd["op"].as_str().unwrap_or("");
        if op == "style"
            && let Some(styles) = self.root["styles"].as_array()
            && !styles.is_empty()
        {
            ensure!(
                styles.iter().any(|s| s["id"] == cmd["style_id"]),
                "style does not exist"
            );
        }
        if op == "lock" && cmd["id"] == "video:V1" {
            self.check_sequence()?;
        }
        if op == "visibility" && cmd["id"].as_str().is_some_and(|id| id.starts_with("cue:")) {
            ensure!(
                s.get("subtitle_track_visibility")
                    .is_none_or(Value::is_object),
                "invalid subtitle track visibility"
            );
        }
        for (key, before, after) in rows {
            let r = before
                .as_ref()
                .or(after.as_ref())
                .context("empty row change")?;
            let geometric = before.as_ref().zip(after.as_ref()).is_none_or(|(a, b)| {
                (a.start, a.end, a.source, &a.track) != (b.start, b.end, b.source, &b.track)
            });
            if r.kind == "cue" {
                let origin = r.id.split('#').next().unwrap_or(&r.id);
                if op == "manual_text" {
                    ensure!(
                        cmd.get("_studio_node").is_none()
                            && !is_translation(r)
                            && (origin == r.id
                                || self.root["render_settings"]["_cue_domain"] == "timeline"),
                        "manual text requires an original Studio caption"
                    );
                    let punctuation = &s["punctuation"];
                    ensure!(
                        s.get("punctuation").is_none_or(Value::is_object),
                        "invalid punctuation metadata"
                    );
                    let epoch = punctuation.get("edit_epoch").map_or(Some(0), Value::as_u64);
                    ensure!(
                        epoch.is_some() && epoch == cmd["epoch"].as_u64(),
                        "stale punctuation epoch"
                    );
                    ensure!(
                        self.root
                            .get("generation_metadata")
                            .is_none_or(Value::is_object)
                            && translations.is_none_or(Value::is_object)
                            && records.is_none_or(Value::is_object)
                            && records
                                .and_then(|bank| bank.get("records"))
                                .is_none_or(Value::is_object)
                            && s["manual_caption_text"]
                                .get(&r.id)
                                .is_none_or(Value::is_string)
                            && s.get("term_word_overrides").is_none_or(Value::is_object),
                        "invalid manual caption metadata"
                    );
                    ensure!(
                        [origin, &r.id]
                            .iter()
                            .all(|id| s["term_word_overrides"].get(*id).is_none()),
                        "word overrides require a coordinated text edit"
                    );
                }
                ensure!(
                    !(is_translation(r) && translation_locked(s)),
                    "locked translation layer"
                );
                ensure!(
                    !(is_translation(r) && matches!(op, "split" | "merge")),
                    "translation split and merge require linked language editing"
                );
                if let Some(locked) = s.get("locked_cue_ids").filter(|v| !v.is_null()) {
                    ensure!(
                        !locked
                            .as_array()
                            .context("invalid individually locked captions")?
                            .iter()
                            .any(|id| id == &r.id || id == origin),
                        "locked caption {}",
                        r.id
                    );
                }
                let text = before
                    .as_ref()
                    .zip(after.as_ref())
                    .is_none_or(|(a, b)| a.text != b.text);
                if text {
                    ensure!(
                        s.get("manual_caption_text").is_none_or(Value::is_object),
                        "invalid manual caption text map"
                    );
                }
                if text && matches!(op, "ripple" | "q" | "w") {
                    // What a cut leaves of a caption keeps its translation and its styled ranges, a new
                    // piece has none, and the translation of a caption that is gone goes with it.
                    ensure!(
                        !translation_locked(s) || self.translation(&r.id).is_none(),
                        "locked translation layer"
                    );
                    ensure!(
                        translations.is_none_or(Value::is_object)
                            && records.is_none_or(|bank| {
                                bank.get("records").is_some_and(Value::is_object)
                            }),
                        "unknown translation records"
                    );
                } else if text {
                    ensure!(
                        [r.id.as_str(), origin].iter().all(|id| translations
                            .is_none_or(|bank| bank.get(*id).is_none())
                            && records.is_none_or(|bank| {
                                bank["records"].get(*id).is_none() && bank.get(*id).is_none()
                            }))
                            && r.extra["appearance_override"]
                                .get("translation_group")
                                .is_none(),
                        "translation requires a coordinated edit for {key}"
                    );
                    // A joined caption has a list without marks in it.
                    let plain = |look: &Value| {
                        look.get("text_marks")
                            .is_none_or(|marks| marks.as_array().is_some_and(Vec::is_empty))
                    };
                    ensure!(
                        plain(&r.extra["appearance_override"])
                            && plain(&r.extra["appearance_override"]["original"]),
                        "styled text ranges require a coordinated edit for {key}"
                    );
                }
                if geometric {
                    ensure!(
                        s["term_word_overrides"].get(&r.id).is_none(),
                        "word overrides require timing remap for {key}"
                    );
                    if let Some(receipt) = self.shared.receipt(&r.id) {
                        ensure!(
                            !matches!(op, "split" | "merge"),
                            "caption evidence splice unsupported for {key}"
                        );
                        if let (Some(next), Some(base)) = (after, self.base_rows.get(key)) {
                            ensure!(receipt.is_object(), "invalid caption receipt");
                            if next.caption_words.is_none()
                                && (next.start != r.start
                                    || next.end != r.end
                                    || next.caption_cuts != r.caption_cuts
                                    || next.caption_trim_ms != r.caption_trim_ms)
                            {
                                sync_caption(&mut receipt.clone(), base, next)?;
                            }
                        }
                    }
                }
                continue;
            }
            if geometric && before.is_some() && after.is_some() {
                let end = r.extra["source_out_ms"]
                    .as_i64()
                    .context("missing source out")?;
                let available = ((end - r.source) as f64 / r.rate).round_ties_even() as i64;
                ensure!(
                    end >= r.source && available >= r.end - r.start,
                    "source shorter than timeline interval on {key}"
                );
            }
            if r.kind == "audio" {
                if !r.link.is_empty() && !self.detached(&r.track) {
                    let linked = self
                        .rows
                        .get(&format!("video:{}", r.link))
                        .or_else(|| {
                            rows.iter().find_map(|(_, _, after)| {
                                after
                                    .as_ref()
                                    .filter(|v| v.kind == "video" && v.id == r.link)
                            })
                        })
                        .context("missing linked video")?;
                    ensure!(
                        !self.tracks[&format!("video:{}", linked.track)].locked,
                        "linked video track {} is locked",
                        linked.track
                    );
                    ensure!(
                        self.audio_owner(&r.track)
                            .is_none_or(|owner| owner == linked.track),
                        "conflicting linked video owner"
                    );
                }
                if let Some(owner) = self.audio_owner(&r.track) {
                    ensure!(
                        !self
                            .tracks
                            .get(&format!("video:{owner}"))
                            .is_some_and(|t| t.locked),
                        "linked video track {owner} is locked"
                    );
                }
                if geometric {
                    ensure!(
                        s["audio_keyframes"].get(&r.track).is_none()
                            || crate::model::along::takes(cmd, "audio_keyframes"),
                        "audio envelope remap required on {}",
                        r.track
                    );
                }
            } else if geometric {
                ensure!(
                    s["clip_transitions"].as_array().is_none_or(Vec::is_empty)
                        || crate::model::along::takes(cmd, "clip_transitions"),
                    "transition remap required"
                );
                if r.track == "V1" {
                    self.check_sequence()?;
                }
            }
        }
        Ok(())
    }

    fn omitted(&self, key: &str, field: &str) -> bool {
        self.missing.get(key).is_some_and(|a| a.contains(&field))
    }

    /// Validate a rigid suffix without copying captions or rebuilding word arrays.
    pub(crate) fn check_suffix_clock(&self, key: &str, row: &Row, by: i64) -> Result<()> {
        if let Some(own) = &row.caption_words {
            return own.receipt(row.start + by, row.end + by).map(drop);
        }
        if row.kind != "cue"
            || (row.caption_cuts.is_none()
                && row.caption_trim_ms == 0
                && self
                    .safe_caption_origin
                    .is_some_and(|limit| row.start + by <= limit))
        {
            return Ok(());
        }
        let Some(receipt) = self.shared.receipt(&row.id) else {
            return Ok(());
        };
        let Some(base) = self.base_rows.get(key) else {
            return Ok(());
        };
        ensure!(receipt.is_object(), "invalid caption receipt");
        if row.caption_cuts.is_some() {
            // Only previously cut boundary rows have discontinuous clocks.
            let mut next = row.clone();
            next.start += by;
            next.end += by;
            return sync_caption(&mut receipt.clone(), base, &next);
        }
        let delta = (row.start + by - base.start)
            .checked_sub(row.caption_trim_ms)
            .context("caption clock overflow")?;
        if delta != 0 {
            let check = |v: &Value| {
                v.as_i64()
                    .and_then(|n| n.checked_add(delta))
                    .context("invalid or overflowing caption clock")
            };
            for field in ["evidence_clock_offset_ms", "word_clock_offset_ms"] {
                if let Some(clock) = receipt.get(field) {
                    check(clock)?;
                }
            }
            for word in receipt["words"].as_array().into_iter().flatten() {
                check(&word["start_ms"])?;
                check(&word["end_ms"])?;
            }
        }
        Ok(())
    }

    pub(crate) fn studio_snapshot(&self) -> Result<Value> {
        let mut root = self.project(&self.rows, &self.tracks)?;
        if let Some(journal) = &self.journal {
            root["studio_state"][JOURNAL] = serde_json::from_str(journal.get())?;
        }
        Ok(root)
    }

    fn writes_manual_text(&self, key: &str, row: &Row) -> bool {
        // A cut that takes words out of a caption is not a person's wording of it.
        row.manual_text
            || row.caption_words.is_none()
                && self.base_rows.get(key).is_none_or(|r| r.text != row.text)
    }

    /// A person's wording of this caption that is not yet in the project's own list.
    pub(crate) fn manual_wording(&self, key: &str, row: &Row) -> Option<String> {
        if self.writes_manual_text(key, row) {
            return Some(row.text.clone());
        }
        row.caption_words.as_ref().and_then(|own| own.said.clone())
    }

    /// What the project notes as a person's wording of this caption, from now or from before.
    pub(crate) fn wording(&self, key: &str, row: &Row) -> Option<Value> {
        self.manual_wording(key, row).map(Value::from).or_else(|| {
            let held = &self.root["studio_state"]["manual_caption_text"][&row.id];
            (!held.is_null()).then(|| held.clone())
        })
    }

    fn contribution(&self, key: &str, row: &Row) -> CaptionCounts {
        let own = row.caption_words.as_deref();
        CaptionCounts {
            wording: usize::from(row.kind == "cue" && (self.writes_manual_text(key, row)
                || own.is_some_and(|v| v.said.is_some()))),
            receipt: usize::from(own.is_some_and(|v| v.has_receipt())),
        }
    }

    fn population(&self) -> CaptionCounts {
        *self.caption_counts.get_or_init(|| {
            let mut counts = CaptionCounts::default();
            for (key, row) in self.rows.iter() {
                let one = self.contribution(key, row);
                counts.wording += one.wording;
                counts.receipt += one.receipt;
            }
            counts
        })
    }

    /// Called before replacing a native boundary row. A rigid shift changes
    /// neither flag. apply_fields only accepts rows without either overlay,
    /// and changes the base text together with the row.
    pub(crate) fn replacing_row(&mut self, key: &str, next: Option<&Row>) {
        if self.caption_counts.get().is_none() || !key.starts_with("cue:") {
            return;
        }
        let old = self.rows.get(key).map(|v| self.contribution(key, v)).unwrap_or_default();
        let new = next.map(|v| self.contribution(key, v)).unwrap_or_default();
        if let Some(counts) = self.caption_counts.get_mut() {
            counts.wording = counts.wording - old.wording + new.wording;
            counts.receipt = counts.receipt - old.receipt + new.receipt;
        }
    }

    pub(crate) fn has_wording(&self) -> bool {
        self.root["studio_state"].get("manual_caption_text").is_some()
            || self.population().wording != 0
    }

    // A missing map and an explicitly stored empty one differ on Undo. When
    // another live caption has a manual edit, the container must stay alive.
    pub(crate) fn manual_container(&self, key: &str, endpoint: &Row) -> bool {
        self.root["studio_state"]
            .get("manual_caption_text")
            .is_some()
            || self.manual_wording(key, endpoint).is_some()
            || self.population().wording > self.rows.get(key)
                .map_or(0, |row| self.contribution(key, row).wording)
    }

    /// Boundary rows only. Match project()'s clock and manual-text semantics.
    pub(crate) fn studio_row(&self, key: &str, row: &Row) -> Result<Value> {
        let mut value = self.row_json(key, row);
        value["_track"] = json!(row.track);
        if row.kind == "cue" {
            let state = &self.root["studio_state"];
            value["_manual"] = match self.manual_wording(key, row) {
                Some(text) => json!(text),
                None => state["manual_caption_text"][&row.id].clone(),
            };
            value["_receipt"] = self.receipt(key, row)?;
            value["_cut"] = json!(row.caption_cuts.is_some());
        } else if row.kind == "video" {
            value["_lineage"] = row.extra[PARENT].clone();
        }
        Ok(value)
    }

    /// What is known of a caption's words at its present place. Null without a receipt.
    pub(crate) fn receipt(&self, key: &str, row: &Row) -> Result<Value> {
        if let Some(own) = &row.caption_words {
            return own.receipt(row.start, row.end);
        }
        let mut receipt = self.shared.receipt(&row.id).cloned().unwrap_or(Value::Null);
        if let Some(old) = self.base_rows.get(key)
            && !receipt.is_null()
            && ((old.start, old.end) != (row.start, row.end)
                || row.caption_trim_ms != 0
                || row.caption_cuts.is_some())
        {
            sync_caption(&mut receipt, old, row)?;
        }
        Ok(receipt)
    }

    /// What a person or a check said of a caption, before any cut of this session.
    pub(crate) fn status(&self, id: &str) -> Value {
        self.root["studio_state"]["cue_statuses"][id].clone()
    }

    pub(crate) fn has_statuses(&self) -> bool {
        self.root["studio_state"].get("cue_statuses").is_some()
    }

    pub(crate) fn keeps_receipts(&self) -> bool {
        self.shared.keeps_receipts()
    }

    fn row_json(&self, key: &str, r: &Row) -> Value {
        let mut out = (*r.extra).clone();
        out.as_object_mut().unwrap().remove(PARENT);
        for (name, cell) in self.cells(key, r) {
            out[name] = cell.value();
        }
        out
    }

    fn project(&self, rows: &Rows, tracks: &Tracks) -> Result<Value> {
        self.project_into(rows, tracks, self.whole_root())
    }

    pub(crate) fn studio_projection(&self) -> Result<Value> {
        self.projection_with_cache(&mut ProofCache::default())
    }

    pub(crate) fn projection_with_cache(&self, cache: &mut ProofCache) -> Result<Value> {
        let mut proof = cache.static_fields(self)?;
        self.prove_translations(&mut proof)?;
        let base = self.projected_fields(true);
        let mut projected = self.project_into(&self.rows, &self.tracks, base)?;
        Self::prove_state(&mut projected, &mut proof)?;
        projected["persistence_sha256"] = proof;
        Ok(projected)
    }

    /// The live fields of a projection, before any row is written into it.
    fn projected_fields(&self, sequence: bool) -> Value {
        let mut base = json!({"studio_state":{}});
        for key in [
            "project_id",
            "schema_version",
            "created_at",
            "report_path",
            "media",
            "av_track_groups",
            "media_pool",
            "edit_sequence",
            "styles",
            "speakers",
            "effects",
            "style_recipes",
            "render_settings",
            "glossary_ids",
        ] {
            if !sequence && key == "edit_sequence" {
                continue;
            }
            if let Some(value) = self.entry("", key) {
                base[key] = value.clone();
            }
        }
        for key in PROJECTED_STATE {
            if let Some(value) = self.root["studio_state"].get(key) {
                base["studio_state"][key] = value.clone();
            }
        }
        self.shared.thaw_timeline(&mut base);
        base
    }

    /// Replace the changeable state maps with their checksums.
    fn prove_state(projected: &mut Value, proof: &mut Value) -> Result<()> {
        let mut state = projected
            .as_object_mut()
            .unwrap()
            .remove("studio_state")
            .unwrap();
        for (key, value) in state
            .as_object_mut()
            .context("invalid projected Studio state")?
        {
            ensure!(
                PROJECTED_STATE.contains(&key.as_str()),
                "untracked projection field"
            );
            if key == "caption_timeline" {
                drop_notes_of_moves(value);
            }
            proof["studio_state"][key] = field_digest(value)?;
        }
        Ok(())
    }

    fn project_into(
        &self,
        rows: &Rows,
        tracks: &Tracks,
        mut p: Value,
    ) -> Result<Value> {
        let mut grouped = self.project_state(rows, tracks, &mut p, false)?;
        let mut cues = grouped.remove("cues").unwrap_or_default();
        self.stored_order(&mut cues);
        if !cues.is_empty() || !self.omitted("", "cues") {
            p["cues"] = cues.into_iter().map(|(k, r)| self.row_json(k, r)).collect();
        }
        self.project_media(rows, tracks, grouped, p)
    }

    fn project_media(
        &self,
        rows: &Rows,
        tracks: &Tracks,
        mut grouped: HashMap<String, Vec<(&str, &Row)>>,
        mut p: Value,
    ) -> Result<Value> {
        let mut collect = |track: &str| {
            let mut list = grouped.remove(track).unwrap_or_default();
            self.stored_order(&mut list);
            list.into_iter()
                .map(|(k, r)| self.row_json(k, r))
                .collect::<Vec<_>>()
        };
        for field in ["video_tracks", "audio_tracks"] {
            if !self.omitted("", field) {
                p[field] = json!([]);
            }
        }
        for key in self.track_order.iter() {
            let t = &tracks[key];
            let mut obj = (*t.extra).clone();
            ensure!(obj.is_object(), "invalid track metadata for {key}");
            let shape = format!("track:{key}");
            obj["id"] = json!(t.id);
            let clips = collect(key);
            if !clips.is_empty() || !self.omitted(&shape, "clips") {
                obj["clips"] = Value::Array(clips);
            }
            let locked = self.stored_lock(key, t);
            if locked || !self.omitted(&shape, "locked") {
                obj["locked"] = json!(locked);
            }
            if !t.enabled || !self.omitted(&shape, "enabled") {
                obj["enabled"] = json!(t.enabled);
            }
            let field = if t.kind == "video" {
                "video_tracks"
            } else {
                "audio_tracks"
            };
            p[field]
                .as_array_mut()
                .context("missing track array")?
                .push(obj);
        }
        self.project_speakers(tracks, &mut p)?;
        self.sync_sequence(&mut p, rows, tracks)?;
        Ok(p)
    }

    /// Caption state that follows its rows, and the rows of every track.
    fn project_state<'a>(
        &self,
        rows: &'a Rows,
        tracks: &Tracks,
        p: &mut Value,
        reuse_media: bool,
    ) -> Result<HashMap<String, Vec<(&'a str, &'a Row)>>> {
        self.forget_deleted(rows, p);
        let mut lanes: Vec<(&str, &str, Vec<(&str, &Row)>)> = Vec::new();
        for (key, r) in rows.iter() {
            if reuse_media && r.kind != "cue" {
                continue;
            }
            ensure!(r.extra.is_object(), "invalid row metadata for {key}");
            // Rows outnumber tracks by thousands: name a track once, not per row.
            let slot = lanes
                .iter()
                .position(|(kind, track, _)| *kind == r.kind && (r.kind == "cue" || *track == r.track));
            let slot = match slot {
                Some(slot) => slot,
                None => {
                    ensure!(
                        r.kind == "cue" || tracks.contains_key(&format!("{}:{}", r.kind, r.track)),
                        "unknown track for {key}"
                    );
                    lanes.push((r.kind.as_str(), r.track.as_str(), Vec::new()));
                    lanes.len() - 1
                }
            };
            lanes[slot].2.push((key, &**r));
            if r.kind == "cue" {
                self.project_caption(key, r, p)?;
            }
        }
        Ok(lanes
            .into_iter()
            .map(|(kind, track, rows)| match kind {
                "cue" => ("cues".to_owned(), rows),
                _ => (format!("{kind}:{track}"), rows),
            })
            .collect())
    }

    // Only remove live references for cues deleted by this document.
    // Source archives and pre-existing historical entries stay intact.
    fn forget_deleted(&self, rows: &Rows, p: &mut Value) {
        self.forget_deleted_in(&rows.changed(&self.base_rows), p)
    }

    fn forget_deleted_in(&self, changes: &[caption_edit::Changed], p: &mut Value) {
        for &(_, now, was) in changes {
            if let (None, Some(base)) = (now, was)
                && base.kind == "cue"
            {
                for path in [
                    "/studio_state/manual_caption_text",
                    "/studio_state/caption_timeline/instances",
                    "/generation_metadata/translations",
                    "/generation_metadata/translation_records/records",
                ] {
                    if let Some(map) = p.pointer_mut(path).and_then(Value::as_object_mut) {
                        map.remove(&base.id);
                    }
                }
            }
        }
    }

    /// What the project notes elsewhere of a caption that this document changed.
    fn project_caption(&self, key: &str, r: &Row, p: &mut Value) -> Result<()> {
        if let Some(text) = self.manual_wording(key, r) {
            ensure!(
                p["studio_state"]
                    .get("manual_caption_text")
                    .is_none_or(Value::is_object),
                "invalid manual caption text map"
            );
            p["studio_state"]["manual_caption_text"][&r.id] = json!(text);
        }
        if let Some(own) = &r.caption_words {
            let receipt = own.receipt(r.start, r.end)?;
            let timeline = &mut p["studio_state"]["caption_timeline"];
            if timeline.is_null() && !receipt.is_null() {
                *timeline = json!({"version": 1, "instances": {}});
            }
            if !receipt.is_null() {
                timeline["instances"][&r.id] = receipt;
            } else if let Some(rows) = timeline["instances"].as_object_mut() {
                rows.remove(&r.id);
            }
            if own.review {
                p["studio_state"]["cue_statuses"][r.source_id()] = json!("issue");
            }
        } else if let Some(b) = self.base_rows.get(key).filter(|b| {
            (b.start, b.end) != (r.start, r.end)
                || r.caption_trim_ms != 0
                || r.caption_cuts.is_some()
        }) && let Some(receipt) = p
            .pointer_mut("/studio_state/caption_timeline/instances")
            .and_then(|v| v.get_mut(&r.id))
        {
            sync_caption(receipt, b, r)?;
        }
        Ok(())
    }

    /// Time order once anything on the track moved, the imported order until then.
    /// Captions that start together: the one that ends first, then by name, as the editor lists them.
    pub(crate) fn stored_order(&self, list: &mut [(&str, &Row)]) {
        let changed = list.iter().any(|(k, r)| {
            self.base_rows
                .get(*k)
                .is_none_or(|b| caption_geometry(b) != caption_geometry(r))
        });
        let captions = list.first().is_some_and(|(_, r)| r.kind == "cue");
        if changed && captions {
            // Mostly in order already, which this sort is quick at.
            list.sort_by(|a, b| caption_place(a.1).cmp(&caption_place(b.1)));
            return;
        }
        // The imported rank is a hash lookup: once per row, not per comparison.
        let order = if captions { &self.cue_order } else { &self.media_order };
        let place: QuickMap<&str, usize> = order.iter().map(|key| &**key).zip(0..).collect();
        list.sort_by_cached_key(|(key, r)| {
            (
                if changed { r.start } else { 0 },
                place.get(*key).copied().unwrap_or(usize::MAX),
                *key,
            )
        });
    }

    /// The captions as they are stored, where that is not simply by time.
    pub(crate) fn order_beside_time(&self) -> Option<Vec<String>> {
        if !self.cues_beside_time {
            return None;
        }
        // stored_order uses time order as soon as one live caption moved.
        // In this common case there is no exceptional order to send at all.
        let mut list = Vec::new();
        for (key, row) in self.rows.iter().filter(|(_, r)| r.kind == "cue") {
            if self.base_rows.get(key).is_none_or(|base| caption_geometry(base) != caption_geometry(row)) {
                return None;
            }
            list.push((&**key, &**row));
        }
        self.stored_order(&mut list);
        let by_time = list
            .windows(2)
            .all(|pair| caption_place(pair[0].1) <= caption_place(pair[1].1));
        (!by_time).then(|| list.iter().map(|(_, r)| r.id.clone()).collect())
    }

    /// The digests of the translations, less those of captions this document took away.
    pub(crate) fn prove_translations(&self, proof: &mut Value) -> Result<()> {
        let gone: Vec<&str> = self
            .rows
            .changed(&self.base_rows)
            .into_iter()
            .filter_map(|(_, now, was)| was.filter(|r| r.kind == "cue" && now.is_none()))
            .filter(|r| self.translation(&r.id).is_some())
            .map(|r| r.id.as_str())
            .collect();
        if gone.is_empty() {
            return Ok(());
        }
        for (bank, records) in [("translations", false), ("translation_records", true)] {
            let Some(mut value) = self.entry("generation_metadata", bank).cloned() else {
                continue;
            };
            let held = if records { &mut value["records"] } else { &mut value };
            if let Some(held) = held.as_object_mut() {
                for id in &gone {
                    held.remove(*id);
                }
            }
            proof["generation_metadata"][bank] = field_digest(&value)?;
        }
        Ok(())
    }

    /// Borrow both banks once per read. No copies of translation or history.
    pub(crate) fn translation_banks(&self) -> [&Value; 2] {
        let bank = |name: &str| self.entry("generation_metadata", name).unwrap_or(&Value::Null);
        [bank("translations"), &bank("translation_records")["records"]]
    }

    /// The translation of a caption and its record, as the project was opened with them.
    pub(crate) fn translation(&self, id: &str) -> Option<[&Value; 2]> {
        let [texts, records] = self.translation_banks();
        let found = [&texts[id], &records[id]];
        found.iter().any(|v| !v.is_null()).then_some(found)
    }

    /// Whether the project keeps word clocks now. One without them gets some with its first cut.
    pub(crate) fn has_receipts(&self) -> bool {
        self.keeps_receipts()
            || self.root["studio_state"].get("caption_timeline").is_some()
            || self.population().receipt != 0
    }

    fn stored_lock(&self, key: &str, track: &Track) -> bool {
        if key == "video:V1" && track.locked == self.base_tracks[key].locked {
            self.imported_v1_lock
        } else {
            track.locked
        }
    }

    fn project_speakers(&self, tracks: &Tracks, p: &mut Value) -> Result<()> {
        let mut speakers: Vec<_> = tracks.iter().filter(|(_, t)| t.kind == "cue").collect();
        speakers.sort_unstable_by_key(|(k, _)| *k);
        for (key, t) in speakers {
            let b = &self.base_tracks[key];
            if b.enabled != t.enabled {
                ensure!(
                    p["studio_state"]
                        .get("subtitle_track_visibility")
                        .is_none_or(Value::is_object),
                    "invalid subtitle track visibility"
                );
                p["studio_state"]["subtitle_track_visibility"][&t.id] = json!(t.enabled);
            }
            if b.locked != t.locked {
                let state = &mut p["studio_state"];
                for field in ["locked_speakers", "subtitle_track_locks"] {
                    if state.get(field).is_none() {
                        if field == "subtitle_track_locks" {
                            continue;
                        }
                        state[field] = json!([]);
                    }
                    let values = state[field]
                        .as_array_mut()
                        .context("invalid speaker locks")?;
                    values.retain(|id| id != &t.id);
                    if t.locked {
                        values.push(json!(t.id));
                    }
                }
            }
        }
        Ok(())
    }
    fn sync_sequence(&self, p: &mut Value, rows: &Rows, tracks: &Tracks) -> Result<()> {
        let Some((moved, lock_changed)) = self.sequence_changes(rows, tracks) else {
            return Ok(());
        };
        let track = &tracks["video:V1"];
        self.check_sequence()?;
        let index = array(p, "video_tracks")?
            .iter()
            .position(|v| v["id"] == "V1")
            .context("missing V1")?;
        let media = p["media"].clone();
        let p = p.as_object_mut().context("expected project")?;
        let mut seq = p
            .remove("edit_sequence")
            .filter(|v| !v.is_null())
            .unwrap_or_else(|| json!({}));
        if lock_changed || seq.get("video_track_locked").is_none() {
            seq["video_track_locked"] = json!(track.locked);
        }
        if moved || seq.get("segments").is_none() {
            let mut old = HashMap::new();
            for segment in take_array(&mut seq, "segments")? {
                let key = required(&segment, "id")?.to_owned();
                ensure!(old.insert(key, segment).is_none(), "duplicate segment");
            }
            let mut segments = Vec::new();
            for clip in array(&p["video_tracks"][index], "clips")? {
                let id = required(clip, "id")?;
                let r = &rows[&format!("video:{id}")];
                let mut segment = old.remove(id).unwrap_or_else(|| json!({"id":id}));
                if segment.get("source_path").is_none()
                    || self
                        .base_rows
                        .get(&format!("video:{id}"))
                        .is_some_and(|a| a.asset != r.asset)
                {
                    segment["source_path"] = if self.sources.is_empty() {
                        media["path"].clone()
                    } else {
                        json!(self.sources.get(&r.asset).context("unresolved V1 asset")?)
                    };
                }
                segment["timeline_in_ms"] = json!(r.start);
                segment["timeline_out_ms"] = json!(r.end);
                segment["source_in_ms"] = json!(r.source);
                segment["source_out_ms"] = clip["source_out_ms"].clone();
                segments.push(segment);
                if let Some(parent) = r.extra.get(PARENT) {
                    seq["segment_lineage"][id] =
                        crate::ancestry::resolve(rows, self.imported_lineage(), id, parent)?;
                }
            }
            if let Some(sel) = seq["selected_segment_id"]
                .as_str()
                .filter(|s| !s.is_empty())
                && !segments.iter().any(|s| s["id"] == sel)
            {
                seq["selected_segment_id"] = json!("");
            }
            if seq.get("version").is_none() {
                seq["version"] = json!(1);
            }
            if seq.get("source_path").is_none() {
                seq["source_path"] = media["path"].clone();
            }
            if seq.get("source_duration_ms").is_none() {
                seq["source_duration_ms"] = media["duration_ms"].clone();
            }
            seq["empty_timeline"] = json!(segments.is_empty());
            seq["segments"] = Value::Array(segments);
        }
        p.insert("edit_sequence".into(), seq);
        Ok(())
    }

    /// Whether V1 moved and whether its lock changed, or nothing to write.
    fn sequence_changes(&self, rows: &Rows, tracks: &Tracks) -> Option<(bool, bool)> {
        tracks.get("video:V1")?;
        self.sequence_changes_in(&rows.changed(&self.base_rows), tracks)
    }

    fn sequence_changes_in(&self, changes: &[caption_edit::Changed], tracks: &Tracks) -> Option<(bool, bool)> {
        let track = tracks.get("video:V1")?;
        let primary = |r: &Row| r.kind == "video" && r.track == "V1";
        let moved = changes.iter().any(|&(_, now, was)| match (now, was) {
            (Some(r), Some(a)) if primary(r) => {
                (r.start, r.end, r.source, &r.track, &r.asset, r.rate)
                    != (a.start, a.end, a.source, &a.track, &a.asset, a.rate)
            }
            (now, was) => now.is_some_and(|r| primary(r)) || was.is_some_and(|r| primary(r)),
        });
        let lock_changed = track.locked != self.base_tracks["video:V1"].locked;
        (moved || lock_changed).then_some((moved, lock_changed))
    }

    pub(crate) fn pin_studio(&self) -> Self {
        let mut pinned = self.pin_render();
        pinned.journal = self.journal.clone();
        pinned
    }

    /// Older editors persisted these five preferences independently of the
    /// anchor. Their first transaction records the pre-edit value (including
    /// absence). For entries untouched on the active route, the saved value
    /// is the starting value. Pin both cases before replay so a later branch
    /// rebuild sees the same baseline as the first edit.
    pub(crate) fn preference_baseline(
        &mut self,
        route: &Value,
        tracked: bool,
        saved: &Self,
    ) -> Result<HashSet<String>> {
        const KEYS: [&str; 5] = [
            "loudness_target",
            "loudness_destination",
            "default_audio_transition_ms",
            "default_video_transition_ms",
            "default_video_transition_look",
        ];
        if tracked {
            return Ok(KEYS.into_iter().map(String::from).collect());
        }
        let mut seen = HashSet::new();
        for edge in route.as_array().context("invalid checkout route")? {
            let reverse = edge["reverse"].as_bool().context("missing direction")?;
            let records = edge["delta"].as_array().context("invalid history delta")?;
            for rank in 0..records.len() {
                let entry = &records[if reverse {
                    records.len() - rank - 1
                } else {
                    rank
                }];
                let path = &entry[0];
                if path[0] != "studio_state" {
                    continue;
                }
                if path.as_array().is_some_and(|p| p.len() == 1) {
                    // Whole-state legacy edits already supply the boundary.
                    // Do not patch their input with the route's endpoint.
                    seen.extend(KEYS.into_iter().map(String::from));
                    continue;
                }
                let Some(key) = path[1].as_str() else {
                    continue;
                };
                if !KEYS.contains(&key) || !seen.insert(key.to_owned()) {
                    continue;
                }
                // Nested legacy records still have to match the original
                // anchor. Only the new whole-field receipts supply a baseline.
                if edge["rust_fields_v1"] != true
                    || path.as_array().is_none_or(|p| p.len() != 2)
                    || entry.as_array().is_none_or(|r| r.len() != 3)
                {
                    continue;
                }
                let before = entry[if reverse { 2 } else { 1 }]
                    .as_array()
                    .context("invalid preference value")?;
                let state = Arc::make_mut(&mut self.root)["studio_state"]
                    .as_object_mut()
                    .context("invalid Studio state")?;
                match before.as_slice() {
                    [] => {
                        state.remove(key);
                    }
                    [value] => {
                        state.insert(key.to_owned(), value.clone());
                    }
                    _ => anyhow::bail!("invalid preference boundary"),
                }
            }
        }
        let state = Arc::make_mut(&mut self.root)["studio_state"]
            .as_object_mut()
            .context("invalid Studio state")?;
        for key in KEYS {
            if !seen.contains(key) {
                if let Some(value) = saved.root["studio_state"].get(key) {
                    state.insert(key.to_owned(), value.clone());
                } else {
                    state.remove(key);
                }
            }
        }
        Ok(seen)
    }

    /// Take over what the file says about everything that no step of the history describes. `recorded`
    /// names entries that this history does describe: a difference there has to show.
    pub(crate) fn restore_view(&mut self, saved: &Self, recorded: &HashSet<String>) -> Result<()> {
        let open = |group: &str, key: &str| {
            fields::saved_value_counts(group, key)
                && !(group == "studio_state" && recorded.contains(key))
        };
        self.shared.take_open(&saved.shared, open);
        let root = Arc::make_mut(&mut self.root);
        for group in fields::GROUPS {
            let Some(held) = root.get_mut(group).and_then(Value::as_object_mut) else {
                continue;
            };
            let Some(file) = saved.root[group].as_object() else {
                continue;
            };
            held.retain(|key, _| !open(group, key) || file.contains_key(key));
            for (key, value) in file.iter().filter(|(key, _)| open(group, key)) {
                held.insert(key.clone(), value.clone());
            }
        }
        if let (Some(rows), Some(file)) = (
            root.get_mut("media_pool").and_then(Value::as_array_mut),
            saved.root["media_pool"].as_array(),
        ) {
            let seen: HashMap<_, _> = file
                .iter()
                .filter_map(|row| Some((row["asset_id"].as_str()?, row)))
                .collect();
            for row in rows {
                if let Some(found) = row["asset_id"].as_str().and_then(|id| seen.get(id)) {
                    *row = fields::observed(row, found);
                }
            }
        }
        Ok(())
    }

    pub(crate) fn inherit_save_time(&mut self, saved: &Self) {
        // Early Studio anchors omitted the empty evidence map. Never infer
        // nonempty evidence or replace an explicitly persisted value.
        if self.entry("", "asr_evidence").is_none()
            && saved
                .entry("", "asr_evidence")
                .and_then(Value::as_object)
                .is_some_and(|v| v.is_empty())
        {
            self.shared.put("", "asr_evidence", Some(json!({})));
        }
        let root = Arc::make_mut(&mut self.root).as_object_mut().unwrap();
        if let Some(value) = saved.root.get("updated_at") {
            root.insert("updated_at".into(), value.clone());
        } else {
            root.remove("updated_at");
        }
    }

    /// Keep the two sources needed for word-synchronized captions, as in
    /// projects/project_snapshot.py. Never export an undo or review graph.
    // A render reader holds shared committed records. The journal and all
    // native undo branches are deliberately outside the render capability.
    pub fn pin_render(&self) -> Self {
        Self {
            rows: self.rows.clone(),
            tracks: self.tracks.clone(),
            base_rows: self.base_rows.clone(),
            base_tracks: self.base_tracks.clone(),
            cue_order: self.cue_order.clone(),
            media_order: self.media_order.clone(),
            cues_beside_time: self.cues_beside_time,
            cue_keys: self.cue_keys.clone(),
            caption_counts: self.caption_counts.clone(),
            native_edited: self.native_edited,
            track_order: self.track_order.clone(),
            missing: self.missing.clone(),
            sources: self.sources.clone(),
            offline: self.offline.clone(),
            audio_owner: self.audio_owner.clone(),
            imported_v1_lock: self.imported_v1_lock,
            sequence_issue: self.sequence_issue.clone(),
            aligned_media: self.aligned_media.clone(),
            safe_caption_origin: self.safe_caption_origin,
            root: self.root.clone(),
            shared: self.shared.clone(),
            journal: None,
        }
    }
    pub fn render(&self) -> Result<Value> {
        let mut p = self.project(&self.rows, &self.tracks)?;
        p["_render_snapshot_only"] = json!(true);
        p.as_object_mut().unwrap().remove("edit_history");
        if let Some(t) = p
            .pointer_mut("/studio_state/caption_timeline")
            .and_then(Value::as_object_mut)
        {
            t.remove("source_archive");
        }
        if let Some(state) = p.get_mut("studio_state").and_then(Value::as_object_mut) {
            for field in [
                "review_risks",
                "review_confirmations",
                "glossary_proofread_review",
            ] {
                state.remove(field);
            }
        }
        for path in ["/generation_metadata", "/recognition_evidence_files/fields"] {
            if let Some(meta) = p.pointer_mut(path).and_then(Value::as_object_mut) {
                for field in [
                    "speaker_recovery",
                    "speech_coverage",
                    "independent_asr_runs",
                    "transcript_acceptance",
                ] {
                    meta.remove(field);
                }
            }
        }
        Ok(p)
    }

    pub fn legacy(&self) -> Result<Vec<u8>> {
        let mut p = self.project(&self.rows, &self.tracks)?;
        let Some(graph) = &self.journal else {
            return Ok(serde_json::to_vec(&p)?);
        };
        let mut changes = Vec::new();
        if self.rows != *self.base_rows || self.tracks != *self.base_tracks {
            let base = self.project(&self.base_rows, &self.base_tracks)?;
            differences(&base, &p, &mut Vec::new(), &mut changes);
        }
        let state = p
            .as_object_mut()
            .unwrap()
            .remove("studio_state")
            .context("missing state")?;
        let mut bytes = Vec::with_capacity(graph.get().len() + 1024);
        write_open_object(&mut bytes, &p)?;
        bytes.extend_from_slice(br#""studio_state":"#);
        write_open_object(&mut bytes, &state)?;
        serde_json::to_writer(&mut bytes, JOURNAL)?;
        bytes.push(b':');
        if changes.is_empty() {
            bytes.extend_from_slice(graph.get().as_bytes());
        } else {
            write_bridge(&mut bytes, graph, &changes)?;
        }
        bytes.extend_from_slice(b"}}");
        Ok(bytes)
    }
}

fn caption_geometry(r: &Row) -> (i64, i64, &str) {
    (r.start, r.end, &r.track)
}

fn caption_place(r: &Row) -> (i64, i64, &str) {
    (r.start, r.end, &r.id)
}
fn is_translation(r: &Row) -> bool {
    r.id.ends_with("#tr") || r.extra["transform"]["_language_materialized"] == "translation"
}
fn translation_locked(state: &Value) -> bool {
    ["locked_speakers", "subtitle_track_locks"]
        .iter()
        .any(|field| {
            state[*field]
                .as_array()
                .is_some_and(|list| list.iter().any(|v| v == "translation"))
        })
}
/// A caption moved and put back means the same: its notes of the move are not compared.
fn drop_notes_of_moves(timeline: &mut Value) {
    if let Some(rows) = timeline.get_mut("instances").and_then(Value::as_object_mut) {
        for row in rows.values_mut().filter_map(Value::as_object_mut) {
            row.remove("display_interval");
            if row.get("word_clock_offset_ms").is_some_and(|by| by == 0) {
                row.remove("word_clock_offset_ms");
            }
        }
    }
}

fn sync_caption(receipt: &mut Value, old: &Row, r: &Row) -> Result<()> {
    ensure!(receipt.is_object(), "invalid caption receipt");
    receipt["display_interval"] = json!([r.start, r.end]);
    let delta = (r.start - old.start)
        .checked_sub(r.caption_trim_ms)
        .context("caption clock overflow")?;
    if let Some(cuts) = &r.caption_cuts {
        // A cut is discontinuous. Retain whole measured words, never guess
        // times for a word intersecting a removal, and flag it for review.
        let mut kept = Vec::new();
        let mut offsets = HashSet::new();
        let mut removed = false;
        'words: for word in array(receipt, "words")? {
            let start = word["start_ms"].as_i64().context("missing word start")?;
            let end = word["end_ms"].as_i64().context("missing word end")?;
            let mut by = 0i64;
            for &(a, b) in cuts.iter() {
                ensure!(a < b, "invalid caption cut");
                let at = i128::from(old.start) - i128::from(by);
                if i128::from(start) >= at + i128::from(b) {
                    by = by
                        .checked_sub(b.checked_sub(a).context("cut overflow")?)
                        .context("word shift overflow")?;
                } else if i128::from(end) > at + i128::from(a) {
                    removed = true;
                    continue 'words;
                }
            }
            let shift = by.checked_add(delta).context("caption shift overflow")?;
            offsets.insert(shift);
            let mut item = word.clone();
            item["start_ms"] = json!(start.checked_add(shift).context("word start overflow")?);
            item["end_ms"] = json!(end.checked_add(shift).context("word end overflow")?);
            kept.push(item);
        }
        if let Some(clock) = receipt.get_mut("evidence_clock_offset_ms") {
            if offsets.len() == 1 {
                *clock = json!(
                    clock
                        .as_i64()
                        .and_then(|n| n.checked_add(*offsets.iter().next().unwrap()))
                        .context("invalid evidence clock")?
                );
            } else {
                receipt
                    .as_object_mut()
                    .unwrap()
                    .remove("evidence_clock_offset_ms");
            }
        }
        if removed || kept.is_empty() {
            receipt
                .as_object_mut()
                .unwrap()
                .entry("needs_review")
                .or_insert_with(|| json!("word_crosses_deleted_boundary"));
        }
        receipt["words"] = Value::Array(kept);
        receipt["word_base_words"] = receipt["words"].clone();
        receipt["word_base_interval"] = receipt["display_interval"].clone();
        receipt["word_clock_offset_ms"] = json!(0);
    } else if delta != 0 {
        shift_clocks(receipt, delta)?;
    }
    Ok(())
}

/// Every clock of a caption, by as much as the caption moved.
fn shift_clocks(receipt: &mut Value, delta: i64) -> Result<()> {
    let shift = |v: &mut Value| -> Result<()> {
        *v = json!(
            v.as_i64()
                .and_then(|n| n.checked_add(delta))
                .context("invalid or overflowing caption clock")?
        );
        Ok(())
    };
    if let Some(clock) = receipt.get_mut("evidence_clock_offset_ms") {
        shift(clock)?;
    }
    if receipt.get("word_clock_offset_ms").is_none() {
        receipt["word_clock_offset_ms"] = json!(0);
    }
    shift(&mut receipt["word_clock_offset_ms"])?;
    if let Some(words) = receipt.get_mut("words").and_then(Value::as_array_mut) {
        for word in words {
            shift(word.get_mut("start_ms").context("missing word start")?)?;
            shift(word.get_mut("end_ms").context("missing word end")?)?;
        }
    }
    Ok(())
}

// Match projects/edit_journal.py and history_drawer_ui._replay. The old
// journal's head is only valid at the imported state. One reversible bridge
// connects that state to the exported head; native branches stay native.
pub(crate) fn differences(
    a: &Value,
    b: &Value,
    path: &mut Vec<Value>,
    out: &mut Vec<Value>,
) {
    if a == b {
        return;
    }
    match (a, b) {
        (Value::Object(x), Value::Object(y)) => {
            for name in x.keys().chain(y.keys().filter(|k| !x.contains_key(*k))) {
                path.push(json!(name));
                match (x.get(name), y.get(name)) {
                    (Some(before), Some(after)) => differences(before, after, path, out),
                    (None, Some(after)) => out.push(json!([path, [], [after]])),
                    (Some(before), None) => out.push(json!([path, [before], []])),
                    _ => unreachable!(),
                }
                path.pop();
            }
        }
        (Value::Array(x), Value::Array(y)) if x.len() == y.len() => {
            for (i, (before, after)) in x.iter().zip(y).enumerate() {
                path.push(json!(i));
                differences(before, after, path, out);
                path.pop();
            }
        }
        (Value::Array(x), Value::Array(y)) => {
            let left = x.iter().zip(y).take_while(|(a, b)| a == b).count();
            let tail = x[left..]
                .iter()
                .rev()
                .zip(y[left..].iter().rev())
                .take_while(|(a, b)| a == b)
                .count();
            out.push(json!([
                path,
                &x[left..x.len() - tail],
                &y[left..y.len() - tail],
                left
            ]));
        }
        _ => out.push(json!([path, [a], [b]])),
    }
}

fn write_open_object(bytes: &mut Vec<u8>, obj: &Value) -> Result<()> {
    let map = obj.as_object().context("expected legacy object")?;
    serde_json::to_writer(&mut *bytes, map)?;
    bytes.pop();
    if !map.is_empty() {
        bytes.push(b',');
    }
    Ok(())
}

fn write_bridge(bytes: &mut Vec<u8>, graph: &RawValue, delta: &[Value]) -> Result<()> {
    use sha2::{Digest, Sha256};
    // Borrow the nodes value: its several hundred MB pass straight from
    // the original JSON into the writer, never through serde_json::Value.
    let fields: std::collections::BTreeMap<String, &RawValue> = serde_json::from_str(graph.get())?;
    let parent: String =
        serde_json::from_str(fields.get("head").context("missing history head")?.get())?;
    let nodes = fields
        .get("nodes")
        .context("missing history nodes")?
        .get()
        .trim();
    let inner = nodes
        .strip_prefix('{')
        .and_then(|s| s.strip_suffix('}'))
        .context("invalid history nodes")?;
    let mut hasher = Sha256::new();
    hasher.update(parent.as_bytes());
    hasher.update(serde_json::to_vec(delta)?);
    let id = format!("{:x}", hasher.finalize())[..32].to_owned();
    ensure!(
        !inner.contains(&format!("\"{id}\"")),
        "duplicate legacy history node"
    );
    bytes.push(b'{');
    for (name, value) in fields {
        if name != "nodes" && name != "head" {
            serde_json::to_writer(&mut *bytes, &name)?;
            bytes.push(b':');
            bytes.extend_from_slice(value.get().as_bytes());
            bytes.push(b',');
        }
    }
    bytes.extend_from_slice(br#""head":"#);
    serde_json::to_writer(&mut *bytes, &id)?;
    bytes.extend_from_slice(br#","nodes":{"#);
    bytes.extend_from_slice(inner.as_bytes());
    if !inner.trim().is_empty() {
        bytes.push(b',');
    }
    serde_json::to_writer(&mut *bytes, &id)?;
    bytes.push(b':');
    serde_json::to_writer(
        &mut *bytes,
        &json!({"parent":parent,"time":"","label":"Rust 編輯","star":false,"delta":delta}),
    )?;
    bytes.extend_from_slice(b"}}");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn apply(doc: &mut Document, history: &mut crate::history::History, cmd: Value) -> Result<()> {
        let delta = crate::edit::prepare(doc, &cmd)?;
        doc.check_edit(&cmd, &delta.rows)?;
        history.commit(doc, delta)?;
        Ok(())
    }

    #[test]
    fn caption_clocks_survive_trim_ripple_replay_and_deletion() -> Result<()> {
        let raw = serde_json::to_vec(&json!({
            "schema_version":1,"media":{},
            "cues":[{"id":"a","start_ms":100,"end_ms":200,"text":"abc"}],
            "studio_state":{"manual_caption_text":{"a":"abc","other":"kept"},
                "caption_timeline":{"source_archive":{"a":"kept"},"instances":{"a":{
                    "evidence_clock_offset_ms":4,"words":[
                        {"start_ms":105,"end_ms":120},
                        {"start_ms":135,"end_ms":155},
                        {"start_ms":170,"end_ms":195,"future":true}]}}}}
        }))?;
        let mut doc = parse(&raw)?;
        let mut h = crate::history::History::default();
        apply(
            &mut doc,
            &mut h,
            json!({"op":"move","ids":["cue:a"],"by":1000}),
        )?;
        apply(
            &mut doc,
            &mut h,
            json!({"op":"trim_start","id":"cue:a","at":1102}),
        )?;
        apply(
            &mut doc,
            &mut h,
            json!({"op":"trim_end","id":"cue:a","at":1190}),
        )?;
        let r = &doc.render()?["studio_state"]["caption_timeline"]["instances"]["a"];
        assert_eq!(r["display_interval"], json!([1102, 1190]));
        assert_eq!(r["words"][0]["start_ms"], 1105);
        assert_eq!(r["evidence_clock_offset_ms"], 1004);
        apply(
            &mut doc,
            &mut h,
            json!({"op":"ripple","start":1140,"end":1160}),
        )?;
        apply(
            &mut doc,
            &mut h,
            json!({"op":"move","ids":["cue:a"],"by":-50}),
        )?;
        let state = &doc.render()?["studio_state"];
        let r = &state["caption_timeline"]["instances"]["a"];
        assert_eq!(r["display_interval"], json!([1052, 1120]));
        assert_eq!(
            r["words"],
            json!([{"start_ms":1055,"end_ms":1070},
            {"start_ms":1100,"end_ms":1125,"future":true}])
        );
        assert!(r.get("needs_review").is_some());
        assert!(r.get("evidence_clock_offset_ms").is_none());
        let mut replay = parse(&raw)?;
        crate::history::History::replay(&mut replay, h.events(0))?;
        assert_eq!(doc.render()?, replay.render()?);
        apply(&mut doc, &mut h, json!({"op":"delete","ids":["cue:a"]}))?;
        let s = &doc.render()?["studio_state"];
        assert_eq!(s["manual_caption_text"], json!({"other":"kept"}));
        assert_eq!(s["caption_timeline"]["instances"], json!({}));
        assert!(s["caption_timeline"].get("source_archive").is_none());
        let legacy: Value = serde_json::from_slice(&doc.legacy()?)?;
        assert_eq!(
            legacy["studio_state"]["caption_timeline"]["source_archive"]["a"],
            "kept"
        );
        h.undo(&mut doc)?;
        assert_eq!(&doc.render()?["studio_state"], state);
        Ok(())
    }

    #[test]
    fn link_and_media_conflicts_are_rejected_before_commit() -> Result<()> {
        let mut p = json!({"schema_version":1,"media":{"path":"right.mp4"},
            "video_tracks":[{"id":"V1","locked":true,"clips":[{"id":"v","asset_id":"m","source_out_ms":100}]}],
            "audio_tracks":[{"id":"A1","clips":[{"id":"a","asset_id":"m","source_out_ms":100,"linked_video_clip_id":"v"}]}]});
        let mut h = crate::history::History::default();
        let mut doc = parse(&serde_json::to_vec(&p)?)?;
        assert!(
            apply(
                &mut doc,
                &mut h,
                json!({"op":"gain","id":"audio:a","gain":9})
            )
            .is_err()
        );
        p["video_tracks"][0]["locked"] = json!(false);
        let split = json!({"op":"split","id":"video:v","at":50,"new_id":"x"});
        p["edit_sequence"] = json!({"segments":[{"id":"v","source_path":"wrong.mp4"}]});
        let mut doc = parse(&serde_json::to_vec(&p)?)?;
        assert!(apply(&mut doc, &mut h, split.clone()).is_err());
        p["edit_sequence"]["segments"][0]["source_path"] = json!("right.mp4");
        p["video_tracks"][0]["clips"][0]["timeline_out_ms"] = json!(500);
        let mut doc = parse(&serde_json::to_vec(&p)?)?;
        assert!(apply(&mut doc, &mut h, split).is_err());
        assert_eq!(h.revision(), 0);
        p["av_track_groups"] = json!([{"audio_track_id":"A1","video_track_id":"V1","linked":true},
            {"audio_track_id":"A1","video_track_id":"V1","linked":false}]);
        assert!(parse(&serde_json::to_vec(&p)?).is_err());
        Ok(())
    }

    #[test]
    fn a_film_whose_length_nobody_could_read_opens() -> Result<()> {
        let film = |out: i64, end: i64| {
            json!({"schema_version":1,"media":{"path":"gone.mp4","duration_ms":0},"cues":[{"id":"c","start_ms":0,"end_ms":900,"text":"kept"}],
                "video_tracks":[{"id":"V1","clips":[{"id":"v","asset_id":"m","source_in_ms":0,"source_out_ms":out,
                    "timeline_in_ms":0,"timeline_out_ms":end}]}],
                "audio_tracks":[{"id":"A1","clips":[{"id":"a","asset_id":"m","linked_video_clip_id":"v","source_in_ms":0,
                    "source_out_ms":out,"timeline_in_ms":0,"timeline_out_ms":end}]}]})
        };
        let mut doc = parse(&serde_json::to_vec(&film(0, 0))?)?;
        assert!(!doc.active_layer(&doc.rows["video:v"], 0));
        let mut h = Default::default();
        apply(
            &mut doc,
            &mut h,
            json!({"op":"ripple","start":100,"end":200}),
        )?;
        assert_eq!(doc.rows["video:v"].end, 0);
        assert_eq!(doc.rows["cue:c"].end, 800);
        // A piece that shows something of its file takes time; a caption always does.
        assert!(parse(&serde_json::to_vec(&film(500, 0))?).is_err());
        let mut silent = film(0, 0);
        silent["cues"][0]["end_ms"] = json!(0);
        assert!(parse(&serde_json::to_vec(&silent)?).is_err());
        Ok(())
    }

    fn fixture() -> Value {
        json!({"media":{"path":"sample.mp4"},"schema_version":1,
            "media_pool":[{"asset_id":"m","canonical_source":"sample.mp4","new":{"payload":null}}],
            "video_tracks":[{"id":"V1","name":"Picture","future":7,"clips":[{"id":"V1","asset_id":"m","source_in_ms":100,"source_out_ms":300,"timeline_in_ms":0,"timeline_out_ms":100,"playback_rate":2.0,"effects":{"future":[true]}}]}],
            "audio_tracks":[{"id":"A1","name":"BGM","locked":true,"clips":[{"id":"a","asset_id":"m","source_out_ms":100,"timeline_in_ms":0,"timeline_out_ms":100}]}],
            "cues":[{"id":"c","start_ms":0,"end_ms":10,"text":"嗨","future":["Ω"]}],
            "edit_sequence":{"version":1,"opaque":["a"],"segments":[{"id":"V1","future":1}]},
            "studio_state":{"editor_branch_journal_v1":{"head":"root","nodes":{},"extra":"x"},
                    "locked_speakers":["S00"],"caption_timeline":{"instances":{"c":{"words":[{"start_ms":0,"end_ms":8}],"word_clock_offset_ms":0}}}}})
    }

    #[test]
    fn sequence_lock_blocks_edits_and_round_trips() -> Result<()> {
        for initial in [None, Some(false), Some(true)] {
            let mut p = fixture();
            p["edit_sequence"]["video_track_locked"] = json!(true);
            if let Some(flag) = initial {
                p["video_tracks"][0]["locked"] = json!(flag);
            }
            let mut doc = parse(&serde_json::to_vec(&p)?)?;
            assert!(doc.tracks["video:V1"].locked);
            let delete = json!({"op":"delete","ids":["video:V1"]});
            assert!(crate::edit::prepare(&doc, &delete).is_err());
            assert_eq!(serde_json::from_slice::<Value>(&doc.legacy()?)?, p);
            let unlock = json!({"op":"lock","id":"video:V1","locked":false});
            let d = crate::edit::prepare(&doc, &unlock)?;
            doc.check_edit(&unlock, &d.rows)?;
            crate::history::History::default().commit(&mut doc, d)?;
            let saved = doc.legacy()?;
            let result: Value = serde_json::from_slice(&saved)?;
            assert_eq!(result["edit_sequence"]["video_track_locked"], false);
            assert!(!parse(&saved)?.tracks["video:V1"].locked);
        }
        Ok(())
    }

    #[test]
    fn opaque_sequence_conflicts_block_changes_without_blocking_reads() -> Result<()> {
        for (path, value) in [
            ("/edit_sequence/segments/0/id", json!("unmapped")),
            ("/edit_sequence/version", json!(2)),
            ("/edit_sequence", json!([])),
            ("/video_tracks/0/clips/0/asset_id", json!("not-in-pool")),
        ] {
            let mut p = fixture();
            *p.pointer_mut(path).unwrap() = value;
            let doc = parse(&serde_json::to_vec(&p)?)?;
            let cmd = json!({"op":"delete","ids":["video:V1"]});
            let delta = crate::edit::prepare(&doc, &cmd)?;
            assert!(doc.check_edit(&cmd, &delta.rows).is_err(), "{path}");
            assert_eq!(serde_json::from_slice::<Value>(&doc.legacy()?)?, p);
        }
        Ok(())
    }

    #[test]
    fn malformed_maps_are_not_replaced_and_render_cannot_be_imported() -> Result<()> {
        let mut p = fixture();
        p["studio_state"]["locked_speakers"] = json!([]);
        p["studio_state"]["manual_caption_text"] = json!([]);
        p["studio_state"]["subtitle_track_visibility"] = json!("opaque");
        let mut doc = parse(&serde_json::to_vec(&p)?)?;
        assert!(parse(&serde_json::to_vec(&doc.render()?)?).is_err());
        for cmd in [
            json!({"op":"text","id":"cue:c","text":"new"}),
            json!({"op":"visibility","id":"cue:S00","enabled":false}),
        ] {
            let delta = crate::edit::prepare(&doc, &cmd)?;
            assert!(doc.check_edit(&cmd, &delta.rows).is_err());
        }
        assert_eq!(serde_json::from_slice::<Value>(&doc.legacy()?)?, p);
        // Even an older worker's replayed payload must not panic on export.
        Arc::make_mut(doc.rows.get_mut("cue:c").unwrap()).text = "new".into();
        assert!(doc.legacy().is_err());
        assert!(doc.render().is_err());
        Ok(())
    }

    #[test]
    fn preserve_unknown_defaults_and_history() -> Result<()> {
        let mut p = fixture();
        p["ext"] = serde_json::from_str(
            r#"{"large":123456789012345678901234567890,"decimal":3.14159265358979323846}"#,
        )?;
        let doc = parse(&serde_json::to_vec(&p)?)?;
        assert!(doc.tracks["audio:A1"].locked);
        assert!(doc.tracks["cue:S00"].locked);
        assert!(!doc.tracks["video:V1"].locked);
        assert_eq!(serde_json::from_slice::<Value>(&doc.legacy()?)?, p);
        assert!(doc.render()?["studio_state"].get(JOURNAL).is_none());
        for r in doc.rows.values() {
            assert_eq!(serde_json::from_slice::<Row>(&serde_json::to_vec(r)?)?, **r);
        }
        Ok(())
    }

    #[test]
    fn synchronize_sequence_caption_and_bridge() -> Result<()> {
        let mut doc = parse(&serde_json::to_vec(&fixture())?)?;
        let c = Arc::make_mut(doc.rows.get_mut("cue:c").unwrap());
        c.start += 40;
        c.end += 40;
        c.text = "改".into();
        let v = Arc::make_mut(doc.rows.get_mut("video:V1").unwrap());
        v.end = 40;
        let mut right = v.clone();
        right.start = 40;
        right.end = 100;
        right.source = 180;
        right.id = "child".into();
        Arc::make_mut(&mut right.extra)[PARENT] = json!("V1");
        doc.rows.insert("video:child", Arc::new(right));
        let p: Value = serde_json::from_slice(&doc.legacy()?)?;
        let seq = &p["edit_sequence"];
        assert_eq!(seq["segments"][0]["source_out_ms"], 180);
        assert_eq!(seq["segments"][0]["future"], 1);
        assert_eq!(seq["segments"][1]["source_in_ms"], 180);
        assert_eq!(seq["segment_lineage"]["child"], json!(["V1"]));
        assert!(p["video_tracks"][0]["clips"][1].get(PARENT).is_none());
        let state = &p["studio_state"];
        assert_eq!(state["manual_caption_text"]["c"], "改");
        assert_eq!(
            state["caption_timeline"]["instances"]["c"]["words"][0]["end_ms"],
            48
        );
        let g = &state[JOURNAL];
        assert_eq!(g["extra"], "x");
        assert_eq!(g["nodes"][g["head"].as_str().unwrap()]["parent"], "root");
        assert_eq!(doc.render()?["edit_sequence"], *seq);
        check_projection(&doc)?;
        Ok(())
    }

    fn check_projection(doc: &Document) -> Result<()> {
        bytes::check_stored(doc)?;
        let view = doc.studio_projection()?;
        let full = doc.studio_snapshot()?;
        let proof = &view["persistence_sha256"];
        for (key, value) in full.as_object().unwrap() {
            match key.as_str() {
                "studio_state" | "generation_metadata" => {
                    for (field, entry) in value.as_object().unwrap() {
                        if field != JOURNAL {
                            let mut entry = entry.clone();
                            if field == "caption_timeline" {
                                drop_notes_of_moves(&mut entry);
                            }
                            assert_eq!(proof[key][field], field_digest(&entry)?);
                        }
                    }
                }
                "asr_evidence" | "edit_history" | "original_outputs" => {
                    assert_eq!(proof[key], field_digest(value)?);
                }
                _ if view.get(key).is_some() => assert_eq!(view[key], *value),
                _ => (),
            }
        }
        Ok(())
    }

    #[test]
    fn ticket_media_identity_keeps_only_unchanged_media() -> Result<()> {
        let doc = parse(&serde_json::to_vec(&fixture())?)?;
        let key = MediaKey::new(&doc);
        let mut edited = doc.clone();
        Arc::make_mut(edited.rows.iter_mut().map(|(_, r)| r).find(|r| r.kind == "cue").unwrap()).text =
            "changed".into();
        assert!(key.matches(&edited));
        bytes::check_stored(&edited)?;
        let reused = edited.stored(&mut ProofCache::default(), &mut CueCache::default(), true)?;
        assert!(reused.media.is_none() && !reused.cues.is_empty());
        Arc::make_mut(
            edited
                .rows
                .iter_mut()
                .map(|(_, r)| r)
                .find(|r| r.kind == "video")
                .unwrap(),
        )
        .start += 1;
        assert!(!key.matches(&edited));
        let mut locked = doc.clone();
        Arc::make_mut(locked.tracks.get_mut("video:V1").unwrap()).locked = true;
        assert!(!key.matches(&locked));
        let mut removed = doc.clone();
        removed.rows.retain(|_, r| r.kind != "audio");
        assert!(!key.matches(&removed));
        let mut changed = doc.clone();
        let mut sequence = changed.sequence().clone();
        sequence["video_track_locked"] = json!(true);
        changed.shared.set_sequence(shared::Sequence::new(|| sequence));
        assert!(!key.matches(&changed));
        Ok(())
    }

    #[test]
    fn projection_matches_full_reader_without_copying_opaque_archives() -> Result<()> {
        let mut data = fixture();
        data["generation_metadata"] = json!({
            "translations":{"c":"translated"},
            "translation_records":{"records":{"c":{"text":"translated"}}},
            "old_model_runs":[{"score":0.3}]
        });
        data["asr_evidence"] = json!({"raw":"opaque".repeat(4096)});
        data["studio_state"]["audio_track_gain_db"] = json!({"A1":-3});
        let doc = parse(&serde_json::to_vec(&data)?)?;
        let view = doc.studio_projection()?;
        let full = doc.studio_snapshot()?;
        check_projection(&doc)?;
        assert_eq!(data["asr_evidence"], full["asr_evidence"]);
        assert!(view.get("asr_evidence").is_none());
        assert!(view.get("generation_metadata").is_none());
        let mut cache = ProofCache::default();
        let mut next = doc.clone();
        assert_eq!(view, next.projection_with_cache(&mut cache)?);
        next.shared
            .put("", "asr_evidence", Some(json!({"other":true})));
        assert_ne!(view, next.projection_with_cache(&mut cache)?);
        assert_eq!(view, doc.projection_with_cache(&mut cache)?);
        Ok(())
    }

    #[test]
    fn refuse_ambiguous_or_unsupported_edits() -> Result<()> {
        let mut p = fixture();
        p["generation_metadata"]["translations"]["c"] = json!("hi");
        let doc = parse(&serde_json::to_vec(&p)?)?;
        let old = &doc.rows["cue:c"];
        let mut new = (**old).clone();
        new.text = "新".into();
        assert!(
            doc.check_edit(
                &json!({"op":"text"}),
                &[("cue:c".into(), Some(old.clone()), Some(Arc::new(new)))]
            )
            .is_err()
        );
        p["cues"][0][PARENT] = json!("private");
        assert!(parse(&serde_json::to_vec(&p)?).is_err());
        Ok(())
    }

    #[test]
    #[ignore = "set TWOBYTE_S6_FIXTURE to a read-only copy"]
    fn s6_round_trip() -> Result<()> {
        let raw = std::fs::read(std::env::var("TWOBYTE_S6_FIXTURE")?)?;
        let mut doc = parse(&raw)?;
        assert_eq!(doc.rows.len(), 478 + 149 + 150);
        assert_eq!(doc.journal.as_ref().unwrap().get().len(), 364121354);
        assert_eq!(doc.info()["duration_ms"], 1094060);
        let saved = doc.legacy()?;
        let again = parse(&saved)?;
        assert_eq!(doc.rows, again.rows);
        assert_eq!(doc.tracks, again.tracks);
        assert!(doc.root == again.root);
        assert!(doc.shared.same(&again.shared));
        assert!(doc.journal.as_ref().unwrap().get() == again.journal.as_ref().unwrap().get());
        drop(again);
        drop(saved);
        let first = doc
            .rows
            .values()
            .filter(|r| r.kind == "video" && r.track == "V1")
            .min_by_key(|r| r.start)
            .unwrap();
        let cmd = json!({"op":"q","id":format!("video:{}",first.id),"at":first.start+(first.end-first.start)/2});
        let mut history = crate::history::History::default();
        apply(&mut doc, &mut history, cmd)?;
        doc.render()?;
        history.undo(&mut doc)?;
        assert_eq!(doc.rows, *doc.base_rows);
        let row = Arc::make_mut(doc.rows.get_mut("cue:195").unwrap());
        row.text = "changed".into();
        let saved = doc.legacy()?;
        let again = parse(&saved)?;
        assert_eq!(again.rows["cue:195"].text, "changed");
        assert!(again.journal.as_ref().unwrap().get().len() > 364121354);
        Ok(())
    }
}
