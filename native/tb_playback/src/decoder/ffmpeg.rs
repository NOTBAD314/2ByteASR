//! One streaming child per active fallback reader. Do not build a synthetic
//! clock from average_frame_rate: convert the filter time base to microseconds
//! and pair each showinfo record with exactly one raw frame. With -copyts and
//! -start_at_zero the timestamps keep audio/video offsets, including on seek.
use super::{DecoderBackend, Frame, Pixels, default_709, frame_size};
use crossbeam_channel::{Receiver, RecvTimeoutError, Sender, bounded};
use std::{
    io::{BufRead, BufReader, Read},
    process::{Child, ChildStderr, ChildStdout, Command, Stdio},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};

pub(super) struct Reader {
    path: String,
    exe: String,
    cancel: Arc<AtomicBool>,
    stream: Option<Stream>,
    eof: bool,
    first_after_seek: Option<i64>,
}

impl Reader {
    pub(super) fn new(path: &str, exe: &str, cancel: Arc<AtomicBool>) -> Self {
        Self {
            path: path.into(),
            exe: exe.into(),
            cancel,
            stream: None,
            eof: false,
            first_after_seek: None,
        }
    }
}

impl DecoderBackend for Reader {
    fn backend(&self) -> &str {
        "ffmpeg-nv12"
    }
    fn fallback_reason(&self) -> &str {
        ""
    }

    fn seek(&mut self, target_us: i64) -> Result<(), String> {
        self.stream = None;
        if self.cancel.load(Ordering::Acquire) {
            return Err("video decode cancelled".into());
        }
        self.eof = false;
        self.first_after_seek = Some(target_us.max(0));
        self.stream = Some(Stream::start(&self.exe, &self.path, target_us.max(0))?);
        Ok(())
    }

    fn next_frame(&mut self) -> Result<Option<Frame>, String> {
        if self.eof {
            return Ok(None);
        }
        if self.stream.is_none() {
            self.seek(0)?;
        }
        loop {
            let result = self.stream.as_mut().unwrap().read(&self.cancel);
            // Broken or coarse indexes sometimes land after the requested
            // picture. Back off, but never fabricate a frame at the request.
            if let Some(t) = self.first_after_seek.take()
                && t > 0
                && matches!(&result, Ok(frame) if frame.as_ref().is_none_or(|f| f.pts_us > t))
            {
                let earlier = t.saturating_sub(1_000_000).max(0);
                self.seek(earlier)?;
                self.first_after_seek = None;
                continue;
            }
            if !matches!(&result, Ok(Some(_))) {
                self.eof = true;
                self.stream = None;
            }
            return result;
        }
    }
}

type Image = Result<Frame, String>;

struct Stream {
    child: Child,
    frames: Option<Receiver<Image>>,
    workers: Vec<JoinHandle<()>>,
}

impl Stream {
    fn start(exe: &str, path: &str, target_us: i64) -> Result<Self, String> {
        let mut cmd = Command::new(exe);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        }
        cmd.stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .args([
                "-nostdin",
                "-hide_banner",
                "-nostats",
                "-loglevel",
                "info",
                "-protocol_whitelist",
                "file,pipe",
                "-copyts",
                "-start_at_zero",
                "-threads",
                "4",
                "-filter_threads",
                "2",
            ]);
        if target_us > 0 {
            cmd.args(["-ss", &format!("{target_us}us"), "-noaccurate_seek"]);
        }
        cmd.arg("-i").arg(path).args([
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-vf",
            "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=nv12,settb=AVTB,showinfo=checksum=0",
            "-c:v",
            "rawvideo",
            "-threads",
            "1",
            "-fps_mode",
            "passthrough",
            "-noautoscale",
            "-flush_packets",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]);
        let child = cmd
            .spawn()
            .map_err(|e| format!("start video FFmpeg: {e}"))?;
        let (tx, frames) = bounded(2);
        let (metadata, rx) = bounded(16);
        let mut stream = Self {
            child,
            frames: Some(frames),
            workers: Vec::new(),
        };
        let err = stream.child.stderr.take().unwrap();
        let out = stream.child.stdout.take().unwrap();
        stream.workers.push(
            thread::Builder::new()
                .name("video-pts".into())
                .spawn(move || timestamps(err, metadata))
                .map_err(|e| e.to_string())?,
        );
        stream.workers.push(
            thread::Builder::new()
                .name("video-nv12".into())
                .spawn(move || pictures(out, rx, tx))
                .map_err(|e| e.to_string())?,
        );
        Ok(stream)
    }

    fn read(&mut self, cancel: &AtomicBool) -> Result<Option<Frame>, String> {
        let deadline = Instant::now() + Duration::from_secs(4);
        loop {
            if cancel.load(Ordering::Acquire) {
                return Err("video decode cancelled".into());
            }
            if Instant::now() >= deadline {
                return Err("video FFmpeg frame timed out".into());
            }
            match self
                .frames
                .as_ref()
                .unwrap()
                .recv_timeout(Duration::from_millis(10))
            {
                Ok(frame) => return frame.map(Some),
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => {
                    match self.child.try_wait().map_err(|e| e.to_string())? {
                        Some(status) if status.success() => return Ok(None),
                        Some(status) => return Err(format!("video FFmpeg failed: {status}")),
                        None => thread::sleep(Duration::from_millis(1)),
                    }
                }
            }
        }
    }
}

impl Drop for Stream {
    fn drop(&mut self) {
        // Release back-pressure first (including a paused full queue), then
        // close both pipes by terminating the child before joining the readers.
        self.frames.take();
        let _ = self.child.kill();
        let _ = self.child.wait();
        for worker in self.workers.drain(..) {
            let _ = worker.join();
        }
    }
}

#[derive(Debug)]
struct Stamp {
    pts: i64,
    duration: i64,
    key: bool,
    width: u32,
    height: u32,
    bt709: bool,
    full: bool,
}

fn field<'a>(line: &'a str, key: &str) -> Option<&'a str> {
    let (_, value) = line.split_once(key)?;
    value.split_whitespace().next()
}

impl Stamp {
    fn parse(line: &str) -> Option<Self> {
        let (w, h) = field(line, " s:")?.split_once('x')?;
        let (width, height) = (w.parse().ok()?, h.parse().ok()?);
        Some(Self {
            pts: field(line, " pts:")?.parse().ok()?,
            duration: field(line, " duration:")
                .and_then(|s| s.parse().ok())
                .unwrap_or(0),
            key: field(line, " iskey:") == Some("1"),
            width,
            height,
            bt709: default_709(width, height),
            full: false,
        })
    }

    fn color(&mut self, line: &str) {
        self.full = field(line, " color_range:") == Some("pc");
        self.bt709 = match field(line, " color_space:") {
            Some("bt709") => true,
            Some("bt470bg" | "smpte170m" | "fcc") => false,
            _ => self.bt709,
        };
    }

    fn picture(self, out: &mut ChildStdout) -> Image {
        let mut bytes = vec![0u8; frame_size(self.width, self.height)?];
        out.read_exact(&mut bytes)
            .map_err(|e| format!("truncated FFmpeg picture: {e}"))?;
        Ok(Frame {
            pts_us: self.pts,
            duration_us: self.duration.max(0),
            keyframe: self.key,
            width: self.width,
            height: self.height,
            bt709: self.bt709,
            full_range: self.full,
            pixels: Pixels::Nv12(bytes),
        })
    }
}

fn timestamps(err: ChildStderr, tx: Sender<Result<Stamp, String>>) {
    let mut pending = None;
    let mut line = Vec::new();
    let mut lines = BufReader::new(err);
    loop {
        line.clear();
        // An encoder can put a long binary SEI dump into this log. Ignore
        // unrelated records without retaining an unbounded diagnostic string.
        match lines.by_ref().take(64 * 1024).read_until(b'\n', &mut line) {
            Ok(0) => break,
            Err(e) => {
                let _ = tx.send(Err(e.to_string()));
                return;
            }
            _ => {}
        }
        if !line.starts_with(b"[Parsed_showinfo_") {
            continue;
        }
        let line = String::from_utf8_lossy(&line);
        if line.contains(" n:") && line.contains(" pts:") {
            if let Some(previous) = pending.take()
                && tx.send(Ok(previous)).is_err()
            {
                return;
            }
            pending = Stamp::parse(&line);
            if pending.is_none() {
                let _ = tx.send(Err("invalid FFmpeg video timestamp".into()));
                return;
            }
        } else if line.contains(" color_range:")
            && let Some(mut stamp) = pending.take()
        {
            stamp.color(&line);
            if tx.send(Ok(stamp)).is_err() {
                return;
            }
        }
    }
    if let Some(last) = pending {
        let _ = tx.send(Ok(last));
    }
}

fn pictures(mut out: ChildStdout, rx: Receiver<Result<Stamp, String>>, tx: Sender<Image>) {
    for stamp in rx {
        let result = stamp.and_then(|s| s.picture(&mut out));
        let failed = result.is_err();
        if tx.send(result).is_err() || failed {
            return;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn integer_timestamps_are_not_rounded_log_seconds() {
        let mut stamp = Stamp::parse("[Parsed_showinfo_1 @ x] n: 321 pts: 90123234567 pts_time:90123.2 duration: 16667 duration_time:0.016667 fmt:nv12 s:1920x1080 i:P iskey:1 type:I").unwrap();
        stamp.color(
            "[Parsed_showinfo_1 @ x] color_range:pc color_space:smpte170m color_primaries:unknown",
        );
        assert_eq!((stamp.pts, stamp.duration), (90_123_234_567, 16667));
        assert!(stamp.full && !stamp.bt709 && stamp.key);
        assert!(Stamp::parse(" n: 0 pts: NOPTS s:4x4").is_none());
    }
}
