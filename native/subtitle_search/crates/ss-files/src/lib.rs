//! Reads subtitle files, saved 2ByteASR projects and glossaries. Everything here only reads, except [`write_srt`] and
//! [`write_rows`], which refuse to overwrite.

mod glossary;
mod project;
mod subtitles;

pub use glossary::read_glossary;
pub use project::read_project;
pub use subtitles::{read_ass, read_rows, read_srt, write_rows, write_srt};

use ss_core::{ProjectInfo, Row};
use std::path::Path;

pub struct Source {
    pub info: ProjectInfo,
    pub rows: Vec<Row>,
}

/// A file as text. Subtitle files come in several encodings; what is not UTF-8 or UTF-16 is refused, never guessed.
fn text(path: &Path) -> Result<String, String> {
    let bytes = std::fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let wide = |order: fn([u8; 2]) -> u16| String::from_utf16(&bytes[2..].chunks_exact(2).map(|c| order([c[0], c[1]])).collect::<Vec<_>>())
        .map_err(|_| format!("{}: damaged UTF-16", path.display()));
    match &bytes[..] {
        [0xFF, 0xFE, ..] => wide(u16::from_le_bytes),
        [0xFE, 0xFF, ..] => wide(u16::from_be_bytes),
        [0xEF, 0xBB, 0xBF, rest @ ..] => String::from_utf8(rest.to_vec()).map_err(|_| format!("{}: not UTF-8", path.display())),
        _ => String::from_utf8(bytes).map_err(|_| format!("{}: not UTF-8; convert the file first", path.display())),
    }
}

/// What a file held when it was read: size and content.
pub fn stamp(path: &Path) -> Result<String, String> {
    let bytes = std::fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
    Ok(format!("{}-{:016x}", bytes.len(), xxhash_rust::xxh3::xxh3_64(&bytes)))
}

/// Reads any known kind of file as one project. A subtitle file is its own project, named by its path.
pub fn read(path: &Path) -> Result<Source, String> {
    let kind = path.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
    let mut source = match kind.as_str() {
        "2byteproj" | "json" => read_project(&text(path)?)?,
        "srt" | "vtt" => plain(path, read_srt(&text(path)?)?),
        "ass" | "ssa" => plain(path, read_ass(&text(path)?)?),
        "jsonl" => plain(path, read_rows(&text(path)?)?),
        _ => return Err(format!("{}: unknown kind of file", path.display())),
    };
    source.info.stamp = stamp(path)?;
    if source.info.name.is_empty() {
        source.info.name = path.file_stem().unwrap_or_default().to_string_lossy().into();
    }
    Ok(source)
}

fn plain(path: &Path, rows: Vec<Row>) -> Source {
    let whole = std::path::absolute(path).unwrap_or(path.into());
    Source { info: ProjectInfo { project_id: whole.to_string_lossy().into(), ..Default::default() }, rows }
}
