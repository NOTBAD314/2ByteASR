//! Vertical setting (`vertical-rl`): which characters stand upright in a column, which lie along it,
//! and the glyphs of those that stand.
//!
//! Unicode's Vertical_Orientation (UAX #50) decides. What it rotates is shaped as in a horizontal
//! line and turned a quarter to the right by `layout`. What stands is shaped here, top to bottom,
//! because the other way would miss the font's vertical forms (`vert`) and its vertical metrics.
//! Digits that share one cell (纵中横) are shaped here too, from left to right.
//!
//! Everything in here is in ems: `x` from the centre line of the column, `y` from the top of the
//! cell, down.

use std::ops::Range;
use std::sync::Arc;

use harfrust::font::Variation;
use harfrust::{Buffer, ClusterLevel, Direction, Feature, Font, FontFuncs, GlyphId, Script, ShapeOptions, ShaperFont, Tag};
use icu_properties::props::VerticalOrientation;
use icu_properties::CodePointMapData;
use linebender_resource_handle::FontData;
use parley_engine::{CharInfo, ShapedRun, ShapedText};
use skrifa::charmap::Charmap;
use skrifa::raw::TableProvider;
use skrifa::FontRef;

use crate::fonts::{Glyph, GlyphSource};
use crate::frame::Style;
use crate::layout::{is_cjk, opens, CENTER};

/// How a character stands in its line.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Sits {
    /// On the baseline, one after the other: horizontal text, and what a column turns on its side.
    Along,
    Upright,
    /// Side by side with its neighbours in one upright cell.
    Combined,
}

/// Most characters one cell takes. More would be squashed beyond reading.
const MAX_COMBINED: usize = 8;

/// The cells of one paragraph.
#[derive(Default)]
pub(crate) struct Cells {
    cells: Vec<Cell>,
    /// For every character of a vertical paragraph, 1 + the cell that starts there.
    starts: Vec<u32>,
}

/// One cluster that stands upright.
pub(crate) struct Cell {
    /// Code points in the paragraph.
    pub chars: Range<usize>,
    /// Down the column.
    pub advance: f64,
    pub glyphs: Vec<CellGlyph>,
    /// A combined cell: where its characters start and where the last one ends, across the column.
    pub stops: Vec<f64>,
    pub missing: bool,
}

pub(crate) struct CellGlyph {
    pub glyph: Arc<Glyph>,
    pub x: f64,
    pub y: f64,
    /// Turned a quarter to the right, because the font has no vertical form of it.
    pub turned: bool,
    /// How much of its width is left in a combined cell.
    pub squash: f64,
}

impl Cells {
    pub fn at(&self, start: usize) -> Option<&Cell> {
        self.cells.get((*self.starts.get(start)?).checked_sub(1)? as usize)
    }
}

// ---- Which way up ----------------------------------------------------------------------------

/// The marks a Simplified Chinese font draws in the lower left corner, and a column wants in the
/// upper right.
fn is_stop(ch: char) -> bool {
    "，。、．".contains(ch)
}

/// Marks that take a whole cell in a column (clreq 6.3.2.1): nothing after them moves into it.
/// Where a font has no vertical form of them they stay upright, as Chinese sets them, though
/// UAX #50 would turn the colon and the semicolon.
pub(crate) fn keeps_its_cell(ch: char) -> bool {
    "：；！？".contains(ch)
}

fn is_curly(ch: char) -> bool {
    "“”‘’".contains(ch)
}

fn is_western(ch: char) -> bool {
    ch.is_alphanumeric() && !is_cjk(ch)
}

/// How every character of a paragraph stands. `combine` is what a style says about 纵中横; `digits` the
/// longest number that is set so where the style says nothing.
pub(crate) fn sits(chars: &[char], info: &[CharInfo], style_of: &[u16], combine: impl Fn(u16) -> Option<bool>, digits: usize) -> Vec<Sits> {
    let orientation = CodePointMapData::<VerticalOrientation>::new();
    let mut sits: Vec<Sits> = Vec::with_capacity(chars.len());
    for (at, &ch) in chars.iter().enumerate() {
        // A mark stands as the letter it belongs to.
        if at > 0 && !info[at].is_grapheme_start() {
            sits.push(sits[at - 1]);
            continue;
        }
        let quoted = if opens(ch) { chars.get(at + 1) } else { at.checked_sub(1).map(|before| &chars[before]) };
        // Chinese fonts have corner brackets as the vertical form of curly quotes, which is what
        // clreq 5.2 asks for; around Western words the quotes turn with the words.
        let upright = if is_curly(ch) {
            quoted.is_some_and(|&ch| !is_western(ch))
        } else {
            orientation.get(ch) != VerticalOrientation::Rotated
        };
        sits.push(if upright && !ch.is_control() { Sits::Upright } else { Sits::Along });
    }
        let mut at = 0;
    while at < chars.len() {
        let same = |next: usize| style_of[next] == style_of[at];
        let length = match combine(style_of[at]) {
            Some(true) => {
                let length = (at..chars.len()).take_while(|&next| same(next)).count();
                let drawn = chars[at..at + length].iter().any(|ch| !ch.is_whitespace());
                let whole = chars.get(at + length).is_none() || info[at + length].is_grapheme_start();
                let fits = length <= MAX_COMBINED && drawn && whole && info[at].is_grapheme_start();
                if fits {
                    sits[at..at + length].fill(Sits::Combined);
                }
                length
            }
            None if chars[at].is_ascii_digit() => {
                let length = chars[at..].iter().take_while(|ch| ch.is_ascii_digit()).count();
                let plain = (at..at + length).all(|next| same(next) && info[next].is_grapheme_start());
                let whole = chars.get(at + length).is_none() || info[at + length].is_grapheme_start();
                if length <= digits && plain && whole && stands_alone(chars, at..at + length) {
                    sits[at..at + length].fill(Sits::Combined);
                }
                length
            }
            _ => 1,
        };
        at += length.max(1);
    }
    sits
}

/// Which dashes and ellipses are Chinese ones, two cells long together: all but those of Western
/// words. Many fonts draw them shorter unless they are told the language.
pub(crate) fn long_marks(chars: &[char]) -> Vec<bool> {
    let mut long = vec![false; chars.len()];
    let mut at = 0_usize;
    for part in chars.chunk_by(|a, b| "—…".contains(*a) == "—…".contains(*b)) {
        let sides = [at.checked_sub(1), Some(at + part.len())].map(|side| side.and_then(|side| chars.get(side)));
        let western = sides.iter().flatten().any(|&&ch| is_western(ch));
        let chinese = sides.iter().flatten().any(|&&ch| !is_western(ch) && !ch.is_whitespace());
        long[at..at + part.len()].fill("—…".contains(part[0]) && (chinese || !western));
        at += part.len();
    }
    long
}

/// Whether a number is no part of something longer that runs along the column: 12 in 「12月」 is
/// none, in "3.12", "A12" or "12%" it is.
fn stands_alone(chars: &[char], number: Range<usize>) -> bool {
    let joins = |side: Option<&char>, beyond: Option<&char>| {
        side.is_some_and(|&side| {
            is_western(side)
                || "%‰°$¥€£#+-−±=*/~_@&<>^|\\'\"′″".contains(side)
                || ".,:".contains(side) && beyond.is_some_and(|&beyond| is_western(beyond))
        })
    };
    let before = |steps: usize| number.start.checked_sub(steps).map(|at| &chars[at]);
    !joins(before(1), before(2)) && !joins(chars.get(number.end), chars.get(number.end + 1))
}

// ---- Shaping ---------------------------------------------------------------------------------

/// Scratch space, with the fonts used last.
#[derive(Default)]
pub(crate) struct Columns {
    buffer: Option<Buffer>,
    fonts: Vec<(FontKey, Font)>,
}

#[derive(PartialEq)]
struct FontKey {
    blob: u64,
    index: u32,
    axes: Vec<([u8; 4], u64)>,
}

const MAX_FONTS: usize = 16;

/// A glyph as it was shaped, in ems, y up.
struct Out {
    /// Character of the paragraph.
    cluster: usize,
    id: u32,
    advance: f64,
    x: f64,
    y: f64,
}

/// The cells of a font without vertical metrics: each as high as a Chinese character of it is
/// wide, but at least an em, around the middle of such a character.
struct Square {
    advance: i32,
    middle: i32,
}

impl Square {
    fn of(data: &FontRef, font: &ShaperFont) -> Self {
        let upem = i32::from(font.units_per_em());
        let sample = sample_of(font);
        let width = sample.map_or(0, |glyph| font.glyph_h_advance(glyph));
        let (above, below) =
            data.os2().map_or((0, 0), |table| (i32::from(table.s_typo_ascender()), i32::from(table.s_typo_descender())));
        // The proportions most CJK fonts give their em box.
        let boxed = (above - below - upem).abs() * 100 <= upem;
        let drawn = sample.and_then(|glyph| font.glyph_extents(glyph)).filter(|ink| ink.height != 0);
        let middle = match drawn {
            _ if boxed => (above + below) / 2,
            Some(ink) => ink.y_bearing + ink.height / 2,
            None => (CENTER * f64::from(upem)) as i32,
        };
        Self { advance: width.clamp(upem, upem + upem / 4), middle }
    }
}

impl FontFuncs for Square {
    fn glyph_v_advance(&self, _: &ShaperFont, _: GlyphId) -> i32 {
        -self.advance
    }

    fn glyph_v_origin(&self, font: &ShaperFont, glyph: GlyphId) -> (i32, i32) {
        (font.default_glyph_h_advance(glyph) / 2, self.middle + self.advance / 2)
    }
}

/// A character that fills its em box, to measure a font by.
fn sample_of(font: &ShaperFont) -> Option<GlyphId> {
    "国口田一".chars().find_map(|ch| font.nominal_glyph(ch.into()))
}

/// What one style asks of the shaper.
pub(crate) struct Wishes<'a> {
    pub axes: &'a [([u8; 4], f64)],
    pub features: &'a [([u8; 4], u16)],
}

impl<'a> Wishes<'a> {
    pub fn of(style: &'a Style) -> Self {
        Self { axes: &style.axes, features: &style.features }
    }

    fn features(&self) -> Vec<Feature> {
        self.features.iter().map(|(tag, value)| Feature::new(Tag::new(tag), u32::from(*value), ..)).collect()
    }

    fn wish(&self, tag: &[u8; 4]) -> Option<u16> {
        self.features.iter().find(|(own, _)| own == tag).map(|(_, value)| *value)
    }
}

/// A shaped paragraph, and what its upright characters are shaped from.
pub(crate) struct Paragraph<'a> {
    pub text: &'a str,
    pub chars: &'a [char],
    pub info: &'a [CharInfo],
    pub sits: &'a [Sits],
    pub shaped: &'a ShapedText,
}

impl Columns {
    /// The cells of a paragraph. `map_of` finds the character map of the font of a run.
    pub fn cells<'m>(
        &mut self,
        paragraph: &Paragraph,
        wishes: impl Fn(usize) -> Wishes<'m>,
        map_of: impl Fn(&ShapedRun) -> Option<&'m Charmap<'m>>,
    ) -> Cells {
        let mut all = Cells { cells: Vec::new(), starts: vec![0; paragraph.chars.len()] };
        let runs = paragraph.shaped.runs();
        let mut at = 0;
        while at < runs.len() {
            let chars = runs[at].characters_range.start as usize..runs[at].characters_range.end as usize;
            match paragraph.sits[chars.start] {
                Sits::Along => at += 1,
                Sits::Upright => {
                    self.upright(paragraph, &runs[at], chars.clone(), &wishes(chars.start), map_of(&runs[at]), &mut all.cells);
                    at += 1;
                }
                Sits::Combined => {
                    // One cell for all its runs: its characters may come from several fonts.
                    let unit = paragraph.shaped.characters()[chars.start].style_index;
                    let count = (runs[at..].iter())
                        .take_while(|run| {
                            let first = run.characters_range.start as usize;
                            paragraph.sits[first] == Sits::Combined && paragraph.shaped.characters()[first].style_index == unit
                        })
                        .count();
                    all.cells.push(self.combined(paragraph, &runs[at..at + count], &wishes(chars.start)));
                    at += count;
                }
            }
        }
        for (index, cell) in all.cells.iter().enumerate() {
            all.starts[cell.chars.start] = index as u32 + 1;
        }
        all
    }

    fn upright(
        &mut self,
        paragraph: &Paragraph,
        run: &ShapedRun,
        chars: Range<usize>,
        wishes: &Wishes,
        map: Option<&Charmap>,
        cells: &mut Vec<Cell>,
    ) {
        let data = &paragraph.shaped.fonts()[run.font_index].font;
        let Some(font) = self.font(data, wishes.axes) else { return };
        let Ok(tables) = FontRef::from_index(data.data.data(), data.index) else { return };
        let font = ShaperFont::new(&font);
        let has_metrics = tables.vmtx().is_ok() && tables.vhea().is_ok_and(|table| table.number_of_long_ver_metrics() > 0);
        let square = (!has_metrics).then(|| Square::of(&tables, &font));
        let font = font.with_font_funcs(square.as_ref().map(|square| square as &dyn FontFuncs));

        // Kerning is on in a column as it is in a line, and switched off together with it. `vrt2`
        // is the older name of `vert`.
        let mut features = vec![Feature::new(Tag::new(b"vkrn"), u32::from(wishes.wish(b"kern").unwrap_or(1)), ..)];
        let offers = |tag: &[u8; 4]| {
            let list = tables.gsub().and_then(|table| table.feature_list());
            list.is_ok_and(|list| list.feature_records().iter().any(|record| record.feature_tag() == Tag::new(tag)))
        };
        if !offers(b"vert") && offers(b"vrt2") {
            features.push(Feature::new(Tag::new(b"vrt2"), 1, ..));
        }
        features.extend(wishes.features());
        let out = self.shape(&font, paragraph, run, chars.clone(), Direction::TopToBottom, &features);

        let source = glyph_source(paragraph.shaped, run, data);
        let upem = f64::from(font.units_per_em());
        let full = sample_of(&font).map_or(1.0, |glyph| f64::from(font.glyph_h_advance(glyph)) / upem);
        let mut rest = &out[..];
        let mut start = chars.start;
        while let Some(head) = rest.first() {
            let count = rest.iter().take_while(|glyph| glyph.cluster == head.cluster).count();
            let cluster = &rest[..count];
            rest = &rest[count..];
            let after = rest.first().map_or(chars.end, |glyph| glyph.cluster);
            let first = paragraph.chars[start];
            let mut cell = Cell { chars: start..after, advance: 0.0, glyphs: Vec::new(), stops: Vec::new(), missing: false };
            let nominal = map.and_then(|map| map.map(first)).map(|glyph| glyph.to_u32());
            let plain = cluster.len() == 1 && nominal == Some(cluster[0].id) && cluster[0].id != 0;
            if let (true, Some(form)) = (plain, missing_form(first)) {
                cell.advance = -cluster[0].advance;
                let id = GlyphId::new(cluster[0].id);
                let width = f64::from(font.glyph_h_advance(id)) / upem;
                // Where the middle of the cell is above the baseline of the glyph.
                let middle = -cluster[0].y - cell.advance / 2.0;
                let mut placed =
                    CellGlyph { glyph: source.glyph(cluster[0].id), x: -width / 2.0, y: -cluster[0].y, turned: false, squash: 1.0 };
                match form {
                    Form::Turn => {
                        (placed.x, placed.y, placed.turned) = (-middle, (cell.advance - width) / 2.0, true);
                    }
                    Form::TurnAlong => {
                        cell.advance = width;
                        (placed.x, placed.y, placed.turned) = (-CENTER, 0.0, true);
                    }
                    Form::Corner => {
                        if let Some(ink) = placed.glyph.ink {
                            let center = ink.center();
                            let lowest = cell.advance - (placed.y + ink.y1);
                            if placed.y + center.y > cell.advance * 0.65 {
                                // As far from the upper right corner of the character as it was
                                // from the lower edge.
                                let room = lowest.clamp(0.02, 0.15);
                                placed.x = width.max(full) / 2.0 - room - ink.x1;
                                placed.y = room - ink.y0;
                            }
                        }
                    }
                }
                cell.glyphs.push(placed);
            } else {
                let mut pen = 0.0;
                for glyph in cluster {
                    // `.notdef` for a space would put a box where nothing should be.
                    let lacking = glyph.id == 0;
                    cell.missing |= lacking && !first.is_whitespace();
                    if !(lacking && first.is_whitespace()) {
                        let shape = source.glyph(glyph.id);
                        cell.glyphs.push(CellGlyph { glyph: shape, x: glyph.x, y: pen - glyph.y, turned: false, squash: 1.0 });
                    }
                    pen -= glyph.advance;
                }
                cell.advance = pen;
            }
            cell.glyphs.retain(|placed| placed.glyph.ink.is_some());
            cells.push(cell);
            start = after;
        }
    }

    /// Characters side by side, squashed into one em if they are wider together.
    fn combined(&mut self, paragraph: &Paragraph, runs: &[ShapedRun], wishes: &Wishes) -> Cell {
        let chars = runs[0].characters_range.start as usize..runs[runs.len() - 1].characters_range.end as usize;
        let count = chars.clone().filter(|&at| paragraph.info[at].is_grapheme_start()).count();
        let mut features = wishes.features();
        let mut line = self.side_by_side(paragraph, runs, wishes, &features);
        let total = |line: &[(usize, Vec<Out>)]| line.iter().flat_map(|(_, out)| out).map(|glyph| glyph.advance).sum::<f64>();
        let narrow = match count {
            2 => Some(b"hwid"),
            3 => Some(b"twid"),
            4 => Some(b"qwid"),
            _ => None,
        };
        if let (true, Some(tag)) = (total(&line) > 1.0, narrow) {
            // Digits drawn narrow look better than digits pressed narrow.
            features.insert(0, Feature::new(Tag::new(tag), 1, ..));
            let other = self.side_by_side(paragraph, runs, wishes, &features);
            if total(&other) < total(&line) {
                line = other;
            }
        }
        let width = total(&line);
        let squash = if width > 1.0 { 1.0 / width } else { 1.0 };
        let left = -0.5 * width * squash;
        let mut cell = Cell { chars: chars.clone(), advance: 1.0, glyphs: Vec::new(), stops: Vec::new(), missing: false };
        let mut pen = 0.0;
        let mut reached: Vec<(usize, f64)> = Vec::new();
        for (run, out) in &line {
            let run = &runs[*run];
            let source = glyph_source(paragraph.shaped, run, &paragraph.shaped.fonts()[run.font_index].font);
            for glyph in out {
                if reached.last().is_none_or(|(at, _)| *at != glyph.cluster) {
                    reached.push((glyph.cluster, left + pen * squash));
                }
                let space = paragraph.chars[glyph.cluster].is_whitespace();
                cell.missing |= glyph.id == 0 && !space;
                let shape = source.glyph(glyph.id);
                if shape.ink.is_some() && !(glyph.id == 0 && space) {
                    let x = left + (pen + glyph.x) * squash;
                    cell.glyphs.push(CellGlyph { glyph: shape, x, y: 0.5 + CENTER - glyph.y, turned: false, squash });
                }
                pen += glyph.advance;
            }
        }
        // Between two clusters the characters of a ligature share its width.
        reached.sort_by_key(|(at, _)| *at);
        reached.push((chars.end, left + width * squash));
        for pair in reached.windows(2) {
            let ((from, x), (to, end)) = (pair[0], pair[1]);
            let starts = (from..to).filter(|&at| paragraph.info[at].is_grapheme_start()).count().max(1);
            cell.stops.extend((0..starts).map(|index| x + (end - x) * index as f64 / starts as f64));
        }
        cell.stops.push(left + width * squash);
        cell
    }

    fn side_by_side(&mut self, paragraph: &Paragraph, runs: &[ShapedRun], wishes: &Wishes, features: &[Feature]) -> Vec<(usize, Vec<Out>)> {
        let mut line = Vec::with_capacity(runs.len());
        for (index, run) in runs.iter().enumerate() {
            let Some(font) = self.font(&paragraph.shaped.fonts()[run.font_index].font, wishes.axes) else { continue };
            let chars = run.characters_range.start as usize..run.characters_range.end as usize;
            line.push((index, self.shape(&ShaperFont::new(&font), paragraph, run, chars, Direction::LeftToRight, features)));
        }
        line
    }

    fn shape(
        &mut self,
        font: &ShaperFont,
        paragraph: &Paragraph,
        run: &ShapedRun,
        chars: Range<usize>,
        direction: Direction,
        features: &[Feature],
    ) -> Vec<Out> {
        let buffer = self.buffer.get_or_insert_with(Buffer::new);
        buffer.clear();
        buffer.set_cluster_level(ClusterLevel::MonotoneGraphemes);
        for at in chars.clone() {
            buffer.push(paragraph.chars[at].into(), at as u32);
        }
        let byte = |at: usize| {
            let characters = paragraph.shaped.characters();
            characters.get(at).map_or(paragraph.text.len(), |character| character.text_byte_start as usize)
        };
        buffer.set_pre_context(&paragraph.text[..byte(chars.start)]);
        buffer.set_post_context(&paragraph.text[byte(chars.end)..]);
        buffer.set_direction(direction);
        buffer.set_script(Script::from_iso15924_tag(Tag::new(&run.script.to_bytes())));
        if harfrust::shape(font, buffer, ShapeOptions::new().features(features)).is_err() {
            return Vec::new();
        }
        let unit = 1.0 / f64::from(font.units_per_em().max(1));
        (buffer.glyph_infos().iter().zip(buffer.glyph_positions()))
            .map(|(info, position)| {
                let advance = if direction == Direction::TopToBottom { position.y_advance } else { position.x_advance };
                Out {
                    cluster: info.cluster as usize,
                    id: info.glyph_id,
                    advance: f64::from(advance) * unit,
                    x: f64::from(position.x_offset) * unit,
                    y: f64::from(position.y_offset) * unit,
                }
            })
            .collect()
    }

    /// The font at its place on the axes, from the ones used last.
    fn font(&mut self, data: &FontData, axes: &[([u8; 4], f64)]) -> Option<Font> {
        let key = FontKey {
            blob: data.data.id(),
            index: data.index,
            axes: axes.iter().map(|(tag, value)| (*tag, value.to_bits())).collect(),
        };
        if let Some(found) = self.fonts.iter().position(|(known, _)| *known == key) {
            let entry = self.fonts.remove(found);
            let font = entry.1.clone();
            self.fonts.push(entry);
            return Some(font);
        }
        let (source, _) = data.data.clone().into_raw_parts();
        let font = Font::new(source, data.index)?;
        let font = (font.instance_builder())
            .variations(axes.iter().map(|(tag, value)| Variation { tag: Tag::new(tag), value: *value as f32 }))
            .build();
        if self.fonts.len() >= MAX_FONTS {
            self.fonts.remove(0);
        }
        self.fonts.push((key, font.clone()));
        Some(font)
    }
}

fn glyph_source<'a>(shaped: &ShapedText, run: &ShapedRun, data: &'a FontData) -> GlyphSource<'a> {
    let range = run.normalized_coords_range.start..run.normalized_coords_range.end;
    GlyphSource::new(data, shaped.normalized_coords()[range].iter().map(|coord| coord.to_bits()).collect())
}

/// What stands in for a vertical form the font has not got.
enum Form {
    /// A quarter to the right, in the middle of its cell.
    Turn,
    /// The same, but as a piece of horizontal text with its own width.
    TurnAlong,
    /// Moved into the upper right corner.
    Corner,
}

fn missing_form(ch: char) -> Option<Form> {
    if is_stop(ch) {
        return Some(Form::Corner);
    }
    if is_curly(ch) {
        return Some(Form::TurnAlong);
    }
    let turns = CodePointMapData::<VerticalOrientation>::new().get(ch) == VerticalOrientation::TransformedRotated;
    (turns && !keeps_its_cell(ch)).then_some(Form::Turn)
}
