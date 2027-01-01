use super::*;
use sha2::{Digest, Sha256};
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};
use tempfile::NamedTempFile;

pub fn hash(data: impl AsRef<[u8]>) -> String {
    format!("{:x}", Sha256::digest(data))
}
pub fn digest(p: &Path) -> Result<String> {
    let mut h = Sha256::new();
    std::io::copy(&mut File::open(p)?, &mut h)?;
    Ok(format!("{:x}", h.finalize()))
}
#[cfg(windows)]
pub fn change(f: &File) -> Result<i64> {
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::Storage::FileSystem::{
        FILE_BASIC_INFO, FileBasicInfo, GetFileInformationByHandleEx,
    };
    let mut v = FILE_BASIC_INFO::default();
    // SAFETY: live file handle and exact size of the output struct.
    let ok = unsafe {
        GetFileInformationByHandleEx(
            f.as_raw_handle(),
            FileBasicInfo,
            (&mut v as *mut FILE_BASIC_INFO).cast(),
            size_of::<FILE_BASIC_INFO>() as u32,
        )
    };
    ensure!(ok != 0, "source change clock unavailable");
    Ok(v.ChangeTime)
}
#[cfg(unix)]
pub fn change(f: &File) -> Result<i64> {
    use std::os::unix::fs::MetadataExt;
    let m = f.metadata()?;
    Ok(m.ctime() * 1_000_000_000 + m.ctime_nsec())
}
pub fn identity(path: &Path) -> Result<String> {
    let mut f = File::open(path)?;
    let m = f.metadata()?;
    ensure!(m.is_file(), "regular media required");
    let mut h = Sha256::new();
    h.update(serde_json::to_vec(&(
        path,
        m.len(),
        m.modified()?,
        change(&f)?,
    ))?);
    let mut buf = [0; 16384];
    for off in [0, m.len() / 2, m.len().saturating_sub(buf.len() as u64)] {
        f.seek(SeekFrom::Start(off))?;
        let n = (m.len() - off).min(buf.len() as u64) as usize;
        f.read_exact(&mut buf[..n])?;
        h.update(&buf[..n]);
    }
    Ok(format!("{:x}", h.finalize()))
}
pub const DIR: &str = ".tubai-video-proxy-v1";
fn regular(p: &Path) -> bool {
    p.symlink_metadata()
        .is_ok_and(|m| m.is_file() && !linked(&m))
}
fn linked(m: &fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        m.file_attributes() & 1024 != 0
    }
    #[cfg(not(windows))]
    {
        m.is_symlink()
    }
}
pub fn root(base: &Path) -> Result<PathBuf> {
    fs::create_dir_all(base)?;
    let r = base.canonicalize()?.join(DIR);
    if !r.exists() {
        fs::create_dir(&r)?;
    }
    ensure!(
        !linked(&r.symlink_metadata()?) && r.is_dir(),
        "unsafe cache"
    );
    Ok(r)
}
pub fn lock(r: &Path) -> Result<File> {
    let p = r.join("writer.lock");
    ensure!(!p.exists() || regular(&p), "unsafe lock");
    let f = File::options()
        .create(true)
        .write(true)
        .truncate(false)
        .open(p)?;
    f.try_lock().context("cache writer busy")?;
    Ok(f)
}
#[derive(Serialize, Deserialize, Debug)]
pub struct Entry {
    pub key: String,
    pub id: String,
    pub source: PathBuf,
    pub profile: Profile,
    pub start: i64,
    pub end: i64,
    pub pts: Vec<i64>,
    pub mapped: Vec<i64>,
    pub video_sha256: String,
    pub bytes: u64,
}
impl Entry {
    pub fn name(&self) -> String {
        format!("{}-{}", self.key, self.video_sha256)
    }
    pub fn movie(&self, r: &Path) -> PathBuf {
        r.join(self.name() + ".mov")
    }
    pub fn meta(&self, r: &Path) -> PathBuf {
        r.join(self.name() + ".json")
    }
    pub fn verify(&self, r: &Path) -> Result<()> {
        let p = self.movie(r);
        ensure!(
            regular(&p) && p.metadata()?.len() == self.bytes && digest(&p)? == self.video_sha256,
            "damaged proxy"
        );
        Ok(())
    }
    /// Under the cache writer lock only. A read/permission error is not evidence
    /// of corruption. Leave links, non-files and unrecognized neighbors alone.
    pub fn retire_damaged(&self, r: &Path) -> Result<bool> {
        let movie = self.movie(r);
        let present = match movie.symlink_metadata() {
            Ok(m) => {
                ensure!(m.is_file() && !linked(&m), "unsafe proxy file");
                if m.len() == self.bytes && digest(&movie)? == self.video_sha256 {
                    return Ok(false);
                }
                true
            }
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => false,
            Err(err) => return Err(err.into()),
        };
        let meta = self.meta(r);
        // Only list() admits a receipt with matching checksum, address and key.
        let owned = list(r, &self.key)?.iter().any(|e| e.meta(r) == meta);
        let retired = tempfile::Builder::new().prefix(".damaged-").tempdir_in(r)?;
        if present {
            fs::rename(&movie, retired.path().join("segment.mov"))?;
        }
        if owned {
            fs::rename(&meta, retired.path().join("segment.json"))?;
            retired.close()?;
        } else if present {
            // An orphan colliding with a newly verified content address has no
            // trusted receipt. Preserve it outside the reader's namespace.
            let _ = retired.keep();
        }
        Ok(true)
    }
    pub fn publish(&self, r: &Path, tmp: NamedTempFile) -> Result<()> {
        let p = self.movie(r);
        ensure!(
            tmp.as_file().metadata()?.len() == self.bytes
                && digest(tmp.path())? == self.video_sha256,
            "invalid replacement proxy"
        );
        let meta = self.meta(r);
        let owned = match meta.symlink_metadata() {
            Ok(m) => {
                ensure!(m.is_file() && !linked(&m), "unsafe proxy receipt");
                let ours = list(r, &self.key)?.iter().any(|e| e.meta(r) == meta);
                if !ours {
                    let orphan = tempfile::Builder::new()
                        .prefix(".unrecognized-")
                        .tempdir_in(r)?;
                    fs::rename(&meta, orphan.path().join("receipt.json"))?;
                    let _ = orphan.keep();
                }
                ours
            }
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => false,
            Err(err) => return Err(err.into()),
        };
        if !p.try_exists()? || self.retire_damaged(r)? {
            tmp.as_file().sync_all()?;
            tmp.persist_noclobber(p)?;
        }
        self.verify(r)?;
        let mut f = NamedTempFile::new_in(r)?;
        let body = serde_json::to_vec(self)?;
        writeln!(f, "{}", hash(&body))?;
        f.write_all(&body)?;
        f.as_file().sync_all()?;
        if owned && regular(&meta) {
            f.persist(meta)?;
        } else {
            f.persist_noclobber(meta)?;
        }
        ensure!(
            list(r, &self.key)?
                .iter()
                .any(|item| item.name() == self.name()),
            "unreadable published proxy receipt"
        );
        Ok(())
    }
    pub fn touch(&self, r: &Path) {
        let _ = File::options()
            .write(true)
            .open(self.meta(r))
            .and_then(|f| f.set_modified(std::time::SystemTime::now()));
    }
    fn remove(&self, r: &Path) -> Result<()> {
        let p = self.movie(r);
        if p.exists() {
            self.verify(r)?;
            fs::remove_file(p)?;
        }
        fs::remove_file(self.meta(r))?;
        Ok(())
    }
}
pub fn list(r: &Path, prefix: &str) -> Result<Vec<Entry>> {
    ensure!(!linked(&r.symlink_metadata()?), "unsafe cache");
    let mut out = vec![];
    for file in fs::read_dir(r)? {
        let path = file?.path();
        let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
            continue;
        };
        if !name.starts_with(prefix)
            || !name.ends_with(".json")
            || name.len() != 134
            || !regular(&path)
        {
            continue;
        }
        let Ok(bytes) = fs::read(&path) else { continue };
        if bytes.len() < 66 || hash(&bytes[65..]).as_bytes() != &bytes[..64] {
            continue;
        }
        let Ok(e) = serde_json::from_slice::<Entry>(&bytes[65..]) else {
            continue;
        };
        if e.key.len() == 64
            && e.video_sha256.len() == 64
            && e.key
                .bytes()
                .chain(e.video_sha256.bytes())
                .all(|c| c.is_ascii_hexdigit())
            && e.meta(r) == path
            && e.key == key(&e.id, &e.profile, e.start, e.end)
            && !e.pts.is_empty()
            && e.pts.len() == e.mapped.len()
        {
            out.push(e)
        }
    }
    out.sort_by_key(|e| e.meta(r).metadata().and_then(|m| m.modified()).ok());
    Ok(out)
}
pub fn trim(r: &Path, cap: u64) -> Result<()> {
    let all = list(r, "")?;
    let mut total = all.iter().map(|e| e.bytes).sum::<u64>();
    for e in all {
        if total <= cap {
            break;
        }
        // A corrupt receipt-owned movie in a different range must not
        // permanently block this range. Never touch a foreign file or link.
        if e.remove(r).is_ok() || e.retire_damaged(r).unwrap_or(false) {
            total -= e.bytes
        }
    }
    ensure!(
        total <= cap,
        "cache full or damaged, preserved unverified files"
    );
    Ok(())
}
pub fn relocate(r: &Path, to: &Path) -> Result<()> {
    let dest = root(to)?;
    ensure!(dest != r, "same cache");
    let _lock = lock(&dest)?;
    for e in list(r, "")? {
        e.verify(r)?;
        let mut tmp = NamedTempFile::new_in(&dest)?;
        std::io::copy(&mut File::open(e.movie(r))?, &mut tmp)?;
        ensure!(digest(tmp.path())? == e.video_sha256, "copy failed");
        e.publish(&dest, tmp)?;
        e.verify(&dest)?;
        e.remove(r)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(body: &[u8]) -> Entry {
        let profile = Profile {
            height: 80,
            gop: 1,
            crf: 24,
        };
        Entry {
            key: key("source", &profile, 0, 1000000),
            id: "source".to_string(),
            source: "original.mp4".into(),
            profile,
            start: 0,
            end: 1000000,
            pts: vec![0],
            mapped: vec![0],
            video_sha256: hash(body),
            bytes: body.len() as u64,
        }
    }

    fn staged(r: &Path, data: &[u8]) -> NamedTempFile {
        let mut tmp = NamedTempFile::new_in(r).unwrap();
        tmp.write_all(data).unwrap();
        tmp
    }

    #[test]
    fn same_address_recovers_length_and_digest_damage_without_touching_neighbors() -> Result<()> {
        let base = tempfile::tempdir()?;
        let r = root(base.path())?;
        let _lock = lock(&r)?;
        let body = b"original proxy";
        let e = entry(body);
        e.publish(&r, staged(&r, body))?;
        let unrelated = r.join("other.mov");
        fs::write(&unrelated, b"not a cache entry")?;
        for damaged in [&b"short"[..], &b"modified proxy"[..]] {
            fs::write(e.movie(&r), damaged)?;
            assert!(e.verify(&r).is_err());
            e.publish(&r, staged(&r, body))?;
            e.verify(&r)?;
            assert_eq!(list(&r, "")?.len(), 1);
            assert_eq!(fs::read(e.movie(&r))?, body);
            assert_eq!(fs::read(&unrelated)?, b"not a cache entry");
        }
        Ok(())
    }

    #[test]
    fn a_bad_candidate_never_replaces_a_verified_segment_or_an_unsafe_path() -> Result<()> {
        let base = tempfile::tempdir()?;
        let r = root(base.path())?;
        let _lock = lock(&r)?;
        let e = entry(b"valid");
        e.publish(&r, staged(&r, b"valid"))?;
        assert!(e.publish(&r, staged(&r, b"wrong")).is_err());
        e.verify(&r)?;
        fs::remove_file(e.movie(&r))?;
        fs::create_dir(e.movie(&r))?;
        assert!(e.retire_damaged(&r).is_err());
        assert!(e.movie(&r).is_dir());
        assert!(e.meta(&r).is_file());
        Ok(())
    }

    #[test]
    fn untrusted_receipts_are_preserved_and_other_damaged_segments_release_their_budget()
    -> Result<()> {
        let base = tempfile::tempdir()?;
        let r = root(base.path())?;
        let _lock = lock(&r)?;
        let e = entry(b"valid");
        e.publish(&r, staged(&r, b"valid"))?;
        fs::write(e.meta(&r), b"unknown")?;
        e.publish(&r, staged(&r, b"valid"))?;
        let kept = fs::read_dir(&r)?.flatten().any(|child| {
            fs::read(child.path().join("receipt.json")).is_ok_and(|body| body == b"unknown")
        });
        assert!(kept);
        fs::write(e.movie(&r), b"wrong")?;
        trim(&r, 0)?;
        assert!(list(&r, "")?.is_empty());
        assert!(!e.movie(&r).exists());
        Ok(())
    }
}
