//! The index as a file. A cache like any other: when anything about it is off, it is thrown away and built again.

use crate::index::{Attr, Index, Meta, ProjectInfo};
use crate::postings::Base;
use serde::{Deserialize, Serialize};
use std::io::{self, Write};
use std::path::Path;
use xxhash_rust::xxh3::{Xxh3, xxh3_64};

const MAGIC: &[u8; 8] = b"SSIDX\0\0\x01";

/// Changes when the folding, the readings or the key layout change: an older file would answer differently.
pub fn data_version() -> u64 {
    const LAYOUT: u64 = 1;
    xxh3_64(include_bytes!("../data/fold.txt")) ^ xxh3_64(include_bytes!("../data/pinyin.txt")).rotate_left(13) ^ LAYOUT
}

#[derive(Debug)]
pub enum OpenError {
    Io(io::Error),
    /// Not an index file, or cut short, or its checksum does not match.
    Damaged(String),
    /// Made by another version of the tables or the format.
    Outdated,
}

impl std::fmt::Display for OpenError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            OpenError::Io(e) => write!(f, "{e}"),
            OpenError::Damaged(why) => write!(f, "damaged index: {why}"),
            OpenError::Outdated => f.write_str("index made by another version"),
        }
    }
}

impl std::error::Error for OpenError {}

impl From<io::Error> for OpenError {
    fn from(e: io::Error) -> Self {
        OpenError::Io(e)
    }
}

#[derive(Serialize, Deserialize)]
struct Head {
    projects: Vec<Option<ProjectInfo>>,
    attrs: Vec<Attr>,
    base_docs: u32,
}

struct Out<W: Write> {
    to: W,
    sum: Xxh3,
}

impl<W: Write> Out<W> {
    fn section(&mut self, bytes: &[u8]) -> io::Result<()> {
        for part in [&(bytes.len() as u64).to_le_bytes()[..], bytes] {
            self.sum.update(part);
            self.to.write_all(part)?;
        }
        Ok(())
    }

    fn numbers<const N: usize>(&mut self, values: impl ExactSizeIterator<Item = [u8; N]>) -> io::Result<()> {
        let mut bytes = Vec::with_capacity(values.len() * N);
        values.for_each(|v| bytes.extend_from_slice(&v));
        self.section(&bytes)
    }
}

struct In<'a>(&'a [u8]);

impl<'a> In<'a> {
    fn section(&mut self) -> Result<&'a [u8], OpenError> {
        let short = || OpenError::Damaged("cut short".into());
        let (head, rest) = self.0.split_at_checked(8).ok_or_else(short)?;
        let size = u64::from_le_bytes(head.try_into().unwrap()) as usize;
        let (body, rest) = rest.split_at_checked(size).ok_or_else(short)?;
        self.0 = rest;
        Ok(body)
    }

    fn numbers<const N: usize, T>(&mut self, read: impl Fn([u8; N]) -> T) -> Result<Vec<T>, OpenError> {
        Ok(self.section()?.chunks_exact(N).map(|c| read(c.try_into().unwrap())).collect())
    }
}

impl Index {
    /// Writes beside `path` and renames, so a crash leaves the old file or the new one.
    pub fn save(&self, path: &Path) -> io::Result<u64> {
        let part = path.with_extension(format!("part-{}", std::process::id()));
        let result = (|| {
            let file = std::fs::File::create(&part)?;
            let mut out = Out { to: io::BufWriter::with_capacity(1 << 20, file), sum: Xxh3::new() };
            out.to.write_all(MAGIC)?;
            out.to.write_all(&data_version().to_le_bytes())?;
            out.section(&serde_json::to_vec(&Head { projects: self.projects.clone(), attrs: self.attrs.clone(), base_docs: self.base.docs })?)?;
            out.section(self.bytes.as_bytes())?;
            out.numbers(self.ends.iter().map(|v| v.to_le_bytes()))?;
            out.numbers(self.meta.iter().map(|m| {
                let mut b = [0u8; 23];
                b[..8].copy_from_slice(&m.start.to_le_bytes());
                b[8..16].copy_from_slice(&m.end.to_le_bytes());
                b[16..20].copy_from_slice(&m.attr.to_le_bytes());
                b[20..22].copy_from_slice(&m.id_len.to_le_bytes());
                b[22] = m.protect;
                b
            }))?;
            out.numbers(self.order.iter().map(|v| v.to_le_bytes()))?;
            out.numbers(self.base.keys.iter().map(|v| v.to_le_bytes()))?;
            out.numbers(self.base.ends.iter().map(|v| v.to_le_bytes()))?;
            out.numbers(self.base.counts.iter().map(|v| v.to_le_bytes()))?;
            out.section(&self.base.data)?;
            let sum = out.sum.digest();
            out.to.write_all(&sum.to_le_bytes())?;
            let file = out.to.into_inner().map_err(|e| e.into_error())?;
            file.sync_all()?;
            Ok(file.metadata()?.len())
        })();
        match result {
            Ok(size) => std::fs::rename(&part, path).map(|()| size),
            Err(e) => {
                let _ = std::fs::remove_file(&part);
                Err(e)
            }
        }
    }

    pub fn open(path: &Path) -> Result<Index, OpenError> {
        let all = std::fs::read(path)?;
        if all.len() < 24 || &all[..8] != MAGIC {
            return Err(OpenError::Damaged("not an index file".into()));
        }
        if all[8..16] != data_version().to_le_bytes() {
            return Err(OpenError::Outdated);
        }
        let (body, sum) = all[16..].split_at(all.len() - 24);
        if xxh3_64(body) != u64::from_le_bytes(sum.try_into().unwrap()) {
            return Err(OpenError::Damaged("checksum".into()));
        }
        let mut input = In(body);
        let bad = |e: &dyn std::fmt::Display| OpenError::Damaged(e.to_string());
        let head: Head = serde_json::from_slice(input.section()?).map_err(|e| bad(&e))?;
        let bytes = String::from_utf8(input.section()?.to_vec()).map_err(|e| bad(&e))?;
        let ends = input.numbers(u64::from_le_bytes)?;
        let meta = input.numbers(|b: [u8; 23]| Meta {
            start: i64::from_le_bytes(b[..8].try_into().unwrap()),
            end: i64::from_le_bytes(b[8..16].try_into().unwrap()),
            attr: u32::from_le_bytes(b[16..20].try_into().unwrap()),
            id_len: u16::from_le_bytes(b[20..22].try_into().unwrap()),
            protect: b[22],
        })?;
        let order = input.numbers(u32::from_le_bytes)?;
        let base = Base {
            docs: head.base_docs,
            keys: input.numbers(u64::from_le_bytes)?,
            ends: input.numbers(u32::from_le_bytes)?,
            counts: input.numbers(u32::from_le_bytes)?,
            data: input.section()?.to_vec(),
        };
        Ok(Index::restored(head.projects, head.attrs, bytes, ends, meta, order, base))
    }
}
