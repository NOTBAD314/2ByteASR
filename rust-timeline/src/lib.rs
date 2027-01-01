//! In-memory geometry only. Python owns all rich objects and track policies.
mod edits;
mod ffi;
mod index;
pub use index::Clip;
use index::Index;
use std::collections::HashSet;

type Result<T> = std::result::Result<T, i64>;
const INVALID: i64 = -3;

#[derive(Default)]
struct Delta {
    op: Edit,
    moved: Vec<i64>,
    offset: i64,
    before: Vec<Clip>,
    after: Vec<Clip>,
    shifts: Vec<(i64, i64, i64)>, // track, cut in, cut out
}
impl Delta {
    fn replay(&self, index: &mut Index, forward: bool) {
        let (remove, insert) = if forward {
            (&self.before, &self.after)
        } else {
            (&self.after, &self.before)
        };
        for c in remove {
            index.remove(c.id);
        }
        for &(track, a, b) in &self.shifts {
            if forward {
                index.shift(track, b, a - b);
            } else {
                index.shift(track, a, b - a);
            }
        }
        for &id in &self.moved {
            let row = index.get(id).unwrap();
            index.remove(id);
            index.insert(row.offset(if forward { self.offset } else { -self.offset }));
        }
        for &c in insert {
            index.insert(c);
        }
    }
}

#[derive(Default)]
pub struct Timeline {
    index: Index,
    revision: i64,
    past: Vec<Delta>,
    future: Vec<Delta>,
}

impl Timeline {
    pub fn get(&self, id: i64) -> Option<Clip> {
        self.index.get(id)
    }
    pub fn query(&self, track: i64, a: i64, b: i64) -> Vec<Clip> {
        self.index.query(track, a, b)
    }
    pub fn snap(&self, track: i64, t: i64, tolerance: i64, exclude: i64) -> Option<i64> {
        self.index.snap(track, t, tolerance, exclude)
    }
    pub fn apply(&mut self, rows: &[Clip], removed: &[i64], record: bool) -> Result<i64> {
        let mut seen = HashSet::with_capacity(rows.len() + removed.len());
        let mut d = Delta::default();
        for &c in rows {
            if !c.valid() || !seen.insert(c.id) {
                return Err(INVALID);
            }
            if let Some(old) = self.get(c.id) {
                if old == c {
                    continue;
                }
                d.before.push(old);
            }
            d.after.push(c);
        }
        for &id in removed {
            if id <= 0 || !seen.insert(id) {
                return Err(INVALID);
            }
            if let Some(old) = self.get(id) {
                d.before.push(old);
            }
        }
        self.commit(d, record)
    }
    fn commit(&mut self, d: Delta, record: bool) -> Result<i64> {
        if d.moved.is_empty() && d.before.is_empty() && d.after.is_empty() && d.shifts.is_empty() {
            return Ok(self.revision);
        }
        let next = self.revision.checked_add(1).ok_or(INVALID)?;
        d.replay(&mut self.index, true);
        self.future.clear();
        if record {
            self.past.push(d);
        } else {
            self.past.clear();
        }
        self.revision = next;
        Ok(next)
    }
    pub fn history(&mut self, redo: bool) -> Result<i64> {
        let next = self.revision.checked_add(1).ok_or(INVALID)?;
        let (from, to) = if redo {
            (&mut self.future, &mut self.past)
        } else {
            (&mut self.past, &mut self.future)
        };
        let d = from.pop().ok_or(-4)?;
        d.replay(&mut self.index, redo);
        to.push(d);
        self.revision = next;
        Ok(next)
    }
}

pub use edits::boundary;
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum Edit {
    #[default]
    Batch,
    Split,
    Shift,
    Ripple,
    TrimStart,
    TrimEnd,
}
impl Timeline {
    pub fn last_edit(&self) -> Option<Edit> {
        self.past.last().map(|d| d.op)
    }
}
