//! One way of reading a query, as a row of elements: which captions can hold it, and where exactly it stands.

use crate::fold::{Stream, Unit, is_ascii_alnum, is_han, whole_end};
use crate::number::{Number, numbers};
use crate::pinyin::{CONFUSED, FAR, NEAR_MAX, Piece, Reading, SAME, Syl, pinyin, spell};
use crate::postings::{Channel, END, PLAIN, Union, key, number_key, tri_key};
use crate::query::Level;

#[derive(Clone, Debug)]
pub enum Elem {
    Unit(Unit),
    Number(String),
    /// A Chinese character by its sound, or typed pinyin (`unit` is 0 then).
    Sound { unit: Unit, syls: Vec<Syl>, loose: bool },
}

/// How far a sound may be off.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reach {
    Same,
    Near,
    /// All near, and exactly one that a recognizer trades.
    Asr,
}

#[derive(Clone, Debug)]
pub struct Pattern {
    pub elems: Vec<Elem>,
    /// The query itself has a blank or a mark before this element.
    pub gaps: Vec<bool>,
    /// The level of a match with nothing off.
    pub level: Level,
    pub reach: Reach,
    /// Index into the query's list of term connections; 0 for none.
    pub via: u16,
}

/// Where a pattern stands in a stream: units `from..to`, how far off, and how many elements are off by more than a near sound.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Place {
    pub from: usize,
    pub to: usize,
    pub level: Level,
    pub cost: u8,
}

fn classes(syls: &[Syl], confused: bool) -> Vec<u32> {
    let p = pinyin();
    let mut out: Vec<u32> = syls.iter().flat_map(|&s| {
        let wide: Vec<u16> = if confused { p.confused(s).to_vec() } else { vec![p.class(s)] };
        wide.into_iter().map(u32::from)
    }).collect();
    out.sort_unstable();
    out.dedup();
    out
}

fn sound_ranges(a: &[u32], b: &[u32]) -> Union {
    let mut ranges: Vec<(u64, u64)> = Vec::with_capacity(a.len() * b.len());
    for &a in a {
        for &b in b {
            let k = key(Channel::Sound, a, b);
            match ranges.last_mut() {
                Some(last) if last.1 + 1 == k => last.1 = k,
                _ => ranges.push((k, k)),
            }
        }
    }
    Union { ranges }
}

impl Pattern {
    pub fn literal(text: &str, level: Level, via: u16) -> Pattern {
        let s = Stream::of(text);
        let mut gaps = s.gap;
        if let Some(first) = gaps.first_mut() {
            *first = false;
        }
        Pattern { elems: s.units.into_iter().map(Elem::Unit).collect(), gaps, level, reach: Reach::Same, via }
    }

    /// The query with its numbers as values; None when it has none.
    pub fn numeric(text: &str) -> Option<Pattern> {
        let s = Stream::of(text);
        let raw: Vec<char> = text.chars().collect();
        let found = numbers(&s, &raw);
        if found.is_empty() {
            return None;
        }
        let (mut elems, mut gaps) = (Vec::new(), Vec::new());
        let mut i = 0;
        for n in found {
            for k in i..n.from {
                elems.push(Elem::Unit(s.units[k]));
                gaps.push(s.gap[k] && k > 0);
            }
            elems.push(Elem::Number(n.value));
            gaps.push(s.gap[n.from] && n.from > 0);
            i = n.to;
        }
        for k in i..s.len() {
            elems.push(Elem::Unit(s.units[k]));
            gaps.push(s.gap[k]);
        }
        Some(Pattern { elems, gaps, level: Level::Number, reach: Reach::Same, via: 0 })
    }

    /// Every Chinese character by its sound. None when the query is a single character or has none.
    pub fn sounding(text: &str, reach: Reach) -> Option<Pattern> {
        let s = Stream::of(text);
        let p = pinyin();
        let mut heard = 0;
        let elems: Vec<Elem> = (0..s.len()).map(|i| {
            let syls: Vec<Syl> = if is_han(s.units[i]) { p.readings(s.raw[i]).iter().map(|r| r.syl).collect() } else { Vec::new() };
            if syls.is_empty() {
                return Elem::Unit(s.units[i]);
            }
            heard += 1;
            Elem::Sound { unit: s.units[i], syls, loose: false }
        }).collect();
        let mut gaps = s.gap;
        gaps.first_mut().map(|g| *g = false);
        (heard > 0 && elems.len() > 1).then_some(Pattern { elems, gaps, level: Level::Homophone, reach, via: 0 })
    }

    /// Readings of the query's letters as pinyin: jineng, ji neng, jn, ji能.
    pub fn typed(text: &str) -> Vec<Pattern> {
        let s = Stream::of(text);
        let p = pinyin();
        let mut rows: Vec<(Vec<Elem>, Vec<bool>, Level, bool)> = vec![(Vec::new(), Vec::new(), Level::Pinyin, false)];
        let mut i = 0;
        while i < s.len() {
            let gap = s.gap[i] && i > 0;
            if !(0x61..=0x7A).contains(&s.units[i]) {
                let syls: Vec<Syl> = if is_han(s.units[i]) { p.readings(s.raw[i]).iter().map(|r| r.syl).collect() } else { Vec::new() };
                let elem = if syls.is_empty() { Elem::Unit(s.units[i]) } else { Elem::Sound { unit: s.units[i], syls, loose: false } };
                for row in &mut rows {
                    row.0.push(elem.clone());
                    row.1.push(gap);
                }
                i += 1;
                continue;
            }
            let from = i;
            while i < s.len() && (0x61..=0x7A).contains(&s.units[i]) && (i == from || !s.gap[i]) {
                i += 1;
            }
            let letters: String = s.units[from..i].iter().map(|&u| u as u8 as char).collect();
            let spelled = spell(&letters);
            let mut next = Vec::new();
            for row in &rows {
                for pieces in &spelled {
                    let mut row = row.clone();
                    for (k, piece) in pieces.iter().enumerate() {
                        let (syls, loose) = match piece {
                            Piece::Full(id) => (vec![*id], false),
                            // An unfinished syllable only at the very end of the query: that is where the typing goes on.
                            Piece::Begun(start) if i == s.len() => (p.starting_with(start), true),
                            Piece::Begun(_) => (Vec::new(), true),
                            Piece::Initial(start) => {
                                row.2 = Level::Initials;
                                (p.starting_with(start), true)
                            }
                        };
                        row.0.push(Elem::Sound { unit: 0, syls, loose });
                        row.1.push(gap && k == 0);
                        row.3 = true;
                    }
                    next.push(row);
                }
            }
            next.truncate(24);
            rows = next;
        }
        rows.into_iter().filter(|(elems, _, _, typed)| *typed && elems.iter().all(|e| !matches!(e, Elem::Sound { syls, .. } if syls.is_empty())))
            .map(|(elems, gaps, level, _)| Pattern { elems, gaps, level, reach: Reach::Near, via: 0 }).collect()
    }

    fn sound_values(&self, i: usize, confused: bool) -> Vec<u32> {
        match &self.elems[i] {
            Elem::Unit(u) => vec![u + PLAIN],
            Elem::Sound { syls, .. } => classes(syls, confused),
            Elem::Number(_) => Vec::new(),
        }
    }

    /// Unions that a caption holding elements `from..to` side by side must all be in. `odd` may be a traded sound.
    fn unions(&self, from: usize, to: usize, odd: Option<usize>, out: &mut Vec<Union>) {
        let mut i = from;
        while i < to {
            match &self.elems[i] {
                Elem::Number(value) => out.push(Union::key(number_key(value))),
                Elem::Unit(a) => {
                    let unit = |k: usize| match self.elems.get(k) { Some(Elem::Unit(u)) if k < to => Some(*u), _ => None };
                    match (unit(i + 1), unit(i + 2)) {
                        (Some(b), Some(c)) if is_ascii_alnum(*a) && is_ascii_alnum(b) && is_ascii_alnum(c) => out.push(Union::key(tri_key(*a, b, c))),
                        // The end of a run of letters is covered by its last three.
                        (Some(b), _) if is_ascii_alnum(*a) && is_ascii_alnum(b) && i > from + 1 && unit(i - 1).is_some_and(is_ascii_alnum) => {}
                        (Some(b), _) => out.push(Union::key(key(Channel::Pair, *a, b))),
                        _ if i + 1 < to && matches!(self.elems[i + 1], Elem::Sound { .. }) =>
                            out.push(sound_ranges(&[a + PLAIN], &self.sound_values(i + 1, odd == Some(i + 1)))),
                        _ if i == from || !matches!(self.elems[i - 1], Elem::Unit(_) | Elem::Sound { .. }) => out.push(Union::unit(Channel::Pair, *a)),
                        _ => {}
                    }
                }
                Elem::Sound { .. } => {
                    let own = self.sound_values(i, odd == Some(i));
                    if i + 1 < to && !matches!(self.elems[i + 1], Elem::Number(_)) {
                        out.push(sound_ranges(&own, &self.sound_values(i + 1, odd == Some(i + 1))));
                    } else if i == from || matches!(self.elems[i - 1], Elem::Number(_)) {
                        out.push(Union { ranges: own.iter().map(|&a| (key(Channel::Sound, a, 0), key(Channel::Sound, a, (1 << 21) - 1))).collect() });
                    }
                }
            }
            i += 1;
        }
    }

    /// Alternatives; a caption that holds the pattern is in every union of at least one of them.
    pub fn needs(&self) -> Vec<Vec<Union>> {
        let whole = |odd| {
            let mut out = Vec::new();
            self.unions(0, self.elems.len(), odd, &mut out);
            out
        };
        if self.reach != Reach::Asr {
            return vec![whole(None)];
        }
        (0..self.elems.len()).filter(|&i| matches!(self.elems[i], Elem::Sound { loose: false, .. })).map(|i| whole(Some(i))).collect()
    }

    /// The same for a caption that holds only the beginning and ends in the middle of the pattern.
    pub fn needs_at_end(&self) -> Vec<Vec<Union>> {
        if self.reach == Reach::Asr || self.elems.iter().any(|e| matches!(e, Elem::Number(_))) {
            return Vec::new();
        }
        (1..self.elems.len()).map(|cut| {
            let mut out = Vec::new();
            if cut > 1 {
                self.unions(0, cut, None, &mut out);
            }
            out.push(match &self.elems[cut - 1] {
                Elem::Unit(u) => Union::key(key(Channel::Pair, *u, END)),
                _ => sound_ranges(&self.sound_values(cut - 1, false), &[END]),
            });
            out
        }).collect()
    }

    /// Whether the pattern stands at unit `i`.
    #[inline]
    pub fn at(&self, s: &Stream, found: &[Number], i: usize) -> Option<Place> {
        let p = pinyin();
        let (mut at, mut cost, mut odd, mut off) = (i, 0u8, 0, 0u8);
        let (mut heard, mut rare, mut crossed) = (0, 0, false);
        for (k, elem) in self.elems.iter().enumerate() {
            if at >= s.len() || k > 0 && !s.joins(at, self.gaps[k]) {
                return None;
            }
            crossed |= k > 0 && s.mark[at] && !self.gaps[k];
            match elem {
                Elem::Unit(u) => {
                    if s.units[at] != *u {
                        return None;
                    }
                    at += 1;
                }
                Elem::Number(value) => {
                    let n = found.iter().find(|n| n.from == at && n.value == *value)?;
                    cost = cost.saturating_add(u8::from(n.weak));
                    at = n.to;
                }
                Elem::Sound { unit, syls, loose } => {
                    if s.units[at] != *unit {
                        if !is_han(s.units[at]) {
                            return None;
                        }
                        let readings = p.readings(s.raw[at]);
                        let to = |r: &Reading| syls.iter().map(|&q| p.cost(q, r.syl)).min().unwrap_or(FAR);
                        let here = readings.iter().map(to).min().unwrap_or(FAR);
                        let most = match self.reach {
                            _ if *loose => SAME,
                            Reach::Same => SAME,
                            Reach::Near => NEAR_MAX,
                            Reach::Asr => CONFUSED,
                        };
                        if here > most {
                            return None;
                        }
                        heard += 1;
                        rare += usize::from(!readings.iter().any(|r| r.common && to(r) <= most));
                        odd += usize::from(here > NEAR_MAX);
                        off = off.max(here);
                        cost = cost.saturating_add(here);
                    }
                    at += 1;
                }
            }
        }
        if !s.whole_at(at) || !s.whole_at(i) || odd > 1 {
            return None;
        }
        // Nobody hears a word across a comma, or one made of readings its characters rarely have: 好的，没问题 is not dímò.
        if heard > 0 && (crossed || rare * 2 > heard) {
            return None;
        }
        let level = if odd == 1 { Level::Asr } else if off > SAME { Level::NearSound } else { self.level };
        Some(Place { from: i, to: at, level, cost })
    }

    /// Every place, left to right, without overlap.
    pub fn places(&self, s: &Stream, raw: impl FnOnce() -> Vec<char>, mut found: impl FnMut(Place)) {
        let numbered = self.elems.iter().any(|e| matches!(e, Elem::Number(_)));
        let list = if numbered { numbers(s, &raw()) } else { Vec::new() };
        let shortest = if numbered { 1 } else { self.elems.len() };
        let mut i = 0;
        while i + shortest <= s.len() {
            match self.at(s, &list, i) {
                Some(place) => {
                    i = place.to.max(i + 1);
                    found(place);
                }
                None => i += 1,
            }
        }
    }

    pub fn has_numbers(&self) -> bool {
        self.elems.iter().any(|e| matches!(e, Elem::Number(_)))
    }
}

/// The query with a few characters wrong.
#[derive(Clone, Debug)]
pub struct Rough {
    pub units: Vec<Unit>,
    pub errors: u8,
}

impl Rough {
    /// None when the query is too short for an error to leave anything of it.
    pub fn of(text: &str, errors: Option<u8>) -> Option<Rough> {
        let units = Stream::of(text).units;
        let wide = units.iter().filter(|&&u| !is_ascii_alnum(u)).count();
        let size = if wide > 0 { units.len() + wide } else { units.len() };
        let most = match size { 0..=3 => 0, 4 if wide == 0 => 1, 5 if wide == 0 => 1, 4..=5 => 0, 6..=11 => 1, _ => 2 };
        let errors = errors.map_or(most, |e| e.min(2)).min((units.len() / 2) as u8);
        (errors > 0 && units.len() <= 64).then_some(Rough { units, errors })
    }

    /// Alternatives as in [`Pattern::needs`]: what is left of the query when each error takes out what it touches.
    pub fn needs(&self) -> Vec<Vec<Union>> {
        let q = &self.units;
        let mut out: Vec<Vec<Union>> = Vec::new();
        // One walk along the query: keep a character, lose it, or swap it with the next.
        fn walk(q: &[Unit], i: usize, left: u8, run: usize, now: &mut Vec<Union>, out: &mut Vec<Vec<Union>>) {
            let close = |now: &mut Vec<Union>, run: usize, end: usize| {
                let piece = &q[run..end];
                match piece {
                    [] => {}
                    [u] => now.push(Union::unit(Channel::Pair, *u)),
                    _ => now.extend(piece.windows(2).map(|w| Union::key(key(Channel::Pair, w[0], w[1])))),
                }
            };
            if i == q.len() {
                if left == 0 || out.is_empty() {
                    let mark = now.len();
                    close(now, run, i);
                    if !now.is_empty() {
                        out.push(now.clone());
                    }
                    now.truncate(mark);
                }
                return;
            }
            walk(q, i + 1, left, run, now, out);
            if left > 0 {
                let mark = now.len();
                close(now, run, i);
                walk(q, i + 1, left - 1, i + 1, now, out);
                if i + 1 < q.len() && q[i] != q[i + 1] {
                    now.push(Union::key(key(Channel::Pair, q[i + 1], q[i])));
                    walk(q, i + 2, left - 1, i + 2, now, out);
                }
                now.truncate(mark);
            }
        }
        walk(q, 0, self.errors, 0, &mut Vec::new(), &mut out);
        out
    }

    /// The closest places with one error or more, without overlap.
    pub fn places(&self, s: &Stream, found: &mut Vec<Place>) {
        let (q, m, n) = (&self.units, self.units.len(), s.len());
        // rows[j][i]: errors of q[..i] against text ending at j, and where that text begins.
        let mut rows: Vec<Vec<(u8, usize)>> = Vec::with_capacity(n + 1);
        rows.push((0..=m).map(|i| (i as u8, 0)).collect());
        let mut ends: Vec<Place> = Vec::new();
        for j in 1..=n {
            let mut row = Vec::with_capacity(m + 1);
            row.push((0, j));
            for i in 1..=m {
                let same = s.units[j - 1] == q[i - 1];
                let (up, side, corner) = (rows[j - 1][i], row[i - 1], rows[j - 1][i - 1]);
                let mut best = (corner.0 + u8::from(!same), corner.1);
                if up.0 + 1 < best.0 {
                    best = (up.0 + 1, up.1);
                }
                if side.0 + 1 < best.0 {
                    best = (side.0 + 1, side.1);
                }
                if i > 1 && j > 1 && !same && s.units[j - 1] == q[i - 2] && s.units[j - 2] == q[i - 1] {
                    let swap = rows[j - 2][i - 2];
                    if swap.0 + 1 < best.0 {
                        best = (swap.0 + 1, swap.1);
                    }
                }
                row.push(best);
            }
            let (cost, from) = row[m];
            if cost <= self.errors && from < j {
                ends.push(Place { from, to: j, level: Level::Fuzzy, cost });
            }
            rows.push(row);
        }
        ends.sort_by_key(|p| (p.cost, (p.to - p.from).abs_diff(m), p.from));
        for p in ends {
            let whole = s.whole_at(p.to) && s.whole_at(p.from) && (p.from + 1..p.to).all(|i| s.joins(i, true));
            // A word is not found inside another word because of the letters it may lose.
            let word = |i: usize| i > 0 && i < n && !s.gap[i] && is_ascii_alnum(s.units[i]) && is_ascii_alnum(s.units[i - 1]);
            if p.cost > 0 && whole && !word(p.from) && !word(p.to) && found.iter().all(|f| f.to <= p.from || f.from >= p.to) {
                found.push(p);
            } else if p.cost == 0 {
                // An exact place hides the rough ones around it.
                found.push(p);
            }
        }
        found.retain(|p| p.cost > 0);
        found.sort_by_key(|p| p.from);
    }
}

/// Characters `from..to` for a place, with trailing marks that belong to the last one.
pub fn chars_of(s: &Stream, text: &str, place: &Place) -> (u32, u32) {
    let (from, to) = s.chars(place.from, place.to);
    (from, if text.is_ascii() { to } else { whole_end(text, to) })
}
