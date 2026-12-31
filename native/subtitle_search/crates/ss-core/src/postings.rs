//! Which captions hold a pair of neighbouring units: a sorted, compressed base and a small ordered map of
//! what changed since.
//!
//! A key is `channel | a | b`. Every unit is the first half of exactly one pair (the last one pairs with
//! [`END`]), so "all pairs starting with a" is the list for a single character.

use crate::fold::{Stream, Unit, is_ascii_alnum, is_han};
use crate::number::numbers;
use crate::pinyin::pinyin;
use std::collections::BTreeMap;

pub type Key = u64;
pub const END: u32 = 0;
const FIELD: u32 = 21;
const MASK: u64 = (1 << FIELD) - 1;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum Channel {
    /// Two neighbouring folded units.
    Pair = 0,
    /// Three neighbouring ASCII letters or digits.
    Tri = 1,
    /// Two neighbouring sounds, at least one of them a Chinese syllable class.
    Sound = 2,
    /// A number's value.
    Number = 3,
    /// A punctuation mark or symbol.
    Mark = 4,
}

pub fn key(channel: Channel, a: u32, b: u32) -> Key {
    ((channel as u64) << (2 * FIELD)) | ((a as u64) << FIELD) | b as u64
}

pub fn number_key(value: &str) -> Key {
    let h = xxhash_rust::xxh3::xxh3_64(value.as_bytes());
    key(Channel::Number, (h & MASK) as u32, ((h >> FIELD) & MASK) as u32)
}

pub fn tri_key(a: Unit, b: Unit, c: Unit) -> Key {
    key(Channel::Tri, a << 14 | b << 7 | c, 0)
}

/// Units without a Chinese reading sit above the syllable classes in the sound channel.
pub const PLAIN: u32 = 1024;

/// The sound-channel values of a stream unit: one class per reading, or the unit itself.
pub fn sounds(s: &Stream, i: usize, out: &mut Vec<u32>) {
    out.clear();
    if is_han(s.units[i]) {
        let p = pinyin();
        for r in p.readings(s.raw[i]) {
            let c = p.class(r.syl) as u32;
            if !out.contains(&c) {
                out.push(c);
            }
        }
    }
    if out.is_empty() {
        out.push(s.units[i] + PLAIN);
    }
}

#[derive(Default)]
pub struct Scratch {
    stream: Stream,
    raw: Vec<char>,
    a: Vec<u32>,
    b: Vec<u32>,
}

/// Every key of a text, with repeats.
pub fn keys_of(text: &str, w: &mut Scratch, mut put: impl FnMut(Key)) {
    w.stream.fill(text);
    w.raw.clear();
    w.raw.extend(text.chars());
    let s = &w.stream;
    let n = s.len();
    let mut digits = false;
    if n > 0 {
        sounds(s, 0, &mut w.a);
    }
    for i in 0..n {
        let u = s.units[i];
        let next = if i + 1 < n { s.units[i + 1] } else { END };
        put(key(Channel::Pair, u, next));
        if i + 2 < n && is_ascii_alnum(u) && is_ascii_alnum(next) && is_ascii_alnum(s.units[i + 2]) {
            put(tri_key(u, next, s.units[i + 2]));
        }
        if i + 1 < n {
            sounds(s, i + 1, &mut w.b);
        } else {
            w.b.clear();
            w.b.push(END);
        }
        for &a in &w.a {
            for &b in &w.b {
                if a < PLAIN || b != END && b < PLAIN {
                    put(key(Channel::Sound, a, b));
                }
            }
        }
        std::mem::swap(&mut w.a, &mut w.b);
        digits |= u < 0x3A && u >= 0x30 || u >= 0x4E00;
    }
    if digits {
        for number in numbers(s, &w.raw) {
            put(number_key(&number.value));
        }
    }
    let t = crate::fold::tables();
    for &c in &w.raw {
        if !c.is_whitespace() && t.is_gap(c) {
            put(key(Channel::Mark, c as u32, 0));
        }
    }
}

const DENSE: u32 = 1 << 31;

/// Immutable lists over documents `0..docs`.
#[derive(Default, Clone)]
pub struct Base {
    pub docs: u32,
    pub(crate) keys: Vec<Key>,
    pub(crate) ends: Vec<u32>,
    /// How many documents; the top bit marks a bitmap instead of variable-length gaps.
    pub(crate) counts: Vec<u32>,
    pub(crate) data: Vec<u8>,
}

fn put_varint(out: &mut Vec<u8>, mut v: u32) {
    while v >= 0x80 {
        out.push(v as u8 | 0x80);
        v >>= 7;
    }
    out.push(v as u8);
}

#[inline]
fn take_varint(data: &[u8], at: &mut usize) -> u32 {
    let mut v = 0u32;
    let mut shift = 0;
    loop {
        let b = data[*at];
        *at += 1;
        v |= ((b & 0x7F) as u32) << shift;
        if b < 0x80 {
            return v;
        }
        shift += 7;
    }
}

struct Run {
    keys: Vec<Key>,
    ends: Vec<u32>,
    first: Vec<u32>,
    last: Vec<u32>,
    counts: Vec<u32>,
    data: Vec<u8>,
}

const RUN: usize = 1 << 16;

fn build_run<'a>(from: usize, to: usize, text: &(impl Fn(usize) -> Option<&'a str> + Sync)) -> Run {
    let mut pairs: Vec<u64> = Vec::with_capacity((to - from) * 32);
    let mut w = Scratch::default();
    for doc in from..to {
        if let Some(text) = text(doc) {
            let local = (doc - from) as u64;
            keys_of(text, &mut w, |k| pairs.push(k << 16 | local));
        }
    }
    pairs.sort_unstable();
    pairs.dedup();
    let mut run = Run { keys: Vec::new(), ends: Vec::new(), first: Vec::new(), last: Vec::new(), counts: Vec::new(), data: Vec::new() };
    let mut i = 0;
    while i < pairs.len() {
        let k = pairs[i] >> 16;
        let first = from as u32 + (pairs[i] & 0xFFFF) as u32;
        let (mut last, mut count) = (first, 0);
        while i < pairs.len() && pairs[i] >> 16 == k {
            let doc = from as u32 + (pairs[i] & 0xFFFF) as u32;
            if count > 0 {
                put_varint(&mut run.data, doc - last);
            }
            last = doc;
            count += 1;
            i += 1;
        }
        run.keys.push(k);
        run.first.push(first);
        run.last.push(last);
        run.counts.push(count);
        run.ends.push(run.data.len() as u32);
    }
    run
}

impl Base {
    /// `text(doc)` is None for a document that is gone.
    pub fn build<'a>(docs: usize, text: impl Fn(usize) -> Option<&'a str> + Sync) -> Base {
        let starts: Vec<usize> = (0..docs).step_by(RUN).collect();
        let make = |&from: &usize| build_run(from, (from + RUN).min(docs), &text);
        #[cfg(feature = "parallel")]
        let runs: Vec<Run> = {
            use rayon::prelude::*;
            starts.par_iter().map(make).collect()
        };
        #[cfg(not(feature = "parallel"))]
        let runs: Vec<Run> = starts.iter().map(make).collect();
        Base::join(docs as u32, runs)
    }

    fn join(docs: u32, runs: Vec<Run>) -> Base {
        let mut out = Base { docs, ..Default::default() };
        out.data.reserve(runs.iter().map(|r| r.data.len() + 2 * r.keys.len()).sum());
        let mut at = vec![0usize; runs.len()];
        let mut heap: std::collections::BinaryHeap<std::cmp::Reverse<(Key, usize)>> =
            runs.iter().enumerate().filter(|(_, r)| !r.keys.is_empty()).map(|(i, r)| std::cmp::Reverse((r.keys[0], i))).collect();
        let mut parts: Vec<usize> = Vec::new();
        while let Some(std::cmp::Reverse((k, i))) = heap.pop() {
            parts.clear();
            parts.push(i);
            while let Some(&std::cmp::Reverse((other, j))) = heap.peek() {
                if other != k {
                    break;
                }
                parts.push(j);
                heap.pop();
            }
            let count: u32 = parts.iter().map(|&r| runs[r].counts[at[r]]).sum();
            let dense = count > 64 && count as u64 * 8 > docs as u64;
            let base = out.data.len();
            if dense {
                out.data.resize(base + (docs as usize).div_ceil(8), 0);
            }
            let mut last = 0;
            for &r in &parts {
                let (run, slot) = (&runs[r], at[r]);
                let from = if slot == 0 { 0 } else { run.ends[slot - 1] as usize };
                let bytes = &run.data[from..run.ends[slot] as usize];
                let first = run.first[slot];
                if dense {
                    let mut doc = first;
                    let mut cursor = 0;
                    out.data[base + (doc >> 3) as usize] |= 1 << (doc & 7);
                    while cursor < bytes.len() {
                        doc += take_varint(bytes, &mut cursor);
                        out.data[base + (doc >> 3) as usize] |= 1 << (doc & 7);
                    }
                } else {
                    put_varint(&mut out.data, first - last);
                    out.data.extend_from_slice(bytes);
                }
                last = run.last[slot];
                at[r] += 1;
                if at[r] < run.keys.len() {
                    heap.push(std::cmp::Reverse((run.keys[at[r]], r)));
                }
            }
            out.keys.push(k);
            out.counts.push(if dense { count | DENSE } else { count });
            out.ends.push(out.data.len() as u32);
        }
        out.keys.shrink_to_fit();
        out.ends.shrink_to_fit();
        out.counts.shrink_to_fit();
        out.data.shrink_to_fit();
        out
    }

    pub fn bytes(&self) -> usize {
        self.keys.len() * 8 + self.ends.len() * 4 + self.counts.len() * 4 + self.data.len()
    }

    pub fn distinct(&self) -> usize {
        self.keys.len()
    }

    fn slots(&self, from: Key, to: Key) -> std::ops::Range<usize> {
        self.keys.partition_point(|&k| k < from)..self.keys.partition_point(|&k| k <= to)
    }

    fn each(&self, slot: usize, mut f: impl FnMut(u32)) {
        let from = if slot == 0 { 0 } else { self.ends[slot - 1] as usize };
        let bytes = &self.data[from..self.ends[slot] as usize];
        if self.counts[slot] & DENSE != 0 {
            for (i, chunk) in bytes.chunks(8).enumerate() {
                let mut word = [0u8; 8];
                word[..chunk.len()].copy_from_slice(chunk);
                let mut word = u64::from_le_bytes(word);
                while word != 0 {
                    f((i * 64) as u32 + word.trailing_zeros());
                    word &= word - 1;
                }
            }
        } else {
            let (mut at, mut doc) = (0, 0);
            while at < bytes.len() {
                doc += take_varint(bytes, &mut at);
                f(doc);
            }
        }
    }
}

/// What changed since the base was made. Document numbers only grow, so every list stays sorted.
#[derive(Default, Clone)]
pub struct Recent {
    lists: BTreeMap<Key, Vec<u32>>,
    pub postings: usize,
}

impl Recent {
    pub fn add(&mut self, doc: u32, text: &str, w: &mut Scratch) {
        let mut keys = Vec::with_capacity(48);
        keys_of(text, w, |k| keys.push(k));
        keys.sort_unstable();
        keys.dedup();
        self.postings += keys.len();
        for k in keys {
            self.lists.entry(k).or_default().push(doc);
        }
    }

    pub fn bytes(&self) -> usize {
        self.lists.len() * 48 + self.postings * 6
    }
}

/// A set of documents to look for: keys, or whole key ranges, joined.
#[derive(Clone, Debug, Default)]
pub struct Union {
    pub ranges: Vec<(Key, Key)>,
}

impl Union {
    pub fn key(k: Key) -> Union {
        Union { ranges: vec![(k, k)] }
    }

    /// Every document holding unit `u`.
    pub fn unit(channel: Channel, u: u32) -> Union {
        Union { ranges: vec![(key(channel, u, 0), key(channel, u, MASK as u32))] }
    }

    pub fn count(&self, base: &Base, recent: &Recent) -> u64 {
        self.ranges.iter().map(|&(a, b)| {
            base.slots(a, b).map(|s| (base.counts[s] & !DENSE) as u64).sum::<u64>()
                + recent.lists.range(a..=b).map(|(_, l)| l.len() as u64).sum::<u64>()
        }).sum()
    }

    fn each(&self, base: &Base, recent: &Recent, mut f: impl FnMut(u32)) -> usize {
        let mut lists = 0;
        for &(a, b) in &self.ranges {
            for slot in base.slots(a, b) {
                lists += 1;
                base.each(slot, &mut f);
            }
        }
        for &(a, b) in &self.ranges {
            for (_, list) in recent.lists.range(a..=b) {
                lists += 1;
                list.iter().for_each(|&d| f(d));
            }
        }
        lists
    }

    /// Sorted, without repeats.
    pub fn collect(&self, base: &Base, recent: &Recent, docs: usize) -> Vec<u32> {
        let count = self.count(base, recent) as usize;
        if count == 0 {
            return Vec::new();
        }
        if self.ranges.len() == 1 && self.ranges[0].0 == self.ranges[0].1 || count < docs / 64 {
            let mut out = Vec::with_capacity(count);
            if self.each(base, recent, |d| out.push(d)) > 1 {
                out.sort_unstable();
                out.dedup();
            }
            return out;
        }
        self.bits(base, recent, docs).to_vec()
    }

    pub fn bits(&self, base: &Base, recent: &Recent, docs: usize) -> Bits {
        let mut bits = Bits::new(docs);
        self.each(base, recent, |d| bits.set(d));
        bits
    }
}

pub struct Bits(Vec<u64>);

impl Bits {
    pub fn new(n: usize) -> Bits {
        Bits(vec![0; n.div_ceil(64)])
    }

    #[inline]
    pub fn set(&mut self, i: u32) {
        self.0[(i >> 6) as usize] |= 1 << (i & 63);
    }

    #[inline]
    pub fn has(&self, i: u32) -> bool {
        self.0[(i >> 6) as usize] >> (i & 63) & 1 != 0
    }

    pub fn to_vec(&self) -> Vec<u32> {
        let mut out = Vec::with_capacity(self.0.iter().map(|w| w.count_ones() as usize).sum());
        for (i, &word) in self.0.iter().enumerate() {
            let mut word = word;
            while word != 0 {
                out.push((i * 64) as u32 + word.trailing_zeros());
                word &= word - 1;
            }
        }
        out
    }
}

/// Documents that are in every union, cheapest first. A list that costs more to read than the check of the
/// documents left is not read: every candidate is checked against its text afterwards anyway.
pub fn all_of(unions: &[Union], base: &Base, recent: &Recent, docs: usize) -> Vec<u32> {
    let mut order: Vec<(u64, usize)> = unions.iter().enumerate().map(|(i, u)| (u.count(base, recent), i)).collect();
    order.sort_unstable();
    let Some(&(least, first)) = order.first() else { return Vec::new() };
    if least == 0 {
        return Vec::new();
    }
    let mut left = unions[first].collect(base, recent, docs);
    for &(count, i) in &order[1..] {
        if left.is_empty() || count > left.len() as u64 * 60 {
            break;
        }
        let bits = unions[i].bits(base, recent, docs);
        left.retain(|&d| bits.has(d));
    }
    left
}
