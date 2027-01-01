//! Immutable revision tickets. No worker ever receives a GUI object or a
//! mutable project reference. The request only clones the Arc and queues it.
use crate::Document;
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    fs,
    io::Write,
    path::Path,
    sync::{Arc, mpsc},
    thread,
};

struct Job {
    doc: Arc<Document>,
    history: crate::studio::HistoryProof,
    dir: std::path::PathBuf,
    status: Value,
    storage: bool,
    known_cues: std::collections::HashSet<String>,
}
type PackedMedia = (crate::model::MediaKey, Vec<u8>, Value);

/// What the previous tickets already worked out about immutable rows.
#[derive(Default)]
struct Kept {
    proofs: crate::model::ProofCache,
    cues: crate::model::CueCache,
    media: Option<PackedMedia>,
}

impl Job {
    /// Managed saves only need the *bytes* of these authoritative fields.
    /// Keep them out of the Python object graph and ready to append in one
    /// operation. The transport checksum covers both directory and blocks.
    fn storage_ticket(&self, kept: &mut Kept) -> Result<Vec<u8>> {
        let reuse = kept
            .media
            .as_ref()
            .is_some_and(|(key, _, _)| key.matches(&self.doc));
        let mut stored = self.doc.stored(&mut kept.proofs, &mut kept.cues, reuse)?;
        self.history.attach(&mut stored.projection);
        if let Some(fields) = &stored.media {
            let documents = self.doc.has_clip_documents();
            let mut blocks = Vec::new();
            let mut index = Vec::new();
            let packs = thread::scope(|scope| {
                let jobs = fields
                    .each_ref()
                    .map(|(_, raw)| scope.spawn(|| crate::model::pack(raw)));
                jobs.map(|job| job.join().expect("packing a field does not panic"))
            });
            for ((field, raw), packed) in fields.iter().zip(packs) {
                let (digest, packed) = packed?;
                let documents = *field == "video_tracks" && documents;
                index.push((*field, packed.len(), raw.len(), digest, documents));
                blocks.extend_from_slice(&packed);
            }
            kept.media = Some((
                crate::model::MediaKey::new(&self.doc),
                blocks,
                serde_json::to_value(&index)?,
            ));
        }
        let (_, media, index) = kept.media.as_ref().context("missing media blocks")?;
        // T03 is a private transport, never a project format. Only omit a
        // block whose complete digest the consumer pinned for this request.
        let cues: Vec<_> = stored.cues.iter().map(|b| {
            let len = if self.known_cues.contains(&b.digest) { 0 } else { b.packed.len() };
            (len, b.raw, &b.digest, b.rows)
        }).collect();
        let size = media.len() + cues.iter().map(|entry| entry.0).sum::<usize>();
        let mut bytes = Vec::with_capacity(size + 65536);
        bytes.extend_from_slice(if self.known_cues.is_empty() { b"2BYTET02" } else { b"2BYTET03" });
        bytes.extend_from_slice(&(size as u64).to_le_bytes());
        bytes.extend_from_slice(media);
        for (block, entry) in stored.cues.iter().zip(&cues) {
            if entry.0 != 0 {
                bytes.extend_from_slice(&block.packed);
            }
        }
        serde_json::to_writer(&mut bytes, &(&self.status, &stored.projection, index, cues))?;
        if media.len() > 16 * 1024 * 1024 || self.doc.rows.len() > 100_000 {
            kept.media = None;
        }
        Ok(bytes)
    }

    fn publish(&self, kept: &mut Kept) -> Result<()> {
        let mut file = tempfile::NamedTempFile::new_in(&self.dir)?;
        use sha2::{Digest, Sha256};
        let bytes = if self.storage {
            self.storage_ticket(kept)?
        } else {
            let mut projection = self.doc.projection_with_cache(&mut kept.proofs)?;
            self.history.attach(&mut projection);
            serde_json::to_vec(&(&self.status, projection))?
        };
        // The checksum is the ready mark. It appears only after the ticket is
        // complete, renamed and closed, so a reader never meets it half open.
        file.write_all(&bytes)?;
        drop(file.persist_noclobber(self.dir.join("revision.json"))?);
        let mut digest = tempfile::NamedTempFile::new_in(&self.dir)?;
        write!(digest, "{:x}", Sha256::digest(&bytes))?;
        digest.persist_noclobber(self.dir.join("sha256"))?;
        Ok(())
    }
}
pub struct Writer {
    tx: Option<mpsc::SyncSender<Job>>,
    join: Option<thread::JoinHandle<()>>,
}

/// Synchronous variant for the in-process driver, with the same block encoder.
#[cfg(feature = "in-process")]
pub(crate) fn encode_for_driver(doc: &Document, studio: &crate::studio::Studio) -> Result<Vec<u8>> {
    Job {
        doc: Arc::new(doc.pin_studio()),
        history: studio.history_proof.clone(),
        dir: Default::default(),
        status: studio.status(),
        storage: true,
        known_cues: Default::default(),
    }
    .storage_ticket(&mut Kept::default())
}
impl Writer {
    pub fn new() -> Result<Self> {
        // Each queued Arc pins a full revision. Never block the editor on a slow disk.
        let (tx, rx) = mpsc::sync_channel::<Job>(8);
        let handle = thread::Builder::new()
            .name("studio-snapshot".into())
            .spawn(move || {
                let mut kept = Kept::default();
                for job in rx {
                    if let Err(e) = job.publish(&mut kept)
                        && let Ok(mut f) = fs::File::create_new(job.dir.join("error"))
                    {
                        let _ = writeln!(f, "{e:#}");
                    }
                }
            })?;
        Ok(Self {
            tx: Some(tx),
            join: Some(handle),
        })
    }
    pub fn freeze(
        &self,
        doc: &Arc<Document>,
        base: &Path,
        folder: &Path,
        status: Value,
        history: crate::studio::HistoryProof,
        storage: bool,
        known: Option<&Value>,
    ) -> Result<Value> {
        let mut known_cues = std::collections::HashSet::new();
        if let Some(known) = known {
            let rows = known.as_array().context("invalid block list")?;
            ensure!(storage && rows.len() <= 4096, "invalid block count");
            for row in rows {
                let key = row.as_str().context("invalid block id")?;
                ensure!(key.len() == 64 && key.bytes().all(|c| c.is_ascii_hexdigit())
                    && known_cues.insert(key.to_owned()), "invalid or repeated block id");
            }
        }
        let dir = fs::canonicalize(folder)?;
        let parent = base
            .parent()
            .and_then(Path::parent)
            .context("no private document directory")?;
        ensure!(
            dir.parent() == Some(parent)
                && dir
                    .file_name()
                    .and_then(|n| n.to_str())
                    .is_some_and(|v| v.starts_with("studio-ticket-")),
            "invalid snapshot directory"
        );
        ensure!(
            fs::read_dir(&dir)?.next().is_none(),
            "snapshot directory already used"
        );
        self.tx
            .as_ref()
            .context("missing writer")?
            .try_send(Job {
                doc: Arc::clone(doc),
                history,
                storage,
                known_cues,
                dir,
                status: status.clone(),
            })
            .map_err(|error| match error {
                mpsc::TrySendError::Full(_) => anyhow::anyhow!("snapshot queue full; retry after saving"),
                mpsc::TrySendError::Disconnected(_) => anyhow::anyhow!("snapshot worker stopped"),
            })?;
        Ok(json!({"head":status["head"],"revision":status["revision"]}))
    }
}
impl Drop for Writer {
    fn drop(&mut self) {
        drop(self.tx.take());
        if let Some(h) = self.join.take() {
            let _ = h.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    /// Minimum of many rounds: other programs may own most of the processor.
    #[test]
    #[ignore = "set TWOBYTE_BENCH_PROJECT to a JSON project"]
    fn ticket_cost() -> Result<()> {
        let raw = fs::read(std::env::var("TWOBYTE_BENCH_PROJECT")?)?;
        let doc = Arc::new(crate::model::parse(&raw)?);
        let ticket = |doc: &Arc<Document>, kept: &mut Kept| {
            let job = Job {
                doc: Arc::clone(doc),
                history: Default::default(),
                dir: Default::default(),
                status: json!({}),
                storage: true,
                known_cues: Default::default(),
            };
            let started = Instant::now();
            let bytes = job.storage_ticket(kept)?;
            anyhow::Ok((started.elapsed().as_secs_f64() * 1000., bytes))
        };
        let mut low = [f64::MAX; 2];
        for _ in 0..15 {
            let mut kept = Kept::default();
            let first = ticket(&doc, &mut kept)?;
            let again = ticket(&doc, &mut kept)?;
            assert_eq!(first.1, again.1);
            low[0] = low[0].min(first.0);
            low[1] = low[1].min(again.0);
        }
        eprintln!("whole {:.1} ms, unchanged {:.1} ms", low[0], low[1]);
        Ok(())
    }
}
