//! One sequence: every step goes to the model and to the core, and the two
//! projects are compared before the next step.

use crate::boundaries::NOBODY;
use crate::case::*;
use crate::command_gen::{JOINED_WORDS, MANUAL_LOST, REPLACED_WORDS};
use crate::compare::{compare, untouched, Diff, IdMap};
use crate::stats::Stats;
use std::collections::{HashMap, HashSet};
use tl_contract::command::{JobRequest, Obj};
use tl_contract::invariants::{check_change, check_project, check_refused, first_difference, Violation};
use tl_contract::*;
use tl_model::{Model, Reply};

pub struct Session<'a> {
    pub model: Model,
    core: &'a mut dyn TimelineCore,
    ids: IdMap,
    /// The core's project after the last step, and the model's.
    last: Project,
    view: Project,
    /// What the core showed at each state of the history.
    shown: HashMap<u64, Project>,
    names_reasons: bool,
    sent: HashMap<u64, Envelope>,
    copy: Option<Project>,
    pub stats: Stats,
    position: usize,
    previous: &'static str,
    /// This core is known to lose the mark of a person's text.
    marks_get_lost: bool,
    joining_loses_words: bool,
    edits_blur_words: bool,
    /// What each background job was asked for, with the core's names.
    jobs: HashMap<u64, JobRequest>,
    /// Leave the comparison with the model out, to see what the other rules
    /// notice by themselves.
    pub without_model: bool,
}

/// One accepted change: the project before it, the command with the model's
/// names, and the same command with the core's.
struct Change<'a> {
    before: &'a Project,
    ours: &'a Command,
    theirs: &'a Command,
}

pub enum Progress {
    /// The project changed on both sides, in the same way.
    Changed,
    /// Refused or silent on both sides, as it should be.
    Unchanged,
    /// The contract gives no answer; not sent.
    Skipped,
}

type Step2 = Result<Progress, Box<Failure>>;

impl<'a> Session<'a> {
    pub fn open(core: &'a mut dyn TimelineCore, project: &Project) -> Result<Session<'a>, Box<Failure>> {
        let model = Model::open(project);
        let capabilities = core.capabilities();
        let (known, names_reasons) = (capabilities.known_differences, capabilities.names_reasons);
        let (marks_get_lost, joining_loses_words, edits_blur_words) = (known.contains(MANUAL_LOST), known.contains(JOINED_WORDS), known.contains(REPLACED_WORDS));
        let fault = |e: CoreFault| Box::new(Failure::new(FailureKind::Fault, 0, 0, "open", Diff { field: "open".into(), expected: "an answer".into(), actual: e.0 }));
        core.open(project).map_err(fault)?;
        let mut last = core.read().map_err(fault)?;
        last.normalize();
        let mut s = Session {
            view: model.view(), shown: HashMap::new(), names_reasons,
            model, core, ids: IdMap::same_names(project), last, sent: HashMap::new(), copy: None,
            stats: Stats::default(), position: 0, previous: "open", marks_get_lost, joining_loses_words, edits_blur_words,
            jobs: HashMap::new(), without_model: false,
        };
        s.agree(0, "open", None)?;
        Ok(s)
    }

    fn failure(&self, kind: FailureKind, step: u64, op: &str, d: Diff) -> Box<Failure> {
        Box::new(Failure::new(kind, step, self.position, op, d))
    }

    fn fault(&self, step: u64, op: &str, e: CoreFault) -> Box<Failure> {
        self.failure(FailureKind::Fault, step, op, Diff { field: "core".into(), expected: "an answer".into(), actual: e.0 })
    }

    fn broken(&self, step: u64, op: &str, v: Violation) -> Box<Failure> {
        self.failure(FailureKind::Invariant, step, op, Diff { field: format!("{}: {}", v.rule, v.field), expected: format!("rule {} holds", v.rule), actual: v.detail })
    }

    /// `self.last` against the model, and against the rules that need no model.
    fn agree(&mut self, step: u64, op: &str, change: Option<Change>) -> Result<(), Box<Failure>> {
        if let (true, Some(Command::MergeCues { cues })) = (self.joining_loses_words, change.as_ref().map(|c| c.ours)) {
            for id in cues {
                let ours = self.model.state.caption(id).is_some_and(|c| !c.cue.words.is_empty());
                let theirs = self.ids.core(Obj::Cue, id).and_then(|id| self.last.cues.iter().find(|c| c.id == *id));
                if ours && theirs.is_some_and(|c| c.words.is_empty()) {
                    self.model.forget_words(id);
                    self.stats.steer(JOINED_WORDS);
                }
            }
        }
        let view = self.model.view();
        self.ids.meet(&view, &self.last);
        let view = if self.edits_blur_words && self.blurred(change.as_ref().map(|c| c.ours)) { self.model.view() } else { view };
        let unmarked = if self.marks_get_lost { self.model.manual_by_descent() } else { HashSet::new() };
        if self.last.cues.iter().any(|c| !c.manual_text && unmarked.iter().any(|m| self.ids.core(Obj::Cue, m) == Some(&c.id))) {
            self.stats.steer(MANUAL_LOST);
        }
        if self.without_model {
        } else if let Some(d) = compare(&view, &self.last, &self.model.estimated(), &unmarked, &self.model.rounded(), &self.ids) {
            return Err(self.failure(FailureKind::State, step, op, d));
        }
        if let Some(Change { before, .. }) = &change {
            if let Some(d) = untouched((&self.view, &view), (before, &self.last), &self.ids).filter(|_| !self.without_model) {
                return Err(self.failure(FailureKind::State, step, op, d));
            }
        }
        self.view = view;
        // A state that was here before is that state again, to the last field.
        match self.shown.get(&self.model.head()) {
            Some(was) if matches!(change.as_ref().map(|c| c.ours), Some(Command::Undo | Command::Redo | Command::Checkout { .. })) => {
                let was = Project { locked_speakers: self.last.locked_speakers.clone(), ..was.clone() };
                if was != self.last {
                    let field = format!("history: {}", first_difference(&was, &self.last));
                    return Err(self.failure(FailureKind::State, step, op, Diff { field, expected: "the project as it was at this state".into(), actual: "something else".into() }));
                }
            }
            _ => drop(self.shown.insert(self.model.head(), self.last.clone())),
        }
        let mut broken = check_project(&self.last);
        if let Some(Change { before, theirs, .. }) = change {
            let job = if let Command::DeliverJob { job } = theirs { self.jobs.get(job) } else { None };
            broken.extend(check_change(before, &self.last, theirs, job));
        }
        match broken.into_iter().next() {
            Some(v) => Err(self.broken(step, op, v)),
            None => Ok(()),
        }
    }

    /// The core is known to give up some word times when a word is replaced:
    /// neighbours melt into one, or all are dropped. Each time it then has
    /// must still be one that was heard; the run goes on with those.
    fn blurred(&mut self, command: Option<&Command>) -> bool {
        let edited: Vec<Id> = match command {
            Some(Command::EditWord { cue, .. }) => vec![cue.clone()],
            Some(Command::DeliverJob { job }) if self.model.is_proofread(*job) => self.model.job_captions(*job).to_vec(),
            _ => return false,
        };
        let mut any = false;
        for id in edited {
            let (Some(ours), Some(name)) = (self.model.state.caption(&id).cloned(), self.ids.core(Obj::Cue, &id)) else { continue };
            let Some(theirs) = self.last.cues.iter().find(|c| c.id == *name) else { continue };
            if theirs.text != ours.cue.text || theirs.words == ours.cue.words {
                continue;
            }
            let heard = self.model.heard(&id);
            let next = |k: usize| theirs.words.get(k + 1).map(|w| w.start_ms);
            let known = |k: usize, w: &Word| heard.iter().any(|h| h.0 == w.start_ms) && (heard.iter().any(|h| h.1 == w.end_ms) || next(k) == Some(w.end_ms));
            if theirs.words.iter().enumerate().all(|(k, w)| known(k, w)) {
                self.model.adopt_words(&id, &theirs.words);
                self.stats.steer(REPLACED_WORDS);
                any = true;
            }
        }
        any
    }

    pub fn run(&mut self, step: &Step) -> Step2 {
        let op = step.act.name();
        let n = step.step;
        let result = self.dispatch(n, op, &step.act);
        self.position += 1;
        match &result {
            Ok(Progress::Skipped) => {}
            _ => {
                self.stats.pair(self.previous, op);
                self.previous = op;
            }
        }
        self.stats.count(op, &result);
        result
    }

    fn dispatch(&mut self, n: u64, op: &'static str, act: &Act) -> Step2 {
        match act {
            Act::Send { command } => self.send(n, op, command),
            Act::Resend { of } => {
                let Some(envelope) = self.sent.get(of).cloned() else { return Ok(Progress::Skipped) };
                let (outcome, after) = self.exchange(n, op, &envelope)?;
                if !matches!(outcome, Outcome::Duplicate { .. }) {
                    return Err(self.failure(FailureKind::Answer, n, op, Diff { field: "outcome".into(), expected: "duplicate".into(), actual: format!("{outcome:?}") }));
                }
                self.unchanged(n, op, after)
            }
            Act::SendStale { command, behind } => {
                let now = self.core.revision();
                if *behind == 0 || now < *behind {
                    return Ok(Progress::Skipped);
                }
                let Some(command) = self.for_core(command) else { return Ok(Progress::Skipped) };
                let envelope = Envelope { project_id: self.model.project_id.clone(), base_revision: now - behind, request_id: n.to_string(), command };
                self.refused(n, op, &envelope, RejectCode::Stale)
            }
            Act::SendAhead { command } => {
                let Some(command) = self.for_core(command) else { return Ok(Progress::Skipped) };
                let envelope = Envelope { project_id: self.model.project_id.clone(), base_revision: self.core.revision() + 1, request_id: n.to_string(), command };
                self.refused(n, op, &envelope, RejectCode::Stale)
            }
            Act::Reuse { of, command } => {
                let (Some(old), Some(command)) = (self.sent.get(of).cloned(), self.for_core(command)) else { return Ok(Progress::Skipped) };
                if old.command == command {
                    return Ok(Progress::Skipped);
                }
                let envelope = Envelope { base_revision: self.core.revision(), command, ..old };
                self.refused(n, op, &envelope, RejectCode::Invalid)
            }
            Act::SendIdle { command } => {
                let Some(command) = self.for_core(command) else { return Ok(Progress::Skipped) };
                let envelope = Envelope { project_id: self.model.project_id.clone(), base_revision: self.core.revision(), request_id: n.to_string(), command };
                let (_, mut after) = self.core.submit_and_read(&envelope).map_err(|e| self.fault(n, op, e))?;
                after.normalize();
                self.unchanged(n, op, after)
            }
            Act::SendElsewhere { command } => {
                let Some(command) = self.for_core(command) else { return Ok(Progress::Skipped) };
                let envelope = Envelope { project_id: format!("{}-other", self.model.project_id), base_revision: self.core.revision(), request_id: n.to_string(), command };
                self.refused(n, op, &envelope, RejectCode::WrongProject)
            }
            Act::Reopen => {
                self.core.reopen().map_err(|e| self.fault(n, op, e))?;
                self.model.reopen();
                self.sent.clear();
                let opened = self.core.read().map_err(|e| self.fault(n, op, e))?;
                let before = std::mem::replace(&mut self.last, opened);
                self.last.normalize();
                if before != self.last {
                    let field = first_difference(&before, &self.last);
                    return Err(self.failure(FailureKind::State, n, op, Diff { field, expected: "the project as it was saved".into(), actual: "something else after opening it again".into() }));
                }
                self.agree(n, op, None)?;
                Ok(Progress::Unchanged)
            }
            Act::Copy => {
                self.core.copy_project().map_err(|e| self.fault(n, op, e))?;
                self.copy = Some(self.last.clone());
                Ok(Progress::Unchanged)
            }
            Act::CheckCopy => {
                let Some(was) = self.copy.take() else { return Ok(Progress::Skipped) };
                let mut is = self.core.read_copy().map_err(|e| self.fault(n, op, e))?;
                is.normalize();
                if is != was {
                    let field = first_difference(&was, &is);
                    return Err(self.failure(FailureKind::CopyChanged, n, op, Diff { field, expected: "the copy as it was made".into(), actual: "changed by edits to the original".into() }));
                }
                Ok(Progress::Unchanged)
            }
        }
    }

    fn for_core(&self, command: &Command) -> Option<Command> {
        // Some names are meant to be unknown to the core as well.
        command.map_ids(&mut |kind, id| self.ids.core(kind, id).cloned().or_else(|| (id == NOBODY).then(|| id.to_string())))
    }

    fn exchange(&mut self, n: u64, op: &str, envelope: &Envelope) -> Result<(Outcome, Project), Box<Failure>> {
        let was = self.core.revision();
        let (outcome, mut after) = self.core.submit_and_read(envelope).map_err(|e| self.fault(n, op, e))?;
        after.normalize();
        let is = self.core.revision();
        let wrong = match &outcome {
            Outcome::Committed { revision } if envelope.command.is_silent() => (*revision != was || is != was).then_some(was),
            Outcome::Committed { revision } => (*revision != was + 1 || is != was + 1).then_some(was + 1),
            Outcome::Duplicate { .. } | Outcome::Rejected { .. } => (is != was).then_some(was),
        };
        if let Some(want) = wrong {
            return Err(self.failure(FailureKind::Answer, n, op, Diff { field: "revision".into(), expected: want.to_string(), actual: format!("{is}, answer {outcome:?}") }));
        }
        Ok((outcome, after))
    }

    fn unchanged(&mut self, n: u64, op: &str, after: Project) -> Step2 {
        match check_refused(&self.last, &after).into_iter().next() {
            Some(v) => Err(self.failure(FailureKind::RefusedButChanged, n, op, Diff { field: v.field, expected: "no change".into(), actual: v.detail })),
            None => Ok(Progress::Unchanged),
        }
    }

    fn refused(&mut self, n: u64, op: &'static str, envelope: &Envelope, want: RejectCode) -> Step2 {
        let (outcome, after) = self.exchange(n, op, envelope)?;
        match &outcome {
            Outcome::Rejected { reject } if reject.code == want => self.unchanged(n, op, after),
            _ => Err(self.failure(FailureKind::Answer, n, op, Diff { field: "outcome".into(), expected: format!("rejected: {want:?}"), actual: format!("{outcome:?}") })),
        }
    }

    fn send(&mut self, n: u64, op: &'static str, command: &Command) -> Step2 {
        let ours = Envelope { project_id: self.model.project_id.clone(), base_revision: self.model.revision, request_id: n.to_string(), command: command.clone() };
        // Names are translated before the model moves on.
        let theirs = self.for_core(command);
        let answer = self.model.submit(n, &ours);
        if matches!(&answer, Err(r) if r.code == RejectCode::Unpredicted) {
            return Ok(Progress::Skipped);
        }
        let Some(command_for_core) = theirs else {
            // The object was never made in this (shortened) run.
            return match answer {
                Err(_) => Ok(Progress::Skipped),
                Ok(_) => Err(self.failure(FailureKind::State, n, op, Diff { field: "identity".into(), expected: "a known object".into(), actual: format!("{command:?}") })),
            };
        };
        let envelope = Envelope { project_id: ours.project_id, base_revision: self.core.revision(), request_id: ours.request_id, command: command_for_core };
        let (outcome, after) = self.exchange(n, op, &envelope)?;
        if let Command::StartJob { job, request } = &envelope.command {
            self.jobs.insert(*job, request.clone());
        }
        let theirs = envelope.command.clone();
        match (&answer, &outcome) {
            (Ok(_), Outcome::Committed { .. }) => self.sent.insert(n, envelope),
            (Err(why), Outcome::Rejected { reject }) => {
                if !same_reason(why.code, reject.code, self.names_reasons) {
                    return Err(self.failure(FailureKind::Answer, n, op, Diff { field: "reason".into(), expected: format!("{:?} ({})", why.code, why.message), actual: format!("{:?} ({})", reject.code, reject.message) }));
                }
                self.stats.refused(op, why.code);
                return self.unchanged(n, op, after);
            }
            _ => {
                let expected = match &answer { Ok(_) => "accepted".to_string(), Err(why) => format!("refused: {:?} ({})", why.code, why.message) };
                return Err(self.failure(FailureKind::Answer, n, op, Diff { field: "outcome".into(), expected, actual: format!("{outcome:?}") }));
            }
        };
        if answer == Ok(Reply::Silent) {
            return self.unchanged(n, op, after);
        }
        let before = std::mem::replace(&mut self.last, after);
        self.agree(n, op, Some(Change { before: &before, ours: command, theirs: &theirs }))?;
        Ok(if before == self.last { Progress::Unchanged } else { Progress::Changed })
    }
}

/// Which edge or limit is named first is the core's business; that an object
/// is missing or locked, or that the project moved on, is not.
fn same_reason(want: RejectCode, got: RejectCode, named: bool) -> bool {
    use RejectCode::*;
    let group = |c| match c { Collision | Boundary | Range | Invalid => Invalid, other => other };
    if named { group(want) == group(got) } else { got != NotFound || want == NotFound }
}

pub struct RunResult {
    pub failure: Option<Failure>,
    pub stats: Stats,
    pub steps: Vec<Step>,
}

/// Repeat a written sequence.
pub fn replay(core: &mut dyn TimelineCore, project: &Project, steps: &[Step]) -> RunResult {
    let mut s = match Session::open(core, project) {
        Ok(s) => s,
        Err(f) => return RunResult { failure: Some(*f), stats: Stats::default(), steps: vec![] },
    };
    let mut failure = None;
    for step in steps {
        if let Err(f) = s.run(step) {
            failure = Some(*f);
            break;
        }
    }
    RunResult { failure, stats: s.stats, steps: vec![] }
}
