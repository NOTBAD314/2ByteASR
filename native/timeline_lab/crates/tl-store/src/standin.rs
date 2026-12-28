//! A provisional store. ASSUMED in every detail; not the 2BYTES01 format.
//!
//! One file: a 32 byte head, then records. A record is
//! `length u32 | kind u8 | commit u64 | check of the record before u32 |
//! payload | check u32`. The first record is a whole project (`B`), every
//! other one a difference (`C`). A second small file, `NAME.index`, repeats
//! the last commit and the length; it is only a hint, but a hint that is
//! ahead of the log tells that commits are missing.

use crate::disk::{Disk, Lock};
use crate::{Attachments, Opened, ProjectStore, Res, StoreError};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;
use tl_contract::Project;

pub const MAGIC: &[u8; 8] = b"2BYTES01";
pub const VERSION: u32 = 1;
const HEAD: usize = 32;
const FRAME: usize = 4 + 1 + 8 + 4 + 4;

/// Deliberate defects of the store. The fault injection must notice each.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Defect {
    None,
    CommitIsNotSynced,
    CheckpointIsNotSynced,
    CheckpointWritesInPlace,
    NamesAreNotSynced,
    ChecksAreIgnored,
    DamagedOpensEmpty,
    DamagedBytesAreNotKept,
    NewerFormatIsRewritten,
    NoLock,
    ForeignChangeIsOverwritten,
    IndexIsBelieved,
    MissingAttachmentIsSilent,
    MissingCommitsAreSilent,
    FailedCommitCountsAsDone,
}

pub const DEFECTS: &[Defect] = &[
    Defect::CommitIsNotSynced, Defect::CheckpointIsNotSynced, Defect::CheckpointWritesInPlace, Defect::NamesAreNotSynced,
    Defect::ChecksAreIgnored, Defect::DamagedOpensEmpty, Defect::DamagedBytesAreNotKept, Defect::NewerFormatIsRewritten,
    Defect::NoLock, Defect::ForeignChangeIsOverwritten, Defect::IndexIsBelieved, Defect::MissingAttachmentIsSilent,
    Defect::MissingCommitsAreSilent, Defect::FailedCommitCountsAsDone,
];

thread_local! {
    pub static DEFECT: std::cell::Cell<Defect> = const { std::cell::Cell::new(Defect::None) };
}

fn is(d: Defect) -> bool {
    DEFECT.get() == d
}

/// CRC-32 (IEEE), bit by bit: short, and speed does not matter here.
pub fn check(data: &[u8]) -> u32 {
    !data.iter().fold(!0u32, |mut c, b| {
        c ^= *b as u32;
        for _ in 0..8 {
            c = if c & 1 == 1 { c >> 1 ^ 0xEDB8_8320 } else { c >> 1 };
        }
        c
    })
}

/// Every object of a project under its own key, plus the order of the lists.
type Flat = BTreeMap<String, Value>;

const LISTS: [&str; 4] = ["assets", "video_tracks", "audio_tracks", "cues"];

fn flatten(p: &Project) -> Flat {
    let Value::Object(top) = serde_json::to_value(p).unwrap() else { unreachable!() };
    let mut flat = Flat::new();
    for (name, value) in top {
        if !LISTS.contains(&name.as_str()) {
            flat.insert(name, value);
            continue;
        }
        let mut order = vec![];
        for mut item in value.as_array().unwrap().clone() {
            let id = item.get("id").or(item.get("asset_id")).unwrap().as_str().unwrap().to_string();
            if let Some(clips) = item.get_mut("clips").map(Value::take) {
                let mut inner = vec![];
                for clip in clips.as_array().unwrap() {
                    let c = clip["id"].as_str().unwrap().to_string();
                    flat.insert(format!("{name}/{id}/clips/{c}"), clip.clone());
                    inner.push(Value::String(c));
                }
                item["clips"] = Value::Array(inner);
            }
            flat.insert(format!("{name}/{id}"), item);
            order.push(Value::String(id));
        }
        flat.insert(name, Value::Array(order));
    }
    flat
}

fn unflatten(flat: &Flat) -> Option<Project> {
    let mut top = serde_json::Map::new();
    for (name, value) in flat.iter().filter(|(k, _)| !k.contains('/')) {
        if !LISTS.contains(&name.as_str()) {
            top.insert(name.clone(), value.clone());
            continue;
        }
        let mut items = vec![];
        for id in value.as_array()? {
            let id = id.as_str()?;
            let mut item = flat.get(&format!("{name}/{id}"))?.clone();
            if let Some(clips) = item.get("clips").cloned() {
                let clips: Option<Vec<Value>> = clips.as_array()?.iter()
                    .map(|c| flat.get(&format!("{name}/{id}/clips/{}", c.as_str()?)).cloned()).collect();
                item["clips"] = Value::Array(clips?);
            }
            items.push(item);
        }
        top.insert(name.clone(), Value::Array(items));
    }
    serde_json::from_value(Value::Object(top)).ok()
}

#[derive(Serialize, Deserialize)]
struct Base {
    objects: Flat,
    attachments: BTreeMap<String, u32>,
}

#[derive(Serialize, Deserialize)]
struct Difference {
    set: Flat,
    gone: Vec<String>,
}

fn difference(old: &Flat, new: &Flat) -> Difference {
    Difference {
        set: new.iter().filter(|(k, v)| old.get(*k) != Some(v)).map(|(k, v)| (k.clone(), v.clone())).collect(),
        gone: old.keys().filter(|k| !new.contains_key(*k)).cloned().collect(),
    }
}

fn head(version: u32) -> Vec<u8> {
    let mut h = MAGIC.to_vec();
    h.extend(version.to_le_bytes());
    h.resize(HEAD - 4, 0);
    h.extend(check(&h).to_le_bytes());
    h
}

fn record(kind: u8, commit: u64, before: u32, payload: &[u8]) -> Vec<u8> {
    let mut r = (payload.len() as u32).to_le_bytes().to_vec();
    r.push(kind);
    r.extend(commit.to_le_bytes());
    r.extend(before.to_le_bytes());
    r.extend(payload);
    r.extend(check(&r).to_le_bytes());
    r
}

struct Scan {
    flat: Flat,
    attachments: BTreeMap<String, u32>,
    commit: u64,
    last_check: u32,
    /// Bytes that are proven.
    good: usize,
    total: usize,
    trouble: Option<String>,
    /// Another whole record follows the unreadable part.
    more_behind: bool,
}

fn scan(data: &[u8]) -> Res<Scan> {
    let damaged = |what: &str| StoreError::Damaged { what: what.into(), last_good: None };
    if data.len() < HEAD || &data[..8] != MAGIC {
        return Err(damaged("the head of the file is missing"));
    }
    if check(&data[..HEAD - 4]) != u32::from_le_bytes(data[HEAD - 4..HEAD].try_into().unwrap()) && !is(Defect::ChecksAreIgnored) {
        return Err(damaged("the head of the file does not match its check"));
    }
    let version = u32::from_le_bytes(data[8..12].try_into().unwrap());
    if version > VERSION && !is(Defect::NewerFormatIsRewritten) {
        return Err(StoreError::NewerFormat { found: version });
    }
    let mut s = Scan { flat: Flat::new(), attachments: BTreeMap::new(), commit: 0, last_check: 0, good: HEAD, total: data.len(), trouble: None, more_behind: false };
    let mut first = true;
    while s.good < data.len() {
        match read_record(data, s.good, s.last_check) {
            Ok((kind, commit, payload, check, next)) => {
                let fits = if first {
                    kind == b'B' && serde_json::from_slice::<Base>(payload).map(|b| (s.flat, s.attachments) = (b.objects, b.attachments)).is_ok()
                } else {
                    kind == b'C' && commit == s.commit + 1 && serde_json::from_slice::<Difference>(payload).map(|d| {
                        for k in d.gone { s.flat.remove(&k); }
                        s.flat.extend(d.set);
                    }).is_ok()
                };
                if !fits {
                    s.trouble = Some(format!("record at byte {} does not continue the one before", s.good));
                    break;
                }
                first = false;
                (s.commit, s.last_check, s.good) = (commit, check, next);
            }
            Err(what) => {
                s.trouble = Some(format!("record at byte {}: {what}", s.good));
                // Rot in the middle is not a torn tail: a later record still stands.
                s.more_behind = (s.good + 1..data.len().saturating_sub(FRAME)).any(|k| whole_record(data, k).is_some());
                break;
            }
        }
    }
    if first {
        return Err(damaged(s.trouble.as_deref().unwrap_or("there is no project in the file")));
    }
    Ok(s)
}

type Record<'a> = (u8, u64, &'a [u8], u32, usize);

fn whole_record(data: &[u8], at: usize) -> Option<Record<'_>> {
    let n = u32::from_le_bytes(data.get(at..at + 4)?.try_into().unwrap()) as usize;
    let end = at.checked_add(FRAME + n)?;
    let body = data.get(at..end - 4)?;
    let sum = u32::from_le_bytes(data.get(end - 4..end)?.try_into().unwrap());
    if !matches!(body[4], b'B' | b'C') || check(body) != sum && !is(Defect::ChecksAreIgnored) {
        return None;
    }
    Some((body[4], u64::from_le_bytes(body[5..13].try_into().unwrap()), &body[17..], sum, end))
}

fn read_record(data: &[u8], at: usize, before: u32) -> Result<Record<'_>, &'static str> {
    let r = whole_record(data, at).ok_or("it is cut off or its check fails")?;
    let link = u32::from_le_bytes(data[at + 13..at + 17].try_into().unwrap());
    if link != before && !is(Defect::ChecksAreIgnored) { Err("it does not follow the record before") } else { Ok(r) }
}

pub struct Standin {
    disk: Disk,
    path: String,
    flat: Flat,
    attachments: BTreeMap<String, u32>,
    commit: u64,
    last_check: u32,
    /// Length of the file as this session knows it.
    length: usize,
    /// A failed write may have left bytes behind.
    untidy: bool,
    /// Saved commits are missing: keep what there is before writing over it.
    keep: bool,
    _lock: Option<Lock>,
}

fn index_text(commit: u64, length: usize) -> Vec<u8> {
    let body = format!("{commit} {length}");
    format!("{body} {:08x}\n", check(body.as_bytes())).into_bytes()
}

fn read_index(disk: &Disk, path: &str) -> Option<(u64, usize)> {
    let text = String::from_utf8(disk.read(&format!("{path}.index")).ok()?).ok()?;
    let (body, sum) = text.trim_end().rsplit_once(' ')?;
    if format!("{:08x}", check(body.as_bytes())) != sum {
        return None;
    }
    let (c, n) = body.split_once(' ')?;
    Some((c.parse().ok()?, n.parse().ok()?))
}

impl Standin {
    fn take_lock(disk: &Disk, path: &str) -> Res<Option<Lock>> {
        if is(Defect::NoLock) { Ok(None) } else { disk.lock(path).map(Some) }
    }

    /// The hint is never the reason a commit fails.
    fn write_index(&self) {
        let (tmp, name) = (format!("{}.index.new", self.path), format!("{}.index", self.path));
        let _ = self.disk.create(&tmp).and_then(|_| self.disk.append(&tmp, &index_text(self.commit, self.length)))
            .and_then(|_| self.disk.sync(&tmp)).and_then(|_| self.disk.rename(&tmp, &name));
    }

    fn whole_file(&self) -> (Vec<u8>, u32) {
        let base = serde_json::to_vec(&Base { objects: self.flat.clone(), attachments: self.attachments.clone() }).unwrap();
        let r = record(b'B', self.commit, 0, &base);
        let sum = u32::from_le_bytes(r[r.len() - 4..].try_into().unwrap());
        let mut data = head(VERSION);
        data.extend(r);
        (data, sum)
    }

    fn publish(&mut self) -> Res<()> {
        let (data, sum) = self.whole_file();
        if is(Defect::CheckpointWritesInPlace) && self.disk.exists(&self.path) {
            self.disk.cut(&self.path, 0)?;
            self.disk.append(&self.path, &data)?;
            self.disk.sync(&self.path)?;
        } else {
            let tmp = format!("{}.new", self.path);
            self.disk.create(&tmp)?;
            // In parts, as a large file is written.
            for part in data.chunks(4096) {
                self.disk.append(&tmp, part)?;
            }
            if !is(Defect::CheckpointIsNotSynced) {
                self.disk.sync(&tmp)?;
            }
            if self.disk.exists(&self.path) {
                self.disk.link(&self.path, &format!("{}.previous", self.path))?;
            }
            self.disk.rename(&tmp, &self.path)?;
            // From here on this is the file, whatever becomes of the last step.
            (self.length, self.last_check, self.untidy) = (data.len(), sum, false);
            if !is(Defect::NamesAreNotSynced) {
                self.disk.sync_dir()?;
            }
        }
        (self.length, self.last_check, self.untidy) = (data.len(), sum, false);
        Ok(())
    }

    /// Is the file still the one this session wrote or read?
    fn unchanged(&mut self) -> Res<()> {
        if is(Defect::ForeignChangeIsOverwritten) {
            return Ok(());
        }
        let data = self.disk.read(&self.path)?;
        let same = data.len() >= self.length && self.length >= 4
            && u32::from_le_bytes(data[self.length - 4..self.length].try_into().unwrap()) == self.last_check;
        if !same || data.len() > self.length && !self.untidy { Err(StoreError::ChangedOnDisk) } else { Ok(()) }
    }

    fn keep_damaged(&mut self) -> Res<()> {
        if !self.keep {
            return Ok(());
        }
        let name = (1..).map(|k| format!("{}.damaged{k}", self.path)).find(|n| !self.disk.exists(n)).unwrap();
        let data = self.disk.read(&self.path)?;
        self.disk.create(&name)?;
        self.disk.append(&name, &data)?;
        self.disk.sync(&name)?;
        self.disk.sync_dir()?;
        self.keep = false;
        Ok(())
    }

    fn check_attachments(disk: &Disk, wanted: &BTreeMap<String, u32>) -> Res<()> {
        for (name, sum) in wanted {
            if is(Defect::MissingAttachmentIsSilent) {
                break;
            }
            match disk.read(name) {
                Ok(data) if check(&data) == *sum => {}
                Ok(_) => return Err(StoreError::Damaged { what: format!("{name} is not the file that was saved"), last_good: None }),
                Err(StoreError::NotFound) => return Err(StoreError::MissingAttachment(name.clone())),
                Err(e) => return Err(e),
            }
        }
        Ok(())
    }
}

impl ProjectStore for Standin {
    const NAME: &'static str = "provisional stand-in (NOT the 2BYTES01 store)";

    fn create(disk: &Disk, path: &str, project: &Project, attachments: &Attachments) -> Res<Self> {
        let lock = Self::take_lock(disk, path)?;
        let mut sums = BTreeMap::new();
        for (name, data) in attachments {
            let name = format!("{path}.files/{name}");
            disk.create(&name)?;
            disk.append(&name, data)?;
            disk.sync(&name)?;
            sums.insert(name, check(data));
        }
        let mut s = Standin { disk: disk.clone(), path: path.into(), flat: flatten(project), attachments: sums, commit: 0, last_check: 0, length: 0, untidy: false, keep: false, _lock: lock };
        s.publish()?;
        s.write_index();
        Ok(s)
    }

    fn open(disk: &Disk, path: &str) -> Res<(Self, Opened)> {
        let lock = Self::take_lock(disk, path)?;
        let data = disk.read(path)?;
        let mut s = match scan(&data) {
            Ok(s) => s,
            Err(StoreError::Damaged { .. }) if is(Defect::DamagedOpensEmpty) => {
                let empty = Project { project_id: "new".into(), language: String::new(), assets: vec![], video_tracks: vec![], audio_tracks: vec![], cues: vec![], locked_speakers: vec![], ripple_off_speakers: vec![] };
                let mut fresh = Standin { disk: disk.clone(), path: path.into(), flat: flatten(&empty), attachments: BTreeMap::new(), commit: 0, last_check: 0, length: 0, untidy: false, keep: false, _lock: lock };
                fresh.publish()?;
                return Ok((fresh, Opened { project: empty, commit: 0, notice: None }));
            }
            Err(e) => return Err(e),
        };
        if s.more_behind {
            return Err(StoreError::Damaged { what: s.trouble.unwrap(), last_good: Some(s.commit) });
        }
        Self::check_attachments(disk, &s.attachments)?;
        let (mut notice, mut missing) = (None, false);
        let index = read_index(disk, path);
        if let Some((commit, _)) = index.filter(|(c, _)| *c > s.commit) {
            if is(Defect::IndexIsBelieved) {
                s.commit = commit;
            } else if !is(Defect::MissingCommitsAreSilent) {
                notice = Some(format!("the file ends at commit {}, but {commit} were saved", s.commit));
                missing = true;
            }
        }
        let project = unflatten(&s.flat).ok_or(StoreError::Damaged { what: "the records do not form a project".into(), last_good: None })?;
        let mut store = Standin {
            disk: disk.clone(), path: path.into(), flat: s.flat, attachments: s.attachments, commit: s.commit,
            last_check: s.last_check, length: s.good, untidy: false, keep: false, _lock: lock,
        };
        if s.good < s.total {
            // The end of a commit that nobody was told had succeeded.
            notice.get_or_insert("an unfinished save at the end of the file was dropped".into());
            store.untidy = true;
        }
        store.keep = missing && !is(Defect::DamagedBytesAreNotKept);
        Ok((store, Opened { project, commit: s.commit, notice }))
    }

    fn commit(&mut self, project: &Project) -> Res<u64> {
        self.unchanged()?;
        self.keep_damaged()?;
        if self.untidy {
            self.disk.cut(&self.path, self.length)?;
            self.disk.sync(&self.path)?;
            self.untidy = false;
        }
        let new = flatten(project);
        let payload = serde_json::to_vec(&difference(&self.flat, &new)).unwrap();
        let r = record(b'C', self.commit + 1, self.last_check, &payload);
        self.untidy = true;
        let written = self.disk.append(&self.path, &r)
            .and_then(|_| if is(Defect::CommitIsNotSynced) { Ok(()) } else { self.disk.sync(&self.path) });
        if !(is(Defect::FailedCommitCountsAsDone) && written == Err(StoreError::NoSpace)) {
            written?;
        }
        self.untidy = false;
        self.length += r.len();
        self.last_check = u32::from_le_bytes(r[r.len() - 4..].try_into().unwrap());
        self.commit += 1;
        self.flat = new;
        self.write_index();
        Ok(self.commit)
    }

    fn checkpoint(&mut self) -> Res<()> {
        self.unchanged()?;
        self.keep_damaged()?;
        self.publish()?;
        self.write_index();
        Ok(())
    }

    fn salvage(disk: &Disk, path: &str) -> Res<Opened> {
        let try_file = |name: &str| -> Res<Opened> {
            let s = scan(&disk.read(name)?)?;
            let project = unflatten(&s.flat).ok_or(StoreError::Damaged { what: "the records do not form a project".into(), last_good: None })?;
            Ok(Opened { project, commit: s.commit, notice: Some(format!("recovered from {name}, up to commit {}", s.commit)) })
        };
        match try_file(path) {
            Err(StoreError::NewerFormat { found }) => Err(StoreError::NewerFormat { found }),
            Err(first) => try_file(&format!("{path}.previous")).map_err(|_| first),
            good => good,
        }
    }

    fn close(self) {}
}
