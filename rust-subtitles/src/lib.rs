//! Derived, revision-bound index. Never owns the project or an undo stack.
pub mod edit;
pub mod panel;
pub mod scan;
use anyhow::{Result, ensure};
use serde::{Deserialize, Serialize};
use std::{
    collections::{HashMap, HashSet},
    sync::Arc,
};
pub type Key = Arc<str>;
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Stamp {
    pub head: String,
    pub revision: u64,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Cue {
    pub id: Key,
    pub start: i64,
    pub end: i64,
    pub text: Key,
    pub speaker: Key,
    pub review: bool,
    pub translated: bool,
}
impl Cue {
    fn valid(&self) -> bool {
        !self.id.is_empty() && self.start >= 0 && self.start < self.end
    }
    fn key(&self) -> (i64, i64, &str) {
        (self.start, self.end, &self.id)
    }
    fn moved(&self, d: i64) -> Self {
        Self {
            start: self.start + d,
            end: self.end + d,
            ..self.clone()
        }
    }
}
#[derive(Default, Clone)]
pub struct Fold(HashMap<char, char>);
impl Fold {
    /// Build a fixed per-session table. Do not fold the stored caption itself.
    #[cfg(windows)]
    pub fn chinese() -> Result<Self> {
        use windows_sys::Win32::Globalization::{LCMAP_SIMPLIFIED_CHINESE, LCMapStringW};
        let input: Vec<u16> = (0x3400..=0x9fff).chain(0xf900..=0xfaff).collect();
        let mut output = vec![0u16; input.len()];
        // SAFETY: distinct live buffers of exactly the supplied UTF-16 lengths.
        let count = unsafe {
            LCMapStringW(
                0x0804,
                LCMAP_SIMPLIFIED_CHINESE,
                input.as_ptr(),
                input.len() as i32,
                output.as_mut_ptr(),
                output.len() as i32,
            )
        };
        ensure!(
            count == input.len() as i32,
            "Windows Chinese conversion unavailable"
        );
        Ok(Self::new(
            input
                .into_iter()
                .zip(output)
                .filter(|(a, b)| a != b)
                .filter_map(|(a, b)| Some((char::from_u32(a.into())?, char::from_u32(b.into())?))),
        ))
    }
    /// Supply the host's canonical, one-codepoint mappings before building.
    pub fn new(pairs: impl IntoIterator<Item = (char, char)>) -> Self {
        Self(pairs.into_iter().collect())
    }
    fn text(&self, s: &str) -> String {
        s.chars()
            .map(|c| self.0.get(&c).copied().unwrap_or(c))
            .collect()
    }
    fn grams(&self, s: &str) -> impl Iterator<Item = (char, char)> + '_ {
        let t = self.text(s);
        let mut prev = None;
        t.chars()
            .filter_map(move |c| prev.replace(c).map(|p| (p, c)))
            .collect::<Vec<_>>()
            .into_iter()
    }
}
const SIZE: usize = 256;
struct Block {
    rows: Vec<Cue>,
    offset: i64,
    rank: usize,
    max: i64,
    prefix: i64,
}
impl Block {
    fn new(rows: Vec<Cue>) -> Self {
        let mut b = Self {
            rows,
            offset: 0,
            rank: 0,
            max: 0,
            prefix: 0,
        };
        b.refresh();
        b
    }
    fn refresh(&mut self) {
        self.max = self.rows.iter().map(|c| c.end).max().unwrap_or(0) + self.offset;
    }
    fn last(&self) -> Cue {
        self.rows.last().unwrap().moved(self.offset)
    }
    fn flush(&mut self) {
        if self.offset != 0 {
            for c in &mut self.rows {
                c.start += self.offset;
                c.end += self.offset;
            }
            self.offset = 0;
        }
    }
}
#[derive(Default)]
pub struct Filter<'a> {
    pub speaker: Option<&'a str>,
    pub review: bool,
    pub untranslated: bool,
    pub shorter: Option<i64>,
    pub longer: Option<i64>,
    pub terms: &'a [&'a str],
    pub equivalent: bool,
}
#[derive(Debug, Serialize)]
pub struct Notice {
    pub stamp: Stamp,
    pub ids: Vec<Key>,
    pub ranks: Option<(usize, usize)>,
}
pub struct Index {
    stamp: Stamp,
    blocks: Vec<Block>,         // never empty inside
    by_id: HashMap<Key, usize>, // stable block slot, independent of rank
    order: Vec<usize>,
    free: Vec<usize>,
    fold: Fold,
    posts: HashMap<(char, char), HashSet<Key>>,
}
impl Index {
    pub fn build(stamp: Stamp, mut rows: Vec<Cue>, fold: Fold) -> Result<Self> {
        rows.sort_unstable_by(|a, b| a.key().cmp(&b.key()));
        let mut s = Self {
            stamp,
            blocks: vec![],
            order: vec![],
            free: vec![],
            by_id: HashMap::with_capacity(rows.len()),
            posts: HashMap::new(),
            fold,
        };
        for chunk in rows.chunks(SIZE) {
            let slot = s.blocks.len();
            for c in chunk {
                ensure!(
                    c.valid() && s.by_id.insert(c.id.clone(), slot).is_none(),
                    "bad or duplicate cue"
                );
                s.post(c, true);
            }
            s.order.push(slot);
            s.blocks.push(Block::new(chunk.to_vec()));
        }
        s.reindex(0);
        Ok(s)
    }
    fn post(&mut self, c: &Cue, add: bool) {
        for g in self.fold.grams(&c.text) {
            if add {
                self.posts.entry(g).or_default().insert(c.id.clone());
            } else if let Some(p) = self.posts.get_mut(&g) {
                p.remove(&c.id);
                if p.is_empty() {
                    self.posts.remove(&g);
                }
            }
        }
    }
    fn reindex(&mut self, from: usize) {
        let (mut rank, mut max) = if from == 0 {
            (0, 0)
        } else {
            let p = &self.blocks[self.order[from - 1]];
            (p.rank + p.rows.len(), p.prefix)
        };
        for &i in &self.order[from..] {
            let b = &mut self.blocks[i];
            b.rank = rank;
            rank += b.rows.len();
            max = max.max(b.max);
            b.prefix = max;
        }
    }
    pub fn stamp(&self) -> &Stamp {
        &self.stamp
    }
    pub fn read(&self, v: &Stamp) -> Result<View<'_>> {
        ensure!(v == &self.stamp, "stale revision");
        Ok(View(self))
    }
    fn locate(&self, id: &str) -> Option<(usize, usize)> {
        let i = *self.by_id.get(id)?;
        Some((i, self.blocks[i].rows.iter().position(|c| &*c.id == id)?))
    }
    fn at(&self, n: usize) -> Option<(usize, usize)> {
        if n >= self.by_id.len() {
            return None;
        }
        let k = self.order.partition_point(|&i| self.blocks[i].rank <= n) - 1;
        Some((k, n - self.blocks[self.order[k]].rank))
    }
    fn check(&self, base: &Stamp, next: &Stamp) -> Result<()> {
        ensure!(
            base == &self.stamp
                && base.revision.checked_add(1) == Some(next.revision)
                && !next.head.is_empty()
                && next.head != base.head,
            "wrong edge"
        );
        Ok(())
    }
    /// Consume only a complete accepted change set. Undo feeds the same interface.
    pub fn accepted(
        &mut self,
        base: &Stamp,
        next: Stamp,
        removed: &[Key],
        changed: Vec<Cue>,
    ) -> Result<Notice> {
        self.check(base, &next)?;
        self.replace_rows(next, removed, changed)
    }

    // Only callers holding the entire unpublished index can compose these pieces.
    fn replace_rows(&mut self, next: Stamp, removed: &[Key], changed: Vec<Cue>) -> Result<Notice> {
        let mut seen = HashSet::new();
        for id in removed {
            ensure!(
                self.by_id.contains_key(id) && seen.insert(id.clone()),
                "invalid removal"
            );
        }
        for c in &changed {
            ensure!(c.valid() && seen.insert(c.id.clone()), "bad change");
        }
        let mut first = self.order.len();
        let old_len = self.by_id.len();
        let mut earliest = usize::MAX;
        let mut latest = 0;
        for id in &seen {
            if let Some((i, j)) = self.locate(id) {
                let n = self.blocks[i].rank + j;
                earliest = earliest.min(n);
                latest = latest.max(n + 1);
            }
        }
        let mut structural = false;
        let mut insert = vec![];
        for (id, new) in removed
            .iter()
            .map(|k| (k, None))
            .chain(changed.iter().map(|c| (&c.id, Some(c))))
        {
            if let Some((i, j)) = self.locate(id) {
                let b = &self.blocks[i];
                let old = b.rows[j].moved(b.offset);

                if new.is_none_or(|c| c.text != old.text) {
                    self.post(&old, false);
                    if let Some(c) = new {
                        self.post(c, true);
                    }
                }
                if let Some(c) = new.filter(|c| c.key() == old.key()) {
                    self.blocks[i].rows[j] = c.moved(-self.blocks[i].offset);
                    continue;
                }
                let b = &mut self.blocks[i];
                b.rows.remove(j);
                b.refresh();
                self.by_id.remove(id);
                let k = self
                    .order
                    .binary_search_by_key(&self.blocks[i].rank, |&s| self.blocks[s].rank)
                    .unwrap();
                first = first.min(k);
                if self.blocks[i].rows.is_empty() {
                    self.order.remove(k);
                    self.free.push(i);
                }
            } else if let Some(c) = new {
                self.post(c, true);
            }
            structural = true;
            if let Some(c) = new {
                insert.push(c);
            }
        }
        for c in insert {
            if self.order.is_empty() {
                self.add_block(0, vec![c.clone()]);
                first = 0;
                continue;
            }
            let k = self
                .order
                .partition_point(|&s| self.blocks[s].last().key() < c.key())
                .min(self.order.len() - 1);
            first = first.min(k);
            let i = self.order[k];
            let b = &mut self.blocks[i];
            b.flush();
            let j = b.rows.partition_point(|r| r.key() < c.key());
            b.rows.insert(j, c.clone());
            self.by_id.insert(c.id.clone(), i);
            let tail = (b.rows.len() > 2 * SIZE).then(|| b.rows.split_off(SIZE));
            b.refresh();
            if let Some(t) = tail {
                self.add_block(k + 1, t);
            }
        }
        if structural {
            self.reindex(first);
            for c in &changed {
                let (i, j) = self.locate(&c.id).unwrap();
                let n = self.blocks[i].rank + j;
                earliest = earliest.min(n);
                latest = latest.max(n + 1);
            }
            if old_len != self.by_id.len() {
                latest = old_len.max(self.by_id.len());
            }
        }
        self.stamp = next.clone();
        Ok(Notice {
            stamp: next,
            ids: removed
                .iter()
                .cloned()
                .chain(changed.into_iter().map(|c| c.id))
                .collect(),
            ranks: (earliest < latest).then_some((earliest, latest)),
        })
    }
    fn add_block(&mut self, k: usize, rows: Vec<Cue>) {
        let i = self.free.pop().unwrap_or(self.blocks.len());
        for c in &rows {
            self.by_id.insert(c.id.clone(), i);
        }
        if i == self.blocks.len() {
            self.blocks.push(Block::new(rows));
        } else {
            self.blocks[i] = Block::new(rows);
        }
        self.order.insert(k, i);
    }
    /// Consume one accepted ripple. Boundary fragments use final coordinates,
    /// so remove their previous values before translating the remaining suffix.
    /// A failed update consumes the cache. No partial view or intermediate notice escapes.
    pub fn ripple(
        mut self,
        base: &Stamp,
        next: Stamp,
        pivot: i64,
        by: i64,
        mut removed: Vec<Key>,
        changed: Vec<Cue>,
    ) -> Result<Self> {
        self.check(base, &next)?;
        for cue in &changed {
            if self.by_id.contains_key(&cue.id) {
                removed.push(cue.id.clone());
            }
        }
        if !removed.is_empty() {
            self.replace_rows(next.clone(), &removed, Vec::new())?;
        }
        let n = self.by_id.len();
        let (mut lo, mut hi) = (0, n);
        let view = View(&self);
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            let Some(cue) = view.nth(mid) else {
                anyhow::bail!("unknown rank")
            };
            if cue.start < pivot {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        if lo < n {
            self.move_ranks(next.clone(), lo, n, by)?;
        }
        if !changed.is_empty() {
            self.replace_rows(next.clone(), &[], changed)?;
        }
        self.stamp = next;
        Ok(self)
    }

    /// Accepted rigid translation of contiguous time ranks. Reject crossing a neighbour.
    pub fn shifted(
        &mut self,
        base: &Stamp,
        next: Stamp,
        lo: usize,
        hi: usize,
        d: i64,
    ) -> Result<Notice> {
        self.check(base, &next)?;
        self.move_ranks(next, lo, hi, d)
    }

    fn move_ranks(&mut self, next: Stamp, lo: usize, hi: usize, d: i64) -> Result<Notice> {
        ensure!(lo < hi && hi <= self.by_id.len(), "invalid span");
        let v = View(self);
        let a = v.nth(lo).unwrap();
        let z = v.nth(hi - 1).unwrap();
        ensure!(
            a.start.checked_add(d).is_some_and(|x| x >= 0) && z.end.checked_add(d).is_some(),
            "overflow"
        );
        let (k, x) = self.at(lo).unwrap();
        let (l, y) = self.at(hi - 1).unwrap();
        for &i in &self.order[k..=l] {
            ensure!(self.blocks[i].max.checked_add(d).is_some(), "overflow");
        }
        ensure!(
            (lo == 0 || v.nth(lo - 1).unwrap().key() < a.moved(d).key())
                && v.nth(hi).is_none_or(|p| z.moved(d).key() < p.key()),
            "reordered"
        );
        for n in k..=l {
            let b = &mut self.blocks[self.order[n]];
            let left = if n == k { x } else { 0 };
            let right = if n == l { y + 1 } else { b.rows.len() };
            if left == 0 && right == b.rows.len() {
                b.offset += d;
                b.max += d;
            } else {
                b.flush();
                for c in &mut b.rows[left..right] {
                    c.start += d;
                    c.end += d;
                }
                b.refresh();
            }
        }
        self.reindex(k);
        self.stamp = next.clone();
        Ok(Notice {
            stamp: next,
            ids: vec![],
            ranks: Some((lo, hi)),
        })
    }
}
pub struct View<'a>(&'a Index);
impl View<'_> {
    pub fn count(&self) -> usize {
        self.0.by_id.len()
    }
    pub fn get(&self, id: &str) -> Option<(usize, Cue)> {
        let (i, j) = self.0.locate(id)?;
        let b = &self.0.blocks[i];
        Some((b.rank + j, b.rows[j].moved(b.offset)))
    }
    pub fn nth(&self, n: usize) -> Option<Cue> {
        let (k, j) = self.0.at(n)?;
        let b = &self.0.blocks[self.0.order[k]];
        Some(b.rows[j].moved(b.offset))
    }
    /// Borrow identifiers and effective intervals in rank order. One block
    /// lookup per walk, not a binary search and an owned Cue for every rank.
    pub fn ordered(&self, start: usize) -> impl Iterator<Item = (&str, i64, i64)> + '_ {
        let s = self.0;
        let first = s.at(start).map_or(s.order.len(), |(k, _)| k);
        s.order[first..].iter().flat_map(move |&i| {
            let b = &s.blocks[i];
            b.rows[start.saturating_sub(b.rank)..]
                .iter()
                .map(move |c| (c.id.as_ref(), c.start + b.offset, c.end + b.offset))
        })
    }

    /// Absolute rank, not the ordinal in a lane or a filtered viewport.
    pub fn intersecting(
        &self,
        start: i64,
        end: i64,
    ) -> impl Iterator<Item = (usize, &str, i64, i64)> + '_ {
        let s = self.0;
        let k = s.order.partition_point(|&i| s.blocks[i].prefix <= start);
        s.order[k..]
            .iter()
            .map(|&i| &s.blocks[i])
            .take_while(move |b| start < end && b.rows[0].start + b.offset < end)
            .filter(move |b| b.max > start)
            .flat_map(move |b| {
                b.rows
                    .iter()
                    .enumerate()
                    .take_while(move |(_, c)| c.start + b.offset < end)
                    .filter(move |(_, c)| c.end + b.offset > start)
                    .map(move |(j, c)| {
                        (
                            b.rank + j,
                            c.id.as_ref(),
                            c.start + b.offset,
                            c.end + b.offset,
                        )
                    })
            })
    }

    pub fn page(&self, start: usize, len: usize) -> Vec<Cue> {
        (start..start.saturating_add(len.min(2048)).min(self.count()))
            .filter_map(|n| self.nth(n))
            .collect()
    }
    pub fn range(&self, start: i64, end: i64) -> impl Iterator<Item = Cue> + '_ {
        let s = self.0;
        let k = s.order.partition_point(|&i| s.blocks[i].prefix <= start);
        s.order[k..]
            .iter()
            .map(|&i| &s.blocks[i])
            .take_while(move |b| start < end && b.rows[0].start + b.offset < end)
            .filter(move |b| b.max > start)
            .flat_map(move |b| {
                b.rows
                    .iter()
                    .take_while(move |c| c.start + b.offset < end)
                    .filter(move |c| c.end + b.offset > start)
                    .map(|c| c.moved(b.offset))
            })
    }
    pub fn playing(&self, t: i64) -> impl Iterator<Item = Cue> + '_ {
        self.range(t, t.saturating_add(1))
    }
    pub fn neighbours(&self, t: i64) -> (Option<Cue>, Option<Cue>) {
        let s = self.0;
        let k = s.order.partition_point(|&i| s.blocks[i].last().start <= t);
        let n = s.order.get(k).map_or(self.count(), |&i| {
            let b = &s.blocks[i];
            b.rank + b.rows.partition_point(|r| r.start + b.offset <= t)
        });
        (n.checked_sub(1).and_then(|p| self.nth(p)), self.nth(n))
    }
    pub fn gaps(&self, start: i64, end: i64) -> Vec<(i64, i64)> {
        let mut at = start;
        let mut out = vec![];
        for c in self.range(start, end) {
            if c.start > at {
                out.push((at, c.start));
            }
            at = at.max(c.end);
        }
        if at < end {
            out.push((at, end));
        }
        out
    }
    pub fn overlaps(&self, start: i64, end: i64) -> impl Iterator<Item = (Key, Key)> + '_ {
        let mut active = Vec::<Cue>::new();
        self.range(start, end).flat_map(move |c| {
            active.retain(|p| p.end > c.start);
            let pairs = active
                .iter()
                .map(|p| (p.id.clone(), c.id.clone()))
                .collect::<Vec<_>>();
            active.push(c);
            pairs
        })
    }
    pub fn search(&self, f: Filter, limit: usize) -> Vec<Key> {
        let s = self.0;
        let mut best: Option<&HashSet<Key>> = None;
        for term in f.terms {
            for g in s.fold.grams(term) {
                let Some(p) = s.posts.get(&g) else {
                    return vec![];
                };
                if best.is_none_or(|a| a.len() > p.len()) {
                    best = Some(p);
                }
            }
        }
        let terms: Vec<_> = f
            .terms
            .iter()
            .map(|t| {
                if f.equivalent {
                    s.fold.text(t)
                } else {
                    t.to_string()
                }
            })
            .collect();
        let matches = |c: &Cue| {
            f.speaker.is_none_or(|p| p == &*c.speaker)
                && (!f.review || c.review)
                && (!f.untranslated || !c.translated)
                && f.shorter.is_none_or(|n| c.end - c.start < n)
                && f.longer.is_none_or(|n| c.end - c.start > n)
                && if f.equivalent {
                    let t = s.fold.text(&c.text);
                    terms.iter().all(|p| t.contains(p))
                } else {
                    terms.iter().all(|p| c.text.contains(p))
                }
        };
        if let Some(p) = best.filter(|p| p.len() < self.count() / 128) {
            let mut hits: Vec<_> = p
                .iter()
                .filter_map(|id| self.get(id))
                .filter(|(_, c)| matches(c))
                .collect();
            hits.sort_unstable_by_key(|h| h.0);
            return hits.into_iter().take(limit).map(|(_, c)| c.id).collect();
        }
        s.order
            .iter()
            .flat_map(|&i| &s.blocks[i].rows)
            .filter(|c| matches(c))
            .take(limit)
            .map(|c| c.id.clone())
            .collect()
    }
}

/// A single viewport per session. Cached rows share immutable strings with the index.
#[derive(Default)]
pub struct PageCache(Option<(Stamp, usize, usize, Arc<[Cue]>)>);
impl PageCache {
    pub fn page(&mut self, v: &View<'_>, offset: usize, len: usize) -> Arc<[Cue]> {
        let len = len.min(2048);
        if let Some((version, first, size, rows)) = &self.0
            && version == v.0.stamp()
            && *first == offset
            && *size == len
        {
            return rows.clone();
        }
        let rows: Arc<[Cue]> = v.page(offset, len).into();
        self.0 = Some((v.0.stamp.clone(), offset, len, rows.clone()));
        rows
    }
    /// Missing an event always forces a refetch.
    pub fn invalidate(&mut self, base: &Stamp, n: &Notice) {
        if let Some((version, offset, len, _)) = &mut self.0 {
            if version != base
                || base.revision.checked_add(1) != Some(n.stamp.revision)
                || n.ranks
                    .is_some_and(|(a, b)| *offset < b && a < offset.saturating_add(*len))
            {
                self.0 = None;
            } else {
                *version = n.stamp.clone();
            }
        }
    }
}
impl View<'_> {
    /// Resolve a bounded list of IDs from an external ranker in its own order.
    pub fn resolve(&self, ids: &[Key]) -> Result<Vec<Option<(usize, Cue)>>> {
        ensure!(ids.len() <= 2048, "oversized result page");
        Ok(ids.iter().map(|id| self.get(id)).collect())
    }
}
