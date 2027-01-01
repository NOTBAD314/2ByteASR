//! The UI publishes the latest transport generation and never waits for a device.
//! Only the producer owns source readers, stretch state and the track mixer.
//! Only the render thread owns WASAPI and the count of *retired* media frames.
mod decode;
#[cfg(windows)]
mod mf;
#[cfg(windows)]
mod mf_async;
mod mix;
mod render;
#[cfg(windows)]
mod wasapi;

use crate::edl::Plan;
use crossbeam_queue::ArrayQueue;
use serde_json::{Value, json};
use std::collections::{BTreeMap, VecDeque};
use std::sync::atomic::{
    AtomicBool, AtomicU32, AtomicU64,
    Ordering::{Acquire, Relaxed, Release},
};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

const HZ: u32 = 48_000;
const PER_MS: f64 = HZ as f64 / 1000.;
const BLOCK: usize = 480;
const QUEUE: usize = 20;
const SCRUB_MS: f64 = 80.;
type Stereo = [f32; 2];

#[derive(Clone, Copy)]
struct Transport {
    epoch: u64,
    anchor: f64,
    rate: f64,
    total: u64,
    scrub: bool,
    submitted_at: Instant,
}

impl Transport {
    fn new(
        epoch: u64,
        position: f64,
        rate: f64,
        playing: bool,
        scrub: bool,
        duration: f64,
    ) -> Self {
        let scrub = !playing && scrub;
        let (anchor, rate, distance) = if scrub {
            let span = duration.min(SCRUB_MS);
            (position.min(duration - span), 1., span)
        } else {
            let span = if !playing {
                0.
            } else if rate < 0. {
                position
            } else {
                duration - position
            };
            (position, rate, span)
        };
        Self {
            epoch,
            anchor,
            rate,
            total: (distance * PER_MS / rate.abs()).ceil() as u64,
            scrub,
            submitted_at: Instant::now(),
        }
    }

    fn at(self, frame: u64) -> f64 {
        self.anchor + self.rate * frame as f64 / PER_MS
    }
}

struct Request {
    source_generation: u64,
    plan: Arc<Plan>,
    transport: Transport,
}

struct Packet {
    epoch: u64,
    samples: [Stereo; BLOCK],
    len: usize,
    last: bool,
    submitted_at: Instant,
}

type Meters = BTreeMap<String, [f32; 2]>;

#[derive(Default)]
struct Info {
    backend: String,
    error: String,
    frames: usize,
    period: EndpointPeriod,
    epoch: u64,
    decoder: String,
    fallback: String,
    decode_error: String,
    // The producer may run ahead. Publish the levels for the block actually
    // crossing the endpoint, never the tail of the read-ahead queue.
    levels: VecDeque<(u64, Meters)>,
}

/// Requested engine periods use the stream rate; the instantaneous device
/// observation has its own mix rate. A zero observation means unavailable.
#[derive(Default, Clone, Copy, serde::Serialize)]
struct EndpointPeriod {
    low_latency_requested: bool,
    default_frames: u32,
    fundamental_frames: u32,
    min_frames: u32,
    max_frames: u32,
    requested_frames: u32,
    current_frames: u32,
    current_rate: u32,
}

#[derive(Default)]
struct Stats {
    epoch: AtomicU64,
    played: AtomicU64,
    retired_epoch: AtomicU64,
    retired_frames: AtomicU64,
    fence_timeouts: AtomicU64,
    cut_epoch: AtomicU64,
    cut_requested_us: AtomicU64,
    cut_quiet_epoch: AtomicU64,
    cut_quiet_us: AtomicU64,
    cut_queue_remaining: AtomicU64,
    cut_phase_us: AtomicU64,
    cut_wait_us: AtomicU64,
    cut_pending: AtomicU64,
    cut_period_us: AtomicU64,
    peaks: AtomicU64,
    submitted: AtomicU64,
    callbacks: AtomicU64,
    underruns: AtomicU64,
    dropped_frames: AtomicU64,
    resets: AtomicU64,
    start_us: AtomicU64,
}

struct Shared {
    epoch: AtomicU64,
    closed: AtomicBool,
    volume: AtomicU32,
    failed: AtomicBool,
    latest: Mutex<Option<Request>>,
    // Only the non-real-time control and producer threads use this gate.
    // The endpoint never acquires it. This closes the race between a
    // producer's last stale check and publishing a packet after a cut.
    publication: Mutex<()>,
    origin: Instant,
    info: Mutex<Info>,
    queue: ArrayQueue<Packet>,
    published: AtomicU64,
    primed: AtomicU64,
    stats: Stats,
    #[cfg(windows)]
    wake: Option<wasapi::Event>,
}

impl Shared {
    fn new() -> Self {
        Self {
            epoch: AtomicU64::new(0),
            closed: AtomicBool::new(false),
            volume: AtomicU32::new(1f32.to_bits()),
            failed: AtomicBool::new(false),
            latest: Mutex::new(None),
            publication: Mutex::new(()),
            origin: Instant::now(),
            info: Mutex::new(Info::default()),
            queue: ArrayQueue::new(QUEUE),
            published: AtomicU64::new(0),
            primed: AtomicU64::new(u64::MAX),
            stats: Stats::default(),
            #[cfg(windows)]
            wake: wasapi::Event::new().ok(),
        }
    }

    fn invalidate(&self, epoch: u64) {
        let _guard = self.publication.lock().unwrap_or_else(|e| e.into_inner());
        self.epoch.store(epoch, Release);
    }

    fn push(&self, packet: Packet) -> bool {
        let _guard = self.publication.lock().unwrap_or_else(|e| e.into_inner());
        if self.stale(packet.epoch) || self.queue.push(packet).is_err() {
            return false;
        }
        self.published.fetch_add(1, Release);
        true
    }

    fn pop(&self) -> Option<Packet> {
        // ArrayQueue may spin when a writer has reserved but not initialized
        // an entry. One producer and one reader: only pop completed entries.
        if self.published.load(Acquire) == 0 {
            return None;
        }
        let packet = self.queue.pop();
        self.published.fetch_sub(1, Relaxed);
        packet
    }

    fn stale(&self, epoch: u64) -> bool {
        self.epoch.load(Acquire) != epoch || self.closed.load(Acquire) || self.failed.load(Acquire)
    }

    fn signal(&self) {
        #[cfg(windows)]
        if let Some(event) = &self.wake {
            event.signal();
        }
    }

    fn fail(&self, error: String) {
        self.failed.store(true, Release);
        self.info.lock().unwrap_or_else(|e| e.into_inner()).error = error;
        self.signal();
    }
}

pub struct Audio {
    #[cfg(windows)]
    endpoint: Option<String>,
    #[cfg(windows)]
    clock_audit: Option<wasapi::AuditQueue>,
    source_generation: u64,
    ffmpeg: String,
    shared: Arc<Shared>,
    workers: Vec<JoinHandle<()>>,
    current: Option<Transport>,
    position: f64,
    duration: f64,
}

impl Audio {
    pub fn new(ffmpeg: String) -> Self {
        Self {
            #[cfg(windows)]
            endpoint: None,
            #[cfg(windows)]
            clock_audit: None,
            source_generation: 0,
            ffmpeg,
            shared: Arc::new(Shared::new()),
            workers: Vec::new(),
            current: None,
            position: 0.,
            duration: 0.,
        }
    }

    /// Select one explicit render endpoint for this instance only. No
    /// system defaults are changed. A missing endpoint is an error, never
    /// permission to redirect audio to an unrelated device.
    #[cfg(windows)]
    pub fn on_endpoint(ffmpeg: String, id: String) -> Result<Self, String> {
        if id.is_empty() || id.contains('\0') {
            return Err("invalid WASAPI endpoint ID".into());
        }
        let mut audio = Self::new(ffmpeg);
        audio.endpoint = Some(id);
        Ok(audio)
    }

    /// Opt-in validation only. Keep the default device callback free of
    /// extra COM queries. Serialize the record off the endpoint thread.
    #[cfg(windows)]
    pub fn enable_clock_audit(&mut self) -> Result<(), String> {
        if !self.workers.is_empty() {
            return Err("enable clock audit before playback".into());
        }
        self.clock_audit = Some(Arc::new(ArrayQueue::new(8)));
        Ok(())
    }

    #[cfg(windows)]
    pub fn take_cut_audit(&self) -> Option<Value> {
        serde_json::to_value(self.clock_audit.as_ref()?.pop()?).ok()
    }

    #[cfg(windows)]
    fn start(&mut self) {
        let ffmpeg = self.ffmpeg.clone();
        let render = self.shared.clone();
        let decode = self.shared.clone();
        let endpoint = self.endpoint.clone();
        let audit = self.clock_audit.clone();
        let run = move |shared: Arc<Shared>| {
            if let Err(error) = wasapi::serve(&shared, endpoint.as_deref(), audit.as_ref()) {
                shared.fail(format!("WASAPI: {error}"));
            }
        };
        let first = thread::Builder::new()
            .name("tb-audio-out".into())
            .spawn(move || {
                if std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| run(render.clone())))
                    .is_err()
                {
                    render.fail("audio output thread exited unexpectedly".into());
                }
            });
        match first {
            Err(e) => {
                self.shared.fail(e.to_string());
                return;
            }
            Ok(handle) => self.workers.push(handle),
        }
        match thread::Builder::new()
            .name("tb-audio-decode".into())
            .spawn(move || {
                if std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    produce(&decode, ffmpeg)
                }))
                .is_err()
                {
                    decode.fail("audio producer exited unexpectedly".into());
                }
            }) {
            Err(e) => self.shared.fail(e.to_string()),
            Ok(handle) => self.workers.push(handle),
        }
    }

    #[cfg(not(windows))]
    fn start(&mut self) {
        self.shared.fail("WASAPI requires Windows".into());
    }

    /// Preview gain is not an edit. Already queued media takes the new gain
    /// when it crosses the render endpoint, without rebasing the clock.
    pub fn set_volume(&mut self, factor: f32) {
        if factor.is_finite() {
            self.shared
                .volume
                .store(factor.clamp(0., 2.).to_bits(), Release);
        }
    }

    /// Project boundaries invalidate open files and pages, even when media
    /// paths are reused. Keep the generation on every queued command so a
    /// subsequent play or seek cannot coalesce away the invalidation.
    pub fn invalidate_sources(&mut self) {
        self.source_generation = self.source_generation.wrapping_add(1);
    }

    pub fn update(
        &mut self,
        plan: Arc<Plan>,
        epoch: u64,
        position_ms: f64,
        rate: f64,
        playing: bool,
        scrub: bool,
    ) {
        if self.shared.closed.load(Acquire) {
            return;
        }
        // Invalidate before any potentially expensive plan work.
        self.shared.invalidate(epoch);
        self.shared.signal();
        self.duration = plan.duration_ms as f64;
        self.position = position_ms.clamp(0., self.duration);
        let audible = plan.has_audio();
        let transport = Transport::new(
            epoch,
            self.position,
            rate,
            playing && audible,
            scrub && audible,
            self.duration,
        );
        self.current = audible.then_some(transport);
        if !audible && self.workers.is_empty() {
            return;
        }
        // A missing or unplugged endpoint hands time to the monotonic clock.
        // A subsequent command may recover without replacing the engine.
        if self.shared.failed.load(Acquire) && self.workers.iter().all(|t| t.is_finished()) {
            self.workers.clear();
            let volume = self.shared.volume.load(Acquire);
            self.shared = Arc::new(Shared::new());
            self.shared.volume.store(volume, Release);
            self.shared.epoch.store(epoch, Release);
        }
        *self.shared.latest.lock().unwrap_or_else(|e| e.into_inner()) = Some(Request {
            source_generation: self.source_generation,
            plan,
            transport,
        });
        if self.workers.is_empty() {
            self.start();
        } else if let Some(worker) = self.workers.last() {
            worker.thread().unpark();
        }
    }

    /// Freeze the endpoint at input time, before the editor builds a new plan.
    /// This is a control-thread handshake only. The device never waits on it.
    /// Report the sample frontier at Stop, never the submitted/writable frontier.
    pub fn cut_point(&mut self) -> Option<f64> {
        let t = self.current?;
        if self.shared.stale(t.epoch) || t.scrub || t.total == 0 {
            return None;
        }
        let stats = &self.shared.stats;
        let requested = self.shared.origin.elapsed().as_micros() as u64;
        let played = if stats.epoch.load(Acquire) == t.epoch {
            stats.played.load(Acquire)
        } else {
            0
        };
        stats.cut_requested_us.store(requested, Relaxed);
        stats.cut_epoch.store(t.epoch, Release);
        self.shared.invalidate(t.epoch + 1);
        self.shared.signal();
        if played == 0
            && (stats.epoch.load(Acquire) != t.epoch || stats.submitted.load(Acquire) == 0)
        {
            return Some(self.position);
        }
        let limit = Instant::now() + Duration::from_millis(3);
        while stats.retired_epoch.load(Acquire) != t.epoch {
            if Instant::now() >= limit {
                stats.fence_timeouts.fetch_add(1, Relaxed);
                return Some(t.at(played));
            }
            thread::yield_now();
        }
        let consumed = stats.retired_frames.load(Acquire).max(played).min(t.total);
        Some(t.at(consumed).clamp(0., self.duration))
    }

    pub fn position_ms(&self, epoch: u64) -> Option<f64> {
        let t = self.current?;
        if t.epoch != epoch || self.shared.stale(epoch) {
            return None;
        }
        if t.scrub || self.shared.stats.epoch.load(Acquire) != epoch {
            return Some(self.position);
        }
        let frames = self.shared.stats.played.load(Acquire).min(t.total);
        Some(t.at(frames).clamp(0., self.duration))
    }

    pub fn state(&self) -> Value {
        let shared = &self.shared;
        let stats = &shared.stats;
        let info = shared.info.lock().unwrap_or_else(|e| e.into_inner());
        let epoch = shared.epoch.load(Acquire);
        let live =
            self.current.is_some() && stats.epoch.load(Acquire) == epoch && !shared.stale(epoch);
        let played = if live { stats.played.load(Acquire) } else { 0 };
        let submitted = if live {
            stats.submitted.load(Acquire)
        } else {
            0
        };
        let active = self.current.filter(|t| live && played < t.total);
        let bits = if active.is_some() {
            stats.peaks.load(Acquire)
        } else {
            0
        };
        let peaks = [
            f32::from_bits(bits as u32),
            f32::from_bits((bits >> 32) as u32),
        ];
        let fresh = info.epoch == epoch && self.current.is_some();
        let mut meters = serde_json::Map::new();
        if fresh
            && active.is_some()
            && played > 0
            && let Some((_, levels)) = info.levels.iter().rev().find(|(start, _)| *start < played)
        {
            for (track, [peak, rms]) in levels {
                meters.insert(track.clone(), json!({"peak":peak,"rms":rms}));
            }
        }
        json!({
            "backend": if self.current.is_some() {info.backend.as_str()} else {"silent"},
            "decoder": if fresh {info.decoder.as_str()} else {""},
            "fallback": if fresh {info.fallback.as_str()} else {""},
            "error": if fresh && info.error.is_empty() {&info.decode_error} else {&info.error},
            "sample_rate": HZ, "buffer_frames": info.frames, "period": info.period,
            "cut_quiet_epoch":stats.cut_quiet_epoch.load(Acquire),
            "cut_quiet_us":stats.cut_quiet_us.load(Relaxed),
            "cut_queue_remaining":stats.cut_queue_remaining.load(Relaxed),
            "epoch": epoch, "device_epoch": stats.epoch.load(Acquire),
            "submitted_frames": submitted, "played_frames": played,
            "first_submit_us": if live {stats.start_us.load(Acquire)} else {0},
            "cut_phase_us":stats.cut_phase_us.load(Relaxed), "cut_wait_us":stats.cut_wait_us.load(Relaxed),
            "cut_pending":stats.cut_pending.load(Relaxed), "cut_period_us":stats.cut_period_us.load(Relaxed),
            "cut_ack_timeouts": stats.fence_timeouts.load(Relaxed), "callbacks": stats.callbacks.load(Relaxed), "underruns":stats.underruns.load(Relaxed),
            "discarded_frames": stats.dropped_frames.load(Relaxed), "resets": stats.resets.load(Relaxed),
            "volume": f32::from_bits(shared.volume.load(Acquire)), "peaks":peaks,
            "meters": meters, "scrubbing":active.is_some_and(|t|t.scrub)
        })
    }

    pub fn close(&mut self) {
        self.current = None;
        self.shared.closed.store(true, Release);
        self.shared.signal();
        for worker in &self.workers {
            worker.thread().unpark();
        }
        #[cfg(windows)]
        if let Some(decode) = self
            .workers
            .iter()
            .find(|w| w.thread().name() == Some("tb-audio-decode"))
        {
            wasapi::interrupt_io(decode);
        }
        for worker in self.workers.drain(..) {
            // Never detach an MTA/endpoint worker. Even a defective driver
            // that ignores cancellation must not outlive the engine.
            let _ = worker.join();
        }
    }
}

impl Drop for Audio {
    fn drop(&mut self) {
        self.close();
    }
}

fn produce(shared: &Shared, ffmpeg: String) {
    let mut bank = decode::Bank::new(ffmpeg);
    let mut generation = 0;
    while !shared.closed.load(Acquire) && !shared.failed.load(Acquire) {
        let next = shared
            .latest
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .take();
        let Some(Request {
            source_generation,
            plan,
            transport: t,
        }) = next
        else {
            thread::park_timeout(Duration::from_millis(100));
            continue;
        };
        let cancelled = || shared.stale(t.epoch);
        if cancelled() {
            continue;
        }
        if generation != source_generation {
            bank.clear();
            generation = source_generation;
        }
        bank.prepare(&plan);
        {
            let mut info = shared.info.lock().unwrap_or_else(|e| e.into_inner());
            info.epoch = t.epoch;
            info.decoder.clear();
            info.fallback.clear();
            info.decode_error.clear();
            info.levels.clear();
        }
        if t.total == 0 {
            bank.prime(&plan, t.anchor, cancelled);
            continue;
        }
        let mut mixer = mix::Mixer::new(&plan, t);
        let mut start = 0;
        while start < t.total && !cancelled() {
            if shared.queue.is_full() {
                // An edit unparks us immediately. No notifications, allocation
                // or thread management are needed on the render thread.
                thread::park_timeout(Duration::from_millis(3));
                continue;
            }
            let (packet, levels) = mixer.next(&mut bank, start, cancelled);
            if cancelled() {
                break;
            }
            {
                let mut info = shared.info.lock().unwrap_or_else(|e| e.into_inner());
                info.levels.push_back((start, levels));
                if info.levels.len() > QUEUE + 100 {
                    info.levels.pop_front();
                }
                info.decoder.clone_from(&bank.decoder);
                info.fallback.clone_from(&bank.fallback);
                info.decode_error.clone_from(&bank.error);
            }
            start += packet.len as u64;
            if !shared.push(packet) {
                if cancelled() {
                    break;
                }
                // Only this thread produces; no other writer can fill a slot.
                shared.fail("audio producer lost its reserved slot".into());
                return;
            }
            if start == t.total.min((BLOCK * 3) as u64) {
                shared.primed.store(t.epoch, Release);
                shared.signal();
            }
        }
    }
}
