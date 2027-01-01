//! Immutable layer geometry and source-timed privacy covers. W8 may replace
//! this small drawing contract with a render graph on the same queue.
use serde::Deserialize;

pub const CAPACITY: usize = 16;
pub const WORDS: usize = 12 + CAPACITY * 8;

#[derive(Clone, Debug, Deserialize)]
#[serde(default)]
pub struct Style {
    pub inverse: [f32; 6],
    pub opacity: f32,
    pub crop: [f32; 4],
    pub covers: Vec<Cover>,
    pub protected: bool,
}

impl Default for Style {
    fn default() -> Self {
        Self {
            inverse: [1., 0., 0., 1., 0., 0.],
            opacity: 1.,
            crop: [0., 0., 1., 1.],
            covers: vec![],
            protected: false,
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct Cover {
    start_ms: i64,
    end_ms: i64,
    color: [f32; 3],
    keys: Vec<(i64, [f32; 4])>,
}

impl Cover {
    fn bounds(&self, ms: f64) -> Option<[f32; 4]> {
        if ms < self.start_ms as f64 || ms >= self.end_ms as f64 {
            return None;
        }
        let i = self.keys.partition_point(|&(t, _)| t as f64 <= ms);
        let (t0, p) = self.keys[i.saturating_sub(1)];
        if i == 0 || i == self.keys.len() {
            return Some(p);
        }
        let (t1, q) = self.keys[i];
        let u = ((ms - t0 as f64) / (t1 - t0) as f64) as f32;
        Some(std::array::from_fn(|k| p[k] + (q[k] - p[k]) * u))
    }
}

impl Style {
    pub fn valid(&self) -> bool {
        self.inverse
            .iter()
            .chain(self.crop.iter())
            .all(|v| v.is_finite())
            && (0.0..=1.).contains(&self.opacity)
            && self.covers.iter().all(|c| {
                c.start_ms >= 0
                    && c.end_ms > c.start_ms
                    && !c.keys.is_empty()
                    && c.keys.windows(2).all(|pair| pair[0].0 < pair[1].0)
                    && c.keys
                        .iter()
                        .all(|(t, r)| *t >= 0 && r.iter().all(|v| v.is_finite()))
            })
    }
    pub fn words(&self, pts_us: i64) -> [f32; WORDS] {
        let [a, b, c, d, x, y] = self.inverse;
        let mut values = [0.; WORDS];
        values[..12].copy_from_slice(&[
            a,
            c,
            x,
            self.opacity,
            b,
            d,
            y,
            0.,
            self.crop[0],
            self.crop[1],
            self.crop[2],
            self.crop[3],
        ]);
        let mut count = 0;
        for item in &self.covers {
            let Some(bounds) = item.bounds(pts_us as f64 / 1000.) else {
                continue;
            };
            if count == CAPACITY {
                count += 1;
                break;
            }
            let at = 12 + count * 8;
            values[at..at + 4].copy_from_slice(&bounds);
            values[at + 4..at + 7].copy_from_slice(&item.color);
            count += 1;
        }
        // The preview cannot reveal unmasked pixels if a more complex
        // object matte is pending or the drawing budget was exceeded.
        values[7] = if self.protected || count > CAPACITY {
            -1.
        } else {
            count as f32
        };
        values
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn moving_box_uses_source_time_and_exclusive_end() {
        let s = Style {
            covers: vec![Cover {
                start_ms: 500,
                end_ms: 1500,
                color: [0., 1., 0.],
                keys: vec![(500, [0., 0., 0.2, 0.2]), (1500, [0.5, 0.5, 0.7, 0.7])],
            }],
            ..Style::default()
        };
        assert!(s.valid());
        assert_eq!(s.words(499_999)[7], 0.);
        assert_eq!(s.words(500_000)[7], 1.);
        assert_eq!(s.words(1_000_000)[12], 0.25);
        assert_eq!(s.words(1_500_000)[7], 0.);
    }
}
