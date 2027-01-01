mod video;
use anyhow::{Result, ensure};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs::File, io::Read, path::Path};

pub const BLOCK: usize = 8192;
const MAX_MS: usize = 86_400_000;
const APP: i64 = 0x54424d31;
pub struct Index(Connection);

pub fn identity(path: &Path) -> Result<String> {
    let mut f = File::open(path)?;
    let before = f.metadata()?;
    ensure!(before.is_file());
    let mut hash = Sha256::new();
    let mut buf = vec![0; 262144];
    let mut size = 0;
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hash.update(&buf[..n]);
        size += n as u64;
    }
    let after = path.metadata()?;
    ensure!(
        size == before.len() && after.len() == size && before.modified()? == after.modified()?,
        "source changed"
    );
    Ok(format!("{:x}", hash.finalize()))
}

// A bucket stores energy, not the mean of child RMS values.
#[derive(Clone, Copy, Default)]
struct Bin {
    lo: i16,
    hi: i16,
    energy: u64,
    count: u32,
}
impl Bin {
    fn merge(&mut self, b: Self) {
        if b.count == 0 {
            return;
        }
        if self.count == 0 {
            *self = b;
            return;
        }
        self.lo = self.lo.min(b.lo);
        self.hi = self.hi.max(b.hi);
        self.energy += b.energy;
        self.count += b.count;
    }
}
// Only persist five exact levels. For the others combine adjacent buckets
// using integer energies, including the actual sample count in the last bin.
const LEVELS: [usize; 5] = [1, 16, 256, 2048, BLOCK];
fn width(step: usize) -> usize {
    // 48 * step * 32768^2 fits in 36 + log2(step) bits.
    4 + (36 + step.ilog2() as usize).div_ceil(8)
}
fn pack(bins: &[Bin], step: usize) -> Vec<u8> {
    let w = width(step);
    let silent = bins.iter().all(|b| b.energy == 0);
    let mut out = Vec::with_capacity(6 + if silent { 0 } else { w * bins.len() });
    out.extend((bins.len() as u16).to_le_bytes());
    out.extend(bins.last().unwrap().count.to_le_bytes());
    if !silent {
        for b in bins {
            out.extend(b.lo.to_le_bytes());
            out.extend(b.hi.to_le_bytes());
            out.extend(&b.energy.to_le_bytes()[..w - 4]);
        }
    }
    out
}
fn unpack(raw: &[u8], step: usize, max: usize, mut accept: impl FnMut(usize, Bin)) -> Result<()> {
    ensure!(raw.len() >= 6, "short index page");
    let n = u16::from_le_bytes(raw[..2].try_into()?) as usize;
    let tail = u32::from_le_bytes(raw[2..6].try_into()?);
    let w = width(step);
    ensure!(
        (1..=max).contains(&n)
            && tail > 0
            && tail <= 48 * step as u32
            && (raw.len() == 6 || raw.len() == 6 + n * w),
        "invalid index page"
    );
    for i in 0..n {
        let mut b = Bin {
            count: if i + 1 == n { tail } else { 48 * step as u32 },
            ..Bin::default()
        };
        if raw.len() > 6 {
            let v = &raw[6 + i * w..6 + (i + 1) * w];
            b.lo = i16::from_le_bytes(v[..2].try_into()?);
            b.hi = i16::from_le_bytes(v[2..4].try_into()?);
            let mut energy = [0; 8];
            energy[..w - 4].copy_from_slice(&v[4..]);
            b.energy = u64::from_le_bytes(energy);
        }
        accept(i, b)
    }
    Ok(())
}
fn checksum(id: &str, key: &str, pos: usize, b: &[u8]) -> Vec<u8> {
    let mut h = Sha256::new();
    h.update(id);
    h.update(key);
    h.update((pos as u64).to_le_bytes());
    h.update(b);
    h.finalize().to_vec()
}
fn put(db: &Connection, id: &str, key: &str, pos: usize, b: &[u8]) -> Result<()> {
    db.execute(
        "INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?,unixepoch())",
        params![id, key, pos, b, checksum(id, key, pos, b)],
    )?;
    Ok(())
}
fn number(v: &Value, name: &str, max: usize) -> Result<usize> {
    let n = v[name]
        .as_u64()
        .ok_or_else(|| anyhow::anyhow!("missing {name}"))?;
    ensure!(n <= max as u64, "invalid {name}");
    Ok(n as usize)
}
impl Index {
    pub fn open(root: &Path, mb: u32) -> Result<Self> {
        ensure!((8..=65536).contains(&mb));
        std::fs::create_dir_all(root)?;
        let path = root.join("tubai-media-v3.sqlite");
        let fresh = match File::create_new(&path) {
            Ok(_) => true,
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => false,
            Err(e) => return Err(e.into()),
        };
        let db = Connection::open(path)?;
        db.busy_timeout(std::time::Duration::from_millis(500))?;
        if fresh {
            db.execute_batch(&format!("PRAGMA auto_vacuum=FULL; BEGIN; PRAGMA application_id={APP}; PRAGMA user_version=3;
 CREATE TABLE pages(id TEXT,k TEXT,p INTEGER,b BLOB,s BLOB,at INTEGER,PRIMARY KEY(id,k,p)) WITHOUT ROWID; COMMIT;"))?;
        }
        ensure!(
            db.query_row("PRAGMA application_id", [], |r| r.get::<_, i64>(0))? == APP
                && db.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))? == 3,
            "foreign or damaged cache, choose a new directory"
        );
        db.execute_batch(&format!("PRAGMA trusted_schema=OFF; PRAGMA cache_size=-8192; PRAGMA mmap_size=0; PRAGMA max_page_count={};",mb*256))?;
        Ok(Self(db))
    }
    fn wave(&mut self, id: &str, q: &Value, data: &[u8]) -> Result<Value> {
        let track = number(q, "track", 65535)?;
        let pos = number(q, "block", MAX_MS / BLOCK)?;
        let channels = number(q, "channels", 16)?;
        ensure!(
            channels > 0
                && !data.is_empty()
                && data.len().is_multiple_of(2 * channels)
                && data.len() <= BLOCK * 48 * 2 * channels
        );
        let tx = self.0.transaction()?;
        for ch in 0..channels {
            let mut bins = Vec::with_capacity(BLOCK);
            for frames in data.chunks(96 * channels) {
                let mut bin = Bin::default();
                for frame in frames.chunks_exact(2 * channels) {
                    let x = i16::from_le_bytes([frame[ch * 2], frame[ch * 2 + 1]]);
                    bin.merge(Bin {
                        lo: x,
                        hi: x,
                        energy: (x as i64 * x as i64) as u64,
                        count: 1,
                    });
                }
                bins.push(bin);
            }
            let mut previous = 1;
            for step in LEVELS {
                if step > previous {
                    bins = bins
                        .chunks(step / previous)
                        .map(|chunk| {
                            let mut group = Bin::default();
                            for b in chunk {
                                group.merge(*b);
                            }
                            group
                        })
                        .collect();
                }
                previous = step;
                let key = format!("w/{track}/{ch}/{step}");
                let pages = if step == 1 { 4 } else { 1 };
                let size = BLOCK / step / pages;
                if bins.len().div_ceil(size) < pages {
                    tx.execute(
                        "DELETE FROM pages WHERE id=? AND k=? AND p>=? AND p<?",
                        params![
                            id,
                            key,
                            pos * pages + bins.len().div_ceil(size),
                            (pos + 1) * pages
                        ],
                    )?;
                }
                for (i, chunk) in bins.chunks(size).enumerate() {
                    let raw = pack(chunk, step);
                    let pos = pos * pages + i;
                    // Compare the complete packed representation. References never
                    // cross a transaction, source, track, time block or scale.
                    let duplicate = ch > 0
                        && tx.query_row(
                            "SELECT b=? FROM pages WHERE id=? AND k=? AND p=?",
                            params![&raw, id, format!("w/{track}/0/{step}"), pos],
                            |r| r.get::<_, bool>(0),
                        )?;
                    put(&tx, id, &key, pos, if duplicate { &[0] } else { &raw })?;
                }
            }
        }
        put(
            &tx,
            id,
            &format!("done/{track}"),
            pos,
            &(data.len() as u64).to_le_bytes(),
        )?;
        tx.commit()?;
        Ok(json!(pos))
    }
    fn query(&self, id: &str, q: &Value) -> Result<Value> {
        let track = number(q, "track", 65535)?;
        let ch = number(q, "channel", 15)?;
        let start = number(q, "start", MAX_MS)?;
        let end = number(q, "end", MAX_MS)?;
        let pixels = number(q, "pixels", 8192)?;
        ensure!(start < end && pixels > 0);
        let step = 1usize << ((end - start) / pixels).clamp(1, BLOCK).ilog2();
        let first = start / step;
        let last = end.div_ceil(step);
        let mut bins = vec![Bin::default(); last - first];
        let stored = *LEVELS.iter().rev().find(|&&x| x <= step).unwrap();
        let key = format!("w/{track}/{ch}/{stored}");
        let mut stmt = self
            .0
            .prepare_cached("SELECT p,b,s FROM pages WHERE id=? AND k=? AND p BETWEEN ? AND ?")?;
        let span = if stored == 1 { BLOCK / 4 } else { BLOCK };
        let mut rows = stmt.query(params![id, key, start / span, (end - 1) / span])?;
        while let Some(row) = rows.next()? {
            let pos: usize = row.get(0)?;
            let mut raw = row.get_ref(1)?.as_blob()?;
            ensure!(
                checksum(id, &key, pos, raw) == row.get_ref(2)?.as_blob()?,
                "corrupt block {}",
                pos * span / BLOCK
            );
            let other;
            if raw == [0] && ch > 0 {
                let original = format!("w/{track}/0/{stored}");
                let (payload, sum): (Vec<u8>, Vec<u8>) = self.0.query_row(
                    "SELECT b,s FROM pages WHERE id=? AND k=? AND p=?",
                    params![id, original, pos],
                    |r| Ok((r.get(0)?, r.get(1)?)),
                )?;
                ensure!(
                    checksum(id, &original, pos, &payload) == sum,
                    "corrupt block {}",
                    pos * span / BLOCK
                );
                other = payload;
                raw = &other;
            }
            unpack(raw, stored, span / stored, |i, b| {
                let j = (pos * span + i * stored) / step;
                if (first..last).contains(&j) {
                    bins[j - first].merge(b);
                }
            })?;
        }
        let mut out = Vec::with_capacity(bins.len() * 8);
        for b in bins {
            let rms = if b.count == 0 {
                -1.0
            } else {
                (b.energy as f64 / b.count as f64).sqrt() as f32
            };
            out.extend(b.lo.to_le_bytes());
            out.extend(b.hi.to_le_bytes());
            out.extend(rms.to_le_bytes());
        }
        use base64::Engine;
        Ok(
            json!({"step":step,"start":first*step,"bins":base64::engine::general_purpose::STANDARD.encode(out)}),
        )
    }
    pub fn run(&mut self, q: &Value, data: &[u8]) -> Result<Value> {
        let op = q["op"].as_str().unwrap_or("");
        if op == "plan" {
            return video::plan(q);
        }
        if op == "hash" {
            return Ok(json!(identity(Path::new(
                q["path"].as_str().unwrap_or("")
            ))?));
        }
        if op == "trim" {
            let limit = number(q, "bytes", 65536 * 1024 * 1024)?;
            return self.trim(limit, None);
        }
        let result = self.execute(q, data);
        if let Err(ref err) = result
            && let Some(sql) = err.downcast_ref::<rusqlite::Error>()
            && sql.sqlite_error_code() == Some(rusqlite::ErrorCode::DiskFull)
            && matches!(op, "put" | "packets" | "wave")
        {
            // One retry. Never evict the source currently being generated.
            let cap: usize = self
                .0
                .query_row("PRAGMA max_page_count", [], |r| r.get(0))?;
            self.trim(cap * 2048, q["id"].as_str())?;
            return self.execute(q, data);
        }
        result
    }
    fn trim(&mut self, limit: usize, keep: Option<&str>) -> Result<Value> {
        let tx = self.0.transaction()?;
        // Source groups are indivisible so markers cannot outlive their pages.
        tx.execute("WITH sizes AS (SELECT id,sum(length(b)) AS n,max(at) AS recent FROM pages GROUP BY id),
         ranked AS (SELECT id,sum(n) OVER (ORDER BY id IS ? DESC,recent DESC,id) AS total FROM sizes)
         DELETE FROM pages WHERE id IN (SELECT id FROM ranked WHERE total>? AND id IS NOT ?)",params![keep,limit,keep])?;
        let size: usize =
            tx.query_row("SELECT coalesce(sum(length(b)),0) FROM pages", [], |r| {
                r.get(0)
            })?;
        tx.commit()?;
        Ok(json!(size))
    }
    fn execute(&mut self, q: &Value, data: &[u8]) -> Result<Value> {
        let op = q["op"].as_str().unwrap_or("");
        let id = q["id"].as_str().unwrap_or("");
        ensure!(id.len() == 64 && id.bytes().all(|v| v.is_ascii_hexdigit()));
        match op {
            "packets" => return video::index(&mut self.0, id, q, data),
            "wave" => return self.wave(id, q, data),
            "view" => return self.query(id, q),
            "missing" => {
                let track = number(q, "track", 65535)?;
                let first = number(q, "first", MAX_MS / BLOCK)?;
                let last = number(q, "last", MAX_MS / BLOCK)?;
                ensure!(first <= last);
                let key = format!("done/{track}");
                let mut stmt = self.0.prepare_cached(
                    "SELECT p,b,s FROM pages WHERE id=? AND k=? AND p BETWEEN ? AND ? ORDER BY p",
                )?;
                let mut rows = stmt.query(params![id, key, first, last])?;
                let mut next = first;
                while let Some(row) = rows.next()? {
                    let pos: usize = row.get(0)?;
                    if pos != next
                        || checksum(id, &key, pos, row.get_ref(1)?.as_blob()?)
                            != row.get_ref(2)?.as_blob()?
                    {
                        break;
                    }
                    next += 1;
                }
                return Ok(json!(next));
            }
            _ => {}
        }
        let key = q["key"].as_str().unwrap_or("");
        ensure!(
            key.len() <= 128
                && matches!(
                    key.split('/').next(),
                    Some("meta" | "gop" | "pts" | "thumb" | "done")
                )
        );
        let pos = number(q, "pos", i64::MAX as usize)?;
        match op {
            "put" => {
                ensure!(!key.starts_with("done") && data.len() <= 4194304);
                put(&self.0, id, key, pos, data)?;
                Ok(json!(true))
            }
            "get" | "prev" => {
                let sql = if op == "prev" {
                    "SELECT p,b,s FROM pages WHERE id=? AND k=? AND p<=? ORDER BY p DESC LIMIT 1"
                } else {
                    "SELECT p,b,s FROM pages WHERE id=? AND k=? AND p=?"
                };
                let row = self
                    .0
                    .query_row(sql, params![id, key, pos], |r| {
                        Ok((
                            r.get::<_, usize>(0)?,
                            r.get::<_, Vec<u8>>(1)?,
                            r.get::<_, Vec<u8>>(2)?,
                        ))
                    })
                    .optional()?;
                if let Some((p, b, s)) = row
                    && checksum(id, key, p, &b) == s
                {
                    use base64::Engine;
                    return Ok(
                        json!({"pos":p,"data":base64::engine::general_purpose::STANDARD.encode(b)}),
                    );
                }
                Ok(Value::Null)
            }
            _ => anyhow::bail!("unknown request"),
        }
    }
}
#[cfg(test)]
mod tests;
