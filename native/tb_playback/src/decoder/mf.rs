//! The reader and all MF objects live in the decode worker's MTA. Only one
//! read may be outstanding, so an abandoned request cannot satisfy a new seek:
//! cancellation/timeout retires the reader. The MF callback never waits.
use super::{DecoderBackend, Frame, GpuDevice, Pixels, default_709, frame_size, interop::Bridge};
use crate::bmff::{VideoTiming, video_timing};
use crate::mf_source::Packet;
use crossbeam_channel::{Receiver, RecvTimeoutError};
use std::{
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::{Duration, Instant},
};
use windows::{
    Win32::{
        Media::MediaFoundation::*,
        System::Com::{
            COINIT_MULTITHREADED, CoInitializeEx, CoUninitialize, StructuredStorage::PROPVARIANT,
        },
    },
    core::{GUID, Interface},
};

const VIDEO: u32 = MF_SOURCE_READER_FIRST_VIDEO_STREAM.0 as u32;

pub(super) struct Runtime;

impl Runtime {
    pub(super) fn start() -> windows::core::Result<Self> {
        // SAFETY: each successful initialization is balanced on this thread.
        unsafe {
            CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
            if let Err(e) = MFStartup(MF_VERSION, MFSTARTUP_FULL) {
                CoUninitialize();
                return Err(e);
            }
        }
        Ok(Self)
    }
}

impl Drop for Runtime {
    fn drop(&mut self) {
        // SAFETY: declared last in Reader, after all MF resources.
        unsafe {
            let _ = MFShutdown();
            CoUninitialize();
        }
    }
}

struct Format {
    coded: (u32, u32),
    width: u32,
    height: u32,
    bt709: bool,
    full_range: bool,
}

/// Check both the compressed stream and the decoder's output. A converter
/// advertising NV12 can otherwise conceal HDR metadata or a high-bit source.
fn sdr(ty: &IMFMediaType) -> Result<(), String> {
    let value = |key: &GUID| unsafe { ty.GetUINT32(key) }.unwrap_or(0);
    let transfer = value(&MF_MT_TRANSFER_FUNCTION);
    if value(&MF_MT_YUV_MATRIX) > MFVideoTransferMatrix_BT601.0 as u32
        || value(&MF_MT_VIDEO_PRIMARIES) == MFVideoPrimaries_BT2020.0 as u32
        || [
            MFVideoTransFunc_2084,
            MFVideoTransFunc_HLG,
            MFVideoTransFunc_2020,
            MFVideoTransFunc_2020_const,
        ]
        .iter()
        .any(|v| v.0 as u32 == transfer)
        || [
            &MF_MT_MAX_MASTERING_LUMINANCE,
            &MF_MT_MIN_MASTERING_LUMINANCE,
            &MF_MT_MAX_LUMINANCE_LEVEL,
            &MF_MT_MAX_FRAME_AVERAGE_LUMINANCE_LEVEL,
        ]
        .iter()
        .any(|key| value(key) != 0)
    {
        return Err("GPU-only source is outside BT.601/709 SDR".into());
    }
    Ok(())
}

fn native_sdr(ty: &IMFMediaType, required: GUID) -> Result<(), String> {
    if unsafe { ty.GetGUID(&MF_MT_SUBTYPE) }.ok() != Some(required) {
        return Err("MF codec does not match the selected GPU backend".into());
    }
    let profile = unsafe { ty.GetUINT32(&MF_MT_VIDEO_PROFILE) }.unwrap_or(0);
    if required == MFVideoFormat_HEVC && !matches!(profile, 0 | 1 | 3 | 11 | 20)
        || required == MFVideoFormat_H264 && !matches!(profile, 0 | 66 | 77 | 88 | 100 | 256 | 257)
    {
        return Err("GPU-only path does not support this high-bit or non-4:2:0 profile".into());
    }
    sdr(ty)
}

impl Format {
    fn read(reader: &IMFSourceReader, required: Option<GUID>) -> Result<Self, String> {
        // SAFETY: output was negotiated as NV12. Validate it again on stream
        // changes. MF reports coded size in the high/low DWORDs of FRAME_SIZE.
        unsafe {
            let current = reader
                .GetCurrentMediaType(VIDEO)
                .map_err(|e| e.to_string())?;
            let native = reader
                .GetNativeMediaType(VIDEO, 0)
                .map_err(|e| e.to_string())?;
            if let Some(codec) = required {
                native_sdr(&native, codec)?;
                sdr(&current)?;
            }
            if current.GetGUID(&MF_MT_SUBTYPE).ok() != Some(MFVideoFormat_NV12) {
                return Err("MF output changed away from NV12".into());
            }
            if native.GetUINT32(&MF_MT_VIDEO_ROTATION).unwrap_or(0) != 0 {
                return Err("rotated video requires FFmpeg autorotation".into());
            }
            let size = current
                .GetUINT64(&MF_MT_FRAME_SIZE)
                .map_err(|e| e.to_string())?;
            let coded = ((size >> 32) as u32, size as u32);
            frame_size(coded.0, coded.1)?;
            let mut area = [0; 16];
            let (width, height) = if current
                .GetBlob(&MF_MT_MINIMUM_DISPLAY_APERTURE, &mut area, None)
                .is_ok()
                || current
                    .GetBlob(&MF_MT_GEOMETRIC_APERTURE, &mut area, None)
                    .is_ok()
            {
                // MFVideoArea: two 4-byte MFOffsets and two little-endian LONGs.
                if area[..8] != [0; 8] {
                    return Err("offset display aperture requires FFmpeg cropping".into());
                }
                let w = u32::from_le_bytes(area[8..12].try_into().unwrap());
                let h = u32::from_le_bytes(area[12..].try_into().unwrap());
                if w > coded.0 || h > coded.1 {
                    return Err("invalid MF crop".into());
                }
                (w, h)
            } else {
                coded
            };
            frame_size(width, height)?;
            let attribute = |key| {
                native
                    .GetUINT32(key)
                    .ok()
                    .filter(|v| *v != 0)
                    .or_else(|| current.GetUINT32(key).ok())
            };
            let bt709 = match attribute(&MF_MT_YUV_MATRIX) {
                Some(v) if v == MFVideoTransferMatrix_BT709.0 as u32 => true,
                Some(v) if v == MFVideoTransferMatrix_BT601.0 as u32 => false,
                _ => default_709(width, height),
            };
            let full_range =
                attribute(&MF_MT_VIDEO_NOMINAL_RANGE) == Some(MFNominalRange_0_255.0 as u32);
            Ok(Self {
                coded,
                width,
                height,
                bt709,
                full_range,
            })
        }
    }
}

pub(super) struct Reader {
    reader: IMFSourceReader,
    packets: Receiver<windows::core::Result<Packet>>,
    bridge: Option<Bridge>,
    required: Option<GUID>,
    format: Format,
    timing: VideoTiming,
    origin_ticks: Option<i64>,
    initial: Option<(IMFSample, i64)>,
    lookahead: Option<(IMFSample, i64)>,
    preroll: Option<i64>,
    target_us: Option<i64>,
    backend: &'static str,
    reason: String,
    cancel: Arc<AtomicBool>,
    first_after_seek: Option<i64>,
    eof: bool,
    _runtime: Runtime,
}

impl Reader {
    pub fn open(path: &str, gpu: GpuDevice, cancel: Arc<AtomicBool>) -> Result<Self, String> {
        Self::new(path, gpu, None, None, cancel)
    }

    pub(super) fn new(
        path: &str,
        gpu: GpuDevice,
        external: Option<&IMFDXGIDeviceManager>,
        required: Option<GUID>,
        cancel: Arc<AtomicBool>,
    ) -> Result<Self, String> {
        let deadline = Instant::now() + Duration::from_secs(2);
        let cancelled = || cancel.load(Ordering::Acquire) || Instant::now() >= deadline;
        let timing = video_timing(path)?;
        if cancelled() {
            return Err("MF open cancelled".into());
        }
        let runtime = Runtime::start().map_err(|e| format!("MF startup: {e}"))?;
        let mut reason = String::new();
        let mut bridge = gpu.and_then(|target| match Bridge::new(target, required.is_some()) {
            Ok(b) => Some(b),
            Err(e) => {
                reason = format!("D3D11 device: {e}");
                None
            }
        });
        let manager = external.or_else(|| bridge.as_ref().map(|b| &b.manager));
        if required.is_some() && manager.is_none() {
            return Err(format!("GPU-only reader has no DXVA manager: {reason}"));
        }
        let mut connection = match Self::connect(path, manager, required, cancelled) {
            Ok(r) => r,
            Err(e) if required.is_none() && bridge.is_some() && !cancelled() => {
                bridge = None;
                reason = format!("MF D3D11 negotiation: {e}");
                Self::connect(path, None, None, cancelled)
                    .map_err(|e| format!("{reason}; MF software: {e}"))?
            }
            Err(e) => return Err(format!("MF negotiation: {e}")),
        };
        let mut format = Format::read(&connection.0, required)?;
        if required.is_some() && format.height < 64 {
            return Err("small video cannot be decoded reliably with DXVA".into());
        }
        // On small H.264 surfaces DXVA can silently skip a GOP (e.g. only
        // two pictures from a five-frame 64x48 clip). Detect this before
        // calibrating the first PTS and keep the software reader in-process.
        if bridge.is_some() && format.height < 64 {
            drop(connection);
            bridge = None;
            reason = "video below 64 rows; using MF software to avoid missing DXVA frames".into();
            connection = Self::connect(path, None, None, cancelled)
                .map_err(|e| format!("{reason}; MF software: {e}"))?;
            format = Format::read(&connection.0, None)?;
        }
        let (reader, packets) = connection;
        let backend = if bridge.is_some() {
            "mf-d3d11"
        } else {
            "mf-software"
        };
        Ok(Self {
            reader,
            packets,
            bridge,
            required,
            format,
            timing,
            origin_ticks: None,
            initial: None,
            lookahead: None,
            preroll: None,
            target_us: None,
            backend,
            reason,
            cancel,
            first_after_seek: None,
            eof: false,
            _runtime: runtime,
        })
    }

    fn connect(
        path: &str,
        manager: Option<&IMFDXGIDeviceManager>,
        required: Option<GUID>,
        cancelled: impl Fn() -> bool,
    ) -> windows::core::Result<(IMFSourceReader, Receiver<windows::core::Result<Packet>>)> {
        let (callback, rx) = crate::mf_source::callback();
        // SAFETY: the reader retains callback and device manager. No borrowed
        // Rust data escapes, and successful creation transfers source shutdown.
        unsafe {
            let mut attributes = None;
            MFCreateAttributes(&mut attributes, 4)?;
            let attributes = attributes.unwrap();
            attributes.SetUnknown(&MF_SOURCE_READER_ASYNC_CALLBACK, &callback)?;
            if let Some(manager) = manager {
                attributes.SetUnknown(&MF_SOURCE_READER_D3D_MANAGER, manager)?;
                attributes.SetUINT32(&MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, 1)?;
                attributes.SetUINT32(&MF_SA_D3D11_SHARED_WITHOUT_MUTEX, 1)?;
                attributes.SetUINT32(
                    &MF_SOURCE_READER_D3D11_BIND_FLAGS,
                    windows::Win32::Graphics::Direct3D11::D3D11_BIND_SHADER_RESOURCE.0 as u32,
                )?;
            }
            let source = crate::mf_source::open(path, cancelled)
                .map_err(|e| windows::core::Error::new(windows::Win32::Foundation::E_FAIL, e))?;
            let reader = match MFCreateSourceReaderFromMediaSource(&source, &attributes) {
                Ok(reader) => reader,
                Err(err) => {
                    let _ = source.Shutdown();
                    return Err(err);
                }
            };
            reader.SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS.0 as u32, false)?;
            reader.SetStreamSelection(VIDEO, true)?;
            if let Some(codec) = required {
                // A replaced/mislabeled file must never activate the HEVC
                // decoder in the host via the H.264 route.
                native_sdr(&reader.GetNativeMediaType(VIDEO, 0)?, codec)
                    .map_err(|e| windows::core::Error::new(MF_E_INVALIDMEDIATYPE, e))?;
            }
            let output = MFCreateMediaType()?;
            output.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Video)?;
            output.SetGUID(&MF_MT_SUBTYPE, &MFVideoFormat_NV12)?;
            reader.SetCurrentMediaType(VIDEO, None, &output)?;
            Ok((reader, rx))
        }
    }

    fn read(&self, deadline: Instant) -> Result<Packet, String> {
        if self.cancel.load(Ordering::Acquire) || Instant::now() >= deadline {
            return Err("MF video read timed out or was cancelled".into());
        }
        // SAFETY: async mode requires all four output pointers to be null.
        unsafe { self.reader.ReadSample(VIDEO, 0, None, None, None, None) }
            .map_err(|e| format!("MF ReadSample: {e}"))?;
        while !self.cancel.load(Ordering::Acquire) && Instant::now() < deadline {
            match self.packets.recv_timeout(Duration::from_millis(10)) {
                Ok(result) => return result.map_err(|e| format!("MF read callback: {e}")),
                Err(RecvTimeoutError::Disconnected) => break,
                Err(RecvTimeoutError::Timeout) => {}
            }
        }
        // SAFETY: this reader is retired by Adaptive on any aborted request.
        unsafe {
            let _ = self.reader.Flush(VIDEO);
        }
        Err("MF video read timed out or was cancelled".into())
    }

    fn picture(&mut self, sample: &IMFSample, pts_us: i64) -> Result<Frame, String> {
        let Format {
            coded,
            width,
            height,
            bt709,
            full_range,
        } = self.format;
        // SAFETY: sample is retained until any GPU copy has completed.
        unsafe {
            let duration_us = to_us(sample.GetSampleDuration().unwrap_or(0)).max(0);
            let buffer = sample.GetBufferByIndex(0).map_err(|e| e.to_string())?;
            let pixels = if let Some(bridge) = &mut self.bridge
                && let Ok(dxgi) = buffer.cast::<IMFDXGIBuffer>()
            {
                let visible = self
                    .target_us
                    .is_none_or(|t| pts_us >= t.saturating_sub(duration_us.max(1000)));
                let surface = bridge.publish(sample, &dxgi, width, height, visible)?;
                self.backend = if surface.copied {
                    "mf-d3d11-gpu-copy"
                } else {
                    "mf-d3d11-shared"
                };
                Pixels::Shared(surface)
            } else {
                if self.required.is_some() {
                    return Err("GPU-only reader rejected system-memory video".into());
                }
                if self.bridge.is_some() {
                    self.reason = "MF returned system-memory video".into();
                    self.backend = "mf-software";
                }
                let mut bytes = system_memory(sample, frame_size(coded.0, coded.1)?)?;
                if coded != (width, height) {
                    crop(&mut bytes, coded, (width, height));
                }
                Pixels::Nv12(bytes)
            };
            let keyframe = self.timing.keyframe(pts_us);
            Ok(Frame {
                pts_us,
                duration_us,
                keyframe,
                width,
                height,
                bt709,
                full_range,
                pixels,
            })
        }
    }
}

pub(super) fn to_us(ticks: i64) -> i64 {
    ticks / 10 + (ticks % 10).signum() * i64::from((ticks % 10).abs() >= 5)
}

fn crop(bytes: &mut Vec<u8>, coded: (u32, u32), visible: (u32, u32)) {
    let (pitch, rows) = (coded.0 as usize, coded.1 as usize);
    let (w, h) = (visible.0 as usize, visible.1 as usize);
    for y in 0..(h + h / 2) {
        let from = if y < h { y } else { rows + y - h } * pitch;
        bytes.copy_within(from..from + w, y * w);
    }
    bytes.truncate(w * h * 3 / 2);
}

fn validate_gpu_sample(sample: &IMFSample) -> Result<(), String> {
    unsafe { sample.GetBufferByIndex(0) }
        .and_then(|buffer| buffer.cast::<IMFDXGIBuffer>())
        .map(|_| ())
        .map_err(|_| "GPU-only reader rejected system-memory video".to_string())
}

fn system_memory(sample: &IMFSample, size: usize) -> Result<Vec<u8>, String> {
    let mut bytes = vec![0; size];
    // SAFETY: contiguous copy strips the driver's row padding. For a plain
    // buffer the lock is paired on all paths; copy only an exact match.
    unsafe {
        let buffer = sample
            .ConvertToContiguousBuffer()
            .map_err(|e| e.to_string())?;
        if let Ok(plane) = buffer.cast::<IMF2DBuffer>() {
            if plane.GetContiguousLength().map_err(|e| e.to_string())? as usize != size {
                return Err("unexpected MF 2D buffer size".into());
            }
            plane
                .ContiguousCopyTo(&mut bytes)
                .map_err(|e| e.to_string())?;
        } else {
            let (mut ptr, mut len) = (std::ptr::null_mut(), 0);
            buffer
                .Lock(&mut ptr, None, Some(&mut len))
                .map_err(|e| e.to_string())?;
            if ptr.is_null() || len as usize != size {
                let _ = buffer.Unlock();
                return Err("unexpected MF linear buffer size".into());
            }
            bytes.copy_from_slice(std::slice::from_raw_parts(ptr, size));
            buffer.Unlock().map_err(|e| e.to_string())?;
        }
    }
    Ok(bytes)
}

impl DecoderBackend for Reader {
    fn preroll_to(&mut self, target: i64) {
        if self.initial.is_none() {
            self.preroll = Some(target);
        }
    }
    fn set_target(&mut self, target_us: i64) {
        self.target_us = Some(target_us);
    }
    fn backend(&self) -> &str {
        self.backend
    }
    fn fallback_reason(&self) -> &str {
        self.bridge
            .as_ref()
            .and_then(|b| b.fallback.as_deref())
            .unwrap_or(&self.reason)
    }

    fn seek(&mut self, target_us: i64) -> Result<(), String> {
        let target = target_us.max(0);
        self.lookahead = None;
        self.preroll = None;
        // The MP4 source may count from DTS zero (including B-frame preroll)
        // or rebase the selected track to PTS zero. Calibrate on the first
        // actual picture, including when the very first operation is a seek.
        if self.origin_ticks.is_none() {
            self.initial = self.next_sample()?;
        }
        if self.initial.as_ref().is_some_and(|(_, pts)| target <= *pts) {
            return Ok(());
        }
        self.initial = None;
        let offset = self
            .timing
            .seek_origin(target)
            .saturating_sub(self.timing.first_us)
            .max(0);
        let ticks = offset
            .saturating_mul(10)
            .saturating_add(self.origin_ticks.unwrap_or(0));
        let position = PROPVARIANT::from(ticks.max(0));
        // SAFETY: synchronous control call between completed asynchronous reads.
        unsafe { self.reader.SetCurrentPosition(&GUID::zeroed(), &position) }
            .map_err(|e| format!("MF seek: {e}"))?;
        self.first_after_seek = Some(target);
        self.eof = false;
        Ok(())
    }

    fn next_frame(&mut self) -> Result<Option<Frame>, String> {
        self.next_sample()?
            .map(|(sample, stamp)| self.picture(&sample, stamp))
            .transpose()
    }
}

impl Reader {
    pub(super) fn visible(&self) -> (u32, u32) {
        (self.format.width, self.format.height)
    }

    pub(super) fn color(&self) -> (bool, bool) {
        (self.format.bt709, self.format.full_range)
    }

    pub(super) fn keyframe(&self, pts: i64) -> bool {
        self.timing.keyframe(pts)
    }

    /// Share only the selection logic with the isolated worker. It requires a
    /// DXGI sample and is never allowed to invoke the system-memory fallback.
    pub(super) fn next_sample(&mut self) -> Result<Option<(IMFSample, i64)>, String> {
        if let Some(first) = self.initial.take() {
            return Ok(Some(first));
        }
        if let Some((sample, stamp)) = self.lookahead.take() {
            return Ok(Some((sample, stamp)));
        }
        let deadline = Instant::now() + Duration::from_secs(2);
        let until = self.preroll.take();
        let mut held: Option<(IMFSample, i64)> = None;
        for _ in 0..if until.is_some() { 4096 } else { 32 } {
            if self.eof {
                return Ok(held);
            }
            let packet = self.read(deadline)?;
            if packet.flags & MF_SOURCE_READERF_ERROR.0 as u32 != 0 {
                return Err("MF source stream error".into());
            }
            if packet.flags
                & (MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED.0
                    | MF_SOURCE_READERF_NATIVEMEDIATYPECHANGED.0) as u32
                != 0
            {
                self.format = Format::read(&self.reader, self.required)?;
            }
            self.eof = packet.flags & MF_SOURCE_READERF_ENDOFSTREAM.0 as u32 != 0;
            let Some(sample) = packet.sample else {
                continue;
            };
            if self.required.is_some() {
                // Validate even skipped preroll samples without locking,
                // mapping or requesting a contiguous copy.
                validate_gpu_sample(&sample)?;
            }
            let origin = *self.origin_ticks.get_or_insert(packet.timestamp);
            let pts =
                to_us(packet.timestamp.saturating_sub(origin)).saturating_add(self.timing.first_us);
            if let Some(target) = self.first_after_seek.take()
                && target > self.timing.first_us
                && pts > target
            {
                self.seek((target - 1_000_000).max(0))?;
                self.first_after_seek = None;
                continue;
            }
            // Hold the last stamp before the request. No fence, interop
            // import or CPU conversion is needed for pictures skipped here.
            // Lookahead is essential on VFR and on the last picture of a GOP.
            if let Some(target) = until {
                if pts < target {
                    held = Some((sample, pts));
                    continue;
                }
                if pts > target
                    && let Some((previous, stamp)) = held
                {
                    self.lookahead = Some((sample, pts));
                    return Ok(Some((previous, stamp)));
                }
            }
            return Ok(Some((sample, pts)));
        }
        Err("MF returned too many empty samples".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strict_mode_rejects_cpu_storage_hdr_and_changed_codec() {
        let _runtime = Runtime::start().unwrap();
        unsafe {
            let sample = MFCreateSample().unwrap();
            sample
                .AddBuffer(&MFCreateMemoryBuffer(4096).unwrap())
                .unwrap();
            assert!(validate_gpu_sample(&sample).is_err());
            let ty = MFCreateMediaType().unwrap();
            ty.SetGUID(&MF_MT_SUBTYPE, &MFVideoFormat_H264).unwrap();
            assert!(native_sdr(&ty, MFVideoFormat_H264).is_ok());
            assert!(native_sdr(&ty, MFVideoFormat_HEVC).is_err());
            for (key, value) in [
                (MF_MT_VIDEO_PROFILE, 110),
                (MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT2020.0 as u32),
                (MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT2020_10.0 as u32),
                (MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_2084.0 as u32),
                (MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_HLG.0 as u32),
                (MF_MT_MAX_MASTERING_LUMINANCE, 1000),
            ] {
                ty.SetUINT32(&key, value).unwrap();
                assert!(native_sdr(&ty, MFVideoFormat_H264).is_err());
                ty.DeleteItem(&key).unwrap();
            }
            ty.SetGUID(&MF_MT_SUBTYPE, &MFVideoFormat_HEVC).unwrap();
            ty.SetUINT32(&MF_MT_VIDEO_PROFILE, 2).unwrap();
            assert!(native_sdr(&ty, MFVideoFormat_HEVC).is_err());
        }
    }

    #[test]
    fn alignment_rows_are_removed_from_both_nv12_planes() {
        let mut buf: Vec<u8> = (0..24).collect();
        crop(&mut buf, (4, 4), (2, 2));
        assert_eq!(buf, [0, 1, 4, 5, 16, 17]);
    }

    #[test]
    fn round_100ns_to_nearest_microsecond() {
        assert_eq!(to_us(166_666), 16_667);
        assert_eq!(to_us(-166_666), -16_667);
        assert_eq!(to_us(9_000_000_001), 900_000_000);
    }
}
