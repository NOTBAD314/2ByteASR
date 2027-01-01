//! Minimal ISO BMFF timing metadata shared by MF video and audio. SourceReader
//! can ignore an edit list, rebase a track, and mark *every* decoded picture
//! as clean. Read timing boxes only, never mdat or an expanded packet list.
//! Fragmented movies and edits that splice/repeat media need the demuxer.
use std::{
    fs::File,
    io::{BufReader, Read, Seek, SeekFrom},
};

type Input = BufReader<File>;
type Tag = [u8; 4];

#[derive(Copy, Clone)]
struct Span(u64, u64);

fn be32(b: &[u8]) -> Option<u32> {
    Some(u32::from_be_bytes(b.get(..4)?.try_into().ok()?))
}

fn be64(b: &[u8]) -> Option<u64> {
    Some(u64::from_be_bytes(b.get(..8)?.try_into().ok()?))
}

impl Span {
    fn read(self, f: &mut Input, bytes: &mut [u8]) -> Option<()> {
        if self.1.checked_sub(self.0)? < bytes.len() as u64 {
            return None;
        }
        f.seek(SeekFrom::Start(self.0)).ok()?;
        f.read_exact(bytes).ok()
    }

    fn boxes(self, f: &mut Input, tag: Tag) -> Option<Vec<Span>> {
        let mut at = self.0;
        let mut result = Vec::new();
        for _ in 0..4096 {
            if at == self.1 {
                return Some(result);
            }
            let mut header = [0; 8];
            Span(at, self.1).read(f, &mut header)?;
            let (length, prefix) = match be32(&header)? {
                0 => (self.1 - at, 8),
                1 => {
                    let mut extended = [0; 8];
                    Span(at + 8, self.1).read(f, &mut extended)?;
                    (be64(&extended)?, 16)
                }
                n => (u64::from(n), 8),
            };
            let end = at.checked_add(length)?;
            if length < prefix || end > self.1 {
                return None;
            }
            if header[4..] == tag {
                result.push(Span(at + prefix, end));
            }
            at = end;
        }
        None
    }

    fn one(self, f: &mut Input, tag: Tag) -> Option<Span> {
        let spans = self.boxes(f, tag)?;
        if spans.len() == 1 {
            Some(spans[0])
        } else {
            None
        }
    }

    fn scale(self, f: &mut Input) -> Option<u32> {
        let mut data = [0; 24];
        self.read(f, &mut data)?;
        let value = match data[0] {
            0 => be32(&data[12..])?,
            1 => be32(&data[20..])?,
            _ => return None,
        };
        (value != 0).then_some(value)
    }
}

fn micros(units: u64, scale: u32) -> Option<i64> {
    let value = units
        .checked_mul(1_000_000)?
        .checked_add(u64::from(scale) / 2)?;
    i64::try_from(value.checked_div(u64::from(scale))?).ok()
}

/// An optional leading empty edit followed by one normal-speed segment.
fn edits(data: &[u8]) -> Option<(u64, u64)> {
    let stride = match *data.first()? {
        0 => 12,
        1 => 20,
        _ => return None,
    };
    let count = be32(data.get(4..)?)? as usize;
    if !(1..=2).contains(&count) || data.len() != 8 + stride * count {
        return None;
    }
    let mut lead = 0;
    for (i, item) in data[8..].chunks_exact(stride).enumerate() {
        let (length, media_time) = if stride == 12 {
            (u64::from(be32(item)?), i64::from(be32(&item[4..])? as i32))
        } else {
            (be64(item)?, be64(&item[8..])? as i64)
        };
        if be32(&item[stride - 4..])? != 0x0001_0000 {
            return None;
        }
        if i == 0 && media_time == -1 {
            lead = length;
        } else if i + 1 == count && media_time >= 0 {
            return Some((lead, media_time as u64));
        } else {
            return None;
        }
    }
    None
}

struct Track {
    table: Span,
    timescale: u32,
    start_us: i64,
    trim: u64,
    first_cts: u32,
}

fn track(path: &str, kind: Tag, ordinal: usize) -> Option<(Input, Track, usize)> {
    let file = File::open(path).ok()?;
    let root = Span(0, file.metadata().ok()?.len());
    let mut f = BufReader::new(file);
    let movie = root.one(&mut f, *b"moov")?;
    if !movie.boxes(&mut f, *b"mvex")?.is_empty() {
        return None;
    }
    let scale = movie.one(&mut f, *b"mvhd")?.scale(&mut f)?;
    let tracks = movie.boxes(&mut f, *b"trak")?;
    if tracks.len() > 128 {
        return None;
    }
    let (mut origin, mut selected, mut matching) = (i64::MAX, None, 0);
    for tr in tracks {
        let media = tr.one(&mut f, *b"mdia")?;
        let mut handler = [0; 12];
        media.one(&mut f, *b"hdlr")?.read(&mut f, &mut handler)?;
        let ty = &handler[8..];
        if ty != b"vide" && ty != b"soun" {
            continue;
        }
        let timescale = media.one(&mut f, *b"mdhd")?.scale(&mut f)?;
        let (empty, trim) = match tr.boxes(&mut f, *b"edts")?.as_slice() {
            [] => (0, 0),
            [edts] => {
                let list = edts.one(&mut f, *b"elst")?;
                let mut data = [0; 48];
                let bytes = data.get_mut(..usize::try_from(list.1 - list.0).ok()?)?;
                list.read(&mut f, bytes)?;
                edits(bytes)?
            }
            _ => return None,
        };
        let table = media.one(&mut f, *b"minf")?.one(&mut f, *b"stbl")?;
        let first_cts = match table.boxes(&mut f, *b"ctts")?.as_slice() {
            [] => 0,
            [ctts] => {
                let mut data = [0; 16];
                ctts.read(&mut f, &mut data)?;
                let first = be32(&data[12..])?;
                if data[0] > 1 || (data[0] == 1 && (first as i32) < 0) {
                    return None;
                }
                first
            }
            _ => return None,
        };
        let start_us = micros(empty, scale)?.checked_add(micros(
            u64::from(first_cts).saturating_sub(trim),
            timescale,
        )?)?;
        origin = origin.min(start_us);
        if ty == kind {
            if matching == ordinal {
                selected = Some(Track {
                    table,
                    timescale,
                    start_us,
                    trim,
                    first_cts,
                });
            }
            matching += 1;
        }
    }
    let mut selected = selected?;
    selected.start_us -= origin;
    Some((f, selected, matching))
}

#[cfg(windows)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum SdrCodec {
    H264,
    Hevc,
}

/// Restrict W15 to single-description SDR 4:2:0 sources before the decoder
/// can silently reduce a Main10 stream to NV12. No mdat or decoded pixels.
#[cfg(windows)]
pub(crate) fn runtime_codec(path: &str) -> Option<SdrCodec> {
    let (mut file, video, count) = track(path, *b"vide", 0)?;
    if count != 1 {
        return None;
    }
    let table = video.table.one(&mut file, *b"stsd")?;
    let mut head = [0; 8];
    table.read(&mut file, &mut head)?;
    if head[0] != 0 || be32(&head[4..])? != 1 {
        return None;
    }
    let entry = Span(table.0 + 8, table.1);
    entry.read(&mut file, &mut head)?;
    if be32(&head)? as u64 != entry.1 - entry.0 {
        return None;
    }
    // 8-byte box header followed by a 78-byte VisualSampleEntry.
    if entry.1 - entry.0 < 86 {
        return None;
    }
    let attrs = Span(entry.0 + 86, entry.1);
    for tag in [*b"mdcv", *b"clli", *b"dvcC", *b"dvvC"] {
        if !attrs.boxes(&mut file, tag)?.is_empty() {
            return None;
        }
    }
    for colr in attrs.boxes(&mut file, *b"colr")? {
        let mut c = [0; 10];
        colr.read(&mut file, &mut c)?;
        if !sdr_colr(&c) {
            return None;
        }
    }
    match &head[4..] {
        b"hvc1" | b"hev1" => {
            let mut config = [0; 23];
            attrs
                .one(&mut file, *b"hvcC")?
                .read(&mut file, &mut config)?;
            sdr_hevc(&config).then_some(SdrCodec::Hevc)
        }
        b"avc1" | b"avc3" => {
            let mut config = [0; 7];
            attrs
                .one(&mut file, *b"avcC")?
                .read(&mut file, &mut config)?;
            (config[0] == 1 && matches!(config[1], 66 | 77 | 88 | 100)).then_some(SdrCodec::H264)
        }
        _ => None,
    }
}

#[cfg(windows)]
fn sdr_hevc(config: &[u8; 23]) -> bool {
    // ISO 14496-15 HEVCDecoderConfigurationRecord, general_profile_idc,
    // chromaFormat, bitDepthLumaMinus8 and bitDepthChromaMinus8.
    config[0] == 1
        && matches!(config[1] & 31, 1 | 3)
        && config[16] & 3 == 1
        && config[17] & 7 == 0
        && config[18] & 7 == 0
}

#[cfg(windows)]
fn sdr_colr(c: &[u8; 10]) -> bool {
    // nclx/nclc use big-endian CICP identifiers. 2 denotes unspecified.
    matches!(&c[..4], b"nclx" | b"nclc")
        && matches!(u16::from_be_bytes([c[4], c[5]]), 1 | 2 | 5 | 6)
        && matches!(u16::from_be_bytes([c[6], c[7]]), 1 | 2 | 4 | 5 | 6 | 13)
        && matches!(u16::from_be_bytes([c[8], c[9]]), 1 | 2 | 5 | 6)
}

/// Audio stream ordinal is zero-based. Returns (audible start relative to
/// container start in us, encoder priming in us, first chunk offset). MF does
/// not necessarily enumerate audio streams in file order.
pub(crate) fn audio_edit(path: &str, stream: usize) -> Option<(i64, i64, u64)> {
    let (mut f, audio, _) = track(path, *b"soun", stream)?;
    let offset = first_chunk(audio.table, &mut f).unwrap_or(0);
    Some((audio.start_us, micros(audio.trim, audio.timescale)?, offset))
}

fn first_chunk(table: Span, f: &mut Input) -> Option<u64> {
    let mut data = [0; 16];
    let offset = if let Some(stco) = table.one(f, *b"stco") {
        stco.read(f, &mut data[..12])?;
        u64::from(be32(&data[8..])?)
    } else {
        table.one(f, *b"co64")?.read(f, &mut data)?;
        be64(&data[8..])?
    };
    (be32(&data[4..])? != 0 && offset < f.get_ref().metadata().ok()?.len()).then_some(offset)
}

/// Retain only sync-sample PTS. No per-frame expansion of stts or ctts.
pub(crate) struct VideoTiming {
    pub first_us: i64,
    // An absent stss means every sample is independently decodable.
    sync: Option<Vec<i64>>,
}

impl VideoTiming {
    /// Move to a real preceding random-access point. A B-frame decode
    /// offset added to the last presented PTS can otherwise exceed the file.
    pub fn seek_origin(&self, target: i64) -> i64 {
        let Some(sync) = &self.sync else {
            return target;
        };
        let n = sync.partition_point(|&at| at <= target);
        if n == 0 { self.first_us } else { sync[n - 1] }
    }

    pub fn keyframe(&self, pts_us: i64) -> bool {
        self.sync.as_ref().is_none_or(|sync| {
            let idx = sync.partition_point(|&t| t < pts_us.saturating_sub(2));
            sync.get(idx).is_some_and(|&t| t.abs_diff(pts_us) <= 2)
        })
    }
}

fn rows(f: &mut Input, span: Span, stride: usize) -> Option<Vec<u8>> {
    let mut header = [0; 8];
    span.read(f, &mut header)?;
    let count = be32(&header[4..])? as usize;
    if header[0] > 1
        || !(1..=2_000_000).contains(&count)
        || span.1 - span.0 != (8 + count * stride) as u64
    {
        return None;
    }
    let mut data = vec![0; count * stride];
    f.read_exact(&mut data).ok()?;
    Some(data)
}

/// Accumulate decode timestamps, then add composition offsets, on sync
/// samples only. The lookup walks each run once, including on VFR movies.
fn accumulate(table: &[u8], keys: &[u8], pts: &mut [u64], decode: bool) -> Option<u64> {
    let (mut at, mut base, mut k) = (0u64, 0u64, 0usize);
    for run in table.as_chunks::<8>().0 {
        let n = u64::from(be32(run)?);
        let value = u64::from(be32(&run[4..])?);
        if n == 0 || (decode && value == 0) {
            return None;
        }
        while k < pts.len() {
            let sample = u64::from(be32(&keys[k * 4..])?).checked_sub(1)?;
            if sample >= at + n {
                break;
            }
            let delta = if decode {
                base.checked_add(sample.checked_sub(at)?.checked_mul(value)?)?
            } else {
                value
            };
            pts[k] = pts[k].checked_add(delta)?;
            k += 1;
        }
        if decode {
            base = base.checked_add(n.checked_mul(value)?)?;
        }
        at += n;
    }
    (k == pts.len()).then_some(at)
}

pub(crate) fn video_timing(path: &str) -> Result<VideoTiming, &'static str> {
    let (f, t, count) =
        track(path, *b"vide", 0).ok_or("unsupported ISO BMFF timing or edit list")?;
    // MF_SOURCE_READER_FIRST_VIDEO_STREAM may select the default stream
    // rather than ordinal zero. Never combine its pixels with another
    // track's timing table. The fallback demuxer explicitly maps 0:v:0.
    if count != 1 {
        return Err("multiple ISO BMFF video tracks; FFmpeg selects 0:v:0");
    }
    sync_samples(f, t).ok_or("unsupported ISO BMFF sync samples")
}

fn sync_samples(mut f: Input, t: Track) -> Option<VideoTiming> {
    if t.trim > u64::from(t.first_cts) {
        return None;
    }
    let sync = match t.table.boxes(&mut f, *b"stss")?.as_slice() {
        [] => None,
        [stss] => {
            let keys = rows(&mut f, *stss, 4)?;
            if be32(&keys)? != 1 {
                return None;
            }
            let mut pts = vec![0; keys.len() / 4];
            let stts = t.table.one(&mut f, *b"stts")?;
            let count = accumulate(&rows(&mut f, stts, 8)?, &keys, &mut pts, true)?;
            let mut sizes = [0; 12];
            t.table.one(&mut f, *b"stsz")?.read(&mut f, &mut sizes)?;
            if count != u64::from(be32(&sizes[8..])?) {
                return None;
            }
            if let Some(ctts) = t.table.one(&mut f, *b"ctts")
                && accumulate(&rows(&mut f, ctts, 8)?, &keys, &mut pts, false)? != count
            {
                return None;
            }
            let mut sync = Vec::with_capacity(pts.len());
            for time in pts {
                let delta = time.checked_sub(u64::from(t.first_cts))?;
                let stamp = t.start_us.checked_add(micros(delta, t.timescale)?)?;
                if sync.last().is_some_and(|&prev| stamp <= prev) {
                    return None;
                }
                sync.push(stamp);
            }
            Some(sync)
        }
        _ => return None,
    };
    Some(VideoTiming {
        first_us: t.start_us,
        sync,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(windows)]
    #[test]
    fn reject_ten_bit_non_420_hdr_and_2020_before_negotiating_nv12() {
        let mut h = [0; 23];
        h[0] = 1;
        h[1] = 1;
        h[16] = 0xfd;
        h[17] = 0xf8;
        h[18] = 0xf8;
        assert!(sdr_hevc(&h));
        for (index, value) in [(1, 2), (16, 0xfe), (17, 0xfa), (18, 0xfa)] {
            let mut unsupported = h;
            unsupported[index] = value;
            assert!(!sdr_hevc(&unsupported));
        }
        let color = *b"nclx\0\x01\0\x01\0\x01";
        assert!(sdr_colr(&color));
        for (index, value) in [(5, 9), (7, 16), (7, 18), (9, 9), (9, 10)] {
            let mut unsupported = color;
            unsupported[index] = value;
            assert!(!sdr_colr(&unsupported));
        }
    }

    #[test]
    fn sparse_vfr_keyframes_are_in_presentation_order() {
        let bytes = |ns: &[u32]| ns.iter().flat_map(|x| x.to_be_bytes()).collect::<Vec<_>>();
        let mut pts = [0u64; 3];
        let keys = bytes(&[1, 4, 7]);
        let dts = bytes(&[4, 10, 4, 25]);
        let cts = bytes(&[2, 30, 2, 50, 4, 0]);
        assert_eq!(accumulate(&dts, &keys, &mut pts, true), Some(8));
        assert_eq!(accumulate(&cts, &keys, &mut pts, false), Some(8));
        assert_eq!(pts, [30, 80, 90]);
        assert!(accumulate(&dts, &bytes(&[0, 1, 2]), &mut pts, true).is_none());
        assert!(accumulate(&dts, &bytes(&[1, 2, 9]), &mut pts, true).is_none());
    }

    #[test]
    fn lead_and_trim_use_independent_timescales() {
        let mut bytes = Vec::new();
        for n in [0u32, 2, 2000, u32::MAX, 65536, 3000, 1024, 65536] {
            bytes.extend(n.to_be_bytes());
        }
        let (lead, trim) = edits(&bytes).unwrap();
        assert_eq!(micros(lead, 1000), Some(2_000_000));
        assert_eq!(micros(trim, 48000), Some(21_333));
        assert!(edits(&bytes[..31]).is_none());
        bytes[13] = 0;
        assert!(edits(&bytes).is_none());
        assert!(micros(u64::MAX, 1).is_none());
        assert!(micros(1, 0).is_none());
    }
}
