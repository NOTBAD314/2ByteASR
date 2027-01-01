//! Sorted, bounded leaves. Whole suffix leaves move by changing one offset.
//! A leaf crossing a shift boundary is materialized before editing its rows.
use std::collections::HashMap;

const LIMIT: usize = 128;
const _: () = assert!(LIMIT <= u8::MAX as usize); // including the row that triggers a split

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Clip {
    pub id: i64,
    pub track: i64,
    pub start: i64,
    pub end: i64,
    pub source: i64,
}
impl Clip {
    pub fn valid(self) -> bool {
        self.id > 0
            && self.track > 0
            && self.start >= 0
            && self.start < self.end
            && self.source >= 0
    }
    pub fn key(self) -> (i64, i64) {
        (self.start, self.id)
    }
    pub fn offset(mut self, by: i64) -> Self {
        self.start += by;
        self.end += by;
        self
    }
}

#[derive(Default)]
struct Block {
    key: u64,
    rows: Vec<Clip>,
    // Slots stay stable across inserts and shifts. The two byte arrays are inverse
    // permutations: update local ranks instead of rehashing every shifted ID.
    slots: Vec<u8>,
    ranks: Vec<u8>,
    offset: i64,
    max_end: i64,
}
impl Block {
    fn first(&self) -> i64 {
        self.rows[0].start + self.offset
    }
    fn last(&self) -> (i64, i64) {
        self.rows.last().unwrap().offset(self.offset).key()
    }
    fn rerank(&mut self, from: usize) {
        for (rank, &slot) in self.slots.iter().enumerate().skip(from) {
            self.ranks[slot as usize] = rank as u8;
        }
    }
    fn insert(&mut self, row: Clip) -> u8 {
        self.materialize();
        let rank = self.rows.partition_point(|c| c.key() < row.key());
        let slot = self.rows.len() as u8;
        self.slots.insert(rank, slot);
        self.ranks.push(rank as u8);
        self.rerank(rank + 1);
        self.rows.insert(rank, row);
        self.max_end = self.max_end.max(row.end);
        slot
    }
    fn remove(&mut self, slot: u8) -> (Clip, Option<i64>) {
        let rank = self.ranks.swap_remove(slot as usize) as usize;
        // Only the owner of the last slot, if moved, needs a new location.
        let moved = self.ranks.get(slot as usize).map(|&old_rank| {
            self.slots[old_rank as usize] = slot;
            self.rows[old_rank as usize].id
        });
        self.slots.remove(rank);
        self.rerank(rank);
        (self.rows.remove(rank), moved)
    }
    fn materialize(&mut self) {
        if self.offset != 0 {
            for c in &mut self.rows {
                *c = c.offset(self.offset);
            }
            self.offset = 0;
        }
    }
    fn update_max(&mut self) {
        self.max_end = self.rows.iter().map(|c| c.end).max().unwrap_or_default() + self.offset;
    }
}

/// A block keeps its key when a neighbour splits or goes away. The segment
/// tree stores the maximum absolute end of each subtree. An old, very long
/// clip therefore cannot force a walk over every intervening block.
#[derive(Default)]
struct Track {
    blocks: Vec<Block>,
    positions: HashMap<u64, usize>,
    ends: Vec<i64>,
}

impl Track {
    fn relink(&mut self, from: usize) {
        for (i, block) in self.blocks.iter().enumerate().skip(from) {
            self.positions.insert(block.key, i);
        }
        let size = self.blocks.len().next_power_of_two() * 2;
        if size != self.ends.len() {
            self.ends = vec![i64::MIN; size];
            self.refresh(0, self.blocks.len());
        } else {
            // Include a removed tail leaf, if any.
            self.refresh(from, (self.blocks.len() + 1).min(size / 2));
        }
    }

    fn refresh(&mut self, from: usize, until: usize) {
        let base = self.ends.len() / 2;
        for i in from..until {
            self.ends[base + i] = self.blocks.get(i).map_or(i64::MIN, |b| b.max_end);
        }
        let (mut lo, mut hi) = (base + from, base + until - 1);
        while lo > 1 {
            lo /= 2;
            hi /= 2;
            for i in lo..=hi {
                self.ends[i] = self.ends[2 * i].max(self.ends[2 * i + 1]);
            }
        }
    }

    fn visit(&self, start: i64, end: i64, edges: bool, f: &mut impl FnMut(Clip)) {
        let before_end = |t: i64| t < end || (edges && t == end);
        let limit = self.blocks.partition_point(|b| before_end(b.first()));
        if limit == 0 {
            return;
        }
        let min_end = if edges {
            start
        } else {
            start.saturating_add(1)
        };
        self.overlaps(1, 0, self.ends.len() / 2, limit, min_end, &mut |block| {
            for row in &block.rows {
                let c = row.offset(block.offset);
                if !before_end(c.start) {
                    break;
                }
                if c.end > start || (edges && c.end == start) {
                    f(c);
                }
            }
        });
    }

    fn overlaps(
        &self,
        node: usize,
        lo: usize,
        len: usize,
        limit: usize,
        min_end: i64,
        f: &mut impl FnMut(&Block),
    ) {
        if lo >= limit || self.ends[node] < min_end {
            return;
        }
        if len == 1 {
            f(&self.blocks[lo]);
        } else {
            let half = len / 2;
            self.overlaps(2 * node, lo, half, limit, min_end, f);
            self.overlaps(2 * node + 1, lo + half, half, limit, min_end, f);
        }
    }
}

#[derive(Default)]
pub struct Index {
    tracks: HashMap<i64, Track>,
    locations: HashMap<i64, (i64, u64, u8)>,
    serial: u64,
}

impl Index {
    pub fn has_suffix(&self, track: i64, from: i64) -> bool {
        self.tracks
            .get(&track)
            .and_then(|t| t.blocks.last())
            .is_some_and(|b| b.last().0 >= from)
    }
    pub fn get(&self, id: i64) -> Option<Clip> {
        let &(track, key, slot) = self.locations.get(&id)?;
        let t = &self.tracks[&track];
        let b = &t.blocks[t.positions[&key]];
        Some(b.rows[b.ranks[slot as usize] as usize].offset(b.offset))
    }

    pub fn insert(&mut self, row: Clip) {
        let t = self.tracks.entry(row.track).or_default();
        let i = if t.blocks.is_empty() {
            self.serial += 1;
            t.blocks.push(Block {
                key: self.serial,
                ..Default::default()
            });
            0
        } else {
            t.blocks
                .partition_point(|b| b.last() < row.key())
                .min(t.blocks.len() - 1)
        };
        let b = &mut t.blocks[i];
        let old_max = b.max_end;
        let slot = b.insert(row);
        self.locations.insert(row.id, (row.track, b.key, slot));
        if b.rows.len() > LIMIT {
            self.serial += 1;
            let mut right = Block {
                key: self.serial,
                rows: b.rows.split_off(LIMIT / 2),
                offset: b.offset,
                ..Default::default()
            };
            for block in [b, &mut right] {
                block.slots = (0..block.rows.len() as u8).collect();
                block.ranks.clone_from(&block.slots);
                for (slot, c) in block.rows.iter().enumerate() {
                    self.locations
                        .insert(c.id, (c.track, block.key, slot as u8));
                }
                block.update_max();
            }
            t.blocks.insert(i + 1, right);
            t.relink(i);
        } else if t.ends.is_empty() {
            t.relink(0);
        } else if b.max_end != old_max {
            t.refresh(i, i + 1);
        }
    }

    pub fn remove(&mut self, id: i64) {
        let (track, key, slot) = self.locations.remove(&id).unwrap();
        let t = self.tracks.get_mut(&track).unwrap();
        let i = t.positions[&key];
        let b = &mut t.blocks[i];
        let (c, moved) = b.remove(slot);
        if let Some(moved) = moved {
            self.locations.get_mut(&moved).unwrap().2 = slot;
        }
        if b.rows.is_empty() {
            t.blocks.remove(i);
            t.positions.remove(&key);
            if t.blocks.is_empty() {
                self.tracks.remove(&track);
            } else {
                t.relink(i);
            }
        } else if c.end + b.offset == b.max_end {
            b.update_max();
            t.refresh(i, i + 1);
        }
    }

    // Caller has removed everything intersecting the cut. Inverse replay
    // removes the replacement fragments before opening that same gap again.
    pub fn shift(&mut self, track: i64, from: i64, by: i64) {
        if let Some(t) = self.tracks.get_mut(&track) {
            let first = t.blocks.partition_point(|b| b.last().0 < from);
            if first == t.blocks.len() {
                return;
            }
            for b in &mut t.blocks[first..] {
                if b.first() >= from {
                    b.offset += by;
                    b.max_end += by;
                } else {
                    b.materialize();
                    for c in &mut b.rows {
                        if c.start >= from {
                            *c = c.offset(by);
                        }
                    }
                    b.update_max();
                }
            }
            t.refresh(first, t.blocks.len());
        }
    }

    pub fn visit(&self, track: i64, start: i64, end: i64, edges: bool, mut f: impl FnMut(Clip)) {
        if track == 0 {
            for t in self.tracks.values() {
                t.visit(start, end, edges, &mut f);
            }
        } else if let Some(t) = self.tracks.get(&track) {
            t.visit(start, end, edges, &mut f);
        }
    }
    pub fn query(&self, track: i64, start: i64, end: i64) -> Vec<Clip> {
        let mut rows = Vec::new();
        if start < end {
            self.visit(track, start, end, false, |c| rows.push(c));
            if track == 0 {
                rows.sort_unstable_by_key(|c| c.key());
            }
        }
        rows
    }
    pub fn snap(&self, track: i64, t: i64, tolerance: i64, exclude: i64) -> Option<i64> {
        let mut best = None;
        self.visit(
            track,
            t.saturating_sub(tolerance),
            t.saturating_add(tolerance),
            true,
            |c| {
                if c.id != exclude {
                    for edge in [c.start, c.end] {
                        let key = (t.abs_diff(edge), edge);
                        if key.0 <= tolerance as u64 && best.is_none_or(|b| key < b) {
                            best = Some(key);
                        }
                    }
                }
            },
        );
        best.map(|(_, edge)| edge)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_long_clip_does_not_turn_a_tail_query_into_a_linear_scan() {
        let mut index = Index::default();
        for id in 1..=32_768 {
            let start = id * 10;
            index.insert(Clip {
                id,
                track: 1,
                start,
                end: if id == 1 { 400_000 } else { start + 5 },
                source: 0,
            });
        }
        let track = &index.tracks[&1];
        assert!(track.blocks.len() > 500);
        let mut candidates = 0;
        track.overlaps(
            1,
            0,
            track.ends.len() / 2,
            track.blocks.len(),
            327_681,
            &mut |_| candidates += 1,
        );
        assert_eq!(candidates, 2);
        assert_eq!(
            index
                .query(1, 327_680, 327_681)
                .iter()
                .map(|r| r.id)
                .collect::<Vec<_>>(),
            [1, 32_768]
        );
    }
}
