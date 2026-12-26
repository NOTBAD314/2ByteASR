//! A disk that forgets what was not synced.
//!
//! Every operation changes the live view at once. On a crash, only what was
//! synced is certain; each later operation may have reached the platter
//! whole, in part or not at all, and not in order. Names (create, rename,
//! remove) become certain with [`Disk::sync_dir`] only.

use crate::{Res, StoreError};
use std::cell::RefCell;
use std::collections::BTreeMap;
use std::rc::Rc;

pub const SECTOR: usize = 512;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Fault {
    /// Power is gone before the operation.
    Crash,
    /// The operation and all later writes fail until space is freed.
    NoSpace,
    /// This one operation fails.
    Broken,
}

#[derive(Clone, Debug)]
enum Op {
    Write { file: u64, at: usize, bytes: Vec<u8> },
    Cut { file: u64, len: usize },
    Name { name: String, file: Option<u64> },
}

type Visit = Rc<RefCell<Option<Box<dyn FnOnce()>>>>;

#[derive(Clone, Default)]
struct Inner {
    visit: Option<(usize, Visit)>,
    names: BTreeMap<String, u64>,
    files: BTreeMap<u64, Vec<u8>>,
    safe_names: BTreeMap<String, u64>,
    safe_files: BTreeMap<u64, Vec<u8>>,
    pending: Vec<Op>,
    next: u64,
    count: usize,
    fault: Option<(usize, Fault)>,
    dead: bool,
    full: bool,
    locks: BTreeMap<String, u64>,
    log: Vec<String>,
}

#[derive(Clone, Default)]
pub struct Disk(Rc<RefCell<Inner>>);

/// Held by one session; gone when the session or the machine is.
pub struct Lock {
    disk: Disk,
    name: String,
    token: u64,
}

impl Drop for Lock {
    fn drop(&mut self) {
        let mut d = self.disk.0.borrow_mut();
        if d.locks.get(&self.name) == Some(&self.token) {
            d.locks.remove(&self.name);
        }
    }
}

fn put(data: &mut Vec<u8>, at: usize, bytes: &[u8]) {
    if data.len() < at + bytes.len() {
        data.resize(at + bytes.len(), 0);
    }
    data[at..at + bytes.len()].copy_from_slice(bytes);
}

impl Disk {
    pub fn new() -> Disk {
        Disk::default()
    }

    /// An independent disk with the same content.
    pub fn duplicate(&self) -> Disk {
        Disk(Rc::new(RefCell::new(self.0.borrow().clone())))
    }

    /// Let the operation with this number (counted from now) go wrong.
    pub fn arm(&self, after: usize, fault: Fault) {
        let mut d = self.0.borrow_mut();
        d.fault = Some((d.count + after, fault));
    }

    /// Let somebody else work on the disk just before the operation with this
    /// number (counted from now).
    pub fn visit(&self, before: usize, somebody: Box<dyn FnOnce()>) {
        let mut d = self.0.borrow_mut();
        d.visit = Some((d.count + before, Rc::new(RefCell::new(Some(somebody)))));
    }

    pub fn free_space(&self) {
        let mut d = self.0.borrow_mut();
        d.full = false;
        d.fault = None;
    }

    /// Changing operations so far.
    pub fn operations(&self) -> usize {
        self.0.borrow().count
    }

    pub fn log(&self) -> Vec<String> {
        self.0.borrow().log.clone()
    }

    fn step(&self, what: String, needs_space: bool) -> Res<()> {
        let mut d = self.0.borrow_mut();
        if d.visit.as_ref().is_some_and(|(at, _)| *at == d.count) {
            let (_, somebody) = d.visit.take().unwrap();
            drop(d);
            if let Some(work) = somebody.take() {
                work();
            }
            d = self.0.borrow_mut();
        }
        if d.dead {
            return Err(StoreError::Crashed);
        }
        let n = d.count;
        d.count += 1;
        d.log.push(what);
        match d.fault {
            Some((at, Fault::Crash)) if at == n => {
                d.dead = true;
                return Err(StoreError::Crashed);
            }
            Some((at, Fault::NoSpace)) if at <= n => d.full = true,
            Some((at, Fault::Broken)) if at == n => return Err(StoreError::Io("the device reported an error".into())),
            _ => {}
        }
        if d.full && needs_space { Err(StoreError::NoSpace) } else { Ok(()) }
    }

    pub fn exists(&self, name: &str) -> bool {
        self.0.borrow().names.contains_key(name)
    }

    pub fn names(&self) -> Vec<String> {
        self.0.borrow().names.keys().cloned().collect()
    }

    pub fn read(&self, name: &str) -> Res<Vec<u8>> {
        let d = self.0.borrow();
        if d.dead {
            return Err(StoreError::Crashed);
        }
        d.names.get(name).map(|f| d.files[f].clone()).ok_or(StoreError::NotFound)
    }

    pub fn create(&self, name: &str) -> Res<()> {
        self.step(format!("create {name}"), true)?;
        let mut d = self.0.borrow_mut();
        d.next += 1;
        let f = d.next;
        d.files.insert(f, vec![]);
        d.names.insert(name.into(), f);
        d.pending.push(Op::Name { name: name.into(), file: Some(f) });
        Ok(())
    }

    pub fn append(&self, name: &str, bytes: &[u8]) -> Res<()> {
        self.step(format!("write {} bytes to {name}", bytes.len()), true)?;
        let mut d = self.0.borrow_mut();
        let f = *d.names.get(name).ok_or(StoreError::NotFound)?;
        let data = d.files.get_mut(&f).unwrap();
        let at = data.len();
        data.extend_from_slice(bytes);
        d.pending.push(Op::Write { file: f, at, bytes: bytes.to_vec() });
        Ok(())
    }

    pub fn cut(&self, name: &str, len: usize) -> Res<()> {
        self.step(format!("cut {name} to {len}"), false)?;
        let mut d = self.0.borrow_mut();
        let f = *d.names.get(name).ok_or(StoreError::NotFound)?;
        d.files.get_mut(&f).unwrap().truncate(len);
        d.pending.push(Op::Cut { file: f, len });
        Ok(())
    }

    pub fn sync(&self, name: &str) -> Res<()> {
        self.step(format!("sync {name}"), false)?;
        let mut d = self.0.borrow_mut();
        let f = *d.names.get(name).ok_or(StoreError::NotFound)?;
        let now = d.files[&f].clone();
        d.safe_files.insert(f, now);
        d.pending.retain(|o| !matches!(o, Op::Write { file, .. } | Op::Cut { file, .. } if *file == f));
        Ok(())
    }

    pub fn rename(&self, from: &str, to: &str) -> Res<()> {
        self.step(format!("rename {from} to {to}"), false)?;
        let mut d = self.0.borrow_mut();
        let f = d.names.remove(from).ok_or(StoreError::NotFound)?;
        d.names.insert(to.into(), f);
        d.pending.push(Op::Name { name: to.into(), file: Some(f) });
        d.pending.push(Op::Name { name: from.into(), file: None });
        Ok(())
    }

    /// A second name for the same data, as a hard link.
    pub fn link(&self, from: &str, to: &str) -> Res<()> {
        self.step(format!("link {from} as {to}"), true)?;
        let mut d = self.0.borrow_mut();
        let f = *d.names.get(from).ok_or(StoreError::NotFound)?;
        d.names.insert(to.into(), f);
        d.pending.push(Op::Name { name: to.into(), file: Some(f) });
        Ok(())
    }

    pub fn remove(&self, name: &str) -> Res<()> {
        self.step(format!("remove {name}"), false)?;
        let mut d = self.0.borrow_mut();
        d.names.remove(name).ok_or(StoreError::NotFound)?;
        d.pending.push(Op::Name { name: name.into(), file: None });
        Ok(())
    }

    pub fn sync_dir(&self) -> Res<()> {
        self.step("sync the folder".into(), false)?;
        let mut d = self.0.borrow_mut();
        d.safe_names = d.names.clone();
        d.pending.retain(|o| !matches!(o, Op::Name { .. }));
        Ok(())
    }

    pub fn lock(&self, name: &str) -> Res<Lock> {
        let mut d = self.0.borrow_mut();
        if d.locks.contains_key(name) {
            return Err(StoreError::Busy);
        }
        d.next += 1;
        let token = d.next;
        d.locks.insert(name.into(), token);
        drop(d);
        Ok(Lock { disk: self.clone(), name: name.into(), token })
    }

    /// Long ago enough for everything to have reached the platter.
    pub fn settle(&self) {
        let mut d = self.0.borrow_mut();
        d.safe_names = d.names.clone();
        d.safe_files = d.files.clone();
        d.pending.clear();
    }

    /// Every program that held a lock is gone.
    pub fn release_all(&self) {
        self.0.borrow_mut().locks.clear();
    }

    /// The disk after the machine starts again. `chance` decides, for each
    /// operation that was not synced, how much of it arrived.
    pub fn after_power_cut(&self, chance: &mut dyn FnMut(usize) -> usize) -> Disk {
        let d = self.0.borrow();
        let (mut names, mut files) = (d.safe_names.clone(), d.safe_files.clone());
        // Names are journaled by the file system: a prefix of them arrives.
        let changes = d.pending.iter().filter(|o| matches!(o, Op::Name { .. })).count();
        let mut named = chance(changes + 1);
        for op in &d.pending {
            match op {
                Op::Name { name, file } => {
                    if named > 0 {
                        named -= 1;
                        match file {
                            Some(f) => names.insert(name.clone(), *f),
                            None => names.remove(name),
                        };
                    }
                }
                Op::Write { file, at, bytes } => {
                    let data = files.entry(*file).or_default();
                    match chance(4) {
                        0 => {}
                        1 => put(data, *at, bytes),
                        // The length arrived, the content did not.
                        2 => put(data, *at, &vec![0; bytes.len()]),
                        _ => {
                            for (k, part) in bytes.chunks(SECTOR).enumerate() {
                                if chance(2) == 1 {
                                    put(data, at + k * SECTOR, part);
                                }
                            }
                        }
                    }
                }
                Op::Cut { file, len } => {
                    if chance(2) == 1 {
                        files.entry(*file).or_default().truncate(*len);
                    }
                }
            }
        }
        for f in names.values() {
            files.entry(*f).or_default();
        }
        files.retain(|f, _| names.values().any(|n| n == f));
        Disk(Rc::new(RefCell::new(Inner {
            safe_names: names.clone(), safe_files: files.clone(), names, files, next: d.next, ..Inner::default()
        })))
    }

    /// Change bytes behind everybody's back: rot, a careless tool, a virus
    /// scanner. Not an operation, and durable at once.
    pub fn tamper(&self, name: &str, change: impl FnOnce(&mut Vec<u8>)) {
        let mut d = self.0.borrow_mut();
        let f = d.names[name];
        let mut data = d.files[&f].clone();
        change(&mut data);
        d.files.insert(f, data.clone());
        d.safe_files.insert(f, data);
    }

    pub fn lose(&self, name: &str) {
        let mut d = self.0.borrow_mut();
        d.names.remove(name);
        d.safe_names.remove(name);
    }
}
