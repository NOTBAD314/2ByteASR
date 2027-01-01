use super::*;
use std::{
    io::{Read, Seek, SeekFrom},
    process::{Command, Stdio},
    time::{Duration, Instant},
};
use tempfile::NamedTempFile;
fn command(name: &str) -> Command {
    let mut c = Command::new(name);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x08000000 | 0x4000);
    }
    c.stdin(Stdio::null());
    c
}
fn execute(c: &mut Command, cancel: Option<(&Path, &Path, u64)>, limit: u64) -> Result<String> {
    let mut log = tempfile::tempfile()?;
    let mut out = tempfile::tempfile()?;
    let mut child = c
        .stderr(log.try_clone()?)
        .stdout(out.try_clone()?)
        .spawn()
        .context("cannot start FFmpeg tool")?;
    let start = Instant::now();
    loop {
        if let Some(s) = child.try_wait()? {
            log.rewind()?;
            let mut text = String::new();
            log.read_to_string(&mut text)?;
            ensure!(
                s.success(),
                "FFmpeg: {}",
                text.lines().rev().take(8).collect::<Vec<_>>().join(" ")
            );
            if cancel.is_some() {
                return Ok(text);
            }
            out.seek(SeekFrom::Start(0))?;
            text.clear();
            out.read_to_string(&mut text)?;
            return Ok(text);
        }
        if start.elapsed() > Duration::from_secs(limit)
            || cancel.is_some_and(|(r, p, cap)| {
                r.join("cancel.request").exists() || p.metadata().is_ok_and(|m| m.len() > cap)
            })
        {
            let _ = child.kill();
            let _ = child.wait();
            bail!("cancelled, timed out or segment exceeds budget")
        }
        std::thread::sleep(Duration::from_millis(25));
    }
}
pub fn probe(p: &Path) -> Result<Value> {
    Ok(serde_json::from_str(&execute(command("ffprobe").args(["-v","error","-show_entries","format=start_time,duration:stream=index,codec_type,codec_name,start_time,duration,width,height,avg_frame_rate,time_base","-of","json"]).arg(p),None,30)?)?)
}
fn validate(pts: &[i64], mapped: &[i64]) -> Result<()> {
    ensure!(
        !pts.is_empty() && pts.len() == mapped.len(),
        "frame count mismatch"
    );
    ensure!(
        pts.windows(2).all(|w| w[1] > w[0] && w[1] - w[0] <= 250000),
        "ambiguous or discontinuous PTS"
    );
    ensure!(
        pts.iter()
            .zip(mapped)
            .all(|(src, dst)| src - pts[0] == *dst),
        "proxy timeline changed"
    );
    Ok(())
}
pub fn make(
    b: &Binding,
    a: i64,
    end: i64,
    r: &Path,
    cap: u64,
) -> Result<(NamedTempFile, Vec<i64>, Vec<i64>)> {
    let tmp = tempfile::Builder::new()
        .prefix("partial-")
        .suffix(".tmp")
        .tempfile_in(r)?;
    let from = (a - 250000).max(0);
    let p = &b.profile;
    let vf = format!(
        "showinfo=checksum=0,settb=AVTB,trim=start_pts={}:end_pts={},setpts=PTS-STARTPTS,scale=-2:{}:flags=bicubic",
        from + b.origin_us,
        end + b.origin_us,
        p.height
    );
    let mut c = command("ffmpeg");
    c.args([
        "-y",
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-xerror",
        "-filter_threads",
        "1",
        "-threads",
        "2",
        "-copyts",
    ]);
    if from > 0 {
        c.args(["-ss", &format!("{from}us")]);
    }
    c.args(["-t", &format!("{}us", end - from + 300000)]);
    c.arg("-i")
        .arg(&b.source)
        .args([
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-map_chapters",
            "-1",
            "-map_metadata",
            "-1",
            "-metadata",
            &format!(
                "comment=tubai-preview-{}",
                tmp.path().file_name().unwrap().to_string_lossy()
            ),
            "-vf",
            &vf,
            "-fps_mode",
            "passthrough",
            "-enc_time_base",
            "1:1000000",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-g",
            &p.gop.to_string(),
            "-crf",
            &p.crf.to_string(),
            "-threads",
            "2",
            "-video_track_timescale",
            "1000000",
            "-f",
            "mov",
        ])
        .arg(tmp.path());
    let log = execute(&mut c, Some((r, tmp.path(), cap)), 480)?;
    // The first integer microsecond inside a frame is ceil(PTS), not round(PTS).
    let mut configs = log
        .lines()
        .filter_map(|s| s.split_once("config in time_base: "));
    let (num, den) = configs
        .next()
        .context("missing source clock")?
        .1
        .split(',')
        .next()
        .unwrap()
        .split_once('/')
        .context("time base")?;
    ensure!(configs.next().is_none(), "clock changed");
    let (num, den) = (num.parse::<i128>()?, den.parse::<i128>()?);
    ensure!(num > 0 && den > 0, "invalid source clock");
    let mut pts = Vec::new();
    let mut rounded = Vec::new();
    for (_, v) in log
        .lines()
        .filter(|s| s.contains("Parsed_showinfo"))
        .filter_map(|s| s.split_once(" pts:"))
    {
        let tick =
            v.split_whitespace().next().context("PTS")?.parse::<i64>()? as i128 * num * 1_000_000;
        let near = i64::try_from((tick + tick.signum() * (den / 2)) / den)? - b.origin_us;
        if (from..end).contains(&near) {
            pts.push(i64::try_from(-(-tick).div_euclid(den))? - b.origin_us);
            rounded.push(near);
        }
    }
    ensure!(
        pts.first().is_some_and(|v| *v >= from)
            && pts.last().is_some_and(|v| *v < end && end - *v <= 250000),
        "incomplete source interval"
    );
    let text = execute(
        command("ffprobe")
            .args([
                "-v",
                "error",
                "-threads",
                "2",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=time_base:frame=pts",
                "-of",
                "json",
            ])
            .arg(tmp.path()),
        None,
        90,
    )?;
    let index: Value = serde_json::from_str(&text)?;
    ensure!(
        index["streams"][0]["time_base"] == "1/1000000",
        "proxy time base"
    );
    let mapped = index["frames"]
        .as_array()
        .context("no pictures")?
        .iter()
        .map(|f| f["pts"].as_i64().context("no PTS"))
        .collect::<Result<Vec<_>>>()?;
    validate(&rounded, &mapped)?;
    ensure!(!r.join("cancel.request").exists(), "cancelled");
    Ok((tmp, pts, mapped))
}
#[test]
fn rejects_changes() {
    assert!(validate(&[10, 20, 80], &[0, 10, 70]).is_ok());
    for bad in [&[0, 1, 1], &[0, 2, 1], &[0, 1, 500000]] {
        assert!(validate(bad, bad).is_err())
    }
    assert!(validate(&[0, 1], &[0, 2]).is_err());
}
