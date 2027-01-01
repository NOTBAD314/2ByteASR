//! Source-time decoding. One decoder belongs to one worker thread. Completed
//! frames, never the reader or its apartment-bound interfaces, cross threads.
//! VideoToolbox can implement the same seek/read contract and add a CoreVideo
//! variant of Pixels without changing the EDL or frame ring.
use std::{
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

#[cfg(windows)]
mod alias;
mod ffmpeg;
#[cfg(windows)]
mod interop;
#[cfg(windows)]
mod isolated;
#[cfg(windows)]
mod mf;
#[cfg(windows)]
#[doc(hidden)]
pub use isolated::run_worker;

#[cfg(windows)]
pub use interop::GpuSurface;
#[cfg(windows)]
pub type GpuDevice = Option<windows::Win32::Graphics::Direct3D12::ID3D12Device>;
#[cfg(not(windows))]
pub type GpuDevice = Option<()>;

pub enum Pixels {
    /// Tight Y followed by interleaved UV, both rows width bytes wide.
    Nv12(Vec<u8>),
    /// Hold this Arc through wgpu's texture drop callback, not just submit().
    #[cfg(windows)]
    Shared(Arc<GpuSurface>),
}

pub struct Frame {
    /// Presentation time relative to the container's start in microseconds.
    pub pts_us: i64,
    /// A hint only (zero if absent). For VFR use the next PTS as the edge.
    pub duration_us: i64,
    pub keyframe: bool,
    pub width: u32,
    pub height: u32,
    pub bt709: bool,
    pub full_range: bool,
    pub pixels: Pixels,
}

pub trait DecoderBackend {
    /// Latest visible demand; precious MF pool leases should not be spent
    /// on preroll that will never be displayed.
    fn set_target(&mut self, _target_us: i64) {}
    /// After a random seek the caller needs only the last picture through this
    /// PTS and the first later picture. A decoder may omit intermediate preroll.
    fn preroll_to(&mut self, _target_us: i64) {}
    /// Restart at a random-access point at or before the requested time.
    /// Consume frames up to the requested PTS, keeping the next as lookahead.
    fn seek(&mut self, target_us: i64) -> Result<(), String>;
    fn next_frame(&mut self) -> Result<Option<Frame>, String>;
    fn backend(&self) -> &str;
    fn fallback_reason(&self) -> &str;
}

/// Bound both axes and the total allocation before trusting dimensions
/// supplied by a decoder or an external tool.
fn frame_size(width: u32, height: u32) -> Result<usize, String> {
    if width == 0
        || height == 0
        || width > 16384
        || height > 16384
        || (width | height) & 1 != 0
        || width * height > 8192 * 8192
    {
        return Err(format!("invalid NV12 dimensions {width}x{height}"));
    }
    Ok((width * height) as usize * 3 / 2)
}

fn default_709(width: u32, height: u32) -> bool {
    width >= 1280 || height > 576
}

pub fn open(
    path: &str,
    ffmpeg: &str,
    gpu: GpuDevice,
    cancel: Arc<AtomicBool>,
) -> Result<Box<dyn DecoderBackend>, String> {
    if cancel.load(Ordering::Acquire) {
        return Err("video decode cancelled".into());
    }
    if path.contains('\0') || !Path::new(path).is_file() {
        return Err(format!("video file unavailable: {path}"));
    }
    let fallback = ffmpeg::Reader::new(path, ffmpeg, cancel.clone());
    #[cfg(windows)]
    let primary = {
        let ext = Path::new(path)
            .extension()
            .and_then(|s| s.to_str())
            .unwrap_or_default()
            .to_ascii_lowercase();
        match ext.as_str() {
            "mp4" | "m4v" | "mov" | "3gp" => mf::Reader::open(path, gpu, cancel.clone())
                .map(|r| Box::new(r) as Box<dyn DecoderBackend>),
            _ => Err(format!("container .{ext} routed to FFmpeg")),
        }
    };
    #[cfg(not(windows))]
    let primary: Result<Box<dyn DecoderBackend>, String> = {
        let _ = gpu;
        Err("no platform decoder registered".into())
    };
    Ok(with_fallback(primary, Box::new(fallback), cancel))
}

/// Isolate only Microsoft's HEVC MFT in the opt-in runtime. Never retry a
/// failed worker via that same leaking transform in the application process.
/// The caller handles a missing worker, an unsupported file or a lost device.
pub fn open_runtime(
    path: &str,
    _ffmpeg: &str,
    gpu: GpuDevice,
    cancel: Arc<AtomicBool>,
) -> Result<Box<dyn DecoderBackend>, String> {
    #[cfg(windows)]
    if Path::new(path)
        .extension()
        .and_then(|x| x.to_str())
        .is_some_and(|x| {
            matches!(
                x.to_ascii_lowercase().as_str(),
                "mp4" | "mov" | "m4v" | "3gp"
            )
        })
    {
        if cancel.load(Ordering::Acquire) {
            return Err("video decode cancelled".into());
        }
        use crate::bmff::SdrCodec;
        use windows::Win32::Media::MediaFoundation::MFVideoFormat_H264;
        let device = gpu.ok_or("GPU-only decoder requires a DX12 session")?;
        return match crate::bmff::runtime_codec(path) {
            Some(SdrCodec::Hevc) => Ok(Box::new(isolated::Client::open(path, device, cancel)?)),
            Some(SdrCodec::H264) => Ok(Box::new(mf::Reader::new(
                path,
                Some(device),
                None,
                Some(MFVideoFormat_H264),
                cancel,
            )?)),
            None => Err("GPU-only decoder requires unambiguous 8-bit SDR H.264/HEVC 4:2:0".into()),
        };
    }
    #[cfg(not(windows))]
    let _ = (path, gpu, cancel);
    Err("GPU-only decoder requires a supported Windows ISO BMFF source".into())
}

/// A platform reader or a shared-libav implementation can use the same
/// recovery policy as the built-in pair. The standby stays idle until seek.
pub fn with_fallback(
    primary: Result<Box<dyn DecoderBackend>, String>,
    fallback: Box<dyn DecoderBackend>,
    cancel: Arc<AtomicBool>,
) -> Box<dyn DecoderBackend> {
    let (inner, standby, reason) = match primary {
        Ok(reader) => (reader, Some(fallback), String::new()),
        Err(reason) => (fallback, None, reason),
    };
    Box::new(Adaptive {
        inner,
        standby,
        cancel,
        reason,
        seek_us: 0,
        target: None,
        last_pts: None,
        skip_through: None,
    })
}

/// Some unsupported streams fail on the first read or seek, not negotiation.
/// Retry once, suppressing pictures already emitted by the failed reader.
struct Adaptive {
    inner: Box<dyn DecoderBackend>,
    standby: Option<Box<dyn DecoderBackend>>,
    cancel: Arc<AtomicBool>,
    reason: String,
    seek_us: i64,
    target: Option<i64>,
    last_pts: Option<i64>,
    skip_through: Option<i64>,
}

impl Adaptive {
    fn switch(&mut self, reason: String) -> Result<(), String> {
        if self.cancel.load(Ordering::Acquire) {
            return Err(reason);
        }
        let Some(reader) = self.standby.take() else {
            return Err(reason);
        };
        self.reason = format!("{}: {reason}", self.inner.backend());
        self.inner = reader;
        if let Some(target) = self.target {
            self.inner.set_target(target);
        }
        self.skip_through = self.last_pts;
        self.inner.seek(self.last_pts.unwrap_or(self.seek_us))
    }
}

impl DecoderBackend for Adaptive {
    fn preroll_to(&mut self, target: i64) {
        self.inner.preroll_to(target);
    }
    fn set_target(&mut self, target_us: i64) {
        self.target = Some(target_us);
        self.inner.set_target(target_us);
    }

    fn seek(&mut self, target_us: i64) -> Result<(), String> {
        if self.cancel.load(Ordering::Acquire) {
            return Err("video decode cancelled".into());
        }
        self.seek_us = target_us.max(0);
        self.last_pts = None;
        self.skip_through = None;
        match self.inner.seek(self.seek_us) {
            Ok(()) => Ok(()),
            Err(e) => self.switch(e),
        }
    }

    fn next_frame(&mut self) -> Result<Option<Frame>, String> {
        loop {
            if self.cancel.load(Ordering::Acquire) {
                return Err("video decode cancelled".into());
            }
            match self.inner.next_frame() {
                Ok(Some(frame)) => {
                    if self.skip_through.is_some_and(|prev| frame.pts_us <= prev) {
                        continue;
                    }
                    self.skip_through = None;
                    self.last_pts = Some(frame.pts_us);
                    return Ok(Some(frame));
                }
                Ok(None) if self.last_pts.is_none() && self.standby.is_some() => {
                    self.switch("no decoded picture".into())?;
                }
                Ok(None) => return Ok(None),
                Err(e) => self.switch(e)?,
            }
        }
    }

    fn backend(&self) -> &str {
        self.inner.backend()
    }

    fn fallback_reason(&self) -> &str {
        if self.reason.is_empty() {
            self.inner.fallback_reason()
        } else {
            &self.reason
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(windows)]
    #[test]
    fn alternate_default_video_keeps_first_tracks_pixels_and_pts() {
        // Optional local H.264 pair. Track zero is 64x48 at 10 fps with a
        // 200ms offset. The default second track is 96x64 at 25 fps in the
        // opposite colour. Swap red/blue between the MP4 and MOV fixtures.
        let Some(dir) = std::env::var_os("TB_PLAYBACK_TEST_DUAL_VIDEO_DIR") else {
            return;
        };
        let ffmpeg = std::env::var("TB_PLAYBACK_TEST_FFMPEG").expect("path to bundled FFmpeg");
        for (name, red) in [("two.mp4", true), ("two.mov", false)] {
            let path = Path::new(&dir).join(name);
            let mut reader = open(
                path.to_str().unwrap(),
                &ffmpeg,
                None,
                Arc::new(AtomicBool::new(false)),
            )
            .unwrap();
            assert_eq!(reader.backend(), "ffmpeg-nv12");
            assert!(reader.fallback_reason().contains("0:v:0"));
            for i in 0..5 {
                let frame = reader.next_frame().unwrap().unwrap();
                assert_eq!((frame.width, frame.height), (64, 48));
                assert_eq!(frame.pts_us, 200_000 + i * 100_000);
                let Pixels::Nv12(data) = frame.pixels else {
                    panic!("expected NV12");
                };
                let uv = &data[64 * 48..];
                assert_eq!(uv[0] < uv[1], red);
            }
            assert!(reader.next_frame().unwrap().is_none());
            reader.seek(520_000).unwrap();
            let mut last = None;
            while let Some(frame) = reader.next_frame().unwrap() {
                if frame.pts_us > 520_000 {
                    break;
                }
                last = Some(frame.pts_us);
            }
            assert_eq!(last, Some(500_000));
        }
    }

    struct Fixture(&'static str, std::vec::IntoIter<Result<i64, String>>);

    impl DecoderBackend for Fixture {
        fn backend(&self) -> &str {
            self.0
        }
        fn fallback_reason(&self) -> &str {
            ""
        }
        fn seek(&mut self, t: i64) -> Result<(), String> {
            assert_eq!(t, 38_000);
            Ok(())
        }
        fn next_frame(&mut self) -> Result<Option<Frame>, String> {
            Ok(self.1.next().transpose()?.map(|pts_us| Frame {
                pts_us,
                duration_us: 0,
                keyframe: false,
                width: 2,
                height: 2,
                bt709: true,
                full_range: false,
                pixels: Pixels::Nv12(vec![0; 6]),
            }))
        }
    }

    #[test]
    fn midstream_switch_skips_preroll_and_keeps_the_vfr_clock() {
        let cancel = Arc::new(AtomicBool::new(false));
        let primary = Fixture(
            "primary",
            vec![Ok(38_000), Err("device removed".into())].into_iter(),
        );
        let standby = Fixture(
            "standby",
            vec![Ok(21_333), Ok(38_000), Ok(88_000)].into_iter(),
        );
        let mut reader = with_fallback(Ok(Box::new(primary)), Box::new(standby), cancel.clone());
        reader.set_target(38_040);
        assert_eq!(reader.next_frame().unwrap().unwrap().pts_us, 38_000);
        assert_eq!(reader.next_frame().unwrap().unwrap().pts_us, 88_000);
        assert_eq!(reader.backend(), "standby");
        assert_eq!(reader.fallback_reason(), "primary: device removed");
        cancel.store(true, Ordering::Release);
        assert!(reader.seek(1).is_err());
        assert!(reader.next_frame().is_err());
    }

    #[test]
    fn frame_storage_and_thread_contract() {
        fn send_sync<T: Send + Sync>() {}
        send_sync::<Frame>();
        assert_eq!(frame_size(3840, 2160), Ok(12_441_600));
        for (w, h) in [(0, 1), (33, 42), (16000, 16000), (u32::MAX, 2)] {
            assert!(frame_size(w, h).is_err());
        }
    }
}
