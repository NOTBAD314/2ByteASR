use crate::{Job, process::run};
use anyhow::{Context, Result, ensure};
use serde_json::Value;
use std::{fs::File, path::Path, process::Command};
fn inspect(path: &Path, stage: &str, id: usize) -> Result<Value> {
    let mut cmd = Command::new("ffprobe");
    cmd.args([
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
    ])
    .arg(path);
    Ok(serde_json::from_str(&run(cmd, stage, id)?)?)
}
fn stream<'a>(p: &'a Value, kind: &str) -> Result<&'a Value> {
    let mut list = p["streams"]
        .as_array()
        .context("missing streams")?
        .iter()
        .filter(|s| s["codec_type"] == kind);
    let s = list.next().with_context(|| format!("missing {kind}"))?;
    ensure!(list.next().is_none(), "ambiguous {kind} stream");
    Ok(s)
}
fn seconds(v: &Value) -> Result<f64> {
    Ok(v.as_str().context("unknown timestamp")?.parse()?)
}
pub fn preflight(j: &Job) -> Result<Vec<File>> {
    let mut guards = vec![];
    for (i, a) in j.assets.iter().enumerate() {
        let mut opts = File::options();
        opts.read(true);
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            opts.share_mode(1);
        }
        guards.push(opts.open(&a.path)?);
        a.check()?;
        let p = inspect(Path::new(&a.path), "probe", i)?;
        let timestamp = |value: &Value| {
            if p["format"]["format_name"] == "wav" && value.is_null() {
                Ok(0.0)
            } else {
                seconds(value)
            }
        };
        let origin = timestamp(&p["format"]["start_time"])?;
        if let Some(last) = j
            .video
            .iter()
            .filter(|c| c.asset == i)
            .map(|c| c.source + (c.end - c.start))
            .max()
        {
            let v = stream(&p, "video")?;
            let offset = (seconds(&v["start_time"])? - origin) * j.fps as f64;
            let rate = format!("{}/1", j.fps);
            ensure!(
                v["width"] == j.width
                    && v["height"] == j.height
                    && v["r_frame_rate"] == rate
                    && v["avg_frame_rate"] == rate
                    && (offset - offset.round()).abs() < 0.001,
                "use advanced renderer: geometry, frame rate or PTS"
            );
            ensure!(
                v["side_data_list"]
                    .as_array()
                    .is_none_or(|l| l.iter().all(|s| s["rotation"].as_i64().unwrap_or(0) == 0))
                    && !matches!(
                        v["color_transfer"].as_str(),
                        Some("smpte2084" | "arib-std-b67")
                    )
                    && matches!(
                        v["sample_aspect_ratio"].as_str(),
                        None | Some("1:1" | "N/A")
                    ),
                "unsupported rotation, HDR or aspect ratio"
            );
            ensure!(
                last as f64 <= 1000.0 * (seconds(&v["duration"])? + offset / j.fps as f64) + 1.0
                    && j.video
                        .iter()
                        .filter(|c| c.asset == i)
                        .all(|c| c.source as f64 * j.fps as f64 >= 1000.0 * offset - 0.01),
                "video outside stream"
            );
        }
        if let Some(last) = j
            .audio
            .iter()
            .flatten()
            .filter(|c| c.asset == i)
            .map(|c| c.source + (c.end - c.start))
            .max()
        {
            let s = stream(&p, "audio")?;
            ensure!(
                (timestamp(&s["start_time"])? - origin).abs() < 0.0001
                    && last as f64 <= seconds(&s["duration"])? * 1000.0 + 1.0,
                "audio outside stream or offset"
            );
        }
    }
    Ok(guards)
}
pub fn verify(j: &Job, path: &Path) -> Result<()> {
    let p = inspect(path, "verify", 0)?;
    let v = stream(&p, "video")?;
    ensure!(
        v["width"] == j.width
            && v["height"] == j.height
            && v["codec_name"] == "h264"
            && v["nb_frames"].as_str().and_then(|s| s.parse::<u64>().ok())
                == Some((j.duration_ms * j.fps).div_ceil(1000))
            && (seconds(&v["duration"])? - j.duration_ms as f64 / 1000.0).abs()
                <= 1.001 / j.fps as f64,
        "output video mismatch: {v}"
    );
    if j.audio.iter().any(|t| !t.is_empty()) {
        let a = stream(&p, "audio")?;
        ensure!(
            a["codec_name"] == "aac"
                && a["sample_rate"] == "48000"
                && (seconds(&a["duration"])? - j.duration_ms as f64 / 1000.0).abs() < 0.023,
            "output audio mismatch"
        );
    }
    let mut cmd = Command::new("ffmpeg");
    cmd.args(["-nostdin", "-v", "error", "-xerror", "-sseof", "-0.5", "-i"])
        .arg(path)
        .args(["-f", "null", "-"]);
    run(cmd, "tail", 0)?;
    Ok(())
}
