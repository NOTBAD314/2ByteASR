//! Texture slots for display-ready Qt glyph masks and filmstrip cells.
//! One texture per canvas; never retain a borrowed QImage or a Python object.
use etagere::{AllocId, AtlasAllocator, size2};
use std::{collections::HashMap, sync::Arc};

pub const SIDE: u32 = 2048;
pub const DIGIT: u8 = 0;
pub const ORIGINAL: u8 = 1;
pub const TRANSLATION: u8 = 2;
pub const VIDEO: u8 = 3;
pub const AUDIO: u8 = 4;
pub const THUMB: u8 = 5;
pub const MARKER: u8 = 6;

// kind, lane, row id or source id, source timestamp and LOD.
pub type Request = (u8, String, String, i64, i64);
#[derive(Clone, Debug, Eq, PartialEq, Hash)]
pub struct Key(pub u8, pub Arc<str>, pub Arc<str>, pub i64, pub i64);

impl From<Request> for Key {
    fn from((kind, lane, id, at, lod): Request) -> Self {
        Self(kind, lane.into(), id.into(), at, lod)
    }
}

impl Key {
    pub fn request(&self) -> Request {
        (
            self.0,
            self.1.to_string(),
            self.2.to_string(),
            self.3,
            self.4,
        )
    }
}

#[derive(Clone, Copy)]
pub struct Tile {
    pub x: u32,
    pub y: u32,
    pub w: u32,
    pub h: u32,
}

struct Entry {
    id: AllocId,
    tile: Tile,
    last_frame: u64,
    breaks: Vec<u16>,
}

pub struct Atlas {
    slots: AtlasAllocator,
    entries: HashMap<Key, Entry>,
    frame: u64,
}

impl Default for Atlas {
    fn default() -> Self {
        Self {
            slots: AtlasAllocator::new(size2(SIDE as i32, SIDE as i32)),
            entries: HashMap::new(),
            frame: 0,
        }
    }
}

impl Atlas {
    /// Last completely clear column in a shaped label. A zoom should neither
    /// split an inked glyph nor need a new crop from the Qt font engine.
    pub fn measure(&mut self, key: &Key, rgba: &[u8]) {
        if matches!(key.0, THUMB | DIGIT) {
            return;
        }
        let Some(entry) = self.entries.get_mut(key) else {
            return;
        };
        let w = entry.tile.w as usize;
        entry.breaks = (0..w)
            .filter(|&x| rgba[(4 * x + 3)..].iter().step_by(4 * w).all(|&a| a == 0))
            .map(|x| x as u16)
            .collect();
    }

    pub fn cutoff(&self, key: &Key, limit: f32) -> f32 {
        let Some(entry) = self.entries.get(key) else {
            return 0.;
        };
        let i = entry.breaks.partition_point(|&pos| pos as f32 <= limit);
        if i == 0 {
            0.
        } else {
            entry.breaks[i - 1] as f32
        }
    }

    pub fn advance(&mut self) {
        self.frame += 1;
    }

    pub fn lookup(&mut self, key: &Key) -> Option<Tile> {
        let slot = self.entries.get_mut(key)?;
        slot.last_frame = self.frame;
        Some(slot.tile)
    }

    pub fn remove(&mut self, key: &Key) {
        if let Some(old) = self.entries.remove(key) {
            self.slots.deallocate(old.id);
        }
    }

    pub fn remove_lane(&mut self, name: &str) {
        self.entries.retain(|key, entry| {
            if key.1.as_ref() == name {
                self.slots.deallocate(entry.id);
                false
            } else {
                true
            }
        });
    }

    pub fn invalidate(&mut self, kind: u8) {
        self.entries.retain(|key, entry| {
            if key.0 == kind {
                self.slots.deallocate(entry.id);
                false
            } else {
                true
            }
        });
    }

    pub fn allocate(
        &mut self,
        key: Key,
        w: u32,
        h: u32,
        bytes: usize,
    ) -> Result<Tile, &'static str> {
        if w == 0 || h == 0 || w > SIDE || h > SIDE || bytes != w as usize * h as usize * 4 {
            return Err("expected a tightly packed RGBA atlas tile");
        }
        let size = size2(w as i32, h as i32);
        self.remove(&key);
        let mut allocation = self.slots.allocate(size);
        if allocation.is_none() {
            let mut old = self
                .entries
                .iter()
                .filter(|(_, v)| v.last_frame < self.frame)
                .map(|(k, v)| (v.last_frame, k.clone()))
                .collect::<Vec<_>>();
            old.sort_unstable_by_key(|(age, _)| *age);
            let batch = old.len().div_ceil(8).max(1);
            for group in old.chunks(batch) {
                for (_, victim) in group {
                    self.remove(victim);
                }
                allocation = self.slots.allocate(size);
                if allocation.is_some() {
                    break;
                }
            }
        }
        let spot = allocation.ok_or("visible timeline exceeds the texture atlas")?;
        let tile = Tile {
            x: spot.rectangle.min.x as u32,
            y: spot.rectangle.min.y as u32,
            w,
            h,
        };
        self.entries.insert(
            key,
            Entry {
                id: spot.id,
                tile,
                last_frame: self.frame,
                breaks: Vec::new(),
            },
        );
        Ok(tile)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn key(n: i64) -> Key {
        Key(THUMB, "V".into(), "source".into(), n, 1000)
    }

    #[test]
    fn bounds_eviction_and_invalidations_do_not_alias_live_pixels() {
        let mut a = Atlas::default();
        assert!(a.allocate(key(0), 1, 2, 7).is_err());
        for i in 0..4 {
            a.allocate(key(i), 1024, 1024, 4194304).unwrap();
        }
        assert!(a.allocate(key(5), 1024, 1024, 4194304).is_err());
        a.advance();
        let keep = a.lookup(&key(2)).unwrap();
        let new = a.allocate(key(5), 1024, 1024, 4194304).unwrap();
        assert_ne!((keep.x, keep.y), (new.x, new.y));
        assert!(a.lookup(&key(2)).is_some());
        a.invalidate(THUMB);
        assert!(a.entries.is_empty());
    }
}
