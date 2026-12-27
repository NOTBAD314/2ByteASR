//! A core that is NOT a timeline core.
//!
//! [`Echo`] answers with the reference model itself. It can only agree with
//! the model, so a run against it says nothing about any product; it shows
//! that the harness raises no false alarm. Its use is the second half of this
//! file: each [`Mutant`] is an echo with one deliberate defect, and the lab
//! has to notice every one of them.

mod mutants;

pub use mutants::{Mutant, MUTANTS};

use std::collections::HashMap;
use tl_contract::command::JobRequest;
use tl_contract::*;
use tl_model::{Model, Reply};

pub struct Echo {
    model: Model,
    mutant: Option<&'static Mutant>,
    /// Own numbering, so that no identity equals one of the model's.
    step: u64,
    /// The harness names states by its steps, the echo by its own.
    nodes: HashMap<u64, u64>,
    jobs: HashMap<u64, JobRequest>,
    shown: Project,
    copy: Option<Project>,
    commits: u64,
    refusals: u64,
}

impl Echo {
    pub fn new(mutant: Option<&'static Mutant>) -> Echo {
        let nothing = Project {
            project_id: String::new(), language: String::new(), assets: vec![], video_tracks: vec![], audio_tracks: vec![], cues: vec![],
            locked_speakers: vec![], ripple_off_speakers: vec![],
        };
        Echo { model: Model::open(&nothing), mutant, step: 0, nodes: HashMap::new(), jobs: HashMap::new(), shown: nothing, copy: None, commits: 0, refusals: 0 }
    }

    fn is(&self, name: &str) -> bool {
        self.mutant.is_some_and(|m| m.name == name)
    }

    fn command_for_model(&self, command: &Command) -> Command {
        let mut c = command.clone();
        if let Command::Checkout { node } = &mut c {
            *node = self.nodes.get(node).copied().unwrap_or(u64::MAX);
        }
        match (&mut c, self.mutant) {
            (c, Some(m)) => (m.command)(c, &self.shown),
            _ => {}
        }
        c
    }
}

impl TimelineCore for Echo {
    fn capabilities(&self) -> Capabilities {
        Capabilities {
            core_name: match self.mutant {
                None => "echo of the reference model (not a timeline core)".into(),
                Some(m) => format!("echo with the injected defect {}", m.name),
            },
            is_production_code: false,
            commands: Command::ALL.iter().map(|s| s.to_string()).collect(),
            native_envelope: true,
            names_reasons: true,
            persistence: true,
            copies: true,
            ..Default::default()
        }
    }

    fn open(&mut self, project: &Project) -> Result<(), CoreFault> {
        *self = Echo { mutant: self.mutant, step: 1 << 40, nodes: HashMap::from([(0, 0)]), model: Model::open(project), ..Echo::new(None) };
        self.shown = self.model.view();
        Ok(())
    }

    fn revision(&self) -> u64 {
        if self.is("revision_is_always_nought") {
            return 0;
        }
        self.model.revision + if self.is("revision_counts_refusals") { self.refusals } else { 0 }
    }

    fn submit(&mut self, envelope: &Envelope) -> Result<Outcome, CoreFault> {
        self.step += 1;
        let mut sent = envelope.clone();
        sent.command = self.command_for_model(&envelope.command);
        if self.is("stale_revision_accepted") {
            sent.base_revision = self.model.revision;
        }
        if self.is("other_projects_command_accepted") {
            sent.project_id = self.model.project_id.clone();
        }
        if self.is("repeated_request_applied_again") {
            sent.request_id = format!("{}+{}", sent.request_id, self.step);
        }
        if self.is("crash_on_undo_of_a_join") && matches!(envelope.command, Command::Undo) && self.model.can_undo() && self.commits % 2 == 1 {
            return Err(CoreFault("the core went away".into()));
        }
        if let Command::StartJob { job, request } = &sent.command {
            self.jobs.insert(*job, request.clone());
        }
        let locks = (self.is("ripple_moves_locked_captions") && mutants::is_ripple(&sent.command)).then(|| std::mem::take(&mut self.model.locked_speakers));
        if self.is("revision_is_always_nought") || self.is("revision_counts_refusals") {
            sent.base_revision = self.model.revision;
        }
        let answer = self.model.submit(self.step, &sent);
        self.refusals += answer.is_err() as u64;
        if let Some(locks) = locks {
            self.model.locked_speakers = locks;
        }
        let before = std::mem::replace(&mut self.shown, self.model.view());
        let committed = matches!(answer, Ok(Reply::Committed));
        self.commits += committed as u64;
        if committed {
            if let Some(harness_step) = envelope.request_id.parse::<u64>().ok() {
                self.nodes.insert(harness_step, self.model.head());
            }
        }
        if let Some(m) = self.mutant {
            let job = match &envelope.command {
                Command::DeliverJob { job } => self.jobs.get(job),
                _ => None,
            };
            (m.result)(&mut mutants::Seen { before: &before, after: &mut self.shown, command: &envelope.command, committed, commits: self.commits, job });
        }
        let revision = self.revision() + self.is("answer_names_another_revision") as u64;
        Ok(match answer {
            Ok(Reply::Duplicate) => Outcome::Duplicate { revision },
            Ok(_) => Outcome::Committed { revision },
            Err(reject) if self.is("every_refusal_is_a_missing_object") => Outcome::Rejected { reject: Reject { code: RejectCode::NotFound, ..reject } },
            Err(reject) => Outcome::Rejected { reject },
        })
    }

    fn read(&mut self) -> Result<Project, CoreFault> {
        Ok(self.shown.clone())
    }

    fn reopen(&mut self) -> Result<(), CoreFault> {
        self.model.reopen();
        self.jobs.clear();
        self.shown = self.model.view();
        if let Some(m) = self.mutant {
            (m.reopened)(&mut self.shown);
        }
        Ok(())
    }

    fn copy_project(&mut self) -> Result<(), CoreFault> {
        self.copy = Some(self.shown.clone());
        Ok(())
    }

    fn read_copy(&mut self) -> Result<Project, CoreFault> {
        if self.is("copy_shares_data") {
            return Ok(self.shown.clone());
        }
        self.copy.clone().ok_or(CoreFault("no copy was made".into()))
    }
}
