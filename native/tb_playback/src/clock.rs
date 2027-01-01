//! Project transport, sampled only on control and video threads. The audio
//! callback publishes observations independently and never enters this code.
use std::time::Instant;

#[derive(Clone, Copy, Debug)]
pub struct Clock {
    pub epoch: u64,
    pub position_ms: f64,
    pub playing: bool,
    pub rate: f64,
    pub hardware: bool,
    pub duration_ms: f64,
    at: Instant,
}

impl Clock {
    pub fn new(now: Instant) -> Self {
        Self {
            epoch: 0,
            position_ms: 0.,
            playing: false,
            rate: 1.,
            hardware: false,
            duration_ms: 0.,
            at: now,
        }
    }

    pub fn rebase(&mut self, now: Instant, pos: f64, duration: f64, rate: f64, playing: bool) {
        self.epoch += 1;
        self.position_ms = pos.clamp(0., duration);
        self.duration_ms = duration;
        self.playing = playing && duration > 0.;
        self.rate = rate;
        self.at = now;
        self.hardware = false;
    }

    /// The caller reads only the matching epoch's consumption counter.
    /// Reanchor on every observation so device removal cannot jump back to a
    /// stale wall-time origin. A held hardware counter means buffering.
    pub fn sample(&mut self, now: Instant, audio_position_ms: Option<f64>) -> f64 {
        if self.playing {
            let elapsed = now.saturating_duration_since(self.at).as_secs_f64();
            let measured = audio_position_ms.filter(|p| p.is_finite());
            self.hardware = measured.is_some();
            let next = measured.unwrap_or(self.position_ms + elapsed * 1000. * self.rate);
            self.position_ms = if self.rate > 0. {
                self.position_ms.max(next)
            } else {
                self.position_ms.min(next)
            }
            .clamp(0., self.duration_ms);
            self.at = now;
            if self.ended() {
                self.playing = false;
            }
        }
        self.position_ms
    }

    pub fn start(&mut self, now: Instant) {
        self.playing = self.duration_ms > 0.;
        self.at = now;
    }

    pub fn ended(&self) -> bool {
        if self.rate > 0. {
            self.position_ms >= self.duration_ms
        } else {
            self.position_ms <= 0.
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    #[test]
    fn hardware_is_authoritative_even_during_a_stall() {
        let t = Instant::now();
        let mut c = Clock::new(t);
        c.rebase(t, 30., 400., 1., true);
        let stalled = t + Duration::from_millis(800);
        assert_eq!(c.sample(stalled, Some(30.)), 30.);
        assert_eq!(c.sample(stalled, Some(30.125)), 30.125);
        assert_eq!(c.sample(stalled, Some(29.)), 30.125);
        assert_eq!(c.sample(stalled + Duration::from_millis(10), None), 40.125);
    }

    #[test]
    fn silent_reverse_pause_and_end() {
        let t = Instant::now();
        let mut c = Clock::new(t);
        c.rebase(t, 220., 400., -2., true);
        assert_eq!(c.sample(t + Duration::from_micros(50025), None), 119.95);
        c.rebase(t, 50., 400., -1., false);
        assert_eq!(c.sample(t + Duration::from_secs(5), Some(2.)), 50.);
        c.rebase(t, 50., 400., -1., true);
        assert_eq!(c.epoch, 3);
        assert_eq!(c.sample(t + Duration::from_secs(1), None), 0.);
        assert!(!c.playing);
    }
}
