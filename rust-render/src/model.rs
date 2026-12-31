use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use std::{path::Path, time::UNIX_EPOCH};

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Job {
    pub version: u64,
    pub duration_ms: u64,
    pub width: u64,
    pub height: u64,
    pub fps: u64,
    pub encoder: String,
    pub bitrate_k: u64,
    pub maxrate_k: u64,
    pub ass: String,
    pub assets: Vec<Asset>,
    pub video: Vec<Video>,
    pub audio: Vec<Vec<Audio>>,
}
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Asset {
    pub path: String,
    pub mtime_ns: u64,
    pub size: u64,
    pub sample: String,
}
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Video {
    pub asset: usize,
    pub start: u64,
    pub end: u64,
    pub source: u64,
    pub sx: f64,
    pub sy: f64,
    pub x: f64,
    pub y: f64,
}
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Audio {
    pub asset: usize,
    pub start: u64,
    pub end: u64,
    pub source: u64,
    pub gain_db: f64,
    pub fade_in: u64,
    pub fade_out: u64,
}

impl Asset {
    pub fn check(&self) -> Result<()> {
        let p = Path::new(&self.path);
        ensure!(p.is_absolute(), "absolute paths required");
        let m = p.metadata().with_context(|| self.path.clone())?;
        ensure!(
            m.is_file()
                && m.len() == self.size
                && m.modified()?.duration_since(UNIX_EPOCH)?.as_nanos() == self.mtime_ns as u128,
            "asset changed: {}",
            self.path
        );
        use std::io::{Read, Seek, SeekFrom};
        let mut f = std::fs::File::open(p)?;
        let mut hash = 0xcbf29ce484222325u64;
        for offset in [0, self.size / 2, self.size.saturating_sub(4096)] {
            f.seek(SeekFrom::Start(offset))?;
            let mut buf = [0u8; 4096];
            let n = (self.size - offset).min(4096) as usize;
            f.read_exact(&mut buf[..n])?;
            for b in &buf[..n] {
                hash = (hash ^ u64::from(*b)).wrapping_mul(0x100000001b3);
            }
        }
        ensure!(
            self.sample == format!("{hash:016x}"),
            "asset sample changed: {}",
            self.path
        );
        Ok(())
    }
}
impl Job {
    pub fn validate(&self) -> Result<()> {
        ensure!(
            self.audio.len() <= 64 && self.version == 1,
            "unsupported snapshot version"
        );
        ensure!(
            (1..=86400000).contains(&self.duration_ms)
                && (1..=120).contains(&self.fps)
                && [self.width, self.height]
                    .iter()
                    .all(|v| (16..=8192).contains(v) && v % 2 == 0),
            "invalid time or geometry"
        );
        ensure!(
            matches!(self.encoder.as_str(), "libx264" | "h264_nvenc")
                && (1..=500000).contains(&self.maxrate_k)
                && (1..=self.maxrate_k).contains(&self.bitrate_k),
            "invalid encoding"
        );
        let mut cursor = 0;
        let frame = |t: u64| (t * self.fps).div_ceil(1000);
        for c in &self.video {
            ensure!(
                c.asset < self.assets.len()
                    && c.start == cursor
                    && c.end <= self.duration_ms
                    && c.source < 1_000_000_000
                    && frame(c.end) > frame(cursor),
                "invalid video cut at {cursor}"
            );
            for (s, p) in [(c.sx, c.x), (c.sy, c.y)] {
                ensure!(
                    (1.0..=8.0).contains(&s) && (1.0 - s / 2.0..=s / 2.0).contains(&p),
                    "unsupported crop/position {s} {p}"
                );
            }
            cursor = c.end;
        }
        ensure!(
            cursor > 0 && self.duration_ms - cursor <= 100,
            "missing picture or excessive tail"
        );
        for track in &self.audio {
            cursor = 0;
            for c in track {
                ensure!(
                    c.asset < self.assets.len()
                        && c.start >= cursor
                        && c.start < c.end
                        && c.end <= self.duration_ms
                        && c.source < 1_000_000_000
                        && c.fade_in <= c.end - c.start
                        && c.fade_out <= c.end - c.start - c.fade_in
                        && (-120.0..=60.0).contains(&c.gain_db),
                    "invalid audio cut at {}",
                    c.start
                );
                cursor = c.end;
            }
        }
        Ok(())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn contract() {
        let mut j: Job = serde_json::from_str(include_str!("../schema.example.json")).unwrap();
        j.validate().unwrap();
        j.video[0].start = 2;
        assert!(j.validate().is_err());
        j.video[0].start = 0;
        j.audio[0][0].fade_out = 1001;
        assert!(j.validate().is_err());
        j.audio.clear();
        j.version = 2;
        assert!(j.validate().is_err());
    }
}
