//! Queries that combine text with time, speakers and sounds, and the answer a host gets.

use crate::find::{Ctx, Filter, Hit, Outcome, Stop};
use crate::fold::{Stream, slice, utf16_range};
use crate::index::{GONE, Index, protect};
use crate::pattern::Pattern;
use crate::postings::{Channel, Union, key};
use crate::query::*;
use crate::terms::Glossary;
use std::collections::{BTreeMap, HashMap};
use std::sync::Mutex;
use std::sync::atomic::AtomicBool;
use std::time::Duration;

/// A stretch of a project that answers (part of) a query.
#[derive(Clone, Debug)]
struct Region {
    project: u32,
    start: i64,
    end: i64,
    level: Level,
    score: f32,
    hits: Vec<Hit>,
    /// Numbers of sound events in their project.
    sounds: Vec<u32>,
    group: Option<u32>,
    notes: Vec<&'static str>,
}

/// The Studio's names for sounds, and how captions write them.
const SOUND_WORDS: [(&str, &[&str]); 10] = [
    ("laugh", &["笑声", "大笑", "哄笑", "偷笑", "笑", "laughter", "laughs", "laughing", "laugh", "笑い"]),
    ("applause", &["掌声", "鼓掌", "applause", "clapping", "拍手"]),
    ("music", &["音乐", "音楽", "music", "bgm"]),
    ("cough", &["咳嗽", "cough", "coughs"]),
    ("sigh", &["叹气", "sigh", "sighs"]),
    ("cry", &["哭声", "哭泣", "哭", "crying", "sobbing"]),
    ("throat", &["清嗓"]),
    ("pant", &["喘息", "喘气"]),
    ("inhale", &["吸气"]),
    ("other", &["音效", "sfx"]),
];

/// Signs that are laughter when one follows another: 哈哈, 嘿哈, はは, hhh.
const LAUGHS: [&str; 5] = ["哈呵嘿嘻桀噗", "は", "ㅋ", "ㅎ", "h"];

/// Whether a caption is written laughter, and what of it: 哈哈哈, hhhh, 233, 笑死, (笑), [笑声].
fn written_laugh(text: &str, s: &Stream) -> Option<(u32, u32)> {
    let kind = |u: u32| LAUGHS.iter().position(|l| l.chars().any(|c| c as u32 == u));
    let mut best: Option<(usize, usize)> = None;
    let mut i = 0;
    while i < s.len() {
        let from = i;
        let Some(own) = kind(s.units[i]) else {
            i += 1;
            continue;
        };
        while i < s.len() && kind(s.units[i]) == Some(own) {
            i += 1;
        }
        let latin = s.units[from] < 0x80;
        let word = |k: usize| k > 0 && k < s.len() && !s.gap[k] && crate::fold::is_ascii_alnum(s.units[k]) && crate::fold::is_ascii_alnum(s.units[k - 1]);
        let whole = !(latin && (word(from) || word(i))) && s.whole_at(i);
        if i - from >= if latin { 3 } else { 2 } && whole && best.is_none_or(|(a, b)| b - a < i - from) {
            best = Some((from, i));
        }
    }
    if best.is_none() {
        for word in ["笑死", "笑哭", "笑喷", "笑疯", "笑不活", "233", "lol", "lmao", "www"] {
            let mut p = Pattern::literal(word, Level::Fold, 0);
            p.gaps.iter_mut().for_each(|g| *g = false);
            let end = |k: usize| k < s.len() && !s.gap[k] && crate::fold::is_ascii_alnum(s.units[k]) && crate::fold::is_ascii_alnum(s.units[k - 1]);
            if let Some(place) = (0..s.len()).filter_map(|i| p.at(s, &[], i)).find(|p| (p.from == 0 || !end(p.from)) && (!end(p.to) || word == "233" || word == "www")) {
                best = Some((place.from, place.to));
                break;
            }
        }
    }
    best.map(|(a, b)| s.chars(a, b)).or_else(|| tagged(text, "laugh"))
}

/// A sound written in brackets: [笑声], （鼓掌）, ♪.
fn tagged(text: &str, kind: &str) -> Option<(u32, u32)> {
    let words = SOUND_WORDS.iter().find(|(k, _)| *k == kind)?.1;
    let chars: Vec<char> = text.chars().collect();
    let mut open = None;
    for (i, &c) in chars.iter().enumerate() {
        match c {
            '[' | '【' | '(' | '（' | '*' if open.is_none() => open = Some(i),
            ']' | '】' | ')' | '）' | '*' => {
                if let Some(from) = open.take() {
                    let inside: String = crate::fold::fold(&chars[from + 1..i].iter().collect::<String>());
                    if words.iter().any(|w| inside == crate::fold::fold(w)) || inside.chars().count() <= 12 && words.iter().any(|w| w.chars().count() > 1 && inside.contains(&crate::fold::fold(w))) {
                        return Some((from as u32, i as u32 + 1));
                    }
                }
            }
            '♪' | '♫' | '♬' if kind == "music" => return Some((i as u32, i as u32 + 1)),
            _ => {}
        }
    }
    None
}

impl Ctx<'_> {
    fn region(&self, h: Hit) -> Region {
        let index = self.index;
        let m = &index.meta[h.doc as usize];
        let end = h.rest.as_ref().and_then(|r| r.last()).map_or(m.end, |r| index.meta[r.0 as usize].end.max(m.end));
        Region {
            project: index.attrs[m.attr as usize].project, start: m.start, end, level: h.level, score: score(&h), sounds: Vec::new(), group: None,
            notes: Vec::new(), hits: vec![h],
        }
    }

    /// One region per caption, its hits together.
    fn regions(&self, hits: Vec<Hit>) -> Vec<Region> {
        let mut out: Vec<Region> = Vec::new();
        for h in hits {
            match out.last_mut() {
                Some(r) if r.hits[0].doc == h.doc => {
                    let one = self.region(h);
                    (r.level, r.score, r.end) = (r.level.min(one.level), r.score.max(one.score), r.end.max(one.end));
                    r.hits.extend(one.hits);
                }
                _ => out.push(self.region(h)),
            }
        }
        out
    }

    fn speaker<'b>(&'b self, r: &Region, last: bool) -> Option<&'b str> {
        if !r.sounds.is_empty() && r.hits.is_empty() {
            let events = &self.index.projects[r.project as usize].as_ref()?.events;
            return events[r.sounds[0] as usize].speaker_id.as_deref();
        }
        let h = if last { r.hits.last() } else { r.hits.first() }?;
        Some(&self.index.attr(h.doc).speaker)
    }

    fn eval(&self, node: &Node, part: &mut u16) -> Outcome<Vec<Region>> {
        self.check()?;
        let mut leaf = |hits: Vec<Hit>| {
            let own = *part;
            *part += 1;
            let mut hits = hits;
            hits.iter_mut().for_each(|h| h.part = own);
            self.regions(hits)
        };
        Ok(match node {
            Node::Text(ask) => leaf(self.text(ask)?),
            Node::Regex { pattern, case_sensitive, any_script } => leaf(self.regex(pattern, *case_sensitive, *any_script)?),
            Node::Category { category } => {
                let names: Vec<(String, String)> = self.glossary.of_category(category)
                    .flat_map(|t| t.names.iter().map(|n| (t.names[0].text.clone(), n.text.clone()))).collect();
                if names.is_empty() {
                    self.note(&format!("no_terms: the glossary has no category {category}"));
                }
                leaf(self.names(&names)?)
            }
            Node::Speech {} => leaf(self.everything().into_iter().map(|doc| Hit { doc, from: 0, to: 0, level: Level::Event, cost: 0, via: 0, part: 0, rest: None }).collect()),
            Node::Sound { kinds, confirmed_only, written } => {
                let mut out = if *written { leaf(self.written(kinds)?) } else { Vec::new() };
                out.extend(self.marked(kinds, *confirmed_only));
                sort(&mut out);
                out
            }
            Node::Any { of } => {
                let mut out: Vec<Region> = Vec::new();
                for node in of {
                    out.extend(self.eval(node, part)?);
                }
                merge_same(self, out)
            }
            Node::All { of, within_ms, speaker } => {
                let mut sets = Vec::new();
                for node in of {
                    let set = self.eval(node, part)?;
                    if set.is_empty() {
                        return Ok(Vec::new());
                    }
                    sets.push(set);
                }
                match within_ms {
                    None => self.same_caption(sets),
                    Some(within) => self.close(sets, *within, *speaker),
                }
            }
            Node::Without { of, not, within_ms } => {
                let keep = self.eval(of, part)?;
                let drop = self.eval(not, part)?;
                match within_ms {
                    None => {
                        let docs: std::collections::HashSet<u32> = drop.iter().flat_map(|d| d.hits.iter().map(|h| h.doc)).collect();
                        keep.into_iter().filter(|r| !r.hits.iter().any(|h| docs.contains(&h.doc))).collect()
                    }
                    Some(within) => {
                        let drop = Sorted::new(drop);
                        keep.into_iter().filter(|r| drop.touching(r.project, r.start - within, r.end + within).next().is_none()).collect()
                    }
                }
            }
            Node::Then { first, next, within_ms, speaker } => {
                let speech = matches!(**first, Node::Speech {}) || matches!(&**first, Node::By { of, .. } if matches!(**of, Node::Speech {}));
                let (mut first, next) = (self.eval(first, part)?, self.eval(next, part)?);
                if speech {
                    // Laughing at a joke is not the next thing somebody said.
                    let answers: std::collections::HashSet<u32> = next.iter().flat_map(|r| r.hits.iter().map(|h| h.doc)).collect();
                    first.retain(|r| !answers.contains(&r.hits[0].doc));
                }
                self.then(first, next, *within_ms, *speaker)
            }
            Node::Pick { of, nth, per } => {
                let all = self.eval(of, part)?;
                let mut groups: BTreeMap<(u32, String), Vec<usize>> = BTreeMap::new();
                for (i, r) in all.iter().enumerate() {
                    let who = if *per == Per::Speaker { self.speaker(r, false).unwrap_or("").to_string() } else { String::new() };
                    groups.entry((if *per == Per::All { 0 } else { r.project }, who)).or_default().push(i);
                }
                let mut wanted: Vec<usize> = groups.values().filter_map(|list| {
                    let at = if *nth > 0 { *nth as usize - 1 } else { list.len().checked_sub(nth.unsigned_abs() as usize)? };
                    if *nth == 0 { None } else { list.get(at).copied() }
                }).collect();
                wanted.sort_unstable();
                wanted.into_iter().map(|i| all[i].clone()).collect()
            }
            Node::Near { of, project_id, at_ms, side, within_ms } => {
                let Some(project) = self.index.project_number(project_id) else {
                    return Err(Stop::Invalid(format!("unknown project {project_id}")));
                };
                let away = |r: &Region| if r.end <= *at_ms { at_ms - r.end } else if r.start > *at_ms { r.start - at_ms } else { 0 };
                let mut out: Vec<Region> = self.eval(of, part)?.into_iter().filter(|r| r.project == project
                    && match side { Side::Before => r.start <= *at_ms, Side::After => r.start >= *at_ms, Side::Both => true }
                    && within_ms.is_none_or(|w| away(r) <= w)).collect();
                // Nearest first is the answer to "just now", whatever order the query names.
                out.sort_by_key(|r| (away(r), std::cmp::Reverse(r.start)));
                let count = out.len().max(1) as f32;
                for (i, r) in out.iter_mut().enumerate() {
                    r.score = r.score * 0.5 + 0.5 * (1.0 - i as f32 / count);
                }
                out
            }
            Node::By { of, speakers, not_speakers } => self.eval(of, part)?.into_iter().filter(|r| match self.speaker(r, false) {
                Some(s) => (speakers.is_empty() || speakers.iter().any(|w| w == s)) && !not_speakers.iter().any(|w| w == s),
                None => speakers.is_empty(),
            }).collect(),
            Node::Introduction { of } => {
                let mut all = self.eval(of, part)?;
                if !matches!(**of, Node::Category { .. }) {
                    return Ok(self.introduction(all));
                }
                // "The first time a character is introduced": each of them has one.
                let mut by_term: BTreeMap<(u32, String), Vec<Region>> = BTreeMap::new();
                for r in &mut all {
                    for h in std::mem::take(&mut r.hits) {
                        let term = self.vias.lock().unwrap()[h.via as usize - 1].term.clone();
                        let list = by_term.entry((r.project, term)).or_default();
                        if list.last().is_none_or(|l| l.hits[0].doc != h.doc) {
                            list.push(self.region(h));
                        }
                    }
                }
                let mut out: Vec<Vec<Region>> = by_term.into_values().map(|list| self.introduction(list)).collect();
                out.sort_by_key(|l| (l[0].project, l[0].start));
                out.into_iter().enumerate().flat_map(|(n, list)| list.into_iter().map(move |r| Region { group: Some(n as u32), ..r })).collect()
            }
            Node::Repeats { by, min_length, min_count } => self.repeats(*by, *min_length, *min_count)?,
            Node::Similar { text, project_id, key, min_score } => {
                let own = match (project_id, key) {
                    (Some(p), Some(k)) => Some(self.index.project_number(p).and_then(|p| self.index.find_key(p, k))
                        .ok_or_else(|| Stop::Invalid(format!("no such text: {k}")))?),
                    _ => None,
                };
                let text = text.clone().or(own.map(|d| self.index.text(d).to_string())).ok_or_else(|| Stop::Invalid("similar: text or key".into()))?;
                self.similar(&text, own, *min_score)
            }
        })
    }

    fn same_caption(&self, sets: Vec<Vec<Region>>) -> Vec<Region> {
        let mut sets = sets.into_iter();
        let mut kept = sets.next().unwrap_or_default();
        for set in sets {
            let mut by_doc: HashMap<u32, Region> = HashMap::new();
            for r in set {
                if let Some(h) = r.hits.first() {
                    by_doc.insert(h.doc, r);
                }
            }
            kept = kept.into_iter().filter_map(|mut r| {
                let other = by_doc.get(&r.hits.first()?.doc)?;
                r.hits.extend(other.hits.iter().cloned());
                r.level = r.level.max(other.level);
                r.score = r.score.min(other.score);
                Some(r)
            }).collect();
        }
        for r in &mut kept {
            r.hits.sort_by_key(|h| (h.from, h.part));
        }
        kept
    }

    /// The shortest stretches that hold one place of every part, where the last of them begins at most `within` after the
    /// first of them ended. Captions that touch or overlap are 0 apart. `who` compares every part with the one said last.
    fn close(&self, sets: Vec<Vec<Region>>, within: i64, who: Who) -> Vec<Region> {
        let sets: Vec<Sorted> = sets.into_iter().map(Sorted::new).collect();
        let mut found: Vec<Region> = Vec::new();
        for (i, set) in sets.iter().enumerate() {
            for last in &set.list {
                let mut joined = vec![last.clone()];
                for (j, other) in sets.iter().enumerate().filter(|(j, _)| *j != i) {
                    // Of two that begin together the later part counts as the last one, so a stretch is found once.
                    let mut parts: Vec<&Region> = other.touching(last.project, last.start - within, last.start)
                        .filter(|r| (r.start, j) < (last.start, i) && self.who(r, last, who)).collect();
                    // The one that begins last; an earlier one only when it does not reach as far past `last`.
                    parts.sort_by_key(|r| (std::cmp::Reverse(r.start), r.end));
                    let mut reach = i64::MAX;
                    parts.retain(|r| {
                        let end = r.end.max(last.end);
                        let nearer = end < reach;
                        reach = reach.min(end);
                        nearer
                    });
                    joined = joined.iter().flat_map(|a| parts.iter().map(|b| {
                        let mut a = a.clone();
                        join(&mut a, b);
                        a
                    })).take(64).collect();
                }
                found.extend(joined);
            }
        }
        let mut found = self.unique(found);
        // A stretch that holds a shorter answer says nothing new.
        let mut shortest: Option<(u32, i64)> = None;
        let mut keep = vec![true; found.len()];
        let mut i = found.len();
        while i > 0 {
            let to = i;
            let start = |k: usize| (found[k].project, found[k].start);
            while i > 0 && start(i - 1) == start(to - 1) {
                i -= 1;
            }
            let project = found[i].project;
            let end = (i..to).map(|k| found[k].end).min().unwrap();
            let inner = shortest.filter(|s| s.0 == project).map_or(i64::MAX, |s| s.1);
            (i..to).for_each(|k| keep[k] = found[k].end == end && end < inner);
            shortest = Some((project, end.min(inner)));
        }
        let mut keep = keep.into_iter();
        found.retain(|_| keep.next().unwrap());
        found
    }

    fn who(&self, a: &Region, b: &Region, who: Who) -> bool {
        match who {
            Who::Any => true,
            Who::Same => matches!((self.speaker(a, true), self.speaker(b, false)), (Some(x), Some(y)) if x == y),
            // A sound mark that names nobody may be anybody: kept, with a note on the result.
            Who::Different => !matches!((self.speaker(a, true), self.speaker(b, false)), (Some(x), Some(y)) if x == y),
        }
    }

    fn then(&self, first: Vec<Region>, next: Vec<Region>, within: i64, who: Who) -> Vec<Region> {
        let (first, next) = (Sorted::new(first), Sorted::new(next));
        let mut out = Vec::new();
        for a in &first.list {
            let mut after: Vec<&Region> = next.touching(a.project, a.start, a.end + within)
                .filter(|b| b.start >= a.start && self.who(a, b, who) && !shares(a, b)).collect();
            // Words: the very next place. Sounds: all of them, since a mark and a written 哈哈 are often the same laugh.
            if after.first().is_some_and(|b| b.level != Level::Event) {
                after.truncate(1);
            }
            if !after.is_empty() {
                let mut joined = a.clone();
                after.iter().for_each(|b| join(&mut joined, b));
                if who != Who::Any && after.iter().any(|b| self.speaker(b, false).is_none()) {
                    joined.notes.push("speaker_unknown");
                }
                out.push(joined);
            }
        }
        // 甲 says three captions and then others laugh: the answer is the last of them, right before the laugh.
        let mut kept: Vec<Region> = Vec::new();
        for r in out {
            let same = kept.last().is_some_and(|k| k.project == r.project && tail(k) == tail(&r));
            if same {
                *kept.last_mut().unwrap() = r;
            } else {
                kept.push(r);
            }
        }
        kept
    }

    fn unique(&self, mut out: Vec<Region>) -> Vec<Region> {
        sort(&mut out);
        let mut seen = std::collections::HashSet::new();
        out.retain(|r| {
            let mut docs: Vec<u32> = r.hits.iter().map(|h| h.doc).chain(r.sounds.iter().map(|s| u32::MAX - s)).collect();
            docs.sort_unstable();
            docs.dedup();
            seen.insert((r.project, docs))
        });
        out
    }

    fn written(&self, kinds: &[String]) -> Outcome<Vec<Hit>> {
        let wanted = |k: &str| kinds.is_empty() || kinds.iter().any(|w| w == k);
        let mut docs: Vec<u32> = Vec::new();
        let literal = |text: &str| Pattern::literal(text, Level::Event, 0).needs().remove(0);
        let mut add = |need: Vec<Union>| if !self.scan { docs.extend(crate::postings::all_of(&need, &self.index.base, &self.index.recent, self.index.docs())) };
        for (kind, words) in SOUND_WORDS.iter().filter(|(k, _)| wanted(k)) {
            for word in words.iter().filter(|w| w.chars().count() > 1) {
                add(literal(word));
            }
            if *kind == "laugh" {
                for signs in &LAUGHS[..4] {
                    let pairs = signs.chars().flat_map(|a| signs.chars().map(move |b| key(Channel::Pair, a as u32, b as u32)));
                    add(vec![Union { ranges: pairs.map(|k| (k, k)).collect() }]);
                }
                for word in ["hhh", "笑死", "笑哭", "笑喷", "笑疯", "笑不活", "233", "lol", "lmao", "www"] {
                    add(literal(word));
                }
                for bracket in ['(', '（', '[', '【', '*'] {
                    add([vec![Union::key(key(Channel::Mark, bracket as u32, 0))], literal("笑")].concat());
                }
            }
            if *kind == "music" {
                add(vec![Union { ranges: ['♪', '♫', '♬'].iter().map(|&c| (key(Channel::Mark, c as u32, 0), key(Channel::Mark, c as u32, 0))).collect() }]);
            }
        }
        docs.sort_unstable();
        docs.dedup();
        if self.scan {
            docs = self.everything();
        }
        let mut hits = Vec::new();
        let mut s = Stream::default();
        for doc in docs.into_iter().filter(|&d| self.filter.allows(self.index, d)) {
            let text = self.index.text(doc);
            s.fill(text);
            let laugh = wanted("laugh").then(|| written_laugh(text, &s)).flatten();
            let found = laugh.or_else(|| SOUND_WORDS.iter().filter(|(k, _)| wanted(k)).find_map(|(k, _)| tagged(text, k)));
            if let Some((from, to)) = found {
                hits.push(Hit { doc, from, to, level: Level::Event, cost: 0, via: 0, part: 0, rest: None });
            }
        }
        hits.sort_by_key(|h| self.index.place[h.doc as usize]);
        Ok(hits)
    }

    fn marked(&self, kinds: &[String], confirmed: bool) -> Vec<Region> {
        let mut out = Vec::new();
        for (p, info) in self.index.projects.iter().enumerate() {
            let Some(info) = info.as_ref().filter(|_| self.filter.allows_project(self.index, p as u32)) else { continue };
            for (i, e) in info.events.iter().enumerate() {
                if (kinds.is_empty() || kinds.contains(&e.kind)) && (e.confirmed || !confirmed) && self.filter.allows_time(e.start_ms, e.end_ms) {
                    out.push(Region {
                        project: p as u32, start: e.start_ms, end: e.end_ms, level: Level::Event, score: if e.confirmed { 0.4 } else { 0.3 },
                        hits: Vec::new(), sounds: vec![i as u32], group: None, notes: Vec::new(),
                    });
                }
            }
        }
        out
    }

    /// The first time a name is said, and the captions that say who or what it is, best first.
    fn introduction(&self, all: Vec<Region>) -> Vec<Region> {
        // What stands right before or after a name that is being introduced.
        const BEFORE: [&str; 17] = ["这位是", "这个是", "这是", "这就是", "他是", "她是", "我是", "我叫", "他叫", "她叫", "名叫", "叫做", "叫", "介绍一下", "介绍", "新角色", "欢迎"];
        const AFTER: [&str; 12] = ["是一个", "是一位", "是一名", "是个", "是谁", "登场", "出场", "这个角色", "这个人", "这位", "的定位", "的技能是"];
        let folded = |list: &[&str]| -> Vec<Vec<u32>> { list.iter().map(|w| Stream::of(w).units).collect() };
        let (before, after) = (folded(&BEFORE), folded(&AFTER));
        let mut out = Vec::new();
        let mut from = 0;
        while from < all.len() {
            let to = from + all[from..].iter().take_while(|r| r.project == all[from].project).count();
            let mut rated: Vec<(f32, usize)> = (from..to).map(|i| {
                let r = &all[i];
                let mut points = if i == from { 1.5 } else { 0.0 };
                if let Some(h) = r.hits.first() {
                    let text = self.index.text(h.doc);
                    let s = Stream::of(text);
                    let a = s.at.partition_point(|&c| c < h.from);
                    let b = s.at.partition_point(|&c| c < h.to);
                    if before.iter().any(|w| s.units[..a].ends_with(w)) {
                        points += 2.0;
                    }
                    if after.iter().any(|w| s.units[b..].starts_with(w)) {
                        points += 2.0;
                    }
                }
                // A character is talked about when it is introduced: mentions in the next half minute.
                let again = all[i + 1..to].iter().take_while(|n| n.start <= r.end + 30_000).count();
                points += (again as f32 * 0.25).min(1.0);
                // Of two equal explanations the earlier one.
                (points - (i - from) as f32 * 1e-4, i)
            }).collect();
            rated.sort_by(|x, y| y.0.total_cmp(&x.0));
            let best = rated[0].1;
            let mut picked = vec![(best, if best == from { vec!["first_mention", "best_introduction"] } else { vec!["best_introduction"] })];
            if best != from {
                picked.push((from, vec!["first_mention"]));
            }
            for (i, notes) in picked {
                let mut r = all[i].clone();
                r.score = (rated.iter().find(|x| x.1 == i).unwrap().0 / 6.5).clamp(0.0, 1.0);
                r.notes = notes;
                out.push(r);
            }
            from = to;
        }
        out
    }

    fn repeats(&self, by: RepeatBy, min_length: usize, min_count: usize) -> Outcome<Vec<Region>> {
        let docs = self.everything();
        let mut groups: HashMap<(u32, u64), Vec<u32>> = HashMap::new();
        let mut s = Stream::default();
        let p = crate::pinyin::pinyin();
        for (i, &doc) in docs.iter().enumerate() {
            if i % 8192 == 0 {
                self.check()?;
            }
            s.fill(self.index.text(doc));
            if s.len() < min_length || s.units.iter().all(|u| *u == s.units[0]) {
                continue;
            }
            let bytes: Vec<u8> = (0..s.len()).flat_map(|i| match (by, p.readings(s.raw[i]).first()) {
                (RepeatBy::Sound, Some(r)) => (r.syl as u32 | 1 << 24).to_le_bytes(),
                _ => s.units[i].to_le_bytes(),
            }).collect();
            groups.entry((self.index.attr(doc).project, xxhash_rust::xxh3::xxh3_64(&bytes))).or_default().push(doc);
        }
        let mut groups: Vec<Vec<u32>> = groups.into_values().filter(|g| g.len() >= min_count.max(2)).collect();
        groups.sort_by_key(|g| (std::cmp::Reverse(g.len()), self.index.place[g[0] as usize]));
        Ok(groups.into_iter().enumerate().flat_map(|(n, docs)| docs.into_iter().map(move |d| (n as u32, d))).map(|(n, doc)| {
            let to = self.index.text(doc).chars().count() as u32;
            let mut r = self.region(Hit { doc, from: 0, to, level: Level::Fold, cost: 0, via: 0, part: 0, rest: None });
            r.group = Some(n);
            r
        }).collect())
    }

    /// Captions that share most neighbouring character pairs with a sentence (Dice's measure).
    fn similar(&self, text: &str, own: Option<u32>, least: f32) -> Vec<Region> {
        let pairs = |s: &Stream| -> Vec<u64> {
            let mut k: Vec<u64> = s.units.windows(2).map(|w| key(Channel::Pair, w[0], w[1])).collect();
            k.sort_unstable();
            k.dedup();
            k
        };
        let asked = pairs(&Stream::of(text));
        if asked.is_empty() {
            return Vec::new();
        }
        let (index, mut counts) = (self.index, vec![0u8; self.index.docs()]);
        for &k in &asked {
            for d in Union::key(k).collect(&index.base, &index.recent, index.docs()) {
                counts[d as usize] = counts[d as usize].saturating_add(1);
            }
        }
        // Dice >= least needs at least this many shared pairs, even against the shortest caption that could reach it.
        let need = ((least * asked.len() as f32) / (2.0 - least)).ceil().max(1.0) as u32;
        let mut s = Stream::default();
        let mut out = Vec::new();
        for doc in 0..counts.len() as u32 {
            if !self.scan && (counts[doc as usize] as u32) < need.min(255) || Some(doc) == own || !self.filter.allows(index, doc) {
                continue;
            }
            s.fill(index.text(doc));
            let theirs = pairs(&s);
            let shared = theirs.iter().filter(|k| asked.binary_search(k).is_ok()).count();
            let score = 2.0 * shared as f32 / (asked.len() + theirs.len()) as f32;
            if score >= least {
                let to = index.text(doc).chars().count() as u32;
                let mut r = self.region(Hit { doc, from: 0, to, level: Level::Similar, cost: 0, via: 0, part: 0, rest: None });
                r.score = score;
                out.push(r);
            }
        }
        out.sort_by(|a, b| b.score.total_cmp(&a.score).then(a.start.cmp(&b.start)));
        out
    }

    fn caption(&self, doc: u32, spans: Vec<Span>) -> Caption {
        let (a, m) = (self.index.attr(doc), &self.index.meta[doc as usize]);
        Caption {
            key: self.index.key(doc), cue_id: self.index.cue_id(doc).into(), layer: a.layer, storage: a.storage, language: a.language.clone(),
            track_id: a.track.clone(), speaker_id: a.speaker.clone(), source: a.source.clone(), start_ms: m.start, end_ms: m.end,
            text: self.index.text(doc).into(), spans, protect: protect::names(m.protect).into_iter().map(String::from).collect(),
        }
    }

    fn span(&self, h: &Hit, doc: u32, from: u32, to: u32) -> Span {
        let (text, m) = (self.index.text(doc), &self.index.meta[doc as usize]);
        let count = text.chars().count().max(1) as i64;
        let (a, b) = utf16_range(text, from, to);
        let at = |c: u32| m.start + (m.end - m.start) * c as i64 / count;
        Span {
            chars: [from, to], utf16: [a, b], text: slice(text, from, to).into(), level: h.level, part: h.part,
            via: (h.via > 0).then(|| self.vias.lock().unwrap()[h.via as usize - 1].clone()), estimated_ms: [at(from), at(to)],
        }
    }

    fn found(&self, r: &Region) -> Found {
        let mut captions: Vec<(u32, Vec<Span>)> = Vec::new();
        let mut across = false;
        for h in &r.hits {
            across |= h.rest.is_some();
            for (doc, from, to) in std::iter::once((h.doc, h.from, h.to)).chain(h.rest.iter().flat_map(|r| r.iter().copied())) {
                let slot = match captions.iter().position(|c| c.0 == doc) {
                    Some(i) => i,
                    None => {
                        captions.push((doc, Vec::new()));
                        captions.len() - 1
                    }
                };
                if from < to {
                    let span = self.span(h, doc, from, to);
                    if !captions[slot].1.contains(&span) {
                        captions[slot].1.push(span);
                    }
                }
            }
        }
        captions.sort_by_key(|c| self.index.place[c.0 as usize]);
        captions.iter_mut().for_each(|c| c.1.sort_by_key(|s| (s.chars, s.part)));
        let info = self.index.projects[r.project as usize].as_ref().unwrap();
        Found {
            project_id: info.project_id.clone(), start_ms: r.start, end_ms: r.end, level: r.level, score: r.score,
            captions: captions.into_iter().map(|(d, spans)| self.caption(d, spans)).collect(),
            sounds: r.sounds.iter().map(|&i| {
                let e = &info.events[i as usize];
                SoundHit { id: e.id.clone(), kind: e.kind.clone(), start_ms: e.start_ms, end_ms: e.end_ms, confirmed: e.confirmed, speaker_id: e.speaker_id.clone() }
            }).collect(),
            across, group: r.group, notes: r.notes.iter().map(|n| n.to_string()).collect(),
        }
    }
}

fn score(h: &Hit) -> f32 {
    h.level.weight() - h.cost as f32 * 0.01
}

fn sort(list: &mut [Region]) {
    list.sort_by_key(|r| (r.project, r.start, r.end));
}

/// Regions in time order, with what it takes to look around a moment.
struct Sorted {
    list: Vec<Region>,
    longest: i64,
}

impl Sorted {
    fn new(mut list: Vec<Region>) -> Sorted {
        sort(&mut list);
        let longest = list.iter().map(|r| r.end - r.start).max().unwrap_or(0);
        Sorted { list, longest }
    }

    /// The ones that overlap or touch `from..=to`.
    fn touching(&self, project: u32, from: i64, to: i64) -> impl Iterator<Item = &Region> {
        let begin = self.list.partition_point(|r| (r.project, r.start) < (project, from - self.longest));
        self.list[begin..].iter().take_while(move |r| r.project == project && r.start <= to).filter(move |r| r.end >= from)
    }
}

fn shares(a: &Region, b: &Region) -> bool {
    a.hits.iter().any(|h| b.hits.iter().any(|o| o.doc == h.doc)) || a.sounds.iter().any(|s| b.sounds.contains(s))
}

/// What a sequence ends with.
fn tail(r: &Region) -> (Option<u32>, Option<u32>) {
    if let Some(&s) = r.sounds.last() { (None, Some(s)) } else { (r.hits.last().map(|h| h.doc), None) }
}

fn join(a: &mut Region, b: &Region) {
    a.start = a.start.min(b.start);
    a.end = a.end.max(b.end);
    a.level = a.level.max(b.level);
    a.score = a.score.min(b.score);
    a.hits.extend(b.hits.iter().cloned());
    a.sounds.extend(&b.sounds);
}

fn merge_same(ctx: &Ctx, mut all: Vec<Region>) -> Vec<Region> {
    let place = |r: &Region| r.hits.first().map_or(GONE, |h| ctx.index.place[h.doc as usize]);
    all.sort_by_key(|r| (r.project, r.start, r.end, place(r)));
    let mut out: Vec<Region> = Vec::new();
    for r in all {
        match out.last_mut() {
            Some(l) if !r.hits.is_empty() && !l.hits.is_empty() && l.hits[0].doc == r.hits[0].doc && l.sounds.is_empty() && r.sounds.is_empty() => {
                l.level = l.level.min(r.level);
                l.score = l.score.max(r.score);
                l.end = l.end.max(r.end);
                l.hits.extend(r.hits);
            }
            _ => out.push(r),
        }
    }
    out
}

/// Results whose own order is the answer: nearest first, best introduction first, group by group.
fn ordered_itself(node: &Node) -> bool {
    match node {
        Node::Near { .. } | Node::Introduction { .. } | Node::Repeats { .. } | Node::Similar { .. } => true,
        Node::By { of, .. } => ordered_itself(of),
        _ => false,
    }
}

pub(crate) fn hits_of(index: &Index, glossary: &Glossary, node: &Node, scope: &Scope, cancel: Option<&AtomicBool>) -> Outcome<Vec<Hit>> {
    let scan = false;
    let ctx = Ctx { index, glossary, filter: Filter::new(index, scope), cancel, vias: Mutex::default(), notes: Mutex::default(), scan };
    Ok(ctx.eval(node, &mut 0)?.into_iter().flat_map(|r| r.hits).collect())
}

fn version(p: &crate::index::ProjectInfo, state: State) -> Version {
    Version { project_id: p.project_id.clone(), epoch: p.epoch.clone(), revision: p.revision, state }
}

fn missing(project_id: &str) -> Version {
    Version { project_id: project_id.into(), epoch: String::new(), revision: 0, state: State::Missing }
}

/// The projects the host asked about.
pub(crate) fn versions(index: &Index, query: &Query) -> Vec<Version> {
    let mut out: Vec<Version> = query.expect.iter().map(|e| match index.project(&e.project_id) {
        None => missing(&e.project_id),
        Some(p) => version(p, if p.epoch == e.epoch && p.revision == e.revision { State::Current } else { State::Stale }),
    }).collect();
    for id in query.scope.projects.iter().flatten() {
        if out.iter().all(|v| v.project_id != *id) {
            out.push(index.project(id).map_or_else(|| missing(id), |p| version(p, State::Unchecked)));
        }
    }
    out
}

/// The query without what only turns the page.
fn fingerprint(query: &Query) -> u64 {
    let plain = Query { cursor: None, expect: Vec::new(), limit: 0, ..query.clone() };
    xxhash_rust::xxh3::xxh3_64(&serde_json::to_vec(&plain).unwrap())
}

/// Answers a query. `elapsed` is read at the end, so that the core itself needs no clock (there is none in a browser build).
pub fn run(index: &Index, glossary: &Glossary, query: &Query, cancel: Option<&AtomicBool>, elapsed: impl Fn() -> Duration) -> Answer {
    answer(index, glossary, query, cancel, elapsed, false)
}

/// The same answer from the texts alone, without asking the index which captions could match. Slow; it exists to check the index.
pub fn run_scan(index: &Index, glossary: &Glossary, query: &Query) -> Answer {
    answer(index, glossary, query, None, || Duration::ZERO, true)
}

fn answer(index: &Index, glossary: &Glossary, query: &Query, cancel: Option<&AtomicBool>, elapsed: impl Fn() -> Duration, scan: bool) -> Answer {
    let mut answer = Answer {
        contract: CONTRACT.into(), status: Status::Ok, error: None, projects: versions(index, query), generation: index.generation, total: 0, places: 0,
        levels: BTreeMap::new(), results: Vec::new(), cursor: None, notes: Vec::new(), elapsed_us: 0,
    };
    let fail = |mut answer: Answer, status: Status, error: String| {
        answer.status = status;
        answer.error = Some(error);
        answer.elapsed_us = elapsed().as_micros() as u64;
        answer
    };
    if query.contract.as_ref().is_some_and(|c| c != CONTRACT) {
        return fail(answer, Status::Invalid, format!("this engine speaks {CONTRACT}"));
    }
    if query.stale == Stale::Refuse && answer.projects.iter().any(|v| matches!(v.state, State::Stale | State::Missing)) {
        return fail(answer, Status::Stale, "the index does not show the revision the host holds".into());
    }
    let own = fingerprint(query);
    let mut skip = 0;
    if let Some(cursor) = &query.cursor {
        let parts: Vec<u64> = cursor.split('-').filter_map(|p| u64::from_str_radix(p, 16).ok()).collect();
        match parts[..] {
            [generation, asked, at] if asked == own => {
                if generation != index.generation {
                    return fail(answer, Status::CursorExpired, "the index changed since that page".into());
                }
                skip = at as usize;
            }
            _ => return fail(answer, Status::Invalid, "this cursor belongs to another query".into()),
        }
    }
    let ctx = Ctx { index, glossary, filter: Filter::new(index, &query.scope), cancel, vias: Mutex::default(), notes: Mutex::default(), scan };
    let mut regions = match ctx.eval(&query.find, &mut 0) {
        Ok(regions) => regions,
        Err(Stop::Cancelled) => return fail(answer, Status::Cancelled, "cancelled".into()),
        Err(Stop::Invalid(why)) => return fail(answer, Status::Invalid, why),
    };
    if !ordered_itself(&query.find) {
        match query.order {
            Order::Time => {}
            Order::Relevance => regions.sort_by(|a, b| a.level.cmp(&b.level).then(b.score.total_cmp(&a.score)).then((a.project, a.start).cmp(&(b.project, b.start)))),
        }
    }
    answer.total = regions.len();
    answer.places = regions.iter().map(|r| r.hits.len()).sum();
    for r in &regions {
        *answer.levels.entry(r.level).or_default() += 1;
    }
    let page = regions.iter().skip(skip).take(query.limit.clamp(1, 10_000));
    answer.results = page.map(|r| ctx.found(r)).collect();
    for found in &answer.results {
        if answer.projects.iter().all(|v| v.project_id != found.project_id) {
            answer.projects.push(version(index.project(&found.project_id).unwrap(), State::Unchecked));
        }
    }
    if skip + answer.results.len() < regions.len() {
        answer.cursor = Some(format!("{:x}-{:x}-{:x}", index.generation, own, skip + answer.results.len()));
    }
    answer.notes = ctx.notes.into_inner().unwrap();
    answer.elapsed_us = elapsed().as_micros() as u64;
    answer
}
