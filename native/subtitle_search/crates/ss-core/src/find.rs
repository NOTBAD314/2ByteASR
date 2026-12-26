//! Text and regular-expression search: candidates from the index, every one checked against its text.

use crate::fold::{Stream, tables};
use crate::index::{Index, Layer};
use crate::pattern::{Pattern, Place, Reach, Rough, chars_of};
use crate::postings::{Bits, Channel, Union, all_of, key};
use crate::query::{Level, Scope, TextAsk, Via};
use crate::terms::{Glossary, NameKind, is_everyday};
use memchr::memmem;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

/// One place in one caption, or a place that goes on into the next captions.
#[derive(Clone, Debug)]
pub(crate) struct Hit {
    pub doc: u32,
    /// Characters.
    pub from: u32,
    pub to: u32,
    pub level: Level,
    pub cost: u8,
    pub via: u16,
    pub part: u16,
    /// The rest of a match that runs over the end of `doc`.
    pub rest: Option<Box<Vec<(u32, u32, u32)>>>,
}

pub(crate) struct Ctx<'a> {
    pub index: &'a Index,
    pub glossary: &'a Glossary,
    pub filter: Filter,
    pub cancel: Option<&'a AtomicBool>,
    pub vias: Mutex<Vec<Via>>,
    pub notes: Mutex<Vec<String>>,
    /// Looks at every caption instead of asking the index which ones could match.
    pub scan: bool,
}

#[derive(Debug)]
pub(crate) enum Stop {
    Cancelled,
    Invalid(String),
}

pub(crate) type Outcome<T> = Result<T, Stop>;

/// Which captions a query may look at.
pub(crate) struct Filter {
    attrs: Vec<bool>,
    keys: Option<Bits>,
    from: Option<i64>,
    to: Option<i64>,
    pub open: bool,
}

impl Filter {
    pub fn new(index: &Index, scope: &Scope) -> Filter {
        let names = |list: &Option<Vec<String>>, value: &str| list.as_ref().is_none_or(|l| l.iter().any(|v| v == value));
        let projects: Vec<bool> = index.projects.iter().map(|p| p.as_ref().is_some_and(|p| names(&scope.projects, &p.project_id))).collect();
        let attrs: Vec<bool> = index.attrs.iter().map(|a| projects[a.project as usize] && names(&scope.languages, &a.language)
            && names(&scope.speakers, &a.speaker) && names(&scope.tracks, &a.track) && names(&scope.sources, &a.source)
            && scope.layers.as_ref().is_none_or(|l: &Vec<Layer>| l.contains(&a.layer))).collect();
        let keys = scope.keys.as_ref().map(|keys| {
            let mut bits = Bits::new(index.docs());
            for (project, _) in projects.iter().enumerate().filter(|(_, on)| **on) {
                keys.iter().filter_map(|k| index.find_key(project as u32, k)).for_each(|d| bits.set(d));
            }
            bits
        });
        let open = keys.is_none() && scope.from_ms.is_none() && scope.to_ms.is_none() && attrs.iter().all(|&a| a);
        Filter { attrs, keys, from: scope.from_ms, to: scope.to_ms, open }
    }

    #[inline]
    pub fn allows(&self, index: &Index, doc: u32) -> bool {
        index.alive(doc) && (self.open || {
            let m = &index.meta[doc as usize];
            self.attrs[m.attr as usize] && self.from.is_none_or(|f| m.end > f) && self.to.is_none_or(|t| m.start < t)
                && self.keys.as_ref().is_none_or(|k| k.has(doc))
        })
    }

    pub fn allows_project(&self, index: &Index, project: u32) -> bool {
        index.attrs.iter().zip(&self.attrs).any(|(a, on)| *on && a.project == project) || self.open
    }

    pub fn allows_time(&self, start: i64, end: i64) -> bool {
        self.from.is_none_or(|f| end > f) && self.to.is_none_or(|t| start < t)
    }
}

/// How long a pause may be inside a phrase that runs over two captions.
pub(crate) const JOIN_GAP_MS: i64 = 2000;
const JOIN_MOST: usize = 4;

fn is_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// The Studio's 全词匹配, in the terms of Python's `\b` and `(?<!\w)…(?!\w)`.
fn stands_alone(text: &str, a: usize, b: usize) -> bool {
    let needle = &text[a..b];
    let (before, after) = (text[..a].chars().next_back().is_some_and(is_word), text[b..].chars().next().is_some_and(is_word));
    if needle.contains(|c: char| c.is_ascii_alphanumeric() || c == '_') {
        needle.chars().next().is_some_and(is_word) != before && needle.chars().next_back().is_some_and(is_word) != after
    } else {
        !before && !after
    }
}

/// A single typed comma finds commas of every script, never the ones inside 1,000; a full stop is not a decimal point.
fn lone_mark(needle: &str) -> Option<&'static [char]> {
    Some(match needle {
        "," => &[',', '，', '、', '､'],
        "，" => &['，'],
        "、" => &['、'],
        "､" => &['､'],
        "." => &['.'],
        "．" => &['．'],
        "。" => &['。'],
        "｡" => &['｡'],
        _ => return None,
    })
}

struct Exact<'q> {
    needle: &'q str,
    finder: memmem::Finder<'q>,
    mark: Option<&'static [char]>,
    whole_word: bool,
}

impl Exact<'_> {
    fn places(&self, text: &str, mut found: impl FnMut(u32, u32)) {
        if let Some(marks) = self.mark {
            let mut before = None;
            let mut chars = text.chars().enumerate().peekable();
            while let Some((i, c)) = chars.next() {
                let digit_next = chars.peek().is_some_and(|(_, n)| n.is_numeric());
                let digit_before = before.is_some_and(char::is_numeric);
                let inside = if matches!(c, '.' | '．') { digit_next } else { matches!(c, ',' | '，') && digit_before && digit_next };
                if marks.contains(&c) && !inside {
                    found(i as u32, i as u32 + 1);
                }
                before = Some(c);
            }
            return;
        }
        let (mut counted, mut chars) = (0, 0u32);
        let size = self.needle.chars().count() as u32;
        for at in self.finder.find_iter(text.as_bytes()) {
            if self.whole_word && !stands_alone(text, at, at + self.needle.len()) {
                continue;
            }
            chars += text[counted..at].chars().count() as u32;
            counted = at;
            found(chars, chars + size);
        }
    }
}

#[derive(Default)]
struct Work {
    stream: Stream,
    places: Vec<Place>,
}

fn same_case(needle: &Stream, s: &Stream, place: &Place) -> bool {
    (place.from..place.to).zip(0..).all(|(i, k)| needle.raw.get(k).is_none_or(|q| q.is_uppercase() == s.raw[i].is_uppercase()))
}

impl<'a> Ctx<'a> {
    pub fn check(&self) -> Outcome<()> {
        if self.cancel.is_some_and(|c| c.load(Ordering::Relaxed)) { Err(Stop::Cancelled) } else { Ok(()) }
    }

    /// Runs `look` over the documents, in parallel where that pays, keeping their order.
    fn each<T: Send>(&self, docs: &[u32], look: impl Fn(u32, &mut Work, &mut Vec<T>) + Sync) -> Outcome<Vec<T>> {
        const PART: usize = 2048;
        let (index, filter, cancel) = (self.index, &self.filter, self.cancel);
        let part = |docs: &[u32]| {
            let (mut out, mut work) = (Vec::new(), Work::default());
            if cancel.is_none_or(|c| !c.load(Ordering::Relaxed)) {
                docs.iter().filter(|&&d| filter.allows(index, d)).for_each(|&d| look(d, &mut work, &mut out));
            }
            out
        };
        #[cfg(feature = "parallel")]
        if docs.len() > PART {
            use rayon::prelude::*;
            let parts: Vec<Vec<T>> = docs.par_chunks(PART).map(part).collect();
            self.check()?;
            return Ok(parts.into_iter().flatten().collect());
        }
        let mut out = Vec::new();
        for docs in docs.chunks(PART) {
            self.check()?;
            out.extend(part(docs));
        }
        Ok(out)
    }

    pub fn everything(&self) -> Vec<u32> {
        self.index.order.iter().copied().filter(|&d| self.filter.allows(self.index, d)).collect()
    }

    fn candidates(&self, needs: &[Vec<Union>]) -> Vec<u32> {
        let (index, docs) = (self.index, self.index.docs());
        if self.scan && !needs.is_empty() {
            return (0..docs as u32).collect();
        }
        match needs {
            [] => Vec::new(),
            [one] => all_of(one, &index.base, &index.recent, docs),
            many => {
                let mut bits = Bits::new(docs);
                let mut any = false;
                for need in many {
                    for d in all_of(need, &index.base, &index.recent, docs) {
                        bits.set(d);
                        any = true;
                    }
                }
                if any { bits.to_vec() } else { Vec::new() }
            }
        }
    }

    pub fn note(&self, text: &str) {
        self.notes.lock().unwrap().push(text.into());
    }

    fn via(&self, term: String, name: String) -> u16 {
        let mut list = self.vias.lock().unwrap();
        list.push(Via { term, name });
        list.len() as u16
    }

    pub fn text(&self, ask: &TextAsk) -> Outcome<Vec<Hit>> {
        let levels = ask.how.levels();
        let has = |l: Level| levels.contains(&l);
        // Refused, because an empty answer would say that nothing is there.
        if let Some(other) = levels.iter().find(|l| matches!(l, Level::Pattern | Level::Similar | Level::Meaning | Level::Event)) {
            return Err(Stop::Invalid(format!("match: a text cannot be looked up as {}", serde_json::json!(other))));
        }
        if levels.is_empty() {
            return Err(Stop::Invalid("match: no level given".into()));
        }
        if ask.text.is_empty() {
            return Ok(Vec::new());
        }
        let own = Stream::of(&ask.text);
        let mut hits = Vec::new();
        if has(Level::Exact) || own.is_empty() {
            hits.extend(self.exact(ask, &own)?);
        }
        if own.is_empty() {
            return Ok(self.settle(hits));
        }
        let folded = has(Level::Fold) || has(Level::Case);
        if folded {
            let pattern = Pattern::literal(&ask.text, Level::Fold, 0);
            hits.extend(self.folded(&pattern, ask, &own, has(Level::Case), has(Level::Fold))?);
        }
        if has(Level::Number) && !ask.case_sensitive {
            if let Some(pattern) = Pattern::numeric(&ask.text) {
                hits.extend(self.pattern(&pattern, false)?);
            }
        }
        if has(Level::Alias) || has(Level::KnownError) {
            for r in self.glossary.rewrites(&ask.text) {
                let level = match r.kind { NameKind::Alias => Level::Alias, NameKind::KnownError => Level::KnownError };
                if has(level) {
                    let via = self.via(r.term, r.name);
                    hits.extend(self.pattern(&Pattern::literal(&r.text, level, via), ask.across_captions)?);
                }
            }
        }
        let smart = ask.how.is_smart();
        if has(Level::Pinyin) || has(Level::Initials) {
            let words_found = !hits.is_empty();
            for pattern in Pattern::typed(&ask.text) {
                let wanted = has(pattern.level) && !(smart && words_found && (pattern.level == Level::Initials || pattern.elems.len() == 1));
                if wanted {
                    let found = self.pattern(&pattern, ask.across_captions)?;
                    hits.extend(found.into_iter().filter(|h| has(h.level)));
                }
            }
        }
        if has(Level::Homophone) || has(Level::NearSound) {
            let reach = if has(Level::NearSound) { Reach::Near } else { Reach::Same };
            if let Some(pattern) = Pattern::sounding(&ask.text, reach) {
                hits.extend(self.pattern(&pattern, ask.across_captions)?.into_iter().filter(|h| has(h.level)));
            }
        }
        if has(Level::Asr) {
            // One traded syllable of two is half the word: worth showing only when nothing closer was found.
            if smart && own.len() < 3 && !hits.is_empty() {
                self.note("asr_skipped: a short word with closer results");
            } else if let Some(pattern) = Pattern::sounding(&ask.text, Reach::Asr) {
                hits.extend(self.pattern(&pattern, false)?.into_iter().filter(|h| h.level == Level::Asr));
            }
        }
        if has(Level::Fuzzy) {
            if smart && !hits.is_empty() {
                self.note("fuzzy_skipped: closer results exist");
            } else if let Some(rough) = Rough::of(&ask.text, ask.max_errors) {
                hits.extend(self.rough(&rough)?);
            }
        }
        if smart {
            self.without_everyday(&mut hits, &ask.text);
        }
        Ok(self.settle(hits))
    }

    /// 猫又 may be heard as 没有, but a 没有 that stands in many captions is just 没有. Such words are left out of the loose
    /// levels, and the answer names them.
    fn without_everyday(&self, hits: &mut Vec<Hit>, asked: &str) {
        const PARTICLES: &str = "的了么吗呢吧啊呀哦嘛着";
        let loose = |h: &Hit| h.level >= Level::NearSound && h.rest.is_none();
        let word = |h: &Hit| {
            let text = self.index.text(h.doc);
            let (a, b) = crate::fold::byte_range(text, h.from, h.to);
            Stream::of(&text[a..b]).units.into_iter().filter_map(char::from_u32).collect::<String>()
        };
        let mut counts: std::collections::HashMap<String, usize> = Default::default();
        hits.iter().filter(|h| loose(h)).for_each(|h| *counts.entry(word(h)).or_default() += 1);
        counts.retain(|w, n| *n > 3 && (is_everyday(w) || w.chars().any(|c| PARTICLES.contains(c) && !asked.contains(c))));
        if counts.is_empty() {
            return;
        }
        hits.retain(|h| !loose(h) || !counts.contains_key(&word(h)));
        let mut list: Vec<(String, usize)> = counts.into_iter().collect();
        list.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
        let named: Vec<String> = list.iter().take(5).map(|(w, n)| format!("{w}×{n}")).collect();
        self.note(&format!("everyday_words_left_out: {}{}", named.join("、"), if list.len() > 5 { "…" } else { "" }));
    }

    fn exact(&self, ask: &TextAsk, own: &Stream) -> Outcome<Vec<Hit>> {
        let mark = lone_mark(&ask.text);
        let exact = Exact { needle: &ask.text, finder: memmem::Finder::new(ask.text.as_bytes()), mark, whole_word: ask.whole_word && mark.is_none() };
        let docs = if !own.is_empty() {
            self.candidates(&Pattern::literal(&ask.text, Level::Exact, 0).needs())
        } else {
            let one = |c: char| Union::key(key(Channel::Mark, c as u32, 0));
            let t = tables();
            let mut marks: Vec<Union> = match mark {
                Some(list) => vec![Union { ranges: list.iter().flat_map(|&c| one(c).ranges).collect() }],
                None => ask.text.chars().filter(|&c| !c.is_whitespace() && t.is_gap(c)).map(one).collect(),
            };
            if marks.is_empty() { self.everything() } else { self.candidates(&[std::mem::take(&mut marks)]) }
        };
        self.each(&docs, |doc, _, out| {
            exact.places(self.index.text(doc), |from, to| out.push(Hit { doc, from, to, level: Level::Exact, cost: 0, via: 0, part: 0, rest: None }))
        })
    }

    fn folded(&self, pattern: &Pattern, ask: &TextAsk, own: &Stream, case: bool, fold: bool) -> Outcome<Vec<Hit>> {
        let lower = ask.text.to_lowercase();
        let docs = self.candidates(&pattern.needs());
        let mut hits = self.each(&docs, |doc, w, out| {
            let text = self.index.text(doc);
            w.stream.fill(text);
            pattern.places(&w.stream, Vec::new, |place| {
                if ask.case_sensitive && !same_case(own, &w.stream, &place) {
                    return;
                }
                let (from, to) = chars_of(&w.stream, text, &place);
                let (a, b) = crate::fold::byte_range(text, from, to);
                if ask.whole_word && !stands_alone(text, a, b) {
                    return;
                }
                let level = if text[a..b].to_lowercase() == lower { Level::Case } else { Level::Fold };
                if if level == Level::Case { case } else { fold } {
                    out.push(Hit { doc, from, to, level, cost: 0, via: 0, part: 0, rest: None });
                }
            })
        })?;
        if fold && ask.across_captions && !ask.whole_word && !ask.case_sensitive {
            hits.extend(self.across(pattern)?);
        }
        Ok(hits)
    }

    fn pattern(&self, pattern: &Pattern, across: bool) -> Outcome<Vec<Hit>> {
        let docs = self.candidates(&pattern.needs());
        let numbered = pattern.has_numbers();
        let mut hits = self.each(&docs, |doc, w, out| {
            let text = self.index.text(doc);
            w.stream.fill(text);
            pattern.places(&w.stream, || if numbered { text.chars().collect() } else { Vec::new() }, |place| {
                let (from, to) = chars_of(&w.stream, text, &place);
                out.push(Hit { doc, from, to, level: place.level, cost: place.cost, via: pattern.via, part: 0, rest: None });
            })
        })?;
        if across {
            hits.extend(self.across(pattern)?);
        }
        Ok(hits)
    }

    /// The caption the same speaker says next in the same text layer, if it follows closely.
    pub fn next_caption(&self, doc: u32) -> Option<u32> {
        let index = self.index;
        let (m, a) = (&index.meta[doc as usize], index.attr(doc));
        let from = index.place[doc as usize] as usize + 1;
        for &next in &index.order[from..] {
            let (n, b) = (&index.meta[next as usize], index.attr(next));
            if a.project != b.project || n.start > m.end + JOIN_GAP_MS {
                return None;
            }
            if n.attr == m.attr || a.layer == b.layer && a.storage == b.storage && a.language == b.language && a.speaker == b.speaker && a.track == b.track {
                return Some(next);
            }
        }
        None
    }

    fn across(&self, pattern: &Pattern) -> Outcome<Vec<Hit>> {
        let needs = pattern.needs_at_end();
        if needs.is_empty() {
            return Ok(Vec::new());
        }
        let docs = self.candidates(&needs);
        self.each(&docs, |doc, w, out| {
            let s = &mut w.stream;
            s.fill(self.index.text(doc));
            let own = s.len();
            // (document, its first unit, its first character counted along the joined text)
            let mut parts = vec![(doc, 0usize, 0u32)];
            let mut base = self.index.text(doc).chars().count() as u32;
            let mut last = doc;
            while s.len() < own + pattern.elems.len() - 1 && parts.len() < JOIN_MOST {
                let Some(next) = self.next_caption(last).filter(|&d| self.filter.allows(self.index, d)) else { break };
                let text = self.index.text(next);
                let first = s.len();
                s.append(text, base);
                if first < s.len() {
                    s.gap[first] = true;
                }
                parts.push((next, first, base));
                base += text.chars().count() as u32;
                last = next;
            }
            if parts.len() == 1 {
                return;
            }
            for i in own.saturating_sub(pattern.elems.len() - 1)..own {
                let Some(place) = pattern.at(s, &[], i) else { continue };
                if place.to <= own {
                    continue;
                }
                let piece = |k: usize| {
                    let (d, first, base) = parts[k];
                    let end = parts.get(k + 1).map_or(s.len(), |p| p.1);
                    let (from, to) = (place.from.max(first), place.to.min(end));
                    (from < to).then(|| (d, s.at[from] - base, s.at[to - 1] + 1 - base))
                };
                let (_, from, to) = piece(0).unwrap();
                let rest: Vec<_> = (1..parts.len()).filter_map(piece).collect();
                out.push(Hit { doc, from, to, level: place.level, cost: place.cost, via: pattern.via, part: 0, rest: Some(Box::new(rest)) });
                break;
            }
        })
    }

    fn rough(&self, rough: &Rough) -> Outcome<Vec<Hit>> {
        let docs = self.candidates(&rough.needs());
        self.each(&docs, |doc, w, out| {
            let text = self.index.text(doc);
            w.stream.fill(text);
            w.places.clear();
            rough.places(&w.stream, &mut w.places);
            for place in &w.places {
                let (from, to) = chars_of(&w.stream, text, place);
                out.push(Hit { doc, from, to, level: Level::Fuzzy, cost: place.cost * 4, via: 0, part: 0, rest: None });
            }
        })
    }

    /// Any of several names at once, for a glossary category.
    pub fn names(&self, names: &[(String, String)]) -> Outcome<Vec<Hit>> {
        let mut hits = Vec::new();
        let everyday: Vec<&str> = names.iter().map(|n| n.1.as_str()).filter(|n| is_everyday(n)).collect();
        if !everyday.is_empty() {
            let few: Vec<&str> = everyday.iter().take(5).copied().collect();
            self.note(&format!("everyday_words_left_out: {} names of this kind are also common words ({}…)", everyday.len(), few.join("、")));
        }
        for (term, name) in names.iter().filter(|n| !is_everyday(&n.1)) {
            let pattern = Pattern::literal(name, if term == name { Level::Fold } else { Level::Alias }, 0);
            if pattern.elems.len() < 2 {
                continue;
            }
            let mut found = self.pattern(&pattern, false)?;
            if !found.is_empty() {
                let via = self.via(term.clone(), name.clone());
                for h in &mut found {
                    h.via = via;
                    let text = self.index.text(h.doc);
                    let (a, b) = crate::fold::byte_range(text, h.from, h.to);
                    if h.rest.is_none() && h.level == Level::Fold && text[a..b] == **name {
                        h.level = Level::Exact;
                    }
                }
                hits.extend(found);
            }
        }
        Ok(self.settle(hits))
    }

    pub fn regex(&self, source: &str, case_sensitive: bool, any_script: bool) -> Outcome<Vec<Hit>> {
        let source = if any_script { source.chars().map(same_length).collect() } else { source.to_string() };
        let docs = match required(&source, !case_sensitive) {
            Some(needs) if !needs.is_empty() => self.candidates(&needs),
            _ => self.everything(),
        };
        let shown = |doc: u32| -> std::borrow::Cow<'_, str> {
            let text = self.index.text(doc);
            if any_script { text.chars().map(same_length).collect::<String>().into() } else { text.into() }
        };
        let re = Re::new(&source, case_sensitive)?;
        let slow = AtomicBool::new(false);
        let hits = self.each(&docs, |doc, _, out| {
            if slow.load(Ordering::Relaxed) {
                return;
            }
            let text = shown(doc);
            let finished = re.each(&text, |a, b| {
                let from = text[..a].chars().count() as u32;
                let to = from + text[a..b].chars().count() as u32;
                out.push(Hit { doc, from, to, level: Level::Pattern, cost: 0, via: 0, part: 0, rest: None });
            });
            if !finished {
                slow.store(true, Ordering::Relaxed);
            }
        })?;
        if slow.into_inner() {
            return Err(Stop::Invalid("regex: takes too many steps; make it simpler".into()));
        }
        Ok(self.settle(hits))
    }

    /// In time order, one hit per place: where two readings of the query cover the same characters the closer one stays.
    pub fn settle(&self, mut hits: Vec<Hit>) -> Vec<Hit> {
        let place = &self.index.place;
        hits.sort_by_key(|h| (place[h.doc as usize], h.level, h.cost, h.from, std::cmp::Reverse(h.to)));
        let mut out: Vec<Hit> = Vec::with_capacity(hits.len());
        let mut first = 0;
        for h in hits {
            if out.last().is_some_and(|l| l.doc != h.doc) {
                first = out.len();
            }
            if out[first..].iter().all(|o| o.to <= h.from || o.from >= h.to) {
                out.push(h);
            }
        }
        // A phrase that runs on into this caption already covers its first characters.
        let mut covered: Vec<(u32, u32, u32, Level)> = out.iter().filter_map(|h| h.rest.as_ref().map(|r| (h.level, r)))
            .flat_map(|(level, r)| r.iter().map(move |&(d, a, b)| (d, a, b, level))).collect();
        if !covered.is_empty() {
            covered.sort_unstable();
            out.retain(|h| {
                let from = covered.partition_point(|c| c.0 < h.doc);
                !covered[from..].iter().take_while(|c| c.0 == h.doc).any(|c| c.1 < h.to && h.from < c.2 && c.3 < h.level)
            });
        }
        out.sort_by_key(|h| (place[h.doc as usize], h.from));
        out
    }
}

/// A compiled expression. Look-around and back-references need the backtracking engine, with a bound on its work.
pub(crate) enum Re {
    Plain(regex::Regex),
    Backtracking(fancy_regex::Regex),
}

impl Re {
    pub fn new(source: &str, case_sensitive: bool) -> Outcome<Re> {
        let invalid = |e: &dyn std::fmt::Display| Stop::Invalid(format!("regex: {e}"));
        match regex::RegexBuilder::new(source).case_insensitive(!case_sensitive).size_limit(8 << 20).build() {
            Ok(re) => Ok(Re::Plain(re)),
            Err(regex::Error::CompiledTooBig(_)) => Err(Stop::Invalid("regex: too large".into())),
            Err(plain) => {
                let source = if case_sensitive { source.to_string() } else { format!("(?i){source}") };
                fancy_regex::RegexBuilder::new(&source).backtrack_limit(100_000).build().map(Re::Backtracking).map_err(|e| match e {
                    fancy_regex::Error::ParseError(..) => invalid(&plain),
                    e => invalid(&e),
                })
            }
        }
    }

    /// Every match that is not empty, in bytes. False when one took too many steps.
    pub fn each(&self, text: &str, mut found: impl FnMut(usize, usize)) -> bool {
        match self {
            Re::Plain(re) => re.find_iter(text).filter(|m| !m.is_empty()).for_each(|m| found(m.start(), m.end())),
            Re::Backtracking(re) => {
                for m in re.find_iter(text) {
                    match m {
                        Ok(m) if m.start() < m.end() => found(m.start(), m.end()),
                        Ok(_) => {}
                        Err(_) => return false,
                    }
                }
            }
        }
        true
    }

    /// The groups of the match that begins at byte `at`, the whole match first.
    pub fn groups(&self, text: &str, at: usize) -> Option<Vec<Option<(usize, usize)>>> {
        let groups: Vec<Option<(usize, usize)>> = match self {
            Re::Plain(re) => re.captures_at(text, at)?.iter().map(|g| g.map(|g| (g.start(), g.end()))).collect(),
            Re::Backtracking(re) => re.captures_from_pos(text, at).ok()??.iter().map(|g| g.map(|g| (g.start(), g.end()))).collect(),
        };
        groups[0].is_some_and(|g| g.0 == at).then_some(groups)
    }

    pub fn group_named(&self, name: &str) -> Option<usize> {
        match self {
            Re::Plain(re) => re.capture_names().position(|n| n == Some(name)),
            Re::Backtracking(re) => re.capture_names().position(|n| n == Some(name)),
        }
    }

    pub fn group_count(&self) -> usize {
        match self {
            Re::Plain(re) => re.captures_len(),
            Re::Backtracking(re) => re.captures_len(),
        }
    }
}

/// 简/繁 joined without changing how many characters there are.
pub(crate) fn same_length(c: char) -> char {
    if crate::fold::is_han(c as u32) { char::from_u32(tables().one(c)).filter(|&f| f != '\0').unwrap_or(c) } else { c }
}

/// Words that every match of the expression contains, as alternatives of index unions; None when there are none.
fn required(source: &str, any_case: bool) -> Option<Vec<Vec<Union>>> {
    use regex_syntax::hir::{Hir, HirKind};
    let hir = regex_syntax::ParserBuilder::new().case_insensitive(any_case).build().parse(source).ok()?;
    fn walk(hir: &Hir) -> Option<Vec<Vec<Union>>> {
        match hir.kind() {
            HirKind::Literal(l) => {
                let text = std::str::from_utf8(&l.0).ok()?;
                let pattern = Pattern::literal(text, Level::Exact, 0);
                (!pattern.elems.is_empty()).then(|| pattern.needs())
            }
            HirKind::Capture(c) => walk(&c.sub),
            HirKind::Repetition(r) if r.min > 0 => walk(&r.sub),
            HirKind::Concat(parts) => {
                // Every part must be there; more than one alternative each would multiply, so only one such part is kept.
                let mut all: Vec<Union> = Vec::new();
                let mut many: Option<Vec<Vec<Union>>> = None;
                for found in parts.iter().filter_map(walk) {
                    if found.len() == 1 {
                        all.extend(found.into_iter().next().unwrap());
                    } else if many.is_none() {
                        many = Some(found);
                    }
                }
                match many {
                    None => (!all.is_empty()).then(|| vec![all]),
                    Some(many) => Some(many.into_iter().map(|m| m.into_iter().chain(all.iter().cloned()).collect()).collect()),
                }
            }
            HirKind::Alternation(parts) => parts.iter().map(walk).collect::<Option<Vec<_>>>().map(|v| v.into_iter().flatten().collect()),
            _ => None,
        }
    }
    let needs = walk(&hir)?;
    (needs.len() <= 64).then_some(needs)
}
