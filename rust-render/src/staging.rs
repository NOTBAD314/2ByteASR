//! Only recover our own marked, abandoned, flat directories in this output folder.
use std::{
    fs::{self, File},
    io::{self, Write},
    path::Path,
};
const MARK: &str = ".twobyte-owner-v1";
const PREFIX: &str = ".twobyte-render-";
fn known(name: &str) -> bool {
    if matches!(
        name,
        MARK | "movie.ass" | "movie.mp4" | "video.ffconcat" | "mix.txt"
    ) {
        return true;
    }
    let Some((stem, ext)) = name.split_once('.') else {
        return false;
    };
    let digits = |n: &str| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit());
    [("video", "txt"), ("v", "mp4"), ("a", "pcm")]
        .iter()
        .any(|(p, e)| ext == *e && stem.strip_prefix(p).is_some_and(digits))
        || (matches!(ext, "txt" | "pcm")
            && stem
                .strip_prefix("track")
                .is_some_and(|n| n.split('_').all(digits)))
}
fn recover(dir: &Path) -> io::Result<()> {
    let marker = dir.join(MARK);
    if !marker.symlink_metadata()?.is_file() {
        return Ok(());
    }
    use std::io::Read;
    let mut lock = File::options().read(true).write(true).open(&marker)?;
    let expected = dir.as_os_str().as_encoded_bytes();
    let mut bytes = vec![0; expected.len()];
    if lock.try_lock().is_err()
        || lock.metadata()?.len() != expected.len() as u64
        || lock.read_exact(&mut bytes).is_err()
        || bytes != expected
    {
        return Ok(());
    }
    let mut files = vec![];
    for f in fs::read_dir(dir)? {
        let f = f?;
        if !f.file_type()?.is_file() || !known(&f.file_name().to_string_lossy()) {
            return Ok(());
        }
        if f.path() != marker {
            files.push(f.path());
        }
    }
    for file in files {
        fs::remove_file(file)?;
    }
    fs::remove_file(marker)?;
    fs::remove_dir(dir)
}
pub fn create(parent: &Path) -> io::Result<(tempfile::TempDir, File)> {
    if let Ok(entries) = fs::read_dir(parent) {
        for f in entries.flatten() {
            if f.file_name().to_string_lossy().starts_with(PREFIX)
                && f.file_type().is_ok_and(|t| t.is_dir())
            {
                let _ = recover(&f.path());
            }
        }
    }
    let dir = tempfile::Builder::new().prefix(PREFIX).tempdir_in(parent)?;
    let mut guard = File::create_new(dir.path().join(MARK))?;
    guard.try_lock()?;
    guard.write_all(dir.path().as_os_str().as_encoded_bytes())?;
    Ok((dir, guard))
}
#[test]
fn skip_active_and_unrecognized() {
    let parent = tempfile::tempdir().unwrap();
    let (a, lock) = create(parent.path()).unwrap();
    let path = a.keep();
    fs::write(path.join("movie.ass"), "").unwrap();
    recover(&path).unwrap();
    assert!(path.exists());
    drop(lock);
    fs::write(path.join("user.txt"), "").unwrap();
    recover(&path).unwrap();
    assert!(path.join("movie.ass").exists());
    fs::remove_file(path.join("user.txt")).unwrap();
    recover(&path).unwrap();
    assert!(!path.exists());
}
