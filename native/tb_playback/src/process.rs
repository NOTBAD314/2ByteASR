//! Small, bounded probes and fallback PCM reads. Never run on a device thread.
use std::io::Read;
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

pub fn capture(
    cmd: &mut Command,
    timeout: Duration,
    max_bytes: usize,
    cancelled: impl Fn() -> bool,
) -> Result<Vec<u8>, String> {
    if cancelled() {
        return Err("cancelled".into());
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("start decoder: {e}"))?;
    let out = child.stdout.take().expect("piped stdout");
    let start = Instant::now();
    let reader = thread::Builder::new()
        .name("tb-pcm-read".into())
        .spawn(move || {
            let mut data = Vec::new();
            out.take((max_bytes as u64).saturating_add(1))
                .read_to_end(&mut data)?;
            Ok::<_, std::io::Error>(data)
        })
        .map_err(|e| {
            let _ = child.kill();
            let _ = child.wait();
            format!("read decoder: {e}")
        })?;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Ok(status),
            Err(e) => break Err(e.to_string()),
            Ok(None) => {}
        }
        if cancelled() {
            break Err("cancelled".into());
        }
        if start.elapsed() >= timeout {
            break Err("decoder timed out".into());
        }
        thread::sleep(Duration::from_millis(2));
    };
    if status.is_err() {
        let _ = child.kill();
        let _ = child.wait();
    }
    let data = reader
        .join()
        .map_err(|_| "decoder reader failed")?
        .map_err(|e| e.to_string())?;
    let status = status?;
    if data.len() > max_bytes {
        Err("decoder output exceeds requested window".into())
    } else if !status.success() {
        Err(format!("decoder exited {status}"))
    } else {
        Ok(data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bounded_and_cancelled() {
        let exe = std::env::current_exe().unwrap();
        assert!(
            capture(&mut Command::new(&exe), Duration::ZERO, 10, || true)
                .unwrap_err()
                .contains("cancelled")
        );
        assert!(
            capture(
                Command::new(&exe).arg("--list"),
                Duration::from_secs(4),
                5,
                || false
            )
            .is_err()
        );
        let data = capture(
            Command::new(&exe).arg("--list"),
            Duration::from_secs(4),
            1024 * 64,
            || false,
        )
        .unwrap();
        assert!(
            String::from_utf8(data)
                .unwrap()
                .contains("bounded_and_cancelled")
        );
    }
}
