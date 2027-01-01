//! Optional in-process driver. The shipping worker keeps its original IPC boundary.
//! A pinned initial document takes the place of the worker's read-locked input file.
#![cfg(feature = "in-process")]

mod allocation;
mod rescue;
include!("document_core.rs");

use anyhow::Result;
use serde_json::Value;
use std::path::Path;

pub use rescue::serve as serve_rescue;
pub use session::Session;
pub use store::recover;

pub struct StudioDriver {
    studio: studio::Studio,
    doc: Document,
}

/// All deferred drops submitted before this call have run when it returns.
pub fn drain_deferred() -> Result<()> {
    let (send, receive) = std::sync::mpsc::channel();
    beside::run(move || {
        let _ = send.send(());
    });
    Ok(receive.recv_timeout(std::time::Duration::from_secs(5))?)
}

impl StudioDriver {
    pub fn open(bytes: &[u8]) -> Result<Self> {
        let doc = model::parse(bytes)?;
        Ok(Self {
            studio: studio::Studio::with_anchor(&doc),
            doc,
        })
    }

    pub fn snapshot(&self) -> Result<Value> {
        self.doc.studio_snapshot()
    }

    pub fn status(&self) -> Value {
        self.studio.status()
    }

    pub fn ticket(&self) -> Result<Vec<u8>> {
        studio_ticket::encode_for_driver(&self.doc, &self.studio)
    }

    pub fn apply(&mut self, request: &Value) -> Result<Value> {
        let (reply, _) = self.studio.apply(request, &mut self.doc, Path::new(""))?;
        Ok(reply)
    }

    pub fn delta(before: &Value, after: &Value) -> Vec<Value> {
        let mut records = vec![];
        model::differences(before, after, &mut vec![], &mut records);
        records
    }
}
