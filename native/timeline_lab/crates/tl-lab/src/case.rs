//! A run that can be written down, read back and repeated.

use crate::compare::Diff;
use crate::project_gen::{Scale, Scenario};
use serde::{Deserialize, Serialize};
use tl_contract::{Command, Project};

/// One thing done to the core. Commands name objects by the model's names,
/// which depend only on the step that made them.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "act", rename_all = "snake_case")]
pub enum Act {
    Send { command: Command },
    /// The envelope of an earlier step arrives a second time.
    Resend { of: u64 },
    /// Based on a revision that is `behind` commits old.
    SendStale { command: Command, behind: u64 },
    /// Based on a revision that does not exist yet.
    SendAhead { command: Command },
    /// Another command under the request id of an earlier step.
    Reuse { of: u64, command: Command },
    /// A command that has nothing to do. The core may take it or leave it,
    /// the project must stay as it is. Only sent when nothing else follows.
    SendIdle { command: Command },
    /// Addressed to another project.
    SendElsewhere { command: Command },
    /// Save, close, open.
    Reopen,
    /// Duplicate the project; `CheckCopy` proves later edits did not reach it.
    Copy,
    CheckCopy,
}

impl Act {
    pub fn name(&self) -> &'static str {
        match self {
            Act::Send { command } => command.name(),
            Act::Resend { .. } => "resend",
            Act::SendStale { .. } => "stale_revision",
            Act::SendAhead { .. } => "future_revision",
            Act::Reuse { .. } => "reused_request_id",
            Act::SendIdle { .. } => "nothing_to_do",
            Act::SendElsewhere { .. } => "wrong_project",
            Act::Reopen => "reopen",
            Act::Copy => "copy_project",
            Act::CheckCopy => "check_copy",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Step {
    pub step: u64,
    #[serde(flatten)]
    pub act: Act,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FailureKind {
    /// The core's project is not the model's.
    State,
    /// Accepted what should be refused, or the other way round.
    Answer,
    /// A rule that needs no model is broken.
    Invariant,
    /// A refused command changed something.
    RefusedButChanged,
    /// The copy made earlier is no longer what it was.
    CopyChanged,
    /// The core stopped answering.
    Fault,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Failure {
    pub kind: FailureKind,
    pub step: u64,
    /// Position in the list of steps.
    pub position: usize,
    pub operation: String,
    /// The first wrong field.
    pub field: String,
    pub expected: String,
    pub actual: String,
    /// Same kind of failure, whatever the names and numbers in it.
    pub signature: String,
}

impl Failure {
    pub fn new(kind: FailureKind, step: u64, position: usize, operation: &str, d: Diff) -> Failure {
        let kind_name = serde_json::to_value(kind).unwrap().as_str().unwrap().to_string();
        let signature = format!("{kind_name}/{operation}/{}", general(&d.field));
        Failure { kind, step, position, operation: operation.into(), field: d.field, expected: d.expected, actual: d.actual, signature }
    }
}

/// `video_tracks[V2].clips[clip-9].keys` -> `video_tracks[].clips[].keys`
fn general(field: &str) -> String {
    let (mut out, mut depth) = (String::new(), 0);
    for c in field.chars() {
        match c {
            '[' => { depth += 1; if depth == 1 { out.push('[') } }
            ']' => { depth -= 1; if depth == 0 { out.push(']') } }
            _ if depth == 0 && !c.is_ascii_digit() => out.push(c),
            _ => {}
        }
    }
    out
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Case {
    pub format: String,
    pub core: String,
    pub seed: u64,
    pub scale: Scale,
    pub scenario: Scenario,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub failure: Option<Failure>,
    /// For a shortened case: the file that holds the sequence as it was found.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub shortened_from: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub note: Option<String>,
    pub project: Project,
    pub steps: Vec<Step>,
}

pub const FORMAT: &str = "timeline-lab-case/1";
