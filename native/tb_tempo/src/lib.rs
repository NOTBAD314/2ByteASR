// SPDX-License-Identifier: GPL-3.0-only
//! Fixed-rate, stereo-group DSP. No devices, files, threads or codec ownership.
//! NumPy supplies the complementary FIR bands and the exact dry reference.
//! The caller owns all I/O buffers, which are borrowed for one call only.
use std::collections::{HashMap, VecDeque};
use std::f64::consts::TAU;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::{
    atomic::{AtomicU64, Ordering},
    Arc, Mutex, OnceLock,
};

const N: usize = 1024;
const H: usize = N / 2;
const B: usize = H + 1;
const MAX: usize = 4; // stereo tracks; wider groups stay with the portable path
type Stereo = [f64; MAX];

#[derive(Clone, Copy, Default)]
struct Z {
    re: f64,
    im: f64,
}
impl Z {
    const ZERO: Z = Z { re: 0., im: 0. };
    const ONE: Z = Z { re: 1., im: 0. };
    fn unit(angle: f64) -> Z {
        let (im, re) = angle.sin_cos();
        Z { re, im }
    }
    fn conj(self) -> Z {
        Z {
            re: self.re,
            im: -self.im,
        }
    }
    fn mul(self, rhs: Z) -> Z {
        Z {
            re: self.re * rhs.re - self.im * rhs.im,
            im: self.re * rhs.im + self.im * rhs.re,
        }
    }
    fn power(self) -> f64 {
        self.re * self.re + self.im * self.im
    }
    fn scale(self, a: f64) -> Z {
        Z {
            re: self.re * a,
            im: self.im * a,
        }
    }
    fn plus(self, v: Z) -> Z {
        Z {
            re: self.re + v.re,
            im: self.im + v.im,
        }
    }
    fn minus(self, v: Z) -> Z {
        Z {
            re: self.re - v.re,
            im: self.im - v.im,
        }
    }
    fn times_i(self) -> Z {
        Z {
            re: -self.im,
            im: self.re,
        }
    }
}
struct Plan {
    reverse: Vec<usize>,
    twiddle: Vec<Z>,
    weight: Vec<f64>,
    norm: f64,
    spectrum: Vec<f64>,
}
impl Plan {
    fn new() -> Self {
        let weight: Vec<_> = (0..N)
            .map(|i| 0.5 - 0.5 * (TAU * i as f64 / (N - 1) as f64).cos())
            .collect();
        let norm = 1. / weight.iter().map(|x| x * x).sum::<f64>();
        let mut twiddle = vec![Z::ZERO; N];
        let mut h = 1;
        while h < N {
            for j in 0..h {
                twiddle[h + j] = Z::unit(-TAU * j as f64 / (2 * h) as f64)
            }
            h *= 2;
        }
        Self {
            reverse: (0..N)
                .map(|i| i.reverse_bits() >> (usize::BITS - N.trailing_zeros()))
                .collect(),
            twiddle,
            weight,
            norm,
            spectrum: (0..B).map(|i| TAU / N as f64 * i as f64).collect(),
        }
    }
    // Inverse uses the same radix-2 butterflies and conjugated coefficients.
    // Recombine background and attack as real/imaginary output of one inverse.
    fn fft(&self, data: &mut [Z], inverse: bool) {
        debug_assert_eq!(data.len(), N);
        for (i, &j) in self.reverse.iter().enumerate() {
            if j > i {
                data.swap(i, j)
            }
        }
        let mut h = 1;
        while h < N {
            let tw = &self.twiddle[h..2 * h];
            for block in data.chunks_exact_mut(2 * h) {
                let (a, b) = block.split_at_mut(h);
                for ((lo, hi), &w) in a.iter_mut().zip(b).zip(tw) {
                    let t = hi.mul(if inverse { w.conj() } else { w });
                    *hi = lo.minus(t);
                    *lo = lo.plus(t);
                }
            }
            h *= 2;
        }
    }
}
#[derive(Clone, Copy, Default)]
struct Energy {
    bed: f64,
    fresh: f64,
    actual: f64,
    added: f64,
    cross: f64,
}
impl Energy {
    fn add(&mut self, v: Energy, k: f64) {
        self.bed += k * v.bed;
        self.fresh += k * v.fresh;
        self.actual += k * v.actual;
        self.added += k * v.added;
        self.cross += k * v.cross;
    }
    fn coefficients(self) -> Z {
        fn ratio(a: f64, b: f64) -> f64 {
            if a == 0. {
                return 0.;
            }
            let r = ((a + 1e-10) / (b + 1e-10)).sqrt().min(18.);
            if (r - 1.).abs() < 0.025 {
                1.
            } else {
                r
            }
        }
        let a = ratio(self.bed, self.actual);
        let b = ratio(self.fresh, self.added);
        let power = self.actual * a * a + self.added * b * b;
        let cov = self.cross * a * b;
        let scale = ((power + 1e-9) / ((power + cov).max(power * 0.75) + 1e-9)).sqrt();
        Z {
            re: a * scale,
            im: b * scale,
        }
    }
}
type Levels = [Energy; MAX];
type Gain = [Z; MAX];
#[derive(Clone, Copy, Default)]
struct Goal {
    power: Stereo,
    split: Gain,
}
fn smooth(radius: usize) -> Vec<f64> {
    (1..=2 * radius + 1)
        .map(|i| 0.5 - 0.5 * (TAU * i as f64 / (2 * radius + 2) as f64).cos())
        .collect()
}
// Channel pairs keep independent phase and energy histories. Silent channels
// still release existing overlap and reset phase; no noise-floor gate.
struct Channel {
    previous: Vec<Z>,
    phase: Vec<Z>,
    spectrum: Vec<Z>,
    power: Vec<f64>,
    tmp: Vec<Z>,
    overlap: Vec<Z>,
    silent: bool,
}
impl Channel {
    fn new() -> Self {
        Self {
            previous: vec![Z::ZERO; B],
            phase: vec![Z::ONE; B],
            spectrum: vec![Z::ZERO; N],
            power: vec![0.; B],
            tmp: vec![Z::ZERO; B],
            overlap: vec![Z::ZERO; N],
            silent: true,
        }
    }
    fn analyze(&mut self, plan: &Plan, input: &[f32], stride: usize, index: usize) -> f64 {
        let mut norm = 0.;
        for ((sample, &window), row) in self
            .spectrum
            .iter_mut()
            .zip(&plan.weight)
            .zip(input.chunks_exact(stride))
        {
            let value = window * row[index] as f64;
            *sample = Z { re: value, im: 0. };
            norm += value * value;
        }
        self.silent = norm == 0.;
        if self.silent {
            self.power.fill(0.);
            self.phase.fill(Z::ONE);
        } else {
            plan.fft(&mut self.spectrum, false);
            for (p, x) in self.power.iter_mut().zip(&self.spectrum) {
                *p = x.power();
            }
        }
        norm
    }
    fn advance(&mut self, slope: &[f64], turn: &[Z], step: f64) {
        if self.silent {
            return;
        }
        for i in 0..B {
            let cross = self.spectrum[i].mul(self.previous[i].conj());
            self.tmp[i] = if cross.power() < 1e-18 {
                Z::ONE
            } else {
                let phase = cross.mul(turn[i]);
                self.phase[i].mul(Z::unit(step * (slope[i] + phase.im.atan2(phase.re))))
            }
        }
        self.phase[0] = self.tmp[0];
        self.phase[H] = self.tmp[H];
        for i in 1..H {
            let (a, b, c) = (self.power[i - 1], self.power[i], self.power[i + 1]);
            let peak = if a > b && a >= c {
                i - 1
            } else if c > b && c > a {
                i + 1
            } else {
                i
            };
            self.phase[i] = self.tmp[peak];
        }
    }
    fn synth(&mut self, p: &Plan, mask: &[f64], hop: usize) {
        self.previous.copy_from_slice(&self.spectrum[..B]);
        if self.silent {
            return;
        }
        for (k, &weight) in mask.iter().enumerate() {
            let mut value = self.spectrum[k].mul(self.phase[k]);
            if k == 0 || k == H {
                value.im = 0.;
            }
            let fresh = value.scale(weight);
            let bed = value.minus(fresh);
            self.spectrum[k] = bed.plus(fresh.times_i());
            if k > 0 && k < H {
                self.spectrum[N - k] = bed.conj().plus(fresh.conj().times_i());
            }
        }
        p.fft(&mut self.spectrum, true);
        let norm = p.norm * hop as f64 / N as f64;
        for ((a, &b), &w) in self.overlap.iter_mut().zip(&self.spectrum).zip(&p.weight) {
            *a = a.plus(b.scale(norm * w));
        }
    }
    fn shift(&mut self, step: usize) {
        self.overlap.copy_within(step.., 0);
        self.overlap[N - step..].fill(Z::ZERO);
    }
}

struct Lane {
    channels: [Channel; 2],
    mask: Vec<f64>,
    history: VecDeque<(usize, Vec<f64>)>,
    reference: Option<Vec<f64>>,
}
impl Lane {
    fn new() -> Self {
        Self {
            channels: [Channel::new(), Channel::new()],
            mask: vec![0.; B],
            history: VecDeque::new(),
            reference: None,
        }
    }
    fn apply(&mut self, p: &Plan, center: usize, hop: usize, coherent: bool) -> Z {
        while matches!(self.history.front(),Some((at,_)) if center-*at>=N) {
            self.reference = Some(self.history.pop_front().unwrap().1);
        }
        let factor = if center >= H {
            1.
        } else {
            1. / (p.norm * p.weight[H - center..].iter().map(|a| a * a).sum::<f64>())
        };
        let mut saved = Vec::with_capacity(B);
        let (mut total, mut fresh) = (0., 0.);
        let [l, r] = &mut self.channels;
        if coherent {
            r.phase.copy_from_slice(&l.phase);
        }
        for k in 0..B {
            let e = (l.power[k] + r.power[k]) * (if k == 0 || k == H { 0.5 } else { 1. });
            saved.push(e * factor);
            let mask = match &self.reference {
                None => 0.,
                Some(old) => (1. - 3. * old[k] / (e + 1e-10)).max(0.),
            };
            self.mask[k] = mask;
            total += e;
            fresh += e * mask;
        }
        self.history.push_back((center, saved));
        l.synth(p, &self.mask, hop);
        r.synth(p, &self.mask, hop);
        Z {
            re: total - fresh,
            im: fresh,
        }
    }
}

fn fade(prev: f64, now: f64, next: f64, u: f64) -> f64 {
    if u < 0.5 {
        now + (prev - now) * (0.5 - u)
    } else {
        now + (next - now) * (u - 0.5)
    }
}
struct Band {
    speed: f64,
    hop: usize,
    channels: usize,
    frame: usize,
    buffer: Vec<f32>,
    base: usize,
    received: usize,
    last: Option<usize>,
    delta: usize,
    slope: Vec<f64>,
    turn: Vec<Z>,
    lanes: Vec<Lane>,
    targets: VecDeque<Goal>,
    kernel: Vec<f64>,
    levels: VecDeque<Levels>,
    parts: VecDeque<Vec<Z>>,
    prev: Gain,
    next: Option<(Gain, Vec<Z>)>,
    complete: VecDeque<Vec<f64>>,
}
impl Band {
    fn new(speed: f64, channels: usize, bass: bool) -> Self {
        let mut hop = if bass { N / 16 } else { N / 8 };
        while hop as f64 * speed > H as f64 {
            hop /= 2;
        }
        let radius = if speed >= 2. { 2 } else { 5 };
        Self {
            speed,
            hop,
            channels,
            frame: 0,
            buffer: vec![0.; H * channels],
            base: 0,
            received: 0,
            last: None,
            delta: 0,
            slope: vec![0.; B],
            turn: vec![Z::ONE; B],
            lanes: (0..channels / 2).map(|_| Lane::new()).collect(),
            targets: VecDeque::new(),
            kernel: smooth(radius),
            levels: VecDeque::from(vec![Levels::default(); radius]),
            parts: VecDeque::new(),
            prev: Gain::default(),
            next: None,
            complete: VecDeque::new(),
        }
    }
    fn center(&self) -> usize {
        (self.frame as f64 * self.speed).round_ties_even() as usize
    }
    fn accept(&mut self, p: &Plan, samples: &[f32], eof: bool, limit: usize) {
        let c = self.channels;
        self.received += samples.len() / c;
        self.buffer.extend_from_slice(samples);
        loop {
            let t = self.center();
            if !eof && t + H > self.received {
                break;
            }
            if eof && self.frame >= limit + H {
                break;
            }
            let head = (t - self.base) * c;
            if self.buffer.len() < head + N * c {
                self.buffer.resize(head + N * c, 0.);
            }
            let input = &self.buffer[head..head + N * c];
            let width =
                (((self.frame + self.hop) as f64) * self.speed).round_ties_even() as usize - t;
            assert!((1..=H).contains(&width));
            if let Some(last) = self.last {
                if t - last != self.delta {
                    self.delta = t - last;
                    for k in 0..B {
                        self.slope[k] = p.spectrum[k] * self.delta as f64;
                        self.turn[k] = Z::unit(-self.slope[k]);
                    }
                }
            }
            let mut g = Goal::default();
            for (j, lane) in self.lanes.iter_mut().enumerate() {
                let s = 2 * j;
                let ll = lane.channels[0].analyze(p, input, c, s);
                let rr = lane.channels[1].analyze(p, input, c, s + 1);
                let mut lr = 0.;
                if ll > 0. && rr > 0. {
                    for (&w, row) in p.weight.iter().zip(input.chunks_exact(c)) {
                        lr += (w * row[s] as f64) * (w * row[s + 1] as f64);
                    }
                }
                let coherent = lr * lr > 0.985 * 0.985 * ll * rr;
                if self.last.is_some() {
                    let step = self.hop as f64 / self.delta as f64 - 1.;
                    lane.channels[0].advance(&self.slope, &self.turn, step);
                    if !coherent {
                        lane.channels[1].advance(&self.slope, &self.turn, step);
                    }
                }
                g.split[j] = lane.apply(p, t, self.hop, coherent);
                for row in input[H * c..(H + width) * c].chunks_exact(c) {
                    let (l, r) = (row[s] as f64, row[s + 1] as f64);
                    g.power[j] += l * l + r * r;
                }
                g.power[j] *= self.hop as f64 / width as f64;
            }
            self.last = Some(t);
            self.targets.push_back(g);
            if self.frame >= H {
                self.take(self.hop.min(limit - (self.frame - H)));
            }
            for lane in &mut self.lanes {
                for channel in &mut lane.channels {
                    channel.shift(self.hop);
                }
            }
            self.frame += self.hop;
        }
        let drop = self.center() - self.base;
        assert!(drop * c <= self.buffer.len());
        self.buffer.drain(..drop * c);
        self.base += drop;
        if eof {
            for _ in 0..self.kernel.len() / 2 {
                self.smooth_levels(Levels::default());
            }
            if let Some((g, data)) = self.next.take() {
                self.finish(g, g, &data);
            }
            assert!(self.parts.is_empty());
        }
    }
    fn take(&mut self, frames: usize) {
        let here = self.targets.pop_front().unwrap();
        let next = self.targets.front().unwrap();
        let mut levels = Levels::default();
        let mut data = vec![Z::ZERO; frames * self.channels];
        for (j, lane) in self.lanes.iter().enumerate() {
            let scale = here.split[j].plus(next.split[j]);
            let goal = scale.scale(here.power[j] / (scale.re + scale.im).max(1e-12));
            let row = &mut levels[j];
            row.bed = goal.re;
            row.fresh = goal.im;
            for (t, frame) in data.chunks_exact_mut(self.channels).enumerate() {
                for ch in 0..2 {
                    let sample = lane.channels[ch].overlap[t];
                    let (a, b) = (sample.re as f32, sample.im as f32);
                    frame[2 * j + ch] = Z {
                        re: a as f64,
                        im: b as f64,
                    };
                    row.actual += a as f64 * a as f64;
                    row.added += b as f64 * b as f64;
                    row.cross += ((a + b) as f64) * ((a + b) as f64);
                }
            }
            row.cross -= row.actual + row.added;
        }
        self.parts.push_back(data);
        self.smooth_levels(levels);
    }
    fn smooth_levels(&mut self, value: Levels) {
        self.levels.push_back(value);
        if self.levels.len() < self.kernel.len() {
            return;
        }
        let mut levels = Levels::default();
        for (&weight, rec) in self.kernel.iter().zip(&self.levels) {
            for j in 0..self.channels / 2 {
                levels[j].add(rec[j], weight);
            }
        }
        self.levels.pop_front();
        let current = levels.map(Energy::coefficients);
        if let Some((prev, data)) = self.next.take() {
            self.finish(prev, current, &data);
        } else {
            self.prev = current;
        }
        self.next = Some((current, self.parts.pop_front().unwrap()));
    }
    fn finish(&mut self, g: Gain, next: Gain, data: &[Z]) {
        let mut result = Vec::with_capacity(data.len());
        let n = data.len() / self.channels;
        for (t, row) in data.chunks_exact(self.channels).enumerate() {
            let u = t as f64 / n as f64;
            for j in 0..self.channels / 2 {
                let x = fade(self.prev[j].re, g[j].re, next[j].re, u);
                let y = fade(self.prev[j].im, g[j].im, next[j].im, u);
                for a in &row[2 * j..2 * j + 2] {
                    result.push(a.re * x + a.im * y);
                }
            }
        }
        self.prev = g;
        self.complete.push_back(result);
    }
}

#[derive(Default)]
struct Finalize {
    last: Stereo,
    pending: Option<(Stereo, Vec<f64>)>,
}
impl Finalize {
    fn emit(&mut self, g: Stereo, next: Stereo, src: &[f64], ch: usize, out: &mut Vec<f32>) {
        let n = src.len() / ch;
        for (i, row) in src.chunks_exact(ch).enumerate() {
            let u = i as f64 / n as f64;
            for k in 0..ch / 2 {
                let mul = (1. - u) * self.last[k].min(g[k]) + u * g[k].min(next[k]);
                out.push((row[2 * k] * mul) as f32);
                out.push((row[2 * k + 1] * mul) as f32);
            }
        }
        self.last = g;
    }
    fn push(&mut self, src: Vec<f64>, ch: usize, out: &mut Vec<f32>) {
        let mut peak = [0.98_f64; MAX];
        for row in src.chunks_exact(ch) {
            for k in 0..ch / 2 {
                peak[k] = peak[k].max(row[2 * k].abs()).max(row[2 * k + 1].abs());
            }
        }
        let gain = peak.map(|p| 0.98 / p);
        if let Some((g, data)) = self.pending.take() {
            self.emit(g, gain, &data, ch, out);
        }
        self.pending = Some((gain, src));
    }
}
struct Engine {
    plan: Plan,
    rate: f64,
    channels: usize,
    high: Band,
    low: Band,
    out_frames: usize,
    dry: Vec<f32>,
    tail: Vec<f64>,
    coeff: [[f64; 6]; 4],
    records: VecDeque<(Stereo, Stereo)>,
    ready: VecDeque<Vec<f64>>,
    prev: Stereo,
    next: Option<(Stereo, Vec<f64>)>,
    kernel: Vec<f64>,
    finalizer: Finalize,
    emitted: usize,
    finished: bool,
}
impl Engine {
    fn new(rate: f64, channels: usize) -> Self {
        let mut coeff = [[1.; 6]; 4];
        for (i, line) in coeff.iter_mut().enumerate() {
            for (tap, weight) in line.iter_mut().enumerate() {
                for j in 0..6 {
                    if j != tap {
                        *weight *= (2. + (i as f64 / 4.) - j as f64) / (tap as f64 - j as f64);
                    }
                }
            }
        }
        Self {
            plan: Plan::new(),
            rate,
            channels,
            high: Band::new(rate, channels, false),
            low: Band::new(rate, channels, true),
            out_frames: 0,
            dry: Vec::new(),
            tail: vec![0.; 2 * channels],
            coeff,
            records: VecDeque::from(vec![(Stereo::default(), Stereo::default()); 2]),
            ready: VecDeque::new(),
            prev: Stereo::default(),
            next: None,
            kernel: smooth(2),
            finalizer: Finalize {
                last: [1.; MAX],
                pending: None,
            },
            emitted: 0,
            finished: false,
        }
    }
    fn process(&mut self, high: &[f32], low: &[f32], dry: &[f32], end: bool) -> Vec<f32> {
        assert!(!self.finished);
        let c = self.channels;
        self.dry.extend_from_slice(dry);
        let target = if end {
            ((self.high.received + high.len() / c) as f64 / self.rate).round_ties_even() as usize
        } else {
            usize::MAX
        };
        let subtarget = if end {
            ((self.low.received + low.len() / c) as f64 / self.rate).round_ties_even() as usize
        } else {
            usize::MAX
        };
        self.high.accept(&self.plan, high, end, target);
        self.low.accept(&self.plan, low, end, subtarget);
        let mut output = Vec::new();
        while let Some(buf) = self.low.complete.pop_front() {
            self.tail.extend_from_slice(&buf);
        }
        let (mut offset, mut offset_in) = (0, 0);
        while let Some(row) = self.high.complete.front() {
            let n = row.len() / c;
            let sub_len = n.div_ceil(4);
            let boundary = offset + (sub_len + 5) * c;
            if self.tail.len() < boundary {
                if !end {
                    break;
                }
                self.tail.resize(boundary, 0.);
            }
            let mut values = self.high.complete.pop_front().unwrap();
            for (i, frame) in values.chunks_exact_mut(c).enumerate() {
                let start = offset + (i / 4) * c;
                let weights = &self.coeff[i % 4];
                for j in 0..c {
                    let mut y = 0.;
                    for (k, &w) in weights.iter().enumerate() {
                        y += w * self.tail[start + k * c + j];
                    }
                    frame[j] += y;
                }
            }
            offset += sub_len * c;
            let begin = (self.out_frames as f64 * self.rate).round_ties_even() as usize;
            self.out_frames += n;
            let next = (self.out_frames as f64 * self.rate).round_ties_even() as usize;
            let finish = (offset_in + (next - begin) * c).min(self.dry.len());
            let mut power = Stereo::default();
            let mut measured = Stereo::default();
            for frame in self.dry[offset_in..finish].chunks_exact(c) {
                for j in 0..c {
                    let v = frame[j] as f64;
                    power[j / 2] += v * v;
                }
            }
            offset_in = finish;
            for frame in values.chunks_exact(c) {
                for j in 0..c {
                    measured[j / 2] += frame[j] * frame[j];
                }
            }
            for p in &mut power {
                *p *= n as f64 / ((next - begin).max(1) as f64);
            }
            self.ready.push_back(values);
            self.balance(power, measured, &mut output);
        }
        self.dry.drain(..offset_in);
        self.tail.drain(..offset);
        if end {
            self.balance(Stereo::default(), Stereo::default(), &mut output);
            self.balance(Stereo::default(), Stereo::default(), &mut output);
            if let Some((g, row)) = self.next.take() {
                self.mix(g, g, row, &mut output);
            }
            if let Some((g, row)) = self.finalizer.pending.take() {
                self.finalizer.emit(g, g, &row, c, &mut output);
            }
            assert!(self.high.complete.is_empty() && self.ready.is_empty());
            self.finished = true;
        }
        self.emitted += output.len() / c;
        if end {
            assert_eq!(self.emitted, target);
        }
        output
    }
    fn balance(&mut self, power: Stereo, actual: Stereo, out: &mut Vec<f32>) {
        self.records.push_back((power, actual));
        if self.records.len() < self.kernel.len() {
            return;
        }
        let mut gain = Stereo::default();
        for (k, g) in gain[..self.channels / 2].iter_mut().enumerate() {
            let (mut a, mut b) = (0., 0.);
            for ((x, y), &w) in self.records.iter().zip(&self.kernel) {
                a += x[k] * w;
                b += y[k] * w;
            }
            if a > 0. {
                *g = ((a + 1e-12) / (b + 1e-12)).sqrt().min(4.);
            }
        }
        self.records.pop_front();
        if let Some((current, row)) = self.next.take() {
            self.mix(current, gain, row, out);
        } else {
            self.prev = gain;
        }
        self.next = Some((gain, self.ready.pop_front().unwrap()));
    }
    fn mix(&mut self, current: Stereo, next: Stereo, mut row: Vec<f64>, out: &mut Vec<f32>) {
        let c = self.channels;
        let n = row.len() / c;
        for (i, frame) in row.chunks_exact_mut(c).enumerate() {
            for j in 0..c / 2 {
                let mul = fade(self.prev[j], current[j], next[j], i as f64 / n as f64);
                frame[2 * j] *= mul;
                frame[2 * j + 1] *= mul;
            }
        }
        self.finalizer.push(row, c, out);
        self.prev = current;
    }
}

// An opaque monotonically allocated ID remains valid when a decoder moves
// from initial setup to its feeder thread. No heap pointers leave Rust.
type Handles = Mutex<HashMap<u64, Arc<Mutex<Engine>>>>;
fn streams() -> &'static Handles {
    static ITEMS: OnceLock<Handles> = OnceLock::new();
    ITEMS.get_or_init(|| Mutex::new(HashMap::new()))
}
#[unsafe(no_mangle)]
pub extern "C" fn tb_tempo_abi() -> u32 {
    0x00010001
}

#[unsafe(no_mangle)]
pub extern "C" fn tb_tempo_new(rate: f64, channels: u32) -> u64 {
    static IDS: AtomicU64 = AtomicU64::new(1);
    if !(0.1..=8.).contains(&rate) || !matches!(channels, 2 | 4 | 6 | 8) {
        return 0;
    }
    catch_unwind(|| {
        let id = IDS.fetch_add(1, Ordering::Relaxed);
        let engine = Arc::new(Mutex::new(Engine::new(rate, channels as usize)));
        let mut entries = streams().lock().unwrap();
        if entries.len() >= 128 {
            return 0;
        }
        entries.insert(id, engine);
        id
    })
    .unwrap_or(0)
}

#[unsafe(no_mangle)]
pub extern "C" fn tb_tempo_free(id: u64) {
    if let Ok(mut all) = streams().lock() {
        all.remove(&id);
    }
}

/// # Safety
/// Each nonempty input must be an aligned array of the specified number
/// of floats. Output must have room for capacity floats, disjoint from
/// those buffers. The library neither retains nor frees caller buffers.
/// -2 rejects the buffer without consuming the input. Other errors should
/// end the stream; in particular -3 indicates an internal failure.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tb_tempo_feed(
    id: u64,
    high: *const f32,
    low: *const f32,
    dry: *const f32,
    samples: usize,
    bass_samples: usize,
    end: u32,
    output: *mut f32,
    capacity: usize,
) -> i64 {
    if high.is_null()
        || low.is_null()
        || dry.is_null()
        || output.is_null()
        || end > 1
        || samples > 4096 * 8
        || bass_samples > 1024 * 8
        || capacity > 1024 * 1024
    {
        return -1;
    }
    catch_unwind(AssertUnwindSafe(|| {
        let Some(engine) = streams().lock().ok().and_then(|m| m.get(&id).cloned()) else {
            return -1;
        };
        let Ok(mut state) = engine.lock() else {
            return -1;
        };
        let c = state.channels;
        if state.finished
            || samples % c != 0
            || bass_samples != (samples / c).div_ceil(4) * c
            || (end == 0 && (samples == 0 || (samples / c) % 4 != 0))
        {
            return -1;
        }
        // Refuse a short buffer before changing filter state, even at EOF.
        // Pending overlap cannot produce more than the rounded input span.
        let total = (state.high.received + samples / c) as f64 / state.rate;
        let max_frames = (total.round_ties_even() as usize).saturating_sub(state.emitted);
        if max_frames > capacity / c {
            return -2;
        }
        // SAFETY: array lengths are checked above; all references expire
        // inside this call and no code mutates the supplied input buffers.
        let result = unsafe {
            state.process(
                std::slice::from_raw_parts(high, samples),
                std::slice::from_raw_parts(low, bass_samples),
                std::slice::from_raw_parts(dry, samples),
                end == 1,
            )
        };
        assert!(result.len() <= capacity);
        // SAFETY: output is non-null and capacity was checked before copy.
        unsafe { std::ptr::copy_nonoverlapping(result.as_ptr(), output, result.len()) };
        result.len() as i64
    }))
    .unwrap_or(-3)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fft_inverse_and_order() {
        let p = Plan::new();
        let mut wave: Vec<_> = (0..N)
            .map(|t| Z::unit(TAU * t as f64 * 11. / N as f64))
            .collect();
        let before = wave.clone();
        p.fft(&mut wave, false);
        assert!((wave[11].re - N as f64).abs() < 1e-9);
        p.fft(&mut wave, true);
        for (a, b) in wave.iter().zip(before) {
            assert!(a.scale(1. / N as f64).minus(b).power() < 1e-19);
        }
    }
    #[test]
    fn stale_and_inconsistent_calls_fail_closed() {
        assert_eq!(tb_tempo_new(f64::NAN, 2), 0);
        assert_eq!(tb_tempo_new(1., 3), 0);
        let id = tb_tempo_new(2., 2);
        assert_ne!(id, 0);
        let q = [0_f32; 48];
        let mut z = [0_f32; 100];
        let mut feed = |n, capacity| unsafe {
            tb_tempo_feed(
                id,
                q.as_ptr(),
                q.as_ptr(),
                q.as_ptr(),
                n,
                12,
                1,
                z.as_mut_ptr(),
                capacity,
            )
        };
        assert_eq!(feed(47, 100), -1);
        assert_eq!(feed(48, 23), -2);
        assert_eq!(feed(48, 100), 24);
        assert_eq!(feed(48, 100), -1);
        tb_tempo_free(id);
        tb_tempo_free(id);
        assert_eq!(feed(48, 100), -1);
    }
    #[test]
    fn odd_tail_counts_and_stereo() {
        for &rate in &[0.1, 0.25, 0.5, 1.25, 1.9, 2., 3., 4., 8.] {
            let mut e = Engine::new(rate, 4);
            let mut input = vec![0_f32; 4337 * 4];
            for (i, frame) in input.chunks_exact_mut(4).enumerate() {
                let v = (i as f32 * 0.7).sin() * 0.2;
                frame.copy_from_slice(&[v, v, -v, -v]);
            }
            let a = e.process(&input[..8000], &[0.; 2000], &input[..8000], false);
            let b = e.process(&input[8000..], &[0.; 584 * 4 + 4], &input[8000..], true);
            assert_eq!(
                a.len() + b.len(),
                (4337. / rate).round_ties_even() as usize * 4
            );
            for frame in a.chunks_exact(4).chain(b.chunks_exact(4)) {
                assert_eq!(frame[0], frame[1]);
                assert_eq!(frame[0], -frame[2]);
                assert!(frame[2].abs() <= 0.981);
            }
        }
    }
}
