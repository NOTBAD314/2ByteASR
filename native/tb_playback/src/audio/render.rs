//! Real-time half of the ring. No heap ownership, no lock, no backend calls
//! in fill(). Each device slot records the media position after that frame:
//! during starvation WASAPI can consume silence without advancing the edit.
use super::*;

pub(super) struct Output {
    pub epoch: u64,
    current: Option<Packet>,
    offset: usize,
    eos: bool,
    submitted: u64,
    retired: Vec<u64>,
    output: Vec<Stereo>,
    cursor: usize,
}

impl Output {
    pub fn new(frames: usize) -> Self {
        Self {
            epoch: 0,
            current: None,
            offset: 0,
            eos: false,
            submitted: 0,
            retired: vec![0; frames],
            output: vec![[0.; 2]; frames],
            cursor: 0,
        }
    }

    /// Called only after Stop + Reset, before reading the next generation.
    pub fn switch(&mut self, shared: &Shared, epoch: u64) {
        self.epoch = epoch;
        self.eos = false;
        self.submitted = 0;
        self.cursor = 0;
        self.retired.fill(0);
        self.output.fill([0.; 2]);
        shared.stats.peaks.store(0, Release);
        shared.stats.played.store(0, Release);
        shared.stats.submitted.store(0, Release);
        shared.stats.start_us.store(0, Release);
        shared.stats.epoch.store(epoch, Release);
        self.ready(shared);
    }

    /// The device acknowledged the command after the last grant was
    /// returned. Release old blocks now, before waiting on driver padding.
    /// Keep a freshly published packet if the editor has already resumed.
    pub fn quiet(&mut self, shared: &Shared, next: u64) {
        self.skip_old(shared, next);
        if shared.stale(next) {
            return;
        }
        let partial = self.current.as_ref().is_some_and(|p| p.epoch != next);
        // cut_point does not publish a new transport until after retirement.
        // No later old packet can appear after the publication barrier.
        let remaining = shared.published.load(Acquire) + u64::from(partial);
        let stats = &shared.stats;
        stats.cut_queue_remaining.store(remaining, Relaxed);
        let now = shared.origin.elapsed().as_micros() as u64;
        stats.cut_quiet_us.store(
            now.saturating_sub(stats.cut_requested_us.load(Acquire)),
            Relaxed,
        );
        stats.cut_quiet_epoch.store(self.epoch, Release);
    }

    /// Never drop an incoming generation if an edit races the queue pop.
    pub fn ready(&mut self, shared: &Shared) -> bool {
        !self.eos && self.skip_old(shared, self.epoch)
    }

    fn skip_old(&mut self, shared: &Shared, epoch: u64) -> bool {
        for _ in 0..=QUEUE {
            if self.current.is_none() {
                self.current = shared.pop();
                self.offset = 0;
            }
            let Some(packet) = &self.current else {
                return false;
            };
            if shared.stale(epoch) {
                return false;
            }
            if packet.epoch == epoch {
                return true;
            }
            shared
                .stats
                .dropped_frames
                .fetch_add((packet.len - self.offset) as u64, Relaxed);
            self.current = None;
        }
        false
    }

    /// Number of endpoint frames still pending is from GetCurrentPadding.
    pub fn retire(&self, shared: &Shared, padding: usize) -> bool {
        let n = self.retired.len();
        let count = if padding >= n {
            shared.stats.played.load(Relaxed)
        } else {
            self.retired[(self.cursor + n - 1 - padding) % n]
        };
        // Each grant fills the free slots. The oldest n-padding slots have
        // just left WASAPI; sample peaks here exclude still-pending frames.
        if padding < n {
            let mut peaks = [0f32; 2];
            for i in 0..n - padding {
                let frame = self.output[(self.cursor + i) % n];
                peaks[0] = peaks[0].max(frame[0].abs());
                peaks[1] = peaks[1].max(frame[1].abs());
            }
            let bits = peaks[0].to_bits() as u64 | ((peaks[1].to_bits() as u64) << 32);
            shared.stats.peaks.store(bits, Release);
        }
        shared.stats.played.store(count, Release);
        self.eos && count == self.submitted
    }

    pub fn fill(&mut self, shared: &Shared, target: &mut [Stereo]) -> bool {
        let mut missed = false;
        for frame in target.iter_mut() {
            // Check even inside a partially consumed block. Never reuse a
            // stale sample to fill a hole in the new generation.
            if shared.stale(self.epoch) {
                target.fill([0.; 2]);
                return false;
            }
            if self.current.is_none() {
                self.ready(shared);
            }
            if let Some(packet) = &self.current
                && packet.epoch == self.epoch
            {
                if self.submitted == 0 {
                    let us = packet.submitted_at.elapsed().as_micros() as u64;
                    shared.stats.start_us.store(us, Release);
                }
                let volume = f32::from_bits(shared.volume.load(Acquire));
                *frame = packet.samples[self.offset].map(|s| (s * volume).clamp(-1., 1.));
                self.submitted += 1;
                self.offset += 1;
                if self.offset == packet.len {
                    self.eos = packet.last;
                    self.current = None;
                }
            } else {
                missed |= !self.eos;
                *frame = [0.; 2];
            }
            self.output[self.cursor] = *frame;
            self.retired[self.cursor] = self.submitted;
            self.cursor = (self.cursor + 1) % self.retired.len();
        }
        if missed {
            shared.stats.underruns.fetch_add(1, Relaxed);
        }
        shared.stats.submitted.store(self.submitted, Release);
        shared.stats.callbacks.fetch_add(1, Relaxed);
        !shared.stale(self.epoch)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn put(shared: &Shared, epoch: u64, tone: f32, len: usize, last: bool) {
        let packet = Packet {
            epoch,
            samples: [[tone; 2]; BLOCK],
            len,
            last,
            submitted_at: Instant::now(),
        };
        assert!(shared.push(packet));
    }

    #[test]
    fn old_audio_and_partial_blocks_are_ineligible_after_edit() {
        let shared = Shared::new();
        let mut out = Output::new(48);
        let mut device = [[0.; 2]; 48];
        shared.epoch.store(1, Release);
        put(&shared, 1, 0.25, BLOCK, false);
        out.switch(&shared, 1);
        assert!(out.fill(&shared, &mut device));
        assert_eq!(device, [[0.25; 2]; 48]);
        for epoch in 2..=21 {
            shared.epoch.store(epoch, Release);
            put(&shared, epoch, epoch as f32 / 100., BLOCK, false);
            assert!(!out.fill(&shared, &mut device));
            assert_eq!(device, [[0.; 2]; 48]);
            out.switch(&shared, epoch);
            assert!(out.fill(&shared, &mut device));
            assert_eq!(device, [[epoch as f32 / 100.; 2]; 48]);
        }
        assert_eq!(shared.stats.dropped_frames.load(Relaxed), 20 * 432);
        // Pause, trim and resume without ever submitting the old lane.
        shared.epoch.store(22, Release);
        out.switch(&shared, 22);
        assert!(!out.ready(&shared));
        put(&shared, 22, 0.75, BLOCK, false);
        shared.epoch.store(23, Release);
        put(&shared, 23, -0.5, BLOCK, false);
        out.switch(&shared, 23);
        assert!(out.fill(&shared, &mut device));
        assert_eq!(device, [[-0.5; 2]; 48]);
    }

    #[test]
    fn command_drains_a_full_ring_and_rejects_late_old_generation_publication() {
        let s = Shared::new();
        let mut out = Output::new(8);
        s.invalidate(5);
        put(&s, 5, 0.3, BLOCK, false);
        out.switch(&s, 5);
        let mut device = [[0.; 2]; 8];
        assert!(out.fill(&s, &mut device));
        for _ in 0..QUEUE {
            put(&s, 5, 0.4, BLOCK, false);
        }
        s.invalidate(6);
        out.quiet(&s, 6);
        assert_eq!(s.stats.cut_quiet_epoch.load(Acquire), 5);
        assert_eq!(s.stats.cut_queue_remaining.load(Acquire), 0);
        assert_eq!(
            s.stats.dropped_frames.load(Acquire) as usize,
            (QUEUE + 1) * BLOCK - 8
        );
        assert!(!s.push(Packet {
            epoch: 5,
            samples: [[0.7; 2]; BLOCK],
            len: BLOCK,
            last: false,
            submitted_at: Instant::now()
        }));
        assert!(s.queue.is_empty());
        put(&s, 6, -0.3, BLOCK, false);
        out.switch(&s, 6);
        assert!(out.fill(&s, &mut device));
        assert_eq!(device, [[-0.3; 2]; 8]);
    }

    #[test]
    fn volume_and_output_peaks_follow_retired_stereo_without_reset() {
        let mut audio = Audio::new(String::new());
        audio.shared.epoch.store(7, Release);
        audio.current = Some(Transport::new(7, 0., 1., true, false, 1000.));
        let mut out = Output::new(8);
        out.switch(&audio.shared, 7);
        assert!(audio.shared.push(Packet {
            epoch: 7,
            samples: [[1.5, -0.25]; BLOCK],
            len: BLOCK,
            last: false,
            submitted_at: Instant::now()
        }));
        let mut device = [[0.; 2]; 8];
        assert_eq!(audio.state()["volume"], 1.);
        for (factor, expected) in [(0.5, [0.75, -0.125]), (3., [1., -0.5]), (0., [0., 0.])] {
            audio.set_volume(factor);
            assert!(out.fill(&audio.shared, &mut device));
            assert_eq!(device, [expected; 8]);
            if factor == 0.5 {
                out.retire(&audio.shared, 8);
                assert_eq!(audio.state()["peaks"], json!([0., 0.]));
            }
            out.retire(&audio.shared, 0);
            assert_eq!(audio.state()["peaks"], json!(expected.map(f32::abs)));
        }
        assert_eq!(audio.state()["played_frames"], 24);
        assert_eq!(audio.state()["device_epoch"], 7);
    }

    #[test]
    fn device_padding_and_silence_are_not_played_media() {
        let shared = Shared::new();
        let mut out = Output::new(8);
        shared.epoch.store(1, Release);
        out.switch(&shared, 1);
        put(&shared, 1, 0.25, 5, false);
        let mut device = [[0.; 2]; 8];
        assert!(out.fill(&shared, &mut device));
        assert_eq!(shared.stats.underruns.load(Relaxed), 1);
        assert!(!out.retire(&shared, 5));
        assert_eq!(shared.stats.played.load(Relaxed), 3);
        put(&shared, 1, 0.5, 3, true);
        assert!(out.fill(&shared, &mut device[..3]));
        assert!(!out.retire(&shared, 3));
        assert_eq!(shared.stats.played.load(Relaxed), 5);
        assert!(out.retire(&shared, 0));
        assert_eq!(shared.stats.played.load(Relaxed), 8);
    }
}

#[cfg(test)]
mod heap {
    use super::*;
    use std::alloc::{GlobalAlloc, Layout, System};
    use std::cell::Cell;
    thread_local! {
        // None outside this test's critical sections. A const TLS cell needs
        // neither an allocation nor destructor registration on first access.
        static COUNT:Cell<Option<usize>>=const {Cell::new(None)};
    }

    struct Watch;
    #[global_allocator]
    static WATCH: Watch = Watch;
    fn observe() {
        COUNT.with(|c| {
            if let Some(n) = c.get() {
                c.set(Some(n + 1));
            }
        });
    }

    // SAFETY: the counter never touches the allocation or reenters the heap.
    // System receives exactly the caller's layouts and pointer.
    unsafe impl GlobalAlloc for Watch {
        unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
            observe();
            unsafe { System.alloc(layout) }
        }
        unsafe fn dealloc(&self, p: *mut u8, layout: Layout) {
            observe();
            unsafe { System.dealloc(p, layout) }
        }
    }

    #[test]
    fn fill_retire_starvation_and_epoch_switch_do_not_use_the_heap() {
        let s = Shared::new();
        let mut out = Output::new(1056);
        let mut device = [[0.; 2]; 1056];
        s.epoch.store(1, Release);
        for _ in 0..4 {
            assert!(s.push(Packet {
                epoch: 1,
                samples: [[0.2, -0.3]; BLOCK],
                len: BLOCK,
                last: false,
                submitted_at: Instant::now()
            }));
        }
        COUNT.with(|c| c.set(Some(0)));
        out.switch(&s, 1);
        out.fill(&s, &mut device);
        out.retire(&s, 100);
        s.epoch.store(2, Release);
        out.fill(&s, &mut device);
        out.switch(&s, 2);
        out.fill(&s, &mut device);
        out.retire(&s, 0);
        let calls = COUNT.with(|c| c.replace(None));
        assert_eq!(calls, Some(0));
        assert!(s.stats.underruns.load(Relaxed) > 0);
    }
}
