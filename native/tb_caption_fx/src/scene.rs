//! Strict, file-free boundary. The renderer also validates IR from non-Python callers.
use serde::Deserialize;

pub type Colour = [u8; 4];
pub type Pair = [f32; 2];

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Scene {
    version: u32,
    pub width: u32,
    pub height: u32,
    fps_num: u32,
    fps_den: u32,
    #[serde(default)]
    phase: i64,
    pub duration_us: i64,
    pub(crate) cues: Vec<Cue>,
    #[serde(skip)]
    prefix_ends: Vec<i64>,
    #[serde(skip)]
    order: Vec<usize>,
}

#[derive(Deserialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub(crate) struct Paint {
    pub kind: String,
    pub colors: Vec<Colour>,
    pub stops: Vec<f32>,
    pub angle: f32,
    pub radius: f32,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub(crate) struct Layer {
    pub kind: String,
    pub radius: f32,
    pub blur: f32,
    pub offset: Pair,
    pub paint: Paint,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub(crate) struct Panel {
    pub kind: String,
    pub paint: Paint,
    pub padding: [f32; 4],
    pub radius: f32,
    pub border: Colour,
    pub border_width: f32,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub(crate) struct Run {
    pub start: usize,
    pub end: usize,
    pub family: String,
    pub size: f32,
    pub spacing: f32,
    pub bold: bool,
    pub italic: bool,
    pub strike: bool,
    pub focus: bool,
    pub color: Option<Colour>,
}

#[derive(Deserialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub(crate) struct Cycle {
    pub kind: String,
    pub period: i64,
    pub start: i64,
    pub end: i64,
    pub amount: f32,
    pub a: f32,
    pub b: f32,
}

#[derive(Deserialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub(crate) struct Unit {
    pub start: usize,
    pub end: usize,
    pub frames: Vec<(i64, [f32; 15])>,
    pub cycle: Option<Cycle>,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub(crate) struct Track {
    pub target: String,
    pub prop: String,
    pub begin: i64,
    pub end: i64,
    pub v0: f32,
    pub v1: f32,
    pub ease: String,
    pub repeat: u32,
    pub yoyo: bool,
    pub cycle: i64,
    pub initial: bool,
    pub stagger: i64,
    pub group: usize,
    pub order: String,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub(crate) struct Particles {
    pub mode: String,
    pub seed: u32,
    pub count: u32,
    pub wind: f32,
    pub color: Colour,
    pub accent: Colour,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub(crate) struct Pixels {
    pub mode: String,
    pub seed: u32,
    pub block: f32,
    pub intensity: f32,
    pub direction: i32,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub(crate) struct Cue {
    pub id: String,
    pub text: String,
    pub start_us: i64,
    pub end_us: i64,
    pub offset_us: i64,
    pub duration_us: i64,
    pub position: Pair,
    pub anchor: Pair,
    pub transform: [f32; 3],
    pub line_height: f32,
    pub max_width: f32,
    pub runs: Vec<Run>,
    pub paint: Paint,
    pub layers: Vec<Layer>,
    pub panel: Option<Panel>,
    pub decorations: Vec<String>,
    pub particles: Option<Particles>,
    pub pixels: Option<Pixels>,
    pub units: Vec<Unit>,
    pub tracks: Vec<Track>,
    pub kit: String,
    pub accent: Colour,
    pub secondary: Colour,
    pub ink: Colour,
}

fn valid(v: &[f32]) -> bool {
    v.iter().all(|x| x.abs() <= 1_000_000.)
}

const DAY: i64 = 86_400_000_000;

impl Paint {
    fn valid(&self) -> bool {
        let count = self.colors.len();
        (1..=8).contains(&count)
            && self.stops.len() == count
            && self.stops.windows(2).all(|s| s[0] <= s[1])
            && self.stops.iter().all(|s| (0.0..=1.0).contains(s))
            && (0.05..=4.).contains(&self.radius)
            && self.angle.is_finite()
            && match self.kind.as_str() {
                "solid" => count == 1,
                "linear" | "radial" => count >= 2,
                _ => false,
            }
    }
}

impl Cue {
    fn check(&self, duration: i64) -> Result<(), String> {
        let len = self.text.chars().count();
        if !(0..duration).contains(&self.start_us)
            || self.end_us <= self.start_us
            || self.end_us > duration
            || !(1..=DAY).contains(&self.duration_us)
            || !(0..self.duration_us).contains(&self.offset_us)
            || self.end_us - self.start_us > self.duration_us - self.offset_us
            || len > 4096
            || self.layers.len() > 12
            || self.decorations.len() > 24
            || self.units.len() > len
            || self.runs.len() > len
            || self.tracks.len() > 4096
            || !valid(&self.position)
            || !valid(&self.anchor)
            || !valid(&self.transform)
            || !(0.0..=65536.).contains(&self.max_width)
            || !(0.0..=8192.).contains(&self.line_height)
            || !self.paint.valid()
        {
            return Err("invalid cue timing, geometry, paint or size".into());
        }
        let mut last = 0;
        for r in &self.runs {
            if r.start != last
                || r.end <= last
                || r.end > len
                || !(1.0..=768.).contains(&r.size)
                || r.spacing.abs() > 1024.
                || r.family.len() > 1024
            {
                return Err("runs must partition the text at Unicode offsets".into());
            }
            last = r.end;
        }
        if last != len {
            return Err("incomplete styled text".into());
        }
        last = 0;
        for u in &self.units {
            if u.start < last
                || u.start >= u.end
                || u.end > len
                || u.frames.is_empty()
                || u.frames.len() > 4096
                || u.frames.windows(2).any(|w| w[0].0 >= w[1].0)
                || u.frames
                    .iter()
                    .any(|(t, v)| !(-DAY..=DAY).contains(t) || !valid(v))
            {
                return Err("invalid unit keyframes".into());
            }
            last = u.end;
            if let Some(c) = &u.cycle
                && (!(1..=DAY).contains(&c.period)
                    || !(-DAY..=DAY).contains(&c.start)
                    || !(-DAY..=DAY).contains(&c.end)
                    || !valid(&[c.amount, c.a, c.b])
                    || !matches!(
                        c.kind.as_str(),
                        "loop_breathe"
                            | "loop_float"
                            | "loop_sway"
                            | "loop_swing"
                            | "loop_wave"
                            | "loop_heartbeat"
                            | "loop_bounce"
                            | "loop_shake"
                            | "loop_shine"
                            | "loop_halo"
                            | "loop_flicker"
                    ))
            {
                return Err("unknown or invalid motion loop".into());
            }
        }
        for t in &self.tracks {
            if t.group == 0
                || t.group > 8
                || t.repeat > 1_000_000
                || !(0..=DAY).contains(&t.begin)
                || !(t.begin..=DAY + 1).contains(&t.end)
                || !(0..=DAY).contains(&t.cycle)
                || !(0..=240000).contains(&t.stagger)
                || !valid(&[t.v0, t.v1])
                || !matches!(t.order.as_str(), "forward" | "reverse" | "center")
                || !matches!(
                    t.prop.as_str(),
                    "x" | "y"
                        | "scale"
                        | "sx"
                        | "sy"
                        | "opacity"
                        | "rotation"
                        | "blur"
                        | "pixel"
                        | "shine"
                        | "reveal"
                        | "ink"
                        | "halo"
                        | "clip_y"
                        | "skew"
                )
                || !(matches!(
                    t.target.as_str(),
                    "group" | "panel" | "text" | "words" | "focus"
                ) || self.decorations.contains(&t.target))
                || crate::motion::ease(&t.ease, 0.5).is_none()
            {
                return Err(format!(
                    "unsupported motion {}.{} {}",
                    t.target, t.prop, t.ease
                ));
            }
        }
        for layer in &self.layers {
            if !matches!(layer.kind.as_str(), "stroke" | "shadow" | "glow")
                || !layer.paint.valid()
                || !(0.0..=128.).contains(&layer.radius)
                || !(0.0..=192.).contains(&layer.blur)
                || !valid(&layer.offset)
            {
                return Err("invalid layer".into());
            }
        }
        if let Some(p) = &self.panel
            && (!matches!(
                p.kind.as_str(),
                "round" | "cut" | "neon" | "paper" | "pixel" | "hud"
            ) || !p.paint.valid()
                || !valid(&p.padding)
                || !valid(&[p.radius, p.border_width]))
        {
            return Err("unsupported panel".into());
        }
        if let Some(p) = &self.particles
            && (p.count > 240
                || !(-1.0..=1.).contains(&p.wind)
                || !matches!(
                    p.mode.as_str(),
                    "snow"
                        | "embers"
                        | "pop"
                        | "pixel"
                        | "voxel"
                        | "ink"
                        | "tide"
                        | "signal"
                        | "dust"
                ))
        {
            return Err("unsupported particles".into());
        }
        if let Some(p) = &self.pixels
            && (!matches!(p.mode.as_str(), "mineral" | "sigil" | "alchemy")
                || !matches!(p.direction, -1 | 1)
                || !(0.01..=1024.).contains(&p.block)
                || !(0.0..=2.).contains(&p.intensity))
        {
            return Err("unsupported pixel effect".into());
        }
        if !matches!(
            self.kit.as_str(),
            "" | "text" | "pixel" | "hud" | "sticker" | "neon" | "variety"
        ) || self.decorations.iter().any(|d| {
            !matches!(
                d.as_str(),
                "tiles"
                    | "scan"
                    | "tape"
                    | "tape_l"
                    | "tape_r"
                    | "underline"
                    | "left"
                    | "right"
                    | "tick_l"
                    | "tick_r"
                    | "edge"
                    | "chip"
                    | "cursor"
                    | "ticks"
                    | "corners"
            )
        }) {
            return Err("unsupported decoration".into());
        }
        Ok(())
    }
}

impl Scene {
    pub fn from_json(input: &str) -> Result<Self, String> {
        if input.len() > 128 << 20 {
            return Err("caption scene over 128 MiB".into());
        }
        let mut scene: Self = serde_json::from_str(input).map_err(|e| e.to_string())?;
        if scene.version != 1
            || !(1..=8192).contains(&scene.width)
            || !(1..=8192).contains(&scene.height)
            || scene.width * scene.height > 33_554_432
            || scene.cues.len() > 100_000
            || scene.fps_num == 0
            || !(1..=1_000_000).contains(&scene.fps_den)
            || scene.fps_num > 240 * scene.fps_den
            || !(-(i64::from(scene.fps_num) / 2)..=(i64::from(scene.fps_num) - 1) / 2)
                .contains(&scene.phase)
            || !(1..=DAY).contains(&scene.duration_us)
        {
            return Err("unsupported CaptionFxSceneIR version, size or clock".into());
        }
        // Preserve stacking order even for overlapping cues not sorted by time.
        scene.order = (0..scene.cues.len()).collect();
        scene.order.sort_by_key(|&i| scene.cues[i].start_us);
        let mut last = 0;
        for &i in &scene.order {
            let c = &scene.cues[i];
            c.check(scene.duration_us)
                .map_err(|e| format!("{}: {e}", c.id))?;
            last = last.max(c.end_us);
            scene.prefix_ends.push(last);
        }
        Ok(scene)
    }

    /// Clock of the scene, without conversion through a floating-point rate.
    pub fn fps(&self) -> [u32; 2] {
        [self.fps_num, self.fps_den]
    }

    /// Active cue ID, animation time and trim offset in microseconds.
    /// Use the same half-open intervals and local phase as the draw pass.
    pub fn active_times(&self, us: i64) -> impl Iterator<Item = (&str, i64, i64)> {
        self.active(us)
            .filter(|(_, c)| !c.text.trim().is_empty())
            .map(move |(_, c)| (c.id.as_str(), us - c.start_us + c.offset_us, c.offset_us))
    }

    pub fn frame_time_us(&self, index: u64) -> Result<i64, String> {
        let num = i128::from(self.fps_num);
        let t = (i128::from(index) * 1_000_000 * i128::from(self.fps_den)
            + i128::from(self.phase)
            + num / 2)
            / num;
        i64::try_from(t).map_err(|_| "frame time overflow".into())
    }

    pub(crate) fn active(&self, us: i64) -> impl Iterator<Item = (usize, &Cue)> {
        let first = self.prefix_ends.partition_point(|&end| end <= us);
        let last = self.order.partition_point(|&i| self.cues[i].start_us <= us);
        self.order[first..last]
            .iter()
            .map(|&i| (i, &self.cues[i]))
            .filter(move |(_, c)| us < c.end_us)
    }
}
