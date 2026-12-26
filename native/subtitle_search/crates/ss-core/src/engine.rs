//! The index behind a lock, for hosts with threads: many searches at once, one change at a time.

use crate::exec;
use crate::index::{Applied, Change, Index, ProjectInfo, Row, Stats};
use crate::nl::{self, Moment, Understood};
use crate::query::{Answer, Query};
use crate::replace::{self, Plan, ReplaceAsk};
use crate::store::OpenError;
use crate::terms::Glossary;
use serde::{Deserialize, Serialize};
use std::path::Path;
use std::sync::atomic::AtomicBool;
use std::sync::{Arc, RwLock, RwLockReadGuard};
use std::time::Duration;

/// What a host tells the index about its projects.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Update {
    /// The whole project as it is now. Texts that did not change are not indexed again.
    Reconcile { project: ProjectInfo, rows: Vec<Row> },
    /// Edits since `base_revision`.
    Apply {
        project_id: String,
        #[serde(default)]
        epoch: String,
        base_revision: u64,
        revision: u64,
        changes: Vec<Change>,
    },
    Drop { project_id: String },
}

#[derive(Default)]
pub struct Engine {
    index: RwLock<Index>,
    glossary: RwLock<Arc<Glossary>>,
}

fn clock() -> impl Fn() -> Duration {
    #[cfg(not(target_arch = "wasm32"))]
    {
        let start = std::time::Instant::now();
        move || start.elapsed()
    }
    #[cfg(target_arch = "wasm32")]
    || Duration::ZERO
}

impl Engine {
    pub fn new(index: Index, glossary: Glossary) -> Engine {
        Engine { index: RwLock::new(index), glossary: RwLock::new(Arc::new(glossary)) }
    }

    /// A panic while the lock was held cannot leave half a change behind that a reader could trust, so it is not hidden.
    pub fn index(&self) -> RwLockReadGuard<'_, Index> {
        self.index.read().expect("the index panicked during a change; reopen it")
    }

    pub fn glossary(&self) -> Arc<Glossary> {
        self.glossary.read().unwrap().clone()
    }

    pub fn set_glossary(&self, glossary: Glossary) {
        *self.glossary.write().unwrap() = Arc::new(glossary);
    }

    pub fn update(&self, update: Update) -> Applied {
        let mut index = self.index.write().expect("the index panicked during a change; reopen it");
        match update {
            Update::Reconcile { project, rows } => index.reconcile(project, rows),
            Update::Apply { project_id, epoch, base_revision, revision, changes } => index.apply(&project_id, &epoch, base_revision, revision, &changes),
            Update::Drop { project_id } => {
                let removed = index.project(&project_id).map_or(0, |_| index.rows(&project_id).count());
                index.drop_project(&project_id);
                Applied::Applied { revision: 0, inserted: 0, retexted: 0, retimed: 0, removed, unchanged: 0 }
            }
        }
    }

    pub fn search(&self, query: &Query, cancel: Option<&AtomicBool>) -> Answer {
        let elapsed = clock();
        let glossary = self.glossary();
        exec::run(&self.index(), &glossary, query, cancel, elapsed)
    }

    /// Reads a question in Chinese; `search` answers what it returns.
    pub fn understand(&self, question: &str, moment: &Moment) -> Understood {
        let glossary = self.glossary();
        nl::understand(question, moment, &self.index(), &glossary)
    }

    pub fn plan(&self, ask: &ReplaceAsk, cancel: Option<&AtomicBool>) -> Plan {
        let glossary = self.glossary();
        replace::plan(&self.index(), &glossary, ask, cancel)
    }

    pub fn stats(&self) -> Stats {
        self.index().stats()
    }

    /// Compacts beside the running searches; only the swap waits for them. False when the index changed meanwhile.
    pub fn compact(&self) -> bool {
        let next = self.index().compacted();
        let Some(next) = next else { return true };
        let mut index = self.index.write().unwrap();
        if index.generation() + 1 != next.generation() {
            return false;
        }
        *index = next;
        true
    }

    pub fn save(&self, path: &Path) -> std::io::Result<u64> {
        self.index().save(path)
    }

    pub fn open(path: &Path, glossary: Glossary) -> Result<Engine, OpenError> {
        Ok(Engine::new(Index::open(path)?, glossary))
    }
}
