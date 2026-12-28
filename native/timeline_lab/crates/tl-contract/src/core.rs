//! What a core has to offer to be tested, in process or over a pipe.

use crate::{Command, Id, Project};
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;

/// One submission. `request_id` belongs to one command: sending the same
/// command again under it changes nothing, sending another one is refused.
/// Each commit adds one to the revision, nothing else does. ASSUMED: the shipping application calls its commands
/// directly and has no such envelope; this is the shape the Rust core is
/// expected to offer to a UI, an assistant and background jobs alike.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Envelope {
    pub project_id: Id,
    pub base_revision: u64,
    pub request_id: Id,
    pub command: Command,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RejectCode {
    /// The named object is not in the project (any more).
    NotFound,
    Locked,
    /// The result would overlap a neighbour on the same lane.
    Collision,
    /// The point is on an edge, or there is nothing under it.
    Boundary,
    /// Outside the source, negative time, empty interval.
    Range,
    /// Another revision has been committed since `base_revision`.
    Stale,
    WrongProject,
    /// Nothing to do: undo at the oldest state and the like.
    Nothing,
    Invalid,
    /// The model declines to predict this input. Never sent to a core.
    Unpredicted,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Reject {
    pub code: RejectCode,
    pub message: String,
}

impl Reject {
    pub fn new(code: RejectCode, message: impl Into<String>) -> Self {
        Reject { code, message: message.into() }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "outcome", rename_all = "snake_case")]
pub enum Outcome {
    Committed { revision: u64 },
    /// The same `request_id` was committed before; nothing was applied again.
    Duplicate { revision: u64 },
    Rejected { reject: Reject },
}

/// The core broke instead of answering: a crash, a broken pipe, a reply that
/// is not part of the contract.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CoreFault(pub String);

impl std::fmt::Display for CoreFault {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Capabilities {
    /// Shown in every report, so a stand-in is never mistaken for the product.
    pub core_name: String,
    pub is_production_code: bool,
    /// Names from [`Command::name`] that are connected.
    pub commands: BTreeSet<String>,
    /// Commands that reach production code but are put together by the adapter.
    #[serde(default)]
    pub composed_by_adapter: BTreeSet<String>,
    /// The envelope checks (revision, request id, project id) are the core's own.
    #[serde(default)]
    pub native_envelope: bool,
    /// `reopen` goes through the core's own file format.
    #[serde(default)]
    pub persistence: bool,
    /// `copy_project` and `read_copy` are connected.
    #[serde(default)]
    pub copies: bool,
    /// Refusals carry the reason codes of the contract. Without it, only the
    /// fact of a refusal is compared.
    #[serde(default)]
    pub names_reasons: bool,
    /// Differences from the contract that are already known and reported.
    /// The harness steers around each one and counts how often it had to.
    #[serde(default)]
    pub known_differences: BTreeSet<String>,
}

pub trait TimelineCore {
    fn capabilities(&self) -> Capabilities;
    /// Start over with this project. Identities are kept as given.
    fn open(&mut self, project: &Project) -> Result<(), CoreFault>;
    fn revision(&self) -> u64;
    fn submit(&mut self, envelope: &Envelope) -> Result<Outcome, CoreFault>;
    fn read(&mut self) -> Result<Project, CoreFault>;
    fn submit_and_read(&mut self, envelope: &Envelope) -> Result<(Outcome, Project), CoreFault> {
        let outcome = self.submit(envelope)?;
        Ok((outcome, self.read()?))
    }
    /// Save, close and open again.
    fn reopen(&mut self) -> Result<(), CoreFault>;
    /// Duplicate the project inside the core; later edits must not reach the copy.
    fn copy_project(&mut self) -> Result<(), CoreFault> {
        Err(CoreFault("copies are not connected".into()))
    }
    fn read_copy(&mut self) -> Result<Project, CoreFault> {
        Err(CoreFault("copies are not connected".into()))
    }
}
