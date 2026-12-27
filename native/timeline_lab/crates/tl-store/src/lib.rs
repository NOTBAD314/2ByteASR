//! Fault injection for the project file, and a stand-in to aim it at.
//!
//! The real 2BYTES01 format is not in this repository or any other the lab
//! could reach, so nothing here reads or writes it. [`ProjectStore`] is what
//! the lab needs from the real one; [`standin::Standin`] is a small
//! provisional implementation (ASSUMED layout, see `CONTRACT.md`) that keeps
//! the fault injection honest until the real store is connected.
//!
//! * [`disk`]: a simulated disk with a volatile cache, crashes and full disks
//! * [`standin`]: the provisional store, plus deliberate defects
//! * [`faults`]: every fault of the task, against any `ProjectStore`

pub mod disk;
pub mod faults;
pub mod standin;

use disk::Disk;
use std::fmt;
use tl_contract::Project;

/// Files that belong to a project, by name: fonts, puppets, paint layers.
pub type Attachments = Vec<(String, Vec<u8>)>;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum StoreError {
    /// The power went out; nothing after this point ran.
    Crashed,
    NoSpace,
    Io(String),
    /// The file is not what was written, and this is what is wrong with it.
    /// `last_good` is the newest state that can still be proven.
    Damaged { what: String, last_good: Option<u64> },
    /// Written by a newer version. Never written to.
    NewerFormat { found: u32 },
    MissingAttachment(String),
    /// Somebody else has the project open for writing.
    Busy,
    /// The file is not the one this session last saw.
    ChangedOnDisk,
    NotFound,
}

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{self:?}")
    }
}

pub type Res<T> = Result<T, StoreError>;

/// What an opened file holds.
#[derive(Clone, Debug)]
pub struct Opened {
    pub project: Project,
    /// Number of the last commit in it.
    pub commit: u64,
    /// Set when something was found missing or was repaired on the way:
    /// the user has to be told.
    pub notice: Option<String>,
}

/// One session on one project file.
pub trait ProjectStore: Sized {
    const NAME: &'static str;
    fn create(disk: &Disk, path: &str, project: &Project, attachments: &Attachments) -> Res<Self>;
    fn open(disk: &Disk, path: &str) -> Res<(Self, Opened)>;
    /// Returns once the commit survives a power cut.
    fn commit(&mut self, project: &Project) -> Res<u64>;
    /// Fold the increments into a new base; keeps the previous file.
    fn checkpoint(&mut self) -> Res<()>;
    /// The newest state that can still be proven, without touching the file.
    fn salvage(disk: &Disk, path: &str) -> Res<Opened>;
    fn close(self);
}
