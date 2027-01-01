//! Decoder ownership, bounded lookahead and reverse GOP refill. The visual
//! worker never waits on a source reader to notice a new seek or black gap.
use crate::decoder::{self, DecoderBackend, Frame, GpuDevice};
use crate::ring::Ring;
use arc_swap::ArcSwap;
use crossbeam_channel::{Receiver, Sender, bounded};
use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, Ordering},
};
use std::thread::{self, JoinHandle};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Demand {
    pub target: i64,
    pub reverse: bool,
    pub playing: bool,
}

#[derive(Clone, Default)]
pub struct Stats {
    pub backend: String,
    pub reason: String,
    pub decoded: u64,
    pub seeks: u64,
    pub reverse_blocks: u64,
    pub extent: Option<(i64, i64)>,
    pub error: String,
}

#[derive(Default)]
struct Cache {
    ring: Ring,
    stats: Stats,
}

struct Shared {
    runtime: bool,
    cancel: Arc<AtomicBool>,
    target: ArcSwap<Demand>,
    cache: Mutex<Cache>,
    notify: Sender<()>,
}

impl Shared {
    fn cache(&self) -> std::sync::MutexGuard<'_, Cache> {
        self.cache.lock().unwrap_or_else(|e| e.into_inner())
    }
    fn cancelled(&self) -> bool {
        self.cancel.load(Ordering::Acquire)
    }
    fn wake(&self) {
        let _ = self.notify.try_send(());
    }
}

struct Lane {
    path: String,
    last_use: u64,
    requested: Demand,
    shared: Arc<Shared>,
    wake: Sender<()>,
    join: Option<JoinHandle<()>>,
}

pub struct Lookup {
    pub ready: bool,
    pub frame: Option<Arc<Frame>>,
    pub stats: Stats,
    pub bytes: usize,
}

impl Lane {
    fn start(
        path: &str,
        demand: Demand,
        runtime: bool,
        ffmpeg: &str,
        device: GpuDevice,
        notify: Sender<()>,
    ) -> Result<Self, String> {
        let shared = Arc::new(Shared {
            runtime,
            cancel: Arc::new(AtomicBool::new(false)),
            target: ArcSwap::from_pointee(demand),
            cache: Mutex::new(Cache::default()),
            notify,
        });
        let (wake, rx) = bounded(1);
        let name = path.to_owned();
        let exe = ffmpeg.to_owned();
        let inner = shared.clone();
        let join = thread::Builder::new()
            .name("tb-video".into())
            .spawn(move || {
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    let open = if runtime {
                        decoder::open_runtime
                    } else {
                        decoder::open
                    };
                    let mut reader = open(&name, &exe, device, inner.cancel.clone())?;
                    let result = decode(&inner, rx, reader.as_mut());
                    if let Err(reason) = &result
                        && !inner.cancelled()
                    {
                        // Report before draining an unresponsive worker.
                        inner.cache().stats.error = reason.clone();
                        inner.wake();
                    }
                    // Return the decoder's sample leases before dropping the
                    // reader. A retired frame may still be pinned by wgpu.
                    let retired = std::mem::take(&mut inner.cache().ring);
                    drop(retired);
                    result
                }))
                .unwrap_or_else(|_| Err("video worker panic".into()));
                if let Err(e) = result
                    && !inner.cancelled()
                {
                    inner.cache().stats.error = e;
                    inner.wake();
                }
            })
            .map_err(|e| e.to_string())?;
        Ok(Self {
            path: path.into(),
            last_use: 0,
            requested: demand,
            shared,
            wake,
            join: Some(join),
        })
    }
    fn request(&mut self, demand: Demand, tick: u64) -> Lookup {
        self.last_use = tick;
        // A request and the retirement of obsolete DXVA samples must be
        // observed atomically. Never wake a seek with the old DPB pinned.
        let mut cache = self.shared.cache();
        #[cfg(windows)]
        cache.ring.retire_direct(demand.target, demand.reverse);
        if demand != self.requested {
            self.requested = demand;
            self.shared.target.store(Arc::new(demand));
            let _ = self.wake.try_send(());
        }
        let frame = cache.ring.find(demand.target);
        Lookup {
            ready: frame.is_some() || cache.ring.before_first(demand.target),
            frame,
            stats: Stats {
                extent: cache.ring.pts_extent(),
                ..cache.stats.clone()
            },
            bytes: cache.ring.bytes(),
        }
    }
    fn cancel(&self) {
        self.shared.cancel.store(true, Ordering::Release);
        let _ = self.wake.try_send(());
    }
}

impl Drop for Lane {
    fn drop(&mut self) {
        self.cancel();
        if let Some(j) = self.join.take() {
            let _ = j.join();
        }
    }
}

fn decode(
    shared: &Shared,
    rx: Receiver<()>,
    reader: &mut dyn DecoderBackend,
) -> Result<(), String> {
    let mut last: Option<i64> = None;
    let mut untouched = true;
    let mut eof = false;
    let mut consecutive_misses = 0;
    while !shared.cancelled() {
        let job = **shared.target.load();
        let target = job.target;
        let lead = if !job.playing {
            0
        } else if job.reverse {
            165_000
        } else if reader.backend().starts_with("mf-d3d11") {
            16_000
        } else {
            125_000
        };
        let (hit, previous, enough) = {
            let cache = shared.cache();
            let ring = &cache.ring;
            let hit = ring.find(target).is_some() || ring.before_first(target);
            let previous = if job.reverse && job.playing && hit {
                ring.reverse_start(target, lead)
            } else {
                None
            };
            let enough = hit && (job.reverse || !job.playing || ring.enough_forward(target, lead));
            (hit, previous, enough)
        };
        if enough && previous.is_none() {
            consecutive_misses = 0;
            if rx.recv().is_err() {
                break;
            }
            continue;
        }
        let reverse = job.reverse && job.playing;
        let mut start = previous.unwrap_or_else(|| {
            if reverse {
                (target - 200_000).max(0)
            } else {
                target
            }
        });
        let stop = if reverse { target } else { target + lead };
        // Keep draining a decoder that is already heading towards this point.
        // Jump to the nearest keyframe after a discontinuity, never per frame.
        let stream_ok = !eof
            && last.is_some_and(|p| {
                p <= stop
                    && p >= start - 400_000
                    && (hit || p <= target)
                    && previous.is_none()
                    && !reverse
            });
        if !stream_ok {
            if consecutive_misses > 0 {
                start = (start - 1_000_000).max(0);
            }
            if !untouched || start > 0 {
                untouched = false;
                reader.seek(start)?;
                if !reverse && start > 0 {
                    reader.preroll_to(target);
                }
                shared.cache().stats.seeks += 1;
            }
            if reverse {
                shared.cache().stats.reverse_blocks += 1;
            }
            last = None;
            eof = false;
        }
        // A short forward gap is cheaper to drain in MF than to re-seek
        // or copy/upload every skipped frame. Never invent a continuous
        // PTS interval across pictures omitted by preroll_to.
        let jumped = shared.runtime
            && stream_ok
            && !hit
            && !reverse
            && last.is_some_and(|p| target - p > 50_000);
        if jumped {
            reader.preroll_to(target);
        }
        let mut announced = hit;
        let mut interrupted = false;
        let mut frames = 0;
        loop {
            if shared.cancelled() {
                return Ok(());
            }
            let latest = **shared.target.load();
            if latest.reverse != job.reverse
                || (latest.target != target
                    && (!latest.playing || latest.target.abs_diff(target) > 350_000))
            {
                interrupted = true;
                break;
            }
            untouched = false;
            // Stream random forward preroll through the small DXVA lease
            // pool instead of copying every discarded picture to VRAM.
            reader.set_target(if reverse { latest.target } else { 0 });
            let Some(frame) = reader.next_frame()? else {
                eof = true;
                let mut cache = shared.cache();
                if let Some(end) = last {
                    cache.ring.finish(end);
                } else if start == 0 {
                    return Err("decoder returned no pictures".into());
                }
                break;
            };
            let pts = frame.pts_us;
            frames += 1;
            if frames > 20_000 {
                return Err("decoder did not reach target".into());
            }
            {
                let mut cache = shared.cache();
                let stats = &mut cache.stats;
                stats.decoded += 1;
                if stats.backend != reader.backend() {
                    stats.backend = reader.backend().into();
                }
                if stats.reason != reader.fallback_reason() {
                    stats.reason = reader.fallback_reason().into();
                }
                // A first sample beyond the target proves there was no
                // skipped predecessor (VFR hold). Otherwise leave a hole.
                let previous = if jumped && frames == 1 && pts <= target {
                    None
                } else {
                    last
                };
                cache.ring.put(
                    frame,
                    previous,
                    !jumped && last.is_none() && start == 0,
                    target,
                );
                if !reverse {
                    cache.ring.discard_preroll(last, pts, target);
                }
                if !announced
                    && (cache.ring.find(target).is_some() || cache.ring.before_first(target))
                {
                    announced = true;
                    shared.wake();
                }
            }
            last = Some(pts);
            if pts > stop {
                break;
            }
        }
        shared.wake();
        // The consumer may have displayed and retired this lease while we
        // decoded lookahead. An obsolete target is not a coverage miss.
        // Synchronise with request()'s ring retirement under the same lock.
        let cache = shared.cache();
        if interrupted || **shared.target.load() != job {
            consecutive_misses = 0;
            continue;
        }
        if cache.ring.find(target).is_none() && !cache.ring.before_first(target) {
            consecutive_misses += 1;
            if consecutive_misses > 2 {
                return Err(format!("no decoder coverage at {target} us"));
            }
        } else {
            consecutive_misses = 0;
        }
    }
    Ok(())
}

/// Two discontinuous regions of the same take can use different pre-read
/// cursors. Plan swaps preserve all retained source cursors and frame leases.
pub struct Pool {
    lanes: Vec<Lane>,
    runtime: bool,
    ffmpeg: String,
    device: GpuDevice,
    notify: Sender<()>,
    tick: u64,
    pub opened: u64,
}

impl Pool {
    pub fn new(ffmpeg: String, device: GpuDevice, notify: Sender<()>) -> Self {
        Self {
            lanes: vec![],
            runtime: false,
            ffmpeg,
            device,
            notify,
            tick: 0,
            opened: 0,
        }
    }
    pub fn for_runtime(mut self) -> Self {
        self.runtime = true;
        self
    }

    pub fn begin(&mut self) {
        self.tick += 1;
    }
    pub fn get(&mut self, path: &str, job: Demand) -> Result<Lookup, String> {
        let mut choice = self
            .lanes
            .iter()
            .enumerate()
            .filter(|(_, l)| l.path == path && l.last_use != self.tick)
            .min_by_key(|(_, l)| l.requested.target.abs_diff(job.target))
            .map(|(i, _)| i);
        if choice.is_none() {
            if self.lanes.len() >= 4 {
                let Some((i, _)) = self
                    .lanes
                    .iter()
                    .enumerate()
                    .filter(|(_, l)| l.last_use != self.tick)
                    .min_by_key(|(_, l)| l.last_use)
                else {
                    return Err("video decoder capacity reached".into());
                };
                self.lanes.swap_remove(i);
            }
            let lane = Lane::start(
                path,
                job,
                self.runtime,
                &self.ffmpeg,
                self.device.clone(),
                self.notify.clone(),
            )?;
            choice = Some(self.lanes.len());
            self.lanes.push(lane);
            self.opened += 1;
        }
        Ok(self.lanes[choice.unwrap()].request(job, self.tick))
    }

    pub fn remove_failed(&mut self) {
        self.lanes
            .retain(|l| l.shared.cache().stats.error.is_empty());
    }

    pub fn retain_sources(&mut self, plan: &crate::edl::Plan) {
        self.lanes
            .retain(|l| plan.video.iter().any(|v| v.path == l.path));
    }
}
impl Drop for Pool {
    fn drop(&mut self) {
        for l in &self.lanes {
            l.cancel();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Interrupt<'a> {
        shared: &'a Shared,
        seeks: Vec<i64>,
    }

    impl DecoderBackend for Interrupt<'_> {
        fn seek(&mut self, t: i64) -> Result<(), String> {
            self.seeks.push(t);
            // Simulate a second key press before the first seek's initial read.
            if self.seeks.len() == 1 {
                self.shared.target.store(Arc::new(Demand {
                    target: 0,
                    reverse: false,
                    playing: false,
                }));
            }
            Ok(())
        }
        fn next_frame(&mut self) -> Result<Option<Frame>, String> {
            self.shared.cancel.store(true, Ordering::Release);
            Ok(Some(Frame {
                pts_us: *self.seeks.last().unwrap(),
                duration_us: 1000,
                width: 2,
                height: 2,
                keyframe: true,
                bt709: true,
                full_range: false,
                pixels: decoder::Pixels::Nv12(vec![0; 6]),
            }))
        }
        fn backend(&self) -> &str {
            "mock"
        }
        fn fallback_reason(&self) -> &str {
            ""
        }
    }

    #[test]
    fn user_rewinds_before_first_read_of_a_seek() {
        let (notify, _) = bounded(1);
        let shared = Shared {
            runtime: false,
            cancel: Arc::new(AtomicBool::new(false)),
            target: ArcSwap::from_pointee(Demand {
                target: 5_000_000,
                reverse: false,
                playing: false,
            }),
            cache: Mutex::new(Cache::default()),
            notify,
        };
        let (_, rx) = bounded(1);
        let mut reader = Interrupt {
            shared: &shared,
            seeks: vec![],
        };
        decode(&shared, rx, &mut reader).unwrap();
        assert_eq!(reader.seeks, [5_000_000, 0]);
        assert_eq!(shared.cache().ring.find(0).unwrap().pts_us, 0);
    }
}
