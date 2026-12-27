//! One JSON object per line in, one per line out, in the order they were asked. docs/CONTRACT.md lists them.
//!
//! Requests are read while a search runs, so `cancel` and the updates behind it do not wait for the whole queue.

use serde_json::{Value, json};
use ss_core::service::{read, reply};
use ss_core::{Engine, Index};
use std::collections::HashMap;
use std::io::{BufRead, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, mpsc};

/// Writing a file is for this program alone; the engine itself knows no paths.
fn save(engine: &Engine, message: &Value) -> Result<Value, String> {
    let path = message["path"].as_str().ok_or("save needs a path")?;
    engine.save(path.as_ref()).map(|bytes| json!({ "bytes": bytes })).map_err(|e| format!("{path}: {e}"))
}

pub fn serve(index: Option<PathBuf>, glossaries: &[PathBuf]) -> Result<(), String> {
    let opened = match &index {
        // A cache that cannot be used is left out, and `hello` shows an empty list: the host sends its projects again.
        Some(path) if path.exists() => Index::open(path).unwrap_or_else(|e| { eprintln!("{}: {e}", path.display()); Index::new() }),
        _ => Index::new(),
    };
    let engine = Engine::new(opened, crate::glossary(glossaries, &[])?);
    let waiting: Arc<Mutex<HashMap<String, Arc<AtomicBool>>>> = Default::default();
    let (send, receive) = mpsc::channel::<(Value, Value, Arc<AtomicBool>)>();
    let reader = waiting.clone();
    // Detached on purpose: it ends with the input.
    std::thread::spawn(move || {
        for line in std::io::stdin().lock().lines() {
            let Ok(line) = line else { return };
            if line.trim().is_empty() {
                continue;
            }
            let message: Value = serde_json::from_str(&line).unwrap_or(Value::Null);
            let id = message.get("id").cloned().unwrap_or(Value::Null);
            if message["do"] == "cancel" {
                if let Some(flag) = reader.lock().unwrap().get(&message["target"].to_string()) {
                    flag.store(true, Ordering::Relaxed);
                }
                continue;
            }
            let flag = Arc::new(AtomicBool::new(false));
            reader.lock().unwrap().insert(id.to_string(), flag.clone());
            if send.send((id, message, flag)).is_err() {
                return;
            }
        }
    });
    let mut out = std::io::stdout().lock();
    for (id, message, flag) in receive {
        let result = if message["do"] == "save" { save(&engine, &message) } else { read(message).and_then(|r| reply(&engine, r, &flag)) };
        waiting.lock().unwrap().remove(&id.to_string());
        let line = match result {
            Ok(value) => json!({ "id": id, "ok": value }),
            Err(error) => json!({ "id": id, "error": error }),
        };
        if writeln!(out, "{line}").and_then(|()| out.flush()).is_err() {
            break; // Nobody listens any more.
        }
    }
    if let Some(path) = index {
        engine.save(&path).map_err(|e| format!("{}: {e}", path.display()))?;
    }
    Ok(())
}
