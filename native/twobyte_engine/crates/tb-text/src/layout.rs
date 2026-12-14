//! Text to lines of placed clusters.
//!
//! Parley's engine crate does the Unicode work and the shaping. Breaking lines, squeezing
//! punctuation, tracking, justification and bidi reordering are done here: its line layout has no
//! Chinese typography, and it switches ligatures off when letters are spaced. Text is shaped at
//! one pixel per em and scaled afterwards, so a size never changes a kern. Positions are relative
//! to the block: lines from its top, clusters from the left end of their line. In vertical text a
//! line is a column: its left end is its upper end, and the block's top is its right edge. Alignment and the
//! place in the layer come later (`place`).

use std::collections::HashMap;
use std::ops::Range;
use std::sync::{Arc, Mutex};

use kurbo::Affine;
use parlance::{BidiLevel, FontFeature, FontVariation, Language, LineBreak, Synthesis, Tag};
use parley_engine::break_overrides::LineBreakContext;
use parley_engine::itemize::{Item, Segment};
use parley_engine::shape::{CharCluster, ReshapedText, Reshaper};
use parley_engine::{
    Analysis, AnalysisDataSources, AnalysisOptions, Analyzer, Atom, FontInstanceRef, FontSelector, LineBreakConfig,
    ShapeOptions, ShapedRun, ShapedSlice, ShapedText, Shaper,
};
use skrifa::charmap::Charmap;
use skrifa::{FontRef, MetadataProvider};

use crate::fonts::{self, lock, Face, Glyph, GlyphSource};
use crate::frame::{Frame, Kinsoku, Style, TextSpec};
use crate::vertical::{self, Cells, Columns, Paragraph, Sits, Wishes};
use crate::Error;

/// The em box of a font size: this much above the baseline and the rest below, the proportions of
/// CJK fonts. Baselines and gradients are placed with it, whatever the font says about
/// itself, so a fallback font does not move a line.
pub(crate) const EM_ASCENT: f64 = 0.88;
pub(crate) const EM_DESCENT: f64 = 0.12;
/// The middle of the em box above the baseline, in ems: where a column's centre line goes through
/// text that was turned on its side.
pub(crate) const CENTER: f64 = 0.38;

/// A line may be this much wider than its box (pixels) before it breaks: rounding, not text.
const SLACK: f64 = 1e-3;

/// Advance (in ems) from which punctuation counts as full-width.
const FULL_WIDTH: f64 = 0.75;

#[derive(Debug, Clone, PartialEq)]
pub(crate) struct Line {
    /// Code points, without the line break.
    pub start: usize,
    pub end: usize,
    /// Logical order.
    pub clusters: Range<usize>,
    /// The same clusters from left to right.
    pub visual: Vec<usize>,
    /// Without the spaces hanging at its end.
    pub width: f64,
    pub top: f64,
    pub height: f64,
    /// Of a column, its centre line.
    pub baseline: f64,
    /// The largest font size on the line.
    pub size: f64,
    /// The direction of its paragraph.
    pub rtl: bool,
    /// Number among the lines that have text; None for an empty line.
    pub unit: Option<u32>,
}

/// The smallest piece of text that moves on its own: one or more graphemes that were shaped into
/// one group of glyphs.
#[derive(Debug, Clone)]
pub(crate) struct Cluster {
    /// Code points.
    pub start: usize,
    pub end: usize,
    pub line: usize,
    /// Number of its first grapheme in the text, with and without spaces.
    pub char_unit: u32,
    pub solid_unit: Option<u32>,
    /// None for white space.
    pub word: Option<u32>,
    /// Its box on the line, with the tracking and squeeze that belong to it: the boxes of a line
    /// touch without overlapping.
    pub x: f64,
    pub w: f64,
    /// Where its glyphs start, and how far they advance.
    pub origin: f64,
    pub advance: f64,
    pub rtl: bool,
    pub size: f64,
    /// The style's scale along the line.
    pub stretch: f64,
    /// Pixels above the baseline, in a column to the right.
    pub rise: f64,
    pub sits: Sits,
    /// Of a combined cell: where its characters start and the last one ends, in pixels from the
    /// centre line.
    pub stops: Vec<f64>,
    /// A letter that may be joined to its neighbours, which tracking must not pull apart.
    pub joined: bool,
    /// One of the spaces hanging at the end of the line.
    pub hangs: bool,
    pub graphemes: u32,
    pub glyphs: Range<usize>,
}

/// A glyph of a cluster, in pixels from the cluster's origin, y down. The origin is on the baseline;
/// in a column it is on the centre line, at the upper end of the cluster.
pub(crate) struct PlacedGlyph {
    pub glyph: Arc<Glyph>,
    pub x: f64,
    pub y: f64,
    /// Pixels per em.
    pub scale: (f64, f64),
    /// A quarter turn to the right.
    pub turned: bool,
}

impl PlacedGlyph {
    /// From pixels around the glyph's own origin to where `cluster` puts its cluster.
    pub fn place(&self, cluster: Affine) -> Affine {
        let place = cluster * Affine::translate((self.x, self.y));
        if self.turned { place * Affine::new([0.0, 1.0, -1.0, 0.0, 0.0, 0.0]) } else { place }
    }

    /// From ems around the glyph's origin to where `cluster` puts its cluster.
    pub fn matrix(&self, cluster: Affine) -> Affine {
        self.place(cluster) * Affine::scale_non_uniform(self.scale.0, self.scale.1)
    }
}

#[derive(Default)]
pub(crate) struct Layout {
    pub lines: Vec<Line>,
    /// Logical order.
    pub clusters: Vec<Cluster>,
    pub glyphs: Vec<PlacedGlyph>,
    pub vertical: bool,
    pub height: f64,
    /// How many units there are of each kind.
    pub chars: u32,
    pub solid_chars: u32,
    pub words: u32,
    pub text_lines: u32,
    /// Characters no font had, each once, in the order they appear.
    pub missing: Vec<char>,
}

// ---- Cache -----------------------------------------------------------------------------------

const MAX_CACHED: usize = 48;
const MAX_TOOLS: usize = 8;

static CACHE: Mutex<Vec<(TextSpec, Arc<Layout>)>> = Mutex::new(Vec::new());
/// Scratch space of the shaping library, with its own caches of fonts and plans.
static TOOLS: Mutex<Vec<Box<Tools>>> = Mutex::new(Vec::new());

/// The layout of a frame, from the cache if its text was laid out before. Moving the block,
/// painting it differently or animating it does not lay it out again.
pub(crate) fn of(frame: &Frame) -> Result<Arc<Layout>, Error> {
    let faces = fonts::resolve(frame)?;
    if let Some(layout) = cached(&frame.spec) {
        return Ok(layout);
    }
    let mut tools = lock(&TOOLS).pop().unwrap_or_default();
    let layout = Arc::new(lay_out(&frame.spec, &faces, &mut tools));
    let mut pool = lock(&TOOLS);
    if pool.len() < MAX_TOOLS {
        pool.push(tools);
    }
    drop(pool);
    let mut cache = lock(&CACHE);
    if cache.len() >= MAX_CACHED {
        cache.remove(0);
    }
    cache.push((frame.spec.clone(), layout.clone()));
    Ok(layout)
}

fn cached(spec: &TextSpec) -> Option<Arc<Layout>> {
    let mut cache = lock(&CACHE);
    let found = cache.iter().position(|(known, _)| known == spec)?;
    let entry = cache.remove(found);
    let layout = entry.1.clone();
    cache.push(entry);
    Some(layout)
}

#[derive(Default)]
struct Tools {
    analyzer: Analyzer,
    analysis: Analysis,
    shaper: Shaper,
    shaped: ShapedText,
    reshaper: Reshaper,
    reshaped: ReshapedText,
    columns: Columns,
}

// ---- Characters ------------------------------------------------------------------------------

/// Opening brackets and quotes: a full-width one is blank on its left side.
pub(crate) fn opens(ch: char) -> bool {
    "「『【《（〔〈〖〘〚｛［“‘｟".contains(ch)
}

/// Closing brackets and quotes, and the stops: blank on the right side, as Simplified Chinese
/// fonts draw them. Where a font centres them, the ink says so and nothing is squeezed.
pub(crate) fn closes(ch: char) -> bool {
    "」』】》）〕〉〗〙〛｝］”’｠、，。．；：！？".contains(ch)
}

/// More characters no line may start with under strict rules.
fn never_starts(ch: char) -> bool {
    "!),.:;?]}¢°·‐–…・ー％ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ々〻ゝゞヽヾ～〜".contains(ch)
}

/// The stops and brackets no line starts with even under the looser rules.
fn core_closer(ch: char) -> bool {
    "」』】》）〕〉〗〙〛｝］｠、，。．".contains(ch)
}

pub(crate) fn is_cjk(ch: char) -> bool {
    matches!(u32::from(ch),
        0x2E80..=0x312F | 0x3190..=0x31FF | 0x3200..=0x4DBF | 0x4E00..=0x9FFF | 0xF900..=0xFAFF | 0xFE30..=0xFE4F
        | 0xFF00..=0xFF60 | 0xFFE0..=0xFFE6 | 0x1AFF0..=0x1B16F | 0x20000..=0x3FFFD)
}

/// White space that a line may end with out of sight.
fn hangs(ch: char) -> bool {
    ch.is_whitespace() && !matches!(ch, '\u{A0}' | '\u{2007}' | '\u{202F}')
}

fn is_line_break(ch: char) -> bool {
    matches!(ch, '\n' | '\r' | '\u{B}' | '\u{C}' | '\u{85}' | '\u{2028}' | '\u{2029}')
}

/// The breaks allowed under a level of line-start and line-end rules: the CSS level ICU applies,
/// and what is decided here before it is asked.
fn break_rules(kinsoku: Kinsoku) -> (LineBreak, fn(LineBreakContext) -> Option<bool>) {
    fn strict(at: LineBreakContext) -> Option<bool> {
        (closes(at.after) || opens(at.before) || never_starts(at.after) && !hangs(at.before)).then_some(false)
    }
    fn looser(at: LineBreakContext) -> Option<bool> {
        (core_closer(at.after) || opens(at.before)).then_some(false)
    }
    fn off(at: LineBreakContext) -> Option<bool> {
        (!at.after.is_whitespace() && (is_cjk(at.before) || is_cjk(at.after))).then_some(true)
    }
    match kinsoku {
        Kinsoku::Strict => (LineBreak::Strict, strict),
        Kinsoku::Normal => (LineBreak::Normal, looser),
        Kinsoku::Loose => (LineBreak::Loose, looser),
        Kinsoku::Off => (LineBreak::Loose, off),
    }
}

/// Whether the first of two neighbours loses half an em to the second.
fn squeezes(a: char, b: char) -> bool {
    closes(a) && (closes(b) || opens(b)) || opens(a) && opens(b)
}

// ---- Fonts -----------------------------------------------------------------------------------

/// Picks, for every grapheme, its style's font, else the first fallback that has all of it, else
/// the first that has its base character, else the style's font with its `.notdef`.
struct Selector<'a> {
    faces: &'a [Arc<Face>],
    maps: &'a [Charmap<'a>],
    /// Face of each style.
    styles: &'a [usize],
    fallback: &'a [usize],
    synthesis: Synthesis,
}

impl Selector<'_> {
    /// The character map of the font a run was shaped with.
    fn map_of(&self, shaped: &ShapedText, run: &ShapedRun) -> Option<&Charmap<'_>> {
        let font = &shaped.fonts()[run.font_index].font;
        let same = |face: &Arc<Face>| face.font.data.id() == font.data.id() && face.font.index == font.index;
        self.faces.iter().position(same).map(|index| &self.maps[index])
    }
}

impl FontSelector for &mut Selector<'_> {
    fn select_font(&mut self, _: &Segment, _: &ShapeOptions<'_>, cluster: &mut CharCluster) -> Option<FontInstanceRef<'_>> {
        let own = self.styles[usize::from(cluster.style_index())];
        let base = cluster.chars().first().map(|character| character.ch);
        let (mut chosen, mut partial) = (None, None);
        for &face in std::iter::once(&own).chain(self.fallback) {
            let map = &self.maps[face];
            if cluster.calculate_coverage(|ch| map.map(ch).is_some()).is_complete() {
                chosen = Some(face);
                break;
            }
            if partial.is_none() && base.is_some_and(|ch| map.map(ch).is_some()) {
                partial = Some(face);
            }
        }
        let font = &self.faces[chosen.or(partial).unwrap_or(own)].font;
        Some(FontInstanceRef { data: &font.data, index: font.index, synthesis: &self.synthesis })
    }
}

// ---- Laying out ------------------------------------------------------------------------------

/// What line breaking needs to know of one atom of a shaped paragraph.
struct Piece {
    /// Code points in the paragraph.
    start: u32,
    end: u32,
    advance: f64,
    /// Added after it unless it ends the line: tracking and squeeze.
    gap: f64,
    can_break_before: bool,
    hangs: bool,
}

struct Builder<'a> {
    spec: &'a TextSpec,
    chars: Vec<char>,
    /// Byte offset of every character, and the end.
    bytes: Vec<usize>,
    /// Index into `spec.styles` of every character.
    style_of: Vec<u16>,
    /// How every character stands; nothing in horizontal text.
    sits: Vec<Sits>,
    layout: Layout,
    top: f64,
}

struct Settings {
    features: Vec<FontFeature>,
    /// For what stands upright: without ligatures, so that the pieces are single characters.
    upright: Vec<FontFeature>,
    variations: Vec<FontVariation>,
}

fn lay_out(spec: &TextSpec, by_key: &HashMap<&str, Arc<Face>>, tools: &mut Tools) -> Layout {
    let mut chars: Vec<char> = spec.text.chars().collect();
    if spec.one_line {
        for index in 0..chars.len() {
            if is_line_break(chars[index]) {
                // CR LF is one break, so it becomes one space.
                let pair = chars[index] == '\r' && chars.get(index + 1) == Some(&'\n');
                chars[index] = if pair { '\u{200B}' } else { ' ' };
            }
        }
    }
    let text: String = chars.iter().collect();
    let mut bytes: Vec<usize> = text.char_indices().map(|(at, _)| at).collect();
    bytes.push(text.len());
    let mut style_of = Vec::with_capacity(chars.len());
    for (index, (end, _)) in spec.styles.iter().enumerate() {
        style_of.resize(*end, index as u16);
    }

    // Faces, each once, and which one every style and fallback uses.
    let mut faces: Vec<Arc<Face>> = Vec::new();
    let mut face_of = |key: &str| {
        let face = &by_key[key];
        faces.iter().position(|known| Arc::ptr_eq(known, face)).unwrap_or_else(|| {
            faces.push(face.clone());
            faces.len() - 1
        })
    };
    let style_faces: Vec<usize> = spec.styles.iter().map(|(_, style)| face_of(&style.font)).collect();
    let fallback: Vec<usize> = spec.fallback.iter().map(|key| face_of(key)).collect();
    let maps: Vec<Charmap> = faces
        .iter()
        .map(|face| FontRef::from_index(face.font.data.data(), face.font.index).map(|font| font.charmap()).unwrap_or_default())
        .collect();
    let mut selector =
        Selector { faces: &faces, maps: &maps, styles: &style_faces, fallback: &fallback, synthesis: Synthesis::default() };
    let settings: Vec<Settings> = spec
        .styles
        .iter()
        .map(|(_, style)| Settings {
            features: style.features.iter().map(|(tag, value)| FontFeature::new(Tag::new(tag), *value)).collect(),
            upright: [b"liga", b"clig", b"calt"].map(|tag| FontFeature::new(Tag::new(tag), 0)).to_vec(),
            variations: style.axes.iter().map(|(tag, value)| FontVariation::new(Tag::new(tag), *value as f32)).collect(),
        })
        .collect();

    let layout = Layout { vertical: spec.vertical, ..Layout::default() };
    let count = chars.len();
    let sits = if spec.vertical { vec![Sits::Along; count] } else { Vec::new() };
    let mut builder = Builder { spec, chars, bytes, style_of, sits, layout, top: 0.0 };
    let mut start = 0;
    loop {
        let end = (start..count).find(|&at| is_line_break(builder.chars[at])).unwrap_or(count);
        if start == end {
            builder.empty_line(start);
        } else {
            builder.paragraph(&text, start..end, &settings, &mut selector, tools);
        }
        if end == count {
            break;
        }
        builder.top += spec.space;
        let pair = builder.chars[end] == '\r' && builder.chars.get(end + 1) == Some(&'\n');
        start = end + if pair { 2 } else { 1 };
    }
    builder.finish()
}

impl Builder<'_> {
    fn style(&self, at: usize) -> &Style {
        &self.spec.styles[usize::from(self.style_of[at])].1
    }

    fn sits(&self, at: usize) -> Sits {
        self.sits.get(at).copied().unwrap_or(Sits::Along)
    }

    /// The scale of a character along its line: of its height where it stands upright in a column.
    fn stretch(&self, at: usize) -> f64 {
        if self.sits(at) == Sits::Along { self.style(at).scale_x } else { self.style(at).scale_y }
    }

    /// The space the style puts after a character.
    fn tracking(&self, at: usize) -> f64 {
        let style = self.style(at);
        style.tracking / 1000.0 * style.size * self.stretch(at)
    }

    /// Adds a line below the last one; the caller fills in its clusters.
    fn push_line(&mut self, start: usize, end: usize, size: f64) -> usize {
        let height = self.spec.leading * size;
        let clusters = self.layout.clusters.len();
        self.layout.lines.push(Line {
            start,
            end,
            clusters: clusters..clusters,
            visual: Vec::new(),
            width: 0.0,
            top: self.top,
            height,
            // The em box sits in the middle of the line.
            baseline: self.top + height / 2.0 + (EM_ASCENT - 0.5) * size,
            size,
            rtl: false,
            unit: None,
        });
        self.top += height;
        self.layout.lines.len() - 1
    }

    /// An empty line is as high as the text its line break is styled as.
    fn empty_line(&mut self, at: usize) {
        let size = match (at < self.chars.len(), at > 0) {
            (true, _) => self.style(at).size,
            (false, true) => self.style(at - 1).size,
            (false, false) => self.spec.base.size,
        };
        self.push_line(at, at, size);
    }

    fn paragraph(&mut self, text: &str, range: Range<usize>, settings: &[Settings], selector: &mut Selector, tools: &mut Tools) {
        let text = &text[self.bytes[range.start]..self.bytes[range.end]];
        let Tools { analyzer, analysis, shaper, shaped, reshaper, reshaped, columns } = tools;
        let (line_break, rule) = break_rules(self.spec.kinsoku);
        // Breaks beside full-width punctuation follow the CSS levels only for Chinese or Japanese.
        let chinese = Language::parse("zh").ok();
        let config = LineBreakConfig { line_break, language: chinese, ..LineBreakConfig::default() };
        analyzer.analyze(
            text,
            &AnalysisOptions {
                line_break: &[(0..text.len(), config)],
                line_break_override: Some(&rule),
                ..AnalysisOptions::default()
            },
            analysis,
            &AnalysisDataSources::default(),
        );
        if self.spec.vertical {
            let combine = |style: u16| self.spec.styles[usize::from(style)].1.combine;
            let styles = &self.style_of[range.clone()];
            let sits = vertical::sits(&self.chars[range.clone()], analysis.char_info(), styles, combine, self.spec.combine);
            self.sits[range.clone()].copy_from_slice(&sits);
        }
        let styles = &self.style_of[range.clone()];
        let sits = self.sits.get(range.clone()).unwrap_or_default();
        let long = if self.spec.vertical { vertical::long_marks(&self.chars[range.clone()]) } else { Vec::new() };
        let parts = |end: usize| {
            let turns = !sits.is_empty() && (sits[end] != sits[end - 1] || long[end] != long[end - 1]);
            styles[end] != styles[end - 1] || turns
        };
        let items = (1..=styles.len()).filter(|&end| end == styles.len() || parts(end)).map(|end| {
            let index = usize::from(styles[end - 1]);
            let upright = sits.get(end - 1).is_some_and(|&sits| sits != Sits::Along);
            Item {
                char_end: end as u32,
                options: ShapeOptions {
                    font_size: 1.0,
                    point_size: self.spec.styles[index].1.size as f32,
                    language: if long.get(end - 1) == Some(&true) { chinese } else { None },
                    features: if upright { &settings[index].upright } else { &settings[index].features },
                    variations: &settings[index].variations,
                },
            }
        });
        shaper.shape_text(text, analysis, styles, items, &mut *selector, false, shaped);
        reshaper.clear();
        reshaped.clear();

        let cells = if self.spec.vertical {
            let paragraph = Paragraph { text, chars: &self.chars[range.clone()], info: analysis.char_info(), sits, shaped };
            columns.cells(&paragraph, |at| Wishes::of(self.style(range.start + at)), |run| selector.map_of(shaped, run))
        } else {
            Cells::default()
        };
        let pieces = self.pieces(range.start, shaped, &cells);
        let mut first = 0;
        while first < pieces.len() {
            let last = self.break_after(&pieces, first);
            let chars = pieces[first].start..pieces[last - 1].end;
            // Glyphs at a line's ends may differ from those inside the paragraph: no ligature and
            // no kern reaches over the break.
            let start = reshaper.measure_start(text, shaped, chars.start, None).0;
            let end = reshaper.measure_end(text, shaped, chars.end, None);
            let pending = reshaper.line(text, shaped, &start, &end);
            let line = reshaper.push_line(text, shaped, &pending, reshaped);
            let mut slices: Vec<(ShapedSlice, &ShapedRun)> = Vec::new();
            if let Some(run) = line.start_run() {
                slices.push((reshaped.run_slice(shaped, run), reshaped.run(run).shaped_run()));
            }
            let kept = line.source_shaped_clusters_range();
            for (index, run) in shaped.runs().iter().enumerate() {
                let from = run.shaped_clusters_range.start.max(kept.start);
                let to = run.shaped_clusters_range.end.min(kept.end);
                if from < to {
                    slices.push((shaped.run_slice(index as u32).narrow(from..to), run));
                }
            }
            if let Some(run) = line.end_run() {
                slices.push((reshaped.run_slice(shaped, run), reshaped.run(run).shaped_run()));
            }
            let base = analysis.paragraph_level();
            let justify = self.spec.justify && last < pieces.len();
            self.line(range.start, chars, &slices, shaped, selector, &cells, base, justify);
            first = last;
        }
    }

    fn pieces(&self, offset: usize, shaped: &ShapedText, cells: &Cells) -> Vec<Piece> {
        let mut pieces: Vec<Piece> = Vec::with_capacity(shaped.characters().len());
        for (index, run) in shaped.runs().iter().enumerate() {
            let cursive = run.script.is_cursive();
            for atom in shaped.run_slice(index as u32).atoms_start() {
                let chars = atom.char_range();
                let at = offset + chars.start as usize;
                let (first, style) = (self.chars[at], self.style(at));
                if self.sits(at) != Sits::Along {
                    for cell in chars.clone().filter_map(|start| cells.at(start as usize)) {
                        pieces.push(Piece {
                            start: cell.chars.start as u32,
                            end: cell.chars.end as u32,
                            advance: cell.advance * style.size * style.scale_y,
                            gap: self.tracking(at),
                            can_break_before: cell.chars.start == chars.start as usize && atom.is_soft_wrap_opportunity_before(),
                            hangs: hangs(first),
                        });
                    }
                    continue;
                }
                pieces.push(Piece {
                    start: chars.start,
                    end: chars.end,
                    advance: advance_of(&atom, first) * style.size * style.scale_x,
                    gap: if cursive && !first.is_whitespace() { 0.0 } else { self.tracking(at) },
                    can_break_before: atom.is_soft_wrap_opportunity_before(),
                    hangs: hangs(first),
                });
            }
        }
        if self.spec.squeeze {
            for index in 1..pieces.len() {
                let [a, b] = &mut pieces[index - 1..=index] else { continue };
                let (a_at, b_at) = (offset + a.start as usize, offset + b.start as usize);
                if self.squeezes(a_at, b_at) {
                    let em = |at: usize| self.style(at).size * self.stretch(at);
                    if a.advance >= FULL_WIDTH * em(a_at) && b.advance >= FULL_WIDTH * em(b_at) {
                        a.gap -= 0.5 * em(a_at).min(em(b_at));
                    }
                }
            }
        }
        pieces
    }

    /// Where the line that starts with piece `first` ends (exclusive).
    fn break_after(&self, pieces: &[Piece], first: usize) -> usize {
        let Some(width) = self.spec.wrap else { return pieces.len() };
        let mut x = if first == 0 { self.spec.indent } else { 0.0 };
        let mut opportunity = None;
        for (index, piece) in pieces.iter().enumerate().skip(first) {
            if index > first {
                if piece.can_break_before {
                    opportunity = Some(index);
                }
                if !piece.hangs && x + piece.advance > width + SLACK {
                    // A word wider than the box is cut where it stops fitting.
                    return opportunity.unwrap_or(index);
                }
            }
            x += piece.advance + piece.gap;
        }
        pieces.len()
    }

    /// Builds the clusters of one line from its shaped slices.
    #[allow(clippy::too_many_arguments)]
    fn line(
        &mut self,
        offset: usize,
        chars: Range<u32>,
        slices: &[(ShapedSlice, &ShapedRun)],
        shaped: &ShapedText,
        selector: &Selector,
        cells: &Cells,
        base: BidiLevel,
        justify: bool,
    ) {
        let (start, end) = (offset + chars.start as usize, offset + chars.end as usize);
        let size = (start..end).map(|at| self.style(at).size).fold(0.0, f64::max);
        let line = self.push_line(start, end, size);
        let first = self.layout.clusters.len();
        let mut levels: Vec<BidiLevel> = Vec::new();
        for (slice, run) in slices {
            let coords = shaped.normalized_coords()[run.normalized_coords_range.clone()].iter().map(|coord| coord.to_bits());
            let source = GlyphSource::new(&shaped.fonts()[run.font_index].font, coords.collect());
            let map = selector.map_of(shaped, run);
            for atom in slice.atoms_start() {
                if self.sits(offset + atom.char_range().start as usize) != Sits::Along {
                    for cell in atom.char_range().filter_map(|start| cells.at(start as usize)) {
                        self.cell(offset, cell, run, map, line);
                        levels.push(run.bidi_level);
                    }
                    continue;
                }
                self.cluster(offset, &atom, run, &source, map, line);
                levels.push(run.bidi_level);
            }
        }
        let count = self.layout.clusters.len() - first;

        // UAX #9 L1: the spaces at the end of a line go where the paragraph ends.
        let mut visible = count;
        while visible > 0 && hangs(self.chars[self.layout.clusters[first + visible - 1].start]) {
            visible -= 1;
            levels[visible] = base;
            let cluster = &mut self.layout.clusters[first + visible];
            cluster.rtl = base.is_rtl();
            cluster.hangs = true;
        }
        let visual: Vec<usize> = visual_order(&levels).into_iter().map(|index| first + index).collect();
        let indent = if chars.start == 0 { self.spec.indent } else { 0.0 };
        self.place_line(line, visual, justify, indent, base.is_rtl());
        self.layout.lines[line].rtl = base.is_rtl();
        self.layout.lines[line].clusters = first..first + count;
    }

    fn cluster(&mut self, offset: usize, atom: &Atom, run: &ShapedRun, source: &GlyphSource, map: Option<&Charmap>, line: usize) {
        let chars = atom.char_range();
        let (start, end) = (offset + chars.start as usize, offset + chars.end as usize);
        let first = self.chars[start];
        let style = self.style(start);
        let scale = (style.size * style.scale_x, style.size * style.scale_y);
        let rtl = run.bidi_level.is_rtl();
        let vertical = self.spec.vertical;
        let mut glyphs = Vec::new();
        let mut missing = false;
        if !first.is_control() && scale.0 > 0.0 && scale.1 > 0.0 {
            let slice = atom.slice();
            let mut pen = 0.0;
            let mut draw = |index: u32| {
                for glyph in slice.shaped_cluster_glyphs(index) {
                    // `.notdef` for a space would put a box where nothing should be.
                    let lacking = glyph.id == 0;
                    missing |= lacking && !first.is_whitespace();
                    if !(lacking && first.is_whitespace()) {
                        let shape = source.glyph(glyph.id);
                        if shape.ink.is_some() {
                            let (x, y) = (pen + f64::from(glyph.x), f64::from(glyph.y));
                            let (x, y) = (x * scale.0, y * scale.1 - style.baseline);
                            // On its side, what was above the baseline is to the right of it.
                            let (x, y) = if vertical { (-y - CENTER * scale.1, x) } else { (x, y) };
                            glyphs.push(PlacedGlyph { glyph: shape, x, y, scale, turned: vertical });
                        }
                    }
                    pen += f64::from(glyph.advance);
                }
            };
            let clusters = atom.shaped_clusters_range();
            if rtl { clusters.rev().for_each(&mut draw) } else { clusters.for_each(&mut draw) }
        }
        let cluster = Cluster {
            start,
            end,
            line,
            char_unit: 0,
            solid_unit: None,
            word: None,
            x: 0.0,
            w: 0.0,
            origin: 0.0,
            advance: advance_of(atom, first) * scale.0,
            rtl,
            size: style.size,
            stretch: style.scale_x,
            rise: style.baseline,
            sits: Sits::Along,
            stops: Vec::new(),
            joined: run.script.is_cursive() && !first.is_whitespace(),
            hangs: false,
            graphemes: atom.graphemes_start().count().max(1) as u32,
            glyphs: self.layout.glyphs.len()..self.layout.glyphs.len() + glyphs.len(),
        };
        self.layout.glyphs.extend(glyphs);
        self.layout.clusters.push(cluster);
        if missing {
            self.report_missing(start..end, map);
        }
    }

    /// A cluster that stands upright in its column.
    fn cell(&mut self, offset: usize, cell: &vertical::Cell, run: &ShapedRun, map: Option<&Charmap>, line: usize) {
        let (start, end) = (offset + cell.chars.start, offset + cell.chars.end);
        let style = self.style(start);
        let (wide, high) = (style.size * style.scale_x, style.size * style.scale_y);
        let mut glyphs = Vec::new();
        if wide > 0.0 && high > 0.0 {
            glyphs.extend(cell.glyphs.iter().map(|placed| PlacedGlyph {
                glyph: placed.glyph.clone(),
                x: placed.x * wide + style.baseline,
                y: placed.y * high,
                // Lying on its side, a glyph is as wide as its place is high.
                scale: if placed.turned { (high, wide) } else { (wide * placed.squash, high) },
                turned: placed.turned,
            }));
        }
        let cluster = Cluster {
            start,
            end,
            line,
            char_unit: 0,
            solid_unit: None,
            word: None,
            x: 0.0,
            w: 0.0,
            origin: 0.0,
            advance: cell.advance * high,
            rtl: run.bidi_level.is_rtl(),
            size: style.size,
            stretch: style.scale_y,
            rise: style.baseline,
            sits: self.sits(start),
            stops: cell.stops.iter().map(|stop| stop * wide + style.baseline).collect(),
            joined: false,
            hangs: false,
            // Characters in one cell come and go as one.
            graphemes: 1,
            glyphs: self.layout.glyphs.len()..self.layout.glyphs.len() + glyphs.len(),
        };
        self.layout.glyphs.extend(glyphs);
        self.layout.clusters.push(cluster);
        if cell.missing {
            self.report_missing(start..end, map);
        }
    }

    fn report_missing(&mut self, range: Range<usize>, map: Option<&Charmap>) {
        let lacking = |ch: &char| map.is_none_or(|map| map.map(*ch).is_none());
        let mut named: Vec<char> = self.chars[range.clone()].iter().copied().filter(lacking).collect();
        if named.is_empty() {
            named.push(self.chars[range.start]);
        }
        for ch in named {
            if !self.layout.missing.contains(&ch) {
                self.layout.missing.push(ch);
            }
        }
    }

    /// The space between two clusters that stand next to each other on a line, `a` on the left.
    fn gap(&self, a: usize, b: usize) -> f64 {
        let (left, right) = (&self.layout.clusters[a], &self.layout.clusters[b]);
        if left.hangs || right.hangs {
            return 0.0;
        }
        let mut gap = 0.0;
        if !(left.joined && right.joined) {
            // Tracking is what stands after a cluster, in its own direction.
            let owner = if left.rtl && right.rtl { right } else { left };
            gap += self.tracking(owner.start);
        }
        if self.spec.squeeze && b == a + 1 && !left.rtl && !right.rtl {
            gap -= self.squeeze(left, right);
        }
        gap
    }

    /// Whether the first of two neighbours loses half an em to the second. In a column, colons and
    /// the like keep their whole cell.
    fn squeezes(&self, a: usize, b: usize) -> bool {
        let (a, b) = (self.chars[a], self.chars[b]);
        squeezes(a, b) && !(self.spec.vertical && vertical::keeps_its_cell(a) && !opens(b))
    }

    /// How far `b` moves into the blank half of its full-width neighbour `a`: half an em, or
    /// nothing when either is not full-width or their ink would collide.
    fn squeeze(&self, a: &Cluster, b: &Cluster) -> f64 {
        if !self.squeezes(a.start, b.start) {
            return 0.0;
        }
        let em = |cluster: &Cluster| cluster.size * cluster.stretch;
        if a.advance < FULL_WIDTH * em(a) || b.advance < FULL_WIDTH * em(b) {
            return 0.0;
        }
        let half = 0.5 * em(a).min(em(b));
        let edges = |cluster: &Cluster| {
            let inks = self.layout.glyphs[cluster.glyphs.clone()].iter().filter_map(|placed| {
                let ink = placed.glyph.ink?;
                if self.spec.vertical {
                    let ink = placed.matrix(Affine::IDENTITY).transform_rect_bbox(ink);
                    return Some((ink.y0, ink.y1));
                }
                Some((placed.x + ink.x0 * placed.scale.0, placed.x + ink.x1 * placed.scale.0))
            });
            inks.reduce(|all, one| (all.0.min(one.0), all.1.max(one.1)))
        };
        match (edges(a), edges(b)) {
            (Some(left), Some(right)) if a.advance - half + right.0 - left.1 < -0.02 * em(a) => 0.0,
            _ => half,
        }
    }

    /// Puts the clusters of a line next to each other from left to right, with the spaces that
    /// hang at its end outside 0..width.
    fn place_line(&mut self, line: usize, visual: Vec<usize>, justify: bool, indent: f64, rtl: bool) {
        // One gap after each cluster but the last, in visual order.
        let mut gaps: Vec<f64> = visual.windows(2).map(|pair| self.gap(pair[0], pair[1])).collect();
        let clusters = &self.layout.clusters;
        if let (true, Some(width)) = (justify, self.spec.wrap) {
            let advances: f64 = visual.iter().map(|&index| &clusters[index]).filter(|one| !one.hangs).map(|one| one.advance).sum();
            let total = indent + advances + gaps.iter().sum::<f64>();
            let stretches: Vec<usize> = (0..gaps.len()).filter(|&at| self.stretches(visual[at], visual[at + 1])).collect();
            if total < width && !stretches.is_empty() {
                let each = (width - total) / stretches.len() as f64;
                for at in stretches {
                    gaps[at] += each;
                }
            }
        }

        let clusters = &mut self.layout.clusters;
        let mut x = 0.0;
        for (at, &index) in visual.iter().enumerate() {
            // A gap belongs to the cluster whose end faces it.
            let before = (at > 0 && clusters[index].rtl && clusters[visual[at - 1]].rtl).then(|| gaps[at - 1]);
            let after = visual.get(at + 1).filter(|&&next| !(clusters[index].rtl && clusters[next].rtl)).map(|_| gaps[at]);
            let cluster = &mut clusters[index];
            cluster.x = x;
            cluster.origin = x + before.unwrap_or(0.0);
            x = cluster.origin + cluster.advance + after.unwrap_or(0.0);
            cluster.w = x - cluster.x;
        }
        let edges = visual.iter().map(|&index| &clusters[index]).filter(|cluster| !cluster.hangs);
        let edges = edges.fold(None, |edges: Option<(f64, f64)>, cluster| {
            Some((edges.map_or(cluster.x, |(left, _)| left), cluster.x + cluster.w))
        });
        let (left, right) = edges.unwrap_or((0.0, 0.0));
        for &index in &visual {
            let shift = if rtl { 0.0 } else { indent } - left;
            clusters[index].x += shift;
            clusters[index].origin += shift;
        }
        self.layout.lines[line].width = (right - left + indent).max(0.0);
        self.layout.lines[line].visual = visual;
    }

    /// Whether justification may widen the gap between neighbours: beside a space, or beside a
    /// CJK character.
    fn stretches(&self, a: usize, b: usize) -> bool {
        let (left, right) = (&self.layout.clusters[a], &self.layout.clusters[b]);
        if left.hangs || right.hangs {
            return false;
        }
        let (a, b) = (self.chars[left.start], self.chars[right.start]);
        let (a, b) = if left.rtl && right.rtl { (b, a) } else { (a, b) };
        let combined = left.sits == Sits::Combined || right.sits == Sits::Combined;
        a.is_whitespace() || !b.is_whitespace() && (is_cjk(a) || is_cjk(b) || combined)
    }

    /// Numbers the units the animators count, in the order of the text.
    fn finish(mut self) -> Layout {
        let layout = &mut self.layout;
        layout.height = self.top;
        let (mut after_space, mut previous) = (true, usize::MAX);
        for cluster in &mut layout.clusters {
            let line = &mut layout.lines[cluster.line];
            if line.unit.is_none() {
                line.unit = Some(layout.text_lines);
                layout.text_lines += 1;
            }
            // Graphemes joined in a ligature still count one by one.
            cluster.char_unit = layout.chars;
            layout.chars += cluster.graphemes;
            let space = self.chars[cluster.start].is_whitespace();
            if !space {
                cluster.solid_unit = Some(layout.solid_chars);
                layout.solid_chars += cluster.graphemes;
                if after_space || cluster.line != previous {
                    layout.words += 1;
                }
                cluster.word = Some(layout.words - 1);
            }
            (after_space, previous) = (space, cluster.line);
        }
        self.layout
    }
}

/// An atom's advance in ems. A tab is one em wide, other control characters have no width.
fn advance_of(atom: &Atom, first: char) -> f64 {
    match first {
        '\t' => 1.0,
        _ if first.is_control() => 0.0,
        _ => f64::from(atom.advance()),
    }
}

/// UAX #9 L2: from the highest level down to the lowest odd one, reverse every run at or above it.
fn visual_order(levels: &[BidiLevel]) -> Vec<usize> {
    let mut order: Vec<usize> = (0..levels.len()).collect();
    let level_of = |index: usize| levels[index].to_u8();
    let highest = order.iter().map(|&index| level_of(index)).max().unwrap_or(0);
    let Some(lowest) = order.iter().map(|&index| level_of(index)).filter(|level| level % 2 == 1).min() else { return order };
    for level in (lowest..=highest).rev() {
        let mut at = 0;
        while at < order.len() {
            let run = order[at..].iter().take_while(|&&index| level_of(index) >= level).count();
            order[at..at + run].reverse();
            at += run.max(1);
        }
    }
    order
}
