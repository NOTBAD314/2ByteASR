//! Stream-relative, 48 kHz pages. Readers and pages outlive transport epochs;
//! only an exact asset/stream match can reuse them. A page may include samples
//! on both sides of a trim. The mixer enforces both trim limits on every read.
use super::*;
use crate::edl::AudioClip;
use std::path::Path;
use std::process::Command;

const READERS: usize = 16;
const PAGE: i64 = HZ as i64 / 4;
const FALLBACK_PAGE: i64 = HZ as i64 * 2;

pub(super) trait Pcm {
    /// Read the absolute half-open sample range, relative to stream start.
    fn read(&mut self, clip: &AudioClip, first: i64, out: &mut [Stereo], cancel: impl Fn() -> bool);
}

struct Page {
    first: i64,
    data: Vec<Stereo>,
}

struct Source {
    path: String,
    ordinal: u32,
    start_ms: f64,
    pages: VecDeque<Page>,
    #[cfg(windows)]
    reader: Option<mf::Reader>,
    fallback: String,
    error: String,
}

impl Source {
    fn matches(&self, clip: &AudioClip) -> bool {
        self.path == clip.path
            && self.ordinal == clip.stream_index
            && self.start_ms == clip.stream_start_ms
    }
    fn open(clip: &AudioClip, unavailable: &str, cancel: &impl Fn() -> bool) -> Self {
        let path = Path::new(&clip.path);
        let mut result = Self {
            path: clip.path.clone(),
            ordinal: clip.stream_index,
            start_ms: clip.stream_start_ms,
            pages: VecDeque::new(),
            #[cfg(windows)]
            reader: None,
            fallback: unavailable.into(),
            error: String::new(),
        };
        if cancel() {
            result.error = "cancelled".into();
            return result;
        }
        if !path.is_file() || clip.path.contains('\0') {
            result.error = format!("audio file unavailable: {}", clip.path);
            return result;
        }
        #[cfg(windows)]
        if unavailable.is_empty() {
            let ext = path
                .extension()
                .and_then(|s| s.to_str())
                .unwrap_or_default()
                .to_ascii_lowercase();
            match ext.as_str() {
                "mp4" | "mov" | "m4a" | "m4v" | "3gp" | "wav" | "mp3" | "aac" => {
                    match mf::Reader::open(&clip.path, clip.stream_index, cancel) {
                        Ok(reader) => result.reader = Some(reader),
                        Err(_) if cancel() => result.error = "cancelled".into(),
                        Err(error) => result.fallback = format!("MF audio open: {error}"),
                    }
                }
                _ => result.fallback = format!("container .{ext} routed to FFmpeg"),
            }
        }
        result
    }

    fn fetch(&mut self, ffmpeg: &str, at: i64, cancel: impl Fn() -> bool) -> Result<Page, String> {
        #[cfg(windows)]
        if let Some(reader) = &mut self.reader {
            let first = at / PAGE * PAGE;
            match reader.read(first, PAGE as usize, &cancel) {
                Ok(data) => return Ok(Page { first, data }),
                Err(_) if cancel() => {
                    // An outstanding callback from a cancelled read may still
                    // arrive. Never issue another request on its reader.
                    self.reader = None;
                    self.error = "cancelled".into();
                    return Err(self.error.clone());
                }
                Err(error) => {
                    self.fallback = format!("MF audio read: {error}");
                    self.reader = None;
                }
            }
        }
        if ffmpeg.is_empty() {
            return Err("no FFmpeg audio fallback configured".into());
        }
        let first = at / FALLBACK_PAGE * FALLBACK_PAGE;
        let begin = first as f64 / HZ as f64 + self.start_ms / 1000.;
        let span = FALLBACK_PAGE as f64 / HZ as f64;
        let mut cmd = Command::new(ffmpeg);
        // The seek uses the container clock. first_pts=0 inserts silence for
        // late packets after the seek and async=1 preserves timestamp holes.
        cmd.args([
            "-nostdin",
            "-hide_banner",
            "-v",
            "error",
            "-threads",
            "1",
            "-protocol_whitelist",
            "file,pipe",
        ]);
        // An input seek to zero can jump to a later index entry on FLV.
        // Leave preroll for the selected stream, then trim on the output.
        let seek = (begin - 3.).max(0.);
        if seek > 0. {
            cmd.args(["-ss", &format!("{seek:.9}")]);
        }
        cmd.args([
            "-i",
            &self.path,
            "-ss",
            &format!("{:.9}", begin - seek),
            "-map",
            &format!("0:a:{}", self.ordinal),
            "-vn",
            "-sn",
            "-dn",
            "-af",
            "aresample=48000:async=1:first_pts=0",
            "-ac",
            "2",
            "-t",
            &format!("{span:.9}"),
            "-f",
            "f32le",
            "pipe:1",
        ]);
        let bytes = crate::process::capture(
            &mut cmd,
            Duration::from_secs(4),
            FALLBACK_PAGE as usize * 8 + 65536,
            cancel,
        )?;
        if bytes.len() % 8 != 0 {
            return Err("truncated stereo PCM frame".into());
        }
        let mut data = vec![[0.; 2]; FALLBACK_PAGE as usize];
        for (dst, src) in data.iter_mut().zip(bytes.as_chunks::<8>().0) {
            dst[0] = f32::from_le_bytes(src[..4].try_into().unwrap());
            dst[1] = f32::from_le_bytes(src[4..].try_into().unwrap());
        }
        Ok(Page { first, data })
    }

    fn read(
        &mut self,
        ffmpeg: &str,
        mut first: i64,
        mut dst: &mut [Stereo],
        cancel: impl Fn() -> bool,
    ) {
        while !dst.is_empty() && !cancel() && self.error.is_empty() {
            let cached = self
                .pages
                .iter()
                .position(|p| first >= p.first && first - p.first < p.data.len() as i64);
            let page = if let Some(index) = cached {
                self.pages.remove(index).unwrap()
            } else {
                match self.fetch(ffmpeg, first, &cancel) {
                    Ok(page) => page,
                    Err(error) => {
                        if !cancel() {
                            self.error = error;
                        }
                        return;
                    }
                }
            };
            let input = &page.data[(first - page.first) as usize..];
            let n = dst.len().min(input.len());
            dst[..n].copy_from_slice(&input[..n]);
            dst = &mut dst[n..];
            first += n as i64;
            self.pages.push_front(page);
            let cap = if self.fallback.is_empty() { 24 } else { 4 };
            self.pages.truncate(cap);
        }
    }
}

pub(super) struct Bank {
    sources: VecDeque<Source>,
    ffmpeg: String,
    unavailable: String,
    pub decoder: String,
    pub fallback: String,
    pub error: String,
    // Declared last so all COM readers drop before MFShutdown/CoUninitialize.
    #[cfg(windows)]
    _runtime: Option<mf::Runtime>,
}

impl Bank {
    pub fn new(ffmpeg: String) -> Self {
        #[cfg(windows)]
        let (runtime, unavailable) = match mf::Runtime::new() {
            Ok(r) => (Some(r), String::new()),
            Err(error) => (None, error.to_string()),
        };
        #[cfg(not(windows))]
        let unavailable = "no platform audio decoder registered".to_string();
        Self {
            sources: VecDeque::new(),
            ffmpeg,
            unavailable,
            decoder: String::new(),
            fallback: String::new(),
            error: String::new(),
            #[cfg(windows)]
            _runtime: runtime,
        }
    }

    // While paused we can negotiate the readers for an imminent play without
    // touching the device queue or launching an FFmpeg child.
    pub fn prime(&mut self, plan: &Plan, anchor: f64, cancel: impl Fn() -> bool) {
        let solo = plan.audio.iter().any(|c| c.solo);
        let audible = plan.audio.iter().filter(|c| {
            !c.muted
                && (!solo || c.solo)
                && c.timeline_in_ms as f64 <= anchor
                && anchor < c.timeline_out_ms as f64
        });
        for clip in audible.take(4) {
            if cancel() {
                break;
            }
            if self.sources.iter().all(|s| !s.matches(clip)) {
                self.sources
                    .push_front(Source::open(clip, &self.unavailable, &cancel));
                self.sources.truncate(READERS);
            }
        }
    }

    pub fn clear(&mut self) {
        self.sources.clear();
    }

    pub fn prepare(&mut self, plan: &Plan) {
        self.sources
            .retain(|s| s.error.is_empty() && plan.audio.iter().any(|a| s.matches(a)));
        self.decoder.clear();
        self.fallback.clear();
        self.error.clear();
    }
}

impl Pcm for Bank {
    fn read(
        &mut self,
        clip: &AudioClip,
        first: i64,
        out: &mut [Stereo],
        cancel: impl Fn() -> bool,
    ) {
        out.fill([0.; 2]);
        if first < 0 || out.is_empty() || cancel() {
            return;
        }
        let mut source = match self.sources.iter().position(|s| s.matches(clip)) {
            Some(i) => self.sources.remove(i).unwrap(),
            None => Source::open(clip, &self.unavailable, &cancel),
        };
        source.read(&self.ffmpeg, first, out, cancel);
        let name = if source.fallback.is_empty() {
            "Media Foundation"
        } else {
            "FFmpeg"
        };
        if self.decoder.is_empty() {
            self.decoder = name.into();
        } else if self.decoder != name && !self.decoder.contains('+') {
            self.decoder = "Media Foundation + FFmpeg".into();
        }
        if !source.fallback.is_empty() {
            self.fallback.clone_from(&source.fallback);
        }
        if !source.error.is_empty() {
            self.error.clone_from(&source.error);
        }
        self.sources.push_front(source);
        self.sources.truncate(READERS);
        for sample in out.iter_mut().flatten() {
            if !sample.is_finite() {
                *sample = 0.;
            }
        }
    }
}
