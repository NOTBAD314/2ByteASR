//! Preview video overlay only. The caller retains the canonical Studio row.
use anyhow::{Context, Result, bail, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    fs,
    path::{Path, PathBuf},
};
mod cache;
mod encode;
use cache::*;

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Profile {
    pub height: u32,
    pub gop: u32,
    pub crf: u32,
}
impl Profile {
    fn check(&self) -> Result<()> {
        ensure!(
            (64..=2160).contains(&self.height)
                && self.height.is_multiple_of(2)
                && (1..=300).contains(&self.gop)
                && (10..=40).contains(&self.crf),
            "bad profile"
        );
        Ok(())
    }
}
fn key(id: &str, p: &Profile, a: i64, b: i64) -> String {
    hash(serde_json::to_vec(&(id, p, a, b)).unwrap())
}
#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    pub source: PathBuf,
    pub id: String,
    pub guard: String,
    pub content_id: Option<String>,
    pub profile: Profile,
    pub origin_us: i64,
    pub duration_us: i64,
    pub segment_us: i64,
}
fn original(path: &Path) -> Result<PathBuf> {
    let p = path
        .canonicalize()
        .context("Original media missing. Relink original before preview/export")?;
    ensure!(
        p.is_file()
            && !p
                .components()
                .any(|c| c.as_os_str().to_string_lossy().eq_ignore_ascii_case(DIR)),
        "expected original outside proxy store"
    );
    Ok(p)
}
impl Binding {
    fn validate(&self) -> Result<()> {
        self.profile.check()?;
        ensure!(
            self.duration_us > 0
                && self.duration_us < 1_000_000_000_000
                && self.origin_us.unsigned_abs() < 1_000_000_000_000_000
                && (self.segment_us >= 1_000_000 || self.segment_us == self.duration_us)
                && self.segment_us <= self.duration_us,
            "invalid bounds"
        );
        ensure!(
            self.guard == identity(&original(&self.source)?)?
                && hash(serde_json::to_vec(&(
                    self.content_id.as_ref().unwrap_or(&self.guard),
                    self.origin_us,
                    self.duration_us
                ))?) == self.id,
            "Original replaced. Relink and re-plan"
        );
        Ok(())
    }
    fn range(&self, t: i64) -> (i64, i64) {
        let a = t / self.segment_us * self.segment_us;
        (a, (a + self.segment_us).min(self.duration_us))
    }
}
fn binding(j: &Value) -> Result<Binding> {
    Ok(serde_json::from_value(j["binding"].clone())?)
}
fn path(j: &Value, k: &str) -> Result<PathBuf> {
    Ok(PathBuf::from(
        j[k].as_str()
            .with_context(|| format!("expected {k} path"))?,
    ))
}
fn plan(j: &Value) -> Result<Value> {
    let source = original(&path(j, "source")?)?;
    let mode = j["mode"].as_str().unwrap_or("auto");
    if mode == "off" {
        return Ok(json!({"decision":"original"}));
    }
    let signature = identity(&source)?;
    // Only a live, checked Media Index session may send this optional payload.
    // The Studio host never accepts this object from a project or a side file.
    let indexed = j.get("live_index");
    let info = match indexed {
        Some(index) => index["probe"].clone(),
        None => encode::probe(&source)?,
    };
    let v = info["streams"]
        .as_array()
        .context("streams")?
        .iter()
        .find(|s| s["codec_type"] == "video")
        .context("video")?;
    let time = |v: &Value| -> Result<i64> {
        Ok((v.as_str().context("missing timestamp")?.parse::<f64>()? * 1e6).round() as i64)
    };
    let origin_us = time(&info["format"]["start_time"]).unwrap_or(0);
    let duration_us = match (time(&v["duration"]), time(&v["start_time"])) {
        (Ok(d), Ok(s)) => d + s - origin_us,
        _ => time(&info["format"]["duration"])?,
    };
    let h = v["height"].as_u64().context("height")? as u32;
    let seek = j["seek_ms"].as_f64().unwrap_or(0.);
    let speed = j["decode_x"].as_f64().unwrap_or(f64::INFINITY);
    let costly = h > 1080
        || j["gop_ms"].as_u64().unwrap_or(0) > 2000
        || j["slow_storage"] == true
        || matches!(v["codec_name"].as_str(), Some("hevc" | "av1"));
    let cap = j["cap_bytes"].as_u64().unwrap_or(4 << 30);
    let pressure = cap < 512 * 1024 * 1024
        || j["free_bytes"].as_u64().unwrap_or(u64::MAX) < 2 * 1024 * 1024 * 1024;
    let mut p = match mode {
        "auto" if speed >= 1.2 && seek < if costly { 85. } else { 130. } => {
            return Ok(json!({"decision":"original","reason":"no measured stall","media":info}));
        }
        "auto" if pressure => Profile {
            height: 540,
            gop: 48,
            crf: 27,
        },
        "auto" => Profile {
            height: if h > 1440 { 720 } else { 540 },
            gop: 12,
            crf: 24,
        },
        "small" => Profile {
            height: 540,
            gop: 120,
            crf: 26,
        },
        "fast" => Profile {
            height: 540,
            gop: 1,
            crf: 24,
        },
        "quality" => Profile {
            height: 1080,
            gop: 12,
            crf: 17,
        },
        "custom" => serde_json::from_value(j["profile"].clone())?,
        _ => bail!("unknown mode"),
    };
    p.height = p.height.min(h) / 2 * 2;
    let segment_us = match j["segment_us"].as_i64().unwrap_or(10_000_000) {
        0 => duration_us,
        n if n >= 1_000_000 => n.min(duration_us),
        _ => bail!("segment below one second"),
    };
    // The content key matches Media Index SHA-256. Never accept an unverified
    // digest from a project. A provisional binding can serve the first segment.
    let content_id = if let Some(index) = indexed {
        let id = index["sha256"]
            .as_str()
            .context("missing verified content identity")?;
        ensure!(
            id.len() == 64 && id.bytes().all(|x| x.is_ascii_hexdigit()),
            "invalid identity"
        );
        Some(id.to_owned())
    } else if j["strong"] == true {
        Some(digest(&source)?)
    } else {
        None
    };
    let id = hash(serde_json::to_vec(&(
        content_id.as_ref().unwrap_or(&signature),
        origin_us,
        duration_us,
    ))?);
    let b = Binding {
        source,
        guard: signature,
        content_id,
        id,
        profile: p,
        origin_us,
        duration_us,
        segment_us,
    };
    b.validate()?;
    Ok(json!({"decision":"background","binding":b,"media":info}))
}
fn schedule(b: &Binding, j: &Value) -> Result<Vec<i64>> {
    let t = j["source_us"].as_i64().unwrap_or(0);
    ensure!((0..b.duration_us).contains(&t), "playhead outside source");
    let a = b.range(t).0;
    let edits = j["edits_us"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_i64)
        .filter(|x| (0..b.duration_us).contains(x))
        .map(|x| b.range(x).0)
        .collect::<std::collections::HashSet<_>>();
    let mut v = (0..b.duration_us)
        .step_by(b.segment_us as usize)
        .collect::<Vec<_>>();
    v.sort_by_key(|&x| (x != a, !edits.contains(&x), x.abs_diff(a)));
    v.truncate(j["limit"].as_u64().unwrap_or(u64::MAX) as usize);
    Ok(v)
}
fn build(j: &Value, r: &Path) -> Result<Value> {
    let b = binding(j)?;
    b.validate()?;
    let jobs = schedule(&b, j)?;
    let cap = j["cap_bytes"].as_u64().unwrap_or(4 << 30);
    let mut made = 0;
    let mut reserved = 0;
    let mut completed = 0;
    let mut repaired = 0;
    let start = std::time::Instant::now();
    trim(r, cap)?;
    let mut used = list(r, "")?.iter().map(|e| e.bytes).sum::<u64>();
    for (i, &a) in jobs.iter().enumerate() {
        let end = b.range(a).1;
        let k = key(&b.id, &b.profile, a, end);
        let mut entries = vec![];
        for entry in list(r, &k)? {
            ensure!(!r.join("cancel.request").exists(), "cancelled");
            if entry.retire_damaged(r)? {
                repaired += 1;
                used = used.saturating_sub(entry.bytes);
            } else {
                entries.push(entry);
            }
        }
        if j["rebuild"] != true
            && let Some(e) = entries.last()
        {
            if e.bytes > cap - reserved {
                break;
            }
            e.touch(r);
            reserved += e.bytes;
            completed += 1;
            eprintln!("{}", json!({"reused":a,"done":i+1,"total":jobs.len()}));
            continue;
        }
        ensure!(!r.join("cancel.request").exists(), "cancelled");
        #[cfg(windows)]
        let budget = {
            use std::os::windows::ffi::OsStrExt;
            let name: Vec<_> = r.as_os_str().encode_wide().chain(Some(0)).collect();
            let mut free = 0;
            // SAFETY: terminated UTF-16 and one writable output, other outputs optional.
            let ok = unsafe {
                windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW(
                    name.as_ptr(),
                    &mut free,
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                )
            };
            let reserve = j["reserve_bytes"]
                .as_u64()
                .unwrap_or(2 << 30)
                .max(512 << 20);
            ensure!(ok != 0 && free > reserve + (8 << 20), "low disk space");
            cap.min(free - reserve)
        };
        #[cfg(not(windows))]
        let budget = cap;
        let (tmp, pts, mapped) = encode::make(&b, a, end, r, budget)?;
        b.validate()?;
        let bytes = tmp.as_file().metadata()?.len();
        ensure!(bytes <= cap, "segment exceeds budget");
        if bytes > cap - reserved {
            break;
        }
        reserved += bytes;
        let e = Entry {
            key: k,
            id: b.id.clone(),
            source: b.source.clone(),
            profile: b.profile.clone(),
            start: a,
            end,
            pts,
            mapped,
            video_sha256: digest(tmp.path())?,
            bytes,
        };
        // Only a validated receipt contributes to used. An orphan at this
        // address cannot reduce the reservation for the incoming movie.
        let additional = if entries.iter().any(|known| known.name() == e.name()) {
            0
        } else {
            bytes
        };
        if used > cap - additional {
            trim(r, cap - additional)?;
            used = list(r, "")?.iter().map(|e| e.bytes).sum::<u64>();
        }
        used += additional;
        e.publish(r, tmp)?;
        made += 1;
        completed += 1;
        eprintln!(
            "{}",
            json!({"ready":a,"elapsed_ms":start.elapsed().as_millis(),"done":i+1,"total":jobs.len()})
        );
    }
    Ok(
        json!({"created":made,"scheduled":jobs.len(),"reserved_bytes":reserved,"complete":completed==jobs.len(),"completed":completed,
               "verified":completed,"repaired":repaired}),
    )
}
fn stamp(p: &Path) -> Result<(u64, std::time::SystemTime, i64)> {
    let m = p.metadata()?;
    Ok((m.len(), m.modified()?, change(&fs::File::open(p)?)?))
}
struct Loaded {
    entry: Entry,
    stamp: (u64, std::time::SystemTime, i64),
}
/// One instance per asset on a decoder thread. Recreate on project/media change.
pub struct Reader {
    b: Binding,
    root: PathBuf,
    source_stamp: (u64, std::time::SystemTime, i64),
    loaded: std::collections::VecDeque<Loaded>,
}
impl Reader {
    pub fn open(base: &Path, b: Binding) -> Result<Self> {
        b.validate()?;
        let source_stamp = stamp(&b.source)?;
        Ok(Self {
            b,
            root: base.join(DIR),
            source_stamp,
            loaded: Default::default(),
        })
    }
    fn overlay(&mut self, t: i64) -> Result<Value> {
        let r = &self.root;
        let b = &self.b;
        let (a, end) = b.range(t);
        let hit = self
            .loaded
            .iter()
            .position(|l| l.entry.start == a)
            .and_then(|n| self.loaded.remove(n))
            .filter(|l| {
                stamp(&l.entry.movie(r)).ok() == Some(l.stamp) && l.entry.meta(r).is_file()
            });
        if let Some(l) = hit {
            self.loaded.push_front(l);
        } else {
            for e in list(r, &key(&b.id, &b.profile, a, end))?.into_iter().rev() {
                let Ok(s) = stamp(&e.movie(r)) else { continue };
                if e.verify(r).is_err() {
                    continue;
                }
                e.touch(r);
                self.loaded.push_front(Loaded { entry: e, stamp: s });
                self.loaded.truncate(16);
                break;
            }
        }
        let e = &self
            .loaded
            .front()
            .filter(|l| l.entry.start == a)
            .context("no ready segment")?
            .entry;
        ensure!(
            e.end == end && e.id == b.id && e.profile == b.profile,
            "wrong source or range"
        );
        let n = e.pts.partition_point(|&x| x <= t);
        ensure!(n > 0 && t - e.pts[n - 1] <= 250000, "no matching frame");
        Ok(
            json!({"kind":"proxy","video":e.movie(r),"seek_us":e.mapped[n-1],"source_pts_us":e.pts[n-1],"until_us":e.pts.get(n).copied().unwrap_or(end).min(end),"end_us":end}),
        )
    }
    pub fn select(&mut self, row: &Value) -> Result<Value> {
        let t = row["source_us"].as_i64().context("missing source_us")?;
        let current = stamp(&self.b.source).context("Original missing, relink original")?;
        ensure!(current == self.source_stamp, "source changed, re-open");
        let mut result = if (0..self.b.duration_us).contains(&t) {
            self.overlay(t).ok()
        } else {
            None
        }
        .unwrap_or_else(|| json!({"kind":"original","video":self.b.source,"seek_us":t}));
        result["audio"] = json!(self.b.source);
        result["source_us"] = json!(t);
        Ok(result)
    }
}
pub fn preview(base: &Path, b: &Binding, row: &Value) -> Result<Value> {
    let t = row["source_us"].as_i64().context("missing source_us")?;
    let source = original(&b.source)?;
    if let Ok(mut reader) = Reader::open(base, b.clone()) {
        return reader.select(row);
    }
    Ok(json!({"kind":"original","video":source,"audio":source,"seek_us":t,"source_us":t}))
}
/// Export has no cache or preview-path parameter.
pub fn export(b: &Binding) -> Result<PathBuf> {
    b.validate()?;
    original(&b.source)
}
pub fn run(j: &Value) -> Result<Value> {
    let op = j["op"].as_str().context("op required")?;
    match op {
        "plan" => return plan(j),
        "export" => return Ok(json!({"source":export(&binding(j)?)?})),
        "preview" => return preview(&path(j, "cache")?, &binding(j)?, &j["row"]),
        _ => (),
    }
    let r = root(&path(j, "cache")?)?;
    if op == "cancel" {
        FileCancel::signal(&r)?;
        return Ok(json!(true));
    }
    if op == "list" {
        return Ok(json!(list(&r,"")?.iter().map(|e|json!({"video":e.movie(&r),"source":e.source,"bytes":e.bytes,"start":e.start,"end":e.end,"frames":e.pts.len(),"last_used":e.meta(&r).metadata().and_then(|m|m.modified()).ok(),"valid":e.verify(&r).is_ok()})).collect::<Vec<_>>()));
    }
    let _lock = lock(&r)?;
    match op {
        "build" => {
            FileCancel::reset(&r)?;
            build(j, &r)
        }
        "move" => {
            relocate(&r, &path(j, "to")?)?;
            Ok(json!(true))
        }
        "trim" => {
            trim(
                &r,
                j["cap_bytes"]
                    .as_u64()
                    .context("explicit cap_bytes required")?,
            )?;
            Ok(json!(true))
        }
        _ => bail!("unknown operation"),
    }
}
struct FileCancel;
impl FileCancel {
    fn signal(r: &Path) -> Result<()> {
        fs::File::create_new(r.join("cancel.request"))?;
        Ok(())
    }
    fn reset(r: &Path) -> Result<()> {
        let p = r.join("cancel.request");
        if p.exists() {
            ensure!(p.symlink_metadata()?.len() == 0, "invalid cancel marker");
            fs::remove_file(p)?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn priority_and_half_open_ranges() {
        let b = Binding {
            source: "x".into(),
            guard: String::new(),
            content_id: None,
            id: String::new(),
            origin_us: 0,
            duration_us: 33000000,
            segment_us: 10000000,
            profile: Profile {
                height: 540,
                gop: 12,
                crf: 24,
            },
        };
        assert_eq!(b.range(9999999), (0, 10000000));
        assert_eq!(b.range(10000000), (10000000, 20000000));
        assert_eq!(
            schedule(
                &b,
                &json!({"source_us":10000000,"edits_us":[32000000,32100000],"limit":2})
            )
            .unwrap(),
            [10000000, 30000000]
        );
        assert!(schedule(&b, &json!({"source_us":33000000})).is_err());
    }
    #[test]
    fn foreign_files_are_never_cache_entries() {
        let d = tempfile::tempdir().unwrap();
        let r = root(d.path()).unwrap();
        let p = r.join("0".repeat(129) + ".mov");
        fs::write(&p, b"not ours").unwrap();
        fs::write(p.with_extension("json"), b"bad").unwrap();
        trim(&r, 0).unwrap();
        assert_eq!(fs::read(&p).unwrap(), b"not ours");
        assert!(original(&p).is_err());
    }
}
