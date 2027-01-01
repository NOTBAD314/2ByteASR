//! Frame-accurate export from the same W10 source clock as the live preview.
//! Only the encoded bitstream and optional diagnostic references leave here.
use crate::{
    Role,
    composer::{Composer, us},
};
use serde::Deserialize;
use std::{
    fs::{self, File},
    io::{BufWriter, Write},
    path::Path,
    sync::Arc,
    time::{Duration, Instant},
};
use tb_hwencode::{Config, NvEncoder, Packet, RateControl};
use tb_playback::{
    decoder::Frame,
    edl::{Plan, VideoClip},
    frame_ir::{PlaneInput, RenderFrame},
    gpu::{FrameLease, SharedPlanes},
    video::{Demand, Pool},
};
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Job {
    version: u32,
    edl: String,
    ffmpeg: String,
    bitrate: u32,
    #[serde(default)]
    rate_control: Option<String>,
    #[serde(default)]
    max_bitrate: u32,
    #[serde(default)]
    quality: u8,
    frames: i64,
    #[serde(default)]
    project: u64,
    #[serde(default)]
    revision: u64,
    #[serde(default)]
    revision_key: String,
    #[serde(default)]
    references: Vec<i64>,
}
struct Output {
    bitstream: BufWriter<File>,
    next: u64,
}
impl Output {
    fn packets(&mut self, packets: Vec<Packet>) -> Result<()> {
        for packet in packets {
            if packet.pts != self.next
                || packet.data.is_empty()
                || self.next == 0 && !packet.keyframe
            {
                return Err("out of order or incomplete NVENC output".into());
            }
            self.bitstream.write_all(&packet.data)?;
            self.next += 1;
        }
        Ok(())
    }
}

fn decode(
    pool: &mut Pool,
    clips: &[&VideoClip],
    at: f64,
    wake: &crossbeam_channel::Receiver<()>,
    cancel: &Path,
) -> Result<Vec<Option<Arc<Frame>>>> {
    let start = Instant::now();
    loop {
        pool.begin();
        let mut pictures = Vec::with_capacity(clips.len());
        for clip in clips {
            let target = clip.last_allowed_us(clip.source_us(at));
            let lookup = pool.get(
                &clip.path,
                Demand {
                    target,
                    playing: true,
                    reverse: false,
                },
            )?;
            if !lookup.stats.error.is_empty() {
                return Err(lookup.stats.error.into());
            }
            if lookup.ready {
                // W10 marks the leading interval of a late-start stream
                // ready without a picture. Omit just that layer, as preview does.
                pictures.push(lookup.frame);
            }
        }
        if pictures.len() == clips.len() {
            return Ok(pictures);
        }
        if start.elapsed() > Duration::from_secs(8) {
            return Err("timed out waiting for decoded frame".into());
        }
        if cancel.exists() {
            return Err("export cancelled".into());
        }
        let _ = wake.recv_timeout(Duration::from_millis(10));
    }
}

pub fn run(manifest: &Path) -> Result<()> {
    run_observed(manifest, |_, _| {})
}

/// Called on the export thread just before submission. The production binary
/// never exposes a device control switch through its manifest or environment.
#[doc(hidden)]
pub fn run_observed(
    manifest: &Path,
    mut before_submit: impl FnMut(i64, &crate::GpuSession),
) -> Result<()> {
    let started = Instant::now();
    if fs::metadata(manifest)?.len() > 256 << 20 {
        return Err("export manifest too large".into());
    }
    let job: Job = serde_json::from_slice(&fs::read(manifest)?)?;
    let dir = manifest.parent().ok_or("missing private directory")?;
    let cancel = dir.join("cancel");
    let plan = Plan::parse(&job.edl)?;
    if job.version != 1
        || job.frames != plan.frame_count
        || job.frames <= 0
        || job.references.len() > 64
        || job.references.iter().any(|&f| f < 0 || f >= job.frames)
    {
        return Err("invalid export clock or reference frame".into());
    }
    let manifest_us = us(started.elapsed());
    let mut composer = Composer::new(Role::Export)?;
    let configuring = Instant::now();
    composer.configure(&plan)?;
    let projection_us = us(configuring.elapsed());
    let (width, height) = composer.size().ok_or("export requires W8 projection")?;
    let [fps_num, fps_den] = plan.fps;
    let device = composer.session.device.clone();
    let opening = Instant::now();
    let mode = job.rate_control.as_deref().unwrap_or("cbr");
    let rate = match mode {
        "cbr" if job.quality == 0 && job.max_bitrate == 0 => RateControl::Constant,
        "vbr" if job.quality == 0 => RateControl::Variable {
            max_bitrate: job.max_bitrate,
        },
        "cq" if job.max_bitrate == 0 => RateControl::Quality(job.quality),
        _ => return Err("invalid rate control".into()),
    };
    let mut encoder = NvEncoder::with_rate_control(
        &device,
        &composer.session.queue,
        Config {
            width,
            height,
            fps_num,
            fps_den,
            bitrate: job.bitrate,
        },
        rate,
    )?;
    let nvenc_us = us(opening.elapsed());
    let (tx, rx) = crossbeam_channel::bounded(1);
    let mut pool = Pool::new(job.ffmpeg, composer.session.decoder_device(), tx).for_runtime();
    let mut sink = Output {
        bitstream: BufWriter::new(File::create_new(dir.join("video.h264"))?),
        next: 0,
    };
    let mut traces = BufWriter::new(File::create_new(dir.join("frames.jsonl"))?);
    let mut readbacks = 0;
    let mut video_uploads = 0;
    let mut caption_frames = 0;
    let mut gpu_copies = 0;
    let mut plane_inputs = 0;
    let mut references = 0;
    let mut glyphs = 0;
    let mut gaps = 0;
    let mut black_intervals: Vec<[i64; 2]> = Vec::new();
    let warm = Instant::now();
    for index in 0..job.frames {
        let start = Instant::now();
        if cancel.exists() {
            return Err("export cancelled".into());
        }
        let at = plan.ms_at(index);
        let clips = plan.layers(index);
        let pictures = decode(&mut pool, &clips, at, &rx, &cancel)?;
        let ready: Vec<_> = clips
            .iter()
            .zip(&pictures)
            .filter_map(|(clip, pic)| pic.as_ref().map(|f| (*clip, f)))
            .collect();
        if ready.is_empty() {
            gaps += 1;
            if let Some(last) = black_intervals.last_mut()
                && last[1] == index
            {
                last[1] += 1;
            } else {
                black_intervals.push([index, index + 1]);
            }
        }
        let generation = 1; // this worker can process only one immutable EDL
        let leases = ready
            .iter()
            .map(|(_, f)| FrameLease::acquire(f, generation)?.import(&device, generation))
            .collect::<std::result::Result<Vec<_>, String>>()?;
        let inputs: Vec<_> = ready
            .iter()
            .zip(leases.iter())
            .map(|((clip, f), planes)| {
                let source_us = clip.source_us(at);
                PlaneInput {
                    track_id: &clip.track_id,
                    clip_id: &clip.id,
                    source_us,
                    lookup_us: clip.last_allowed_us(source_us),
                    pts_us: f.pts_us,
                    gpu_copy: Some(planes.copied),
                    visible: (f.width, f.height),
                    coded: (planes.texture.width(), planes.texture.height()),
                    bt709: f.bt709,
                    full_range: f.full_range,
                    y: &planes.y,
                    uv: &planes.uv,
                }
            })
            .collect();
        plane_inputs += inputs.len();
        let mut commands = device.create_command_encoder(&wgpu::CommandEncoderDescriptor {
            label: Some("composite + captions + encoder"),
        });
        let mut trace = composer.record(RenderFrame {
            started: start,
            device: &device,
            encoder: &mut commands,
            project_epoch: job.project,
            edit_epoch: job.revision,
            transport_epoch: generation,
            frame: index,
            project_us: (at * 1000.).round() as i64,
            size: (width, height),
            inputs: &inputs,
        })?;
        SharedPlanes::return_to_common(&mut commands, leases.iter().map(|p| &p.texture));
        let submitting = Instant::now();
        before_submit(index, &composer.session);
        let packets = encoder
            .push_with_encoder(commands, composer.video.frame_texture()?, index as u64)
            .map_err(|e| {
                composer
                    .session
                    .health
                    .fail(format!("NVENC frame {index}: {e}"))
            })?;
        trace.submitted_at_us = us(warm.elapsed());
        trace.stages_us.encode = us(submitting.elapsed());
        sink.packets(packets)?;
        composer.session.health.check()?;
        trace.stages_us.total = us(start.elapsed());
        video_uploads += trace.video_uploads;
        gpu_copies += trace.gpu_copies;
        caption_frames += usize::from(trace.caption_drawn);
        glyphs += trace.glyph_uploads;
        serde_json::to_writer(&mut traces, &trace)?;
        writeln!(traces)?;
        if job.references.contains(&index) {
            let data = composer.reference()?;
            let mut file = File::create_new(dir.join(format!("reference-{index}.bgra")))?;
            file.write_all(&data)?;
            readbacks += data.len();
            references += 1;
        }
        if index % 15 == 0 || index == job.frames - 1 {
            println!("{}", index + 1);
        }
    }
    let tail = encoder.finish()?;
    let flushed = tail.len();
    sink.packets(tail)?;
    sink.bitstream.flush()?;
    traces.flush()?;
    composer.session.drain()?;
    let runtime = warm.elapsed();
    let stats = encoder.stats();
    if stats.submitted != job.frames as u64
        || stats.packets != stats.submitted
        || sink.next != stats.packets
        || stats.compressed_bytes != sink.bitstream.get_ref().metadata()?.len()
        || stats.output_fence < stats.submitted
        || video_uploads != 0
    {
        return Err("incomplete or non-GPU export".into());
    }
    let readers = pool.opened;
    let retirement = Instant::now();
    drop(pool);
    let decode_close_us = us(retirement.elapsed());
    let close = Instant::now();
    drop(encoder);
    let nvenc_close_us = us(close.elapsed());
    let info = composer.session.adapter.get_info();
    let report = serde_json::json!({
        "api":1, "project":job.project,"revision":job.revision,"revision_key":job.revision_key,
        "setup_us":{"manifest":manifest_us,"device":composer.device_us,
            "video_renderer":composer.renderer_us,"projection_and_subtitles":projection_us,
            "nvenc":nvenc_us,"decoder_shutdown":decode_close_us,"encoder_shutdown":nvenc_close_us},
        "black_intervals":black_intervals, "process":std::process::id(),"adapter":info.name,"backend":format!("{:?}",info.backend),
        "frames":stats.submitted,"packets":stats.packets,"compressed_bytes":stats.compressed_bytes,
        "peak_pending":stats.peak_pending,"flushed":flushed,"output_fence":stats.output_fence,
        "width":width,"height":height,"fps":plan.fps,"bitrate":job.bitrate,
        "rate_control":mode,"max_bitrate":job.max_bitrate,"quality":job.quality,
        "decoder_opens":readers,"plane_inputs":plane_inputs,"video_uploads":video_uploads,
        "gpu_copies":gpu_copies,"direct_slices":plane_inputs-gpu_copies,
        "caption_frames":caption_frames,"glyph_uploads":glyphs,"gaps":gaps,
        "diagnostic_readbacks":references,"diagnostic_bytes":readbacks,
        "stream_us":us(runtime),"worker_us":us(started.elapsed())
    });
    let out = File::create_new(dir.join("receipt.json"))?;
    serde_json::to_writer_pretty(out, &report)?;
    Ok(())
}
