//! A stroke while it is being drawn.
//!
//! The session holds the layer's picture and repaints only the pixels new samples can change. It
//! goes through the same planner, outline and blending as a stored stroke, from the same rounded
//! samples, so the finished picture has the same bytes as the layer painted from its document.

use std::collections::HashMap;
use std::sync::Arc;

use hokusai::TilePixels;

use crate::Layout;
use crate::blend::{ONE, SIDE, blank, blend_pixel, covered, fixed};
use crate::clone::{self, Picture};
use crate::frame::Frame;
use crate::ink::Outline;
use crate::layer::{BLOCK, BLOCK_TILES, Layer, Tiles, draw_dab, in_block, ink_outline, mask_opacity, onto_layer, onto_mask};
use crate::output;
use crate::plan::{Cut, DabPlanner, Rect, TileAt};
use crate::record::{PenEvent, Recorder};
use crate::smudge::{self, Run};
use crate::store::Store;
use crate::stroke::{InkStyle, Sample, Style, Tool};
use crate::Error;

enum Live {
    Ink { ink: InkStyle, outline: Outline, blocks: HashMap<TileAt, Option<Vec<u8>>> },
    /// `tiles` has the stroke by itself, or with build-up the layer with the stroke on.
    Dabs { planner: Box<DabPlanner>, drawn: usize, tiles: HashMap<TileAt, Box<TilePixels>> },
    Smudge { planner: Box<DabPlanner>, run: Run },
}

/// A stroke being drawn over a layer.
pub struct Session {
    style: Style,
    /// What a clone stamp copies from.
    source: Option<Arc<Picture>>,
    live: Live,
    recorder: Recorder,
    samples: Vec<Sample>,
    base: Tiles,
    canvas: Rect,
    layout: Layout,
    pixels: Vec<u8>,
}

impl Session {
    pub(crate) fn new(
        style: Style,
        source: Option<Arc<Picture>>,
        recorder: Recorder,
        frame: &Frame,
        store: &Store,
        layout: Layout,
    ) -> Self {
        let base = Layer::new(frame, store).paint();
        let pixels = output::same_size(&base, frame.width, frame.height, layout);
        let live = match &style.tool {
            Tool::Ink(ink) => Live::Ink { ink: *ink, outline: Outline::default(), blocks: HashMap::new() },
            Tool::Brush(_) | Tool::Clone(_) => {
                let planner = Box::new(DabPlanner::new(style.brush(), style.seed));
                if matches!(&style.tool, Tool::Brush(preset) if preset.smudges) {
                    Live::Smudge { planner, run: Run::new(0) }
                } else {
                    Live::Dabs { planner, drawn: 0, tiles: HashMap::new() }
                }
            }
        };
        let canvas = Rect { x0: 0, y0: 0, x1: frame.width as i32, y1: frame.height as i32 };
        Self { style, source, live, recorder, samples: Vec::new(), base, canvas, layout, pixels }
    }

    pub fn width(&self) -> u32 {
        self.canvas.x1 as u32
    }

    pub fn height(&self) -> u32 {
        self.canvas.y1 as u32
    }

    pub fn layout(&self) -> Layout {
        self.layout
    }

    /// The layer with the stroke so far, `width * height * 4` bytes. Never moves.
    pub fn pixels(&self) -> &[u8] {
        &self.pixels
    }

    /// Takes pen events and repaints what they change; returns that box, `None` when nothing did.
    pub fn add(&mut self, events: &[PenEvent]) -> Result<Option<Rect>, Error> {
        let mut dirty = Rect::EMPTY;
        for event in events {
            if let Some(sample) = self.recorder.push(*event)? {
                dirty = dirty.union(self.take(sample));
            }
        }
        Ok(self.show(dirty))
    }

    /// The pen was lifted. Returns the last change; [`Self::samples`] is the stroke to store.
    pub fn finish(&mut self) -> Option<Rect> {
        let mut dirty = Rect::EMPTY;
        if let Some(sample) = self.recorder.finish() {
            dirty = self.take(sample);
        }
        if let Live::Dabs { planner, .. } | Live::Smudge { planner, .. } = &mut self.live {
            dirty = dirty.union(planner.finish());
        }
        self.show(dirty)
    }

    /// The samples as a stroke's JSON has them.
    pub fn samples(&self) -> String {
        let mut text = String::with_capacity(self.samples.len() * 32 + 2);
        text.push('[');
        for (index, s) in self.samples.iter().enumerate() {
            let comma = if index == 0 { "" } else { "," };
            text += &format!(
                "{comma}[{},{},{},{},{},{},{}]",
                s.x64, s.y64, s.p1024, s.tilt_x, s.tilt_y, s.rotation, s.dt_ms
            );
        }
        text.push(']');
        text
    }

    /// Adds a sample; returns where its dabs are (ink is looked at once per batch, in `show`).
    fn take(&mut self, sample: Sample) -> Rect {
        self.samples.push(sample);
        match &mut self.live {
            Live::Dabs { planner, .. } | Live::Smudge { planner, .. } => planner.push(sample),
            Live::Ink { .. } => Rect::EMPTY,
        }
    }

    fn show(&mut self, dirty: Rect) -> Option<Rect> {
        let canvas = self.canvas;
        let dirty = match &mut self.live {
            Live::Ink { ink, outline, blocks } => {
                let cut = Cut { samples: self.samples.len(), part: 0.0 };
                let next = ink_outline(&self.samples, &self.style, ink, cut, 0.0);
                let changed = next.difference(outline)?;
                *outline = next;
                let dirty = Rect::around([changed[0] - 1.0, changed[1] - 1.0, changed[2] + 1.0, changed[3] + 1.0]).intersection(canvas);
                let path = outline.path();
                let tiles = dirty.tiles();
                if dirty.is_empty() {
                    return None;
                }
                let block = |tile: i32| tile.div_euclid(BLOCK_TILES);
                for by in block(tiles.y0)..=block(tiles.y1 - 1) {
                    for bx in block(tiles.x0)..=block(tiles.x1 - 1) {
                        blocks.insert((bx, by), tb_vector::coverage(&path, bx * BLOCK, by * BLOCK, BLOCK as u32));
                    }
                }
                dirty
            }
            Live::Smudge { planner, run } => {
                let to = planner.dabs.list.len() as u32;
                run.go_on(&planner.dabs, to, &self.style, canvas, |at| self.base.get(at.0, at.1).cloned());
                dirty.intersection(canvas)
            }
            Live::Dabs { planner, drawn, tiles } => {
                let list = &planner.dabs.list;
                let inside = canvas.tiles();
                for planned in &list[*drawn..] {
                    let dab = match (&self.source, self.style.buildup) {
                        (Some(_), _) => onto_mask(&planned.dab, &self.style),
                        (None, true) => onto_layer(&planned.dab, self.style.opacity, self.style.blend),
                        (None, false) => planned.dab,
                    };
                    let reach = f64::from(dab.radius) + 2.0;
                    let (x, y) = (f64::from(dab.x), f64::from(dab.y));
                    let touched = Rect::around([x - reach, y - reach, x + reach, y + reach]).intersection(canvas).tiles();
                    for at in touched.intersection(inside).cells() {
                        let tile = tiles.entry(at).or_insert_with(|| match self.base.get(at.0, at.1) {
                            Some(below) if self.style.buildup && self.source.is_none() => Box::new(**below),
                            _ => blank(),
                        });
                        draw_dab(tile, &dab, at);
                    }
                }
                *drawn = list.len();
                dirty.intersection(canvas)
            }
        };
        if dirty.is_empty() {
            return None;
        }
        for at in dirty.tiles().cells() {
            self.show_tile(at, dirty);
        }
        Some(dirty)
    }

    /// Puts the part of one tile inside `dirty` into the picture.
    fn show_tile(&mut self, at: TileAt, dirty: Rect) {
        let (left, top) = (at.0 * SIDE, at.1 * SIDE);
        let part = dirty.intersection(Rect { x0: left, y0: top, x1: left + SIDE, y1: top + SIDE });
        let (from, to) = ((part.x0 - left) as usize, (part.x1 - left) as usize);
        let base = self.base.get(at.0, at.1);
        let (opacity, color, blend) = (fixed(self.style.opacity), self.style.ink(), self.style.blend);
        for y in part.y0..part.y1 {
            let row = (y - top) as usize;
            let mut line = base.map_or([[0; 4]; SIDE as usize], |tile| tile[row]);
            match &self.live {
                Live::Smudge { run, .. } => {
                    if let Some(Some(tile)) = run.tiles.get(&at) {
                        for (below, painted) in line[from..to].iter_mut().zip(&tile[row][from..to]) {
                            if self.style.buildup || opacity == ONE {
                                *below = *painted;
                            } else {
                                smudge::mix(below, *painted, opacity);
                            }
                        }
                    }
                }
                Live::Dabs { tiles, .. } => match tiles.get(&at) {
                    Some(tile) if self.source.is_some() => {
                        if let (Tool::Clone(clone), Some(source)) = (&self.style.tool, &self.source) {
                            let (line, mask) = (&mut line[from..to], &tile[row][from..to]);
                            clone::blend_row(line, mask, source, clone.offset, (part.x0, y), mask_opacity(&self.style), blend);
                        }
                    }
                    Some(tile) if self.style.buildup => line = tile[row],
                    Some(tile) => {
                        let over = line[from..to].iter_mut().zip(&tile[row][from..to]);
                        over.for_each(|(below, stroke)| blend_pixel(below, *stroke, opacity, blend));
                    }
                    None => {}
                },
                Live::Ink { blocks, .. } => {
                    let block = (at.0.div_euclid(BLOCK_TILES), at.1.div_euclid(BLOCK_TILES));
                    if let Some(Some(filled)) = blocks.get(&block) {
                        let start = in_block(at) + row * BLOCK as usize;
                        for (below, coverage) in line[from..to].iter_mut().zip(&filled[start + from..start + to]) {
                            if *coverage != 0 {
                                blend_pixel(below, covered(color, *coverage), opacity, blend);
                            }
                        }
                    }
                }
            }
            let start = (y as usize * self.canvas.x1 as usize + part.x0 as usize) * 4;
            output::encode_row(&line[from..to], &mut self.pixels[start..start + (to - from) * 4], self.layout);
        }
    }
}
