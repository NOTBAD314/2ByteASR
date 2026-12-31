//! The stored form of `project_into`, written straight to JSON bytes.
//!
//! A save needs the bytes and their checksum, never a second tree of the
//! document. Field order, number spelling and omissions must stay identical to
//! the tree projection: the tests below compare the two byte for byte.
use super::*;
use std::sync::Weak;

pub(crate) const CUE_BLOCK: usize = 128;

pub(crate) struct Block {
    pub digest: String,
    pub raw: usize,
    pub rows: usize,
    pub packed: Arc<Vec<u8>>,
}

pub(crate) struct Stored {
    pub projection: Value,
    pub cues: Vec<Arc<Block>>,
    /// Absent when the caller already holds the packed form of this media.
    pub media: Option<[(&'static str, Vec<u8>); 3]>,
}

/// Each caption, and whether the file names its speaker.
type CachedBlock = (Vec<(Weak<Row>, bool)>, Arc<Block>);

/// Encoded caption blocks of the last ticket. A block is reused only when
/// every row is the same allocation.
#[derive(Default)]
pub(crate) struct CueCache {
    blocks: Vec<CachedBlock>,
}

pub(super) enum Cell<'a> {
    Int(i64),
    Float(f64),
    Flag(bool),
    Text(&'a str),
    Json(&'a Value),
    Raw(&'a [u8]),
}

impl Cell<'_> {
    pub(super) fn value(&self) -> Value {
        match self {
            Cell::Int(v) => json!(v),
            Cell::Float(v) => json!(v),
            Cell::Flag(v) => json!(v),
            Cell::Text(v) => json!(v),
            Cell::Json(v) => (*v).clone(),
            Cell::Raw(_) => unreachable!("raw bytes have no tree form"),
        }
    }
    fn write(&self, out: &mut Vec<u8>) -> Result<()> {
        match self {
            // Finite floats use the tree's own spelling; json!() maps the rest to null.
            Cell::Int(v) => serde_json::to_writer(out, v)?,
            Cell::Float(v) => serde_json::to_writer(out, v)?,
            Cell::Flag(v) => serde_json::to_writer(out, v)?,
            Cell::Text(v) => serde_json::to_writer(out, v)?,
            Cell::Json(v) => serde_json::to_writer(out, v)?,
            Cell::Raw(v) => out.extend_from_slice(v),
        }
        Ok(())
    }
}

/// One JSON object: `fields` in sorted order with `cells` replacing or joining them.
fn write_object(
    fields: &Object,
    skip: Option<&str>,
    cells: &mut [(&str, Cell)],
    out: &mut Vec<u8>,
) -> Result<()> {
    cells.sort_unstable_by_key(|(name, _)| *name);
    let mut own = fields
        .iter()
        .filter(|(name, _)| Some(name.as_str()) != skip)
        .peekable();
    let mut cells = cells.iter().peekable();
    out.push(b'{');
    let mut first = true;
    loop {
        let (name, cell) = match (own.peek(), cells.peek()) {
            (None, None) => break,
            (Some((a, _)), Some((b, _))) if a.as_str() == *b => {
                own.next();
                let (name, cell) = cells.next().unwrap();
                (*name, cell)
            }
            (Some((a, _)), Some((b, _))) if a.as_str() > *b => {
                let (name, cell) = cells.next().unwrap();
                (*name, cell)
            }
            (None, Some(_)) => {
                let (name, cell) = cells.next().unwrap();
                (*name, cell)
            }
            _ => {
                let (name, value) = own.next().unwrap();
                if !first {
                    out.push(b',');
                }
                first = false;
                serde_json::to_writer(&mut *out, name)?;
                out.push(b':');
                serde_json::to_writer(&mut *out, value)?;
                continue;
            }
        };
        if !first {
            out.push(b',');
        }
        first = false;
        serde_json::to_writer(&mut *out, name)?;
        out.push(b':');
        cell.write(out)?;
    }
    out.push(b'}');
    Ok(())
}

pub(crate) fn pack(raw: &[u8]) -> Result<(String, Vec<u8>)> {
    use flate2::{Compression, write::ZlibEncoder};
    use sha2::{Digest, Sha256};
    use std::io::Write;
    let mut encoder = ZlibEncoder::new(Vec::new(), Compression::fast());
    encoder.write_all(raw)?;
    Ok((format!("{:x}", Sha256::digest(raw)), encoder.finish()?))
}

impl Document {
    pub(super) fn cells<'a>(&self, key: &str, r: &'a Row) -> Vec<(&'static str, Cell<'a>)> {
        let mut out = Vec::with_capacity(10);
        out.push(("id", Cell::Text(&r.id)));
        let old = self.base_rows.get(key);
        let omitted = self.missing.get(key);
        let put = |k: &str, nondefault: bool| nondefault || omitted.is_none_or(|a| !a.contains(&k));
        if r.kind == "cue" {
            out.push(("text", Cell::Text(&r.text)));
            out.push(("start_ms", Cell::Int(r.start)));
            out.push(("end_ms", Cell::Int(r.end)));
            if put("speaker_id", r.track != "S00") {
                out.push(("speaker_id", Cell::Text(&r.track)));
            }
            return out;
        }
        out.push(("asset_id", Cell::Text(&r.asset)));
        if put("source_in_ms", r.source != 0) {
            out.push(("source_in_ms", Cell::Int(r.source)));
        }
        if put("timeline_in_ms", r.start != 0) {
            out.push(("timeline_in_ms", Cell::Int(r.start)));
        }
        if put("timeline_out_ms", old.is_none_or(|a| a.end != r.end)) {
            out.push(("timeline_out_ms", Cell::Int(r.end)));
        }
        if put("playback_rate", r.rate != 1.) {
            out.push(("playback_rate", Cell::Float(r.rate)));
        }
        if old.is_none_or(|a| {
            a.source != r.source || a.end - a.start != r.end - r.start || r.rate != a.rate
        }) {
            let length = ((r.end - r.start) as f64 * r.rate).round_ties_even() as i64;
            out.push(("source_out_ms", Cell::Int(r.source.saturating_add(length))));
        }
        if r.kind == "audio" {
            if put("linked_video_clip_id", !r.link.is_empty()) {
                out.push(("linked_video_clip_id", Cell::Text(&r.link)));
            }
            if put("gain_db", r.gain != 0.) {
                out.push(("gain_db", Cell::Float(r.gain)));
            }
        }
        out
    }

    fn write_rows(&self, rows: &[(&str, &Row)], out: &mut Vec<u8>) -> Result<()> {
        out.push(b'[');
        for (i, (key, row)) in rows.iter().enumerate() {
            if i > 0 {
                out.push(b',');
            }
            let extra = row.extra.as_object().context("invalid row metadata")?;
            write_object(extra, Some(PARENT), &mut self.cells(key, row), out)?;
        }
        out.push(b']');
        Ok(())
    }

    fn cue_blocks(&self, cues: &[(&str, &Row)], cache: &mut CueCache) -> Result<Vec<Arc<Block>>> {
        let mut previous = std::mem::take(&mut cache.blocks).into_iter();
        let mut raw = Vec::new();
        for rows in cues.chunks(CUE_BLOCK) {
            let held: Vec<_> = rows
                .iter()
                .map(|(key, _)| (Arc::downgrade(&self.rows[*key]), self.omitted(key, "speaker_id")))
                .collect();
            let old = previous.next().filter(|(before, _)| {
                before.len() == held.len() && before.iter().zip(&held).all(|(a, b)| a.0.ptr_eq(&b.0) && a.1 == b.1)
            });
            let block = match old {
                Some((_, block)) => block,
                None => {
                    raw.clear();
                    self.write_rows(rows, &mut raw)?;
                    let (digest, packed) = pack(&raw)?;
                    Arc::new(Block {
                        digest,
                        raw: raw.len(),
                        rows: rows.len(),
                        packed: Arc::new(packed),
                    })
                }
            };
            cache.blocks.push((held, block));
        }
        Ok(cache.blocks.iter().map(|(_, b)| b.clone()).collect())
    }

    fn write_tracks(
        &self,
        field: &str,
        grouped: &HashMap<String, Vec<(&str, &Row)>>,
        out: &mut Vec<u8>,
    ) -> Result<()> {
        out.push(b'[');
        let mut first = true;
        for key in self.track_order.iter() {
            let t = &self.tracks[key];
            if (t.kind == "video") != (field == "video_tracks") {
                continue;
            }
            let extra = t
                .extra
                .as_object()
                .with_context(|| format!("invalid track metadata for {key}"))?;
            let shape = format!("track:{key}");
            let clips = grouped.get(key).map_or(&[][..], Vec::as_slice);
            let mut body = Vec::new();
            let mut cells = vec![("id", Cell::Text(&t.id))];
            if !clips.is_empty() || !self.omitted(&shape, "clips") {
                self.write_rows(clips, &mut body)?;
                cells.push(("clips", Cell::Raw(&body)));
            }
            let locked = self.stored_lock(key, t);
            if locked || !self.omitted(&shape, "locked") {
                cells.push(("locked", Cell::Flag(locked)));
            }
            if !t.enabled || !self.omitted(&shape, "enabled") {
                cells.push(("enabled", Cell::Flag(t.enabled)));
            }
            if !first {
                out.push(b',');
            }
            first = false;
            write_object(extra, None, &mut cells, out)?;
        }
        out.push(b']');
        Ok(())
    }

    /// `sync_sequence` without the tree. `clips` are the V1 clips in stored order.
    fn write_sequence(&self, clips: &[(&str, &Row)], out: &mut Vec<u8>) -> Result<()> {
        let stored = self.entry("", "edit_sequence");
        let Some((moved, lock_changed)) = self.sequence_changes(&self.rows, &self.tracks) else {
            serde_json::to_writer(out, stored.context("missing Studio field")?)?;
            return Ok(());
        };
        self.check_sequence()?;
        let empty = Object::new();
        let own = match stored {
            None | Some(Value::Null) => &empty,
            Some(value) => value.as_object().context("invalid record")?,
        };
        let media = &self.root["media"];
        let mut cells: Vec<(&str, Cell)> = Vec::new();
        if lock_changed || !own.contains_key("video_track_locked") {
            cells.push(("video_track_locked", Cell::Flag(self.tracks["video:V1"].locked)));
        }
        let mut body = Vec::new();
        let mut lineage = None;
        if moved || !own.contains_key("segments") {
            let mut old = HashMap::new();
            for segment in stored.map_or(Ok(&[][..]), |v| array(v, "segments"))? {
                let key = required(segment, "id")?;
                ensure!(old.insert(key, segment).is_none(), "duplicate segment");
            }
            body.push(b'[');
            for (i, (key, r)) in clips.iter().enumerate() {
                let id = r.id.as_str();
                let before = old.remove(id);
                let own = before
                    .map(|v| v.as_object().context("invalid record"))
                    .transpose()?
                    .unwrap_or(&empty);
                let mut cells = vec![
                    ("timeline_in_ms", Cell::Int(r.start)),
                    ("timeline_out_ms", Cell::Int(r.end)),
                    ("source_in_ms", Cell::Int(r.source)),
                ];
                if before.is_none() {
                    cells.push(("id", Cell::Text(id)));
                }
                let row_cells = self.cells(key, r);
                cells.push((
                    "source_out_ms",
                    match row_cells.iter().find(|(name, _)| *name == "source_out_ms") {
                        Some((_, Cell::Int(end))) => Cell::Int(*end),
                        _ => Cell::Json(&r.extra["source_out_ms"]),
                    },
                ));
                if !own.contains_key("source_path")
                    || self.base_rows.get(*key).is_some_and(|a| a.asset != r.asset)
                {
                    cells.push((
                        "source_path",
                        if self.sources.is_empty() {
                            Cell::Json(&media["path"])
                        } else {
                            Cell::Text(self.sources.get(&r.asset).context("unresolved V1 asset")?)
                        },
                    ));
                }
                if i > 0 {
                    body.push(b',');
                }
                write_object(own, None, &mut cells, &mut body)?;
                if let Some(parent) = r.extra.get(PARENT) {
                    let kept = lineage.get_or_insert_with(|| {
                        own_or_null(stored.and_then(|v| v.get("segment_lineage")))
                    });
                    kept[id] =
                        crate::ancestry::resolve(&self.rows, self.imported_lineage(), id, parent)?;
                }
            }
            body.push(b']');
            cells.push(("segments", Cell::Raw(&body)));
            if let Some(selected) = own
                .get("selected_segment_id")
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
                && !clips.iter().any(|(_, r)| r.id == selected)
            {
                cells.push(("selected_segment_id", Cell::Text("")));
            }
            if !own.contains_key("version") {
                cells.push(("version", Cell::Int(1)));
            }
            if !own.contains_key("source_path") {
                cells.push(("source_path", Cell::Json(&media["path"])));
            }
            if !own.contains_key("source_duration_ms") {
                cells.push(("source_duration_ms", Cell::Json(&media["duration_ms"])));
            }
            cells.push(("empty_timeline", Cell::Flag(clips.is_empty())));
        }
        if let Some(value) = &lineage {
            cells.push(("segment_lineage", Cell::Json(value)));
        }
        write_object(own, None, &mut cells, out)
    }

    pub(crate) fn stored(
        &self,
        proofs: &mut ProofCache,
        cues: &mut CueCache,
        reuse_media: bool,
    ) -> Result<Stored> {
        let mut proof = proofs.static_fields(self)?;
        self.prove_translations(&mut proof)?;
        let mut projection = self.projected_fields(false);
        let mut grouped = self.project_state(&self.rows, &self.tracks, &mut projection, reuse_media)?;
        self.project_speakers(&self.tracks, &mut projection)?;
        Self::prove_state(&mut projection, &mut proof)?;
        proof["graph"] = self.clip_counts();
        projection["persistence_sha256"] = proof;
        for (track, rows) in grouped.iter_mut() {
            if track == "cues" || !reuse_media {
                self.stored_order(rows);
            }
        }
        let empty = Vec::new();
        let blocks = self.cue_blocks(grouped.get("cues").unwrap_or(&empty), cues)?;
        let media = if reuse_media {
            None
        } else {
            let mut fields = [
                ("video_tracks", Vec::new()),
                ("audio_tracks", Vec::new()),
                ("edit_sequence", Vec::new()),
            ];
            let [video, audio, sequence] = &mut fields;
            self.write_tracks(video.0, &grouped, &mut video.1)?;
            self.write_tracks(audio.0, &grouped, &mut audio.1)?;
            self.write_sequence(grouped.get("video:V1").unwrap_or(&empty), &mut sequence.1)?;
            Some(fields)
        };
        Ok(Stored {
            projection,
            cues: blocks,
            media,
        })
    }

    /// How many clips each track holds, for a reader that never expands them.
    fn clip_counts(&self) -> Value {
        let mut count: HashMap<(&str, &str), usize> = HashMap::new();
        for r in self.rows.values().filter(|r| r.kind != "cue") {
            *count.entry((&r.kind, &r.track)).or_default() += 1;
        }
        let mut out = json!({"video_tracks":{}, "audio_tracks":{}});
        for key in self.track_order.iter() {
            let t = &self.tracks[key];
            let field = if t.kind == "video" { "video_tracks" } else { "audio_tracks" };
            let clips = count.get(&(t.kind.as_str(), t.id.as_str())).copied();
            out[field][&t.id] = json!(clips.unwrap_or(0));
        }
        out
    }

    /// Clips carrying documents beside the project file have to be copied with it.
    pub(crate) fn has_clip_documents(&self) -> bool {
        self.rows.values().any(|r| {
            r.kind == "video"
                && (r.extra["effects"].get("puppet").is_some()
                    || r.extra["effects"]["contentLayer"]["kind"] == "paint")
        })
    }
}

fn own_or_null(value: Option<&Value>) -> Value {
    value.cloned().unwrap_or(Value::Null)
}

#[cfg(test)]
pub(crate) fn check_stored(doc: &Document) -> Result<()> {
    use sha2::{Digest, Sha256};
    use std::io::Read;
    let tree = doc.studio_projection()?;
    let stored = doc.stored(&mut ProofCache::default(), &mut CueCache::default(), false)?;
    for (field, raw) in stored.media.as_ref().unwrap() {
        let want = serde_json::to_vec(&tree[*field])?;
        ensure!(
            raw == &want,
            "{field} differs: {} / {}",
            String::from_utf8_lossy(raw),
            String::from_utf8_lossy(&want)
        );
    }
    let empty = vec![];
    let cues = tree["cues"].as_array().unwrap_or(&empty);
    ensure!(cues.len() == stored.cues.iter().map(|b| b.rows).sum::<usize>());
    for (rows, block) in cues.chunks(CUE_BLOCK).zip(&stored.cues) {
        let mut raw = Vec::new();
        flate2::read::ZlibDecoder::new(&block.packed[..]).read_to_end(&mut raw)?;
        ensure!(raw == serde_json::to_vec(rows)? && raw.len() == block.raw);
        ensure!(block.digest == format!("{:x}", Sha256::digest(&raw)));
    }
    let mut rest = tree;
    for field in ["video_tracks", "audio_tracks", "edit_sequence", "cues"] {
        rest.as_object_mut().unwrap().remove(field);
    }
    let mut kept = stored.projection;
    let counts = kept["persistence_sha256"]
        .as_object_mut()
        .and_then(|proof| proof.remove("graph"))
        .context("missing clip counts")?;
    for (field, raw) in &stored.media.unwrap()[..2] {
        for track in serde_json::from_slice::<Value>(raw)?.as_array().unwrap() {
            let clips = track["clips"].as_array().map_or(0, Vec::len);
            ensure!(counts[*field][track["id"].as_str().unwrap()] == json!(clips));
        }
    }
    ensure!(rest == kept, "fields beside the rows differ");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn long() -> Value {
        let clips = |kind: &str| -> Vec<Value> {
            (0..40)
                .map(|i| {
                    let mut clip = json!({"id":format!("{kind}{i}"),"asset_id":"src","timeline_in_ms":i*1000,
                        "timeline_out_ms":i*1000+1000,"source_in_ms":i*1000,"source_out_ms":i*1000+1000});
                    if kind == "a" {
                        clip["linked_video_clip_id"] = json!(format!("v{i}"));
                        clip["gain_db"] = json!(-1.5 * i as f64);
                    } else if i % 3 == 0 {
                        clip["effects"] = json!({"\u{5b57}\"\n":0.1,"z":[1e16,1e-7,-0.0,1.0]});
                    }
                    clip
                })
                .collect()
        };
        let segments: Vec<_> = clips("v")
            .into_iter()
            .map(|mut v| {
                v["source_path"] = json!("movie.mp4");
                v.as_object_mut().unwrap().remove("asset_id");
                v.as_object_mut().unwrap().remove("effects");
                v
            })
            .collect();
        let cues: Vec<_> = (0..300)
            .map(|i| json!({"id":format!("c{i}"),"speaker_id":if i%2==0 {"S00"} else {"S01"},"start_ms":i*100,
                "end_ms":i*100+90,"text":format!("\u{7b2c} {i} \u{1f430}\t"),"transform":{"x":0.25}}))
            .collect();
        json!({"schema_version":1,"project_id":"p","cues":cues,"speakers":[{"id":"S00"},{"id":"S01"}],
            "media":{"path":"movie.mp4","duration_ms":100000},"media_pool":[{"asset_id":"src","canonical_source":"movie.mp4"}],
            "render_settings":{"_cue_domain":"timeline"},"studio_state":{"primary_video_track_id":"V1"},
            "generation_metadata":{},
            "edit_sequence":{"version":1,"source_path":"movie.mp4","source_duration_ms":100000,
                "selected_segment_id":"v3","video_track_locked":false,"segments":segments},
            "video_tracks":[{"id":"V1","name":"V1","locked":false,"clips":clips("v")}],
            "audio_tracks":[{"id":"A1","name":"A1","linked_video_track_id":"V1","clips":clips("a")}]})
    }

    fn edit(doc: &mut Document, key: &str, change: impl FnOnce(&mut Row)) {
        change(Arc::make_mut(doc.rows.get_mut(key).unwrap()));
    }

    #[test]
    fn stored_bytes_equal_the_tree_after_every_kind_of_change() -> Result<()> {
        let doc = parse(&serde_json::to_vec(&long())?)?;
        check_stored(&doc)?;
        let mut next = doc.clone();
        edit(&mut next, "cue:c7", |r| r.text = "\"new\" \\ \u{2028}".into());
        check_stored(&next)?;
        // A shift reorders by time, a rate changes the source end, a removed
        // selection is cleared, and a split keeps its private parent out.
        for i in 5..40 {
            edit(&mut next, &format!("video:v{i}"), |r| {
                r.start -= 500;
                r.end -= 500;
            });
        }
        edit(&mut next, "video:v6", |r| r.rate = 1.25);
        edit(&mut next, "audio:a6", |r| r.gain = 0.);
        next.rows.remove("video:v3");
        next.rows.remove("cue:c0");
        check_stored(&next)?;
        let mut half = (*next.rows["video:v9"]).clone();
        half.id = "half".into();
        half.start += 300;
        half.source += 300;
        Arc::make_mut(&mut half.extra)[PARENT] = json!("v9");
        next.rows.insert("video:half", Arc::new(half));
        edit(&mut next, "video:v9", |r| r.end = r.start + 300);
        check_stored(&next)?;
        Arc::make_mut(next.tracks.get_mut("video:V1").unwrap()).locked = true;
        Arc::make_mut(next.tracks.get_mut("audio:A1").unwrap()).enabled = false;
        check_stored(&next)?;
        next.rows.retain(|_, r| r.kind != "video");
        check_stored(&next)
    }

    #[test]
    fn only_the_blocks_of_changed_captions_are_encoded_again() -> Result<()> {
        let doc = parse(&serde_json::to_vec(&long())?)?;
        let mut cache = CueCache::default();
        let mut blocks = |doc: &Document| -> Result<Vec<Arc<Block>>> {
            Ok(doc.stored(&mut ProofCache::default(), &mut cache, true)?.cues)
        };
        let first = blocks(&doc)?;
        assert_eq!(first.iter().map(|b| b.rows).collect::<Vec<_>>(), [128, 128, 44]);
        let mut next = doc.clone();
        edit(&mut next, "cue:c130", |r| r.text = "changed".into());
        let second = blocks(&next)?;
        let same: Vec<_> = first.iter().zip(&second).map(|(a, b)| Arc::ptr_eq(a, b)).collect();
        assert_eq!(same, [true, false, true]);
        let undone = blocks(&doc)?;
        assert_eq!(undone[1].digest, first[1].digest);
        // Another import with equal rows never inherits these blocks.
        let other = parse(&serde_json::to_vec(&long())?)?;
        assert!(blocks(&other)?.iter().zip(&undone).all(|(a, b)| !Arc::ptr_eq(a, b)));
        Ok(())
    }
}
