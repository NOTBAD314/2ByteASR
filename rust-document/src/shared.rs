//! What an edit neither reads nor changes: the recognition archive, what the recognition noted
//! and the word clocks of the other captions. That is nine tenths of a real project. Every
//! version of a document refers to the same copy of it, so an edit costs what it changes.
use super::*;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{LazyLock, OnceLock};

const TIMELINE: &str = "caption_timeline";
const RECEIPTS: &str = "instances";
/// Where a shared part belongs. The empty name is the project itself.
const GROUPS: [&str; 4] = ["", "generation_metadata", "studio_state", TIMELINE];

/// What the writer does look into and work out for a whole project, but no edit of a few captions
/// changes. Shared like the rest, and put back wherever a whole project is made.
const WORKED: [(&str, &str); 3] = [
    ("", SEQUENCE),
    ("generation_metadata", "translations"),
    ("generation_metadata", "translation_records"),
];
const SEQUENCE: &str = "edit_sequence";

/// Names within a group that the writer itself never looks into, and `WORKED`.
fn shares(group: &str, key: &str) -> bool {
    if WORKED.contains(&(group, key)) {
        return true;
    }
    match group {
        "" => matches!(key, "asr_evidence" | "edit_history" | "original_outputs"),
        "generation_metadata" => key != "media_identity",
        "studio_state" => matches!(
            key,
            "ai_sentence_refine"
                | "segmentation_review_records"
                | "glossary_proofread_review"
                | "initial_subtitle_layout"
                | "review_risks"
                | "review_confirmations"
        ),
        TIMELINE => key == "source_archive",
        _ => false,
    }
}

fn place<'a>(root: &'a mut Value, group: &str) -> Option<&'a mut Object> {
    match group {
        "" => root.as_object_mut(),
        TIMELINE => root
            .get_mut("studio_state")
            .and_then(|state| state.get_mut(TIMELINE))
            .and_then(Value::as_object_mut),
        _ => root.get_mut(group).and_then(Value::as_object_mut),
    }
}

/// The word clocks of one caption, with the first and the last of them.
pub(super) struct Receipt {
    held: Arc<Value>,
    /// A cut moves thousands of captions at once: where to, and written out when somebody asks.
    moved: Option<Moved>,
    written: OnceLock<Value>,
    /// None: a clock that cannot be read. `(MAX, MIN)`: no clock at all.
    range: Option<(i64, i64)>,
}

#[derive(Clone, Copy)]
struct Moved {
    interval: (i64, i64),
    by: i64,
    clocks: bool,
}

impl Receipt {
    fn new(value: Value) -> Self {
        let range = (|| {
            let fields = value.as_object()?;
            let mut clocks: Vec<_> = ["evidence_clock_offset_ms", "word_clock_offset_ms"]
                .iter()
                .filter_map(|name| fields.get(*name))
                .collect();
            for word in value["words"].as_array().into_iter().flatten() {
                clocks.extend([&word["start_ms"], &word["end_ms"]]);
            }
            clocks.iter().try_fold((i64::MAX, i64::MIN), |(first, last), clock| {
                let clock = clock.as_i64()?;
                Some((first.min(clock), last.max(clock)))
            })
        })();
        Self { held: Arc::new(value), moved: None, written: OnceLock::new(), range }
    }

    fn value(&self) -> &Value {
        let Some(moved) = self.moved else {
            return &self.held;
        };
        self.written.get_or_init(|| {
            #[cfg(test)]
            super::caption_edit::count_receipt();
            let mut value = (*self.held).clone();
            value["display_interval"] = json!([moved.interval.0, moved.interval.1]);
            if moved.clocks {
                shift_clocks(&mut value, moved.by).expect("the range of the clocks was read");
            }
            value
        })
    }

    /// `sync_caption` for a caption that only moved. None: a clock that cannot follow.
    fn moved(&self, old: &Row, new: &Row) -> Option<Self> {
        let (mut first, mut last) = self.range?;
        let by = new.start.checked_sub(old.start)?;
        let before = self.moved.unwrap_or(Moved { interval: (0, 0), by: 0, clocks: false });
        if by != 0 {
            if !before.clocks && self.held.get("word_clock_offset_ms").is_none() {
                (first, last) = (first.min(0), last.max(0));
            }
            if first <= last {
                (first, last) = (first.checked_add(by)?, last.checked_add(by)?);
            }
        }
        Some(Self {
            held: self.held.clone(),
            moved: Some(Moved {
                interval: (new.start, new.end),
                by: before.by.checked_add(by)?,
                clocks: before.clocks || by != 0,
            }),
            written: OnceLock::new(),
            range: Some((first, last)),
        })
    }
}

type Part = (&'static str, String);
type Receipts = Shelves<Arc<Receipt>>;

/// The list of V1 clips the older programs read. A cut changes thousands of its entries and only a
/// file needs them: worked out beside the edits, or by whoever asks first.
pub(super) struct Sequence(LazyLock<Value, Box<dyn FnOnce() -> Value + Send>>);

impl Sequence {
    pub(super) fn new(work: impl FnOnce() -> Value + Send + 'static) -> Arc<Self> {
        Arc::new(Self(LazyLock::new(Box::new(work))))
    }
    pub(super) fn value(&self) -> &Value {
        &self.0
    }
}

#[derive(Clone, Default)]
pub(super) struct Shared {
    parts: BTreeMap<Part, Arc<Value>>,
    /// None: the project keeps no word clocks.
    receipts: Option<Arc<Receipts>>,
    sequence: Option<Arc<Sequence>>,
}

/// The shared parts one edit works on. Everything else stays where it is.
#[derive(Default)]
pub(crate) struct Touched {
    parts: BTreeSet<Part>,
    groups: BTreeSet<&'static str>,
    receipts: BTreeSet<String>,
    every_receipt: bool,
}

impl Touched {
    pub(crate) fn by(records: &Value) -> Self {
        let mut touched = Self::default();
        for record in records.as_array().into_iter().flatten() {
            let name = |i: usize| record[0].get(i).and_then(Value::as_str);
            let group = match name(0) {
                Some("generation_metadata") => "generation_metadata",
                Some("studio_state") => "studio_state",
                Some(key) => {
                    if shares("", key) {
                        touched.parts.insert(("", key.to_owned()));
                    }
                    continue;
                }
                None => return Self::every(),
            };
            match (group, name(1), name(2), name(3)) {
                (_, None, ..) => {
                    touched.groups.insert(group);
                    if group == "studio_state" {
                        touched.timeline();
                    }
                }
                ("studio_state", Some(TIMELINE), None, _) => touched.timeline(),
                ("studio_state", Some(TIMELINE), Some(RECEIPTS), None) => {
                    touched.every_receipt = true;
                }
                ("studio_state", Some(TIMELINE), Some(RECEIPTS), Some(id)) => {
                    touched.receipts.insert(id.to_owned());
                }
                ("studio_state", Some(TIMELINE), Some(key), _) => {
                    touched.parts.insert((TIMELINE, key.to_owned()));
                }
                (_, Some(key), ..) => {
                    touched.parts.insert((group, key.to_owned()));
                }
            }
        }
        touched
    }

    fn timeline(&mut self) {
        self.groups.insert(TIMELINE);
        self.every_receipt = true;
    }

    pub(crate) fn every() -> Self {
        Self {
            groups: GROUPS.into(),
            every_receipt: true,
            ..Default::default()
        }
    }

    pub(super) fn receipt(&self, id: &str) -> bool {
        self.every_receipt || self.receipts.contains(id)
    }

    pub(super) fn receipts(&self) -> impl Iterator<Item = &String> {
        self.receipts.iter()
    }

    pub(super) fn add_receipt(&mut self, id: &str) {
        self.receipts.insert(id.to_owned());
    }

    pub(super) fn sequence(&mut self) {
        self.parts.insert(("", SEQUENCE.to_owned()));
    }

    pub(super) fn translations(&mut self) {
        self.parts.extend(WORKED[1..].iter().map(|(group, key)| (*group, (*key).to_owned())));
    }

    fn part(&self, part: &Part) -> bool {
        self.groups.contains(part.0) || self.parts.contains(part)
    }
}

impl Shared {
    /// Take the shared parts out of a freshly read or edited project.
    pub(super) fn split(root: &mut Value) -> Self {
        let mut shared = Self::default();
        for group in GROUPS {
            let Some(fields) = place(root, group) else {
                continue;
            };
            let names: Vec<_> = fields.keys().filter(|k| shares(group, k)).cloned().collect();
            for key in names {
                let value = fields.remove(&key).unwrap();
                if (group, key.as_str()) == ("", SEQUENCE) {
                    shared.sequence = Some(Sequence::new(|| value));
                    continue;
                }
                shared.parts.insert((group, key), Arc::new(value));
            }
        }
        // Anything but a map stays in place: readers refuse such a project where they meet it.
        if let Some(timeline) = place(root, TIMELINE)
            && timeline.get(RECEIPTS).is_some_and(Value::is_object)
            && let Some(Value::Object(rows)) = timeline.remove(RECEIPTS)
        {
            shared.receipts = Some(Arc::new(
                rows.into_iter()
                    .map(|(id, value)| (id, Arc::new(Receipt::new(value))))
                    .collect(),
            ));
        }
        shared
    }

    /// Put the parts an edit works on back into its private copy.
    pub(super) fn thaw(&self, root: &mut Value, touched: &Touched) {
        for (part, value) in self.parts.iter().filter(|(part, _)| touched.part(part)) {
            if let Some(fields) = place(root, part.0) {
                fields.insert(part.1.clone(), (**value).clone());
            }
        }
        if let Some(sequence) = &self.sequence
            && touched.part(&("", SEQUENCE.to_owned()))
        {
            root[SEQUENCE] = sequence.value().clone();
        }
        if let Some(receipts) = &self.receipts
            && let Some(timeline) = place(root, TIMELINE)
        {
            let write = |(id, receipt): (&Arc<str>, &Arc<Receipt>)| (id.to_string(), receipt.value().clone());
            let rows = if touched.every_receipt {
                receipts.iter().map(write).collect()
            } else {
                touched.receipts.iter().filter_map(|id| receipts.get_key_value(id)).map(write).collect()
            };
            timeline.insert(RECEIPTS.into(), Value::Object(rows));
        }
    }

    pub(super) fn thaw_timeline(&self, root: &mut Value) {
        let mut touched = Touched::default();
        touched.timeline();
        self.thaw(root, &touched);
    }

    /// Keep every part of the version before that this edit did not work on.
    pub(super) fn adopt(&mut self, before: &Self, touched: &Touched) {
        for (part, value) in before.parts.iter().filter(|(part, _)| !touched.part(part)) {
            self.parts.insert(part.clone(), value.clone());
        }
        if !touched.part(&("", SEQUENCE.to_owned())) {
            self.sequence.clone_from(&before.sequence);
        }
        if touched.every_receipt {
            return;
        }
        let Some(old) = &before.receipts else {
            return;
        };
        let changed = self.receipts.take().unwrap_or_default();
        if touched.receipts.is_empty() && changed.len() == 0 {
            self.receipts = Some(old.clone());
            return;
        }
        let mut rows: Receipts = (**old).clone();
        for id in &touched.receipts {
            rows.remove(id);
        }
        rows.extend(changed.iter().map(|(id, receipt)| (id.clone(), receipt.clone())));
        self.receipts = Some(Arc::new(rows));
    }

    /// The word clocks of a caption that moved, if there are any.
    pub(super) fn moved_receipt(&self, old: &Row, new: &Row) -> Result<Option<(Arc<str>, Arc<Receipt>)>> {
        let Some((id, receipt)) = self.receipts.as_ref().and_then(|rows| rows.get_key_value(&new.id)) else {
            return Ok(None);
        };
        let next = match receipt.moved(old, new) {
            Some(next) => next,
            None => {
                let mut value = receipt.value().clone();
                sync_caption(&mut value, old, new)?;
                Receipt::new(value)
            }
        };
        Ok(Some((id.clone(), Arc::new(next))))
    }

    pub(super) fn replace_receipts(&mut self, receipts: Vec<(Arc<str>, Arc<Receipt>)>) {
        if let Some(held) = self.receipts.as_mut().filter(|_| !receipts.is_empty()) {
            Arc::make_mut(held).extend(receipts);
        }
    }

    pub(super) fn sequence(&self) -> Option<&Arc<Sequence>> {
        self.sequence.as_ref()
    }

    pub(super) fn set_sequence(&mut self, sequence: Arc<Sequence>) {
        self.sequence = Some(sequence);
    }

    /// The last clock of a caption, counted from its start. None: a clock that cannot be read.
    fn last_clock(&self, id: &str, base: &Row) -> Option<i64> {
        let Some(receipt) = self.receipts.as_ref().and_then(|rows| rows.get(id)) else {
            return Some(0);
        };
        let (first, last) = receipt.range?;
        if first > last {
            return Some(0);
        }
        first.checked_sub(base.start)?;
        Some(last.checked_sub(base.start)?.max(0))
    }

    pub(super) fn get(&self, group: &str, key: &str) -> Option<&Value> {
        if (group, key) == ("", SEQUENCE) {
            return self.sequence().map(|sequence| sequence.value());
        }
        let group = GROUPS.into_iter().find(|name| *name == group)?;
        self.parts.get(&(group, key.to_owned())).map(|v| &**v)
    }

    pub(super) fn receipt(&self, id: &str) -> Option<&Value> {
        self.receipts.as_ref()?.get(id).map(|r| r.value())
    }

    pub(super) fn keeps_receipts(&self) -> bool {
        self.receipts.is_some()
    }

    pub(super) fn parts(&self) -> impl Iterator<Item = (&'static str, &str, &Arc<Value>)> {
        self.parts.iter().map(|((group, key), v)| (*group, key.as_str(), v))
    }

    pub(super) fn holds(group: &str, key: &str) -> bool {
        shares(group, key)
    }

    /// Replace, add or remove one part.
    pub(super) fn put(&mut self, group: &str, key: &str, value: Option<Value>) {
        let Some(group) = GROUPS.into_iter().find(|name| *name == group) else {
            return;
        };
        match value {
            Some(value) => {
                self.parts.insert((group, key.to_owned()), Arc::new(value));
            }
            None => {
                self.parts.remove(&(group, key.to_owned()));
            }
        }
    }

    /// The file counts for what no step describes (`Document::restore_view`).
    pub(super) fn take_open(&mut self, file: &Self, open: impl Fn(&str, &str) -> bool) {
        for (part, value) in &file.parts {
            if fields::GROUPS.contains(&part.0) && open(part.0, &part.1) {
                self.parts.insert(part.clone(), value.clone());
            }
        }
        self.parts.retain(|part, _| {
            !fields::GROUPS.contains(&part.0)
                || !open(part.0, &part.1)
                || file.parts.contains_key(part)
        });
        if open("studio_state", TIMELINE) {
            self.receipts.clone_from(&file.receipts);
            let archive = (TIMELINE, "source_archive".to_owned());
            match file.parts.get(&archive) {
                Some(value) => self.parts.insert(archive, value.clone()),
                None => self.parts.remove(&archive),
            };
        }
    }

    /// The parts that no writer looks into. The others are compared as they are worked out.
    pub(super) fn same(&self, other: &Self) -> bool {
        let equal = |a: &Arc<Value>, b: &Arc<Value>| Arc::ptr_eq(a, b) || a == b;
        let parts = |shared: &Self| {
            let kept = |(part, _): &(&Part, &Arc<Value>)| !WORKED.contains(&(part.0, part.1.as_str()));
            shared.parts.iter().filter(kept).count()
        };
        parts(self) == parts(other)
            && self
                .parts
                .iter()
                .filter(|(part, _)| !WORKED.contains(&(part.0, part.1.as_str())))
                .all(|(part, a)| other.parts.get(part).is_some_and(|b| equal(a, b)))
    }
}

impl Document {
    /// Some fields of the project as it is saved.
    pub(crate) fn studio_subset(&self, names: &Value) -> Result<Value> {
        let names = names
            .as_array()
            .context("invalid field request")?
            .iter()
            .map(|name| name.as_str().context("invalid field"))
            .collect::<Result<Vec<_>>>()?;
        let whole: Vec<_> = names.iter().map(|name| json!([[name]])).collect();
        let mut root = self.light_snapshot(&mut Touched::by(&Value::Array(whole)))?;
        if names.contains(&"studio_state")
            && let Some(journal) = &self.journal
        {
            root["studio_state"][JOURNAL] = serde_json::from_str(journal.get())?;
        }
        let mut selected = json!({});
        for name in names {
            selected[name] = root.get_mut(name).context("unknown field")?.take();
        }
        Ok(selected)
    }

    /// The whole project, with nothing shared.
    pub(super) fn whole_root(&self) -> Value {
        let mut root = (*self.root).clone();
        self.shared.thaw(&mut root, &Touched::every());
        root
    }

    pub(super) fn sequence(&self) -> &Value {
        self.shared.sequence().map_or(&Value::Null, |sequence| sequence.value())
    }

    /// One entry of a group, wherever it is kept.
    pub(super) fn entry(&self, group: &str, key: &str) -> Option<&Value> {
        self.shared
            .get(group, key)
            .or_else(|| match group {
                "" => self.root.get(key),
                _ => self.root.get(group)?.get(key),
            })
    }

    /// The project as it is saved, without the shared parts that `touched` does not name.
    /// Captions which moved, were cut or removed have their word clocks brought up to date.
    pub(crate) fn light_snapshot(&self, touched: &mut Touched) -> Result<Value> {
        self.moved_captions(touched);
        touched.sequence();
        touched.translations();
        let mut root = (*self.root).clone();
        self.shared.thaw(&mut root, touched);
        self.project_into(&self.rows, &self.tracks, root)
    }

    pub(super) fn clocks_changed(&self, r: &Row, was: Option<&Arc<Row>>) -> bool {
        r.caption_words.is_some()
            || was.is_some_and(|base| {
                (r.start, r.end) != (base.start, base.end)
                    || r.caption_trim_ms != 0
                    || r.caption_cuts.is_some()
            })
    }

    pub(super) fn moved_captions(&self, touched: &mut Touched) {
        if !touched.every_receipt {
            for (_, now, was) in self.rows.changed(&self.base_rows) {
                match (now, was) {
                    (Some(r), was) if r.kind == "cue" => {
                        if self.clocks_changed(r, was) {
                            touched.receipts.insert(r.id.clone());
                        }
                    }
                    (None, Some(base)) if base.kind == "cue" => {
                        touched.receipts.insert(base.id.clone());
                    }
                    _ => (),
                }
            }
        }
    }

    /// The version after an edit of `light_snapshot`.
    pub(crate) fn from_light(root: Value, before: &Self, touched: &Touched) -> Result<Self> {
        let mut doc = from_fields(root, None)?;
        doc.shared.adopt(&before.shared, touched);
        doc.journal.clone_from(&before.journal);
        doc.safe_caption_origin = doc.caption_origin_limit();
        Ok(doc)
    }

    /// `records` applied to this version, as a new one.
    pub(crate) fn with_records(&self, records: &Value, reverse: bool) -> Result<Self> {
        match self.with_captions(records, reverse, true, None) {
            Some(doc) => Ok(doc),
            None => self.with_all_records(records, reverse),
        }
    }

    fn with_all_records(&self, records: &Value, reverse: bool) -> Result<Self> {
        let mut touched = Touched::by(records);
        let mut root = self.light_snapshot(&mut touched)?;
        apply_studio_delta(&mut root, records, reverse, true)?;
        Self::from_light(root, self, &touched)
    }

    /// Whether two versions save the same project. Paint counters are not part of it.
    pub(crate) fn same_content(&self, other: &Self) -> Result<bool> {
        let journal = match (&self.journal, &other.journal) {
            (Some(a), Some(b)) => Arc::ptr_eq(a, b) || a.get() == b.get(),
            (a, b) => a.is_none() && b.is_none(),
        };
        if !journal {
            return Ok(false);
        }
        if !self.shared.same(&other.shared)
            || self.shared.keeps_receipts() != other.shared.keeps_receipts()
        {
            return Ok(false);
        }
        // The word clocks of a caption neither side moved are one and the same object.
        let mut touched = Touched::default();
        if let (Some(a), Some(b)) = (&self.shared.receipts, &other.shared.receipts)
            && !Arc::ptr_eq(a, b)
        {
            touched.receipts.extend(a.changed(b).into_iter().map(|(id, _, _)| id.to_string()));
        }
        self.moved_captions(&mut touched);
        other.moved_captions(&mut touched);
        Ok(content(self.light_snapshot(&mut touched)?) == content(other.light_snapshot(&mut touched)?))
    }

    // A simple translated clock is (original clock - imported start) + new start.
    // New starts are non-negative. Check subtraction and the upper bound once,
    // on the immutable import, retaining the precise row validator for exceptions.
    pub(super) fn caption_origin_limit(&self) -> Option<i64> {
        if self
            .root
            .pointer("/studio_state/caption_timeline/instances")
            .is_some()
        {
            return None;
        }
        let Some(receipts) = &self.shared.receipts else {
            return Some(i64::MAX);
        };
        let mut last = 0;
        for id in receipts.keys() {
            if let Some(base) = self.base_rows.get(&format!("cue:{id}")) {
                last = last.max(self.shared.last_clock(id, base)?);
            }
        }
        Some(i64::MAX - last)
    }

    /// The same after an edit of these captions. A caption that only moved took its clocks along, and
    /// one that is gone leaves the bound lower than it could be: it stays a sufficient one.
    pub(super) fn caption_origin_limit_after(&self, before: Option<i64>, ids: &BTreeSet<String>) -> Option<i64> {
        let mut limit = before?;
        for id in ids {
            if let Some(base) = self.base_rows.get(&format!("cue:{id}")) {
                limit = limit.min(i64::MAX - self.shared.last_clock(id, base)?);
            }
        }
        Some(limit)
    }
}

/// The saved content of a project. Qt paint counters are not persisted user edits.
pub(crate) fn content(mut root: Value) -> Value {
    if let Some(cues) = root.get_mut("cues").and_then(Value::as_array_mut) {
        for cue in cues {
            if cue["appearance_generation"].is_u64() {
                cue.as_object_mut().unwrap().remove("appearance_generation");
            }
        }
    }
    root
}

/// Nothing tells a version made from a few captions from one made from the whole project.
#[cfg(test)]
pub(crate) fn exactly(light: &Document, whole: &Document) {
    assert!(light.root == whole.root);
    assert_eq!(light.rows, whole.rows);
    assert_eq!(light.tracks, whole.tracks);
    assert!(light.base_rows == whole.base_rows && light.base_tracks == whole.base_tracks);
    assert!(light.shared.parts == whole.shared.parts && light.sequence() == whole.sequence());
    assert_eq!(light.shared.keeps_receipts(), whole.shared.keeps_receipts());
    assert_eq!(light.native_edited, whole.native_edited);
    // A bound that is lower than it could be only asks for the exact check.
    assert_eq!(light.safe_caption_origin.is_some(), whole.safe_caption_origin.is_some());
    assert!(light.safe_caption_origin <= whole.safe_caption_origin);
    assert_eq!(light.cue_order, whole.cue_order);
    assert_eq!(light.cue_keys(), whole.cue_keys());
    assert_eq!(light.cues_beside_time, whole.cues_beside_time);
    assert_eq!(light.track_order, whole.track_order);
    assert_eq!(light.sources, whole.sources);
    assert_eq!(light.offline, whole.offline);
    assert_eq!(light.audio_owner, whole.audio_owner);
    assert_eq!(light.imported_v1_lock, whole.imported_v1_lock);
    assert_eq!(light.sequence_issue, whole.sequence_issue);
    assert!(light.missing == whole.missing);
    assert_eq!(light.media_order, whole.media_order);
    assert_eq!(light.media_aligned(), whole.media_aligned());
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Dice(u64);
    impl Dice {
        fn roll(&mut self, sides: usize) -> usize {
            self.0 = self.0.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            (self.0 >> 33) as usize % sides
        }
    }

    fn project() -> Value {
        let ids = ["a", "b", "c", "d", "e", "f"];
        let cues: Vec<_> = (0..)
            .zip(ids)
            .map(|(i, id)| json!({"id":id,"start_ms":i*1000,"end_ms":i*1000+900,"text":id.repeat(4),"speaker_id":"S00"}))
            .collect();
        let receipts: Object = (0..)
            .zip(ids)
            .filter(|(_, id)| *id != "e")
            .map(|(i, id)| {
                let words: Vec<_> = (0..4)
                    .map(|w| json!({"text":id,"start_ms":i*1000+w*200,"end_ms":i*1000+w*200+180}))
                    .collect();
                (id.to_owned(), json!({"words":words,"word_clock_offset_ms":0}))
            })
            .collect();
        json!({"media":{"path":"m.mp4"},"schema_version":1,"cues":cues,
            "video_tracks":[],"audio_tracks":[],
            "asr_evidence":{"runs":[{"score":0.25,"words":["x","y"]}]},
            "edit_history":[{"n":1}],"original_outputs":{"x":"y"},
            "generation_metadata":{"translations":{"a":"A"},"speech_coverage":{"ratio":0.5},
                "independent_asr_runs":[{"id":1}],"media_identity":{"sha":"0"}},
            "studio_state":{"editor_branch_journal_v1":{"head":"root","nodes":{}},
                "ai_sentence_refine":{"k":[1,2]},"review_risks":{"a":{"level":1}},
                "cue_statuses":{"a":"ok"},
                "caption_timeline":{"version":2,"source_archive":{"old":{"text":"o"}},"instances":receipts}}})
    }

    fn with_media(mut project: Value) -> Value {
        let clip = |kind: &str, i: i64| {
            json!({"id":format!("{kind}{i}"),"asset_id":"m","timeline_in_ms":i*2000,"timeline_out_ms":i*2000+2000,
                "source_in_ms":i*2000,"source_out_ms":i*2000+2000})
        };
        let video: Vec<_> = (0..3).map(|i| clip("v", i)).collect();
        let mut audio: Vec<_> = (0..3).map(|i| clip("s", i)).collect();
        for (i, row) in audio.iter_mut().enumerate() {
            row["linked_video_clip_id"] = json!(format!("v{i}"));
        }
        let segments: Vec<_> = (0..3)
            .map(|i| json!({"id":format!("v{i}"),"source_path":"m.mp4","timeline_in_ms":i*2000,
                "timeline_out_ms":i*2000+2000,"source_in_ms":i*2000,"source_out_ms":i*2000+2000}))
            .collect();
        project["media_pool"] = json!([{"asset_id":"m","canonical_source":"m.mp4","duration_ms":60_000}]);
        project["av_track_groups"] = json!([{"id":"g","video_track_id":"V1","audio_track_id":"A1"}]);
        project["edit_sequence"] = json!({"version":1,"source_path":"m.mp4","segments":segments});
        project["video_tracks"] = json!([{"id":"V1","name":"V1","locked":false,"clips":video}]);
        project["audio_tracks"] = json!([{"id":"A1","name":"A1","clips":audio}]);
        project
    }

    /// One change to a saved project, of the kinds the editor sends.
    fn change(dice: &mut Dice, p: &mut Value) {
        const NAMES: [(&str, &str); 14] = [
            ("", "asr_evidence"),
            ("", "edit_history"),
            ("", "original_outputs"),
            ("", "styles"),
            ("generation_metadata", "speech_coverage"),
            ("generation_metadata", "independent_asr_runs"),
            ("generation_metadata", "translations"),
            ("generation_metadata", "new_notes"),
            ("studio_state", "ai_sentence_refine"),
            ("studio_state", "review_risks"),
            ("studio_state", "review_confirmations"),
            ("studio_state", "cue_statuses"),
            (TIMELINE, "source_archive"),
            (TIMELINE, "version"),
        ];
        let n = dice.roll(100_000);
        let cues = p["cues"].as_array().unwrap().len();
        match dice.roll(if p["video_tracks"][0].is_null() { 12 } else { 14 }) {
            0..=3 => {
                let (group, key) = NAMES[dice.roll(NAMES.len())];
                let Some(fields) = place(p, group) else {
                    return;
                };
                match dice.roll(4) {
                    0 => {
                        fields.remove(key);
                    }
                    1 if fields.get(key).is_some_and(Value::is_object) => {
                        fields[key]["nested"] = json!({"n":n,"deep":[n]});
                    }
                    _ => {
                        let value = match key {
                            "styles" | "edit_history" => json!([{"id":format!("s{n}")}]),
                            _ => json!({"n":n}),
                        };
                        fields.insert(key.into(), value);
                    }
                }
            }
            4 if cues > 0 => {
                let i = dice.roll(cues);
                p["cues"][i]["text"] = json!(format!("t{n}"));
            }
            5 if cues > 0 => {
                let i = dice.roll(cues);
                p["cues"][i]["end_ms"] = json!(p["cues"][i]["start_ms"].as_i64().unwrap() + 1 + n as i64 % 900);
            }
            6 if cues > 1 => {
                let gone = p["cues"].as_array_mut().unwrap().remove(dice.roll(cues));
                if let Some(rows) = place(p, TIMELINE).and_then(|t| t.get_mut(RECEIPTS)?.as_object_mut()) {
                    rows.remove(gone["id"].as_str().unwrap());
                }
            }
            7 => {
                let id = format!("n{n}");
                let row = json!({"id":id,"start_ms":n,"end_ms":n+500,"text":"new","speaker_id":"S00"});
                p["cues"].as_array_mut().unwrap().insert(dice.roll(cues + 1), row);
                if let Some(rows) = place(p, TIMELINE).and_then(|t| t.get_mut(RECEIPTS)?.as_object_mut()) {
                    rows.insert(id, json!({"words":[{"start_ms":n,"end_ms":n+20}]}));
                }
            }
            12 => p["video_tracks"][0]["name"] = json!(format!("n{n}")),
            13 if cues > 0 => {
                let i = dice.roll(cues);
                p["cues"][i]["speaker_id"] = json!(["S00", "S01", "S02"][n % 3]);
            }
            8 | 9 => {
                let Some(rows) = place(p, TIMELINE).and_then(|t| t.get_mut(RECEIPTS)?.as_object_mut()) else {
                    return;
                };
                let Some(id) = rows.keys().nth(dice.roll(rows.len().max(1))).cloned() else {
                    return;
                };
                rows[&id]["evidence_clock_offset_ms"] = json!(n);
            }
            10 => {
                let value = match dice.roll(3) {
                    0 => json!({"instances":{"a":{"words":[]}}}),
                    1 => json!({"instances":{}}),
                    _ => json!({"version":n}),
                };
                p["studio_state"][TIMELINE] = value;
            }
            _ => {
                let mut group = json!({"speech_coverage":{"n":n}});
                group["translations"] = json!({"a":n.to_string()});
                p["generation_metadata"] = group;
            }
        }
    }

    fn same(light: &Document, whole: &Document) -> Result<()> {
        let (a, b) = (light.studio_snapshot()?, whole.studio_snapshot()?);
        let mut records = Vec::new();
        differences(&a, &b, &mut Vec::new(), &mut records);
        assert_eq!(records, Vec::<Value>::new());
        assert!(a == b);
        assert!(light.same_content(whole)? && whole.same_content(light)?);
        assert!(light.safe_caption_origin <= whole.safe_caption_origin);
        assert_eq!(light.studio_projection()?, whole.studio_projection()?);
        assert_eq!(light.rows, whole.rows);
        assert_eq!(light.tracks, whole.tracks);
        Ok(())
    }

    fn walk(project: &Value, seed: u64, steps: usize) -> Result<(usize, usize, usize)> {
        let mut dice = Dice(seed);
        let mut light = parse(&serde_json::to_vec(project)?)?;
        let mut cache = ProofCache::default();
        let mut counted = (0, 0, 0);
        for _ in 0..steps {
            // Native steps leave rows which differ from the imported ones.
            for _ in 0..dice.roll(3) {
                let cues: Vec<_> = light.rows.keys().filter(|k| k.starts_with("cue:")).cloned().collect();
                if cues.len() < 2 {
                    break;
                }
                let id = &cues[dice.roll(cues.len())];
                let row = &light.rows[id];
                let cmd = match dice.roll(4) {
                    0 => json!({"op":"delete","ids":[id]}),
                    1 => json!({"op":"move","ids":[id],"by":dice.roll(700) as i64 - 200}),
                    2 => json!({"op":"trim_end","id":id,"at":row.start + 1 + dice.roll(800) as i64}),
                    3 if dice.roll(4) == 0 && light.rows.contains_key("video:v1") => {
                        json!({"op":"split","id":"video:v1","new_id":format!("x{}",dice.roll(1_000_000)),"at":light.rows["video:v1"].start + 700})
                    }
                    _ => json!({"op":"ripple","start":row.start+100,"end":row.start+260}),
                };
                if let Ok(delta) = crate::edit::prepare(&light, &cmd) {
                    crate::history::History::default().commit(&mut light, delta)?;
                    counted.0 += 1;
                }
            }
            let before = light.studio_snapshot()?;
            let mut after = before.clone();
            for _ in 0..=dice.roll(3) {
                change(&mut dice, &mut after);
            }
            let mut records = Vec::new();
            differences(&before, &after, &mut Vec::new(), &mut records);
            let records = Value::Array(records);
            let few = light.with_captions(&records, false, true, None);
            let all = light.with_all_records(&records, false);
            if let Some(few) = &few {
                exactly(few, all.as_ref().unwrap());
                counted.1 += 1;
                counted.2 += usize::from(!light.media_as_read());
            }
            let next = light.with_records(&records, false);
            let whole = from_fields(after, None);
            let (next, whole) = match (next, whole) {
                (Ok(next), Ok(whole)) => (next, whole),
                (Err(_), Err(_)) => continue,
                (a, b) => anyhow::bail!("light {:?}, whole {:?}: {records}", a.err(), b.err()),
            };
            // `whole` read the old history as a field: put it where the reader of a file does.
            let whole = parse(&serde_json::to_vec(&whole.studio_snapshot()?)?)?;
            same(&next, &whole).with_context(|| records.to_string())?;
            assert_eq!(next.same_content(&light)?, content(next.studio_snapshot()?) == content(before.clone()));
            assert_eq!(next.projection_with_cache(&mut cache)?, whole.studio_projection()?);
            let back = next.with_records(&records, true)?;
            exactly(&back, &next.with_all_records(&records, true)?);
            assert!(back.studio_snapshot()? == before, "{records}");
            assert!(back.same_content(&light)?);
            light = next;
        }
        Ok(counted)
    }

    #[test]
    fn an_edit_of_the_touched_parts_equals_an_edit_of_the_whole() -> Result<()> {
        for project in [project(), with_media(project())] {
            let mut total = (0, 0, 0);
            for seed in 0..60 {
                let counted = walk(&project, seed, 25).with_context(|| format!("seed {seed}"))?;
                total = (total.0 + counted.0, total.1 + counted.1, total.2 + counted.2);
            }
            assert!(total.0 > 500 && total.1 > 700, "{total:?}");
            assert!(total.2 > 100 || project["video_tracks"] == json!([]), "{total:?}");
        }
        Ok(())
    }

    #[test]
    fn a_change_of_speakers_names_its_captions_by_rank() -> Result<()> {
        let doc = parse(&serde_json::to_vec(&with_media(project()))?)?;
        let records = json!([
            [["cues"], [{"id":"b","start_ms":1000,"end_ms":1900,"text":"bbbb","speaker_id":"S00"}], [], 1],
            [["cues"], [[1, "c", "S00"], [4, "f", "S00"]], [[1, "c", "S01"], [4, "f", "S02"]], "speaker_fields_v1"],
            [["cues"], [], [{"id":"new","start_ms":1000,"end_ms":1900,"text":"n","speaker_id":"S03"}], 1],
            [["cues", 2, "text"], ["cccc"], ["c"]]
        ]);
        let next = doc.with_captions(&records, false, false, None).context("the short way")?;
        exactly(&next, &doc.with_all_records(&records, false)?);
        assert_eq!(next.rows["cue:c"].track, "S01");
        let back = next.with_captions(&records, true, true, None).context("the short way back")?;
        exactly(&back, &next.with_all_records(&records, true)?);
        assert!(back.studio_snapshot()? == doc.studio_snapshot()?);
        Ok(())
    }

    #[test]
    fn the_short_way_keeps_every_lock() -> Result<()> {
        let mut dice = Dice(11);
        let (mut allowed, mut refused) = (0, 0);
        for _ in 0..1_500 {
            let mut project = with_media(project());
            for i in 0..6 {
                project["cues"][i]["speaker_id"] = json!(["S00", "S01", "S02"][dice.roll(3)]);
            }
            for (name, value) in [("locked_speakers", "S01"), ("subtitle_track_locks", "S02"),
                ("subtitle_track_locks", "translation"), ("locked_cue_ids", "a")] {
                if dice.roll(3) == 0 {
                    project["studio_state"][name] = json!([value]);
                }
            }
            project["generation_metadata"]["translations"] = json!({"a":"A","b":"B","c":"C"});
            let light = parse(&serde_json::to_vec(&project)?)?;
            let before = light.studio_snapshot()?;
            let mut after = before.clone();
            change(&mut dice, &mut after);
            if dice.roll(3) == 0 {
                after["generation_metadata"]["translations"]["b"] = json!("X");
            }
            let mut records = Vec::new();
            differences(&before, &after, &mut Vec::new(), &mut records);
            let records = Value::Array(records);
            let check = |a: &Value, b: &Value| crate::studio::validate_locks(a, b);
            let short = light.with_captions(&records, false, false, Some(&check));
            let mut next = before.clone();
            apply_studio_delta(&mut next, &records, false, false)?;
            let verdict = check(&before, &next);
            allowed += usize::from(short.is_some());
            refused += usize::from(verdict.is_err());
            assert!(short.is_none() || verdict.is_ok(), "{records} {:?}", verdict.err());
        }
        assert!(allowed > 300 && refused > 100, "{allowed} {refused}");
        Ok(())
    }

    #[test]
    #[ignore = "set TWOBYTE_BENCH_PROJECT to a JSON project"]
    fn cost_of_one_caption() -> Result<()> {
        let raw = std::fs::read(std::env::var("TWOBYTE_BENCH_PROJECT")?)?;
        let mut doc = parse(&raw)?;
        for i in 0..8 {
            if i > 3 {
                let start = doc.rows[&doc.cue_keys()[2]].start;
                let cmd = json!({"op":"ripple","start":start,"end":start + 40 * i as i64});
                let delta = crate::edit::prepare(&doc, &cmd)?;
                crate::history::History::default().commit(&mut doc, delta)?;
            }
            let key = &doc.cue_keys()[7 + i];
            let end = doc.rows[key].end;
            let records = json!([[["cues", 7 + i, "end_ms"], [end], [end - 1]]]);
            let clock = std::time::Instant::now();
            let mut touched = Touched::by(&records);
            let root = doc.light_snapshot(&mut touched)?;
            let snapshot = clock.elapsed();
            let mut next = root.clone();
            apply_studio_delta(&mut next, &records, false, true)?;
            let changed = clock.elapsed();
            let new = Document::from_light(next, &doc, &touched)?;
            let read = clock.elapsed();
            let few = std::time::Instant::now();
            let short = doc.with_captions(&records, false, false, Some(&|_, _| Ok(()))).context("the short way")?;
            let short_took = few.elapsed();
            exactly(&short, &new);
            let clock2 = std::time::Instant::now();
            drop(std::mem::replace(&mut doc, new));
            drop(root);
            eprintln!("snapshot {snapshot:?} changed {changed:?} read {read:?} dropped {:?}; a few {short_took:?}", clock2.elapsed());
        }
        Ok(())
    }

    #[test]
    #[ignore = "set TWOBYTE_BENCH_PROJECT to a JSON project"]
    fn real_project() -> Result<()> {
        let raw = std::fs::read(std::env::var("TWOBYTE_BENCH_PROJECT")?)?;
        walk(&serde_json::from_slice(&raw)?, 7, 12)?;
        Ok(())
    }
}
