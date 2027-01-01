//! Stateless mapping between project frames, exact source PTS and audio samples.
//! Keep the rounding rules in sync with exports/cut_frames.py. Never advance a
//! source position by repeatedly adding a rounded frame duration.
use serde::Deserialize;
use std::collections::HashMap;

const fn one() -> f64 {
    1.
}
const fn project_fps() -> [u32; 2] {
    [30, 1]
}

#[derive(Clone, Debug, Deserialize)]
#[serde(default)]
pub struct Plan {
    pub duration_ms: i64,
    pub fps: [u32; 2],
    pub video: Vec<VideoClip>,
    /// Ephemeral projection frozen with this exact EDL; ignored by standalone playback.
    pub runtime_scene: Option<String>,
    pub audio: Vec<AudioClip>,
    #[serde(skip)]
    pub frame_count: i64,
}

impl Default for Plan {
    fn default() -> Self {
        Self {
            duration_ms: 0,
            fps: project_fps(),
            video: vec![],
            runtime_scene: None,
            audio: vec![],
            frame_count: 0,
        }
    }
}

/// Piecewise linear playback rates at local timeline offsets in milliseconds.
/// Integrating the segments keeps audio and picture on the same source clock.
#[derive(Clone, Debug, Default, Deserialize)]
#[serde(transparent)]
pub struct SpeedCurve(pub Vec<(f64, f64)>);

impl SpeedCurve {
    fn validate(&self) -> bool {
        self.0
            .iter()
            .all(|&(t, r)| t >= 0. && t.is_finite() && (0.01..=16.).contains(&r))
            && self.0.windows(2).all(|w| w[0].0 < w[1].0)
    }

    pub fn offset(&self, dt: f64, rate: f64) -> f64 {
        let Some(&(start, r)) = self.0.first() else {
            return dt * rate;
        };
        if dt <= start {
            return dt * r;
        }
        let mut sum = start * r;
        for pair in self.0.windows(2) {
            let (t0, r0) = pair[0];
            let (t1, r1) = pair[1];
            let len = dt.min(t1) - t0;
            sum += len * (r0 + (r1 - r0) * 0.5 * len / (t1 - t0));
            if dt <= t1 {
                return sum;
            }
        }
        let &(t, r) = self.0.last().unwrap();
        sum + (dt - t) * r
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Interpolation {
    Linear,
    Smooth,
    Hold,
}

#[derive(Clone, Debug, Default, Deserialize)]
#[serde(default)]
pub struct Envelope {
    pub role: String,
    pub curve: String,
    pub start_ms: f64,
    pub end_ms: f64,
    pub points: Vec<(i64, f64, Interpolation)>,
}

impl Envelope {
    fn db(&self, at: f64) -> f64 {
        let i = self.points.partition_point(|p| p.0 as f64 <= at);
        if i == 0 {
            return self.points.first().map_or(0., |p| p.1);
        }
        let left = &self.points[i - 1];
        if i == self.points.len() || matches!(left.2, Interpolation::Hold) {
            return left.1;
        }
        let right = &self.points[i];
        let mut u = (at - left.0 as f64) / (right.0 - left.0) as f64;
        if matches!(left.2, Interpolation::Smooth) {
            u = u * u * (3. - 2. * u);
        }
        left.1 + (right.1 - left.1) * u
    }

    fn amplitude(&self, at: f64) -> f64 {
        let u = ((at - self.start_ms) / (self.end_ms - self.start_ms)).clamp(0., 1.);
        let a = if self.role == "in" { u } else { 1. - u };
        if self.curve == "equal_power" {
            (a * std::f64::consts::FRAC_PI_2).sin()
        } else {
            a
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(default)]
pub struct AudioClip {
    pub track_id: String,
    #[serde(alias = "source_path")]
    pub path: String,
    pub stream_index: u32,
    pub stream_start_ms: f64,
    pub timeline_in_ms: i64,
    pub timeline_out_ms: i64,
    pub source_in_ms: i64,
    pub source_out_ms: i64,
    #[serde(default = "one")]
    pub playback_rate: f64,
    pub speed_curve: SpeedCurve,
    pub gain_db: f64,
    pub project_gain_db: f64,
    pub muted: bool,
    pub solo: bool,
    pub fade_in_ms: f64,
    pub fade_out_ms: f64,
    pub audio_envelopes: Vec<Envelope>,
}

impl Default for AudioClip {
    fn default() -> Self {
        Self {
            track_id: "A1".into(),
            path: String::new(),
            stream_index: 0,
            stream_start_ms: 0.,
            timeline_in_ms: 0,
            timeline_out_ms: 0,
            source_in_ms: 0,
            source_out_ms: 0,
            playback_rate: 1.,
            speed_curve: SpeedCurve::default(),
            gain_db: 0.,
            project_gain_db: 0.,
            muted: false,
            solo: false,
            fade_in_ms: 0.,
            fade_out_ms: 0.,
            audio_envelopes: vec![],
        }
    }
}

impl AudioClip {
    pub fn source_ms(&self, at_ms: f64) -> f64 {
        self.source_in_ms as f64
            + self
                .speed_curve
                .offset(at_ms - self.timeline_in_ms as f64, self.playback_rate)
    }

    pub fn gain(&self, at_ms: f64) -> f32 {
        let local = at_ms - self.timeline_in_ms as f64;
        let remaining = self.timeline_out_ms as f64 - at_ms;
        if local < 0. || remaining <= 0. {
            return 0.;
        }
        let mut amp = 1.;
        let mut db = self.gain_db + self.project_gain_db;
        if self.fade_in_ms > 0. {
            amp *= (local / self.fade_in_ms).min(1.);
        }
        if self.fade_out_ms > 0. {
            amp *= (remaining / self.fade_out_ms).min(1.);
        }
        for e in &self.audio_envelopes {
            match e.role.as_str() {
                "track_gain" | "clip_gain" => db += e.db(at_ms),
                "in" | "out" => amp *= e.amplitude(at_ms),
                _ => {}
            }
        }
        if db != 0. {
            amp *= 10_f64.powf(db.clamp(-200., 100.) / 20.);
        }
        amp as f32
    }
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct VideoClip {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub track_id: String,
    #[serde(default)]
    pub asset_id: String,
    #[serde(default)]
    pub z_index: i32,
    #[serde(default)]
    pub style: crate::paint::Style,
    pub path: String,
    pub timeline_in_ms: i64,
    pub timeline_out_ms: i64,
    #[serde(default)]
    pub source_in_ms: i64,
    #[serde(default)]
    pub source_out_ms: i64,
    #[serde(default = "one")]
    pub playback_rate: f64,
    #[serde(default)]
    pub speed_curve: SpeedCurve,
    /// (0, 0) means no reliable CFR grid. PTS lookup still works for VFR.
    #[serde(default)]
    pub source_fps: [u32; 2],
    #[serde(default)]
    pub take: Option<[i64; 2]>,
    #[serde(skip)]
    pub first: i64,
    #[serde(skip)]
    pub last: i64,
    #[serde(skip)]
    pub ahead_us: i64,
    #[serde(skip)]
    pub prefix_end: i64,
    #[serde(skip)]
    pub project_origin: f64,
    #[serde(skip)]
    pub source_origin: f64,
}

fn grid_ms(frame: i64, [num, den]: [u32; 2]) -> f64 {
    frame as f64 * 1000. * den as f64 / num as f64
}

fn on_grid(ms: i64, [num, den]: [u32; 2]) -> (f64, bool) {
    if num == 0 || den == 0 {
        return (ms as f64, false);
    }
    let n = ms as i128 * num as i128;
    let d = den as i128 * 1000;
    let nearest = (n + d / 2).div_euclid(d);
    if (n - nearest * d).abs() * 2 <= num as i128 {
        (nearest as f64 * d as f64 / num as f64, true)
    } else {
        (ms as f64, false)
    }
}

pub fn frame_index(ms: i64, [num, den]: [u32; 2]) -> i64 {
    let n = (2 * ms as i128 - 1) * num as i128;
    -(-n).div_euclid(2000 * den as i128) as i64
}

impl VideoClip {
    fn compile(&mut self, fps: [u32; 2], count: i64, cursor: Option<i64>) {
        self.first = frame_index(self.timeline_in_ms, fps).max(0);
        self.last = frame_index(self.timeline_out_ms, fps).min(count);
        if let Some(c) = cursor {
            let diff =
                self.timeline_in_ms as i128 * fps[0] as i128 - c as i128 * 1000 * fps[1] as i128;
            if self.first == c + 1 && diff > 0 && diff < 1000 * fps[1] as i128 {
                self.first = c;
            }
        }
        let [t, s] = self
            .take
            .unwrap_or([self.timeline_in_ms, self.source_in_ms]);
        self.project_origin = on_grid(t, fps).0.min(grid_ms(self.first, fps));
        let grid = self.source_fps;
        let (start, snapped) = if matches!(grid[1], 1 | 1001) {
            on_grid(s, grid)
        } else {
            (s as f64, false)
        };
        self.source_origin = start;
        let lower = self.path.to_ascii_lowercase();
        let coarse = [".mkv", ".webm", ".flv"].iter().any(|e| lower.ends_with(e));
        self.ahead_us = if snapped && !coarse { 40 } else { 540 };
    }

    pub fn last_allowed_us(&self, source_us: i64) -> i64 {
        let at = source_us.saturating_add(self.ahead_us);
        if self.source_out_ms > 0 {
            at.min(self.source_out_ms.saturating_mul(1000) - 1)
        } else {
            at
        }
    }

    pub fn source_us(&self, at_ms: f64) -> i64 {
        ((self.source_origin
            + self
                .speed_curve
                .offset(at_ms - self.project_origin, self.playback_rate))
            * 1000.)
            .max(0.)
            .round() as i64
    }
}

impl Plan {
    pub fn parse(text: &str) -> Result<Self, String> {
        let mut p: Self = serde_json::from_str(text).map_err(|e| format!("EDL: {e}"))?;
        if p.duration_ms < 0
            || p.duration_ms > 1_000_000_000_000
            || p.fps.contains(&0)
            || !(0.1..=1000.).contains(&(p.fps[0] as f64 / p.fps[1] as f64))
        {
            return Err("invalid project duration or fps".into());
        }
        p.frame_count = frame_index(p.duration_ms, p.fps).max(1);
        for a in &mut p.audio {
            validate(
                &a.path,
                a.timeline_in_ms,
                a.timeline_out_ms,
                a.source_in_ms,
                a.playback_rate,
                &a.speed_curve,
            )?;
            if a.source_out_ms == 0 {
                a.source_out_ms = a.source_ms(a.timeline_out_ms as f64).ceil() as i64;
            }
            if a.source_out_ms <= a.source_in_ms
                || a.stream_start_ms < 0.
                || a.fade_in_ms < 0.
                || a.fade_out_ms < 0.
            {
                return Err("invalid audio range".into());
            }
            for e in &a.audio_envelopes {
                match e.role.as_str() {
                    "clip_gain" | "track_gain"
                        if e.points.iter().all(|k| k.0 >= 0 && k.1.abs() <= 200.)
                            && e.points.windows(2).all(|w| w[0].0 < w[1].0) => {}
                    "in" | "out" if e.start_ms < e.end_ms => {}
                    "hold" => {}
                    _ => return Err("invalid gain envelope".into()),
                }
            }
        }
        // Track groups need not be contiguous in the input EDL.
        p.video.sort_by(|a, b| {
            (a.z_index, &a.track_id, a.timeline_in_ms).cmp(&(
                b.z_index,
                &b.track_id,
                b.timeline_in_ms,
            ))
        });
        let mut cursor = 0;
        let mut previous: HashMap<String, usize> = HashMap::new();
        for i in 0..p.video.len() {
            let (before, after) = p.video.split_at_mut(i);
            let v = &mut after[0];
            validate(
                &v.path,
                v.timeline_in_ms,
                v.timeline_out_ms,
                v.source_in_ms,
                v.playback_rate,
                &v.speed_curve,
            )?;
            if !v.style.valid() {
                return Err("invalid layer transform or cover".into());
            }
            if v.source_out_ms != 0 && v.source_out_ms <= v.source_in_ms {
                return Err("invalid video range".into());
            }
            if let Some(j) = previous.insert(v.track_id.clone(), i) {
                let prev = &before[j];
                if v.take.is_none()
                    && prev.asset_id == v.asset_id
                    && prev.path == v.path
                    && prev.timeline_out_ms == v.timeline_in_ms
                    && prev.source_in_ms - prev.timeline_in_ms == v.source_in_ms - v.timeline_in_ms
                    && v.playback_rate == 1.
                    && prev.playback_rate == 1.
                    && v.speed_curve.0.is_empty()
                    && prev.speed_curve.0.is_empty()
                {
                    v.take = Some(
                        prev.take
                            .unwrap_or([prev.timeline_in_ms, prev.source_in_ms]),
                    );
                }
            }
            let base = before.is_empty() || v.track_id == before[0].track_id;
            v.compile(p.fps, p.frame_count, base.then_some(cursor));
            if base {
                cursor = cursor.max(v.last);
            }
        }
        p.video.sort_by_key(|v| v.first);
        let mut end = 0;
        for v in &mut p.video {
            end = end.max(v.last);
            v.prefix_end = end;
        }
        Ok(p)
    }

    pub fn has_audio(&self) -> bool {
        let solo = self.audio.iter().any(|a| a.solo);
        self.audio.iter().any(|a| !a.muted && (!solo || a.solo))
    }

    pub fn frame_at(&self, at_ms: f64) -> i64 {
        // A stored label such as 33 ms is already frame 2 at 60 Hz.
        // Keep that frame through 33.1 ... 33.333 rather than stepping back.
        let at = at_ms.clamp(0., self.duration_ms as f64);
        let snapped = at.max(on_grid(at as i64, self.fps).0);
        ((snapped * self.fps[0] as f64 / (1000. * self.fps[1] as f64) + 1e-9).floor() as i64)
            .clamp(0, (self.frame_count - 1).max(0))
    }

    pub fn ms_at(&self, frame: i64) -> f64 {
        grid_ms(frame, self.fps)
    }

    pub fn layers(&self, frame: i64) -> Vec<&VideoClip> {
        let mut i = self.video.partition_point(|c| c.first <= frame);
        let mut layers = Vec::new();
        while i > 0 {
            i -= 1;
            let c = &self.video[i];
            if c.prefix_end <= frame {
                break;
            }
            if c.last > frame {
                layers.push(c);
            }
        }
        if self.runtime_scene.is_some() {
            // The backwards interval walk visits the incoming clip first.
            // A seam on one track paints the incoming picture last.
            layers.sort_by(|a, b| {
                (a.z_index, &a.track_id, a.timeline_in_ms).cmp(&(
                    b.z_index,
                    &b.track_id,
                    b.timeline_in_ms,
                ))
            });
        } else {
            layers.sort_by(|a, b| (a.z_index, &a.track_id).cmp(&(b.z_index, &b.track_id)));
        }
        layers
    }
}

fn validate(
    path: &str,
    start: i64,
    end: i64,
    source: i64,
    rate: f64,
    curve: &SpeedCurve,
) -> Result<(), String> {
    if path.is_empty()
        || path.contains('\0')
        || start < 0
        || end <= start
        || source < 0
        || !(0.01..=16.).contains(&rate)
        || !curve.validate()
    {
        Err("invalid media path, interval or rate".into())
    } else {
        Ok(())
    }
}

#[cfg(test)]
mod tests;
