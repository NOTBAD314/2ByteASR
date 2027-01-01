use super::*;
use crate::decoder::Pixels;
use crate::gpu::Presenter;
use crate::video::{Demand, Pool};
use crossbeam_channel::Receiver;

pub(super) fn run(
    shared: &Shared,
    ffmpeg: String,
    wake: Receiver<()>,
    messages: Receiver<Request>,
    mut renderer: Option<Box<dyn crate::frame_ir::FrameRenderer>>,
) -> Result<(), String> {
    let supplied = match renderer.as_mut() {
        Some(r) => r.presenter()?,
        None => None,
    };
    let runtime = supplied.is_some();
    let mut gpu = match supplied {
        Some(g) => g,
        None => Presenter::new()?,
    };
    let external = renderer.is_some();
    gpu.renderer = renderer;
    shared.display().gpu = gpu.name.clone();
    let device = gpu.decode_device();
    let new_pool = || {
        let p = Pool::new(ffmpeg.clone(), device.clone(), shared.wake.clone());
        if runtime { p.for_runtime() } else { p }
    };
    let mut demand_started = None;
    let mut waiting_since: Option<(u64, Instant)> = None;
    // Keep the wgpu instance (and D3D12 loader) alive until decoder COM
    // references have been released, including early returns.
    let mut pool = new_pool();
    let mut active = Arc::new(Plan::default());
    let mut project = 0;
    let mut precision = None;
    let mut shown = None;
    let mut redraw = false;
    let mut failed_epoch = None;
    while !shared.closed.load(Ordering::Acquire) {
        let current_project = shared.transport().project;
        if project != current_project {
            gpu.clear_scene()?;
            pool = new_pool();
            project = current_project;
            shown = None;
        }
        for cmd in messages.try_iter() {
            match cmd {
                Request::Attach(hwnd, size) => {
                    // SAFETY: Engine::attach's caller owns the HWND through close().
                    unsafe {
                        gpu.attach(hwnd, size)?;
                    }
                    let mut state = shared.display();
                    state.window = hwnd != 0;
                    state.shown_window = false;
                    redraw = true;
                }
                Request::Resize(size) => {
                    gpu.resize(size)?;
                    redraw = true;
                }
                Request::Overlay(owner, id, data) => {
                    if owner != project {
                        if owner != shared.transport().project {
                            continue;
                        }
                        gpu.clear_scene()?;
                        pool = new_pool();
                        project = owner;
                        shown = None;
                    }
                    gpu.set_overlay(id, data)?;
                    redraw = true;
                }
                Request::Grab(video_only, reply) => {
                    let epoch = shared.generation.load(Ordering::Acquire);
                    let grab = if shown.is_some_and(|(e, _)| e == epoch) && !redraw {
                        gpu.readback(video_only).and_then(|g| {
                            if shared.current(epoch) {
                                Ok(g)
                            } else {
                                Err("superseded grab".into())
                            }
                        })
                    } else {
                        Err("new frame not yet presented".into())
                    };
                    let _ = reply.try_send(grab);
                }
            }
        }

        let (clock, plan, playing, edit) = {
            let mut t = shared.transport();
            if t.project != project {
                continue;
            }
            let c = t.sample();
            (c, t.plan.clone(), c.playing || t.waiting, t.edit_epoch)
        };
        if playing && precision.is_none() {
            precision = Some(Precision::begin());
        }
        if !playing {
            precision = None;
        }
        let frame = plan.frame_at(clock.position_ms);
        let epoch = clock.epoch;
        if !Arc::ptr_eq(&plan, &active) {
            if let Some(renderer) = gpu.renderer.as_mut() {
                renderer.configure(&plan)?;
            }
            pool.retain_sources(&plan);
            active = plan.clone();
        }
        if failed_epoch.is_some_and(|e| e != epoch) {
            pool.remove_failed();
            failed_epoch = None;
            shared.display().error.clear();
        }
        if (redraw || shown != Some((epoch, frame))) && failed_epoch.is_none() && epoch > 0 {
            if demand_started.is_none_or(|(e, f, _)| (e, f) != (epoch, frame)) {
                demand_started = Some((epoch, frame, Instant::now()));
            }
            pool.begin();
            let reverse = clock.rate < 0.;
            let at = plan.ms_at(frame);
            let clips = plan.layers(frame);
            let mut pictures = Vec::new();
            let mut styles = Vec::new();
            let mut stamp = crate::frame_ir::Stamp {
                generation: Some(&shared.generation),
                started: demand_started.map(|(_, _, t)| t),
                project,
                edit,
                epoch,
                frame,
                project_us: (at * 1000.).round() as i64,
                sources: Vec::new(),
            };
            let mut waiting = false;
            let mut pending = Vec::new();
            let mut info = None;
            let mut target_us = None;
            let mut cache_bytes = 0;
            let mut problem = None;
            for clip in &clips {
                let source_us = clip.source_us(at);
                let job = Demand {
                    target: clip.last_allowed_us(source_us),
                    reverse,
                    playing,
                };
                let found = match pool.get(&clip.path, job) {
                    Ok(found) => found,
                    Err(e) => {
                        problem = Some(e);
                        break;
                    }
                };
                if !found.stats.error.is_empty() {
                    problem = Some(found.stats.error.clone());
                }
                if runtime && !found.ready {
                    pending.push(
                        json!({"track":clip.track_id, "clip":clip.id,"target_us":job.target,
                        "backend":found.stats.backend, "decoded":found.stats.decoded,
                        "seeks":found.stats.seeks, "extent_us":found.stats.extent}),
                    );
                }
                info = Some(found.stats);
                target_us = Some(source_us);
                cache_bytes += found.bytes;
                if !found.ready {
                    waiting = true;
                }
                if let Some(pic) = found.frame {
                    pictures.push(pic);
                    styles.push(&clip.style);
                    if external {
                        stamp
                            .sources
                            .push((&clip.track_id, &clip.id, source_us, job.target));
                    }
                }
            }
            // Warm all inputs entering together, including both sides of a
            // black gap. A matching extrapolated PTS is not continuity if the
            // lane will have stopped requesting pictures before that instant.
            if playing && clips.len() < 4 {
                for next in upcoming(&plan, &clips, frame, reverse, clock.rate, runtime) {
                    let next_frame = if reverse { next.last - 1 } else { next.first };
                    let source = next.source_us(plan.ms_at(next_frame));
                    let _ = pool.get(
                        &next.path,
                        Demand {
                            target: next.last_allowed_us(source),
                            reverse,
                            playing: true,
                        },
                    );
                }
            }
            if runtime && shared.current(epoch) {
                if waiting {
                    if waiting_since.is_none_or(|(active, _)| active != epoch) {
                        waiting_since = Some((epoch, Instant::now()));
                    }
                    let elapsed = waiting_since.unwrap().1.elapsed();
                    shared.display().pending =
                        Some(json!({"frame":frame,"epoch":epoch,"sources":pending,
                        "readers":pool.opened,"wait_us":elapsed.as_micros() as u64}));
                    if elapsed > Duration::from_secs(3) {
                        problem = Some("video decoder stalled for three seconds".into());
                    }
                } else {
                    waiting_since = None;
                    shared.display().pending = None;
                }
            }
            if let Some(error) = problem {
                let mut t = shared.transport();
                if t.clock.epoch == epoch {
                    t.update(clock.position_ms, clock.rate, false, false);
                    shared.generation.store(t.clock.epoch, Ordering::Release);
                    shared.display().error = error;
                    failed_epoch = Some(t.clock.epoch);
                    redraw = false;
                }
            } else if !waiting && shared.current(epoch) {
                if gpu.render(&pictures, &styles, stamp, || shared.current(epoch))? {
                    let mut t = shared.transport();
                    if t.clock.epoch == epoch {
                        let mut state = shared.display();
                        if let Some((e, f)) = shown
                            && e == epoch
                        {
                            let steps = frame.abs_diff(f);
                            state.dropped += steps.saturating_sub(clock.rate.abs().ceil() as u64);
                        }
                        state.presented += 1;
                        state.epoch = epoch;
                        state.shown_frame = Some(frame);
                        state.shown_project = project;
                        state.shown_revision = edit;
                        state.shown_window = state.window;
                        state.pts_us = pictures.last().map(|p| p.pts_us);
                        state.target_us = target_us;
                        state.cache_bytes = cache_bytes;
                        state.readers = pool.opened;
                        if let Some(stats) = info {
                            state.backend = stats.backend;
                            state.reason = stats.reason;
                            if let Some(reason) = &gpu.render_warning {
                                state.reason = reason.clone();
                            }
                            state.decoded = stats.decoded;
                            state.seeks = stats.seeks;
                            state.reverse_blocks = stats.reverse_blocks;
                        } else {
                            state.backend = "gap".into();
                            state.reason.clear();
                        }
                        for picture in &pictures {
                            state.width = picture.width;
                            state.height = picture.height;
                            match &picture.pixels {
                                Pixels::Nv12(_) => state.uploads += 1,
                                #[cfg(windows)]
                                Pixels::Shared(s) if s.copied => {
                                    state.gpu_copies += 1;
                                    state.backend = "mf-d3d11-gpu-copy".into();
                                }
                                #[cfg(windows)]
                                Pixels::Shared(_) => {
                                    state.direct += 1;
                                    state.backend = "mf-d3d11-shared".into();
                                }
                            }
                        }
                        if runtime {
                            (state.width, state.height) = gpu.output_size();
                        }
                        demand_started = None;
                        shown = Some((epoch, frame));
                        redraw = false;
                        drop(state);
                        t.visual_ready(epoch);
                    }
                } else {
                    shared.display().skipped += 1;
                }
            }
        }
        let wait = if epoch > 0
            && failed_epoch.is_none()
            && (playing || redraw || shown != Some((epoch, frame)))
        {
            Duration::from_millis(2)
        } else {
            Duration::from_secs(1)
        };
        let _ = wake.recv_timeout(wait);
    }
    gpu.clear_scene()
}

// Windows may round a 2 ms channel timeout to an entire desktop timer tick.
// Balance the process request strictly over active playback, including unwind.
struct Precision(bool);
impl Precision {
    fn begin() -> Self {
        #[cfg(windows)]
        // SAFETY: one matching timeEndPeriod per successful request.
        return Self(unsafe { windows::Win32::Media::timeBeginPeriod(1) == 0 });
        #[cfg(not(windows))]
        Self(false)
    }
}
impl Drop for Precision {
    fn drop(&mut self) {
        #[cfg(windows)]
        if self.0 {
            // SAFETY: matches begin() with identical resolution.
            unsafe {
                windows::Win32::Media::timeEndPeriod(1);
            }
        }
    }
}

/// The bounded reader pool reserves one lane for each current layer. A
/// source may have two disjoint cursors during a transition or across a cut.
fn upcoming<'a>(
    plan: &'a Plan,
    clips: &[&crate::edl::VideoClip],
    frame: i64,
    reverse: bool,
    rate: f64,
    runtime: bool,
) -> Vec<&'a crate::edl::VideoClip> {
    let mut result = Vec::new();
    let mut visit = |next: &'a crate::edl::VideoClip| {
        if next.first >= next.last {
            return false;
        }
        let next_frame = if reverse { next.last - 1 } else { next.first };
        let at = plan.ms_at(next_frame);
        if (at - plan.ms_at(frame)).abs() >= 650. * rate.abs().max(1.) {
            return !reverse;
        }
        let continuous = clips.iter().any(|v| {
            let adjacent = if reverse {
                v.first == next.last
            } else {
                v.last == next.first
            };
            (!runtime || adjacent)
                && v.path == next.path
                && v.source_us(at).abs_diff(next.source_us(at)) < 2000
        });
        if !continuous {
            result.push(next);
        }
        !runtime || clips.len() + result.len() >= 4
    };
    if reverse {
        for v in plan.video.iter().rev().filter(|v| v.last <= frame) {
            if visit(v) {
                break;
            }
        }
    } else {
        let n = plan.video.partition_point(|v| v.first <= frame);
        for v in &plan.video[n..] {
            if visit(v) {
                break;
            }
        }
    }
    result
}

#[test]
fn prewarms_all_discontinuous_layers_across_gap_without_exceeding_capacity() {
    let plan=Plan::parse(r#"{"fps":[60,1],"duration_ms":10000,"video":[
       {"id":"a","path":"a.mp4","track_id":"V1","timeline_in_ms":0,"timeline_out_ms":7000},
       {"id":"b","path":"b.mp4","track_id":"V2","timeline_in_ms":0,"timeline_out_ms":7000},
       {"id":"c","path":"a.mp4","track_id":"V1","timeline_in_ms":7250,"timeline_out_ms":10000,"source_in_ms":7250},
       {"id":"d","path":"b.mp4","track_id":"V2","timeline_in_ms":7250,"timeline_out_ms":10000,"source_in_ms":7250}
    ]}"#).unwrap();
    assert!(upcoming(&plan, &plan.layers(350), 350, false, 1., true).is_empty());
    for frame in [410, 420, 434] {
        let clips = plan.layers(frame);
        let next = upcoming(&plan, &clips, frame, false, 1., true);
        assert_eq!(
            next.iter().map(|v| v.id.as_str()).collect::<Vec<_>>(),
            ["c", "d"]
        );
        assert!(clips.len() + next.len() <= 4);
    }
}
