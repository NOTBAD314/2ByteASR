//! Min/max mipmaps in source time. A range crossing a level boundary
//! descends at the edges so a neighbouring clip's peak cannot leak in.
type Pair = [f32; 2];

fn merge(a: Pair, b: Pair) -> Pair {
    [a[0].min(b[0]), a[1].max(b[1])]
}

pub struct Wave {
    pub origin_ms: f64,
    pub step_ms: f64,
    levels: Vec<Vec<Pair>>,
}

impl Wave {
    pub fn new(origin_ms: f64, step_ms: f64, base: Vec<Pair>) -> Result<Self, &'static str> {
        if base.is_empty()
            || !step_ms.is_finite()
            || step_ms <= 0.
            || !origin_ms.is_finite()
            || base
                .iter()
                .any(|[lo, hi]| !lo.is_finite() || !hi.is_finite() || lo > hi)
        {
            return Err("expected ordered, finite waveform pairs and a positive sample duration");
        }
        let mut levels = vec![base];
        while levels.last().unwrap().len() > 1 {
            let next = levels
                .last()
                .unwrap()
                .chunks(2)
                .map(|p| {
                    if p.len() == 2 {
                        merge(p[0], p[1])
                    } else {
                        p[0]
                    }
                })
                .collect();
            levels.push(next);
        }
        Ok(Self {
            origin_ms,
            step_ms,
            levels,
        })
    }

    /// A progressive decode only appends. A late publication cannot rewind
    /// the prefix or pad over a missed chunk. Recompute the last odd parent
    /// at each mip level before adding its new siblings.
    pub fn append(&mut self, offset: usize, samples: &[Pair]) -> Result<(), &'static str> {
        if offset != self.levels[0].len()
            || samples
                .iter()
                .any(|[lo, hi]| !lo.is_finite() || !hi.is_finite() || lo > hi)
        {
            return Err("invalid waveform append");
        }
        if samples.is_empty() {
            return Ok(());
        }
        self.levels[0].extend_from_slice(samples);
        let mut first = offset;
        let mut level = 1;
        while self.levels[level - 1].len() > 1 {
            if level == self.levels.len() {
                self.levels.push(Vec::new());
            }
            first /= 2;
            let (fine, coarse) = self.levels.split_at_mut(level);
            coarse[0].truncate(first);
            let updates = fine[level - 1][2 * first..]
                .chunks(2)
                .map(|p| merge(p[0], p.get(1).copied().unwrap_or(p[0])));
            coarse[0].extend(updates);
            level += 1;
        }
        Ok(())
    }

    pub fn patch(&mut self, offset: usize, samples: &[Pair]) -> Result<(), &'static str> {
        let end = offset
            .checked_add(samples.len())
            .ok_or("waveform offset overflow")?;
        if end > self.levels[0].len()
            || samples
                .iter()
                .any(|[a, b]| !a.is_finite() || !b.is_finite() || a > b)
        {
            return Err("invalid waveform patch");
        }
        if samples.is_empty() {
            return Ok(());
        }
        self.levels[0][offset..end].copy_from_slice(samples);
        let (mut lo, mut hi) = (offset, end);
        for level in 1..self.levels.len() {
            lo /= 2;
            hi = hi.div_ceil(2);
            let (finer, coarser) = self.levels.split_at_mut(level);
            let prev = &finer[level - 1];
            for i in lo..hi {
                let v = prev[2 * i];
                coarser[0][i] = merge(v, prev.get(2 * i + 1).copied().unwrap_or(v));
            }
        }
        Ok(())
    }

    pub fn level_for(&self, ms_per_pixel: f64) -> usize {
        let buckets = ((ms_per_pixel / self.step_ms) as usize).max(1);
        (buckets.ilog2() as usize).min(self.levels.len() - 1)
    }

    pub fn sample(&self, start_ms: f64, end_ms: f64, max_level: usize) -> Pair {
        let mut a = ((start_ms - self.origin_ms) / self.step_ms).floor() as usize;
        let mut b =
            (((end_ms - self.origin_ms) / self.step_ms).ceil() as usize).min(self.levels[0].len());
        let mut pair = [0., 0.];
        if end_ms <= start_ms {
            return pair;
        }
        for (i, level) in self.levels.iter().enumerate() {
            if a >= b {
                break;
            }
            if i == max_level || i + 1 == self.levels.len() {
                for p in &level[a..b] {
                    pair = merge(pair, *p);
                }
                break;
            }
            if a % 2 == 1 {
                pair = merge(pair, level[a]);
                a += 1;
            }
            if b % 2 == 1 {
                b -= 1;
                pair = merge(pair, level[b]);
            }
            a /= 2;
            b /= 2;
        }
        pair
    }
}

/// Same 48 dB display range as Studio. The floor is silent even at positive gain.
pub fn amplitude(x: f32, gain: f32) -> f32 {
    if x == 0. {
        return 0.;
    }
    let h = ((x.abs().log10() * 20. + 48.) / 48.).clamp(0., 1.);
    (h + gain / 48. * if gain > 0. { (h / 0.15).min(1.) } else { 1. }).clamp(0., 1.)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn append_with_odd_prefix_matches_full_rebuild_at_every_level() {
        let all: Vec<_> = (1..=1027)
            .map(|i| [-((i % 13) as f32) / 13., (i % 23) as f32 / 23.])
            .collect();
        let mut partial = Wave::new(300., 16., all[..1].to_vec()).unwrap();
        let mut at = 1;
        for end in [2, 3, 17, 63, 64, 65, 420, 1027] {
            assert!(partial.append(at + 1, &all[at..end]).is_err());
            partial.append(at, &all[at..end]).unwrap();
            let full = Wave::new(300., 16., all[..end].to_vec()).unwrap();
            assert_eq!(partial.levels, full.levels);
            at = end;
        }
    }
    #[test]
    fn non_power_of_two_exact_boundaries_offset_and_dirty_peak() {
        let mut peaks = vec![[0., 0.]; 1501];
        peaks[21] = [-1., 0.9];
        peaks[1500] = [-0.4, 1.];
        let mut w = Wave::new(300., 2., peaks).unwrap();
        assert_eq!(w.level_for(1.), 0);
        assert_eq!(w.level_for(250.), 6);
        assert_eq!(w.sample(-12., 300., 8), [0., 0.]);
        assert_eq!(w.sample(302., 342., 8), [0., 0.]);
        assert_eq!(w.sample(342., 360., 8), [-1., 0.9]);
        assert_eq!(w.sample(300., 3600., 10), [-1., 1.]);
        assert_eq!(w.sample(3302., 4400., 10), [0., 0.]);
        w.patch(21, &[[-0.1, 0.6]]).unwrap();
        assert_eq!(w.sample(300., 3600., 10), [-0.4, 1.]);
        assert!(w.patch(1501, &[[0., 1.]]).is_err());
        assert!(w.patch(1500, &[[0., f32::NAN]]).is_err());
        assert_eq!(w.sample(300., 3600., 10), [-0.4, 1.]);
        assert_eq!(amplitude(0., 24.), 0.);
        assert!((amplitude(0.1, 6.) - (34. / 48.)).abs() < 1e-5);
    }
}
