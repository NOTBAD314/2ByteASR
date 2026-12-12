//! Strokes onto the layer, one tile at a time.
//!
//! A tile is the strokes that touch it, put on in order. Its name in the cache is a fingerprint of
//! exactly those strokes and how much of each lies in the tile, chained stroke by stroke, so:
//!
//! - a frame in which only the tip of one stroke moves repaints the tiles under the tip;
//! - taking a stroke back finds the tiles of before, whatever came in between;
//! - a tile with many strokes keeps every sixteenth step, so a change near the top does not start
//!   from the bottom.
//!
//! What is cached never changes the picture: a tile is painted the same way from any step.
//!
//! A stroke that smudges (`smudge`) reads its neighbourhood, so its tiles are named after all the
//! tiles it can look at, as they are below it, and all of them are painted in one go. Frames are
//! therefore worked out in two passes: downwards from the finished tiles, to see what is kept and
//! which of the smudging strokes have to be painted at all, then upwards.

use std::cell::{OnceCell, RefCell};
use std::collections::{BTreeSet, HashMap};
use std::sync::Arc;

use hokusai::brushmodes::PreparedDab;
use hokusai::{Dab, TilePixels};
use kurbo::BezPath;

use crate::blend::{Blend, ONE, SIDE, blank, blend_pixel, blend_tile, covered, fingerprint, fixed};
use crate::clone::{self, Picture};
use crate::frame::{Entry, Frame, Part};
use crate::ink;
use crate::plan::{Cut, Marks, Rect, SharedPlan, TileAt, raw};
use crate::smudge::Run;
use crate::store::{Store, Tile, to_paint};
use crate::stroke::{InkStyle, Sample, Stroke, Style, Tool};

/// Ink is filled in blocks of this many tiles a side, always the same ones: coordinates are rounded
/// relative to the block, so the same block gives the same bytes.
pub(crate) const BLOCK_TILES: i32 = 4;
pub(crate) const BLOCK: i32 = BLOCK_TILES * SIDE;

/// A tile keeps every this many strokes.
const STEP: usize = 16;

/// An outline filled block by block, when first asked for.
pub(crate) struct Filled {
    path: BezPath,
    blocks: RefCell<HashMap<TileAt, Option<Vec<u8>>>>,
}

impl Filled {
    pub fn new(path: BezPath) -> Self {
        Self { path, blocks: RefCell::default() }
    }

    /// The coverage of the tile's pixels, rows `BLOCK` apart; `None` when the block has none.
    fn with_tile<T>(&self, (tx, ty): TileAt, then: impl FnOnce(&[u8]) -> T) -> Option<T> {
        let block = (tx.div_euclid(BLOCK_TILES), ty.div_euclid(BLOCK_TILES));
        let mut blocks = self.blocks.borrow_mut();
        let filled = blocks
            .entry(block)
            .or_insert_with(|| tb_vector::coverage(&self.path, block.0 * BLOCK, block.1 * BLOCK, BLOCK as u32));
        filled.as_ref().map(|filled| then(&filled[in_block((tx, ty))..]))
    }
}

/// Where a tile starts in its block's coverage.
pub(crate) fn in_block((tx, ty): TileAt) -> usize {
    ((ty.rem_euclid(BLOCK_TILES) * BLOCK + tx.rem_euclid(BLOCK_TILES)) * SIDE) as usize
}

/// Puts ink coverage onto a tile. `coverage` starts at the tile's first pixel, rows `BLOCK` apart.
pub(crate) fn blend_ink(below: &mut TilePixels, coverage: &[u8], style: &Style) {
    let (color, opacity) = (style.ink(), fixed(style.opacity));
    for (row, line) in below.iter_mut().enumerate() {
        let from = row * BLOCK as usize;
        for (pixel, coverage) in line.iter_mut().zip(&coverage[from..from + SIDE as usize]) {
            if *coverage != 0 {
                blend_pixel(pixel, covered(color, *coverage), opacity, style.blend);
            }
        }
    }
}

/// The outline of an ink stroke cut at `cut`, without the first `start` (0..1) of it.
pub(crate) fn ink_outline(samples: &[Sample], style: &Style, ink: &InkStyle, cut: Cut, start: f64) -> ink::Outline {
    let mut shown: Vec<_> = samples[..cut.samples].iter().map(raw).collect();
    if cut.part > 0.0 {
        let (a, b) = (raw(&samples[cut.samples - 1]), raw(&samples[cut.samples]));
        shown.push(ink::Raw {
            at: a.at + (b.at - a.at) * cut.part,
            pressure: a.pressure + (b.pressure - a.pressure) * cut.part,
        });
    }
    let mut line = ink::line(&shown, ink.streamline, style.size, ink.taper_in == 0.0);
    ink::cut_start(&mut line, start);
    ink::outline(&line, style.size, ink)
}

/// A dab as it goes straight onto the layer: opacity and blend are in the dab itself.
pub(crate) fn onto_layer(dab: &Dab, opacity: f64, blend: Blend) -> Dab {
    Dab {
        opaque: dab.opaque * opacity as f32,
        alpha_eraser: if blend == Blend::Erase { 0.0 } else { dab.alpha_eraser },
        lock_alpha: if blend == Blend::LockAlpha { 1.0 } else { dab.lock_alpha },
        ..*dab
    }
}

/// A dab of a clone stamp's mask: only how much it covers matters, and with build-up the opacity.
pub(crate) fn onto_mask(dab: &Dab, style: &Style) -> Dab {
    onto_layer(dab, if style.buildup { style.opacity } else { 1.0 }, Blend::Normal)
}

/// How strongly a clone stamp's finished mask counts.
pub(crate) fn mask_opacity(style: &Style) -> u32 {
    if style.buildup { ONE } else { fixed(style.opacity) }
}

pub(crate) fn draw_dab(tile: &mut TilePixels, dab: &Dab, (tx, ty): TileAt) {
    if let Some(prepared) = PreparedDab::new(dab) {
        prepared.draw(tile, tx, ty);
    }
}

enum Shown {
    /// Dabs from one to another of the list.
    Dabs(u32, u32),
    Ink { cut: Cut, start: f64, filled: OnceCell<Filled> },
}

struct Placed {
    stroke: Arc<Stroke>,
    plan: SharedPlan,
    shown: Shown,
    whole: bool,
    source: Option<Arc<Picture>>,
}

/// What a stroke does in one tile.
#[derive(Clone, Copy)]
struct Share {
    stroke: u32,
    /// For dabs: from and to in the tile's own list.
    dabs: (u32, u32),
    /// Names the tile with this share and everything below it on.
    name: u128,
}

/// A stroke that takes colour up from the layer, and where it stands in the frame.
struct Smudged {
    stroke: u32,
    /// Which tiles it can look at or paint: how many strokes are below it there, and the tile's name
    /// with those on.
    reads: HashMap<TileAt, (usize, u128)>,
    /// The tiles it paints and how many strokes are on them afterwards.
    paints: Vec<(TileAt, usize)>,
}

pub(crate) struct Layer<'a> {
    store: &'a Store,
    strokes: Vec<Placed>,
    columns: i32,
    rows: i32,
    /// Per tile, which strokes may touch it, bottom first.
    touching: Vec<Vec<u32>>,
    canvas: Rect,
}

impl<'a> Layer<'a> {
    pub fn new(frame: &Frame, store: &'a Store) -> Self {
        let columns = (frame.width as i32 + SIDE - 1) / SIDE;
        let rows = (frame.height as i32 + SIDE - 1) / SIDE;
        let canvas = Rect { x0: 0, y0: 0, x1: frame.width as i32, y1: frame.height as i32 };
        let mut touching = vec![Vec::new(); (columns * rows) as usize];
        let mut strokes = Vec::with_capacity(frame.strokes.len());
        for Entry { stroke, part, source } in &frame.strokes {
            if stroke.style.opacity <= 0.0 {
                continue;
            }
            let plan = store.plan(stroke);
            let Some((shown, whole)) = shown(stroke, &plan, *part) else { continue };
            let cells = plan.bounds.intersection(canvas).tiles();
            let index = strokes.len() as u32;
            let mut mark = |(tx, ty): TileAt| touching[(ty * columns + tx) as usize].push(index);
            match &plan.marks {
                Marks::Dabs(dabs) if dabs.tiles.len() < cells.x1.saturating_sub(cells.x0).max(0) as usize * cells.y1.saturating_sub(cells.y0).max(0) as usize => {
                    let inside = |(tx, ty): &TileAt| *tx >= 0 && *ty >= 0 && *tx < columns && *ty < rows;
                    dabs.tiles.keys().copied().filter(inside).for_each(&mut mark);
                }
                Marks::Dabs(dabs) => cells.cells().filter(|at| dabs.tiles.contains_key(at)).for_each(&mut mark),
                Marks::Ink(tiles) => {
                    let Shown::Ink { cut, .. } = &shown else { continue };
                    let reached = (cut.samples + usize::from(cut.part > 0.0)) as u32;
                    cells.cells().filter(|at| tiles.get(at).is_some_and(|first| *first < reached)).for_each(&mut mark);
                }
            }
            strokes.push(Placed { stroke: stroke.clone(), plan, shown, whole, source: source.clone() });
        }
        Self { store, strokes, columns, rows, touching, canvas }
    }

    /// Every tile of the layer, row by row.
    pub fn paint(&self) -> Tiles {
        let (chains, smudged) = self.chains();
        let cells: Vec<TileAt> = (0..self.rows).flat_map(|ty| (0..self.columns).map(move |tx| (tx, ty))).collect();
        let mut painting = Painting { layer: self, chains: &chains, held: HashMap::new(), current: HashMap::new() };
        // Down from the finished tiles: what is kept, and which smudging strokes are in the way.
        let mut needed = BTreeSet::new();
        let mut asked: Vec<(TileAt, usize)> = cells.iter().map(|at| (*at, chains[self.index(*at)].len())).collect();
        while let Some((at, count)) = asked.pop() {
            if let Some(stroke) = painting.look(at, count) {
                let position = smudged.partition_point(|smudged| smudged.stroke < stroke);
                if needed.insert(position) {
                    asked.extend(smudged[position].reads.iter().map(|(at, (count, _))| (*at, *count)));
                }
            }
        }
        // And up again.
        for position in needed {
            painting.smudge(&smudged[position]);
        }
        let tiles = cells.into_iter().map(|at| {
            let count = chains[self.index(at)].len();
            if count > 0 {
                self.store.count(painting.held.contains_key(&(at, count)));
            }
            painting.bring(at, count)
        });
        Tiles { columns: self.columns, tiles: tiles.collect() }
    }

    fn index(&self, (tx, ty): TileAt) -> usize {
        (ty * self.columns + tx) as usize
    }

    /// Per tile the shares of its strokes, bottom first, and the strokes that smudge.
    fn chains(&self) -> (Vec<Vec<Share>>, Vec<Smudged>) {
        let mut chains = vec![Vec::new(); self.touching.len()];
        let mut next = vec![0; self.touching.len()];
        let mut smudged = Vec::new();
        for (stroke, placed) in self.strokes.iter().enumerate().filter(|(_, placed)| placed.smudges()) {
            let (Shown::Dabs(from, to), Marks::Dabs(dabs)) = (&placed.shown, &placed.plan.marks) else { continue };
            let inside = self.canvas.tiles();
            let mut cells: Vec<TileAt> = dabs
                .reads
                .iter()
                .filter(|((tx, ty), (first, last))| *tx < inside.x1 && *ty < inside.y1 && first < to && last >= from)
                .map(|(at, _)| *at)
                .collect();
            cells.sort_unstable_by_key(|(tx, ty)| (*ty, *tx));
            let content = placed.stroke.content;
            let mut words = vec![content as u64, (content >> 64) as u64, u64::from(*from), u64::from(*to), self.size()];
            let mut reads = HashMap::with_capacity(cells.len());
            for at in &cells {
                self.climb(&mut chains, &mut next, *at, stroke as u32);
                let chain = &chains[self.index(*at)];
                let name = name_of(chain, *at);
                words.extend([name as u64, (name >> 64) as u64]);
                reads.insert(*at, (chain.len(), name));
            }
            let run = fingerprint(0x736d_7564, words);
            let mut paints = Vec::new();
            for at in cells {
                if let Some((dabs, _)) = self.share(stroke as u32, at) {
                    let chain = &mut chains[self.index(at)];
                    chain.push(Share { stroke: stroke as u32, dabs, name: fingerprint(run, [at.0 as u64, at.1 as u64]) });
                    paints.push((at, chain.len()));
                }
            }
            smudged.push(Smudged { stroke: stroke as u32, reads, paints });
        }
        for at in self.canvas.tiles().cells() {
            self.climb(&mut chains, &mut next, at, u32::MAX);
        }
        (chains, smudged)
    }

    /// The layer's size in one number.
    fn size(&self) -> u64 {
        (self.canvas.x1 as u64) << 32 | self.canvas.y1 as u64
    }

    /// Adds a tile's shares below stroke `limit`; `chains` itself adds those of smudging strokes.
    fn climb(&self, chains: &mut [Vec<Share>], next: &mut [usize], at: TileAt, limit: u32) {
        let index = self.index(at);
        while let Some(stroke) = self.touching[index].get(next[index]).filter(|stroke| **stroke < limit) {
            next[index] += 1;
            let placed = &self.strokes[*stroke as usize];
            if placed.smudges() {
                continue;
            }
            let Some((dabs, [a, b, c])) = self.share(*stroke, at) else { continue };
            let content = placed.stroke.content;
            let mut name = fingerprint(name_of(&chains[index], at), [content as u64, (content >> 64) as u64, a, b, c]);
            if let Some(source) = &placed.source {
                name = fingerprint(name, [source.serial]);
            }
            chains[index].push(Share { stroke: *stroke, dabs, name });
        }
    }

    /// The stroke's dabs in a tile (from and to in the tile's list) and numbers that name how much of
    /// it lies there; `None` for nothing.
    fn share(&self, stroke: u32, at: TileAt) -> Option<((u32, u32), [u64; 3])> {
        let placed = &self.strokes[stroke as usize];
        match (&placed.shown, &placed.plan.marks) {
            (Shown::Dabs(from, to), Marks::Dabs(dabs)) => {
                let here = dabs.tiles.get(&at)?;
                let before = |limit: u32| here.partition_point(|index| *index < limit) as u32;
                let dabs = (before(*from), before(*to));
                (dabs.0 < dabs.1).then(|| (dabs, [1, u64::from(dabs.0), u64::from(dabs.1)]))
            }
            (Shown::Ink { cut, start, .. }, _) => {
                Some(((0, 0), [cut.samples as u64 + 2, cut.part.to_bits(), start.to_bits()]))
            }
            _ => None,
        }
    }

    /// Puts one stroke's share onto the tile.
    fn put(&self, below: &mut Tile, share: &Share, at: TileAt) {
        let Placed { stroke, plan, shown, whole, source } = &self.strokes[share.stroke as usize];
        let style = &stroke.style;
        if below.is_none() && style.blend != Blend::Normal {
            return; // nothing there to erase or recolour
        }
        match (shown, &plan.marks) {
            (Shown::Ink { cut, start, filled }, _) => {
                let Tool::Ink(ink) = &style.tool else { return };
                let filled = filled.get_or_init(|| Filled::new(ink_outline(&stroke.samples, style, ink, *cut, *start).path()));
                filled.with_tile(at, |coverage| {
                    let any = (0..SIDE as usize).any(|row| {
                        let from = row * BLOCK as usize;
                        coverage[from..from + SIDE as usize].iter().any(|value| *value != 0)
                    });
                    if any {
                        blend_ink(to_paint(below), coverage, style);
                    }
                });
            }
            (Shown::Dabs(..), Marks::Dabs(dabs)) => {
                let Some(here) = dabs.tiles.get(&at) else { return };
                let (from, to) = share.dabs;
                if let (Tool::Clone(clone), Some(source)) = (&style.tool, source) {
                    // The mask is kept even of a whole stroke: a running source needs it every frame.
                    let mask = self.growing(stroke, here, &dabs.list, share.dabs, at);
                    clone::blend_tile(to_paint(below), &mask, source, clone.offset, at, mask_opacity(style), style.blend);
                    return;
                }
                let list = here[from as usize..to as usize].iter().map(|index| &dabs.list[*index as usize].dab);
                if style.buildup {
                    let below = to_paint(below);
                    list.for_each(|dab| draw_dab(below, &onto_layer(dab, style.opacity, style.blend), at));
                    return;
                }
                let by_itself = if *whole {
                    let mut tile = blank();
                    list.for_each(|dab| draw_dab(&mut tile, dab, at));
                    Arc::from(tile)
                } else {
                    self.growing(stroke, here, &dabs.list, share.dabs, at)
                };
                blend_tile(to_paint(below), &by_itself, fixed(style.opacity), style.blend);
            }
            _ => {}
        }
    }

    /// A stroke by itself in one tile (a partly drawn one, or a clone stamp's mask): goes on from what
    /// an earlier frame had.
    fn growing(
        &self,
        stroke: &Stroke,
        here: &[u32],
        list: &[crate::plan::PlannedDab],
        (from, to): (u32, u32),
        at: TileAt,
    ) -> Arc<TilePixels> {
        let content = [stroke.content as u64, (stroke.content >> 64) as u64];
        let name = fingerprint(0x6772_6f77, [content[0], content[1], at.0 as u64, at.1 as u64, u64::from(from)]);
        let earlier = self.store.tile(name).filter(|(_, dabs)| *dabs <= to);
        let (mut tile, done) = match earlier {
            Some((Some(tile), done)) if done == to => return tile,
            Some((Some(tile), done)) => (Box::new(*tile), done),
            _ => (blank(), from),
        };
        for index in &here[done as usize..to as usize] {
            let dab = &list[*index as usize].dab;
            match stroke.style.tool {
                Tool::Clone(_) => draw_dab(&mut tile, &onto_mask(dab, &stroke.style), at),
                _ => draw_dab(&mut tile, dab, at),
            }
        }
        let tile: Arc<TilePixels> = Arc::from(tile);
        self.store.keep(name, Some(tile.clone()), to);
        tile
    }
}

/// The name of a tile with these shares on.
fn name_of(chain: &[Share], at: TileAt) -> u128 {
    chain.last().map_or_else(|| fingerprint(0x7469_6c65, [at.0 as u64, at.1 as u64]), |share| share.name)
}

impl Placed {
    fn smudges(&self) -> bool {
        matches!(&self.plan.marks, Marks::Dabs(dabs) if dabs.smudges())
    }
}

/// The tiles of a frame on the way up.
struct Painting<'a> {
    layer: &'a Layer<'a>,
    chains: &'a [Vec<Share>],
    /// Kept tiles that were found, by place and number of strokes on them.
    held: HashMap<(TileAt, usize), Tile>,
    /// How far each tile has got: always the strokes from the bottom up.
    current: HashMap<TileAt, (usize, Tile)>,
}

impl Painting<'_> {
    /// Looks for a kept tile with at most the first `count` strokes on. Returns the smudging stroke
    /// that has to be painted when one comes first.
    fn look(&mut self, at: TileAt, count: usize) -> Option<u32> {
        let chain = &self.chains[self.layer.index(at)];
        for count in (1..=count).rev() {
            if self.held.contains_key(&(at, count)) {
                return None;
            }
            let share = &chain[count - 1];
            if let Some((tile, _)) = self.layer.store.tile(share.name) {
                self.held.insert((at, count), tile);
                return None;
            }
            if self.layer.strokes[share.stroke as usize].smudges() {
                return Some(share.stroke);
            }
        }
        None
    }

    /// The tile with the first `count` strokes on. Those that smudge are there already.
    fn bring(&mut self, at: TileAt, count: usize) -> Tile {
        let chain = &self.chains[self.layer.index(at)];
        let (mut done, mut tile) = self.current.remove(&at).unwrap_or((0, None));
        if let Some(found) = (done + 1..=count).rev().find(|count| self.held.contains_key(&(at, *count))) {
            (done, tile) = (found, self.held[&(at, found)].clone());
        }
        for index in done..count {
            self.layer.put(&mut tile, &chain[index], at);
            self.keep(chain, index + 1, &tile);
        }
        self.current.insert(at, (count, tile.clone()));
        tile
    }

    /// Kept: the finished tile, every sixteenth, what lies under a stroke that is only partly there
    /// (the next frame has more of it), and what a smudging stroke left unless another one follows.
    fn keep(&self, chain: &[Share], count: usize, tile: &Tile) {
        let keep = match chain.get(count) {
            None => true,
            Some(next) => {
                let next = &self.layer.strokes[next.stroke as usize];
                let smudge = self.layer.strokes[chain[count - 1].stroke as usize].smudges();
                count % STEP == 0 || !next.whole || smudge && !next.smudges()
            }
        };
        if keep {
            self.layer.store.keep(chain[count - 1].name, tile.clone(), 0);
        }
    }

    /// Paints a smudging stroke over its tiles.
    fn smudge(&mut self, smudged: &Smudged) {
        let Placed { stroke, plan, shown, whole, .. } = &self.layer.strokes[smudged.stroke as usize];
        let (Shown::Dabs(from, to), Marks::Dabs(dabs)) = (shown, &plan.marks) else { return };
        let store = self.layer.store;
        for (at, (count, name)) in &smudged.reads {
            let tile = self.bring(*at, *count);
            if !whole && *count > 0 {
                // The next frame reads it again, with more of this stroke.
                store.keep(*name, tile, 0);
            }
        }
        let content = stroke.content;
        let key = fingerprint(0x72_756e, [content as u64, (content >> 64) as u64, u64::from(*from), self.layer.size()]);
        // What an earlier frame painted of the stroke counts as long as the layer below is the same.
        let same = |names: &HashMap<TileAt, u128>| names.iter().all(|(at, name)| smudged.reads.get(at).is_some_and(|(_, now)| now == name));
        let mut run = match store.run(key) {
            Some((run, names)) if run.done <= *to && same(&names) => run,
            _ => Run::new(*from),
        };
        run.go_on(dabs, *to, &stroke.style, self.layer.canvas, |at| self.current.get(&at).and_then(|(_, tile)| tile.clone()));
        for (at, count) in &smudged.paints {
            let below = self.current.remove(at).and_then(|(_, tile)| tile);
            let tile = run.mixed(*at, &below, &stroke.style);
            self.keep(&self.chains[self.layer.index(*at)], *count, &tile);
            self.current.insert(*at, (*count, tile));
        }
        if !whole {
            let names = run.tiles.keys().filter_map(|at| Some((*at, smudged.reads.get(at)?.1))).collect();
            store.keep_run(key, run, names);
        }
    }
}

/// Which part of the plan a frame shows; `None` for nothing of it.
fn shown(stroke: &Stroke, plan: &SharedPlan, part: Part) -> Option<(Shown, bool)> {
    let all = Cut { samples: stroke.samples.len(), part: 0.0 };
    let (cut, start) = match part {
        Part::Whole => (all, 0.0),
        Part::Until(until) if until < 0.0 => return None,
        Part::Until(until) => (plan.cut_at_time(until), 0.0),
        Part::Between(start, end) if end <= start => return None,
        // The start is a share of what is there, for the outline's own length differs a little.
        Part::Between(start, end) => (if end >= 1.0 { all } else { plan.cut_at_length(end * plan.length()) }, start / end),
    };
    let whole = cut == all && start == 0.0;
    match &plan.marks {
        Marks::Dabs(dabs) => {
            let total = dabs.list.len();
            let (from, to) = match part {
                Part::Whole => (0, total),
                Part::Until(until) => (0, dabs.list.partition_point(|dab| dab.time <= until)),
                Part::Between(start, end) => {
                    let length = plan.length();
                    let to = if end >= 1.0 { total } else { dabs.list.partition_point(|dab| dab.along <= end * length) };
                    (if start <= 0.0 { 0 } else { dabs.list.partition_point(|dab| dab.along < start * length) }, to)
                }
            };
            (from < to).then_some((Shown::Dabs(from as u32, to as u32), from == 0 && to == total))
        }
        Marks::Ink(_) => (cut.samples > 0).then(|| (Shown::Ink { cut, start, filled: OnceCell::new() }, whole)),
    }
}

/// A painted layer.
pub(crate) struct Tiles {
    pub columns: i32,
    pub tiles: Vec<Tile>,
}

impl Tiles {
    pub fn get(&self, tx: i32, ty: i32) -> Option<&Arc<TilePixels>> {
        self.tiles[(ty * self.columns + tx) as usize].as_ref()
    }
}
