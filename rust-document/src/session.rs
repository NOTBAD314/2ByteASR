#[path = "list_query.rs"]
mod list_query;
use crate::{Document, Row, edit, history::History, store};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::sync::Arc;
use std::{
    collections::HashMap,
    fs::{self, File},
    io::Write,
    path::{Path, PathBuf},
};

#[derive(PartialOrd, Ord, PartialEq, Eq)]
struct Interval(i64, i64, String);

struct Window {
    entries: Vec<Interval>,
    max_ends: Vec<i64>,
}
impl Window {
    fn build(doc: &Document, kind: &str) -> Self {
        let mut entries: Vec<_> = doc
            .rows
            .iter()
            .filter(|(_, r)| r.kind == kind)
            .map(|(k, r)| Interval(r.start, r.end, k.to_string()))
            .collect();
        entries.sort_unstable();
        let mut w = Self {
            entries,
            max_ends: vec![],
        };
        w.reindex(0);
        w
    }
    fn reindex(&mut self, first: usize) {
        self.max_ends.truncate(first);
        let mut end = self.max_ends.last().copied().unwrap_or(0);
        self.max_ends.extend(self.entries[first..].iter().map(|x| {
            end = end.max(x.1);
            end
        }));
    }
    // A rigid ripple preserves the relative order of untouched objects.
    // Reinsert only boundary objects; restore from the authority on Undo.
    fn patch(&mut self, doc: &Document, kind: &str, receipt: &Value) -> bool {
        let ids = receipt["ids"].as_array().unwrap();
        let suffix = !receipt["suffix"].is_null();
        if kind == "audio" && suffix && receipt.get("fixed_audio").is_some() {
            // A single prefix index contains both shifted and stationary
            // intervals. Rebuild this index only, on the next audio read.
            return false;
        }
        let translate = receipt["translate"]
            .as_array()
            .and_then(|v| Some((v.first()?.as_i64()?, v.get(1)?.as_i64()?)));
        if ids.len() > 128 || (!suffix && receipt["shifted"].as_u64().unwrap_or(0) > 128) {
            return false;
        }
        let touched: std::collections::HashSet<_> = ids
            .iter()
            .filter_map(Value::as_str)
            .filter(|k| k.split_once(':').is_some_and(|(ty, _)| ty == kind))
            .collect();
        if touched.is_empty() && !suffix {
            return true;
        }
        let mut first = self.entries.len();
        let mut i = 0;
        self.entries.retain_mut(|x| {
            if touched.contains(x.2.as_str()) {
                first = first.min(i);
                return false;
            }
            if let Some((pivot, by)) = translate {
                if x.0 >= pivot {
                    first = first.min(i);
                    x.0 += by;
                    x.1 += by;
                }
            } else if suffix {
                let r = &doc.rows[&x.2];
                if x.0 != r.start || x.1 != r.end {
                    first = first.min(i);
                    x.0 = r.start;
                    x.1 = r.end;
                }
            }
            i += 1;
            true
        });
        for k in touched {
            if let Some(r) = doc.rows.get(k) {
                let x = Interval(r.start, r.end, k.to_string());
                let pos = self.entries.partition_point(|v| v < &x);
                self.entries.insert(pos, x);
                first = first.min(pos);
            }
        }
        self.reindex(first);
        true
    }
}
type SaveJob = std::thread::JoinHandle<Result<(PathBuf, String, usize, Value)>>;
impl Drop for Session {
    fn drop(&mut self) {
        if let Some(job) = self.render.take() {
            let _ = job.join();
        }
        if self.pending.is_some() {
            let _ = self.finish_save(true);
        }
    }
}
#[path = "subtitle_lookup.rs"]
mod subtitle_lookup;

pub struct Session {
    subtitles: subtitle_lookup::Lookup,
    studio: Option<crate::studio::Studio>,
    evidence: std::sync::Arc<store::Attachments>,
    render: Option<std::thread::JoinHandle<Result<Value>>>,
    original_digest: Option<[u8; 32]>,
    pending: Option<SaveJob>,
    doc: Arc<Document>,
    snapshots: Option<crate::studio_ticket::Writer>,
    history: History,
    path: PathBuf,
    hash: Option<String>,
    saved: usize,
    windows: HashMap<String, Window>,
    guard: Option<File>,
}
fn row(r: &Row) -> Value {
    json!({"id":r.id,"kind":r.kind,"track":r.track,"start":r.start,"end":r.end,
 "text":r.text,"source":r.source,"asset":r.asset,"link":r.link,"rate":r.rate,"gain":r.gain,
 "style_id":r.extra.get("style_id"),"enabled":r.extra.get("enabled").and_then(Value::as_bool).unwrap_or(true)})
}
fn path_of(q: &Value) -> Result<PathBuf> {
    let p = PathBuf::from(q["path"].as_str().context("path required")?);
    ensure!(p.is_absolute(), "absolute path required");
    Ok(p)
}
impl Session {
    pub fn open(path: &Path) -> Result<Self> {
        let path = fs::canonicalize(path)?;
        let mut original_digest = None;
        let (doc, history, hash, guard, evidence) = if store::is_native(&path)? {
            let store::Opened {
                raw,
                events,
                version: hash,
                evidence,
            } = store::open_native(&path)?;
            let mut doc = crate::model::parse(&raw)?;
            drop(raw);
            let history = History::replay(&mut doc, events)?;
            (doc, history, Some(hash), None, evidence)
        } else {
            let mut options = File::options();
            options.read(true);
            #[cfg(windows)]
            {
                use std::os::windows::fs::OpenOptionsExt;
                options.share_mode(1);
            }
            let guard = options.open(&path)?;
            let raw = fs::read(&path)?;
            use sha2::{Digest, Sha256};
            original_digest = Some(Sha256::digest(&raw).into());
            let doc = crate::model::parse(&raw)?;
            let evidence = store::open_evidence(&path, doc.evidence_descriptor())?;
            (doc, History::default(), None, Some(guard), evidence)
        };
        let saved = history.revision();
        Ok(Self {
            studio: None,
            evidence: std::sync::Arc::new(evidence),
            render: None,
            original_digest,
            pending: None,
            doc: Arc::new(doc),
            snapshots: None,
            history,
            path,
            hash,
            guard,
            saved,
            windows: HashMap::new(),
            subtitles: subtitle_lookup::Lookup::new(),
        })
    }
    pub fn revision(&self) -> usize {
        self.studio
            .as_ref()
            .map_or_else(|| self.history.revision(), |s| s.revision)
    }
    fn window(&mut self, q: &Value, page: bool) -> Result<Value> {
        let kind = q["kind"].as_str().unwrap_or("cue");
        ensure!(
            matches!(kind, "cue" | "video" | "audio"),
            "unknown row kind"
        );
        let lane = q["track"].as_str();
        let start = q["start"].as_i64().unwrap_or(0);
        let end = q["end"].as_i64().unwrap_or(i64::MAX);
        let doc = &self.doc;
        if kind == "cue" && let Some(view) = self.subtitles.view(doc, self.studio.as_ref()) {
            let skip = q["offset"].as_u64().unwrap_or_default() as usize;
            let limit = q["limit"].as_u64().unwrap_or(64).min(2048) as usize;
            let rows = if page {
                let offset = if lane.is_none() { skip } else { 0 };
                let items = view.ordered(offset).enumerate()
                    .map(|(i,(key,a,b))| (offset+i,key,a,b));
                subtitle_lookup::rows(doc,items,lane,skip-offset,limit)
            } else {
                subtitle_lookup::rows(doc,view.intersecting(start,end),lane,0,usize::MAX)
            };
            if let Some(rows) = rows {
                return Ok(rows);
            }
            self.subtitles.clear();
        }
        let w = self
            .windows
            .entry(kind.into())
            .or_insert_with(|| Window::build(doc, kind));
        let lo = if page {
            0
        } else {
            w.max_ends.partition_point(|&t| t <= start)
        };
        let hi = if page {
            w.entries.len()
        } else {
            w.entries.partition_point(|r| r.0 < end)
        };
        if hi <= lo || (!page && start >= end) {
            return Ok(json!([]));
        }
        let rows = w.entries[lo..hi]
            .iter()
            .map(|x| &doc.rows[&x.2])
            .enumerate()
            .filter(|(_, r)| (page || r.end > start) && lane.is_none_or(|l| r.track == l));
        let limit = if page {
            q["limit"].as_u64().unwrap_or(64).min(2048) as usize
        } else {
            usize::MAX
        };
        let skip = if page {
            q["offset"].as_u64().unwrap_or_default() as usize
        } else {
            0
        };
        Ok(Value::Array(
            rows.skip(skip)
                .take(limit)
                .map(|(idx, r)| {
                    let mut v = row(r);
                    v["index"] = json!(lo + idx);
                    v
                })
                .collect(),
        ))
    }
    fn start_save(&mut self, q: &Value) -> Result<()> {
        ensure!(self.pending.is_none(), "save in progress");
        let path = if q["path"].is_string() {
            path_of(q)?
        } else {
            self.path.clone()
        };
        ensure!(
            path.extension()
                .is_some_and(|s| s.eq_ignore_ascii_case("2byteproj")),
            "expected .2byteproj"
        );
        let same = path.try_exists()? && fs::canonicalize(&path)? == self.path;
        let checkpoint = q["checkpoint"] == true;
        let fork = checkpoint || q["fork"] == true;
        ensure!(!fork || !same, "fork requires a distinct destination");
        ensure!(!checkpoint || !same, "choose a new checkpoint path");
        let before = if same { self.path.metadata()?.len() } else { 0 };
        // A native Save As copies the verified on-disk prefix without
        // re-encoding older event versions. Only publish the unsaved tail.
        let events = self.history.events(self.saved);
        let original = self.path.clone();
        let original_digest = self.original_digest;
        let hash = self.hash.clone();
        let saved = self.saved;
        let rev = self.revision();
        if same {
            ensure!(
                hash.is_some(),
                "legacy input is read only; save to a new .2byteproj"
            );
        } else {
            ensure!(!path.try_exists()?, "destination exists");
        }
        let write = move || {
            let token = if same {
                let version = hash.as_deref().context("no native file")?;
                store::append(&original, saved, version, &events)?
            } else {
                store::create_copy(
                    &path,
                    &original,
                    &events,
                    hash.as_deref(),
                    original_digest,
                    fork,
                )?
            };
            let path = fs::canonicalize(&path)?;
            let bytes = path.metadata()?.len();
            if checkpoint {
                let restored = Self::open(&path)?;
                ensure!(
                    restored.revision() == rev && restored.hash.as_ref() == Some(&token),
                    "checkpoint verification failed"
                );
            }
            let report = json!({"saved_revision":rev,"bytes":bytes,"growth":bytes.saturating_sub(before),
                              "records":events.len(),"checkpoint":checkpoint});
            Ok((path, token, rev, report))
        };
        self.pending = Some(
            std::thread::Builder::new()
                .name("document-save".into())
                .spawn(write)?,
        );
        Ok(())
    }
    fn finish_save(&mut self, wait: bool) -> Result<Value> {
        let job = self.pending.as_ref().context("no pending save")?;
        if !wait && !job.is_finished() {
            return Ok(Value::Null);
        }
        let (path, hash, saved, report) = self
            .pending
            .take()
            .unwrap()
            .join()
            .map_err(|_| anyhow::anyhow!("save worker failed"))??;
        if report["checkpoint"] == true {
            return Ok(report);
        }
        self.path = path;
        self.guard = None;
        self.original_digest = None;
        self.hash = Some(hash);
        self.saved = saved;
        Ok(report)
    }
    fn playback(&mut self, at: i64) -> Result<Value> {
        ensure!((0..i64::MAX).contains(&at), "invalid seek position");
        let mut plan = json!({"at":at,"revision":self.revision()});
        let mut seam = None;
        for kind in ["video", "audio", "cue"] {
            if kind == "cue" && let Some(view) = self.subtitles.view(&self.doc, self.studio.as_ref()) {
                let mut selected = Vec::new();
                let mut valid = true;
                for (_, key, start, end) in view.intersecting(at, at + 1) {
                    let Some(r) = self.doc.rows.get(key) else {
                        valid = false;
                        break;
                    };
                    if (r.start, r.end) != (start, end) {
                        valid = false;
                        break;
                    }
                    if self.doc.active_layer(r, at) {
                        let lane = &self.doc.tracks[&format!("cue:{}", r.track)];
                        let mut v = crate::playback::describe(r, at, row(r))?;
                        v["z"] = json!(lane.extra["z_index"].as_i64().unwrap_or(0));
                        selected.push(v);
                    }
                }
                if valid {
                    selected.sort_by_key(|v| v["z"].as_i64());
                    plan[kind] = json!(selected);
                    continue;
                }
                self.subtitles.clear();
            }
            let w = self
                .windows
                .entry(kind.to_owned())
                .or_insert_with(|| Window::build(&self.doc, kind));
            let lo = w.max_ends.partition_point(|&x| x <= at);
            let hi = w.entries.partition_point(|x| x.0 <= at);
            let mut selected = Vec::new();
            for x in &w.entries[lo.min(hi)..hi] {
                let r = &self.doc.rows[&x.2];
                if !self.doc.active_layer(r, at) {
                    continue;
                }
                let lane = &self.doc.tracks[&format!("{}:{}", kind, r.track)];
                // active_layer handles media mute/solo and independent language visibility.
                let mut v = crate::playback::describe(r, at, row(r))?;
                v["z"] = json!(lane.extra["z_index"].as_i64().unwrap_or(0));
                selected.push(v);
                if kind == "video" {
                    let end = r.extra["source_out_ms"].as_i64().map_or(r.end, |out| {
                        r.end.min(
                            r.start
                                .saturating_add(((out - r.source) as f64 / r.rate).ceil() as i64),
                        )
                    });
                    seam = Some(seam.map_or(end, |p: i64| p.min(end)));
                }
            }
            if kind == "video"
                && let Some(next) = w.entries[hi..].iter().find(|x| {
                    let r = &self.doc.rows[&x.2];
                    self.doc.active_layer(r, r.start)
                })
            {
                seam = Some(seam.map_or(next.0, |p| p.min(next.0)));
            }
            selected.sort_by_key(|v| v["z"].as_i64());
            plan[kind] = json!(selected);
        }
        plan["next_seam"] = json!(seam);
        Ok(plan)
    }
    pub fn run(&mut self, q: &Value) -> Result<Value> {
        let op = q["op"].as_str().context("missing op")?;
        if op == "studio_bind" {
            ensure!(
                self.studio.is_none()
                    && self.revision() == 0
                    && q["revision"] == 0
                    && self.hash.is_none(),
                "invalid Studio binding"
            );
            let head = q["head"].as_str().context("missing head")?.to_owned();
            self.studio = Some(crate::studio::Studio::new(head));
            let mut ready = self.studio.as_ref().unwrap().status();
            ready["field_intents_v1"] = json!(true);
            return Ok(ready);
        }
        if let Some(studio) = self.studio.as_mut() {
            ensure!(q["revision"] == studio.revision, "stale Studio revision");
            match op {
                "studio_indexes" => return Ok(self.subtitles.status()),
                "studio_snapshot" => return self.doc.studio_snapshot(),
                "studio_subset" => {
                    return self.doc.studio_subset(&q["fields"]);
                }
                "studio_plan" => {
                    let target = q["target"].as_str().context("missing target")?;
                    return crate::studio::Native::foresee(&self.doc, target, &q["command"]);
                }
                "studio_projection" => {
                    let mut view = self.doc.studio_projection()?;
                    studio.history_proof.attach(&mut view);
                    return Ok(view);
                }
                "studio_list_query" => {
                    let start = std::time::Instant::now();
                    ensure!(q["head"] == studio.head_id(), "stale search head");
                    let query = list_query::Query::parse(q)?;
                    let doc = &self.doc;
                    if let Some(view) = self.subtitles.view(doc, Some(studio)) {
                        if let Some(answer) = query.page(doc, view.count(), view.ordered(query.offset),
                                                         studio.head_id(), studio.revision, start)? {
                            return Ok(answer);
                        }
                        self.subtitles.clear();
                    }
                    let w = self.windows.entry("cue".into()).or_insert_with(|| Window::build(doc, "cue"));
                    let entries = w.entries.get(query.offset..).context("bad search offset")?;
                    let stream = entries.iter().map(|x| (x.2.as_str(), x.0, x.1));
                    return query.page(doc, w.entries.len(), stream, studio.head_id(), studio.revision, start)?
                        .context("stale caption window");
                }
                "studio_status" => return Ok(studio.status()),
                "studio_freeze" => {
                    if self.snapshots.is_none() {
                        self.snapshots = Some(crate::studio_ticket::Writer::new()?);
                    }
                    return self.snapshots.as_ref().unwrap().freeze(
                        &self.doc,
                        &self.path,
                        &path_of(q)?,
                        studio.status(),
                        studio.history_proof.clone(),
                        q["storage"] == true,
                        q.get("known_cues"),
                    );
                }
                "studio_restore" => {
                    // Recovery can replace content while retaining both head and revision 0.
                    self.windows.clear();
                    self.subtitles.clear();
                    return studio.restore(q, Arc::make_mut(&mut self.doc), &self.path);
                }
                "studio_native" | "studio_edit" | "studio_checkout" | "apply_listen_decision" => {
                    let start = std::time::Instant::now();
                    let (mut result, update) =
                        studio.apply(q, Arc::make_mut(&mut self.doc), &self.path)?;
                    self.subtitles.on_commit(&self.doc, studio, update.as_ref());
                    match update {
                        Some(receipt) if receipt["geometry_unchanged"] == true => (),
                        Some(receipt) => self.windows
                            .retain(|kind, w| w.patch(&self.doc, kind, &receipt)),
                        None => self.windows.clear(),
                    }
                    result["core_us"] = json!(start.elapsed().as_micros());
                    result["live_bytes"] = json!(crate::allocation::live());
                    return Ok(result);
                }
                "get" | "playback" | "info" | "page" | "range" => (),
                _ => bail!("Studio owns this session"),
            }
        }
        match op {
            "playback" => return self.playback(q["at"].as_i64().context("at required")?),
            "info" => {
                let mut r = self.doc.info();
                let mut tracks: Vec<_> = self.doc.tracks.values().collect();
                tracks.sort_by_key(|t| (&t.kind, &t.id));
                r["tracks"]=Value::Array(tracks.iter().map(|t|json!({"id":t.id,"kind":t.kind,"locked":t.locked,"enabled":t.enabled})).collect());
                let mut counts = HashMap::from([("cue", 0), ("video", 0), ("audio", 0)]);
                for v in self.doc.rows.values() {
                    *counts.entry(&v.kind).or_default() += 1;
                }
                r["counts"] = json!(counts);
                r["native"] = json!(self.hash.is_some());
                self.history.status(&mut r);
                return Ok(r);
            }
            "imported_history" => return self.doc.imported_history(),
            "audit_legacy" => return self.doc.audit_legacy(),
            "audit_legacy_nodes" => return self.doc.audit_legacy_nodes(),
            "stats" => {
                let mut v = self.history.stats();
                v["live_bytes"] = json!(crate::allocation::live());
                return Ok(v);
            }
            "get" => {
                return Ok(row(self
                    .doc
                    .rows
                    .get(q["id"].as_str().context("id required")?)
                    .context("missing id")?));
            }
            "range" | "page" => return self.window(q, op == "page"),
            _ => (),
        }
        ensure!(q["revision"] == self.revision(), "stale revision");
        match op {
            "save" => {
                self.start_save(q)?;
                self.finish_save(true)
            }
            "start_save" => {
                self.start_save(q)?;
                Ok(Value::Bool(true))
            }
            "poll_save" => self.finish_save(false),
            "start_render" => {
                ensure!(self.render.is_none(), "render snapshot in progress");
                let dest = path_of(q)?;
                ensure!(
                    !dest.try_exists()?
                        && dest
                            .extension()
                            .is_some_and(|e| e.eq_ignore_ascii_case("json")),
                    "expected unused render JSON path"
                );
                let evidence = self.evidence.clone();
                let frozen = self.doc.pin_render();
                let revision = self.revision();
                self.render = Some(
                    std::thread::Builder::new()
                        .name("render-projection".into())
                        .spawn(move || {
                            let folder = dest.parent().context("no parent")?;
                            let mut f = tempfile::NamedTempFile::new_in(folder)?;
                            {
                                let mut buf = std::io::BufWriter::new(f.as_file_mut());
                                serde_json::to_writer(&mut buf, &frozen.render()?)?;
                                buf.flush()?;
                            }
                            f.as_file().sync_all()?;
                            store::publish_evidence(&evidence, folder)?;
                            f.persist_noclobber(&dest)?;
                            Ok(json!({"revision":revision,"bytes":dest.metadata()?.len()}))
                        })?,
                );
                Ok(json!(revision))
            }
            "poll_render" => {
                if !self
                    .render
                    .as_ref()
                    .context("no render pending")?
                    .is_finished()
                {
                    return Ok(Value::Null);
                }
                self.render
                    .take()
                    .unwrap()
                    .join()
                    .map_err(|_| anyhow::anyhow!("render task failed"))?
            }
            "legacy" | "render" | "checkout_copy" => {
                let dest = path_of(q)?;
                if op == "render" {
                    ensure!(
                        dest.extension()
                            .is_some_and(|s| s.eq_ignore_ascii_case("json")),
                        "render data may only be written to a .json file"
                    );
                }
                ensure!(!dest.try_exists()?, "destination exists");
                let folder = dest.parent().context("no parent")?;
                let mut f = tempfile::NamedTempFile::new_in(folder)?;
                if op == "checkout_copy" {
                    ensure!(
                        dest.extension()
                            .is_some_and(|x| x.eq_ignore_ascii_case("2byteproj")),
                        "expected project extension"
                    );
                    f.write_all(
                        &self
                            .doc
                            .checkout_copy(q["id"].as_str().context("history id required")?)?,
                    )?;
                } else if op == "legacy" {
                    f.write_all(&self.doc.legacy()?)?;
                } else {
                    let mut buf = std::io::BufWriter::new(f.as_file_mut());
                    serde_json::to_writer(&mut buf, &self.doc.render()?)?;
                    buf.flush()?;
                }
                f.as_file().sync_all()?;
                store::publish_evidence(&self.evidence, folder)?;
                f.persist_noclobber(&dest)?;
                Ok(json!({"bytes":dest.metadata()?.len()}))
            }
            "edit" => {
                let c = &q["command"];
                ensure!(c.get("along").is_none(), "only a Studio cut takes fields along");
                let d = edit::prepare(&self.doc, c)?;
                self.doc.check_edit(c, &d.rows)?;
                let geometry = d.suffix.is_some()
                    || d.rows.iter().any(|(_, a, b)| match (a, b) {
                        (Some(a), Some(b)) => {
                            (a.start, a.end, &a.track) != (b.start, b.end, &b.track)
                        }
                        _ => true,
                    });
                let mut result = self.history.commit(Arc::make_mut(&mut self.doc), d)?;
                if geometry {
                    self.windows
                        .retain(|kind, w| w.patch(&self.doc, kind, &result));
                    result["duration_ms"] =
                        json!(self.doc.rows.values().map(|r| r.end).max().unwrap_or(0));
                }
                Ok(result)
            }
            "undo" | "redo" => {
                let mut result = if op == "undo" {
                    self.history.undo(Arc::make_mut(&mut self.doc))?
                } else {
                    let branch = if q["branch"].is_null() {
                        None
                    } else {
                        Some(usize::try_from(
                            q["branch"].as_u64().context("invalid branch")?,
                        )?)
                    };
                    self.history.redo(Arc::make_mut(&mut self.doc), branch)?
                };
                self.windows
                    .retain(|kind, w| w.patch(&self.doc, kind, &result));
                result["duration_ms"] =
                    json!(self.doc.rows.values().map(|r| r.end).max().unwrap_or(0));
                Ok(result)
            }
            _ => bail!("unknown request"),
        }
    }
}
