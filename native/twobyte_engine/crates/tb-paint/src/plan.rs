//! What a stroke paints, worked out before any pixel: a list of dabs, or which tiles an ink line
//! can reach, with the time and the place along the line of each part.

use std::collections::HashMap;
use std::sync::Arc;

use hokusai::brushmodes::PreparedDab;
use hokusai::rng::BrushRng;
use hokusai::{Brush, BrushState, Dab, Smudge, TiledSurface};
use kurbo::Point;

use crate::blend::SIDE;
use crate::ink::{Raw, Streamline};
use crate::stroke::{InkStyle, Sample, Stroke, Style, Tool};
use crate::{MAX_DABS, MAX_DAB_TILES};

pub(crate) type TileAt = (i32, i32);

/// A box of whole pixels, `x1` and `y1` outside it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Rect {
    pub x0: i32,
    pub y0: i32,
    pub x1: i32,
    pub y1: i32,
}

impl Rect {
    pub(crate) const EMPTY: Self = Self { x0: i32::MAX, y0: i32::MAX, x1: i32::MIN, y1: i32::MIN };

    pub(crate) fn is_empty(&self) -> bool {
        self.x0 >= self.x1 || self.y0 >= self.y1
    }

    pub(crate) fn union(self, other: Self) -> Self {
        Self {
            x0: self.x0.min(other.x0),
            y0: self.y0.min(other.y0),
            x1: self.x1.max(other.x1),
            y1: self.y1.max(other.y1),
        }
    }

    pub(crate) fn intersection(self, other: Self) -> Self {
        Self {
            x0: self.x0.max(other.x0),
            y0: self.y0.max(other.y0),
            x1: self.x1.min(other.x1),
            y1: self.y1.min(other.y1),
        }
    }

    /// The tiles the box touches, `x1` and `y1` outside.
    pub(crate) fn tiles(self) -> Self {
        if self.is_empty() {
            return Self::EMPTY;
        }
        Self {
            x0: self.x0.div_euclid(SIDE),
            y0: self.y0.div_euclid(SIDE),
            x1: (self.x1 - 1).div_euclid(SIDE) + 1,
            y1: (self.y1 - 1).div_euclid(SIDE) + 1,
        }
    }

    pub(crate) fn cells(self) -> impl Iterator<Item = TileAt> {
        (self.y0..self.y1.max(self.y0)).flat_map(move |y| (self.x0..self.x1.max(self.x0)).map(move |x| (x, y)))
    }

    /// Where a layer can have pixels: layers start at 0.
    pub(crate) const LAYERS: Self = Self { x0: 0, y0: 0, x1: crate::MAX_SIDE as i32, y1: crate::MAX_SIDE as i32 };

    pub(crate) fn on_layers(self) -> Self {
        self.intersection(Self::LAYERS)
    }

    /// The whole pixels a box of fractions touches.
    pub(crate) fn around([x0, y0, x1, y1]: [f64; 4]) -> Self {
        Self { x0: x0.floor() as i32, y0: y0.floor() as i32, x1: x1.ceil() as i32 + 1, y1: y1.ceil() as i32 + 1 }
    }
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct PlannedDab {
    pub dab: Dab,
    /// Milliseconds since the stroke began.
    pub time: f64,
    /// Pixels along the samples.
    pub along: f64,
}

/// A stroke's dabs in order, and for each tile which of them can touch it.
#[derive(Debug, Default)]
pub(crate) struct Dabs {
    pub list: Vec<PlannedDab>,
    pub tiles: HashMap<TileAt, Vec<u32>>,
    /// For a brush that smudges, what each dab needs from the layer; it has the dabs that paint
    /// nothing in its list too, since those still take colour up. Empty for every other brush.
    pub smudges: Vec<Smudge>,
    /// For each tile such a stroke looks at or paints, the first and the last dab that does.
    pub reads: HashMap<TileAt, (u32, u32)>,
    /// Whether any dab can paint.
    paints: bool,
    touches: usize,
}

/// The tiles a dab can paint.
pub(crate) fn tiles_under(prepared: &PreparedDab, dab: &Dab) -> impl Iterator<Item = TileAt> + use<> {
    let (x0, y0, x1, y1) = prepared.bounds();
    let (x, y) = (dab.x, dab.y);
    let reach = f64::from(dab.radius) + 1.5;
    let cells = Rect { x0, y0, x1: x1 + 1, y1: y1 + 1 }.on_layers().tiles().cells();
    // The box has corners the round dab does not reach.
    cells.filter(move |(tx, ty)| {
        let off = |tile: i32, center: f32| {
            let low = f64::from(tile * SIDE);
            (low - f64::from(center)).max(f64::from(center) - low - f64::from(SIDE)).max(0.0)
        };
        let (dx, dy) = (off(*tx, x), off(*ty, y));
        dx * dx + dy * dy <= reach * reach
    })
}

impl Dabs {
    /// Adds a dab; returns the pixels it can paint, `None` when it was not taken: it paints nothing
    /// or the stroke has more than it may.
    fn push(&mut self, planned: PlannedDab, smudge: Option<&Smudge>) -> Option<Rect> {
        let prepared = PreparedDab::new(&planned.dab);
        if self.touches >= MAX_DAB_TILES || (prepared.is_none() && smudge.is_none()) {
            return None;
        }
        let index = self.list.len() as u32;
        let mut bounds = Rect::EMPTY;
        if let Some(prepared) = prepared {
            let (x0, y0, x1, y1) = prepared.bounds();
            bounds = Rect { x0, y0, x1: x1 + 1, y1: y1 + 1 };
            for at in tiles_under(&prepared, &planned.dab) {
                self.tiles.entry(at).or_default().push(index);
                self.touches += 1;
                if smudge.is_some() {
                    self.reads.entry(at).or_insert((index, index)).1 = index;
                }
            }
            self.paints = true;
        }
        if let Some(smudge) = smudge {
            if let Some((x0, y0, x1, y1)) = smudge.bounds() {
                for at in (Rect { x0, y0, x1: x1 + 1, y1: y1 + 1 }).on_layers().tiles().cells() {
                    self.reads.entry(at).or_insert((index, index)).1 = index;
                    self.touches += 1;
                }
            }
            self.smudges.push(*smudge);
        }
        self.list.push(planned);
        Some(bounds)
    }

    pub fn smudges(&self) -> bool {
        !self.smudges.is_empty()
    }

    /// About how much memory the plan takes.
    fn bytes(&self) -> usize {
        self.list.len() * size_of::<PlannedDab>()
            + self.smudges.len() * size_of::<Smudge>()
            + self.touches * 4
            + (self.tiles.len() + self.reads.len()) * 64
    }
}

/// Turns samples into dabs, one sample at a time: the same for a stored stroke and one being drawn.
pub(crate) struct DabPlanner {
    brush: Brush,
    state: BrushState,
    prev: Option<Sample>,
    time: f64,
    along: f64,
    pressure: i16,
    pub dabs: Dabs,
}

struct Collector<'a> {
    dabs: &'a mut Dabs,
    start: f64,
    span: f64,
    from: f64,
    distance: f64,
    bounds: Rect,
}

impl Collector<'_> {
    fn take(&mut self, dab: &Dab, smudge: Option<&Smudge>) -> bool {
        let fraction = f64::from(dab.event_fraction);
        let planned = PlannedDab {
            dab: *dab,
            time: self.start + self.span * fraction,
            along: self.from + self.distance * fraction,
        };
        match self.dabs.push(planned, smudge) {
            Some(bounds) => {
                self.bounds = self.bounds.union(bounds);
                true
            }
            None => false,
        }
    }
}

impl TiledSurface for Collector<'_> {
    fn draw_dab(&mut self, dab: &Dab) -> bool {
        self.take(dab, None)
    }

    fn smudge_dab(&mut self, dab: &Dab, smudge: &Smudge) -> bool {
        self.take(dab, Some(smudge))
    }
}

impl DabPlanner {
    pub fn new(brush: Brush, seed: u64) -> Self {
        let mut state = BrushState::with_rng(BrushRng::counted(seed));
        state.dabs_left = MAX_DABS;
        Self { brush, state, prev: None, time: 0.0, along: 0.0, pressure: 0, dabs: Dabs::default() }
    }

    fn event(&mut self, sample: Sample, seconds: f64, distance: f64) -> Rect {
        self.state.barrel_rotation = f32::from(sample.rotation);
        let mut collector = Collector {
            dabs: &mut self.dabs,
            start: self.time,
            span: f64::from(sample.dt_ms),
            from: self.along,
            distance,
            bounds: Rect::EMPTY,
        };
        // MyPaint reads a pen lying at 60 degrees as fully tilted.
        let tilt = |degrees: i16| (f32::from(degrees) / 60.0).clamp(-1.0, 1.0);
        self.brush.stroke_to(
            &mut self.state,
            &mut collector,
            sample.x() as f32,
            sample.y() as f32,
            sample.pressure() as f32,
            tilt(sample.tilt_x),
            tilt(sample.tilt_y),
            seconds,
        );
        let bounds = collector.bounds;
        if self.dabs.touches >= MAX_DAB_TILES {
            self.state.dabs_left = 0;
        }
        bounds
    }

    /// Feeds one sample; returns the pixels its dabs can touch.
    pub fn push(&mut self, sample: Sample) -> Rect {
        self.pressure = self.pressure.max(sample.p1024);
        let Some(prev) = self.prev.replace(sample) else {
            // A pause this long makes the engine start afresh here, without a dab.
            return self.event(sample, 10.0, 0.0);
        };
        let distance = libm::hypot(sample.x() - prev.x(), sample.y() - prev.y());
        let bounds = self.event(sample, f64::from(sample.dt_ms) / 1000.0, distance);
        self.time += f64::from(sample.dt_ms);
        self.along += distance;
        bounds
    }

    /// The stroke is over. A tap too short for a dab still leaves one.
    pub fn finish(&mut self) -> Rect {
        let Some(sample) = self.prev else { return Rect::EMPTY };
        if self.dabs.paints {
            return Rect::EMPTY;
        }
        // Let the brush say what its dab looks like by moving it on a little, then put that dab
        // where the pen was.
        let mut tap = DabPlanner::new(self.brush.clone(), 0);
        tap.state.rng = self.state.rng.clone();
        tap.event(sample, 10.0, 0.0);
        let step = f64::from(self.brush.get(hokusai::BrushSetting::Radius).base_value);
        let step = libm::exp(step).clamp(0.5, 100.0);
        for count in 1..=40 {
            let moved = Sample {
                x64: sample.x64.saturating_add((f64::from(count) * step * 16.0) as i32),
                p1024: self.pressure.max(1),
                ..sample
            };
            tap.event(moved, 0.02, 0.0);
            if let Some(index) = tap.dabs.list.iter().position(|planned| PreparedDab::new(&planned.dab).is_some()) {
                let (x, y) = (sample.x() as f32, sample.y() as f32);
                let dab = Dab { x, y, event_fraction: 1.0, ..tap.dabs.list[index].dab };
                let smudge = tap.dabs.smudges.get(index).map(|smudge| Smudge { x, y, fresh: true, ..*smudge });
                let planned = PlannedDab { dab, time: self.time, along: self.along };
                return self.dabs.push(planned, smudge.as_ref()).unwrap_or(Rect::EMPTY);
            }
        }
        Rect::EMPTY
    }
}

/// How far outside its line an ink stroke can paint.
pub(crate) fn ink_reach(size: f64, style: &InkStyle) -> f64 {
    size * (0.5 + 0.5 * style.thinning.abs()) + 2.0
}

pub(crate) fn raw(sample: &Sample) -> Raw {
    Raw { at: Point::new(sample.x(), sample.y()), pressure: sample.pressure() }
}

#[derive(Debug)]
pub(crate) enum Marks {
    Dabs(Dabs),
    /// For each tile the line can reach, the first sample that gets there.
    Ink(HashMap<TileAt, u32>),
}

#[derive(Debug)]
pub(crate) struct Plan {
    pub marks: Marks,
    /// Per sample: milliseconds since the stroke began, and pixels along the samples.
    pub times: Vec<f64>,
    pub along: Vec<f64>,
    pub bounds: Rect,
    /// About how much memory it takes.
    pub bytes: usize,
}

/// Where a stroke ends for now: after `samples` whole samples and `part` (0..1) of the way on.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Cut {
    pub samples: usize,
    pub part: f64,
}

impl Plan {
    pub fn new(stroke: &Stroke) -> Self {
        let Stroke { style, samples, .. } = stroke;
        let (mut times, mut along) = (Vec::with_capacity(samples.len()), Vec::with_capacity(samples.len()));
        let (mut time, mut length) = (0.0, 0.0);
        for (index, sample) in samples.iter().enumerate() {
            if index > 0 {
                let before = &samples[index - 1];
                time += f64::from(sample.dt_ms);
                length += libm::hypot(sample.x() - before.x(), sample.y() - before.y());
            }
            times.push(time);
            along.push(length);
        }
        let (marks, bounds, bytes) = match &style.tool {
            Tool::Brush(_) | Tool::Clone(_) => {
                let mut planner = DabPlanner::new(style.brush(), style.seed);
                let mut bounds = samples.iter().fold(Rect::EMPTY, |bounds, sample| bounds.union(planner.push(*sample)));
                bounds = bounds.union(planner.finish());
                let dabs = planner.dabs;
                let bytes = dabs.bytes();
                (Marks::Dabs(dabs), bounds, bytes)
            }
            Tool::Ink(ink) => {
                let (tiles, bounds) = ink_tiles(samples, style, ink);
                let bytes = tiles.len() * 24;
                (Marks::Ink(tiles), bounds, bytes)
            }
        };
        Self { marks, bounds, bytes: bytes + samples.len() * 16, times, along }
    }

    pub fn duration(&self) -> f64 {
        self.times.last().copied().unwrap_or(0.0)
    }

    pub fn length(&self) -> f64 {
        self.along.last().copied().unwrap_or(0.0)
    }

    /// The stroke as it was `until` milliseconds in.
    pub fn cut_at_time(&self, until: f64) -> Cut {
        Self::cut(&self.times, until)
    }

    /// The stroke up to `along` pixels.
    pub fn cut_at_length(&self, along: f64) -> Cut {
        Self::cut(&self.along, along)
    }

    fn cut(marks: &[f64], at: f64) -> Cut {
        let samples = marks.partition_point(|mark| *mark <= at);
        if samples == 0 || samples == marks.len() {
            return Cut { samples, part: 0.0 };
        }
        Cut { samples, part: (at - marks[samples - 1]) / (marks[samples] - marks[samples - 1]) }
    }
}

/// The tiles an ink line can reach. Every outline of the stroke, however far it has got, has its
/// points between the sample line and the evened-out one, so those are walked together.
fn ink_tiles(samples: &[Sample], style: &Style, ink: &InkStyle) -> (HashMap<TileAt, u32>, Rect) {
    let reach = ink_reach(style.size, ink);
    let mut tiles = HashMap::new();
    let mut bounds = Rect::EMPTY;
    let first = raw(&samples[0]).at;
    let mut walk = Streamline::new(first, ink.streamline, style.size, ink.taper_in == 0.0);
    let mut before = first;
    let mut steps = 0;
    for (index, sample) in samples.iter().enumerate() {
        let here = raw(sample);
        let from = walk.prev;
        if index > 0 {
            walk.step(here, false);
        }
        let corners = [from, before, here.at, walk.prev];
        let fold = |pick: fn(&Point) -> f64, choose: fn(f64, f64) -> f64| corners.iter().map(pick).reduce(choose).unwrap_or(0.0);
        let touched = Rect::around([
            fold(|p| p.x, f64::min) - reach,
            fold(|p| p.y, f64::min) - reach,
            fold(|p| p.x, f64::max) + reach,
            fold(|p| p.y, f64::max) + reach,
        ]);
        bounds = bounds.union(touched);
        if steps < MAX_DAB_TILES {
            for tile in touched.on_layers().tiles().cells() {
                tiles.entry(tile).or_insert(index as u32);
                steps += 1;
            }
            if steps >= MAX_DAB_TILES {
                // An absurd line: from here on it may be anywhere.
                for tile in Rect::LAYERS.tiles().cells() {
                    tiles.entry(tile).or_insert(index as u32);
                }
            }
        }
        before = here.at;
    }
    (tiles, bounds)
}

pub(crate) type SharedPlan = Arc<Plan>;
