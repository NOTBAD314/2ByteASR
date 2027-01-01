//! All gain, time stretching and meter work is off the device thread.
use super::decode::Pcm;
use super::*;
use crate::edl::AudioClip;

struct Window<'a> {
    first: u64,
    end: u64,
    clip: &'a AudioClip,
}

impl<'a> Window<'a> {
    fn new(clip: &'a AudioClip, t: Transport) -> Option<Self> {
        let left = clip.timeline_in_ms as f64;
        let right = clip.timeline_out_ms as f64;
        let finish = clip.source_out_ms as f64;
        let locate = |src: f64| {
            if src <= clip.source_in_ms as f64 {
                return left;
            }
            if src >= clip.source_ms(right) {
                return right;
            }
            if clip.speed_curve.0.is_empty() {
                return left + (src - clip.source_in_ms as f64) / clip.playback_rate;
            }
            // Positive piecewise-linear rates make the integral monotone.
            let (mut a, mut b) = (left, right);
            for _ in 0..50 {
                let mid = (a + b) * 0.5;
                if clip.source_ms(mid) < src {
                    a = mid;
                } else {
                    b = mid;
                }
            }
            b
        };
        let a = locate(clip.stream_start_ms);
        let b = locate(finish);
        let scale = PER_MS / t.rate;
        let (first, end) = if t.rate > 0. {
            (
                ((a - t.anchor) * scale - 1e-7).ceil() as u64,
                ((b - t.anchor) * scale - 1e-7).ceil() as u64,
            )
        } else {
            // In reverse sample zero is the sample immediately *before* the
            // cursor. An exact cut starts in the clip on its left.
            (
                ((b - t.anchor) * scale + 1e-7).floor() as u64,
                ((a - t.anchor) * scale + 1e-7).floor() as u64,
            )
        };
        let end = end.min(t.total);
        (first < end).then_some(Self { first, end, clip })
    }
}

struct Voice<'a> {
    window: Window<'a>,
    tail: Vec<Stereo>,
}

impl Voice<'_> {
    fn render(
        &mut self,
        bank: &mut impl Pcm,
        t: Transport,
        start: u64,
        out: &mut [Stereo],
        cancel: impl Fn() -> bool,
    ) {
        let clip = self.window.clip;
        let reverse = t.rate < 0.;
        let frame = |ms: f64| ((ms - clip.stream_start_ms) * PER_MS).round() as i64;
        // A seek is another hard trim. A short final grain must shrink here
        // instead of reaching backwards for samples from the previous epoch.
        let edge = frame(clip.source_ms(t.at(self.window.first)));
        let lo = frame(clip.source_in_ms as f64)
            .max(0)
            .max(if reverse { 0 } else { edge });
        let hi = frame(clip.source_out_ms as f64).min(if reverse { edge } else { i64::MAX });
        if hi <= lo {
            return;
        }
        let anchor = frame(clip.source_ms(t.at(start)));
        let straight =
            clip.speed_curve.0.is_empty() && (t.rate.abs() * clip.playback_rate - 1.).abs() < 1e-9;
        let n = out.len();
        let mut pcm = [[0.; 2]; BLOCK];
        if straight {
            let first = if reverse { anchor - n as i64 } else { anchor };
            let a = lo.max(first);
            let b = hi.min(first + n as i64);
            if a < b {
                bank.read(
                    clip,
                    a,
                    &mut pcm[(a - first) as usize..(b - first) as usize],
                    cancel,
                );
            }
            if reverse {
                pcm[..n].reverse();
            }
        } else {
            // Stereo WSOLA: advance analysis on the exact integrated source
            // clock, but play each grain at its original pitch. Match the same
            // phase offset in both channels. No grain crosses either source trim.
            let width = (hi - lo).min((2 * BLOCK) as i64);
            let nominal = (if reverse { anchor - width } else { anchor }).clamp(lo, hi - width);
            let radius = if self.tail.is_empty() {
                0
            } else {
                BLOCK as i64
            };
            let a = (nominal - radius).max(lo);
            let b = (nominal + width + radius).min(hi);
            let mut source = [[0.; 2]; BLOCK * 4];
            bank.read(clip, a, &mut source[..(b - a) as usize], cancel);
            let ideal = if reverse {
                source[..(b - a) as usize].reverse();
                (b - nominal - width) as usize
            } else {
                (nominal - a) as usize
            };
            let index = alignment(
                &self.tail,
                &source[..(b - a) as usize],
                width as usize,
                ideal,
            );
            let grain = &source[index..index + width as usize];
            for i in 0..n {
                let fresh = grain[i % grain.len()];
                pcm[i] = if let Some(prev) = self.tail.get(i) {
                    let w = (i + 1) as f32 / BLOCK as f32;
                    [
                        prev[0] + (fresh[0] - prev[0]) * w,
                        prev[1] + (fresh[1] - prev[1]) * w,
                    ]
                } else {
                    fresh
                };
            }
            self.tail.clear();
            self.tail
                .extend((0..BLOCK).map(|i| grain[(i + n) % grain.len()]));
        }
        for (i, target) in out.iter_mut().enumerate() {
            let at = t.at(start + i as u64 + u64::from(reverse));
            let amp = clip.gain(at);
            target[0] += pcm[i][0] * amp;
            target[1] += pcm[i][1] * amp;
        }
    }
}

fn alignment(previous: &[Stereo], input: &[Stereo], width: usize, ideal: usize) -> usize {
    if previous.is_empty() || input.len() == width {
        return ideal;
    }
    let last = input.len() - width;
    let len = previous.len().min(width);
    let score = |offset: usize, stride: usize| {
        let (mut dot, mut energy) = (0f32, 0f32);
        for i in (0..len).step_by(stride) {
            let a = previous[i];
            let b = input[i + offset];
            dot += a[0] * b[0] + a[1] * b[1];
            energy += a[0] * a[0] + a[1] * a[1] + b[0] * b[0] + b[1] * b[1];
        }
        2. * dot / (1e-12 + energy) - 0.02 * offset.abs_diff(ideal) as f32 / BLOCK as f32
    };
    let mut best = ideal;
    let mut high = score(ideal, 4);
    for offset in (0..=last).step_by(4) {
        let candidate = score(offset, 4);
        if candidate > high {
            best = offset;
            high = candidate;
        }
    }
    high = score(best, 1);
    for offset in best.saturating_sub(4)..=(best + 4).min(last) {
        let candidate = score(offset, 1);
        if candidate > high {
            best = offset;
            high = candidate;
        }
    }
    best
}

pub(super) struct Mixer<'a> {
    t: Transport,
    pending: Vec<Window<'a>>,
    active: Vec<Voice<'a>>,
}

impl<'a> Mixer<'a> {
    pub fn new(plan: &'a Plan, t: Transport) -> Self {
        let solo = plan.audio.iter().any(|c| c.solo);
        let mut pending = plan
            .audio
            .iter()
            .filter(|c| !c.muted && (!solo || c.solo))
            .filter_map(|c| Window::new(c, t))
            .collect::<Vec<_>>();
        pending.sort_by_key(|w| std::cmp::Reverse(w.first));
        Self {
            t,
            pending,
            active: vec![],
        }
    }

    pub fn next(
        &mut self,
        bank: &mut impl Pcm,
        start: u64,
        cancel: impl Fn() -> bool,
    ) -> (Packet, Meters) {
        let t = self.t;
        let end = (start + BLOCK as u64).min(t.total);
        let len = (end - start) as usize;
        let mut packet = Packet {
            epoch: t.epoch,
            samples: [[0.; 2]; BLOCK],
            len,
            last: end == t.total,
            submitted_at: t.submitted_at,
        };
        self.active.retain(|v| v.window.end > start);
        while self.pending.last().is_some_and(|w| w.first < end) {
            self.active.push(Voice {
                window: self.pending.pop().unwrap(),
                tail: vec![],
            });
        }
        let mut tracks = BTreeMap::new();
        for voice in &mut self.active {
            if cancel() {
                break;
            }
            let w = &voice.window;
            let a = w.first.max(start);
            let b = w.end.min(end);
            let lane = tracks
                .entry(w.clip.track_id.as_str())
                .or_insert_with(|| [[0.; 2]; BLOCK]);
            voice.render(
                bank,
                t,
                a,
                &mut lane[(a - start) as usize..(b - start) as usize],
                &cancel,
            );
        }
        let mut meters = Meters::new();
        for (id, lane) in tracks {
            let (mut peak, mut sum) = (0f32, 0f64);
            for (i, frame) in lane[..len].iter().enumerate() {
                for (channel, &value) in frame.iter().enumerate() {
                    peak = peak.max(value.abs());
                    sum += f64::from(value).powi(2);
                    packet.samples[i][channel] += value;
                }
            }
            meters.insert(
                id.to_string(),
                [peak, (sum / (len * 2) as f64).sqrt() as f32],
            );
        }
        // Never play an old tail after a cut. A 2 ms ramp on the new edge
        // and a matching known end ramp bound the click without a stale mix.
        for (i, frame) in packet.samples[..len].iter_mut().enumerate() {
            let pos = start + i as u64;
            let scale = (pos.min(t.total - 1 - pos) as f32 / (2. * PER_MS as f32)).min(1.);
            for v in frame {
                *v = if v.is_finite() { *v * scale } else { 0. };
            }
        }
        (packet, meters)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Pattern;
    impl Pcm for Pattern {
        fn read(&mut self, clip: &AudioClip, first: i64, out: &mut [Stereo], _: impl Fn() -> bool) {
            assert!(first >= 0);
            assert!(
                first + out.len() as i64
                    <= ((clip.source_out_ms as f64 - clip.stream_start_ms) * PER_MS).round() as i64
            );
            for (i, sample) in out.iter_mut().enumerate() {
                let index = first + i as i64;
                let value = match clip.path.as_str() {
                    "ramp" => index as f32 / 48_000.,
                    "forward_cut" => {
                        if index >= 995 * 48 {
                            0.25
                        } else {
                            -0.75
                        }
                    }
                    "reverse_cut" => {
                        if index < 5 * 48 {
                            0.25
                        } else {
                            -0.75
                        }
                    }
                    "tone" => {
                        (index as f64 * std::f64::consts::TAU * 997. / HZ as f64).sin() as f32 * 0.8
                    }
                    _ => 0.25,
                };
                *sample = [value, -value];
            }
        }
    }

    fn clip(path: &str, track: &str) -> AudioClip {
        AudioClip {
            path: path.into(),
            track_id: track.into(),
            timeline_out_ms: 2000,
            source_out_ms: 2000,
            ..AudioClip::default()
        }
    }

    #[test]
    fn per_track_meters_gain_solo_muting_and_mixed_clips() {
        let mut plan = Plan {
            audio: vec![clip("a", "A"), clip("b", "B"), clip("c", "A")],
            ..Default::default()
        };
        plan.audio[1].gain_db = 20. * 0.5f64.log10();
        let t = Transport::new(1, 0., 1., true, false, 2000.);
        let (packet, levels) = Mixer::new(&plan, t).next(&mut Pattern, 0, || false);
        assert_eq!(packet.samples[96], [0.625, -0.625]);
        assert_eq!(packet.samples[0], [0.; 2]);
        assert_eq!(levels["A"], [0.5, 0.5]);
        assert_eq!(levels["B"], [0.125, 0.125]);
        plan.audio[0].muted = true;
        plan.audio[2].solo = true;
        let (packet, levels) = Mixer::new(&plan, t).next(&mut Pattern, 0, || false);
        assert_eq!(packet.samples[96], [0.25, -0.25]);
        assert_eq!(levels.len(), 1);
        assert_eq!(levels["A"], [0.25, 0.25]);
    }

    #[test]
    fn delayed_stream_and_trim_are_half_open_even_in_reverse() {
        let mut c = clip("ramp", "A");
        c.stream_start_ms = 3.;
        c.source_out_ms = 7;
        let plan = Plan {
            audio: vec![c],
            ..Default::default()
        };
        let play = |anchor, rate| {
            let t = Transport::new(1, anchor, rate, true, false, 100.);
            Mixer::new(&plan, t)
                .next(&mut Pattern, 0, || false)
                .0
                .samples
        };
        let fwd = play(0., 1.);
        let rev = play(10., -1.);
        for i in 0..BLOCK {
            let value = if (144..336).contains(&i) {
                (i - 144) as f32 / 48_000.
            } else {
                0.
            };
            assert_eq!(fwd[i][0], value, "forward sample {i}");
            assert_eq!(rev[BLOCK - 1 - i][0], value, "reverse sample {i}");
        }
    }

    #[test]
    fn scrub_window_is_bounded_and_anchored_near_eof() {
        let t = Transport::new(9, 999., -4., false, true, 1000.);
        assert_eq!(t.total, 3840);
        assert_eq!(t.at(t.total), 1000.);
        assert_eq!(t.anchor, 920.);
        assert_eq!(Transport::new(10, 0., 1., false, false, 500.).total, 0);
    }

    #[test]
    fn short_stretched_remainder_never_reads_before_seek_in_either_direction() {
        for (path, anchor, direction) in [("forward_cut", 995., 1.), ("reverse_cut", 5., -1.)] {
            let mut c = clip(path, "A");
            c.timeline_out_ms = 1000;
            c.source_out_ms = 1000;
            let plan = Plan {
                audio: vec![c],
                ..Default::default()
            };
            for speed in [0.25, 0.5, 2., 4.] {
                let t = Transport::new(3, anchor, direction * speed, true, false, 1000.);
                let mut mixer = Mixer::new(&plan, t);
                for start in (0..t.total).step_by(BLOCK) {
                    let (packet, meters) = mixer.next(&mut Pattern, start, || false);
                    assert_eq!(meters["A"], [0.25; 2], "{path} {speed} {start}");
                    assert!(packet.samples[..packet.len].iter().all(|s| s[0] >= 0.));
                }
            }
        }
    }

    #[test]
    fn variable_rate_does_not_transpose_or_flip_channel_phase() {
        let plan = Plan {
            audio: vec![clip("tone", "A")],
            ..Default::default()
        };
        for rate in [0.25, 0.5, 1., 2., 4., -1., -2.] {
            let t = Transport::new(
                1,
                if rate < 0. { 1700. } else { 300. },
                rate,
                true,
                false,
                2000.,
            );
            let mut mixer = Mixer::new(&plan, t);
            let mut crossings = 0;
            let mut last = 0.;
            let mut energy = 0.;
            for i in 0..30 {
                let packet = mixer.next(&mut Pattern, (i * BLOCK) as u64, || false).0;
                for [l, r] in packet.samples {
                    assert_eq!(l, -r);
                    if last < 0. && l >= 0. {
                        crossings += 1;
                    }
                    last = l;
                    energy += l * l;
                }
            }
            let hz = crossings as f64 / 0.3;
            assert!((hz - 997.).abs() < 10., "rate={rate}, measured={hz}");
            assert!(
                energy / (30 * BLOCK) as f32 > 0.25,
                "rate={rate}, energy={energy}"
            );
        }
    }
}
