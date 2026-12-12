//! What the kernel remembers between calls: registered brushes and strokes, and painted tiles.
//!
//! Every lock is held for a lookup only, never while painting, so a stroke being drawn does not wait
//! for an export that paints in another thread.

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError, RwLock};

use hokusai::TilePixels;

use crate::blend::blank;
use crate::clone::Picture;
use crate::plan::{Plan, SharedPlan, TileAt};
use crate::smudge::Run;
use crate::stroke::{Preset, Stroke};
use crate::{Error, MAX_KEY, MAX_PICTURE_BYTES};

/// Bytes of a tile, with what is kept around it.
const TILE_BYTES: usize = size_of::<TilePixels>() + 96;

/// Plans kept before they are dropped and worked out again when needed.
const PLAN_BYTES: usize = 192 << 20;

/// Smudging strokes kept half painted, so that writing one on does not begin anew every frame.
const RUNS: usize = 4;

/// Such a stroke and the names of the layer's tiles it was painted over.
pub(crate) type KeptRun = (Run, HashMap<TileAt, u128>);

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    // Nothing is left half done under these locks, so one a panic passed through is still good.
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// A painted tile; `None` for one that came out empty.
pub(crate) type Tile = Option<Arc<TilePixels>>;

/// The tile's own pixels: an empty one becomes a blank sheet, one that is shared a copy.
pub(crate) fn to_paint(tile: &mut Tile) -> &mut TilePixels {
    Arc::make_mut(tile.get_or_insert_with(|| Arc::from(blank())))
}

struct Kept {
    tile: Tile,
    /// For a stroke painted by itself: how many of its dabs are in.
    dabs: u32,
    used: u64,
}

#[derive(Default)]
struct Tiles {
    map: HashMap<u128, Kept>,
    bytes: usize,
    clock: u64,
}

pub(crate) struct Store {
    brushes: RwLock<HashMap<String, Arc<Preset>>>,
    strokes: RwLock<HashMap<String, Arc<Stroke>>>,
    pictures: RwLock<HashMap<String, Arc<Picture>>>,
    serial: AtomicU64,
    tiles: Mutex<Tiles>,
    /// The latest last.
    runs: Mutex<Vec<(u128, KeptRun)>>,
    budget: AtomicUsize,
    plans: AtomicUsize,
    hits: AtomicU64,
    misses: AtomicU64,
}

/// What [`crate::Painter::stats`] reports.
#[derive(Clone, Copy, Debug)]
pub struct Stats {
    pub brushes: usize,
    pub strokes: usize,
    pub tiles: usize,
    pub tile_bytes: usize,
    pub budget_bytes: usize,
    pub plan_bytes: usize,
    pub hits: u64,
    pub misses: u64,
    pub pictures: usize,
    pub picture_bytes: usize,
}

pub(crate) fn check_key(key: &str) -> Result<(), Error> {
    if key.is_empty() || key.len() > MAX_KEY {
        return Err(Error::Invalid(format!("key: expected 1 to {MAX_KEY} bytes, found {}", key.len())));
    }
    Ok(())
}

impl Store {
    pub fn new(budget: usize) -> Self {
        Self {
            brushes: RwLock::default(),
            strokes: RwLock::default(),
            pictures: RwLock::default(),
            serial: AtomicU64::new(1),
            tiles: Mutex::default(),
            runs: Mutex::default(),
            budget: AtomicUsize::new(budget),
            plans: AtomicUsize::new(0),
            hits: AtomicU64::new(0),
            misses: AtomicU64::new(0),
        }
    }

    pub fn brush(&self, key: &str) -> Option<Arc<Preset>> {
        self.brushes.read().unwrap_or_else(PoisonError::into_inner).get(key).cloned()
    }

    pub fn stroke(&self, key: &str) -> Option<Arc<Stroke>> {
        self.strokes.read().unwrap_or_else(PoisonError::into_inner).get(key).cloned()
    }

    /// Keeps `brush` under `key` unless the key is taken; returns the one kept.
    pub fn add_brush(&self, key: &str, brush: Preset) -> Arc<Preset> {
        let mut brushes = self.brushes.write().unwrap_or_else(PoisonError::into_inner);
        brushes.entry(key.to_owned()).or_insert_with(|| Arc::new(brush)).clone()
    }

    pub fn add_stroke(&self, key: &str, stroke: Stroke) -> Arc<Stroke> {
        let mut strokes = self.strokes.write().unwrap_or_else(PoisonError::into_inner);
        strokes.entry(key.to_owned()).or_insert_with(|| Arc::new(stroke)).clone()
    }

    pub fn picture(&self, key: &str) -> Option<Arc<Picture>> {
        self.pictures.read().unwrap_or_else(PoisonError::into_inner).get(key).cloned()
    }

    /// Keeps the picture under `key` unless the key is taken.
    pub fn add_picture(&self, key: &str, width: u32, height: u32, data: Vec<u8>) -> Result<(), Error> {
        let picture = Picture::new(width, height, data, self.serial.fetch_add(1, Ordering::Relaxed))?;
        let mut pictures = self.pictures.write().unwrap_or_else(PoisonError::into_inner);
        if !pictures.contains_key(key) {
            let held: usize = pictures.values().map(|picture| picture.bytes()).sum();
            if held + picture.bytes() > MAX_PICTURE_BYTES {
                return Err(Error::Invalid(format!("picture: {held} bytes are registered, at most {MAX_PICTURE_BYTES}; forget some first")));
            }
            pictures.insert(key.to_owned(), Arc::new(picture));
        }
        Ok(())
    }

    pub fn forget_pictures(&self, keys: Option<&[String]>) -> usize {
        let mut pictures = self.pictures.write().unwrap_or_else(PoisonError::into_inner);
        let before = pictures.len();
        match keys {
            Some(keys) => keys.iter().for_each(|key| drop(pictures.remove(key))),
            None => pictures.clear(),
        }
        before - pictures.len()
    }

    /// Takes a half painted stroke out; whoever goes on with it brings it back.
    pub fn run(&self, key: u128) -> Option<KeptRun> {
        let mut runs = lock(&self.runs);
        let at = runs.iter().position(|(kept, _)| *kept == key)?;
        Some(runs.remove(at).1)
    }

    pub fn keep_run(&self, key: u128, run: Run, names: HashMap<TileAt, u128>) {
        // Its tiles are outside the count of `keep`: no more than a quarter of the budget each.
        if run.tiles.len() * TILE_BYTES > self.budget.load(Ordering::Relaxed) / 4 {
            return;
        }
        let mut runs = lock(&self.runs);
        runs.retain(|(kept, _)| *kept != key);
        if runs.len() >= RUNS {
            runs.remove(0);
        }
        runs.push((key, (run, names)));
    }

    pub fn plan(&self, stroke: &Stroke) -> SharedPlan {
        let mut held = lock(&stroke.plan);
        if let Some(plan) = &*held {
            return plan.clone();
        }
        let plan = Arc::new(Plan::new(stroke));
        *held = Some(plan.clone());
        drop(held);
        if self.plans.fetch_add(plan.bytes, Ordering::Relaxed) + plan.bytes > PLAN_BYTES {
            self.drop_plans(stroke);
        }
        plan
    }

    /// Lets go of every plan but that of `except`; a frame being painted keeps the ones it holds.
    fn drop_plans(&self, except: &Stroke) {
        let strokes: Vec<_> = self.strokes.read().unwrap_or_else(PoisonError::into_inner).values().cloned().collect();
        for stroke in strokes.iter().filter(|stroke| !std::ptr::eq(&***stroke, except)) {
            // One that is being worked out right now stays.
            if let Some(plan) = stroke.plan.try_lock().ok().and_then(|mut held| held.take()) {
                self.plans.fetch_sub(plan.bytes.min(self.plans.load(Ordering::Relaxed)), Ordering::Relaxed);
            }
        }
    }

    /// The tile painted under `key`, with the dabs it has.
    pub fn tile(&self, key: u128) -> Option<(Tile, u32)> {
        let mut tiles = lock(&self.tiles);
        tiles.clock += 1;
        let clock = tiles.clock;
        tiles.map.get_mut(&key).map(|kept| {
            kept.used = clock;
            (kept.tile.clone(), kept.dabs)
        })
    }

    /// Counts whether a layer tile was there already.
    pub fn count(&self, hit: bool) {
        let counter = if hit { &self.hits } else { &self.misses };
        counter.fetch_add(1, Ordering::Relaxed);
    }

    pub fn keep(&self, key: u128, tile: Tile, dabs: u32) {
        let budget = self.budget.load(Ordering::Relaxed);
        let size = |tile: &Tile| if tile.is_some() { TILE_BYTES } else { 96 };
        let added = size(&tile);
        if added > budget {
            return;
        }
        let mut tiles = lock(&self.tiles);
        tiles.clock += 1;
        let used = tiles.clock;
        if let Some(old) = tiles.map.insert(key, Kept { tile, dabs, used }) {
            tiles.bytes -= size(&old.tile);
        }
        tiles.bytes += added;
        if tiles.bytes > budget {
            // Down to three quarters, the longest unused first, so this does not happen every time.
            let mut order: Vec<_> = tiles.map.iter().map(|(key, kept)| (kept.used, *key)).collect();
            order.sort_unstable();
            for (_, key) in order {
                if tiles.bytes <= budget / 4 * 3 {
                    break;
                }
                if let Some(old) = tiles.map.remove(&key) {
                    tiles.bytes -= size(&old.tile);
                }
            }
        }
    }

    pub fn set_budget(&self, bytes: usize) {
        self.budget.store(bytes, Ordering::Relaxed);
        self.clear_tiles();
    }

    pub fn clear_tiles(&self) {
        let mut tiles = lock(&self.tiles);
        tiles.map.clear();
        tiles.bytes = 0;
        drop(tiles);
        lock(&self.runs).clear();
    }

    /// Forgets strokes (all of them without `keys`). Brushes and painted tiles stay.
    pub fn forget(&self, keys: Option<&[String]>) -> usize {
        let mut strokes = self.strokes.write().unwrap_or_else(PoisonError::into_inner);
        let gone: Vec<_> = match keys {
            Some(keys) => keys.iter().filter_map(|key| strokes.remove(key)).collect(),
            None => strokes.drain().map(|(_, stroke)| stroke).collect(),
        };
        drop(strokes);
        for stroke in &gone {
            if let Some(plan) = lock(&stroke.plan).take() {
                self.plans.fetch_sub(plan.bytes.min(self.plans.load(Ordering::Relaxed)), Ordering::Relaxed);
            }
        }
        gone.len()
    }

    pub fn stats(&self) -> Stats {
        let (tiles, tile_bytes) = {
            let tiles = lock(&self.tiles);
            (tiles.map.len(), tiles.bytes)
        };
        let (pictures, picture_bytes) = {
            let pictures = self.pictures.read().unwrap_or_else(PoisonError::into_inner);
            (pictures.len(), pictures.values().map(|picture| picture.bytes()).sum())
        };
        Stats {
            pictures,
            picture_bytes,
            brushes: self.brushes.read().unwrap_or_else(PoisonError::into_inner).len(),
            strokes: self.strokes.read().unwrap_or_else(PoisonError::into_inner).len(),
            tiles,
            tile_bytes,
            budget_bytes: self.budget.load(Ordering::Relaxed),
            plan_bytes: self.plans.load(Ordering::Relaxed),
            hits: self.hits.load(Ordering::Relaxed),
            misses: self.misses.load(Ordering::Relaxed),
        }
    }
}
