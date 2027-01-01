//! In-process Media Foundation audio lane. Decode on a single MTA, preserving
//! packet timestamps (including holes) and normalizing each selected stream's
//! start once. No source reader, COM pointer or buffer reaches the endpoint.
use super::mf_async::{Budget, Packet as MfPacket, Source};
use super::*;
use std::io::{Read, Seek, SeekFrom};
use std::mem::ManuallyDrop;
use std::path::Path;
use windows::Win32::System::Com::{CoDisableCallCancellation, CoEnableCallCancellation};
use windows::Win32::{
    Media::MediaFoundation::*,
    System::{Com::StructuredStorage::*, Variant::VT_I8},
};
use windows::core::GUID;

pub(super) struct Runtime(wasapi::Apartment, bool);
impl Runtime {
    pub fn new() -> windows::core::Result<Self> {
        let apt = wasapi::Apartment::enter()?;
        unsafe {
            MFStartup(MF_VERSION, MFSTARTUP_FULL)?;
        }
        Ok(Self(apt, unsafe { CoEnableCallCancellation(None) }.is_ok()))
    }
}
impl Drop for Runtime {
    fn drop(&mut self) {
        let _ = unsafe { MFShutdown() };
        if self.1 {
            let _ = unsafe { CoDisableCallCancellation(None) };
        }
    }
}

struct Chunk {
    first: i64,
    frames: Vec<Stereo>,
}
impl Chunk {
    fn end(&self) -> i64 {
        self.first + self.frames.len() as i64
    }
}

pub(super) struct Reader {
    source: Source,
    stream: u32,
    rate: u32,
    channels: usize,
    floating: bool,
    origin: Option<i64>,
    priming_ticks: i64,
    chunks: VecDeque<Chunk>,
    eof: bool,
    weights: Vec<[f32; TAPS]>,
}

fn position(ticks: i64) -> PROPVARIANT {
    PROPVARIANT {
        Anonymous: PROPVARIANT_0 {
            Anonymous: ManuallyDrop::new(PROPVARIANT_0_0 {
                vt: VT_I8,
                Anonymous: PROPVARIANT_0_0_0 { hVal: ticks },
                ..Default::default()
            }),
        },
    }
}

// IMFSourceReader can reverse or otherwise reorder alternate sound tracks;
// even IMFStreamDescriptor identifiers are reassigned. Match the selected
// ISO BMFF track's first packet against the undecoded streams. On identical
// headers or missing metadata the FFmpeg demuxer is the authority.
fn match_stream(streams: &[u32], path: &str, offset: u64, budget: &Budget<'_>) -> Option<u32> {
    if offset == 0 || streams.len() > 32 {
        return None;
    }
    let mut file = std::fs::File::open(path).ok()?;
    file.seek(SeekFrom::Start(offset)).ok()?;
    let mut prefix = [0u8; 128];
    let size = file.read(&mut prefix).ok()?;
    let mut selected = None;
    unsafe {
        for &index in streams {
            let source = Source::open(path, budget).ok()?;
            source.reader.SetStreamSelection(index, true).ok()?;
            let mut sample = None;
            for _ in 0..8 {
                sample = source.next(index, budget).ok()?.sample;
                if sample.is_some() {
                    break;
                }
            }
            let packet = sample?.ConvertToContiguousBuffer().ok()?;
            let (mut raw, mut len) = (std::ptr::null_mut(), 0);
            packet.Lock(&mut raw, None, Some(&mut len)).ok()?;
            let bytes = (len as usize).min(size);
            let matched = !raw.is_null()
                && bytes >= 4
                && std::slice::from_raw_parts(raw, bytes) == &prefix[..bytes];
            packet.Unlock().ok()?;
            if matched && selected.replace(index).is_some() {
                return None;
            }
        }
    }
    selected
}

impl Reader {
    pub fn open(path: &str, ordinal: u32, cancel: &impl Fn() -> bool) -> Result<Self, String> {
        // One budget covers edit-list and track matching, negotiation, and
        // priming. Never restart the timeout for each candidate sound track.
        let budget = Budget::new(cancel);
        budget.check().map_err(|e| e.to_string())?;
        // The all-streams pseudo-index is only used to deselect. MF's stream
        // index includes video and metadata; the project stores an audio ordinal.
        let iso = Path::new(path)
            .extension()
            .and_then(|v| v.to_str())
            .is_some_and(|v| {
                matches!(
                    v.to_ascii_lowercase().as_str(),
                    "mp4" | "mov" | "m4a" | "m4v" | "3gp"
                )
            });
        let (_, trim, offset) = if iso {
            crate::bmff::audio_edit(path, ordinal as usize).ok_or("unsupported MP4 edit list")?
        } else {
            (0, 0, 0)
        };
        if iso && offset == 0 {
            return Err("MP4 audio track has no verifiable first packet".into());
        }
        let mut reader =
            Self::connect(path, ordinal, offset, &budget).map_err(|e| e.to_string())?;
        reader.priming_ticks = trim.checked_mul(10).ok_or("invalid MP4 audio trim")?;
        for _ in 0..32 {
            reader.next(&budget)?;
            if !reader.chunks.is_empty() {
                return Ok(reader);
            }
            if reader.eof {
                break;
            }
        }
        Err("no decoded audio samples".into())
    }

    fn connect(
        path: &str,
        ordinal: u32,
        offset: u64,
        budget: &Budget<'_>,
    ) -> windows::core::Result<Self> {
        unsafe {
            let source = Source::open(path, budget)?;
            let reader = &source.reader;
            let mut streams = Vec::new();
            for index in 0..256 {
                budget.check()?;
                match reader.GetNativeMediaType(index, 0) {
                    Ok(ty) if ty.GetGUID(&MF_MT_MAJOR_TYPE)? == MFMediaType_Audio => {
                        streams.push(index)
                    }
                    Ok(_) => {}
                    Err(e) if e.code() == MF_E_INVALIDSTREAMNUMBER => break,
                    Err(e) => return Err(e),
                }
            }
            // A single MF-visible track can still be the *second* track
            // in the file. For BMFF, identity always requires packet proof.
            let stream = if streams.len() == 1 && ordinal == 0 && offset == 0 {
                streams[0]
            } else {
                match_stream(&streams, path, offset, budget)
                    .ok_or_else(|| windows::core::Error::from_hresult(MF_E_INVALIDSTREAMNUMBER))?
            };
            budget.check()?;
            reader.SetStreamSelection(stream, true)?;
            let ty = MFCreateMediaType()?;
            ty.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Audio)?;
            ty.SetGUID(&MF_MT_SUBTYPE, &MFAudioFormat_Float)?;
            if reader.SetCurrentMediaType(stream, None, &ty).is_err() {
                ty.SetGUID(&MF_MT_SUBTYPE, &MFAudioFormat_PCM)?;
                ty.SetUINT32(&MF_MT_AUDIO_BITS_PER_SAMPLE, 16)?;
                reader.SetCurrentMediaType(stream, None, &ty)?;
            }
            let out = reader.GetCurrentMediaType(stream)?;
            let rate = out.GetUINT32(&MF_MT_AUDIO_SAMPLES_PER_SECOND)?;
            let channels = out.GetUINT32(&MF_MT_AUDIO_NUM_CHANNELS)? as usize;
            let bits = out.GetUINT32(&MF_MT_AUDIO_BITS_PER_SAMPLE)?;
            let floating = out.GetGUID(&MF_MT_SUBTYPE)? == MFAudioFormat_Float;
            if !(8_000..=192_000).contains(&rate)
                || !(1..=2).contains(&channels)
                || bits != (if floating { 32 } else { 16 })
            {
                return Err(windows::core::Error::from_hresult(MF_E_INVALIDMEDIATYPE));
            }
            Ok(Self {
                source,
                stream,
                rate,
                channels,
                floating,
                origin: None,
                priming_ticks: 0,
                chunks: VecDeque::new(),
                eof: false,
                weights: kernel(rate),
            })
        }
    }

    fn next(&mut self, budget: &Budget<'_>) -> Result<(), String> {
        let MfPacket {
            flags,
            timestamp,
            sample,
        } = self
            .source
            .next(self.stream, budget)
            .map_err(|e| e.to_string())?;
        if flags & (MF_SOURCE_READERF_ERROR.0 | MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED.0) as u32
            != 0
        {
            return Err(format!(
                "audio stream format or decoder changed ({flags:x})"
            ));
        }
        self.eof = flags & MF_SOURCE_READERF_ENDOFSTREAM.0 as u32 != 0;
        let Some(sample) = sample else {
            return Ok(());
        };
        let frames = self.samples(&sample).map_err(|e| e.to_string())?;
        if frames.is_empty() {
            return Ok(());
        }
        let origin = *self
            .origin
            .get_or_insert(timestamp.saturating_add(self.priming_ticks).max(0));
        let mut first =
            ((timestamp as f64 - origin as f64) * self.rate as f64 / 10_000_000.).round() as i64;
        if let Some(last) = self.chunks.back() {
            // Consecutive timestamps may round either way by one sample.
            if first.abs_diff(last.end()) <= 1 {
                first = last.end();
            }
        }
        if self.chunks.len() >= 256
            || frames.len() > self.rate as usize * 2
            || self.chunks.back().is_some_and(|c| first <= c.first)
        {
            return Err("non-progressing or oversized MF audio window".into());
        }
        self.chunks.push_back(Chunk { first, frames });
        Ok(())
    }

    fn samples(&self, sample: &IMFSample) -> windows::core::Result<Vec<Stereo>> {
        let buffer = unsafe { sample.ConvertToContiguousBuffer()? };
        let (mut raw, mut len) = (std::ptr::null_mut(), 0);
        let size = if self.floating { 4 } else { 2 };
        let stride = self.channels * size;
        // Access is limited to the actual locked length; PCM data may be
        // unaligned. No slice or pointer survives the Unlock call.
        unsafe {
            buffer.Lock(&mut raw, None, Some(&mut len))?;
        }
        if raw.is_null() || !(len as usize).is_multiple_of(stride) || len > 8 * 1024 * 1024 {
            unsafe {
                buffer.Unlock()?;
            }
            return Err(windows::core::Error::from_hresult(MF_E_INVALIDMEDIATYPE));
        }
        let input = unsafe { std::slice::from_raw_parts(raw, len as usize) };
        let value = |bytes: &[u8]| {
            if self.floating {
                f32::from_le_bytes(bytes[..4].try_into().unwrap())
            } else {
                i16::from_le_bytes(bytes[..2].try_into().unwrap()) as f32 / 32768.
            }
        };
        let result = input
            .chunks_exact(stride)
            .map(|frame| {
                let a = value(frame);
                if self.channels == 1 {
                    [a * std::f32::consts::FRAC_1_SQRT_2; 2]
                } else {
                    [a, value(&frame[size..])]
                }
            })
            .collect();
        unsafe {
            buffer.Unlock()?;
        }
        Ok(result)
    }

    pub fn read(
        &mut self,
        first: i64,
        len: usize,
        cancel: impl Fn() -> bool,
    ) -> Result<Vec<Stereo>, String> {
        let budget = Budget::new(&cancel);
        let rate = self.rate as i64;
        let sample = |frame: i64| ((frame as i128 * rate as i128) / HZ as i128) as i64;
        let pad = if self.rate == HZ { 0 } else { TAPS as i64 / 2 };
        let low = sample(first) - pad;
        let high = sample(first + len as i64) + pad + i64::from(pad > 0);
        let position = low.max(0);
        let seek = self.chunks.front().is_none_or(|c| position < c.first)
            || self
                .chunks
                .back()
                .is_none_or(|c| position > c.end() + rate / 2);
        if seek {
            budget.check().map_err(|e| e.to_string())?;
            let ticks = (((position - rate / 8).max(0) as i128 * 10_000_000) / rate as i128) as i64;
            let at = self.origin.unwrap_or_default().saturating_add(ticks);
            unsafe {
                self.source
                    .reader
                    .SetCurrentPosition(&GUID::zeroed(), &self::position(at))
            }
            .map_err(|e| e.to_string())?;
            self.chunks.clear();
            self.eof = false;
        }
        budget.check().map_err(|e| e.to_string())?;
        let mut attempts = 0;
        while !self.eof && self.chunks.back().is_none_or(|c| c.end() < high) {
            if attempts >= 4096 {
                return Err("MF audio read exceeded its window".into());
            }
            self.next(&budget)?;
            attempts += 1;
            while self.chunks.len() > 1 && self.chunks[0].end() <= low {
                self.chunks.pop_front();
            }
        }
        let mut input = vec![[0.; 2]; (high - low) as usize];
        for chunk in &self.chunks {
            let a = chunk.first.max(low);
            let b = chunk.end().min(high);
            if a < b {
                input[(a - low) as usize..(b - low) as usize].copy_from_slice(
                    &chunk.frames[(a - chunk.first) as usize..(b - chunk.first) as usize],
                );
            }
        }
        if self.rate == HZ {
            return Ok(input);
        }
        let mut output = vec![[0.; 2]; len];
        for (i, frame) in output.iter_mut().enumerate() {
            let clock = (first + i as i64) as i128 * rate as i128;
            let phase = ((clock % HZ as i128) * PHASES as i128 / HZ as i128) as usize;
            let from = (sample(first + i as i64) - low - pad + 1) as usize;
            for (src, &weight) in input[from..from + TAPS].iter().zip(&self.weights[phase]) {
                frame[0] += src[0] * weight;
                frame[1] += src[1] * weight;
            }
        }
        Ok(output)
    }
}

const PHASES: usize = 256;
const TAPS: usize = 32;

// Windowed sinc, normalized per phase. Deriving phase from absolute sample
// indices, rather than a page counter, keeps 44.1 kHz seeks drift-free.
fn kernel(rate: u32) -> Vec<[f32; TAPS]> {
    if rate == HZ {
        return Vec::new();
    }
    let cutoff = (HZ as f64 / rate as f64).min(1.);
    (0..PHASES)
        .map(|phase| {
            let mut row = [0.; TAPS];
            let mut total = 0.;
            for (i, v) in row.iter_mut().enumerate() {
                let x = i as f64 - (TAPS / 2 - 1) as f64 - phase as f64 / PHASES as f64;
                let p = std::f64::consts::PI * x;
                let sinc = if x == 0. {
                    cutoff
                } else {
                    (p * cutoff).sin() / p
                };
                *v = (sinc * (0.5 + 0.5 * (2. * p / TAPS as f64).cos())) as f32;
                total += *v;
            }
            row.map(|v| v / total)
        })
        .collect()
}
