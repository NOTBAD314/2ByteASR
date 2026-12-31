//! A map in many small tables. A copy refers to the same tables, and a change copies only the table
//! it is in: one version of a project beside the next costs what was changed, not what there is.
use std::{
    collections::HashMap,
    hash::{BuildHasherDefault, Hasher},
    sync::Arc,
};

const TABLES: usize = 256;

/// Names of a project of our own, looked up by the ten thousand: no need for a keyed hash.
#[derive(Default)]
pub(crate) struct Quick(u64);

impl Quick {
    fn add(&mut self, word: u64) {
        self.0 = (self.0.rotate_left(5) ^ word).wrapping_mul(0x517c_c1b7_2722_0a95);
    }
}

impl Hasher for Quick {
    fn write(&mut self, bytes: &[u8]) {
        let mut words = bytes.chunks_exact(8);
        for word in &mut words {
            self.add(u64::from_le_bytes(word.try_into().unwrap()));
        }
        let rest = words.remainder();
        if !rest.is_empty() {
            let mut word = [0; 8];
            word[..rest.len()].copy_from_slice(rest);
            self.add(u64::from_le_bytes(word) ^ (rest.len() as u64) << 56);
        }
    }
    fn write_u8(&mut self, byte: u8) {
        self.add(byte.into());
    }
    fn finish(&self) -> u64 {
        let mixed = (self.0 ^ self.0 >> 32).wrapping_mul(0x9e37_79b9_7f4a_7c15);
        mixed ^ mixed >> 29
    }
}

pub(crate) type QuickMap<K, V> = HashMap<K, V, BuildHasherDefault<Quick>>;
pub(crate) type QuickSet<K> = std::collections::HashSet<K, BuildHasherDefault<Quick>>;
type Table<V> = QuickMap<Arc<str>, V>;

#[derive(Clone, Debug)]
pub struct Shelves<V> {
    tables: Vec<Arc<Table<V>>>,
}

impl<V> Default for Shelves<V> {
    fn default() -> Self {
        let empty = Arc::new(Table::default());
        Self { tables: vec![empty; TABLES] }
    }
}

fn place(key: &str) -> usize {
    let mut hash = Quick::default();
    hash.write(key.as_bytes());
    // The tables themselves use the other bits.
    (hash.finish() >> 40) as usize % TABLES
}

impl<V> Shelves<V> {
    pub fn get(&self, key: &str) -> Option<&V> {
        self.tables[place(key)].get(key)
    }
    pub fn get_key_value(&self, key: &str) -> Option<(&Arc<str>, &V)> {
        self.tables[place(key)].get_key_value(key)
    }
    pub fn contains_key(&self, key: &str) -> bool {
        self.get(key).is_some()
    }
    pub fn iter(&self) -> impl Iterator<Item = (&Arc<str>, &V)> {
        self.tables.iter().flat_map(|table| table.iter())
    }
    pub fn keys(&self) -> impl Iterator<Item = &Arc<str>> {
        self.iter().map(|(key, _)| key)
    }
    pub fn values(&self) -> impl Iterator<Item = &V> {
        self.iter().map(|(_, value)| value)
    }
    pub fn len(&self) -> usize {
        self.tables.iter().map(|table| table.len()).sum()
    }
}

impl<V: Clone> Shelves<V> {
    pub fn get_mut(&mut self, key: &str) -> Option<&mut V> {
        let table = &mut self.tables[place(key)];
        table.contains_key(key).then(|| Arc::make_mut(table).get_mut(key).unwrap())
    }
    pub fn insert(&mut self, key: impl AsRef<str> + Into<Arc<str>>, value: V) -> Option<V> {
        let table = Arc::make_mut(&mut self.tables[place(key.as_ref())]);
        match table.get_mut(key.as_ref()) {
            Some(held) => Some(std::mem::replace(held, value)),
            None => table.insert(key.into(), value),
        }
    }
    pub fn remove(&mut self, key: &str) -> Option<V> {
        let table = &mut self.tables[place(key)];
        table.contains_key(key).then(|| Arc::make_mut(table).remove(key).unwrap())
    }
    pub fn iter_mut(&mut self) -> impl Iterator<Item = (&Arc<str>, &mut V)> {
        self.tables.iter_mut().flat_map(|table| Arc::make_mut(table).iter_mut())
    }
    pub fn retain(&mut self, mut keep: impl FnMut(&Arc<str>, &V) -> bool) {
        for table in &mut self.tables {
            if !table.iter().all(|(key, value)| keep(key, value)) {
                Arc::make_mut(table).retain(|key, value| keep(key, value));
            }
        }
    }
}

type Difference<'a, V> = (&'a Arc<str>, Option<&'a Arc<V>>, Option<&'a Arc<V>>);

impl<V> Shelves<Arc<V>> {
    /// Every key that has not the very same value in both: what it is here, and what it was in `before`.
    pub fn changed<'a>(&'a self, before: &'a Self) -> Vec<Difference<'a, V>> {
        self.changed_bounded(before, usize::MAX).expect("unbounded diff")
    }

    /// An exact diff or none. Shared tables need no traversal; never build a
    /// document-sized list merely to decide to invalidate a small cache.
    pub(crate) fn changed_bounded<'a>(&'a self, before: &'a Self, bound: usize)
        -> Option<Vec<Difference<'a, V>>> {
        let mut out = Vec::new();
        for (now, was) in self.tables.iter().zip(&before.tables).filter(|(a, b)| !Arc::ptr_eq(a, b)) {
            for (key, value) in now.iter() {
                let old = was.get(key);
                if !old.is_some_and(|old| Arc::ptr_eq(old, value)) {
                    if out.len() == bound { return None; }
                    out.push((key, Some(value), old));
                }
            }
            for (key, old) in was.iter().filter(|(key, _)| !now.contains_key(*key)) {
                if out.len() == bound { return None; }
                out.push((key, None, Some(old)));
            }
        }
        Some(out)
    }
}

impl<V: PartialEq> PartialEq for Shelves<V> {
    fn eq(&self, other: &Self) -> bool {
        self.tables.iter().zip(&other.tables).all(|(a, b)| Arc::ptr_eq(a, b) || a == b)
    }
}

impl<V> std::ops::Index<&str> for Shelves<V> {
    type Output = V;
    fn index(&self, key: &str) -> &V {
        self.get(key).expect("no entry found for key")
    }
}

impl<K: AsRef<str> + Into<Arc<str>>, V: Clone> FromIterator<(K, V)> for Shelves<V> {
    fn from_iter<I: IntoIterator<Item = (K, V)>>(rows: I) -> Self {
        let mut out = Self::default();
        out.extend(rows);
        out
    }
}

impl<K: AsRef<str> + Into<Arc<str>>, V: Clone> Extend<(K, V)> for Shelves<V> {
    fn extend<I: IntoIterator<Item = (K, V)>>(&mut self, rows: I) {
        for (key, value) in rows {
            self.insert(key, value);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_copy_shares_everything_but_what_changes() {
        let first: Shelves<Arc<i32>> = (0..5_000).map(|i| (format!("cue:{i}"), Arc::new(i))).collect();
        let mut next = first.clone();
        assert!(next.changed(&first).is_empty() && next == first);
        next.insert("cue:7", Arc::new(-7));
        next.remove("cue:8");
        next.insert("cue:new", Arc::new(1));
        assert!(next.remove("nothing").is_none() && next.get_mut("nothing").is_none());
        next.retain(|_, value| **value != 4_999);
        let mut changed: Vec<_> = next
            .changed(&first)
            .into_iter()
            .map(|(key, now, was)| (key.to_string(), now.map(|v| **v), was.map(|v| **v)))
            .collect();
        changed.sort();
        assert_eq!(changed, [
            ("cue:4999".into(), None, Some(4_999)),
            ("cue:7".into(), Some(-7), Some(7)),
            ("cue:8".into(), None, Some(8)),
            ("cue:new".into(), Some(1), None),
        ]);
        let shared = next.tables.iter().zip(&first.tables).filter(|(a, b)| Arc::ptr_eq(a, b)).count();
        assert!(shared >= TABLES - 4 && next.len() == 4_999 && first.len() == 5_000);
        let sizes = first.tables.iter().map(|t| t.len());
        assert!(sizes.clone().max() < Some(60) && sizes.min() > Some(4), "{:?}", first.tables.iter().map(|t| t.len()).max());
    }
}
