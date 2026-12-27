//! Every way a project file can go wrong, tried on isolated simulated disks.
//!
//! What must hold afterwards:
//! * a commit that was reported as saved is there, or the user is told;
//! * a file that cannot be read gives an error, never an empty project and
//!   never a state that did not exist;
//! * reading does not change a damaged file, and an earlier state can be had;
//! * a refused or failed save leaves what was on the disk;
//! * other projects on the disk are untouched.

use crate::disk::{Disk, Fault};
use crate::{Attachments, Opened, ProjectStore, StoreError};
use serde::Serialize;
use std::cell::RefCell;
use std::collections::BTreeMap;
use std::rc::Rc;
use tl_contract::Project;

const FILE: &str = "lab.2byteproj";
const OTHER: &str = "original.2byteproj";

#[derive(Clone, Copy, Debug)]
pub enum Action {
    Commit,
    Checkpoint,
    Reopen,
}

#[derive(Clone, Debug, Serialize)]
pub struct Violation {
    pub fault: String,
    pub detail: String,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct Report {
    /// Experiments by kind of fault.
    pub tried: BTreeMap<String, u64>,
    /// How each kind ended: opened, opened with a notice, refused.
    pub outcomes: BTreeMap<String, u64>,
    pub violations: Vec<Violation>,
}

impl Report {
    pub fn add(&mut self, other: Report) {
        for (k, v) in other.tried { *self.tried.entry(k).or_default() += v }
        for (k, v) in other.outcomes { *self.outcomes.entry(k).or_default() += v }
        self.violations.extend(other.violations);
    }
}

pub struct Bench<'a> {
    /// `states[k]` is the project after commit k.
    pub states: &'a [Project],
    pub script: &'a [Action],
    pub attachments: &'a Attachments,
    /// Random numbers below the argument.
    pub chance: &'a mut dyn FnMut(usize) -> usize,
    pub report: Report,
}

/// How far a run got.
#[derive(Default)]
struct Reached {
    /// The last commit reported as saved; none when creating failed.
    saved: Option<u64>,
    tried: u64,
}

impl Bench<'_> {
    fn count(&mut self, fault: &str) {
        *self.report.tried.entry(fault.into()).or_default() += 1;
    }

    fn wrong(&mut self, fault: &str, detail: String) {
        self.report.violations.push(Violation { fault: fault.into(), detail });
    }

    fn outcome(&mut self, fault: &str, what: &str) {
        *self.report.outcomes.entry(format!("{fault}: {what}")).or_default() += 1;
    }

    fn disk_with_original<S: ProjectStore>(&self) -> (Disk, Vec<(String, Vec<u8>)>) {
        let disk = Disk::new();
        let mut s = S::create(&disk, OTHER, &self.states[0], self.attachments).unwrap();
        s.commit(&self.states[1 % self.states.len()]).unwrap();
        s.close();
        disk.settle();
        let kept = Self::others(&disk);
        (disk, kept)
    }

    fn others(disk: &Disk) -> Vec<(String, Vec<u8>)> {
        disk.names().into_iter().filter(|n| n.starts_with(OTHER)).map(|n| (n.clone(), disk.read(&n).unwrap_or_default())).collect()
    }

    /// Run the script until it ends or something fails.
    fn play<S: ProjectStore>(&self, disk: &Disk, from: Option<(S, usize, u64)>, r: &mut Reached) -> Result<S, (Option<S>, usize, StoreError)> {
        let (mut s, start, mut n) = match from {
            Some(x) => x,
            None => match S::create(disk, FILE, &self.states[0], self.attachments) {
                Ok(s) => {
                    r.saved = Some(0);
                    (s, 0, 0)
                }
                Err(e) => return Err((None, 0, e)),
            },
        };
        for (k, action) in self.script.iter().enumerate().skip(start) {
            let done = match action {
                Action::Commit => {
                    r.tried = n + 1;
                    let Some(project) = self.states.get(n as usize + 1) else {
                        return Err((Some(s), k, StoreError::Io("more commits were counted than made".into())));
                    };
                    match s.commit(project) {
                        Ok(c) => {
                            n += 1;
                            r.saved = Some(n);
                            if c == n { Ok(()) } else { Err(StoreError::Io(format!("commit {n} was numbered {c}"))) }
                        }
                        Err(e) => Err(e),
                    }
                }
                Action::Checkpoint => s.checkpoint(),
                Action::Reopen => {
                    s.close();
                    match S::open(disk, FILE) {
                        Ok((t, _)) => {
                            s = t;
                            Ok(())
                        }
                        Err(e) => return Err((None, k, e)),
                    }
                }
            };
            if let Err(e) = done {
                return Err((Some(s), k, e));
            }
        }
        Ok(s)
    }

    /// Is this a state that existed, and none that was reported is missing in silence?
    fn judge(&mut self, fault: &str, at: &str, r: &Reached, opened: &Opened) {
        let c = opened.commit;
        let Some(want) = self.states.get(c as usize) else {
            return self.wrong(fault, format!("{at}: opened as commit {c}, which never existed"));
        };
        if *want != opened.project {
            return self.wrong(fault, format!("{at}: commit {c} does not hold what was committed"));
        }
        match r.saved {
            Some(saved) if c < saved && opened.notice.is_none() => self.wrong(fault, format!("{at}: commit {saved} was reported as saved, the file opens at {c} without a word")),
            _ if c > r.tried => self.wrong(fault, format!("{at}: opened at commit {c}, only {} were tried", r.tried)),
            _ => self.outcome(fault, if opened.notice.is_some() { "opened, with a notice" } else { "opened" }),
        }
    }

    /// Every operation of the script is the last one before the lights go out.
    pub fn power_cuts<S: ProjectStore>(&mut self, stride: usize, tries: usize) {
        let (disk, _) = self.disk_with_original::<S>();
        let before = disk.operations();
        if let Err((_, k, e)) = self.play::<S>(&disk, None, &mut Reached::default()) {
            return self.wrong("no fault at all", format!("action {k} failed: {e}"));
        }
        let total = disk.operations() - before;
        let log = disk.log();
        for op in (0..total).step_by(stride.max(1)) {
            let (disk, kept) = self.disk_with_original::<S>();
            disk.arm(op, Fault::Crash);
            let mut r = Reached::default();
            let end = self.play::<S>(&disk, None, &mut r);
            if !matches!(end, Err((_, _, StoreError::Crashed))) && r.saved != Some(self.commits()) {
                self.wrong("power cut", format!("operation {op}: the store went on after the crash"));
            }
            drop(end);
            let what = &log[before + op];
            let fault = if what.starts_with("write") { "power cut while writing" } else if what.starts_with("sync") { "power cut before a sync" } else { "power cut around a rename" };
            let mut results = vec![];
            for _ in 0..tries {
                let mut chance = |n: usize| (self.chance)(n);
                results.push(disk.after_power_cut(&mut chance));
            }
            for later in results {
                self.count(fault);
                let at = format!("before operation {op} ({what})");
                if Self::others(&later) != kept {
                    self.wrong(fault, format!("{at}: another project on the disk changed"));
                }
                match S::open(&later, FILE) {
                    Ok((mut s, opened)) => {
                        // Losing reported commits in a power cut is loss, notice or not.
                        if r.saved.is_some_and(|c| opened.commit < c) {
                            self.wrong(fault, format!("{at}: commit {:?} was reported as saved, the file ends at {}", r.saved, opened.commit));
                        }
                        self.judge(fault, &at, &r, &opened);
                        // And work goes on from there.
                        let next = opened.commit as usize + 1;
                        if let Some(p) = self.states.get(next) {
                            let went_on = s.commit(p).and_then(|_| { s.close(); S::open(&later, FILE) });
                            match went_on {
                                Ok((_, o)) if o.project == *p => {}
                                Ok((_, o)) => self.wrong(fault, format!("{at}: after the repair, commit {next} reads back as {}", o.commit)),
                                Err(e) => self.wrong(fault, format!("{at}: after the repair, commit {next} failed: {e}")),
                            }
                        }
                    }
                    Err(e) if r.saved.is_none() => self.outcome(fault, if e == StoreError::NotFound { "no file yet" } else { "refused" }),
                    Err(e) => self.wrong(fault, format!("{at}: the project does not open any more: {e}")),
                }
            }
        }
    }

    fn commits(&self) -> u64 {
        self.script.iter().filter(|a| matches!(a, Action::Commit)).count() as u64
    }

    /// The disk fills up, or fails once, at every operation.
    pub fn failing_disk<S: ProjectStore>(&mut self, stride: usize) {
        let (disk, _) = self.disk_with_original::<S>();
        let before = disk.operations();
        let _ = self.play::<S>(&disk, None, &mut Reached::default());
        let total = disk.operations() - before;
        for (fault, name) in [(Fault::NoSpace, "disk full"), (Fault::Broken, "one failed operation")] {
            for op in (0..total).step_by(stride.max(1)) {
                self.count(name);
                let at = format!("at operation {op}");
                let (disk, kept) = self.disk_with_original::<S>();
                disk.arm(op, fault);
                let mut r = Reached::default();
                let end = self.play::<S>(&disk, None, &mut r);
                if Self::others(&disk) != kept {
                    self.wrong(name, format!("{at}: another project on the disk changed"));
                }
                let (session, k, error) = match end {
                    // A failure in a hint file needs no word.
                    Ok(s) => (Some(s), self.script.len(), None),
                    Err((s, k, e)) => (s, k, Some(e)),
                };
                // What another program would find on the disk at this moment.
                let copy = disk.duplicate();
                copy.free_space();
                drop_locks(&copy);
                match S::open(&copy, FILE) {
                    Ok((s, o)) => {
                        if r.saved.is_some_and(|c| o.commit < c) {
                            self.wrong(name, format!("{at}: commit {:?} was reported as saved, the file ends at {}", r.saved, o.commit));
                        }
                        self.judge(name, &at, &r, &o);
                        s.close();
                    }
                    Err(_) if r.saved.is_none() => self.outcome(name, "refused, nothing was saved yet"),
                    Err(e) => self.wrong(name, format!("{at}: the project does not open any more: {e}")),
                }
                // There is room again: the same session goes on.
                disk.free_space();
                let (Some(s), Some(error)) = (session, error) else { continue };
                if matches!(error, StoreError::Crashed) {
                    self.wrong(name, format!("{at}: reported as a crash"));
                }
                let n = r.saved.unwrap_or(0);
                match self.play::<S>(&disk, Some((s, k, n)), &mut r) {
                    Ok(s) => {
                        s.close();
                        match S::open(&disk, FILE) {
                            Ok((_, o)) if o.commit == self.commits() && o.project == self.states[o.commit as usize] => {}
                            Ok((_, o)) => self.wrong(name, format!("{at}: after going on, the file ends at commit {}", o.commit)),
                            Err(e) => self.wrong(name, format!("{at}: after going on, the file does not open: {e}")),
                        }
                    }
                    Err((_, k, e)) => self.wrong(name, format!("{at}: with room again, action {k} still fails: {e}")),
                }
            }
        }
    }

    /// One damaged file: open must tell the truth, change nothing, and leave a way back.
    fn damaged<S: ProjectStore>(&mut self, fault: &str, at: String, disk: &Disk, r: &Reached, kept: &[(String, Vec<u8>)]) {
        self.count(fault);
        let bytes = disk.read(FILE).ok();
        match S::open(disk, FILE) {
            Ok((s, o)) => {
                self.judge(fault, &at, r, &o);
                s.close();
                if r.saved.is_some_and(|c| o.commit < c) && o.notice.is_some() {
                    self.goes_on::<S>(fault, &at, disk, bytes.as_deref().unwrap_or_default());
                }
            }
            Err(StoreError::Crashed) => self.wrong(fault, format!("{at}: reported as a crash")),
            Err(_) => self.outcome(fault, "refused, with the reason"),
        }
        match S::salvage(disk, FILE) {
            Ok(o) => {
                if self.states.get(o.commit as usize) != Some(&o.project) {
                    self.wrong(fault, format!("{at}: recovery gives a state that never existed"));
                } else {
                    self.outcome(fault, "an earlier state can be recovered");
                }
            }
            Err(_) => self.outcome(fault, "nothing left to recover"),
        }
        if disk.read(FILE).ok() != bytes {
            self.wrong(fault, format!("{at}: looking at the damaged file changed it"));
        }
        if Self::others(disk) != kept {
            self.wrong(fault, format!("{at}: another project on the disk changed"));
        }
    }

    /// The user was told that saves are missing and works on: what is left of
    /// the file must still be somewhere, for somebody to rescue.
    fn goes_on<S: ProjectStore>(&mut self, fault: &str, at: &str, disk: &Disk, bytes: &[u8]) {
        let copy = disk.duplicate();
        drop_locks(&copy);
        for checkpoint in [false, true] {
            let copy = copy.duplicate();
            let Ok((mut s, o)) = S::open(&copy, FILE) else { return self.wrong(fault, format!("{at}: opens only once")) };
            let done = if checkpoint { s.checkpoint() } else { s.commit(&self.states[o.commit as usize + 1]).map(|_| ()) };
            s.close();
            if let Err(e) = done {
                self.wrong(fault, format!("{at}: opened, but cannot be saved: {e}"));
            } else if !copy.names().iter().any(|n| copy.read(n).is_ok_and(|b| b == bytes)) {
                self.wrong(fault, format!("{at}: the next save wrote over the damaged file, and no copy is left"));
            }
        }
    }

    pub fn damage<S: ProjectStore>(&mut self, tries: usize) {
        let (disk, kept) = self.disk_with_original::<S>();
        let mut r = Reached::default();
        match self.play::<S>(&disk, None, &mut r) {
            Ok(s) => s.close(),
            Err((_, k, e)) => return self.wrong("no fault at all", format!("action {k} failed: {e}")),
        }
        let len = disk.read(FILE).unwrap().len();
        let step = (len / tries).max(1);
        for k in 0..tries {
            let k = (k * step + (self.chance)(step)).min(len - 1);
            let d = disk.duplicate();
            d.tamper(FILE, |b| b.truncate(k));
            self.damaged::<S>("file cut short", format!("after {k} of {len} bytes"), &d, &r, &kept);
            let d = disk.duplicate();
            let bit = (self.chance)(8);
            d.tamper(FILE, |b| b[k] ^= 1 << bit);
            self.damaged::<S>("one wrong bit", format!("byte {k} bit {bit}"), &d, &r, &kept);
            let d = disk.duplicate();
            let n = 1 + (self.chance)(2048);
            d.tamper(FILE, |b| { b.drain(k..(k + n).min(len)); });
            self.damaged::<S>("a block is missing", format!("{n} bytes from {k}"), &d, &r, &kept);
            let d = disk.duplicate();
            d.tamper(FILE, |b| { let end = (k + n).min(len); b[k..end].fill(0) });
            self.damaged::<S>("a block is blank", format!("{n} bytes from {k}"), &d, &r, &kept);
        }
        // Cut exactly between two records: nothing in the file itself is wrong.
        for (k, whole) in self.boundaries::<S>().into_iter().enumerate() {
            let d = disk.duplicate();
            if !disk.read(FILE).unwrap().starts_with(&whole) {
                continue;
            }
            d.tamper(FILE, |b| b.truncate(whole.len()));
            self.damaged::<S>("whole commits cut off", format!("only the first {k} actions are in the file"), &d, &r, &kept);
        }
        for name in disk.names().into_iter().filter(|n| n.starts_with(&format!("{FILE}.index"))) {
            for (fault, change) in [("index damaged", 0), ("index out of date", 1), ("index from the future", 2), ("index lost", 3)] {
                let d = disk.duplicate();
                match change {
                    0 => { let k = (self.chance)(4); d.tamper(&name, |b| b[k] ^= 0x15) }
                    1 => { let old = self.index_after::<S>(1); d.tamper(&name, |b| *b = old) }
                    2 => { let old = self.index_after::<S>(usize::MAX); d.tamper(&name, |b| *b = old); d.tamper(FILE, |_| {}); }
                    _ => d.lose(&name),
                }
                self.damaged::<S>(fault, name.clone(), &d, &r, &kept);
            }
        }
        for name in disk.names().into_iter().filter(|n| n.starts_with(&format!("{FILE}.files/"))) {
            for lost in [true, false] {
                let d = disk.duplicate();
                if lost { d.lose(&name) } else { d.tamper(&name, |b| b[0] ^= 1) }
                let fault = if lost { "attachment missing" } else { "attachment altered" };
                self.count(fault);
                match S::open(&d, FILE) {
                    Ok((_, o)) if o.notice.is_none() => self.wrong(fault, format!("{name}: the project opens without a word")),
                    Ok(_) => self.outcome(fault, "opened, with a notice"),
                    Err(StoreError::MissingAttachment(n)) if lost && n == name => self.outcome(fault, "refused, with its name"),
                    Err(StoreError::Damaged { .. }) if !lost => self.outcome(fault, "refused, with the reason"),
                    Err(e) => self.wrong(fault, format!("{name}: {e}")),
                }
                match S::salvage(&d, FILE) {
                    Ok(o) if self.states.get(o.commit as usize) == Some(&o.project) => {}
                    Ok(_) => self.wrong(fault, "recovery gives a state that never existed".into()),
                    Err(e) => self.wrong(fault, format!("the project itself is intact, but recovery fails: {e}")),
                }
            }
        }
        let d = disk.duplicate();
        d.lose(FILE);
        self.count("file missing");
        match S::open(&d, FILE).map(|(_, o)| o) {
            Err(StoreError::NotFound) if !d.exists(FILE) => self.outcome("file missing", "refused, with the reason"),
            Err(e) => self.wrong("file missing", format!("{e}; file made: {}", d.exists(FILE))),
            Ok(o) => self.wrong("file missing", format!("opened as commit {}", o.commit)),
        }
    }

    /// The file after each action of the script.
    fn boundaries<S: ProjectStore>(&self) -> Vec<Vec<u8>> {
        (0..self.script.len()).filter_map(|k| self.disk_after::<S>(k)?.read(FILE).ok()).collect()
    }

    fn disk_after<S: ProjectStore>(&self, actions: usize) -> Option<Disk> {
        let disk = Disk::new();
        let part = Bench { states: self.states, script: &self.script[..actions.min(self.script.len())], attachments: self.attachments, chance: &mut |_| 0, report: Report::default() };
        part.play::<S>(&disk, None, &mut Reached::default()).ok()?.close();
        Some(disk)
    }

    fn index_after<S: ProjectStore>(&self, actions: usize) -> Vec<u8> {
        let name = format!("{FILE}.index");
        if actions < usize::MAX {
            return self.disk_after::<S>(actions).and_then(|d| d.read(&name).ok()).unwrap_or_default();
        }
        // More commits than the file will ever have.
        let disk = Disk::new();
        let mut s = S::create(&disk, FILE, &self.states[0], self.attachments).unwrap();
        for k in 0..self.commits() + 5 {
            s.commit(&self.states[(k as usize + 1) % self.states.len()]).unwrap();
        }
        s.close();
        disk.read(&name).unwrap_or_default()
    }

    /// Another program saves between any two steps of a save.
    pub fn races<S: ProjectStore + 'static>(&mut self) {
        let fault = "another program in the middle of a save";
        for checkpoint in [false, true] {
            let work = |s: &mut S, p: &Project| if checkpoint { s.checkpoint() } else { s.commit(p).map(|_| ()) };
            let (disk, _) = self.disk_with_original::<S>();
            let mut s = S::create(&disk, FILE, &self.states[0], self.attachments).unwrap();
            s.commit(&self.states[1]).unwrap();
            let before = disk.operations();
            work(&mut s, &self.states[2]).unwrap();
            s.close();
            for op in 0..disk.operations() - before {
                self.count(fault);
                let disk = Disk::new();
                let mut s = S::create(&disk, FILE, &self.states[0], self.attachments).unwrap();
                s.commit(&self.states[1]).unwrap();
                let answer = Rc::new(RefCell::new(None));
                let (theirs, out, there) = (self.states[0].clone(), answer.clone(), disk.clone());
                disk.visit(op, Box::new(move || {
                    let done = S::open(&there, FILE).and_then(|(mut t, _)| { let r = t.commit(&theirs); t.close(); r });
                    *out.borrow_mut() = Some(done);
                }));
                let mine = work(&mut s, &self.states[2]);
                s.close();
                let theirs = answer.borrow_mut().take();
                let end = S::open(&disk, FILE).map(|(_, o)| o);
                let at = format!("before step {op} of a {}", if checkpoint { "checkpoint" } else { "commit" });
                match (&mine, theirs, end) {
                    (_, _, Err(e)) => self.wrong(fault, format!("{at}: the project does not open any more: {e}")),
                    (_, None, _) => self.wrong(fault, format!("{at}: the other program never ran")),
                    (Ok(_), Some(Err(_)), Ok(o)) if o.project == self.states[if checkpoint { 1 } else { 2 }] => self.outcome(fault, "the other one is turned away"),
                    (Err(_), Some(Ok(_)), Ok(o)) if o.project == self.states[0] => self.outcome(fault, "the interrupted save is refused"),
                    // Both, one after the other: the later one saw the earlier one.
                    (Ok(_), Some(Ok(n)), Ok(o)) if o.commit == n && o.project == self.states[0] && n == if checkpoint { 2 } else { 3 } => self.outcome(fault, "one after the other"),
                    (m, t, Ok(o)) => self.wrong(fault, format!("{at}: this program was told {m:?}, the other {t:?}, and the file ends at commit {}", o.commit)),
                }
            }
        }
    }

    /// Versions, and more than one program at a time.
    pub fn others_at_work<S: ProjectStore>(&mut self, newer: &dyn Fn(&mut Vec<u8>)) {
        let (disk, kept) = self.disk_with_original::<S>();
        let mut r = Reached::default();
        let Ok(session) = self.play::<S>(&disk, None, &mut r) else { return };
        let last = self.commits();
        let next = self.states[last as usize].clone();
        let other = &self.states[0];

        // Two programs open the same project.
        let fault = "two programs at once";
        self.count(fault);
        match S::open(&disk, FILE) {
            Err(StoreError::Busy) => self.outcome(fault, "the second is turned away"),
            Err(e) => self.wrong(fault, format!("the second open failed: {e}")),
            Ok((mut second, _)) => {
                // Allowed only if one of the two is told that it lost.
                let mut first = session;
                let (a, b) = (second.commit(other), first.commit(&next));
                second.close();
                first.close();
                if a.is_ok() && b.is_ok() {
                    self.wrong(fault, "both were told that they had saved; one of them overwrote the other".into());
                } else {
                    self.outcome(fault, "the later save is refused");
                }
                return;
            }
        }
        // The file changes under an open session.
        for (fault, version) in [("another program saved meanwhile", false), ("a newer version saved meanwhile", true)] {
            self.count(fault);
            let d = disk.duplicate();
            drop_locks(&d);
            let mut mine = match S::open(&d, FILE) { Ok((s, _)) => s, Err(e) => { self.wrong(fault, e.to_string()); continue } };
            let theirs = {
                let copy = disk.duplicate();
                drop_locks(&copy);
                let (mut s, _) = S::open(&copy, FILE).unwrap();
                s.commit(other).unwrap();
                s.close();
                copy.read(FILE).unwrap()
            };
            d.tamper(FILE, |b| { *b = theirs; if version { newer(b) } });
            let on_disk = d.read(FILE).unwrap();
            for what in ["commit", "checkpoint"] {
                let answer = if what == "commit" { mine.commit(&next).map(|_| ()) } else { mine.checkpoint() };
                match answer {
                    Err(StoreError::ChangedOnDisk | StoreError::NewerFormat { .. }) if d.read(FILE).unwrap() == on_disk => self.outcome(fault, "the save is refused"),
                    Ok(()) => self.wrong(fault, format!("{what} overwrote what the other program had saved")),
                    Err(e) => self.wrong(fault, format!("{what}: {e}; file changed: {}", d.read(FILE).unwrap() != on_disk)),
                }
            }
        }
        session.close();
        // An old version meets a new file.
        let fault = "file from a newer version";
        self.count(fault);
        disk.tamper(FILE, |b| newer(b));
        let on_disk = disk.read(FILE).unwrap();
        match S::open(&disk, FILE) {
            Err(StoreError::NewerFormat { .. }) => self.outcome(fault, "refused, with the version"),
            Err(e) => self.wrong(fault, format!("refused for another reason: {e}")),
            Ok((mut s, _)) => {
                let _ = s.commit(other);
                let _ = s.checkpoint();
                self.wrong(fault, "the old program opened it for writing".into());
            }
        }
        if disk.read(FILE).unwrap() != on_disk {
            self.wrong(fault, "the file was changed".into());
        }
        if Self::others(&disk) != kept {
            self.wrong(fault, "another project on the disk changed".into());
        }
    }
}

/// Locks belong to the programs of the original disk, not to a copy of it.
fn drop_locks(disk: &Disk) {
    disk.release_all();
}
