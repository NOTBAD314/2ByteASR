//! The S01 reader and publisher are Python code. Exercise those exact implementations
//! via one bounded, offline subprocess rather than a second Rust imitation of the format.
use super::Turn;
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    io::{BufRead, BufReader, Write},
    path::Path,
    process::{Child, Command, Stdio},
    sync::mpsc::{self, Receiver},
    thread,
    time::{Duration, Instant},
};

#[derive(Default)]
pub struct Bridge(Option<Worker>);

#[test]
fn rotating_backups_hold_the_last_committed_version() -> Result<()> {
    let mut worker = Worker::open()?;
    let outcome = worker.ask(&json!({"op":"Rotation","now":crate::scene::film(13)}))?;
    ensure!(outcome["outcome"] == "rotated", "{outcome}");
    Ok(())
}

struct Worker {
    child: Child,
    requests: Option<mpsc::Sender<Vec<u8>>>,
    replies: Receiver<std::io::Result<String>>,
}

impl Worker {
    fn open() -> Result<Self> {
        let here = Path::new(env!("CARGO_MANIFEST_DIR"));
        let python = std::env::var_os("TB_CHAOS_PYTHON").unwrap_or_else(|| {
            let rel = if cfg!(windows) {
                ".venv-main/Scripts/python.exe"
            } else {
                ".venv-main/bin/python"
            };
            [here.join("../.."), here.join("../../../..")]
                .into_iter()
                .map(|root| root.join(rel))
                .find(|path| path.is_file())
                .map(|path| path.into_os_string())
                .unwrap_or_else(|| "python".into())
        });
        let mut child = Command::new(python)
            .args(["-X", "utf8", "-u"])
            .arg(here.join("checkpoint.py"))
            .current_dir(here.join("../.."))
            .env_remove("TWOBYTEASR_REAL_DATA")
            .env_remove("TWOBYTE_UNIFIED_STUDIO")
            .env("QT_QPA_PLATFORM", "offscreen")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()?;
        let out = child.stdout.take().context("missing stdout")?;
        let mut stdin = child.stdin.take().context("missing stdin")?;
        let (requests, input) = mpsc::channel::<Vec<u8>>();
        // A worker hanging during import may not consume even the first request.
        // Bound both halves of the pipe by the reply deadline.
        thread::spawn(move || {
            for bytes in input {
                if stdin.write_all(&bytes).and_then(|_| stdin.flush()).is_err() {
                    break;
                }
            }
        });
        let (tx, replies) = mpsc::channel();
        thread::spawn(move || {
            for line in BufReader::new(out).lines() {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
        Ok(Self {
            child,
            requests: Some(requests),
            replies,
        })
    }

    fn ask(&mut self, value: &Value) -> Result<Value> {
        let mut bytes = serde_json::to_vec(value)?;
        bytes.push(b'\n');
        self.requests
            .as_ref()
            .context("missing checkpoint pipe")?
            .send(bytes)?;
        let line = self.replies.recv_timeout(Duration::from_secs(30))??;
        serde_json::from_str(&line).with_context(|| format!("checkpoint reply: {line}"))
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        drop(self.requests.take());
        let end = Instant::now() + Duration::from_secs(3);
        while matches!(self.child.try_wait(), Ok(None)) && Instant::now() < end {
            thread::sleep(Duration::from_millis(10));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Bridge {
    pub fn check(
        &mut self,
        t: Turn,
        previous: &Value,
        current: &Value,
        saved: bool,
        ticket: Option<Vec<u8>>,
    ) -> Result<String> {
        if self.0.is_none() {
            self.0 = Some(Worker::open()?);
        }
        let q = json!({"op":format!("{:?}",t.op),"bits":t.bits,"before":previous,"now":current,"saved":saved,"ticket":ticket});
        let reply = self.0.as_mut().unwrap().ask(&q);
        if reply.is_err() {
            self.0 = None;
        }
        let reply = reply?;
        ensure!(
            reply["error"].is_null(),
            "I15 {}: {}",
            reply["where"],
            reply["error"]
        );
        Ok(reply["outcome"]
            .as_str()
            .context("missing outcome")?
            .to_owned())
    }
}
