//! One worker per export. Each owner reaps its own child on cancellation.
use anyhow::{Context, Result, bail, ensure};
use serde_json::json;
use std::{
    io::{self, BufRead, BufReader, Read, Write},
    process::{Child, Command, Stdio},
    sync::{Mutex, OnceLock, mpsc},
    thread,
    time::{Duration, Instant, SystemTime},
};

static STOP: OnceLock<String> = OnceLock::new();
static TOTAL: OnceLock<u64> = OnceLock::new();
static ENCODING: Mutex<(Option<Instant>, u64)> = Mutex::new((None, 0));

pub fn stop(reason: String) {
    let _ = STOP.set(reason);
}

pub fn check() -> Result<()> {
    if let Some(reason) = STOP.get() {
        bail!("{reason}");
    }
    Ok(())
}

#[cfg(windows)]
fn contain_worker() -> Result<()> {
    use std::os::windows::io::{FromRawHandle, OwnedHandle};
    use windows_sys::Win32::System::{JobObjects::*, Threading::GetCurrentProcess};
    // SAFETY: null security attributes create a non-inheritable handle. The
    // kernel copies the full limits struct synchronously. Assign the worker
    // before any spawn so even a crash during spawn cannot orphan FFmpeg.
    unsafe {
        let raw = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if raw.is_null() {
            return Err(io::Error::last_os_error()).context("CreateJobObjectW");
        }
        let job = OwnedHandle::from_raw_handle(raw);
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            raw,
            JobObjectExtendedLimitInformation,
            (&raw const limits).cast(),
            size_of_val(&limits) as u32,
        ) == 0
            || AssignProcessToJobObject(raw, GetCurrentProcess()) == 0
        {
            return Err(io::Error::last_os_error())
                .context("cannot contain renderer in Windows job");
        }
        // The OS must close this sole handle on process exit, never earlier.
        std::mem::forget(job);
    }
    Ok(())
}

fn cancelled(line: &str) -> bool {
    line.trim() == "cancel"
        || serde_json::from_str::<serde_json::Value>(line).is_ok_and(|v| v["command"] == "cancel")
}

pub fn init(total_frames: u64) -> Result<()> {
    ensure!(
        TOTAL.set(total_frames).is_ok(),
        "worker already initialized"
    );
    #[cfg(windows)]
    contain_worker()?;
    thread::Builder::new().name("control".into()).spawn(|| {
        // EOF also means standalone invocation with redirected stdin.
        for line in io::stdin().lock().lines().map_while(Result::ok) {
            if cancelled(&line) {
                stop("cancelled".into());
                break;
            }
        }
        if std::env::var("TWOBYTE_RENDER_PIPE").as_deref() == Ok("1") {
            stop("cancelled".into());
        }
    })?;
    Ok(())
}

// Windows quotes argv[0] and empty/whitespace arguments. Backslashes
// preceding quotes (including a closing quote) must be doubled.
fn command_units(cmd: &Command) -> usize {
    std::iter::once(cmd.get_program())
        .chain(cmd.get_args())
        .enumerate()
        .map(|(i, arg)| {
            let s = arg.to_string_lossy();
            let quote = i == 0 || s.is_empty() || s.contains([' ', '\t']);
            let mut units = usize::from(i != 0) + s.encode_utf16().count() + 2 * usize::from(quote);
            let mut slashes = 0;
            for b in s.bytes() {
                if b == b'"' {
                    units += slashes + 1;
                }
                slashes = if b == b'\\' { slashes + 1 } else { 0 };
            }
            units + if quote { slashes } else { 0 }
        })
        .sum::<usize>()
        + 1
}

#[derive(Default, Clone, Copy)]
struct Sample {
    frame: u64,
    time: u64,
    speed: Option<f64>,
}

impl Sample {
    fn parse(&mut self, line: &str) -> bool {
        let Some((key, value)) = line.split_once('=') else {
            return false;
        };
        let v = value.trim();
        match key {
            "frame" => self.frame = v.parse().unwrap_or(self.frame),
            "out_time_us" => self.time = v.parse().unwrap_or(self.time),
            "speed" => self.speed = v.trim_end_matches('x').parse().ok(),
            "progress" => return true,
            _ => (),
        }
        false
    }
}

struct Report<'a> {
    stage: &'a str,
    id: usize,
    pid: u32,
    units: usize,
    last: Sample,
    updated: Option<u128>,
    active: Instant,
}

impl Report<'_> {
    fn emit(&mut self, status: &str, next: Sample) -> Result<()> {
        let delta = next.frame.saturating_sub(self.last.frame);
        if delta > 0 || next.time > self.last.time {
            self.active = Instant::now();
            self.updated = Some(
                SystemTime::now()
                    .duration_since(SystemTime::UNIX_EPOCH)?
                    .as_millis(),
            );
        }
        self.last = next;
        // Serialize aggregation and emission together to keep frames monotone.
        let mut agg = ENCODING.lock().unwrap();
        let total = TOTAL.get().copied().unwrap_or_default();
        let eta = if self.stage == "encode" {
            agg.1 += delta;
            let elapsed = agg
                .0
                .get_or_insert_with(Instant::now)
                .elapsed()
                .as_secs_f64();
            (agg.1 != 0).then(|| elapsed * total.saturating_sub(agg.1) as f64 / agg.1 as f64)
        } else {
            None
        };
        let event = json!({"event":"progress", "stage":self.stage, "id":self.id, "pid":self.pid,
            "command_utf16":self.units, "status":status, "frames":agg.1, "total_frames":total,
            "frame":next.frame, "out_time_us":next.time, "speed":next.speed, "eta_s":eta,
            "last_progress_ms":self.updated});
        writeln!(io::stdout().lock(), "{event}")?;
        Ok(())
    }
}

fn drain(mut out: impl Read, progress: bool, tx: mpsc::Sender<Sample>) -> io::Result<String> {
    if !progress {
        let mut s = String::new();
        out.read_to_string(&mut s)?;
        return Ok(s);
    }
    let mut sample = Sample::default();
    for line in BufReader::new(out).lines() {
        if sample.parse(&line?) && tx.send(sample).is_err() {
            break;
        }
    }
    Ok(String::new())
}

fn stderr_tail(mut input: impl Read) -> io::Result<String> {
    let mut tail = Vec::new();
    let mut buf = [0; 8192];
    loop {
        let n = input.read(&mut buf)?;
        if n == 0 {
            return Ok(String::from_utf8_lossy(&tail).into_owned());
        }
        tail.extend_from_slice(&buf[..n]);
        tail.drain(..tail.len().saturating_sub(65536));
    }
}

struct OwnedChild(Child);
impl Drop for OwnedChild {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn supervise(mut cmd: Command, stage: &str, id: usize) -> Result<String> {
    check()?;
    let units = command_units(&cmd);
    // Keep command_utf16 comparable across hosts. Only CreateProcessW takes
    // a single quoted UTF-16 command line. On Unix, spawn checks argv + env.
    #[cfg(windows)]
    ensure!(
        units <= 32767,
        "{stage} {id}: command too long ({units} UTF-16 units)"
    );
    #[cfg(windows)]
    std::os::windows::process::CommandExt::creation_flags(&mut cmd, 0x08000000); // CREATE_NO_WINDOW
    let mut owner = OwnedChild(
        cmd.stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .with_context(|| {
                format!(
                    "{stage} {id}: spawn {:?} ({units} UTF-16 units)",
                    cmd.get_program()
                )
            })?,
    );
    let child = &mut owner.0;
    let mut report = Report {
        stage,
        id,
        pid: child.id(),
        units,
        last: Sample::default(),
        updated: None,
        active: Instant::now(),
    };
    let (tx, rx) = mpsc::channel();
    let out = child.stdout.take().unwrap();
    let err = child.stderr.take().unwrap();
    let progress = matches!(stage, "encode" | "audio" | "mux");
    let stdout = thread::Builder::new().spawn(move || drain(out, progress, tx))?;
    let stderr = thread::Builder::new().spawn(move || stderr_tail(err))?;
    report.emit("started", report.last)?;
    let status = loop {
        for sample in rx.try_iter() {
            report.emit("running", sample)?;
        }
        if let Some(status) = child.try_wait()? {
            break status;
        }
        if report.active.elapsed() > Duration::from_secs(180) {
            stop(format!("{stage} {id}: no progress for 180 seconds"));
        }
        if STOP.get().is_some() {
            child.kill()?;
            break child.wait()?;
        }
        thread::sleep(Duration::from_millis(25));
    };
    let output = stdout
        .join()
        .map_err(|_| anyhow::anyhow!("stdout reader panicked"))??;
    let errors = stderr
        .join()
        .map_err(|_| anyhow::anyhow!("stderr reader panicked"))??;
    for sample in rx.try_iter() {
        report.emit("running", sample)?;
    }
    if !status.success() {
        stop(format!("{stage} {id}: {status}: {errors}"));
    }
    let state = match STOP.get().map(String::as_str) {
        Some("cancelled") => "cancelled",
        Some(_) => "failed",
        None => "exited",
    };
    report.emit(state, report.last)?;
    check()?;
    Ok(output)
}

pub fn run(cmd: Command, stage: &str, id: usize) -> Result<String> {
    supervise(cmd, stage, id).inspect_err(|e| stop(format!("{e:#}")))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn records() {
        let mut s = Sample::default();
        for line in [
            "frame= 34",
            "out_time_us=300000",
            "speed= 2.4x",
            "out_time_us=N/A",
        ] {
            assert!(!s.parse(line));
        }
        assert!(s.parse("progress=end"));
        assert_eq!((s.frame, s.time, s.speed), (34, 300000, Some(2.4)));
    }
    #[test]
    fn control() {
        assert!(cancelled(" cancel\r"));
        assert!(cancelled(r#"{"command":"cancel"}"#));
        assert!(!cancelled(r#"{"comment":"cancel"}"#));
    }
    #[test]
    fn command_size() {
        let mut cmd = Command::new("exe");
        cmd.args(["", "a b\\", "😀"]);
        assert_eq!(command_units(&cmd), 5 + 3 + 8 + 3 + 1);
    }
    #[test]
    fn create_process_limit_is_windows_only() {
        // No child runs. A missing executable distinguishes reaching spawn
        // from rejecting a valid Unix argument at the Windows boundary.
        let dir = tempfile::tempdir().unwrap();
        for units in [32767, 32768] {
            let mut cmd = Command::new(dir.path().join("missing"));
            cmd.arg("x".repeat(units - command_units(&cmd) - 1));
            assert_eq!(command_units(&cmd), units);
            let error = supervise(cmd, "probe", 0).unwrap_err().to_string();
            let expected = if cfg!(windows) && units > 32767 {
                "command too long"
            } else {
                "spawn"
            };
            assert!(error.contains(expected), "{error}");
        }
    }
    #[test]
    fn bounded_errors() {
        let mut data = vec![0; 100000];
        data.extend_from_slice(b"fatal");
        let s = stderr_tail(&data[..]).unwrap();
        assert_eq!(s.len(), 65536);
        assert!(s.ends_with("fatal"));
    }
}
