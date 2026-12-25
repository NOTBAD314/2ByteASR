//! A core that runs in another process: one JSON object per line each way.
//!
//! Requests: `capabilities`, `open`, `submit`, `reopen`, `copy_project`,
//! `read_copy`. Every reply is `{"ok": ...}` or `{"fault": "..."}`. The
//! protocol is documented in README.md, so a Rust core can be connected with
//! a small `main` even when it cannot be linked into this workspace.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command as Process, Stdio};
use tl_contract::*;

pub struct PipeCore {
    program: Vec<String>,
    child: Child,
    input: ChildStdin,
    output: BufReader<ChildStdout>,
    capabilities: Capabilities,
    revision: u64,
    project: Option<Project>,
    broken: bool,
}

impl PipeCore {
    pub fn start(program: &[String]) -> Result<PipeCore, CoreFault> {
        let fault = |e: &dyn std::fmt::Display| CoreFault(format!("cannot start {program:?}: {e}"));
        let mut child = Process::new(&program[0]).args(&program[1..]).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().map_err(|e| fault(&e))?;
        let (input, output) = (child.stdin.take().unwrap(), BufReader::new(child.stdout.take().unwrap()));
        let mut core = PipeCore { program: program.to_vec(), child, input, output, capabilities: Default::default(), revision: 0, project: None, broken: false };
        let hello = core.ask(json!({"ask": "capabilities"}))?;
        core.capabilities = serde_json::from_value(hello).map_err(|e| fault(&e))?;
        Ok(core)
    }

    fn ask(&mut self, request: Value) -> Result<Value, CoreFault> {
        let line = self.exchange(&request).map_err(|e| {
            self.broken = true;
            CoreFault(format!("{}: {e}", self.program[0]))
        })?;
        let mut reply: Value = serde_json::from_str(&line).map_err(|e| CoreFault(format!("not JSON: {e}: {line:.200}")))?;
        match reply.get_mut("ok") {
            Some(v) => Ok(v.take()),
            None => Err(CoreFault(reply["fault"].as_str().unwrap_or("a reply without ok or fault").to_string())),
        }
    }

    fn exchange(&mut self, request: &Value) -> std::io::Result<String> {
        serde_json::to_writer(&mut self.input, request)?;
        self.input.write_all(b"\n")?;
        self.input.flush()?;
        let mut line = String::new();
        if self.output.read_line(&mut line)? == 0 {
            let status = self.child.wait()?;
            return Err(std::io::Error::other(format!("the core exited: {status}")));
        }
        Ok(line)
    }

    fn take(&mut self, mut reply: Value) -> Result<Value, CoreFault> {
        if let Some(r) = reply["revision"].as_u64() {
            self.revision = r;
        }
        if !reply["project"].is_null() {
            let p = reply["project"].take();
            self.project = Some(serde_json::from_value(p).map_err(|e| CoreFault(format!("project is not in the contract: {e}")))?);
        }
        Ok(reply)
    }
}

impl TimelineCore for PipeCore {
    fn capabilities(&self) -> Capabilities {
        self.capabilities.clone()
    }

    fn open(&mut self, project: &Project) -> Result<(), CoreFault> {
        if self.broken {
            let program = self.program.clone();
            *self = PipeCore::start(&program)?;
        }
        let r = self.ask(json!({"ask": "open", "project": project}))?;
        self.take(r)?;
        Ok(())
    }

    fn revision(&self) -> u64 {
        self.revision
    }

    fn submit(&mut self, envelope: &Envelope) -> Result<Outcome, CoreFault> {
        let r = self.ask(json!({"ask": "submit", "envelope": envelope}))?;
        let mut r = self.take(r)?;
        serde_json::from_value(r["answer"].take()).map_err(|e| CoreFault(format!("answer is not in the contract: {e}")))
    }

    fn read(&mut self) -> Result<Project, CoreFault> {
        self.project.clone().ok_or_else(|| CoreFault("the core has not shown a project yet".into()))
    }

    fn reopen(&mut self) -> Result<(), CoreFault> {
        let r = self.ask(json!({"ask": "reopen"}))?;
        self.take(r)?;
        Ok(())
    }

    fn copy_project(&mut self) -> Result<(), CoreFault> {
        self.ask(json!({"ask": "copy_project"})).map(|_| ())
    }

    fn read_copy(&mut self) -> Result<Project, CoreFault> {
        let mut r = self.ask(json!({"ask": "read_copy"}))?;
        serde_json::from_value(r["project"].take()).map_err(|e| CoreFault(format!("project is not in the contract: {e}")))
    }
}

impl Drop for PipeCore {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
