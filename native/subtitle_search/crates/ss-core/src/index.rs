//! The index: rows copied from projects, their order in time, and which revision they show.
//!
//! It is a cache. The project stays the only authority: a row here is what the host said it was at
//! `revision`, and nothing in this crate writes a project.

use crate::postings::{Base, Recent, Scratch};
use hashbrown::HashTable;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::OnceLock;
use xxhash_rust::xxh3::xxh3_64;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, Serialize, Deserialize, PartialOrd, Ord)]
#[serde(rename_all = "snake_case")]
pub enum Layer {
    #[default]
    Original,
    Translation,
}

/// Where the text is stored. A caption of an imported translation track is still a `cue`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, Serialize, Deserialize, PartialOrd, Ord)]
#[serde(rename_all = "snake_case")]
pub enum Storage {
    #[default]
    Cue,
    Translation,
}

/// Why a caption's text must not be changed in bulk. The host decides; these are copied, not derived.
pub mod protect {
    pub const LOCKED: u8 = 1;
    pub const SPEAKER_LOCKED: u8 = 2;
    pub const CONFIRMED: u8 = 4;
    pub const MANUAL: u8 = 8;
    pub const SPECIAL: u8 = 16;
    pub const NAMES: [(&str, u8); 5] =
        [("locked", LOCKED), ("speaker_locked", SPEAKER_LOCKED), ("confirmed", CONFIRMED), ("manual", MANUAL), ("special", SPECIAL)];

    pub fn of(names: &[String]) -> Result<u8, String> {
        names.iter().try_fold(0, |flags, name| {
            NAMES.iter().find(|(n, _)| n == name).map(|(_, f)| flags | f).ok_or_else(|| format!("unknown protection: {name}"))
        })
    }

    pub fn names(flags: u8) -> Vec<&'static str> {
        NAMES.iter().filter(|(_, f)| flags & f != 0).map(|(n, _)| *n).collect()
    }
}

/// One stored text, addressed as the Studio's `TextTarget` addresses it.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Row {
    pub cue_id: String,
    pub text: String,
    pub start_ms: i64,
    pub end_ms: i64,
    #[serde(default)]
    pub speaker_id: String,
    #[serde(default)]
    pub layer: Layer,
    #[serde(default)]
    pub storage: Storage,
    #[serde(default)]
    pub language: String,
    #[serde(default)]
    pub track_id: String,
    /// Where the row came from: a recognizer, an import, a media file. Free text, for filtering.
    #[serde(default)]
    pub source: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub protect: Vec<String>,
}

/// The Studio's key for a text: the cue ID itself, or `translation:[cue, language, track]`.
pub fn text_key(cue_id: &str, storage: Storage, language: &str, track_id: &str) -> String {
    match storage {
        Storage::Cue => cue_id.to_string(),
        Storage::Translation => format!("translation:{}", serde_json::to_string(&[cue_id, language, track_id]).unwrap()),
    }
}

impl Row {
    pub fn key(&self) -> String {
        text_key(&self.cue_id, self.storage, &self.language, &self.track_id)
    }
}

/// A sound on the project clock, as `sound_event_notes` keeps it.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SoundEvent {
    pub id: String,
    pub kind: String,
    pub start_ms: i64,
    pub end_ms: i64,
    #[serde(default)]
    pub confirmed: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub speaker_id: Option<String>,
}

/// A name of a speaker, for queries that call people by name.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Speaker {
    pub id: String,
    pub name: String,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct ProjectInfo {
    pub project_id: String,
    #[serde(default)]
    pub name: String,
    /// The run of the program that counted `revision`. Revisions of two runs cannot be compared.
    #[serde(default)]
    pub epoch: String,
    pub revision: u64,
    /// Identity of the saved file the rows were read from; empty for a live document.
    #[serde(default)]
    pub stamp: String,
    #[serde(default)]
    pub speakers: Vec<Speaker>,
    #[serde(default)]
    pub events: Vec<SoundEvent>,
}

#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize, PartialOrd, Ord)]
pub(crate) struct Attr {
    pub project: u32,
    pub layer: Layer,
    pub storage: Storage,
    pub language: String,
    pub track: String,
    pub speaker: String,
    pub source: String,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
pub(crate) struct Meta {
    pub start: i64,
    pub end: i64,
    pub attr: u32,
    pub id_len: u16,
    pub protect: u8,
}

/// One edit of a project's rows.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Change {
    /// Insert, or replace the row with the same key.
    Put { row: Row },
    Remove { key: String },
    /// New times only; the text index is not touched.
    Retime { key: String, start_ms: i64, end_ms: i64 },
    /// Moves everything that starts at or after `from_ms` (all of it by default).
    Shift {
        delta_ms: i64,
        #[serde(default)]
        from_ms: Option<i64>,
        #[serde(default)]
        speaker_id: Option<String>,
    },
    Protect { key: String, protect: Vec<String> },
    Events { events: Vec<SoundEvent> },
    Speakers { speakers: Vec<Speaker> },
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "outcome", rename_all = "snake_case")]
pub enum Applied {
    Applied { revision: u64, inserted: usize, retexted: usize, retimed: usize, removed: usize, unchanged: usize },
    /// The changes do not start from what the index holds. Nothing was applied; send the whole project.
    OutOfSync { index_epoch: String, index_revision: Option<u64>, base_revision: u64 },
    Invalid { message: String },
}

#[derive(Default)]
struct Tally {
    inserted: usize,
    retexted: usize,
    retimed: usize,
    removed: usize,
    unchanged: usize,
}

pub(crate) const GONE: u32 = u32::MAX;

pub struct Index {
    pub(crate) projects: Vec<Option<ProjectInfo>>,
    pub(crate) attrs: Vec<Attr>,
    attr_ids: HashMap<Attr, u32>,
    /// Cue ID and text of every document, one after the other.
    pub(crate) bytes: String,
    pub(crate) ends: Vec<u64>,
    pub(crate) meta: Vec<Meta>,
    /// Place in `order`, or [`GONE`].
    pub(crate) place: Vec<u32>,
    /// Living documents by project, start, end, number.
    pub(crate) order: Vec<u32>,
    /// Made when the first key is looked up: an index opened only to be searched never needs it.
    lookup: OnceLock<HashTable<u32>>,
    pub(crate) base: Base,
    pub(crate) recent: Recent,
    scratch: Scratch,
    /// Grows with every change, so a page of results can tell that the index moved on.
    pub(crate) generation: u64,
}

impl Default for Index {
    fn default() -> Self {
        Index {
            projects: Vec::new(), attrs: Vec::new(), attr_ids: HashMap::new(), bytes: String::new(), ends: Vec::new(), meta: Vec::new(),
            place: Vec::new(), order: Vec::new(), lookup: OnceLock::new(), base: Base::default(), recent: Recent::default(),
            scratch: Scratch::default(), generation: 0,
        }
    }
}

fn address_hash(project: u32, cue_id: &str, storage: Storage, language: &str, track: &str) -> u64 {
    let mut h = xxh3_64(cue_id.as_bytes()) ^ (project as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    if storage == Storage::Translation {
        h = h.rotate_left(17) ^ xxh3_64(language.as_bytes()) ^ xxh3_64(track.as_bytes()).rotate_left(31);
    }
    h
}

#[derive(Clone, Debug, Serialize)]
pub struct Stats {
    pub projects: usize,
    pub captions: usize,
    /// Rows replaced or removed since the last compaction, still taking room.
    pub dead: usize,
    /// Rows whose text is only in the recent part.
    pub recent: usize,
    pub distinct_keys: usize,
    pub text_bytes: usize,
    pub postings_bytes: usize,
    pub recent_bytes: usize,
    pub row_bytes: usize,
    pub should_compact: bool,
    pub generation: u64,
}

impl Index {
    pub fn new() -> Index {
        Index::default()
    }

    pub fn docs(&self) -> usize {
        self.meta.len()
    }

    pub fn len(&self) -> usize {
        self.order.len()
    }

    pub fn is_empty(&self) -> bool {
        self.order.is_empty()
    }

    pub fn generation(&self) -> u64 {
        self.generation
    }

    #[inline]
    pub(crate) fn alive(&self, doc: u32) -> bool {
        self.place[doc as usize] != GONE
    }

    #[inline]
    fn span(&self, doc: u32) -> (usize, usize) {
        let from = if doc == 0 { 0 } else { self.ends[doc as usize - 1] as usize };
        (from, self.ends[doc as usize] as usize)
    }

    pub(crate) fn cue_id(&self, doc: u32) -> &str {
        let (from, _) = self.span(doc);
        &self.bytes[from..from + self.meta[doc as usize].id_len as usize]
    }

    #[inline]
    pub(crate) fn text(&self, doc: u32) -> &str {
        let (from, to) = self.span(doc);
        &self.bytes[from + self.meta[doc as usize].id_len as usize..to]
    }

    pub(crate) fn attr(&self, doc: u32) -> &Attr {
        &self.attrs[self.meta[doc as usize].attr as usize]
    }

    pub(crate) fn key(&self, doc: u32) -> String {
        let a = self.attr(doc);
        text_key(self.cue_id(doc), a.storage, &a.language, &a.track)
    }

    pub(crate) fn row(&self, doc: u32) -> Row {
        let (a, m) = (self.attr(doc), &self.meta[doc as usize]);
        Row {
            cue_id: self.cue_id(doc).into(), text: self.text(doc).into(), start_ms: m.start, end_ms: m.end, speaker_id: a.speaker.clone(),
            layer: a.layer, storage: a.storage, language: a.language.clone(), track_id: a.track.clone(), source: a.source.clone(),
            protect: protect::names(m.protect).into_iter().map(String::from).collect(),
        }
    }

    pub fn projects(&self) -> impl Iterator<Item = &ProjectInfo> {
        self.projects.iter().flatten()
    }

    pub(crate) fn project_number(&self, id: &str) -> Option<u32> {
        self.projects.iter().position(|p| p.as_ref().is_some_and(|p| p.project_id == id)).map(|i| i as u32)
    }

    pub fn project(&self, id: &str) -> Option<&ProjectInfo> {
        self.projects.iter().flatten().find(|p| p.project_id == id)
    }

    /// Rows of a project in time order.
    pub fn rows<'a>(&'a self, project_id: &str) -> impl Iterator<Item = Row> + 'a {
        let range = self.project_number(project_id).map_or(0..0, |p| self.project_range(p));
        self.order[range].iter().map(|&d| self.row(d))
    }

    pub(crate) fn project_range(&self, project: u32) -> std::ops::Range<usize> {
        let of = |&d: &u32| self.attr(d).project;
        self.order.partition_point(|d| of(d) < project)..self.order.partition_point(|d| of(d) <= project)
    }

    pub(crate) fn sort_key(&self, doc: u32) -> (u32, i64, i64, u32) {
        let m = &self.meta[doc as usize];
        (self.attrs[m.attr as usize].project, m.start, m.end, doc)
    }

    fn find(&self, project: u32, cue_id: &str, storage: Storage, language: &str, track: &str) -> Option<u32> {
        self.table().find(address_hash(project, cue_id, storage, language, track), |&d| {
            let a = self.attr(d);
            a.project == project && a.storage == storage && self.cue_id(d) == cue_id
                && (storage == Storage::Cue || a.language == language && a.track == track)
        }).copied()
    }

    pub(crate) fn find_key(&self, project: u32, key: &str) -> Option<u32> {
        if let Some(json) = key.strip_prefix("translation:") {
            if let Ok([cue, language, track]) = serde_json::from_str::<[String; 3]>(json) {
                if let Some(d) = self.find(project, &cue, Storage::Translation, &language, &track) {
                    return Some(d);
                }
            }
        }
        self.find(project, key, Storage::Cue, "", "")
    }

    fn attr_id(&mut self, project: u32, row: &Row) -> u32 {
        let attr = Attr {
            project, layer: row.layer, storage: row.storage, language: row.language.clone(), track: row.track_id.clone(),
            speaker: row.speaker_id.clone(), source: row.source.clone(),
        };
        if let Some(&id) = self.attr_ids.get(&attr) {
            return id;
        }
        self.attrs.push(attr.clone());
        self.attr_ids.insert(attr, self.attrs.len() as u32 - 1);
        self.attrs.len() as u32 - 1
    }

    /// A new document; the caller puts it in `order`.
    fn push(&mut self, project: u32, row: &Row, flags: u8, fresh: bool) -> u32 {
        let doc = self.meta.len() as u32;
        let attr = self.attr_id(project, row);
        self.bytes.push_str(&row.cue_id);
        self.bytes.push_str(&row.text);
        self.ends.push(self.bytes.len() as u64);
        self.meta.push(Meta { start: row.start_ms, end: row.end_ms, attr, id_len: row.cue_id.len() as u16, protect: flags });
        self.place.push(0);
        if fresh {
            let mut scratch = std::mem::take(&mut self.scratch);
            self.recent.add(doc, &row.text, &mut scratch);
            self.scratch = scratch;
        }
        doc
    }

    fn hash_of(&self, doc: u32) -> u64 {
        let a = self.attr(doc);
        address_hash(a.project, self.cue_id(doc), a.storage, &a.language, &a.track)
    }

    fn table(&self) -> &HashTable<u32> {
        self.lookup.get_or_init(|| {
            let mut table = HashTable::with_capacity(self.order.len());
            for doc in (0..self.meta.len() as u32).filter(|&d| self.alive(d)) {
                table.insert_unique(self.hash_of(doc), doc, |&d| self.hash_of(d));
            }
            table
        })
    }

    /// The key table, taken out so that it can change while the rows are read.
    fn with_table(&mut self, change: impl FnOnce(&Index, &mut HashTable<u32>)) {
        self.table();
        let mut table = self.lookup.take().unwrap();
        change(self, &mut table);
        let _ = self.lookup.set(table);
    }

    fn register(&mut self, doc: u32) {
        self.with_table(|index, table| {
            table.insert_unique(index.hash_of(doc), doc, |&d| index.hash_of(d));
        });
    }

    fn unregister(&mut self, doc: u32) {
        self.with_table(|index, table| {
            if let Ok(entry) = table.find_entry(index.hash_of(doc), |&d| d == doc) {
                entry.remove();
            }
        });
    }

    fn renumber(&mut self, range: std::ops::Range<usize>) {
        for i in range {
            self.place[self.order[i] as usize] = i as u32;
        }
    }

    /// Puts `doc` where its time belongs, looking only at the other documents.
    fn insert_in_order(&mut self, doc: u32) {
        let k = self.sort_key(doc);
        let at = self.order.partition_point(|&d| self.sort_key(d) < k);
        self.order.insert(at, doc);
        self.renumber(at..self.order.len());
    }

    fn move_in_order(&mut self, doc: u32) {
        let from = self.place[doc as usize] as usize;
        let k = self.sort_key(doc);
        let before = self.order[..from].partition_point(|&d| self.sort_key(d) < k);
        if before < from {
            self.order[before..=from].rotate_right(1);
            self.renumber(before..from + 1);
            return;
        }
        let after = from + self.order[from + 1..].partition_point(|&d| self.sort_key(d) < k);
        if after > from {
            self.order[from..=after].rotate_left(1);
            self.renumber(from..after + 1);
        }
    }

    pub(crate) fn sort_all(&mut self) {
        let mut rows: Vec<(u32, i64, i64, u32)> = (0..self.meta.len() as u32).filter(|&d| self.alive(d)).map(|d| self.sort_key(d)).collect();
        #[cfg(feature = "parallel")]
        {
            use rayon::prelude::*;
            rows.par_sort_unstable();
        }
        #[cfg(not(feature = "parallel"))]
        rows.sort_unstable();
        self.order = rows.into_iter().map(|r| r.3).collect();
        self.renumber(0..self.order.len());
    }

    fn check(row: &Row) -> Result<u8, String> {
        if row.cue_id.is_empty() || row.cue_id.len() > u16::MAX as usize {
            return Err("cue_id must be 1 to 65535 bytes".into());
        }
        if row.start_ms < 0 || row.end_ms < row.start_ms {
            return Err(format!("cue {} has invalid timing {}..{}", row.cue_id, row.start_ms, row.end_ms));
        }
        protect::of(&row.protect)
    }

    fn put(&mut self, project: u32, row: &Row, flags: u8, tally: &mut Tally, late: &mut Option<Vec<u32>>) {
        let Some(old) = self.find(project, &row.cue_id, row.storage, &row.language, &row.track_id) else {
            let doc = self.push(project, row, flags, true);
            self.register(doc);
            match late {
                Some(list) => list.push(doc),
                None => self.insert_in_order(doc),
            }
            tally.inserted += 1;
            return;
        };
        let attr = self.attr_id(project, row);
        let m = self.meta[old as usize];
        let same_text = self.text(old) == row.text;
        let same_time = (m.start, m.end) == (row.start_ms, row.end_ms);
        if same_text && same_time && m.attr == attr && m.protect == flags {
            tally.unchanged += 1;
            return;
        }
        if same_text {
            let m = &mut self.meta[old as usize];
            (m.start, m.end, m.attr, m.protect) = (row.start_ms, row.end_ms, attr, flags);
            if !same_time {
                match late {
                    Some(list) => list.push(old),
                    None => self.move_in_order(old),
                }
            }
            tally.retimed += 1;
            return;
        }
        self.unregister(old);
        let doc = self.push(project, row, flags, true);
        self.register(doc);
        let at = self.place[old as usize];
        self.place[old as usize] = GONE;
        self.place[doc as usize] = at;
        if let Some(list) = late {
            list.push(doc);
        } else {
            self.order[at as usize] = doc;
            self.move_in_order(doc);
        }
        tally.retexted += 1;
    }

    fn remove(&mut self, doc: u32, late: &mut Option<Vec<u32>>) {
        self.unregister(doc);
        let at = std::mem::replace(&mut self.place[doc as usize], GONE) as usize;
        if late.is_none() {
            self.order.remove(at);
            self.renumber(at..self.order.len());
        } else {
            late.as_mut().unwrap().push(doc);
        }
    }

    /// Applies edits made to a project since `base_revision`. All of them, or none.
    pub fn apply(&mut self, project_id: &str, epoch: &str, base_revision: u64, revision: u64, changes: &[Change]) -> Applied {
        let have = self.project(project_id);
        if !have.is_some_and(|p| p.epoch == epoch && p.revision == base_revision) {
            return Applied::OutOfSync {
                index_epoch: have.map_or(String::new(), |p| p.epoch.clone()), index_revision: have.map(|p| p.revision), base_revision,
            };
        }
        let project = self.project_number(project_id).unwrap();
        if revision < base_revision {
            return Applied::Invalid { message: "revision goes backwards".into() };
        }
        // Everything is checked before anything is touched. Keys may be put and used within one batch.
        let mut put: std::collections::HashSet<String> = Default::default();
        let mut gone: std::collections::HashSet<String> = Default::default();
        for change in changes {
            let known = |key: &String| put.contains(key) || !gone.contains(key) && self.find_key(project, key).is_some();
            let fault = match change {
                Change::Put { row } => {
                    put.insert(row.key());
                    Index::check(row).err()
                }
                Change::Remove { key } => {
                    let fault = (!known(key)).then(|| format!("no such text: {key}"));
                    put.remove(key);
                    gone.insert(key.clone());
                    fault
                }
                Change::Retime { key, start_ms, end_ms } => (!known(key)).then(|| format!("no such text: {key}"))
                    .or((*start_ms < 0 || end_ms < start_ms).then(|| format!("invalid timing {start_ms}..{end_ms}"))),
                Change::Protect { key, protect: names } => (!known(key)).then(|| format!("no such text: {key}")).or(protect::of(names).err()),
                _ => None,
            };
            if let Some(message) = fault {
                return Applied::Invalid { message };
            }
        }
        let mut tally = Tally::default();
        let mut late = (changes.len() > 256).then(Vec::new);
        for change in changes {
            match change {
                Change::Put { row } => self.put(project, row, Index::check(row).unwrap(), &mut tally, &mut late),
                Change::Remove { key } => {
                    let doc = self.find_key(project, key).unwrap();
                    self.remove(doc, &mut late);
                    tally.removed += 1;
                }
                Change::Retime { key, start_ms, end_ms } => {
                    let doc = self.find_key(project, key).unwrap();
                    let m = &mut self.meta[doc as usize];
                    (m.start, m.end) = (*start_ms, *end_ms);
                    match &mut late {
                        Some(list) => list.push(doc),
                        None => self.move_in_order(doc),
                    }
                    tally.retimed += 1;
                }
                Change::Shift { delta_ms, from_ms, speaker_id } => {
                    if late.as_ref().is_some_and(|l| !l.is_empty()) {
                        self.sort_all();
                        late = Some(Vec::new());
                    }
                    tally.retimed += self.shift(project, *delta_ms, *from_ms, speaker_id.as_deref());
                }
                Change::Protect { key, protect: names } => {
                    let doc = self.find_key(project, key).unwrap();
                    self.meta[doc as usize].protect = protect::of(names).unwrap();
                    tally.unchanged += 1;
                }
                Change::Events { events } => self.projects[project as usize].as_mut().unwrap().events = sorted(events.clone()),
                Change::Speakers { speakers } => self.projects[project as usize].as_mut().unwrap().speakers = speakers.clone(),
            }
        }
        if late.is_some_and(|l| !l.is_empty()) {
            self.sort_all();
        }
        let info = self.projects[project as usize].as_mut().unwrap();
        info.revision = revision;
        info.stamp.clear();
        self.generation += 1;
        Applied::Applied {
            revision, inserted: tally.inserted, retexted: tally.retexted, retimed: tally.retimed, removed: tally.removed, unchanged: tally.unchanged,
        }
    }

    fn shift(&mut self, project: u32, delta: i64, from: Option<i64>, speaker: Option<&str>) -> usize {
        let range = self.project_range(project);
        let start = from.map_or(range.start, |from| range.start + self.order[range.clone()].partition_point(|&d| self.meta[d as usize].start < from));
        let moved = |attrs: &[Attr], m: &Meta| speaker.is_none_or(|s| attrs[m.attr as usize].speaker == s);
        let mut count = 0;
        for &doc in &self.order[start..range.end] {
            let m = &mut self.meta[doc as usize];
            if moved(&self.attrs, m) {
                let length = m.end - m.start;
                m.start = (m.start + delta).max(0);
                m.end = m.start + length;
                count += 1;
            }
        }
        // Moving every row together keeps their order; anything else may not.
        let kept = (range.start.max(1)..range.end).all(|i| self.sort_key(self.order[i - 1]) <= self.sort_key(self.order[i]));
        if !kept {
            let mut rows: Vec<u32> = self.order[range.clone()].to_vec();
            rows.sort_unstable_by_key(|&d| self.sort_key(d));
            self.order[range.clone()].copy_from_slice(&rows);
            self.renumber(range);
        }
        if speaker.is_none() {
            if let Some(info) = self.projects[project as usize].as_mut() {
                for e in info.events.iter_mut().filter(|e| from.is_none_or(|f| e.start_ms >= f)) {
                    let length = e.end_ms - e.start_ms;
                    e.start_ms = (e.start_ms + delta).max(0);
                    e.end_ms = e.start_ms + length;
                }
            }
        }
        count
    }

    /// Makes the index hold exactly these rows for a project. Texts that did not change are not indexed again.
    pub fn reconcile(&mut self, info: ProjectInfo, rows: impl IntoIterator<Item = Row>) -> Applied {
        let mut info = info;
        info.events = sorted(info.events);
        let project = match self.project_number(&info.project_id) {
            Some(p) => p,
            None => {
                let free = self.projects.iter().position(Option::is_none).unwrap_or(self.projects.len());
                if free == self.projects.len() {
                    self.projects.push(None);
                }
                self.projects[free] = Some(info.clone());
                free as u32
            }
        };
        let bulk = self.base.docs == 0 && self.recent.postings == 0 && self.order.is_empty();
        let first_new = self.meta.len() as u32;
        let mut seen = vec![false; self.meta.len()];
        let before = self.project_range(project);
        let old: Vec<u32> = self.order[before].to_vec();
        let mut tally = Tally::default();
        let mut late = Some(Vec::new());
        for row in rows {
            let flags = match Index::check(&row) {
                Ok(flags) => flags,
                Err(message) => return self.abandon(project, message),
            };
            let had = self.find(project, &row.cue_id, row.storage, &row.language, &row.track_id);
            match had {
                Some(d) if (d as usize) < seen.len() && !std::mem::replace(&mut seen[d as usize], true) => {}
                Some(_) => return self.abandon(project, format!("two rows share the key {}", row.key())),
                None => {}
            }
            if bulk {
                let doc = self.push(project, &row, flags, false);
                self.register(doc);
                late.as_mut().unwrap().push(doc);
                tally.inserted += 1;
            } else {
                self.put(project, &row, flags, &mut tally, &mut late);
            }
        }
        for d in old {
            if !seen[d as usize] {
                self.remove(d, &mut late);
                tally.removed += 1;
            }
        }
        if bulk {
            self.base = Base::build(self.meta.len(), |d| Some(self.text(d as u32)));
        }
        if self.meta.len() as u32 != first_new || late.is_some_and(|l| !l.is_empty()) {
            self.sort_all();
        }
        let revision = info.revision;
        self.projects[project as usize] = Some(info);
        self.generation += 1;
        Applied::Applied {
            revision, inserted: tally.inserted, retexted: tally.retexted, retimed: tally.retimed, removed: tally.removed, unchanged: tally.unchanged,
        }
    }

    /// A project that could not be read leaves the index entirely: half of it would answer wrongly.
    fn abandon(&mut self, project: u32, message: String) -> Applied {
        for doc in 0..self.meta.len() as u32 {
            if self.attr(doc).project == project && self.table().find(self.hash_of(doc), |&d| d == doc).is_some() {
                self.unregister(doc);
                self.place[doc as usize] = GONE;
            }
        }
        self.projects[project as usize] = None;
        self.sort_all();
        self.compact();
        Applied::Invalid { message }
    }

    pub fn drop_project(&mut self, project_id: &str) -> bool {
        let Some(project) = self.project_number(project_id) else { return false };
        let range = self.project_range(project);
        for i in range.clone() {
            let doc = self.order[i];
            self.unregister(doc);
            self.place[doc as usize] = GONE;
        }
        self.order.drain(range.clone());
        self.renumber(range.start..self.order.len());
        self.projects[project as usize] = None;
        self.generation += 1;
        true
    }

    pub fn stats(&self) -> Stats {
        let recent = self.meta.len() - self.base.docs as usize;
        let dead = self.meta.len() - self.order.len();
        Stats {
            projects: self.projects.iter().flatten().count(), captions: self.order.len(), dead, recent, distinct_keys: self.base.distinct(),
            text_bytes: self.bytes.len(), postings_bytes: self.base.bytes(), recent_bytes: self.recent.bytes(),
            row_bytes: self.meta.len() * (size_of::<Meta>() + 12) + self.order.len() * 4 + self.lookup.get().map_or(0, |t| t.capacity() * 5),
            should_compact: recent + dead > 20_000.max(self.order.len() / 4), generation: self.generation,
        }
    }

    /// Rebuilds the base without what is gone. The host runs it when idle; no edit ever needs it.
    pub fn compact(&mut self) {
        if let Some(next) = self.compacted() {
            *self = next;
        }
    }

    /// The compacted index, made beside this one so that searches go on meanwhile. None when there is nothing to do.
    pub fn compacted(&self) -> Option<Index> {
        if self.recent.postings == 0 && self.order.len() == self.meta.len() && self.base.docs as usize == self.meta.len() {
            return None;
        }
        let mut next = Index { projects: self.projects.clone(), generation: self.generation + 1, ..Default::default() };
        let live: Vec<u32> = (0..self.meta.len() as u32).filter(|&d| self.alive(d)).collect();
        next.bytes.reserve(live.iter().map(|&d| { let (a, b) = self.span(d); b - a }).sum());
        for &doc in &live {
            let (from, to) = self.span(doc);
            let m = self.meta[doc as usize];
            let attr = &self.attrs[m.attr as usize];
            let id = match next.attr_ids.get(attr) {
                Some(&id) => id,
                None => {
                    next.attrs.push(attr.clone());
                    next.attr_ids.insert(attr.clone(), next.attrs.len() as u32 - 1);
                    next.attrs.len() as u32 - 1
                }
            };
            next.bytes.push_str(&self.bytes[from..to]);
            next.ends.push(next.bytes.len() as u64);
            next.meta.push(Meta { attr: id, ..m });
            next.place.push(0);
        }
        next.finish();
        Some(next)
    }

    /// Everything that follows from the rows themselves.
    fn finish(&mut self) {
        self.base = Base::build(self.meta.len(), |d| Some(self.text(d as u32)));
        self.sort_all();
    }

    /// An index read from a file: what is newer than the base goes through the normal path again.
    pub(crate) fn restored(projects: Vec<Option<ProjectInfo>>, attrs: Vec<Attr>, bytes: String, ends: Vec<u64>, meta: Vec<Meta>, order: Vec<u32>, base: Base) -> Index {
        let mut index = Index { projects, attrs, bytes, ends, meta, order, base, ..Default::default() };
        index.attr_ids = index.attrs.iter().cloned().enumerate().map(|(i, a)| (a, i as u32)).collect();
        index.place = vec![GONE; index.meta.len()];
        index.renumber(0..index.order.len());
        let mut scratch = Scratch::default();
        let mut recent = Recent::default();
        for doc in index.base.docs..index.meta.len() as u32 {
            if index.alive(doc) {
                recent.add(doc, index.text(doc), &mut scratch);
            }
        }
        index.recent = recent;
        index
    }
}

fn sorted(mut events: Vec<SoundEvent>) -> Vec<SoundEvent> {
    events.sort_by(|a, b| (a.start_ms, a.end_ms, &a.id).cmp(&(b.start_ms, b.end_ms, &b.id)));
    events
}
