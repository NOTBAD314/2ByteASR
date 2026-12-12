//! WOFF and WOFF2 files to plain TrueType / OpenType files.
//!
//! Written from the W3C recommendations (WOFF File Format 1.0 and 2.0); Brotli and zlib streams
//! are read by `brotli-decompressor` and `miniz_oxide`. The output carries the same tables as the
//! original font (the glyph outlines of a WOFF2 file are re-encoded, point for point), so shaping
//! and drawing see the same font. WOFF2 collections are refused: no font we meet ships as one.

use brotli_decompressor::{Allocator, BrotliDecompressStream, BrotliResult, BrotliState, SliceWrapper, SliceWrapperMut};

/// Largest font file, packed or unpacked.
pub const MAX_FONT_BYTES: usize = 256 * 1024 * 1024;

const HEAD: [u8; 4] = *b"head";
const HHEA: [u8; 4] = *b"hhea";
const HMTX: [u8; 4] = *b"hmtx";
const GLYF: [u8; 4] = *b"glyf";
const LOCA: [u8; 4] = *b"loca";

/// The WOFF2 table directory's known tags, by index (WOFF2 section 4.1).
#[rustfmt::skip]
const KNOWN_TAGS: [&[u8; 4]; 63] = [
    b"cmap", b"head", b"hhea", b"hmtx", b"maxp", b"name", b"OS/2", b"post", b"cvt ", b"fpgm", b"glyf", b"loca",
    b"prep", b"CFF ", b"VORG", b"EBDT", b"EBLC", b"gasp", b"hdmx", b"kern", b"LTSH", b"PCLT", b"VDMX", b"vhea",
    b"vmtx", b"BASE", b"GDEF", b"GPOS", b"GSUB", b"EBSC", b"JSTF", b"MATH", b"CBDT", b"CBLC", b"COLR", b"CPAL",
    b"SVG ", b"sbix", b"acnt", b"avar", b"bdat", b"bloc", b"bsln", b"cvar", b"fdsc", b"feat", b"fmtx", b"fvar",
    b"gvar", b"hsty", b"just", b"lcar", b"mort", b"morx", b"opbd", b"prop", b"trak", b"Zapf", b"Silf", b"Glat",
    b"Gloc", b"Feat", b"Sill",
];

type Result<T> = std::result::Result<T, String>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Container {
    Sfnt,
    Woff,
    Woff2,
}

pub(crate) fn container(data: &[u8]) -> Option<Container> {
    match data.get(..4)? {
        b"\0\x01\0\0" | b"OTTO" | b"true" | b"ttcf" => Some(Container::Sfnt),
        b"wOFF" => Some(Container::Woff),
        b"wOF2" => Some(Container::Woff2),
        _ => None,
    }
}

/// The font as TTF / OTF bytes, or None when it already is one.
pub(crate) fn to_sfnt(data: &[u8]) -> Result<Option<Vec<u8>>> {
    if data.len() > MAX_FONT_BYTES {
        return Err(format!("the font has {} bytes (at most {MAX_FONT_BYTES})", data.len()));
    }
    match container(data) {
        Some(Container::Sfnt) => Ok(None),
        Some(Container::Woff) => from_woff(data).map(Some).map_err(|why| format!("broken WOFF font: {why}")),
        Some(Container::Woff2) => from_woff2(data).map(Some).map_err(|why| format!("broken WOFF2 font: {why}")),
        None => Err("not a TrueType, OpenType, WOFF or WOFF2 font".into()),
    }
}

/// Big-endian reading that fails instead of running past the end.
struct Reader<'a> {
    data: &'a [u8],
    at: usize,
}

impl<'a> Reader<'a> {
    fn new(data: &'a [u8]) -> Self {
        Self { data, at: 0 }
    }

    fn take(&mut self, count: usize) -> Result<&'a [u8]> {
        let end = self.at.checked_add(count).filter(|&end| end <= self.data.len()).ok_or("the data ends too early")?;
        let taken = &self.data[self.at..end];
        self.at = end;
        Ok(taken)
    }

    fn u8(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }

    fn u16(&mut self) -> Result<u16> {
        let b = self.take(2)?;
        Ok(u16::from_be_bytes([b[0], b[1]]))
    }

    fn u32(&mut self) -> Result<u32> {
        let b = self.take(4)?;
        Ok(u32::from_be_bytes([b[0], b[1], b[2], b[3]]))
    }

    fn tag(&mut self) -> Result<[u8; 4]> {
        let b = self.take(4)?;
        Ok([b[0], b[1], b[2], b[3]])
    }

    /// WOFF2's `255UInt16`.
    fn packed_u16(&mut self) -> Result<u16> {
        Ok(match self.u8()? {
            253 => self.u16()?,
            254 => u16::from(self.u8()?) + 506,
            255 => u16::from(self.u8()?) + 253,
            code => u16::from(code),
        })
    }

    /// WOFF2's `UIntBase128`.
    fn base128(&mut self) -> Result<u32> {
        let mut value = 0u32;
        for index in 0..5 {
            let byte = self.u8()?;
            if (index == 0 && byte == 0x80) || value & 0xFE00_0000 != 0 {
                return Err("a table length is malformed".into());
            }
            value = value << 7 | u32::from(byte & 0x7F);
            if byte & 0x80 == 0 {
                return Ok(value);
            }
        }
        Err("a table length is malformed".into())
    }
}

fn checksum(data: &[u8]) -> u32 {
    data.chunks(4).fold(0u32, |sum, chunk| {
        let mut word = [0u8; 4];
        word[..chunk.len()].copy_from_slice(chunk);
        sum.wrapping_add(u32::from_be_bytes(word))
    })
}

/// Writes an sfnt file with the given tables, its directory sorted by tag.
fn build_sfnt(flavor: u32, mut tables: Vec<([u8; 4], Vec<u8>)>) -> Result<Vec<u8>> {
    // A signature covers the original file, which this no longer is.
    tables.retain(|(tag, _)| tag != b"DSIG");
    tables.sort_by_key(|(tag, _)| *tag);
    if tables.windows(2).any(|pair| pair[0].0 == pair[1].0) {
        return Err("two tables have the same name".into());
    }
    let count = u16::try_from(tables.len()).ok().filter(|&count| count > 0).ok_or("the font has no tables")?;
    if let Some((_, head)) = tables.iter_mut().find(|(tag, _)| *tag == HEAD) {
        if head.len() < 54 {
            return Err("the head table is too short".into());
        }
        head[8..12].fill(0);
    }
    let directory = 12 + 16 * tables.len();
    let mut out = Vec::with_capacity(directory + tables.iter().map(|(_, data)| data.len() + 3).sum::<usize>());
    out.extend_from_slice(&flavor.to_be_bytes());
    let selector = 15 - count.leading_zeros() as u16;
    let range = 16u16 << selector;
    for value in [count, range, selector, (count as u32 * 16 - u32::from(range)) as u16] {
        out.extend_from_slice(&value.to_be_bytes());
    }
    let mut offset = directory;
    for (tag, data) in &tables {
        out.extend_from_slice(tag);
        let (offset_word, length) = (u32::try_from(offset), u32::try_from(data.len()));
        for word in [checksum(data), offset_word.map_err(|_| "the font is too large")?, length.map_err(|_| "the font is too large")?] {
            out.extend_from_slice(&word.to_be_bytes());
        }
        offset += data.len().next_multiple_of(4);
    }
    let mut head_at = None;
    for (tag, data) in &tables {
        if *tag == HEAD {
            head_at = Some(out.len());
        }
        out.extend_from_slice(data);
        out.resize(out.len().next_multiple_of(4), 0);
    }
    if let Some(at) = head_at {
        let adjustment = 0xB1B0_AFBAu32.wrapping_sub(checksum(&out));
        out[at + 8..at + 12].copy_from_slice(&adjustment.to_be_bytes());
    }
    Ok(out)
}

fn check_total(total: usize) -> Result<()> {
    if total > MAX_FONT_BYTES {
        return Err(format!("it unpacks to {total} bytes (at most {MAX_FONT_BYTES})"));
    }
    Ok(())
}

// ---- WOFF 1.0 --------------------------------------------------------------------------------

fn from_woff(data: &[u8]) -> Result<Vec<u8>> {
    let mut header = Reader::new(data);
    header.take(4)?;
    let flavor = header.u32()?;
    if flavor.to_be_bytes() == *b"ttcf" {
        return Err("font collections are not supported".into());
    }
    header.u32()?;
    let count = header.u16()?;
    header.take(2 + 4 + 2 + 2 + 5 * 4)?;
    let mut tables = Vec::with_capacity(usize::from(count));
    let mut total = 0usize;
    for _ in 0..count {
        let tag = header.tag()?;
        let (offset, packed, length) = (header.u32()? as usize, header.u32()? as usize, header.u32()? as usize);
        header.u32()?;
        total = total.saturating_add(length);
        check_total(total)?;
        let bytes = offset.checked_add(packed).and_then(|end| data.get(offset..end)).ok_or("a table lies outside the file")?;
        let table = if packed >= length {
            bytes[..length].to_vec()
        } else {
            miniz_oxide::inflate::decompress_to_vec_zlib_with_limit(bytes, length)
                .ok()
                .filter(|table| table.len() == length)
                .ok_or("a table does not unpack")?
        };
        tables.push((tag, table));
    }
    build_sfnt(flavor, tables)
}

// ---- WOFF 2.0 --------------------------------------------------------------------------------

/// The global allocator as `brotli-decompressor` wants it.
struct Heap;

struct Cell<T>(Box<[T]>);

impl<T> Default for Cell<T> {
    fn default() -> Self {
        Self(Box::default())
    }
}

impl<T> SliceWrapper<T> for Cell<T> {
    fn slice(&self) -> &[T] {
        &self.0
    }
}

impl<T> SliceWrapperMut<T> for Cell<T> {
    fn slice_mut(&mut self) -> &mut [T] {
        &mut self.0
    }
}

impl<T: Clone + Default> Allocator<T> for Heap {
    type AllocatedMemory = Cell<T>;

    fn alloc_cell(&mut self, len: usize) -> Cell<T> {
        Cell(vec![T::default(); len].into_boxed_slice())
    }

    fn free_cell(&mut self, _cell: Cell<T>) {}
}

/// Unpacks a Brotli stream that must give exactly `length` bytes.
fn unbrotli(packed: &[u8], length: usize) -> Result<Vec<u8>> {
    let mut out = vec![0u8; length];
    let mut state = BrotliState::new(Heap, Heap, Heap);
    let (mut available_in, mut read) = (packed.len(), 0);
    let (mut available_out, mut written, mut total) = (length, 0, 0);
    let result = BrotliDecompressStream(
        &mut available_in,
        &mut read,
        packed,
        &mut available_out,
        &mut written,
        &mut out,
        &mut total,
        &mut state,
    );
    match result {
        BrotliResult::ResultSuccess if written == length => Ok(out),
        _ => Err("the data does not unpack".into()),
    }
}

struct Entry {
    tag: [u8; 4],
    transform: u8,
    /// Bytes in the unpacked stream.
    stored: usize,
}

impl Entry {
    /// glyf and loca are transformed unless marked with version 3; every other table only when
    /// marked with a version.
    fn transformed(&self) -> bool {
        if self.tag == GLYF || self.tag == LOCA { self.transform != 3 } else { self.transform != 0 }
    }
}

fn from_woff2(data: &[u8]) -> Result<Vec<u8>> {
    let mut header = Reader::new(data);
    header.take(4)?;
    let flavor = header.u32()?;
    if flavor.to_be_bytes() == *b"ttcf" {
        return Err("font collections are not supported".into());
    }
    header.u32()?;
    let count = header.u16()?;
    header.take(2 + 4)?;
    let packed = header.u32()? as usize;
    header.take(2 + 2 + 5 * 4)?;
    let mut entries = Vec::with_capacity(usize::from(count));
    let mut total = 0usize;
    for _ in 0..count {
        let flags = header.u8()?;
        let tag = match flags & 0x3F {
            63 => header.tag()?,
            index => *KNOWN_TAGS[usize::from(index)],
        };
        let mut entry = Entry { tag, transform: flags >> 6, stored: header.base128()? as usize };
        if entry.transformed() {
            entry.stored = header.base128()? as usize;
            if entry.tag == LOCA && entry.stored != 0 {
                return Err("the loca table should be empty".into());
            }
        }
        total = total.saturating_add(entry.stored);
        check_total(total)?;
        entries.push(entry);
    }
    let stream = unbrotli(header.take(packed)?, total)?;

    let mut source = Reader::new(&stream);
    let mut tables: Vec<([u8; 4], Vec<u8>)> = Vec::with_capacity(entries.len());
    let mut glyphs = None;
    let mut hmtx = None;
    for entry in &entries {
        let bytes = source.take(entry.stored)?;
        match (entry.tag, entry.transformed()) {
            (GLYF, true) => glyphs = Some(rebuild_glyphs(bytes)?),
            (LOCA, true) => {}
            (HMTX, true) if entry.transform == 1 => hmtx = Some(bytes),
            (_, true) => return Err("a table is packed in an unknown way".into()),
            (tag, false) => tables.push((tag, bytes.to_vec())),
        }
    }
    if let Some(glyphs) = &glyphs {
        if let Some((_, head)) = tables.iter_mut().find(|(tag, _)| *tag == HEAD) {
            if let Some(format) = head.get_mut(50..52) {
                format.copy_from_slice(&u16::from(glyphs.long_offsets).to_be_bytes());
            }
        }
    }
    if let Some(packed) = hmtx {
        let glyphs = glyphs.as_ref().ok_or("the hmtx table needs the glyphs")?;
        let metrics = (tables.iter().find(|(tag, _)| *tag == HHEA))
            .and_then(|(_, hhea)| hhea.get(34..36))
            .map(|bytes| u16::from_be_bytes([bytes[0], bytes[1]]))
            .ok_or("the hhea table is missing")?;
        tables.push((HMTX, rebuild_hmtx(packed, usize::from(metrics), &glyphs.x_mins)?));
    }
    if let Some(glyphs) = glyphs {
        tables.push((GLYF, glyphs.glyf));
        tables.push((LOCA, glyphs.loca));
    }
    build_sfnt(flavor, tables)
}

struct Glyphs {
    glyf: Vec<u8>,
    loca: Vec<u8>,
    long_offsets: bool,
    /// Each glyph's left edge, for a packed hmtx table.
    x_mins: Vec<i16>,
}

struct Streams<'a> {
    contours: Reader<'a>,
    points: Reader<'a>,
    flags: Reader<'a>,
    glyphs: Reader<'a>,
    composites: Reader<'a>,
    boxes: Reader<'a>,
    instructions: Reader<'a>,
}

#[derive(Clone, Copy)]
struct GlyphPoint {
    x: i32,
    y: i32,
    on_curve: bool,
}

fn rebuild_glyphs(data: &[u8]) -> Result<Glyphs> {
    let mut header = Reader::new(data);
    header.u16()?;
    let options = header.u16()?;
    let count = header.u16()?;
    let mut long_offsets = header.u16()? != 0;
    let mut sizes = [0usize; 7];
    for size in &mut sizes {
        *size = header.u32()? as usize;
    }
    let mut next = |index: usize| header.take(sizes[index]).map(Reader::new);
    let mut streams = Streams {
        contours: next(0)?,
        points: next(1)?,
        flags: next(2)?,
        glyphs: next(3)?,
        composites: next(4)?,
        boxes: next(5)?,
        instructions: next(6)?,
    };
    let has_box = streams.boxes.take((usize::from(count) + 31) / 32 * 4)?;
    let overlaps = if options & 1 != 0 { header.take((usize::from(count) + 7) / 8)? } else { &[] };
    let bit = |map: &[u8], glyph: usize| map.get(glyph / 8).is_some_and(|byte| byte & (0x80 >> (glyph % 8)) != 0);

    let mut glyf = Vec::with_capacity(data.len() * 2);
    let mut offsets = Vec::with_capacity(usize::from(count) + 1);
    let mut x_mins = Vec::with_capacity(usize::from(count));
    for glyph in 0..usize::from(count) {
        offsets.push(glyf.len());
        let contours = streams.contours.u16()?;
        let explicit_box = bit(has_box, glyph);
        if contours == 0 {
            if explicit_box {
                return Err("an empty glyph has a bounding box".into());
            }
            x_mins.push(0);
            continue;
        }
        let start = glyf.len();
        if contours == 0xFFFF {
            if !explicit_box {
                return Err("a composite glyph has no bounding box".into());
            }
            composite_glyph(&mut streams, &mut glyf)?;
        } else {
            simple_glyph(&mut streams, contours, explicit_box, bit(overlaps, glyph), &mut glyf)?;
        }
        x_mins.push(i16::from_be_bytes([glyf[start + 2], glyf[start + 3]]));
        glyf.resize(glyf.len().next_multiple_of(4), 0);
    }
    offsets.push(glyf.len());
    // Short offsets count in twos and cannot reach past 128 KiB.
    long_offsets |= glyf.len() > 0x1FFFE;
    let mut loca = Vec::with_capacity(offsets.len() * 4);
    for offset in offsets {
        if long_offsets {
            loca.extend_from_slice(&u32::try_from(offset).map_err(|_| "the glyphs are too large")?.to_be_bytes());
        } else {
            loca.extend_from_slice(&((offset / 2) as u16).to_be_bytes());
        }
    }
    Ok(Glyphs { glyf, loca, long_offsets, x_mins })
}

fn composite_glyph(streams: &mut Streams, out: &mut Vec<u8>) -> Result<()> {
    out.extend_from_slice(&0xFFFFu16.to_be_bytes());
    out.extend_from_slice(streams.boxes.take(8)?);
    let mut has_instructions = false;
    loop {
        let flags = streams.composites.u16()?;
        let arguments = if flags & 0x0001 != 0 { 4 } else { 2 };
        let transform = if flags & 0x0008 != 0 {
            2
        } else if flags & 0x0040 != 0 {
            4
        } else if flags & 0x0080 != 0 {
            8
        } else {
            0
        };
        out.extend_from_slice(&flags.to_be_bytes());
        out.extend_from_slice(streams.composites.take(2 + arguments + transform)?);
        has_instructions |= flags & 0x0100 != 0;
        if flags & 0x0020 == 0 {
            break;
        }
    }
    if has_instructions {
        instructions(streams, out)?;
    }
    Ok(())
}

fn instructions(streams: &mut Streams, out: &mut Vec<u8>) -> Result<()> {
    let length = streams.glyphs.packed_u16()?;
    out.extend_from_slice(&length.to_be_bytes());
    out.extend_from_slice(streams.instructions.take(usize::from(length))?);
    Ok(())
}

/// One point's step from the previous point (WOFF2 section 5.2, the triplet encoding).
fn triplet(flag: u8, glyphs: &mut Reader) -> Result<(i32, i32)> {
    let signed = |positive: u8, value: i32| if positive & 1 != 0 { value } else { -value };
    let flag = flag & 0x7F;
    let wide = i32::from(flag);
    Ok(match flag {
        0..=9 => (0, signed(flag, ((wide & 14) << 7) + i32::from(glyphs.u8()?))),
        10..=19 => (signed(flag, (((wide - 10) & 14) << 7) + i32::from(glyphs.u8()?)), 0),
        20..=83 => {
            let (base, byte) = (wide - 20, i32::from(glyphs.u8()?));
            (signed(flag, 1 + (base & 0x30) + (byte >> 4)), signed(flag >> 1, 1 + ((base & 0x0C) << 2) + (byte & 0x0F)))
        }
        84..=119 => {
            let base = wide - 84;
            let (x, y) = (i32::from(glyphs.u8()?), i32::from(glyphs.u8()?));
            (signed(flag, 1 + ((base / 12) << 8) + x), signed(flag >> 1, 1 + (((base % 12) >> 2) << 8) + y))
        }
        120..=123 => {
            let (a, b, c) = (i32::from(glyphs.u8()?), i32::from(glyphs.u8()?), i32::from(glyphs.u8()?));
            (signed(flag, (a << 4) + (b >> 4)), signed(flag >> 1, ((b & 0x0F) << 8) + c))
        }
        _ => (signed(flag, i32::from(glyphs.u16()?)), signed(flag >> 1, i32::from(glyphs.u16()?))),
    })
}

fn simple_glyph(streams: &mut Streams, contours: u16, explicit_box: bool, overlaps: bool, out: &mut Vec<u8>) -> Result<()> {
    let mut ends = Vec::with_capacity(usize::from(contours));
    let mut total = 0u32;
    for _ in 0..contours {
        total += u32::from(streams.points.packed_u16()?);
        if total == 0 || total > 0xFFFF {
            return Err("a glyph has a wrong number of points".into());
        }
        ends.push((total - 1) as u16);
    }
    let mut points = Vec::with_capacity(total as usize);
    let (mut x, mut y) = (0i32, 0i32);
    for _ in 0..total {
        let flag = streams.flags.u8()?;
        let (dx, dy) = triplet(flag, &mut streams.glyphs)?;
        (x, y) = (x.wrapping_add(dx), y.wrapping_add(dy));
        points.push(GlyphPoint { x, y, on_curve: flag & 0x80 == 0 });
    }

    out.extend_from_slice(&contours.to_be_bytes());
    if explicit_box {
        out.extend_from_slice(streams.boxes.take(8)?);
    } else {
        let edge = |value: i32| i16::try_from(value).map_err(|_| "a glyph is too large");
        let (mut low, mut high) = ((i32::MAX, i32::MAX), (i32::MIN, i32::MIN));
        for point in &points {
            low = (low.0.min(point.x), low.1.min(point.y));
            high = (high.0.max(point.x), high.1.max(point.y));
        }
        for value in [low.0, low.1, high.0, high.1] {
            out.extend_from_slice(&edge(value)?.to_be_bytes());
        }
    }
    for end in ends {
        out.extend_from_slice(&end.to_be_bytes());
    }
    instructions(streams, out)?;
    encode_points(&points, overlaps, out)
}

/// A simple glyph's flags and coordinates as the glyf table stores them.
fn encode_points(points: &[GlyphPoint], overlaps: bool, out: &mut Vec<u8>) -> Result<()> {
    let mut flags: Vec<u8> = Vec::with_capacity(points.len());
    let (mut xs, mut ys) = (Vec::with_capacity(points.len() * 2), Vec::with_capacity(points.len() * 2));
    let mut last = GlyphPoint { x: 0, y: 0, on_curve: true };
    let axis = |step: i32, short: u8, same: u8, bytes: &mut Vec<u8>| -> Result<u8> {
        if step == 0 {
            return Ok(same);
        }
        if (-255..=255).contains(&step) {
            bytes.push(step.unsigned_abs() as u8);
            return Ok(if step > 0 { short | same } else { short });
        }
        bytes.extend_from_slice(&i16::try_from(step).map_err(|_| "a glyph is too large")?.to_be_bytes());
        Ok(0)
    };
    for (index, &point) in points.iter().enumerate() {
        let mut flag = u8::from(point.on_curve);
        if overlaps && index == 0 {
            flag |= 0x40;
        }
        flag |= axis(point.x - last.x, 0x02, 0x10, &mut xs)?;
        flag |= axis(point.y - last.y, 0x04, 0x20, &mut ys)?;
        flags.push(flag);
        last = point;
    }
    let mut index = 0;
    while index < flags.len() {
        let flag = flags[index];
        let repeats = flags[index + 1..].iter().take(255).take_while(|&&next| next == flag).count();
        if repeats > 1 {
            out.extend_from_slice(&[flag | 0x08, repeats as u8]);
            index += repeats + 1;
        } else {
            out.push(flag);
            index += 1;
        }
    }
    out.extend_from_slice(&xs);
    out.extend_from_slice(&ys);
    Ok(())
}

/// An hmtx table whose left side bearings were dropped because they equal the glyphs' left edges.
fn rebuild_hmtx(packed: &[u8], metrics: usize, x_mins: &[i16]) -> Result<Vec<u8>> {
    let mut source = Reader::new(packed);
    let flags = source.u8()?;
    if flags & 0xFC != 0 || flags & 0x03 == 0 || metrics == 0 || metrics > x_mins.len() {
        return Err("the hmtx table is malformed".into());
    }
    let advances = source.take(metrics * 2)?;
    let mut bearings = Vec::with_capacity(x_mins.len());
    for (omitted, range) in [(flags & 1 != 0, 0..metrics), (flags & 2 != 0, metrics..x_mins.len())] {
        for glyph in range {
            bearings.push(if omitted { x_mins[glyph] } else { source.u16()? as i16 });
        }
    }
    let mut out = Vec::with_capacity(metrics * 4 + (x_mins.len() - metrics) * 2);
    for (glyph, bearing) in bearings.iter().enumerate() {
        if glyph < metrics {
            out.extend_from_slice(&advances[glyph * 2..glyph * 2 + 2]);
        }
        out.extend_from_slice(&bearing.to_be_bytes());
    }
    Ok(out)
}
