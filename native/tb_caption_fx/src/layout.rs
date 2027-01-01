//! Position the shaped rows once. Animations transform their ink, never reflow it.
use crate::fonts::{Fonts, Mask, Segment};
use crate::scene::{Cue, Pair};
use std::sync::Arc;
use unicode_bidi::ParagraphBidiInfo;
use unicode_segmentation::UnicodeSegmentation;

#[derive(Clone, Copy, Default, Debug)]
pub(crate) struct Rect {
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
}

impl Rect {
    pub fn new(x: f32, y: f32, w: f32, h: f32) -> Self {
        Self { x, y, w, h }
    }
    pub fn center(self) -> Pair {
        [self.x + 0.5 * self.w, self.y + 0.5 * self.h]
    }
    pub fn grow(self, d: f32) -> Self {
        Self::new(self.x - d, self.y - d, self.w + 2. * d, self.h + 2. * d)
    }
    pub fn include(&mut self, r: Self) {
        if self.w <= 0. || self.h <= 0. {
            *self = r;
            return;
        }
        let x = self.x.min(r.x);
        let y = self.y.min(r.y);
        self.w = (self.x + self.w).max(r.x + r.w) - x;
        self.h = (self.y + self.h).max(r.y + r.h) - y;
        self.x = x;
        self.y = y;
    }
}

pub(crate) struct Letter {
    pub mask: Arc<Mask>,
    pub rect: Rect,
    pub pen: f32,
    pub baseline: f32,
    pub advance: f32,
    pub run: usize,
    pub unit: Option<usize>,
    pub rank: usize,
    pub domain: Rect,
}

pub(crate) struct Layout {
    pub letters: Vec<Letter>,
    pub ink: Rect,
    pub panel: Rect,
    pub fit: f32,
    pub count: usize,
    pub bytes: usize,
}

fn bytes_at(text: &str) -> Vec<usize> {
    text.char_indices()
        .map(|v| v.0)
        .chain(std::iter::once(text.len()))
        .collect()
}

/// Resolve the whole line before splitting at style boundaries. UAX #9
/// orders the visual runs, HarfRust orders and shapes the glyphs within one
/// run. Use only grapheme starts as split points, even for a mid-ZWJ style.
fn visual_runs(text: &str, start: usize, cue: &Cue) -> Vec<(usize, usize, usize, bool)> {
    if text.is_empty() {
        return Vec::new();
    }
    let info = ParagraphBidiInfo::new(text, None);
    let levels = info.reordered_levels(0..text.len());
    let mut spans: Vec<(usize, usize, usize, bool)> = vec![];
    let mut span_levels = vec![];
    let mut cp = start;
    for (i, g) in text.grapheme_indices(true) {
        let run = cue.runs.partition_point(|r| r.end <= cp);
        let end = cp + g.chars().count();
        if let Some(prior) = spans
            .last_mut()
            .filter(|p| p.0 == run && span_levels.last() == Some(&levels[i]))
        {
            prior.2 = end;
        } else {
            span_levels.push(levels[i]);
            spans.push((run, cp, end, levels[i].is_rtl()));
        }
        cp = end;
    }
    ParagraphBidiInfo::reorder_visual(&span_levels)
        .into_iter()
        .map(|i| spans[i])
        .collect()
}

impl Layout {
    pub fn new(fonts: &mut Fonts, cue: &Cue) -> Result<Self, String> {
        let offsets = bytes_at(&cue.text);
        let mut letters = Vec::new();
        let mut rows = Vec::new();
        let (mut start, mut bytes) = (0, 0);
        let mut ranks = vec![0; offsets.len()];
        let mut widest = 0_f32;
        for (n, text) in cue.text.split('\n').enumerate() {
            let baseline = n as f32 * cue.line_height;
            let last = start + text.chars().count();
            let mut pen = 0.;
            let first = letters.len();
            for (j, a, b, rtl) in visual_runs(text, start, cue) {
                let run = &cue.runs[j];
                if letters.len() != first {
                    pen += run.spacing;
                }
                // A ligature spanning two separately timed words cannot receive both colours.
                let independent = cue
                    .units
                    .iter()
                    .any(|u| (a < u.start && u.start < b) || (a < u.end && u.end < b))
                    || cue.tracks.iter().any(|t| t.target == "words");
                let shaped = fonts.shape_run(
                    Segment {
                        line: text,
                        range: offsets[a] - offsets[start]..offsets[b] - offsets[start],
                        rtl,
                        independent_clusters: independent,
                    },
                    &run.family,
                    run.bold,
                    run.size,
                    run.spacing,
                )?;
                let mut cursor = pen;
                for g in shaped.glyphs {
                    bytes += g.mask.bytes();
                    if bytes > 32 << 20 || letters.len() >= 4096 {
                        return Err("visible glyph budget exceeded".into());
                    }
                    let cp = offsets
                        .binary_search(&(offsets[a] + g.cluster))
                        .map_err(|_| "invalid cluster boundary")?;
                    let u = cue.units.partition_point(|unit| unit.end <= cp);
                    let unit = cue.units.get(u).filter(|unit| unit.start <= cp).map(|_| u);
                    let rect = Rect::new(
                        pen + g.x,
                        baseline + g.y,
                        g.mask.width as f32,
                        g.mask.height as f32,
                    );
                    ranks[cp] = 1;
                    letters.push(Letter {
                        mask: g.mask,
                        rect,
                        pen: cursor,
                        baseline,
                        advance: g.advance,
                        run: j,
                        unit,
                        rank: cp,
                        domain: rect,
                    });
                    cursor += g.advance;
                }
                pen += shaped.width;
            }
            widest = widest.max(pen);
            rows.push((first..letters.len(), pen));
            start = last + 1;
        }
        let mut ink = Rect::default();
        let mut domains = vec![Rect::default(); cue.units.len()];
        let mut clusters = vec![Rect::default(); offsets.len()];
        for (range, advance) in rows {
            let x = (widest - advance) * cue.anchor[0];
            for letter in &mut letters[range] {
                letter.rect.x += x;
                letter.pen += x;
                if letter.mask.alpha.len() == 1 && letter.mask.alpha[0] == 0 {
                    continue;
                }
                ink.include(letter.rect);
                clusters[letter.rank].include(letter.rect);
                if let Some(index) = letter.unit {
                    domains[index].include(letter.rect);
                }
            }
        }
        // Timed word effects keep logical source order across RTL spans.
        let mut rank = 0;
        for present in &mut ranks {
            let next = rank + *present;
            *present = rank;
            rank = next;
        }
        for letter in &mut letters {
            letter.domain = letter.unit.map_or(clusters[letter.rank], |j| domains[j]);
            letter.rank = ranks[letter.rank];
        }
        let mut panel = ink;
        if let Some(bg) = &cue.panel {
            let [t, r, b, l] = bg.padding;
            panel = Rect::new(ink.x - l, ink.y - t, ink.w + l + r, ink.h + t + b);
        }
        let fit = if cue.max_width > 0. && ink.w > cue.max_width {
            cue.max_width / ink.w
        } else {
            1.
        };
        Ok(Self {
            letters,
            ink,
            panel,
            fit,
            count: rank,
            bytes,
        })
    }
}
