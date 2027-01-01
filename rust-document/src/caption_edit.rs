//! An edit of a few captions. The other captions and, if nothing of it changed, the media are
//! taken over as they stand instead of being written out and read again: that cost 45 ms for
//! 2,000 captions and 1,000 clips, for every nudge, cut and join.
use super::{shared::Sequence, *};

/// A caption that is read again has no place in the version before.
const READ: u32 = u32::MAX;

/// What `read_fields` takes over from the version before.
pub(super) struct Kept<'a> {
    before: &'a Document,
    in_time: bool,
    /// The captions that are read again, by their old key.
    again: Vec<&'a Arc<str>>,
    /// Every caption after the edit, by its rank before it, or `READ`.
    order: Vec<u32>,
    /// Captions that were in the file, or before the edit, and are gone.
    gone: Vec<&'a Arc<str>>,
    pub(super) media: bool,
    /// The clips and sounds after a ripple.
    lanes: Option<Lanes<'a>>,
}

struct Lanes<'a> {
    /// In their new order, where that is not the order of before.
    order: Option<Vec<&'a Arc<str>>>,
    /// The few that are more than moved.
    again: Vec<(&'a Arc<str>, Value)>,
    gone: Vec<&'a Arc<str>>,
    /// The sequence notes something else of them now.
    listed: bool,
}

impl Kept<'_> {
    fn key(&self, rank: u32) -> Option<&Arc<str>> {
        (rank != READ).then(|| &self.before.cue_keys()[rank as usize])
    }

    pub(super) fn add_speakers(&self, speakers: &mut HashSet<String>) {
        let mut left: HashSet<&str> = self
            .before
            .tracks
            .values()
            .filter(|t| t.kind == "cue" && !speakers.contains(&t.id))
            .map(|t| t.id.as_str())
            .collect();
        for key in self.order.iter().filter_map(|&rank| self.key(rank)) {
            if left.is_empty() {
                break;
            }
            let row = &self.before.rows[key];
            if left.remove(row.track.as_str()) {
                speakers.insert(row.track.clone());
            }
        }
    }

    /// `doc` holds the captions that were read again.
    pub(super) fn add_captions(&self, doc: &mut Document) -> Result<()> {
        let listed = std::mem::take(&mut doc.cue_order);
        let mut read = listed.iter();
        let before = self.before.cue_keys();
        let mut keys = Vec::with_capacity(self.order.len());
        for &rank in &self.order {
            keys.push(match self.key(rank) {
                Some(key) => key,
                None => read.next().context("missing caption")?,
            });
        }
        ensure!(read.next().is_none(), "caption without a place");
        let same = keys.len() == before.len()
            && (0u32..).zip(&self.order).all(|(i, &rank)| rank == i || keys[i as usize] == &before[i as usize]);
        doc.cue_order = if same { before.clone() } else { Arc::new(keys.into_iter().cloned().collect()) };

        let mut rows = self.before.rows.clone();
        for key in &self.again {
            rows.remove(key);
        }
        if !self.media {
            rows.retain(|_, row| row.kind == "cue");
        }
        for (key, row) in std::mem::take(&mut doc.rows).iter() {
            ensure!(!rows.contains_key(key), "duplicate {key}");
            rows.insert(key.clone(), row.clone());
        }
        doc.rows = rows;

        // What the first writer of the file left out. A version that says the same keeps the same list.
        let mut missing = self.before.missing.clone();
        for key in self.again.iter().chain(&self.gone) {
            if missing.get(key) != doc.missing.get(key) {
                Arc::make_mut(&mut missing).remove(key);
            }
        }
        if !self.media {
            Arc::make_mut(&mut missing).retain(|key, _| key.is_empty() || key.starts_with("cue:"));
        }
        for (key, names) in doc.missing.iter() {
            if missing.get(key) != Some(names) {
                Arc::make_mut(&mut missing).insert(key.clone(), names.clone());
            }
        }
        doc.missing = missing;

        // Captions sorted by time stay that way between the ones that were read again.
        let in_time = self.in_time;
        let place = |i: usize| caption_place(&doc.rows[&doc.cue_order[i]]);
        doc.cues_beside_time = (1..self.order.len()).any(|i| {
            (!in_time || self.order[i] == READ || self.order[i - 1] == READ) && place(i - 1) > place(i)
        });
        Ok(())
    }

    /// The rows are in `doc` by now.
    pub(super) fn add_media(&mut self, doc: &mut Document) -> Result<()> {
        if !self.media {
            return Ok(());
        }
        let before = self.before;
        doc.media_order = before.media_order.clone();
        if let Some(lanes) = &mut self.lanes {
            let again = std::mem::take(&mut lanes.again);
            for key in again.iter().map(|(key, _)| key).chain(&lanes.gone) {
                if doc.missing.contains_key(key) {
                    Arc::make_mut(&mut doc.missing).remove(key);
                }
                doc.rows.remove(key);
            }
            for (key, json) in again {
                let row = &before.rows[key];
                doc.insert_row(json, &row.kind, &row.track)?;
            }
            doc.media_order = match lanes.order.take() {
                Some(order) => Arc::new(order.into_iter().cloned().collect()),
                None => before.media_order.clone(),
            };
        }
        let media = |t: &(&String, &Arc<Track>)| t.1.kind != "cue";
        doc.tracks.extend(
            before
                .tracks
                .iter()
                .filter(media)
                .map(|(key, track)| (key.clone(), track.clone())),
        );
        doc.track_order = before.track_order.clone();
        doc.sources = before.sources.clone();
        doc.offline = before.offline.clone();
        doc.audio_owner = before.audio_owner.clone();
        doc.imported_v1_lock = before.imported_v1_lock;
        doc.sequence_issue.clone_from(&before.sequence_issue);
        doc.aligned_media = before.aligned_media.clone();
        Ok(())
    }
}

/// Entries an edit of captions leaves alone; they are put back whole.
const ASIDE: [&str; 2] = ["media_pool", "av_track_groups"];

/// What `validate_locks` compares, apart from the captions and the tracks.
const LOCKS: [&str; 3] = ["locked_speakers", "subtitle_track_locks", "locked_cue_ids"];

/// The locks, and what they protect, before the edit.
fn protected(root: &Value) -> Value {
    let mut out = json!({"studio_state":{},"generation_metadata":{}});
    for key in ["cues", "video_tracks", "audio_tracks"] {
        if let Some(value) = root.get(key) {
            out[key] = value.clone();
        }
    }
    for key in LOCKS {
        if let Some(value) = root["studio_state"].get(key) {
            out["studio_state"][key] = value.clone();
        }
    }
    // A single protected row does not require a copy of the entire translation
    // history. The translation-only layer already takes the full path.
    for cue in root["cues"].as_array().into_iter().flatten() {
        if crate::studio::locked(root, cue) && let Some(id) = cue["id"].as_str() {
            for (group, name) in [("generation_metadata", "translations"), ("studio_state", "manual_caption_text")] {
                if let Some(value) = root[group][name].get(id) {
                    out[group][name][id] = value.clone();
                }
            }
            if let Some(record) = crate::studio::translation_record(root, id) {
                out["generation_metadata"]["translation_records"]["records"][id] = record.clone();
            }
        }
    }
    out
}

#[cfg(test)]
thread_local! {
    static LONG_WAY: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
    static SHORT_EDITS: std::cell::Cell<u64> = const { std::cell::Cell::new(0) };
    static RECEIPTS_WRITTEN: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
    static ROWS_READ: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}

#[cfg(test)]
pub(super) fn count_row() {
    ROWS_READ.set(ROWS_READ.get() + 1);
}

/// How many captions and clips on this thread were read from their written form.
#[cfg(test)]
pub(crate) fn rows_read() -> usize {
    ROWS_READ.get()
}

/// `run` with every edit written out and read again as a whole.
#[cfg(test)]
pub(crate) fn long_way<T>(run: impl FnOnce() -> T) -> T {
    LONG_WAY.set(true);
    let result = run();
    LONG_WAY.set(false);
    result
}

/// How many edits on this thread read a few captions only.
#[cfg(test)]
pub(crate) fn short_edits() -> u64 {
    SHORT_EDITS.get()
}

pub(super) type Changed<'a> = (&'a Arc<str>, Option<&'a Arc<Row>>, Option<&'a Arc<Row>>);

fn is_media(change: &Changed) -> bool {
    change.1.or(change.2).is_some_and(|r| r.kind != "cue")
}

type Check<'a> = &'a dyn Fn(&Value, &Value) -> Result<()>;

#[cfg(test)]
pub(super) fn count_receipt() {
    RECEIPTS_WRITTEN.set(RECEIPTS_WRITTEN.get() + 1);
}

/// How many word clocks of moved captions on this thread were worked out.
#[cfg(test)]
pub(crate) fn receipts_written() -> usize {
    RECEIPTS_WRITTEN.get()
}

/// Where a record names a caption.
enum Place {
    /// `["cues", rank, ..]`
    Rank,
    /// A row of a list put in or taken out at this rank.
    Splice,
    /// This row of a change of speakers.
    Speaker(usize),
}

/// Large batches are eligible for a constant rank map only if they never
/// insert, remove or reorder captions. Unknown shapes use the full planner.
fn fixed_batch(entries: &[Value]) -> bool {
    let mut texts = HashSet::new();
    let mut records = HashSet::new();
    for entry in entries {
        let Some(path) = entry[0].as_array() else { return false };
        let field = |i: usize| path.get(i).and_then(Value::as_str);
        let ordinary = entry.as_array().is_some_and(|row| row.len() == 3);
        match (field(0), field(1), field(2), path.len()) {
            (Some("cues"), _, Some("text"), 3)
            | (Some("cues"), _, Some("appearance_override"), 3..) if ordinary && path[1].is_u64() => {}
            (Some("generation_metadata"), Some("translations"), Some(key), 3) if ordinary => {
                if !texts.insert(key) || entry[1] == entry[2] {
                    return false;
                }
            }
            (Some("generation_metadata"), Some("translation_records"), Some("records"), 4) if ordinary => {
                let Some(key) = field(3) else { return false };
                if !records.insert(key) {
                    return false;
                }
            }
            (Some("generation_metadata"), Some("translation_records"), Some("history"), 3)
                if ordinary || entry.as_array().is_some_and(|row| row.len() == 4 && row[3].is_u64()) => {}
            _ => return false,
        }
    }
    // Translation ownership and locks are checked against the rendered text.
    // Do not admit a record-only edit or a different set of caption identities.
    texts == records
}

/// Follow the captions, by their rank before, through the records. `at` is told of every place that names one.
fn follow(
    records: &[Value],
    reverse: bool,
    captions: usize,
    mut at: impl FnMut(&[u32], usize, Place, std::ops::Range<usize>),
) -> Option<Vec<u32>> {
    let mut order: Vec<u32> = (0..u32::try_from(captions).ok()?).collect();
    for i in 0..records.len() {
        let i = if reverse { records.len() - 1 - i } else { i };
        let record = records[i].as_array()?;
        let path = record.first()?.as_array()?;
        if path.first()? != "cues" {
            continue;
        }
        let (old, new) = (record.get(1)?.as_array()?, record.get(2)?.as_array()?);
        let (old, new) = if reverse { (new, old) } else { (old, new) };
        match (path.len(), record.get(3)) {
            (1, Some(start)) if start.is_u64() => {
                let start = usize::try_from(start.as_u64()?).ok()?;
                let stop = start.checked_add(old.len()).filter(|&stop| stop <= order.len())?;
                at(&order, i, Place::Splice, start..stop);
                order.splice(start..stop, std::iter::repeat_n(READ, new.len()));
            }
            (1, Some(kind)) if kind == "speaker_fields_v1" && old.len() == new.len() => {
                for (row, (a, b)) in old.iter().zip(new).enumerate() {
                    let rank = usize::try_from(a.get(0)?.as_u64()?).ok()?;
                    if rank >= order.len() || b.get(0) != a.get(0) {
                        return None;
                    }
                    at(&order, i, Place::Speaker(row), rank..rank + 1);
                }
            }
            (1, _) => return None,
            _ => {
                let rank = usize::try_from(path[1].as_u64()?).ok()?;
                if rank >= order.len() {
                    return None;
                }
                at(&order, i, Place::Rank, rank..rank + 1);
            }
        }
    }
    Some(order)
}

impl Document {
    /// Nothing of the clips, the sounds and their tracks changed since they were read.
    #[cfg(test)]
    pub(crate) fn media_as_read(&self) -> bool {
        self.lanes_as_read() && !self.rows.changed(&self.base_rows).iter().any(is_media)
    }

    fn lanes_as_read(&self) -> bool {
        self.tracks
            .iter()
            .filter(|(_, t)| t.kind != "cue")
            .all(|(key, t)| self.base_tracks.get(key).is_some_and(|b| Arc::ptr_eq(b, t)))
    }

    /// Clips and sounds after a ripple. None: a track itself changed, or gets its first clip.
    fn moved_media<'a>(&'a self, changed: &[Changed<'a>]) -> Result<Option<Lanes<'a>>> {
        let clipless = |key: &String| self.omitted(&format!("track:{key}"), "clips");
        if !self.lanes_as_read() || self.track_order.iter().any(clipless) {
            return Ok(None);
        }
        let mut again = Vec::new();
        let mut gone = Vec::new();
        for (key, now, was) in changed.iter().filter(|change| is_media(change)) {
            match now {
                None => gone.push(*key),
                Some(row) if !self.only_moved_clip(key, row, *was) => again.push((*key, self.row_json(key, row))),
                Some(_) => (),
            }
        }
        // A cut keeps the clips of a track in their order, unless it made two of one.
        let stays = gone.is_empty()
            && changed.iter().filter(|change| is_media(change)).all(|(_, now, was)| {
                now.zip(*was).is_some_and(|(r, b)| r.track == b.track)
            })
            && self.media_order.windows(2).all(|pair| {
                let (a, b) = (&self.rows[&pair[0]], &self.rows[&pair[1]]);
                (&a.kind, &a.track) != (&b.kind, &b.track) || a.start <= b.start
            });
        let order = if stays { None } else { Some(self.media_in_order()?) };
        let listed = self.sequence_changes_in(changed, &self.tracks).is_some();
        if listed {
            self.check_sequence()?;
            // Nothing may be left to refuse when the list is written, nor anything wrong with it after.
            let primary = |r: &&Arc<Row>| r.kind == "video" && r.track == "V1";
            ensure!(!self.sources.is_empty() || self.root["media"]["path"].is_string(), "missing sequence media path");
            for (key, row, was) in changed.iter().filter_map(|(key, now, was)| Some((key, now.filter(primary)?, was))) {
                ensure!(
                    was.is_some_and(|b| primary(&b) && b.asset == row.asset)
                        || self.sources.get(&row.asset).is_some_and(|path| !path.trim().is_empty()),
                    "unresolved V1 asset on {key}"
                );
                if let Some(parent) = row.extra.get(PARENT) {
                    crate::ancestry::resolve(&self.rows, self.imported_lineage(), &row.id, parent)?;
                }
            }
        }
        Ok(Some(Lanes { order, again, gone, listed }))
    }

    /// The clips and sounds as `project_media` writes them.
    fn media_in_order(&self) -> Result<Vec<&Arc<str>>> {
        let mut tracks: HashMap<(&str, &str), Vec<(&str, &Row)>> = HashMap::new();
        for (key, row) in self.rows.iter().filter(|(_, r)| r.kind != "cue") {
            tracks
                .entry((&row.kind, &row.track))
                .or_default()
                .push((key, row));
        }
        let mut order = Vec::with_capacity(self.media_order.len());
        for kind in ["video", "audio"] {
            for track in self.track_order.iter().map(|key| &self.tracks[key]).filter(|t| t.kind == kind) {
                let mut list = tracks.remove(&(kind, track.id.as_str())).unwrap_or_default();
                self.stored_order(&mut list);
                order.extend(list.iter().map(|(key, _)| self.rows.get_key_value(key).unwrap().0));
            }
        }
        ensure!(tracks.is_empty(), "clip without a track");
        Ok(order)
    }

    /// The sequence after a cut, for whoever asks first.
    fn sequence_after(&self) -> Arc<Sequence> {
        let before = self.pin_render();
        let sequence = Sequence::new(move || {
            let mut clips: Vec<_> = before
                .rows
                .iter()
                .filter(|(_, r)| r.kind == "video" && r.track == "V1")
                .map(|(key, row)| (&**key, &**row))
                .collect();
            before.stored_order(&mut clips);
            let end = |key: &str, row: &Row| {
                let cell = before.cells(key, row).into_iter().find(|(name, _)| *name == "source_out_ms");
                cell.map_or_else(|| row.extra["source_out_ms"].clone(), |(_, cell)| cell.value())
            };
            let clips: Vec<_> =
                clips.iter().map(|(key, row)| json!({"id":row.id,"source_out_ms":end(key, row)})).collect();
            // The sequence reads only this of the project.
            let mut root = json!({"media":before.root["media"],"video_tracks":[{"id":"V1","clips":clips}]});
            if let Some(sequence) = before.shared.sequence() {
                root["edit_sequence"] = sequence.value().clone();
            }
            before
                .sync_sequence(&mut root, &before.rows, &before.tracks)
                .expect("everything a sequence can refuse was asked before");
            root["edit_sequence"].take()
        });
        let work = sequence.clone();
        crate::beside::run(move || {
            work.value();
        });
        sequence
    }

    /// `only_moved` for a clip or a sound: the same piece of the same file, at another time.
    fn only_moved_clip(&self, key: &str, r: &Row, was: Option<&Arc<Row>>) -> bool {
        let omitted = |name| self.omitted(key, name);
        was.is_some_and(|b| {
            (r.source, r.end - r.start, &r.asset, &r.link, &r.track)
                == (b.source, b.end - b.start, &b.asset, &b.link, &b.track)
                && (r.gain, r.rate) == (b.gain, b.rate)
                && Arc::ptr_eq(&r.extra, &b.extra)
        }) && !omitted("timeline_in_ms")
            && !omitted("timeline_out_ms")
    }

    /// The picture counter of a caption, by its rank.
    pub(crate) fn appearance_generation(&self, rank: usize) -> Option<u64> {
        self.rows[self.cue_keys().get(rank)?].extra["appearance_generation"].as_u64()
    }

    /// A ripple moves thousands of captions. One whose times alone changed needs no reading again.
    fn only_moved(r: &Row, was: Option<&Arc<Row>>) -> bool {
        was.is_some_and(|b| {
            r.caption_trim_ms == 0
                && r.caption_cuts.is_none()
                && !r.manual_text
                && r.caption_words.is_none()
                && r.track == b.track
                && r.text == b.text
                && Arc::ptr_eq(&r.extra, &b.extra)
        })
    }

    /// `records` applied to a few captions. None: this edit needs the whole project written out,
    /// also to say what is wrong with it.
    pub(crate) fn with_captions(
        &self,
        records: &Value,
        reverse: bool,
        past: bool,
        check: Option<Check>,
    ) -> Option<Self> {
        #[cfg(test)]
        if LONG_WAY.get() {
            return None;
        }
        let list = records.as_array()?;
        let part = |record: &'_ Value, i: usize| record[0].get(i).and_then(Value::as_str).map(str::to_owned);
        let mut translated = Vec::new();
        for record in list {
            match part(record, 0)?.as_str() {
                "cues" | "studio_state" | "generation_metadata" | "styles" | "effects" | "speakers"
                | "style_recipes" | "render_settings" | "glossary_ids" | "asr_evidence" | "edit_history"
                | "original_outputs" => (),
                _ => return None,
            }
            // A cleared translation can change its record without a visible text entry.
            // Include its owner in the subset that validate_locks sees.
            match (part(record, 0)?.as_str(), part(record, 1).as_deref()) {
                ("generation_metadata", None | Some("translations"))
                | ("studio_state", None | Some("manual_caption_text")) => translated.push(part(record, 2)),
                ("generation_metadata", Some("translation_records")) => {
                    let key = part(record, 2);
                    if key.as_deref() == Some("records") {
                        translated.push(part(record, 3));
                    } else {
                        translated.push(key);
                    }
                }
                _ => (),
            }
        }
        let wide = list.len() > 2_000;
        if self.missing.get("").is_some_and(|names| !names.is_empty())
            || wide && !fixed_batch(list)
        {
            return None;
        }
        let state = &self.root["studio_state"];
        let locks = check.is_some()
            && (self.tracks.values().any(|t| t.kind == "cue" && t.locked)
                || LOCKS
                .iter()
                .any(|name| state[*name].as_array().is_some_and(|ids| !ids.is_empty())));
        if locks && (translation_locked(state) || translated.contains(&None)) {
            return None;
        }

        let changed = self.rows.changed(&self.base_rows);
        let mut first: QuickSet<&str> = changed
            .iter()
            .filter(|change| !is_media(change))
            .filter_map(|(key, now, was)| now.filter(|row| !Self::only_moved(row, *was)).map(|_| &***key))
            .collect();
        if locks {
            first.extend(translated.iter().flatten().filter_map(|id| {
                let (key, _) = self.rows.get_key_value(&format!("cue:{id}"))?;
                Some(&**key)
            }));
        }
        let keys = self.cue_keys.get_or_init(|| self.order_after(&changed));
        let mut again: Vec<bool> = keys.iter().map(|key| first.contains(&**key)).collect();
        follow(list, reverse, keys.len(), |order, _, _, ranks| {
            for &rank in order[ranks].iter().filter(|&&rank| rank != READ) {
                again[rank as usize] = true;
            }
        })?;
        let count = again.iter().filter(|&&read| read).count();
        if count > 64 && count * 2 > keys.len() {
            return None;
        }
        // The same records on the captions that are written out: their places among themselves.
        let written = |rank: u32| rank == READ || again[rank as usize];
        let mut delta = list.clone();
        // Recounting every preceding rank for every field would be quadratic.
        // The first pass already validated ranks and marked every row we need,
        // including translated owners on locked projects and pending changes.
        let dense_ranks: Option<Vec<usize>> = wide.then(|| {
            let mut seen = 0;
            again.iter().map(|&keep| {
                let rank = seen;
                seen += usize::from(keep);
                rank
            }).collect()
        });
        let mut order = follow(list, reverse, keys.len(), |order, i, place, ranks| {
            let rank = json!(match &dense_ranks {
                Some(dense) => dense[ranks.start],
                None => order[..ranks.start].iter().filter(|&&rank| written(rank)).count(),
            });
            match place {
                Place::Rank => delta[i][0][1] = rank,
                Place::Splice => delta[i][3] = rank,
                Place::Speaker(row) => {
                    delta[i][1][row][0] = rank.clone();
                    delta[i][2][row][0] = rank;
                }
            }
        })?;
        for rank in &mut order {
            if written(*rank) {
                *rank = READ;
            }
        }
        let again = keys.iter().zip(&again).filter(|(_, read)| **read).map(|(key, _)| key).collect();
        let doc = self.read_captions(Value::Array(delta), records, &changed, again, order, reverse, past, check);
        #[cfg(test)]
        SHORT_EDITS.set(SHORT_EDITS.get() + u64::from(doc.is_ok()));
        doc.ok()
    }

    #[allow(clippy::too_many_arguments)]
    fn read_captions(
        &self,
        delta: Value,
        records: &Value,
        changed: &[Changed],
        again: Vec<&Arc<str>>,
        order: Vec<u32>,
        reverse: bool,
        past: bool,
        check: Option<Check>,
    ) -> Result<Self> {
        let moved = changed.iter().any(is_media) || !self.lanes_as_read();
        let lanes = if moved { self.moved_media(changed)? } else { None };
        let media = !moved || lanes.is_some();
        let gone: Vec<_> = changed
            .iter()
            .filter(|change| !is_media(change) && change.1.is_none())
            .map(|(key, ..)| *key)
            .collect();

        let mut touched = Touched::by(records);
        if !media {
            touched.sequence();
        }
        if !gone.is_empty() {
            touched.translations();
        }
        let read: QuickSet<&str> = again.iter().map(|key| &***key).collect();
        let mut clocks = Vec::new();
        let mut beside = Vec::new();
        for (key, now, was) in changed.iter().filter(|change| !is_media(change)) {
            match (now, was) {
                (Some(r), Some(base)) if !read.contains(&***key) => {
                    // Thousands of moved captions: their word clocks need no way through the project.
                    if (r.start, r.end) == (base.start, base.end) {
                        continue;
                    }
                    if touched.receipt(&r.id) {
                        beside.push((*key, *r));
                    } else {
                        clocks.extend(self.shared.moved_receipt(base, r)?);
                    }
                }
                (Some(r), _) => {
                    if self.clocks_changed(r, *was) {
                        touched.add_receipt(&r.id);
                    }
                }
                (None, Some(base)) => touched.add_receipt(&base.id),
                (None, None) => (),
            }
        }

        let mut root = Object::new();
        for (key, value) in self.root.as_object().context("invalid project")? {
            if !media || !ASIDE.contains(&key.as_str()) {
                root.insert(key.clone(), value.clone());
            }
        }
        let mut root = Value::Object(root);
        self.shared.thaw(&mut root, &touched);
        self.forget_deleted_in(changed, &mut root);
        for (key, row) in beside {
            self.project_caption(key, row, &mut root)?;
        }
        let mut cues = Vec::with_capacity(again.len());
        for key in &again {
            let row = &self.rows[key];
            ensure!(row.extra.is_object(), "invalid row metadata for {key}");
            self.project_caption(key, row, &mut root)?;
            cues.push(self.row_json(key, row));
        }
        root["cues"] = Value::Array(cues);
        if media {
            self.project_speakers(&self.tracks, &mut root)?;
        } else {
            let mut grouped = HashMap::<String, Vec<(&str, &Row)>>::new();
            for (key, row) in self.rows.iter().filter(|(_, r)| r.kind != "cue") {
                let track = format!("{}:{}", row.kind, row.track);
                ensure!(row.extra.is_object(), "invalid row metadata for {key}");
                ensure!(self.tracks.contains_key(&track), "unknown track for {key}");
                grouped.entry(track).or_default().push((key, row));
            }
            root = self.project_media(&self.rows, &self.tracks, grouped, root)?;
        }
        let before = check.map(|check| (check, protected(&root)));
        apply_studio_delta(&mut root, &delta, reverse, past)?;
        if let Some((check, before)) = before {
            check(&before, &root)?;
        }
        let listed = lanes.as_ref().is_some_and(|lanes| lanes.listed);
        // Whoever was read again had its clocks looked at, or gets a new place to count them from.
        let mut counted: std::collections::BTreeSet<String> = root["cues"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|cue| cue["id"].as_str().map(str::to_owned))
            .collect();
        let kept = Kept {
            before: self,
            in_time: !self.cues_beside_time || changed.iter().any(|(_, now, was)| {
                now.is_some_and(|r| r.kind == "cue" && was.is_none_or(|b| caption_geometry(b) != caption_geometry(r)))
            }),
            again,
            order,
            gone,
            media,
            lanes,
        };
        let mut doc = read_fields(root, None, Some(kept))?;
        if media {
            let root = Arc::make_mut(&mut doc.root).as_object_mut().context("invalid project")?;
            for key in ASIDE {
                if let Some(value) = self.root.get(key) {
                    root.insert(key.to_owned(), value.clone());
                }
            }
        }
        doc.shared.adopt(&self.shared, &touched);
        doc.shared.replace_receipts(clocks);
        if listed {
            // Written from clips that were asked about before, so there is nothing wrong with it.
            doc.shared.set_sequence(self.sequence_after());
        }
        doc.journal.clone_from(&self.journal);
        doc.safe_caption_origin = if touched.receipt("") {
            doc.caption_origin_limit()
        } else {
            counted.extend(touched.receipts().cloned());
            doc.caption_origin_limit_after(self.safe_caption_origin, &counted)
        };
        Ok(doc)
    }
}


#[cfg(test)]
mod batch_edit_tests {
    use super::*;

    fn fixture() -> Result<(Document, Value)> {
        make_fixture(3200)
    }

    fn make_fixture(count: usize) -> Result<(Document, Value)> {
        let mut cues = Vec::new();
        let mut texts = Object::new();
        let mut records = Object::new();
        let mut delta = Vec::new();
        for i in 0..count {
            let id = format!("s{i:04}");
            let old = json!({"text":"before", "origin":"ai", "target":"en"});
            let new = json!({"text":"after", "origin":"manual", "target":"en",
                "previous":[{"text":"before"}]});
            cues.push(json!({"id":id,"start_ms":i*1000,"end_ms":i*1000+800,
                "speaker_id":format!("S{}", i%5),"text":"雷文","original_text":"雷文",
                "appearance_override":{},"evidence_refs":["original"]}));
            texts.insert(id.clone(), json!("before"));
            records.insert(id.clone(), old.clone());
            if i % 4 == 0 {
                delta.push(json!([["cues",i,"text"],["雷文"],["瑞文"]]));
                delta.push(json!([["cues",i,"appearance_override","text_alignment"],[],
                    [{"text":"瑞文","status":"needs_alignment"}]]));
                delta.push(json!([["generation_metadata","translations",id],["before"],["after"]]));
                delta.push(json!([["generation_metadata","translation_records","records",id],[old],[new]]));
            }
        }
        delta.push(json!([["generation_metadata","translation_records","history"],[],[{"kind":"manual_batch"}],0]));
        let book = json!({"media":{"path":"synthetic.mov"},"schema_version":1,"cues":cues,
            "generation_metadata":{"translations":texts,
                "translation_records":{"version":1,"target":"en","history":[],"records":records}},
            "video_tracks":[],"audio_tracks":[],"asr_evidence":{"original":{"words":["雷文"]}},
            "studio_state":{"locked_cue_ids":["s0001"],"manual_caption_text":{"s0001":"雷文"}}});
        Ok((parse(&serde_json::to_vec(&book)?)?, Value::Array(delta)))
    }

    #[test]
    fn fixed_caption_batch_matches_full_document_both_directions() -> Result<()> {
        let (doc, delta) = fixture()?;
        let check = |a: &Value, b: &Value| crate::studio::validate_locks(a, b);
        let original = doc.studio_snapshot()?;
        let edited = doc.with_captions(&delta, false, false, Some(&check)).context("expected sparse projection")?;
        let mut full = original.clone();
        apply_studio_delta(&mut full, &delta, false, false)?;
        assert_eq!(edited.studio_snapshot()?, full);
        let restored = edited.with_captions(&delta, true, true, None).context("expected inverse")?;
        assert_eq!(restored.studio_snapshot()?, original);
        let again = restored.with_captions(&delta, false, true, None).context("expected redo")?;
        assert_eq!(again.studio_snapshot()?, full);
        assert_eq!(doc.studio_snapshot()?, original);
        Ok(())
    }

    #[test]
    fn wide_unordered_edits_and_translations_keep_previous_changes() -> Result<()> {
        let (doc, edits) = make_fixture(4400)?;
        let check = |a: &Value, b: &Value| crate::studio::validate_locks(a, b);
        let prior = json!([
            [["cues",2,"text"], ["雷文"], ["手改"]],
            [["generation_metadata","translation_records","history"],[],[{"kind":"before"}],0]
        ]);
        let base = doc.with_captions(&prior, false, false, Some(&check)).context("earlier edit")?;
        let original = base.studio_snapshot()?;
        for translations_only in [false, true] {
            let mut rows: Vec<_> = edits.as_array().unwrap().iter().rev()
                .filter(|r| !translations_only || r[0][0] == "generation_metadata")
                .cloned().collect();
            if !translations_only {
                rows.push(json!([["cues",0,"text"], ["瑞文"], ["重写"]]));
            }
            assert!(rows.len() > 2000);
            let delta = Value::Array(rows);
            let edited = base.with_captions(&delta, false, false, Some(&check)).context("narrow edit")?;
            let mut full = original.clone();
            apply_studio_delta(&mut full, &delta, false, false)?;
            assert_eq!(edited.studio_snapshot()?, full);
            assert_eq!(full["cues"][2]["text"], "手改");
            let restored = edited.with_captions(&delta, true, true, None).context("inverse order")?;
            assert_eq!(restored.studio_snapshot()?, original);
        }
        Ok(())
    }

    #[test]
    fn long_batches_do_not_admit_locked_or_stale_rows_or_structural_changes() -> Result<()> {
        let (doc, mut delta) = fixture()?;
        let before = doc.studio_snapshot()?;
        let check = |a: &Value, b: &Value| crate::studio::validate_locks(a, b);
        let n = delta.as_array().unwrap().len();
        for extra in [
            json!([["cues",1,"text"],["雷文"],["locked"]]),
            json!([["generation_metadata","translations","s0001"],["before"],["locked"]]),
            json!([["generation_metadata","translation_records","records","s0001"],
                [{"text":"before","origin":"ai","target":"en"}],[{"text":"locked"}]]),
            json!([["cues",3199,"text"],["stale"],["new"]]),
            json!([["cues",3200,"text"],["雷文"],["out of bounds"]]),
            json!([["cues",5,"end_ms"],[5800],[5700]]),
            json!([["cues"],[],[],12]),
        ] {
            delta.as_array_mut().unwrap().truncate(n);
            delta.as_array_mut().unwrap().push(extra);
            assert!(doc.with_captions(&delta, false, false, Some(&check)).is_none());
        }
        delta.as_array_mut().unwrap().truncate(n);
        delta.as_array_mut().unwrap().extend([
            json!([["generation_metadata","translations","s0001"],["before"],["locked"]]),
            json!([["generation_metadata","translation_records","records","s0001"],
                [{"text":"before","origin":"ai","target":"en"}],[{"text":"locked"}]]),
        ]);
        assert!(fixed_batch(delta.as_array().unwrap()));
        assert!(doc.with_captions(&delta, false, false, Some(&check)).is_none());
        assert_eq!(doc.studio_snapshot()?, before);
        Ok(())
    }
}
