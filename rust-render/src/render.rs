//! Closed-GOP video groups, lossless audio intermediates and a single AAC encode.
use crate::{Audio, Job, Video, process::run};
use anyhow::{Context, Result, ensure};
use std::{
    fs,
    path::Path,
    process::Command,
    sync::atomic::{AtomicUsize, Ordering},
    thread,
};

const GROUP: usize = 12;
const PARALLEL: usize = 3;
const SAMPLES_PER_MS: u64 = 48;

// Leave room for options, output names and PCM list inputs under CreateProcessW.
// The supervisor also checks the final, quoted command before spawning.
fn batch_size(max_path_units: usize) -> usize {
    (26_000 / (max_path_units + 128)).clamp(1, GROUP)
}

#[derive(Clone, Copy)]
struct Plan {
    size: usize,
    groups: usize,
    paired: Option<usize>,
    direct: bool,
}

// Half-open time ranges. Round absolute boundaries only, never clip lengths.
fn frame(ms: u64, fps: u64) -> u64 {
    (ms * fps).div_ceil(1000)
}

// First source frame visible on the output time grid. Place trim just under half
// a frame before its PTS to tolerate input time-base rounding (e.g. 16kHz).
fn cut(start: u64, source: u64, fps: u64) -> f64 {
    let phase = frame(start, fps) * 1000 - start * fps;
    let first = (source * fps + phase) / 1000;
    ((first as f64 - 0.48) / fps as f64 - source.saturating_sub(200) as f64 / 1000.0).max(0.0)
}

fn transform(v: &Video, width: u64, height: u64) -> Result<String> {
    let w = (width as f64 * v.sx).round_ties_even();
    let h = (height as f64 * v.sy).round_ties_even();
    let x = (w / 2.0 - width as f64 * v.x).round_ties_even();
    let y = (h / 2.0 - height as f64 * v.y).round_ties_even();
    ensure!(
        x >= 0.0 && y >= 0.0 && x + width as f64 <= w && y + height as f64 <= h,
        "transform requires pixels outside the source at {} ms",
        v.start
    );
    if w == width as f64 && h == height as f64 {
        return Ok(String::new());
    }
    Ok(format!(
        "scale={w}:{h}:flags=bicubic,crop={width}:{height}:{x}:{y}:exact=1,"
    ))
}

// The Studio caller supplies its trusted font directory separately from
// the project. Escape the option parser, then the enclosing filtergraph.
fn filter_path(path: &str) -> String {
    fn escape(value: &str, special: &str) -> String {
        let mut out = String::new();
        for c in value.chars() {
            if c.is_whitespace() || special.contains(c) {
                out.push('\\');
            }
            out.push(c);
        }
        out
    }
    escape(&escape(path, "\\':"), "\\'[],;")
}

#[test]
fn studio_font_path_is_one_filter_option() {
    assert_eq!(filter_path("D:/a b,[字];'"), r"D\\:/a\\\ b\,\[字\]\;\\\'");
}

fn ffmpeg(dir: &Path) -> Command {
    let mut cmd = Command::new("ffmpeg");
    cmd.current_dir(dir).args([
        "-nostdin",
        "-n",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostats",
        "-progress",
        "pipe:1",
    ]);
    cmd
}

fn filters(cmd: &mut Command, dir: &Path, name: &str, graph: &[String]) -> Result<()> {
    fs::write(dir.join(name), graph.join(";\n"))?;
    cmd.args(["-filter_complex_threads", "3", "-/filter_complex", name]);
    Ok(())
}

fn input(cmd: &mut Command, path: &str, source: u64, duration: u64) {
    let seek = source.saturating_sub(200);
    cmd.args(["-threads", "4", "-protocol_whitelist", "file"]);
    if seek > 0 {
        cmd.args(["-ss", &format!("{seek}ms")]);
    }
    cmd.args([
        "-t",
        &format!("{}ms", duration + source.min(200) + 150),
        "-i",
        path,
    ]);
}

fn audio_clip(a: &Audio, input: usize, label: &str) -> String {
    let samples = (a.end - a.start) * SAMPLES_PER_MS;
    let mut s = format!(
        "[{input}:a:0]atrim=start={}ms,asetpts=PTS-STARTPTS,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB",
        a.source.min(200)
    );
    if a.fade_in > 0 {
        s.push_str(&format!(
            ",afade=t=in:ss=0:ns={}:curve=qsin",
            a.fade_in * SAMPLES_PER_MS
        ));
    }
    if a.fade_out > 0 {
        let fade = a.fade_out * SAMPLES_PER_MS;
        s.push_str(&format!(
            ",afade=t=out:ss={}:ns={fade}:curve=qsin",
            samples - fade
        ));
    }
    if a.gain_db != 0.0 {
        s.push_str(&format!(",volume={}dB", a.gain_db));
    }
    format!("{s}[{label}]")
}

fn concat(labels: &[String], video: bool, output: &str) -> String {
    format!(
        "{}concat=n={}:v={}:a={}[{output}]",
        labels.concat(),
        labels.len(),
        u8::from(video),
        u8::from(!video)
    )
}

fn pcm_output(cmd: &mut Command, label: &str, file: &str) {
    cmd.args(["-map", label, "-c:a", "pcm_f32le", "-f", "f32le", file]);
}

fn verify_pcm(dir: &Path, file: &str, ms: u64) -> Result<()> {
    let bytes = fs::metadata(dir.join(file))?.len();
    let expected = ms * SAMPLES_PER_MS * 2 * 4;
    ensure!(
        bytes == expected,
        "{file}: expected {expected} PCM bytes, got {bytes}"
    );
    Ok(())
}

fn video_span(j: &Job, id: usize, size: usize) -> (&[Video], u64, u64) {
    let offset = id * size;
    let end = (offset + size).min(j.video.len());
    let clips = &j.video[offset..end];
    let stop = if end == j.video.len() {
        j.duration_ms
    } else {
        j.video[end].start
    };
    let start = frame(clips[0].start, j.fps);
    (clips, start, frame(stop, j.fps) - start)
}

fn encode(j: &Job, dir: &Path, id: usize, plan: Plan) -> Result<()> {
    let paired = plan.paired;
    let (clips, start, expected) = video_span(j, id, plan.size);
    let mut cmd = ffmpeg(dir);
    let mut graph = Vec::new();
    let mut videos = Vec::new();
    let mut audios = Vec::new();
    let fps = j.fps;
    for (i, v) in clips.iter().enumerate() {
        input(&mut cmd, &j.assets[v.asset].path, v.source, v.end - v.start);
        let first = frame(v.start, fps);
        let available = frame(v.end, fps) - first;
        let count = if i + 1 == clips.len() {
            start + expected - first
        } else {
            available
        };
        ensure!(
            count > 0 && available > 0,
            "clip at {} ms contains no frame",
            v.start
        );
        let zoom = transform(v, j.width, j.height)?;
        let trim = cut(v.start, v.source, fps);
        let pad = fps.div_ceil(10);
        graph.push(format!("[{i}:v:0]trim=start={trim:.9},settb=1/{fps},setpts=N,{zoom}setsar=1,trim=end_frame={available},tpad=stop_mode=clone:stop={pad},trim=end_frame={count}[v{i}]"));
        videos.push(format!("[v{i}]"));
        if let Some(track) = paired {
            graph.push(audio_clip(
                &j.audio[track][id * plan.size + i],
                i,
                &format!("a{i}"),
            ));
            audios.push(format!("[a{i}]"));
        }
    }
    graph.push(concat(&videos, true, "v"));
    if paired.is_some() {
        graph.push(concat(&audios, false, "a"));
    }
    let mut ass = String::new();
    if !j.ass.is_empty() {
        ass.push_str("ass=movie.ass");
        if std::env::var_os("TWOBYTE_RENDER_PIPE").is_some()
            && let Ok(fonts) = std::env::var("TWOBYTE_RENDER_FONTS")
        {
            let path = Path::new(&fonts);
            ensure!(path.is_absolute() && path.is_dir(), "missing Studio fonts");
            ass.push_str(":fontsdir=");
            ass.push_str(&filter_path(&fonts.replace(std::path::MAIN_SEPARATOR, "/")));
        }
        ass.push(',');
    }
    // A positive sub-microsecond tick avoids truncation just below an
    // exact millisecond. Restore the original frame clock after libass.
    graph.push(format!(
        "[v]settb=1/({fps}*1000000),setpts=(N+{start})*1000000+1,{ass}settb=1/{fps},setpts=N[out]"
    ));
    filters(&mut cmd, dir, &format!("video{id}.txt"), &graph)?;
    cmd.args(["-map", "[out]", "-r", &fps.to_string(), "-c:v", &j.encoder]);
    if j.encoder == "h264_nvenc" {
        cmd.args(["-preset", "p4", "-rc", "vbr"]);
    } else {
        cmd.args(["-preset", "medium"]);
        // Studio's single-pass x264 preset leaves thread count at auto.
        // Keep the cap for parallel groups, which run multiple encoders.
        cmd.args(["-bufsize", &format!("{}k", 2 * j.maxrate_k)]);
        if plan.groups > 1 {
            cmd.args(["-threads", "4"]);
        }
    }
    // A complete video group and exactly its linked, complete audio
    // already share one filter graph. No temporary PCM or second mux.
    if plan.direct {
        if paired.is_some() {
            cmd.args(["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]);
        }
        cmd.args(["-movflags", "+faststart"]);
    }
    let mp4 = if plan.direct {
        String::from("movie.mp4")
    } else {
        format!("v{id}.mp4")
    };
    cmd.args([
        "-b:v",
        &format!("{}k", j.bitrate_k),
        "-maxrate",
        &format!("{}k", j.maxrate_k),
        "-pix_fmt",
        "yuv420p",
        "-video_track_timescale",
        &(fps * 1000).to_string(),
        &mp4,
    ]);
    if plan.direct {
        // media::verify checks this exact file, including its frame count,
        // audio format and duration, and decoding the tail before publication.
        run(cmd, "encode", id)?;
        return Ok(());
    }
    let pcm = format!("a{id}.pcm");
    if paired.is_some() {
        pcm_output(&mut cmd, "[a]", &pcm);
    }
    run(cmd, "encode", id)?;
    if paired.is_some() {
        verify_pcm(dir, &pcm, clips[clips.len() - 1].end - clips[0].start)?;
    }
    let mut probe = Command::new("ffprobe");
    probe.current_dir(dir).args([
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=nb_frames",
        "-of",
        "csv=p=0",
        &mp4,
    ]);
    let actual: u64 = run(probe, "verify_group", id)?
        .trim()
        .parse()
        .context("invalid frame count")?;
    ensure!(
        actual == expected,
        "{mp4}: expected {expected} frames, got {actual}"
    );
    Ok(())
}

fn encode_groups(j: &Job, dir: &Path, plan: Plan) -> Result<()> {
    let groups = plan.groups;
    let next = AtomicUsize::new(0);
    thread::scope(|scope| {
        let workers: Vec<_> = (0..groups.min(PARALLEL))
            .map(|_| {
                scope.spawn(|| -> Result<()> {
                    loop {
                        let id = next.fetch_add(1, Ordering::Relaxed);
                        if id >= groups {
                            return Ok(());
                        }
                        if let Err(err) = encode(j, dir, id, plan) {
                            next.store(groups, Ordering::Relaxed);
                            crate::process::stop(format!("video group {id}: {err:#}"));
                            return Err(err.context(format!("video group {id}")));
                        }
                    }
                })
            })
            .collect();
        for worker in workers {
            worker
                .join()
                .map_err(|_| anyhow::anyhow!("video encoder thread panicked"))??;
        }
        Ok(())
    })
}

// Unlinked clips can have entirely different cut points. Fill holes with exact
// sample counts, then concatenate, so a late clip never buffers its entire prefix.
fn audio_group(
    j: &Job,
    clips: &[Audio],
    mut cursor: u64,
    first_input: usize,
    output: &str,
    cmd: &mut Command,
    graph: &mut Vec<String>,
) {
    let mut labels = Vec::new();
    for (i, a) in clips.iter().enumerate() {
        let index = first_input + i;
        if a.start > cursor {
            let gap = (a.start - cursor) * SAMPLES_PER_MS;
            graph.push(format!("anullsrc=r=48000:cl=stereo,atrim=end_sample={gap},aformat=sample_fmts=fltp[gap{index}]"));
            labels.push(format!("[gap{index}]"));
        }
        input(cmd, &j.assets[a.asset].path, a.source, a.end - a.start);
        graph.push(audio_clip(a, index, &format!("a{index}")));
        labels.push(format!("[a{index}]"));
        cursor = a.end;
    }
    graph.push(concat(&labels, false, output));
}

fn audio_files(j: &Job, dir: &Path, track: usize, size: usize) -> Result<String> {
    let mut files = String::new();
    let mut cursor = 0;
    for (id, clips) in j.audio[track].chunks(size).enumerate() {
        let mut cmd = ffmpeg(dir);
        let mut graph = Vec::new();
        audio_group(j, clips, cursor, 0, "audio", &mut cmd, &mut graph);
        let name = format!("track{track}_{id}");
        let pcm = format!("{name}.pcm");
        filters(&mut cmd, dir, &format!("{name}.txt"), &graph)?;
        pcm_output(&mut cmd, "[audio]", &pcm);
        run(cmd, "audio", id).with_context(|| format!("audio track {track}, group {id}"))?;
        let end = clips[clips.len() - 1].end;
        verify_pcm(dir, &pcm, end - cursor)?;
        cursor = end;
        files.push_str(&format!("{pcm}\n"));
    }
    Ok(files)
}

fn mux(j: &Job, dir: &Path, plan: Plan) -> Result<()> {
    let paired = plan.paired;
    let mut files = String::new();
    let mut linked_audio = String::new();
    // The concat demuxer stores durations as microseconds. Difference absolute
    // boundaries to avoid accumulating a rounding error at every splice.
    let micros = |f: u64| (f * 1_000_000 + j.fps / 2) / j.fps;
    for id in 0..plan.groups {
        let (_, start, count) = video_span(j, id, plan.size);
        let duration = micros(start + count) - micros(start);
        files.push_str(&format!(
            "file v{id}.mp4\nduration {}.{:06}\n",
            duration / 1_000_000,
            duration % 1_000_000
        ));
        linked_audio.push_str(&format!("a{id}.pcm\n"));
    }
    fs::write(dir.join("video.ffconcat"), files)?;
    let mut cmd = ffmpeg(dir);
    cmd.args(["-f", "concat", "-i", "video.ffconcat"]);
    let mut graph = Vec::new();
    let mut mix = Vec::new();
    let mut index = 1;
    let mut direct = plan.size;
    let samples = j.duration_ms * SAMPLES_PER_MS;
    for (track, clips) in j.audio.iter().enumerate() {
        if clips.is_empty() {
            continue;
        }
        let raw = format!("raw{track}");
        if paired != Some(track) && clips.len() <= direct {
            // The rescue path mixes short BGM tracks directly in the final pass.
            audio_group(j, clips, 0, index, &raw, &mut cmd, &mut graph);
            index += clips.len();
            direct -= clips.len();
        } else {
            let list = format!("track{track}.txt");
            let files = if paired == Some(track) {
                std::mem::take(&mut linked_audio)
            } else {
                audio_files(j, dir, track, plan.size)?
            };
            fs::write(dir.join(&list), files)?;
            cmd.args([
                "-f",
                "f32le",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-i",
                &format!("concatf:{list}"),
            ]);
            graph.push(format!("[{index}:a:0]asetpts=N/SR/TB[{raw}]"));
            index += 1;
        }
        graph.push(format!(
            "[{raw}]apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB[t{track}]"
        ));
        mix.push(format!("[t{track}]"));
    }
    if !mix.is_empty() {
        graph.push(format!(
            "{}amix=inputs={}:duration=first:normalize=0[mix]",
            mix.concat(),
            mix.len()
        ));
        filters(&mut cmd, dir, "mix.txt", &graph)?;
    }
    cmd.args(["-map", "0:v:0", "-c:v", "copy"]);
    if !mix.is_empty() {
        cmd.args(["-map", "[mix]", "-c:a", "aac", "-b:a", "192k"]);
    }
    cmd.args(["-movflags", "+faststart", "movie.mp4"]);
    run(cmd, "mux", 0)?;
    Ok(())
}

pub fn render(j: &Job, dir: &Path) -> Result<()> {
    let paired = j.audio.iter().position(|track| {
        track.len() == j.video.len()
            && track.iter().zip(&j.video).all(|(a, v)| {
                (a.asset, a.start, a.end, a.source) == (v.asset, v.start, v.end, v.source)
            })
    });
    let size = batch_size(
        j.assets
            .iter()
            .map(|a| a.path.encode_utf16().count())
            .max()
            .unwrap_or(0),
    );
    let groups = j.video.len().div_ceil(size);
    let direct = groups == 1
        && (j.audio.is_empty()
            || (j.audio.len() == 1
                && paired == Some(0)
                && j.video.last().is_some_and(|v| v.end == j.duration_ms)));
    let plan = Plan {
        size,
        groups,
        paired,
        direct,
    };
    encode_groups(j, dir, plan)?;
    if direct { Ok(()) } else { mux(j, dir, plan) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reduce_group_size_for_long_paths() {
        assert_eq!(batch_size(260), 12);
        assert_eq!(batch_size(5000), 5);
        assert_eq!(batch_size(30000), 1);
    }

    #[test]
    fn no_rounding_drift_across_500_cuts() {
        let total: u64 = (0..501)
            .map(|i| frame((i + 1) * 37, 60) - frame(i * 37, 60))
            .sum();
        assert_eq!(total, 1113);
        assert_eq!(frame(1_094_016, 60), 65641);
        assert_eq!(frame(1_090_535, 60), 65433);
    }

    #[test]
    fn seek_respects_output_phase_and_source_start() {
        assert_eq!(cut(0, 0, 60), 0.0);
        assert!((cut(0, 1000, 60) - 0.192).abs() < 1e-9);
        // The first output frame is at 16.667ms, giving 15.667ms of source phase.
        assert!((cut(1, 1002, 60) - (0.19 + 1.0 / 60.0)).abs() < 1e-9);
    }

    #[test]
    fn fade_and_gain_are_clip_local() {
        let a = Audio {
            asset: 0,
            start: 800,
            end: 1800,
            source: 20,
            gain_db: -23.2,
            fade_in: 10,
            fade_out: 300,
        };
        let graph = audio_clip(&a, 2, "bgm");
        assert!(graph.contains("atrim=start=20ms"));
        assert!(graph.contains("atrim=end_sample=48000"));
        assert!(graph.contains("afade=t=in:ss=0:ns=480:curve=qsin"));
        assert!(graph.ends_with("afade=t=out:ss=33600:ns=14400:curve=qsin,volume=-23.2dB[bgm]"));
    }
}
