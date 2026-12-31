//! Single-file v1. All integers are little-endian. Magic + u64 index size +
//! UTF-8 JSON index + SHA256(index), then indexed zlib blocks followed by the
//! original evidence gzip streams (sorted by filename). Offsets are prefix
//! sums of packed sizes. Each subsequent commit is one independently compressed
//! event array. A trailing digest binds it to the previous commit or index.
//! A torn commit is never silently dropped. Recovery copies a verified prefix.
use anyhow::{Context, Result, ensure};
use flate2::{
    Compression,
    read::{MultiGzDecoder, ZlibDecoder},
    write::ZlibEncoder,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs::{self, File, OpenOptions},
    io::{self, Read, Seek, Write},
    path::Path,
};
use tempfile::NamedTempFile;

const MAGIC: &[u8; 8] = b"2BYTED01";
const COMMIT: &[u8; 8] = b"2BYTEJ01";
const BLOCK: usize = 1 << 20;
const MAX_INDEX: usize = 4 << 20;
const MAX_BLOB: usize = 512 << 20;
const MAX_PROJECT: u64 = 4 << 30;

#[derive(Deserialize)]
struct Legacy {
    recognition_evidence_files: Option<Manifest>,
}

#[derive(Deserialize)]
struct Manifest {
    version: u32,
    fields: BTreeMap<String, Reference>,
}

#[derive(Deserialize)]
struct Reference {
    bytes: u64,
    file: String,
    sha256: String,
}

type References = BTreeMap<String, Reference>;
pub(crate) type Attachments = BTreeMap<String, Vec<u8>>;

fn references(raw: &[u8]) -> Result<References> {
    std::str::from_utf8(raw)?;
    let root: Legacy = serde_json::from_slice(raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(raw))?;
    let mut refs = References::new();
    if let Some(m) = root.recognition_evidence_files {
        ensure!(m.version == 1, "unknown evidence manifest");
        for r in m.fields.into_values() {
            ensure!(
                r.bytes > 0
                    && r.bytes <= MAX_PROJECT
                    && r.sha256.len() == 64
                    && r.sha256
                        .bytes()
                        .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
                    && r.file == format!("recognition_evidence.{}.json.gz", r.sha256),
                "invalid evidence reference"
            );
            let size = r.bytes;
            if let Some(existing) = refs.insert(r.file.clone(), r) {
                ensure!(existing.bytes == size, "inconsistent evidence reference");
            }
        }
    }
    Ok(refs)
}

fn verify_evidence(r: &Reference, data: &[u8]) -> Result<()> {
    let mut h = Sha256::new();
    let n = io::copy(&mut MultiGzDecoder::new(data).take(r.bytes + 1), &mut h)?;
    ensure!(
        n == r.bytes && format!("{:x}", h.finalize()) == r.sha256,
        "invalid evidence {}",
        r.file
    );
    Ok(())
}

fn read_evidence(original: &Path, refs: References) -> Result<Attachments> {
    let dir = parent(original);
    let mut result = Attachments::new();
    for (name, r) in refs {
        let mut file = dir.join(&name);
        if dir.ends_with("backup")
            && original
                .file_name()
                .is_some_and(|s| s.to_string_lossy().ends_with(".previous.2byteproj"))
        {
            let shared = parent(dir).join(&name);
            if shared.try_exists()? {
                file = shared;
            }
        }
        let metadata =
            fs::symlink_metadata(&file).with_context(|| format!("missing evidence {name}"))?;
        ensure!(
            metadata.is_file() && metadata.len() <= MAX_BLOB as u64,
            "invalid evidence file"
        );
        let data = fs::read(file)?;
        verify_evidence(&r, &data)?;
        result.insert(name, data);
    }
    Ok(result)
}

#[derive(Serialize, Deserialize)]
struct Block {
    packed: usize,
    sha256: String,
}

impl Block {
    fn new(data: &[u8]) -> Self {
        Self {
            packed: data.len(),
            sha256: format!("{:x}", Sha256::digest(data)),
        }
    }

    fn read(&self, f: &mut File, max: usize, decode: bool) -> Result<Vec<u8>> {
        let mut hash = Sha256::new();
        let block = verified_input(f, self.packed, max, decode, &mut hash)?;
        ensure!(
            format!("{:x}", hash.finalize()) == self.sha256,
            "corrupt snapshot block"
        );
        Ok(block)
    }
}

#[derive(Serialize, Deserialize)]
struct Index {
    json: Vec<Block>,
    evidence: BTreeMap<String, Block>,
}

fn pack(data: &[u8]) -> Result<Vec<u8>> {
    let mut writer = ZlibEncoder::new(Vec::new(), Compression::fast());
    writer.write_all(data)?;
    Ok(writer.finish()?)
}

fn read_bytes(f: &mut File, n: usize, max: usize) -> Result<Vec<u8>> {
    ensure!(n > 0 && n <= max, "invalid block length");
    let mut data = Vec::new();
    f.take(n as u64).read_to_end(&mut data)?;
    ensure!(data.len() == n, "incomplete block");
    Ok(data)
}

/// Appends verify the complete old byte stream under the file lock. An
/// attachment or an old commit can be 512 MiB; verification alone needs no
/// buffer proportional to that size and must still reject a short read.
fn verified_input(
    f: &mut File,
    n: usize,
    max: usize,
    decode: bool,
    hash: &mut Sha256,
) -> Result<Vec<u8>> {
    if decode {
        let data = read_bytes(f, n, max)?;
        hash.update(&data);
        return Ok(data);
    }
    ensure!(n > 0 && n <= max, "invalid block length");
    let mut remaining = n;
    let mut buffer = [0; 64 * 1024];
    while remaining > 0 {
        let len = remaining.min(buffer.len());
        f.read_exact(&mut buffer[..len])?;
        hash.update(&buffer[..len]);
        remaining -= len;
    }
    Ok(Vec::new())
}

fn unpack(packed: &[u8], max: usize, dest: &mut Vec<u8>) -> Result<()> {
    let start = dest.len();
    let mut decoder = ZlibDecoder::new(packed);
    decoder.by_ref().take(max as u64 + 1).read_to_end(dest)?;
    ensure!(
        decoder.total_in() == packed.len() as u64 && dest.len() - start <= max,
        "invalid compressed block"
    );
    Ok(())
}

fn read_array<const N: usize>(f: &mut File) -> Result<[u8; N]> {
    let mut data = [0; N];
    f.read_exact(&mut data)?;
    Ok(data)
}

fn parent(path: &Path) -> &Path {
    path.parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."))
}

fn publish(temp: NamedTempFile, path: &Path) -> Result<()> {
    temp.as_file().sync_all()?;
    #[cfg(test)]
    tests::inject("publish")?;
    temp.persist_noclobber(path).map_err(|e| e.error)?;
    #[cfg(unix)]
    File::open(parent(path))?.sync_all()?;
    Ok(())
}

pub fn is_native(path: &Path) -> Result<bool> {
    let mut f = File::open(path)?;
    Ok(f.metadata()?.len() >= 8 && &read_array::<8>(&mut f)? == MAGIC)
}

#[derive(Default)]
struct Log {
    head: [u8; 32],
    count: usize,
    events: Vec<Value>,
}

impl Log {
    fn version(&self) -> String {
        self.head.iter().map(|b| format!("{b:02x}")).collect()
    }

    fn write(&self, f: &mut File, events: &[Value]) -> Result<String> {
        if events.is_empty() {
            return Ok(self.version());
        }
        let raw = serde_json::to_vec(events)?;
        ensure!(raw.len() <= MAX_BLOB, "commit too large");
        // Check the exact on-disk envelope. A valid deeply nested extension
        // can exceed the decoder recursion limit when wrapped by a journal.
        ensure!(
            serde_json::from_slice::<Vec<Value>>(&raw)? == events,
            "journal round trip mismatch"
        );
        let packed = pack(&raw)?;
        ensure!(packed.len() <= MAX_BLOB, "compressed commit too large");
        let mut header = Vec::from(*COMMIT);
        for n in [packed.len(), raw.len(), events.len()] {
            header.extend_from_slice(&(n as u64).to_le_bytes());
        }
        let hash = Sha256::new()
            .chain_update(self.head)
            .chain_update(&header)
            .chain_update(&packed)
            .finalize();
        f.write_all(&header)?;
        f.write_all(&packed)?;
        #[cfg(test)]
        tests::inject("payload")?;
        f.write_all(&hash)?;
        Ok(format!("{hash:x}"))
    }

    fn next(&mut self, f: &mut File, decode: bool) -> Result<()> {
        let header = read_array::<32>(f)?;
        ensure!(&header[..8] == COMMIT, "unknown commit version");
        let value = |offset: usize| -> Result<usize> {
            Ok(usize::try_from(u64::from_le_bytes(
                header[offset..offset + 8].try_into()?,
            ))?)
        };
        let (n, raw_len, count) = (value(8)?, value(16)?, value(24)?);
        ensure!(
            raw_len <= MAX_BLOB && count > 0 && count <= raw_len,
            "invalid commit dimensions"
        );
        let mut digest = Sha256::new().chain_update(self.head).chain_update(header);
        let packed = verified_input(f, n, MAX_BLOB, decode, &mut digest)?;
        let hash = read_array::<32>(f)?;
        let expected: [u8; 32] = digest.finalize().into();
        ensure!(hash == expected, "corrupt commit");
        if decode {
            let mut raw = Vec::new();
            unpack(&packed, raw_len, &mut raw)?;
            ensure!(raw.len() == raw_len, "incomplete commit");
            let values: Vec<Value> = serde_json::from_slice(&raw)?;
            ensure!(values.len() == count, "commit count mismatch");
            self.events.extend(values);
        }
        self.count = self
            .count
            .checked_add(count)
            .context("event count overflow")?;
        self.head = hash;
        Ok(())
    }

    fn scan(&mut self, f: &mut File, decode: bool) -> Result<()> {
        let end = f.metadata()?.len();
        while f.stream_position()? < end {
            self.next(f, decode)
                .context("invalid journal, recover to a new copy")?;
        }
        Ok(())
    }
}

struct Snapshot {
    raw: Vec<u8>,
    evidence: Attachments,
    log: Log,
}

impl Snapshot {
    fn read(f: &mut File, decode: bool) -> Result<Self> {
        ensure!(&read_array::<8>(f)? == MAGIC, "unknown document format");
        let size = usize::try_from(u64::from_le_bytes(read_array(f)?))?;
        let data = read_bytes(f, size, MAX_INDEX)?;
        let head = read_array::<32>(f)?;
        ensure!(Sha256::digest(&data)[..] == head, "corrupt snapshot index");
        let index: Index = serde_json::from_slice(&data)?;
        ensure!(
            !index.json.is_empty() && index.json.len() as u64 <= MAX_PROJECT / BLOCK as u64,
            "invalid project size"
        );
        let mut raw = Vec::new();
        if decode {
            raw.try_reserve_exact(index.json.len() * BLOCK)?;
        }
        for b in index.json {
            let block = b.read(f, 2 * BLOCK, decode)?;
            if decode {
                unpack(&block, BLOCK, &mut raw)?;
            }
        }
        let mut evidence = Attachments::new();
        let mut refs = if decode {
            references(&raw)?
        } else {
            References::new()
        };
        for (name, b) in index.evidence {
            let data = b.read(f, MAX_BLOB, decode)?;
            if decode {
                verify_evidence(&refs.remove(&name).context("unreferenced evidence")?, &data)?;
                evidence.insert(name, data);
            }
        }
        ensure!(refs.is_empty(), "missing evidence in snapshot");
        Ok(Self {
            raw,
            evidence,
            log: Log {
                head,
                ..Log::default()
            },
        })
    }

    fn write(raw: &[u8], evidence: Attachments, f: &mut File) -> Result<Log> {
        ensure!(raw.len() as u64 <= MAX_PROJECT, "project too large");
        let chunks = raw.chunks(BLOCK).map(pack).collect::<Result<Vec<_>>>()?;
        let index = Index {
            json: chunks.iter().map(|b| Block::new(b)).collect(),
            evidence: evidence
                .iter()
                .map(|(n, b)| (n.clone(), Block::new(b)))
                .collect(),
        };
        let data = serde_json::to_vec(&index)?;
        ensure!(data.len() <= MAX_INDEX, "snapshot index too large");
        let head: [u8; 32] = Sha256::digest(&data).into();
        f.write_all(MAGIC)?;
        f.write_all(&(data.len() as u64).to_le_bytes())?;
        f.write_all(&data)?;
        f.write_all(&head)?;
        #[cfg(test)]
        tests::inject("snapshot")?;
        for block in chunks.iter().chain(evidence.values()) {
            f.write_all(block)?;
        }
        Ok(Log {
            head,
            ..Log::default()
        })
    }
}

fn reader(path: &Path) -> Result<File> {
    let f = File::open(path)?;
    f.try_lock_shared().context("document busy")?;
    Ok(f)
}

fn copy_prefix(src: &mut File, size: u64, dest: &mut File) -> Result<()> {
    src.rewind()?;
    ensure!(
        io::copy(&mut src.take(size), dest)? == size,
        "incomplete source"
    );
    Ok(())
}

#[cfg(test)]
fn create(
    path: &Path,
    original: &Path,
    events: &[Value],
    expected_hash: Option<&str>,
    original_digest: Option<[u8; 32]>,
) -> Result<String> {
    create_copy(
        path,
        original,
        events,
        expected_hash,
        original_digest,
        false,
    )
}

pub fn create_copy(
    path: &Path,
    original: &Path,
    events: &[Value],
    expected_hash: Option<&str>,
    original_digest: Option<[u8; 32]>,
    allow_verified_prefix: bool,
) -> Result<String> {
    ensure!(!path.try_exists()?, "destination exists");
    let mut temp = NamedTempFile::new_in(parent(path))?;
    let mut f = reader(original)?;
    let log = if let Some(expected) = expected_hash {
        let mut log = Snapshot::read(&mut f, true)?.log;
        if allow_verified_prefix {
            // Another session may have advanced on this exact file. Copy only
            // the prefix whose tail digest this writer opened, never its sibling.
            let eof = f.metadata()?.len();
            while f.stream_position()? < eof && log.version() != expected {
                log.next(&mut f, false)?;
            }
        } else {
            log.scan(&mut f, false)?;
        }
        ensure!(log.version() == expected, "source document changed");
        let end = f.stream_position()?;
        copy_prefix(&mut f, end, temp.as_file_mut())?;
        log
    } else {
        ensure!(f.metadata()?.len() <= MAX_PROJECT, "project too large");
        let mut raw = Vec::new();
        f.read_to_end(&mut raw)?;
        ensure!(
            Some(<[u8; 32]>::from(Sha256::digest(&raw))) == original_digest,
            "legacy source changed on disk"
        );
        let evidence = read_evidence(original, references(&raw)?)?;
        Snapshot::write(&raw, evidence, temp.as_file_mut())?
    };
    let version = log.write(temp.as_file_mut(), events)?;
    publish(temp, path)?;
    Ok(version)
}

pub struct Opened {
    pub raw: Vec<u8>,
    pub events: Vec<Value>,
    pub version: String,
    pub evidence: Attachments,
}
pub fn open_native(path: &Path) -> Result<Opened> {
    let mut f = reader(path)?;
    let Snapshot {
        raw,
        mut log,
        evidence,
    } = Snapshot::read(&mut f, true)?;
    log.scan(&mut f, true)?;
    let version = log.version();
    Ok(Opened {
        raw,
        events: log.events,
        version,
        evidence,
    })
}
#[cfg(test)]
fn load(path: &Path) -> Result<(Vec<u8>, Vec<Value>, String)> {
    let doc = open_native(path)?;
    Ok((doc.raw, doc.events, doc.version))
}
pub fn open_evidence(path: &Path, manifest: &Value) -> Result<Attachments> {
    if manifest.is_null() {
        return Ok(Attachments::new());
    }
    let descriptor = serde_json::json!({"recognition_evidence_files":manifest});
    read_evidence(path, references(&serde_json::to_vec(&descriptor)?)?)
}

pub fn append(
    path: &Path,
    expected_records: usize,
    expected_hash: &str,
    events: &[Value],
) -> Result<String> {
    ensure!(
        fs::symlink_metadata(path)?.is_file(),
        "unsupported document path"
    );
    let mut f = OpenOptions::new().read(true).write(true).open(path)?;
    f.try_lock().context("document busy")?;
    let mut log = Snapshot::read(&mut f, false)?.log;
    log.scan(&mut f, false)?;
    ensure!(
        log.count == expected_records && log.version() == expected_hash,
        "document changed on disk"
    );
    let committed = f.stream_position()?;
    let result = log.write(&mut f, events).and_then(|hash| {
        #[cfg(test)]
        tests::inject("sync")?;
        f.sync_all()?;
        Ok(hash)
    });
    if let Err(error) = result {
        // Keep the exclusive lock through rollback. A failed save must not
        // poison the next retry, even if the entire footer reached the OS.
        if f.stream_position().ok() != Some(committed) {
            f.set_len(committed)
                .and_then(|_| f.sync_all())
                .with_context(|| format!("save failed ({error:#}); rollback unconfirmed, verify or recover the document"))?;
        }
        return Err(error);
    }
    result
}

#[cfg(test)]
fn extract_evidence(path: &Path, dest_directory: &Path) -> Result<()> {
    let mut f = reader(path)?;
    let evidence = if f.metadata()?.len() >= 8 && &read_array::<8>(&mut f)? == MAGIC {
        f.rewind()?;
        let Snapshot {
            evidence, mut log, ..
        } = Snapshot::read(&mut f, true)?;
        log.scan(&mut f, false)?;
        evidence
    } else {
        f.rewind()?;
        ensure!(f.metadata()?.len() <= MAX_PROJECT, "project too large");
        let mut raw = Vec::new();
        f.read_to_end(&mut raw)?;
        read_evidence(path, references(&raw)?)?
    };
    publish_evidence(&evidence, dest_directory)
}

pub fn publish_evidence(evidence: &Attachments, dest_directory: &Path) -> Result<()> {
    fs::create_dir_all(dest_directory)?;
    let mut pending = Vec::new();
    for (name, data) in evidence {
        let path = dest_directory.join(name);
        if path.try_exists()? {
            let meta = fs::symlink_metadata(&path)?;
            ensure!(
                meta.is_file() && meta.len() == data.len() as u64 && fs::read(&path)? == *data,
                "evidence conflict {name}"
            );
        } else {
            let mut temp = NamedTempFile::new_in(dest_directory)?;
            temp.write_all(data)?;
            pending.push((temp, path));
        }
    }
    for (temp, path) in pending {
        publish(temp, &path)?;
    }
    Ok(())
}

pub fn recover(path: &Path, dest: &Path) -> Result<usize> {
    let mut f = reader(path)?;
    let mut log = Snapshot::read(&mut f, true)?.log;
    let end = f.metadata()?.len();
    let mut verified = f.stream_position()?;
    while verified < end {
        if end - verified >= 8 {
            let marker = read_array::<8>(&mut f)?;
            ensure!(
                !marker.starts_with(b"2BYTEJ") || &marker == COMMIT,
                "unsupported newer journal version; recovery refused"
            );
            f.seek(io::SeekFrom::Start(verified))?;
        }
        if let Err(error) = log.next(&mut f, true) {
            if let Some(e) = error.downcast_ref::<io::Error>()
                && !matches!(
                    e.kind(),
                    io::ErrorKind::UnexpectedEof | io::ErrorKind::InvalidData
                )
            {
                return Err(error);
            }
            let mut temp = NamedTempFile::new_in(parent(dest))?;
            copy_prefix(&mut f, verified, temp.as_file_mut())?;
            drop(log.events);
            let reopened = crate::session::Session::open(temp.path())
                .context("recovered prefix cannot be replayed")?;
            ensure!(
                reopened.revision() == log.count,
                "recovery revision mismatch"
            );
            drop(reopened);
            publish(temp, dest)?;
            return Ok(log.count);
        }
        // Session::open replays the verified prefix before publication.
        // No need to retain all decoded events during the damage scan too.
        log.events.clear();
        verified = f.stream_position()?;
    }
    anyhow::bail!("no damaged journal tail")
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    // Only the isolated libtest child launched by test_document_recovery.py
    // gets these variables. Release and ordinary debug binaries have no hooks.
    pub(super) fn inject(stage: &str) -> io::Result<()> {
        if std::env::var("TWOBYTE_TEST_STORE_STAGE").as_deref() == Ok(stage) {
            match std::env::var("TWOBYTE_TEST_STORE_FAULT").as_deref() {
                Ok("exit") => std::process::exit(87),
                Ok("full") => return Err(io::ErrorKind::StorageFull.into()),
                Ok("denied") => return Err(io::ErrorKind::PermissionDenied.into()),
                _ => panic!("unrecognized storage test fault"),
            }
        }
        Ok(())
    }

    #[test]
    #[ignore = "invoked in a disposable subprocess by test_document_recovery.py"]
    fn interrupted_save() -> Result<()> {
        if std::env::var_os("TWOBYTE_TEST_STORE_STAGE").is_none() {
            return Ok(());
        }
        let fault = std::env::var("TWOBYTE_TEST_STORE_FAULT")?;
        ensure!(matches!(fault.as_str(), "full" | "denied" | "exit"));
        let dir = std::env::current_dir()?;
        let mut session = crate::session::Session::open(&dir.join("input.2byteproj"))?;
        session.run(&json!({"op":"edit","revision":session.revision(),
            "command":{"op":"text","id":"cue:a","text":"uncommitted"}}))?;
        let mut save = json!({"op":"save","revision":session.revision()});
        if std::env::var_os("TWOBYTE_TEST_SAVE_AS").is_some() {
            save["path"] = json!(dir.join("output.2byteproj"));
        }
        let error = session.run(&save).expect_err("fault not reached");
        let expected = match fault.as_str() {
            "full" => io::ErrorKind::StorageFull,
            "denied" => io::ErrorKind::PermissionDenied,
            _ => panic!("fault not reached: {error:#}"),
        };
        assert_eq!(error.downcast_ref::<io::Error>().unwrap().kind(), expected);
        Ok(())
    }

    fn digest(src: &Path) -> Result<Option<[u8; 32]>> {
        Ok(Some(Sha256::digest(fs::read(src)?).into()))
    }

    #[test]
    fn streaming_verification_consumes_exactly_the_indexed_bytes() -> Result<()> {
        let mut file = tempfile::tempfile()?;
        let bytes = vec![0x7e; 2 * 65536 + 19];
        let block = Block::new(&bytes);
        file.write_all(&bytes)?;
        file.write_all(b"footer")?;
        file.rewind()?;
        assert_eq!(block.read(&mut file, MAX_BLOB, false)?.capacity(), 0);
        assert_eq!(read_array::<6>(&mut file)?, *b"footer");
        file.rewind()?;
        assert_eq!(block.read(&mut file, MAX_BLOB, true)?, bytes);
        file.seek(io::SeekFrom::Start(65537))?;
        file.write_all(&[0])?;
        file.rewind()?;
        assert!(block.read(&mut file, MAX_BLOB, false).is_err());
        file.set_len(65536)?;
        file.rewind()?;
        assert!(block.read(&mut file, MAX_BLOB, false).is_err());
        Ok(())
    }

    #[test]
    fn migration_refuses_stale_source() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let src = tmp.path().join("old");
        let dst = tmp.path().join("new");
        fs::write(&src, br#"{"schema_version":1,"media":{}}"#)?;
        let expected = digest(&src)?;
        fs::write(&src, br#"{"schema_version":1,"media":{"name":"replaced"}}"#)?;
        assert!(create(&dst, &src, &[], None, expected).is_err());
        assert!(!dst.exists());
        Ok(())
    }

    #[test]
    fn recover_only_complete_commits() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let dir = temp.path();
        let (src, p, q) = (
            dir.join("legacy"),
            dir.join("native"),
            dir.join("recovered"),
        );
        let raw = br#"{"schema_version":1,"media":{},"cues":[{"id":"a","text":"a","start_ms":10,"end_ms":100}],"unknown":[1.00000,1234567890123456789012345]}"#;
        fs::write(&src, raw)?;
        let edits = [
            json!({"v":1,"parent":0,"node":1,"rows":[],"tracks":[],"shift":[[1,["cue:a"]]]}),
            json!({"v":1,"cursor":0}),
        ];
        let hash = create(&p, &src, &edits, None, digest(&src)?)?;
        assert!(create(&p, &src, &[], None, digest(&src)?).is_err());
        assert!(append(&p, 2, "stale", &edits).is_err());
        assert!(append(&p, 1, &hash, &edits).is_err());
        let lock = reader(&p)?;
        assert!(append(&p, 2, &hash, &edits).is_err());
        drop(lock);
        let head = append(
            &p,
            2,
            &hash,
            &[json!({"v":1,"cursor":1}), json!({"v":1,"cursor":0})],
        )?;
        let size = p.metadata()?.len();
        OpenOptions::new().write(true).open(&p)?.set_len(size - 1)?;
        assert!(load(&p).is_err());
        assert!(append(&p, 4, &head, &edits).is_err());
        assert_eq!(recover(&p, &q)?, 2);
        assert_eq!(load(&q)?, (raw.to_vec(), edits.to_vec(), hash));
        assert_eq!(p.metadata()?.len(), size - 1);
        let mut bad = fs::read(&p)?;
        bad[18] ^= 1;
        fs::write(&p, bad)?;
        assert!(recover(&p, &dir.join("corrupt")).is_err());
        Ok(())
    }

    #[test]
    fn evidence_is_portable_and_never_overwritten() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let dir = tmp.path();
        let (src, p, out) = (dir.join("legacy"), dir.join("native"), dir.join("out"));
        let data = b"{}";
        let hash = format!("{:x}", Sha256::digest(data));
        let name = format!("recognition_evidence.{hash}.json.gz");
        fs::write(&src,json!({"recognition_evidence_files":{"version":1,"fields":{"foo":{"file":name,"sha256":hash,"bytes":2}}}}).to_string())?;
        assert!(create(&p, &src, &[], None, digest(&src)?).is_err());
        assert!(!p.exists());
        let mut encoder = flate2::write::GzEncoder::new(Vec::new(), Compression::fast());
        encoder.write_all(data)?;
        let gzip = encoder.finish()?;
        fs::write(dir.join(&name), &gzip)?;
        extract_evidence(&src, &out)?;
        create(&p, &src, &[], None, digest(&src)?)?;
        fs::remove_file(dir.join(&name))?;
        extract_evidence(&p, &out)?;
        assert_eq!(fs::read(out.join(&name))?, gzip);
        fs::write(out.join(&name), b"conflict")?;
        assert!(extract_evidence(&p, &out).is_err());
        assert_eq!(fs::read(out.join(&name))?, b"conflict");
        Ok(())
    }
}
