//! Low-frequency control and observations. Exactly one owner of transport
//! state. Lock order is transport -> display, never held across GPU work.
mod display;
use crate::{
    audio::Audio,
    clock::Clock,
    edl::Plan,
    gpu::{Grab, Overlay},
};
use crossbeam_channel::{Sender, bounded};
use serde_json::{Value, json};
use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, AtomicU64, Ordering},
};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

struct Transport {
    audio: Audio,
    clock: Clock,
    plan: Arc<Plan>,
    edit_epoch: u64,
    project: u64,
    waiting: bool,
    editing: bool,
}

impl Transport {
    fn sample(&mut self) -> Clock {
        let hardware = self
            .audio
            .position_ms(self.clock.epoch * 2 + u64::from(!self.waiting));
        self.clock.sample(Instant::now(), hardware);
        self.clock
    }

    fn update(&mut self, position: f64, rate: f64, play: bool, scrub: bool) {
        let duration = self.plan.duration_ms as f64;
        // Start the endpoint only after the first requested picture exists.
        // Decode readiness never creates play intent by itself.
        self.editing = false;
        self.waiting = play && duration > 0. && !self.plan.video.is_empty();
        self.clock.rebase(
            Instant::now(),
            position,
            duration,
            rate,
            play && !self.waiting,
        );
        let c = self.clock;
        self.audio.update(
            self.plan.clone(),
            c.epoch * 2 + u64::from(!self.waiting),
            c.position_ms,
            c.rate,
            c.playing,
            scrub,
        );
    }

    fn visual_ready(&mut self, epoch: u64) {
        if self.clock.epoch == epoch && self.waiting {
            self.waiting = false;
            let c = self.clock;
            // A single epoch must not be submitted to the endpoint twice.
            // While waiting the audio worker has received only a stop.
            self.audio.update(
                self.plan.clone(),
                c.epoch * 2 + 1,
                c.position_ms,
                c.rate,
                true,
                false,
            );
            self.clock.start(Instant::now());
        }
    }
}

#[derive(Default)]
struct Display {
    epoch: u64,
    shown_frame: Option<i64>,
    shown_window: bool,
    shown_revision: u64,
    pending: Option<Value>,
    shown_project: u64,
    pts_us: Option<i64>,
    target_us: Option<i64>,
    presented: u64,
    dropped: u64,
    skipped: u64,
    width: u32,
    height: u32,
    backend: String,
    gpu: String,
    reason: String,
    error: String,
    gpu_copies: u64,
    direct: u64,
    uploads: u64,
    cache_bytes: usize,
    readers: u64,
    decoded: u64,
    seeks: u64,
    reverse_blocks: u64,
    window: bool,
}

struct Shared {
    transport: Mutex<Transport>,
    display: Mutex<Display>,
    generation: AtomicU64,
    closed: AtomicBool,
    wake: Sender<()>,
}

impl Shared {
    fn signal(&self) {
        let _ = self.wake.try_send(());
    }
    fn transport(&self) -> std::sync::MutexGuard<'_, Transport> {
        self.transport.lock().unwrap_or_else(|e| e.into_inner())
    }
    fn display(&self) -> std::sync::MutexGuard<'_, Display> {
        self.display.lock().unwrap_or_else(|e| e.into_inner())
    }
    fn current(&self, epoch: u64) -> bool {
        !self.closed.load(Ordering::Acquire) && self.generation.load(Ordering::Acquire) == epoch
    }
}

enum Request {
    Attach(isize, (u32, u32)),
    Resize((u32, u32)),
    Overlay(u64, i32, Option<Overlay>),
    Grab(bool, Sender<Result<Grab, String>>),
}

pub struct Engine {
    shared: Arc<Shared>,
    commands: Sender<Request>,
    worker: Mutex<Option<JoinHandle<()>>>,
}

impl Engine {
    pub fn new(ffmpeg: String) -> Result<Self, String> {
        Self::with_renderer(ffmpeg, None)
    }

    pub fn with_renderer(
        ffmpeg: String,
        renderer: Option<Box<dyn crate::frame_ir::FrameRenderer>>,
    ) -> Result<Self, String> {
        let (wake, rx) = bounded(1);
        let (commands, messages) = bounded(16);
        let shared = Arc::new(Shared {
            transport: Mutex::new(Transport {
                audio: Audio::new(ffmpeg.clone()),
                clock: Clock::new(Instant::now()),
                plan: Arc::new(Plan::default()),
                edit_epoch: 0,
                project: 0,
                waiting: false,
                editing: false,
            }),
            display: Mutex::new(Display::default()),
            generation: AtomicU64::new(0),
            closed: AtomicBool::new(false),
            wake,
        });
        let inner = shared.clone();
        let worker = thread::Builder::new()
            .name("tb-present".into())
            .spawn(move || {
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    display::run(&inner, ffmpeg, rx, messages, renderer)
                }))
                .unwrap_or_else(|_| Err("video presenter panic".into()));
                if let Err(error) = result
                    && !inner.closed.load(Ordering::Acquire)
                {
                    let mut transport = inner.transport();
                    let c = transport.sample();
                    transport.update(c.position_ms, c.rate, false, false);
                    inner.display().error = error;
                }
            })
            .map_err(|e| e.to_string())?;
        Ok(Self {
            shared,
            commands,
            worker: Mutex::new(Some(worker)),
        })
    }

    fn change(&self, f: impl FnOnce(&mut Transport) -> Result<(), String>) -> Result<u64, String> {
        self.alive()?;
        let mut t = self.shared.transport();
        if self.shared.closed.load(Ordering::Acquire) {
            return Err("closed".into());
        }
        let old = t.clock.epoch;
        t.sample();
        f(&mut t)?;
        if old != t.clock.epoch {
            self.shared.display().error.clear();
        }
        let epoch = t.clock.epoch;
        self.shared.generation.store(epoch, Ordering::Release);
        drop(t);
        self.shared.signal();
        Ok(epoch)
    }

    fn alive(&self) -> Result<(), String> {
        if self.shared.closed.load(Ordering::Acquire) {
            return Err("playback engine closed".into());
        }
        if self
            .worker
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .as_ref()
            .is_none_or(|w| w.is_finished())
        {
            return Err(format!(
                "presenter stopped: {}",
                self.shared.display().error
            ));
        }
        Ok(())
    }

    pub fn load_plan(&self, json: &str) -> Result<u64, String> {
        let plan = Arc::new(Plan::parse(json)?);
        self.change(|t| {
            t.project += 1;
            t.audio.invalidate_sources();
            t.plan = plan;
            t.edit_epoch = 0;
            t.update(0., 1., false, false);
            Ok(())
        })
    }

    pub fn hot_swap_plan(&self, json: &str, epoch: u64) -> Result<u64, String> {
        let (project, held) = {
            let t = self.shared.transport();
            (t.project, t.editing.then_some(t.clock.epoch))
        };
        let parsed = Plan::parse(json).map(Arc::new);
        self.change(|t| {
            if project != t.project || epoch <= t.edit_epoch {
                return Err("stale plan epoch".into());
            }
            let plan = match parsed {
                Ok(p) => p,
                Err(reason) => {
                    // A failed replacement must never advertise the frozen
                    // transport as playing or resume the now obsolete plan.
                    if t.editing && held == Some(t.clock.epoch) {
                        t.editing = false;
                        self.shared.display().error = reason.clone();
                    }
                    return Err(reason);
                }
            };
            t.edit_epoch = epoch;
            t.plan = plan;
            t.update(
                t.clock.position_ms,
                t.clock.rate,
                t.clock.playing || t.waiting || t.editing,
                false,
            );
            Ok(())
        })
    }

    pub fn play(&self) -> Result<u64, String> {
        self.change(|t| {
            if !t.clock.playing && !t.waiting {
                t.update(t.clock.position_ms, t.clock.rate, true, false);
            }
            Ok(())
        })
    }

    /// Sample the project edit position from the stopped hardware owner.
    /// A rejected edit releases the hold without changing transport intent.
    pub fn begin_edit(&self) -> Result<f64, String> {
        self.alive()?;
        let mut t = self.shared.transport();
        let c = t.sample();
        if !c.playing {
            return Ok(c.position_ms);
        }
        let at = t.audio.cut_point().unwrap_or(c.position_ms);
        t.update(at, c.rate, false, false);
        t.editing = true;
        self.shared
            .generation
            .store(t.clock.epoch, Ordering::Release);
        self.shared.signal();
        Ok(at)
    }

    pub fn cancel_edit(&self) -> Result<u64, String> {
        self.change(|t| {
            if t.editing {
                t.update(t.clock.position_ms, t.clock.rate, true, false);
            }
            Ok(())
        })
    }

    pub fn pause(&self) -> Result<u64, String> {
        self.change(|t| {
            t.update(t.clock.position_ms, t.clock.rate, false, false);
            Ok(())
        })
    }

    pub fn set_rate(&self, rate: f64) -> Result<u64, String> {
        if !(0.25..=4.).contains(&rate.abs()) {
            return Err("expected 0.25 <= |rate| <= 4".into());
        }
        self.change(|t| {
            if t.clock.rate != rate {
                t.update(
                    t.clock.position_ms,
                    rate,
                    t.clock.playing || t.waiting || t.editing,
                    false,
                );
            }
            Ok(())
        })
    }

    pub fn seek_ms(&self, position: f64, scrub_audio: bool) -> Result<u64, String> {
        if !position.is_finite() {
            return Err("non-finite seek".into());
        }
        self.change(|t| {
            let play = t.clock.playing || t.waiting || t.editing;
            t.update(position, t.clock.rate, play, scrub_audio && !play);
            Ok(())
        })
    }

    pub fn set_volume(&self, factor: f32) -> Result<(), String> {
        self.alive()?;
        if !(0.0..=2.0).contains(&factor) {
            return Err("invalid output volume".into());
        }
        self.shared.transport().audio.set_volume(factor);
        Ok(())
    }

    pub fn poll_state(&self) -> Value {
        let mut t = self.shared.transport();
        let c = t.sample();
        let audio = t.audio.state();
        let d = self.shared.display();
        let displayed = d.epoch == c.epoch && d.shown_frame.is_some();
        let request = t.plan.frame_at(c.position_ms);
        let pending = d.pending.as_ref().filter(|p| p["epoch"] == c.epoch);
        let stalled = pending.is_some_and(|p| p["wait_us"].as_u64().unwrap_or_default() >= 50_000);
        let priming = t.waiting || c.playing && c.hardware && audio["played_frames"] == 0;
        let mut state = json!({
            "epoch":c.epoch, "plan_epoch":t.edit_epoch,"position_ms":c.position_ms, "duration_ms":c.duration_ms,
            "rate":c.rate, "playing":c.playing||t.waiting||t.editing,"editing":t.editing,"buffering":priming || stalled,
            "clock":if priming {"preroll"} else if !c.playing {"paused"} else if c.hardware {"audio"} else {"monotonic"},
            "eof":c.ended() && !t.waiting, "frame":request, "presented_frame":d.shown_frame,
            "presented_window":d.shown_window,"presented_project":d.shown_project,"presented_revision":d.shown_revision,
            "presented_epoch":d.epoch, "ready":displayed && !stalled, "pts_us":d.pts_us, "source_target_us":d.target_us,
            "pts_ms":d.pts_us.map(|t|t as f64/1000.), "presented":d.presented,"dropped_frames":d.dropped,
            "surface_skips":d.skipped,"width":d.width,"height":d.height,"backend":d.backend,
            "fallback_reason":d.reason,"error":d.error, "adapter":d.gpu,"window":d.window,
            "gpu_copies":d.gpu_copies,"direct_textures":d.direct,"cpu_uploads":d.uploads,
            "cache_bytes":d.cache_bytes,"decoder_opens":d.readers, "decoded":d.decoded,"decoder_seeks":d.seeks,
            "reverse_blocks":d.reverse_blocks,"meters":audio["meters"],"audio":audio,
            "closed":self.shared.closed.load(Ordering::Acquire)
        });
        state["requested_frame_ready"] = Value::Bool(displayed && d.shown_frame == Some(request));
        if let Some(pending) = pending {
            state["pending_decode"] = pending.clone();
        }
        state
    }

    fn send(&self, cmd: Request) -> Result<(), String> {
        self.alive()?;
        self.commands
            .try_send(cmd)
            .map_err(|_| "busy or closed presenter".to_owned())?;
        self.shared.signal();
        Ok(())
    }

    /// # Safety
    /// Keep the HWND alive through close(). A null HWND selects offscreen render.
    pub unsafe fn attach(&self, hwnd: isize, width: u32, height: u32) -> Result<(), String> {
        self.send(Request::Attach(hwnd, (width.max(1), height.max(1))))
    }
    pub fn resize(&self, width: u32, height: u32) -> Result<(), String> {
        self.send(Request::Resize((width.max(1), height.max(1))))
    }
    pub fn overlay(&self, id: i32, overlay: Option<Overlay>) -> Result<(), String> {
        let project = self.shared.transport().project;
        self.send(Request::Overlay(project, id, overlay))
    }
    pub fn grab_frame(&self) -> Result<Grab, String> {
        self.grab(false)
    }
    pub fn grab(&self, video_only: bool) -> Result<Grab, String> {
        let (tx, rx) = bounded(1);
        self.send(Request::Grab(video_only, tx))?;
        rx.recv_timeout(Duration::from_millis(1700))
            .map_err(|_| "grab timed out".to_owned())?
    }

    pub fn close(&self) {
        let mut worker = self.worker.lock().unwrap_or_else(|e| e.into_inner());
        if !self.shared.closed.swap(true, Ordering::AcqRel) {
            self.shared.signal();
            {
                let mut t = self.shared.transport();
                t.sample();
                t.clock.playing = false;
                t.waiting = false;
                t.editing = false;
                t.clock.epoch += 1;
                self.shared
                    .generation
                    .store(t.clock.epoch, Ordering::Release);
                t.audio.close();
            }
            if let Some(worker) = worker.take() {
                let _ = worker.join();
                *self.shared.display() = Display::default();
            }
        }
    }
}

impl Drop for Engine {
    fn drop(&mut self) {
        self.close();
    }
}

#[cfg(all(windows, test))]
mod tests;
