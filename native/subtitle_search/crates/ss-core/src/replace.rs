//! Replacement in two steps, with a person in between.
//!
//! [`plan`] lists what stands in the captions now, word for word, grouped by what would change. [`finish`] takes the words a
//! person confirmed and the texts as the project holds them at that moment, and returns new texts. Neither writes anything:
//! the project stays with the host.

use crate::exec;
use crate::find::{Hit, Re, Stop, same_length};
use crate::fold::{byte_range, slice};
use crate::index::{Index, protect};
use crate::query::{CONTRACT, Expect, Level, Node, Scope, Status, Version};
use crate::terms::Glossary;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::sync::atomic::AtomicBool;

/// More places than this in one plan are refused as a whole: a part of a replacement would look like all of it.
pub const MOST_PLACES: usize = 100_000;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReplaceAsk {
    /// A `text` or `regex` node.
    pub find: Node,
    /// For a regular expression a template as in Python: `\1`, `\g<name>`, `\\`, `\n`.
    pub replacement: String,
    #[serde(default)]
    pub scope: Scope,
    /// What the host holds. A plan is never made from an index that shows something else.
    pub expect: Vec<Expect>,
}

/// Words that stand in captions, exactly as they are written there.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Surface {
    pub text: String,
    pub to: String,
    pub level: Level,
    pub places: usize,
    pub captions: usize,
    /// Whether a host may tick it before the person looked: only for the very words that were asked for.
    pub selected: bool,
    /// A person ruled out turning these words into the new ones.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub blocked: bool,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Edit {
    /// Characters of `before`.
    pub chars: [u32; 2],
    /// Index into `surfaces`.
    pub surface: usize,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct PlanRow {
    pub project_id: String,
    pub key: String,
    pub cue_id: String,
    pub start_ms: i64,
    pub end_ms: i64,
    /// The whole text the plan was made for.
    pub before: String,
    pub edits: Vec<Edit>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Reason {
    Locked,
    SpeakerLocked,
    Confirmed,
    Manual,
    Special,
    /// The place is inside an ASS override block, an HTML tag or a `$…$` formula.
    InsideMarkup,
    /// The match begins in one caption and ends in another.
    AcrossCaptions,
    /// Nothing would be left of the caption.
    WouldBeEmpty,
    /// The text is no longer what the plan showed.
    Changed,
    /// The text is gone.
    Missing,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Skipped {
    pub project_id: String,
    pub key: String,
    pub start_ms: i64,
    pub text: String,
    pub reason: Reason,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Plan {
    pub contract: String,
    pub status: Status,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    /// Identifies exactly this list of places and words.
    pub plan_id: String,
    pub projects: Vec<Version>,
    pub surfaces: Vec<Surface>,
    pub rows: Vec<PlanRow>,
    pub skipped: Vec<Skipped>,
    pub skipped_by_reason: BTreeMap<Reason, usize>,
}

fn why(flags: u8) -> Option<Reason> {
    [(protect::LOCKED, Reason::Locked), (protect::SPEAKER_LOCKED, Reason::SpeakerLocked), (protect::CONFIRMED, Reason::Confirmed),
        (protect::MANUAL, Reason::Manual), (protect::SPECIAL, Reason::Special)].into_iter().find(|(f, _)| flags & f != 0).map(|(_, r)| r)
}

/// Characters that are not words: `{\pos(1,2)}`, `<i>`, and `$…$` by the rules of the Studio's math_text.
fn markup(text: &str) -> Vec<(u32, u32)> {
    let chars: Vec<char> = text.chars().collect();
    let close = |from: usize, end: char| chars[from..].iter().position(|&c| c == end).map(|n| from + n + 1);
    let (mut out, mut i) = (Vec::new(), 0);
    while i < chars.len() {
        let end = match chars[i] {
            '{' => close(i, '}'),
            '<' if chars.get(i + 1).is_some_and(|c| c.is_ascii_alphabetic() || *c == '/') => close(i, '>'),
            '\\' if matches!(chars.get(i + 1), Some('$' | 'N' | 'n' | 'h')) => Some(i + 2),
            '$' if chars.get(i + 1).is_some_and(|c| !c.is_whitespace() && *c != '$') && (i == 0 || chars[i - 1] != '$') => (i + 2..chars.len())
                .find(|&k| chars[k] == '$' && chars[k - 1] != '\\' && !chars[k - 1].is_whitespace() && !chars.get(k + 1).is_some_and(char::is_ascii_digit))
                .map(|k| k + 1),
            _ => None,
        };
        match end {
            Some(end) => {
                out.push((i as u32, end as u32));
                i = end;
            }
            None => i += 1,
        }
    }
    out
}

enum Piece {
    Text(String),
    Group(usize),
}

/// Python's replacement template.
fn template(source: &str, re: &Re) -> Result<Vec<Piece>, String> {
    let mut out = vec![Piece::Text(String::new())];
    let put = |out: &mut Vec<Piece>, c: char| match out.last_mut() {
        Some(Piece::Text(t)) => t.push(c),
        _ => out.push(Piece::Text(c.into())),
    };
    let group = |n: usize| if n < re.group_count() { Ok(Piece::Group(n)) } else { Err(format!("replacement: no group {n}")) };
    let mut chars = source.chars().peekable();
    while let Some(c) = chars.next() {
        if c != '\\' {
            put(&mut out, c);
            continue;
        }
        match chars.next() {
            Some('\\') => put(&mut out, '\\'),
            Some('n') => put(&mut out, '\n'),
            Some('t') => put(&mut out, '\t'),
            Some(d @ '1'..='9') => {
                let mut n = d as usize - '0' as usize;
                if let Some(e) = chars.next_if(char::is_ascii_digit) {
                    n = n * 10 + e as usize - '0' as usize;
                }
                out.push(group(n)?);
            }
            Some('g') if chars.next_if_eq(&'<').is_some() => {
                let name: String = chars.by_ref().take_while(|&c| c != '>').collect();
                let n = name.parse().ok().or_else(|| re.group_named(&name)).ok_or_else(|| format!("replacement: no group {name}"))?;
                out.push(group(n)?);
            }
            other => return Err(format!("replacement: bad escape \\{}", other.map_or(String::new(), String::from))),
        }
    }
    Ok(out)
}

fn failed(status: Status, error: String, projects: Vec<Version>) -> Plan {
    Plan {
        contract: CONTRACT.into(), status, error: Some(error), plan_id: String::new(), projects, surfaces: Vec::new(), rows: Vec::new(),
        skipped: Vec::new(), skipped_by_reason: BTreeMap::new(),
    }
}

fn identify(surfaces: &[Surface], rows: &[PlanRow]) -> String {
    format!("{:016x}", xxhash_rust::xxh3::xxh3_64(&serde_json::to_vec(&(surfaces, rows)).unwrap()))
}

pub fn plan(index: &Index, glossary: &Glossary, ask: &ReplaceAsk, cancel: Option<&AtomicBool>) -> Plan {
    let mut query = crate::query::Query::new(ask.find.clone());
    (query.scope, query.expect) = (ask.scope.clone(), ask.expect.clone());
    let projects = exec::versions(index, &query);
    let invalid = |why: &str| failed(Status::Invalid, why.into(), projects.clone());
    if let Some(v) = projects.iter().find(|v| v.state != crate::query::State::Current) {
        return failed(Status::Stale, format!("the index does not show what the host holds of {}", v.project_id), projects);
    }
    if ask.expect.is_empty() {
        return invalid("a replacement names the revision of every project it may change");
    }
    let regex = match &ask.find {
        Node::Text(t) if t.text.is_empty() => return invalid("nothing to find"),
        Node::Text(_) => None,
        Node::Regex { pattern, case_sensitive, any_script } => {
            let source: String = if *any_script { pattern.chars().map(same_length).collect() } else { pattern.clone() };
            match Re::new(&source, *case_sensitive).map_err(|e| match e { Stop::Invalid(e) => e, Stop::Cancelled => "cancelled".into() })
                .and_then(|re| template(&ask.replacement, &re).map(|t| (re, t, *any_script))) {
                Ok(regex) => Some(regex),
                Err(e) => return invalid(&e),
            }
        }
        _ => return invalid("only text and regular expressions can be replaced"),
    };
    // Only what the host vouched for: a project it did not name is out of reach.
    let mut scope = ask.scope.clone();
    let named: Vec<String> = ask.expect.iter().map(|e| e.project_id.clone()).collect();
    scope.projects = Some(scope.projects.map_or(named.clone(), |l| l.into_iter().filter(|p| named.contains(p)).collect()));
    let hits = match exec::hits_of(index, glossary, &ask.find, &scope, cancel) {
        Ok(hits) => hits,
        Err(Stop::Cancelled) => return failed(Status::Cancelled, "cancelled".into(), projects),
        Err(Stop::Invalid(e)) => return invalid(&e),
    };
    if hits.len() > MOST_PLACES {
        return invalid(&format!("{} places; narrow the search or the range", hits.len()));
    }
    let to = |h: &Hit, text: &str| -> String {
        let Some((re, pieces, any_script)) = &regex else { return ask.replacement.clone() };
        let shown: String = if *any_script { text.chars().map(same_length).collect() } else { text.into() };
        let (at, _) = byte_range(&shown, h.from, h.to);
        let groups = re.groups(&shown, at).unwrap_or_default();
        pieces.iter().map(|p| match p {
            Piece::Text(t) => t.clone(),
            Piece::Group(n) => groups.get(*n).copied().flatten().map_or(String::new(), |(a, b)| {
                let from = shown[..a].chars().count() as u32;
                slice(text, from, from + shown[a..b].chars().count() as u32).into()
            }),
        }).collect()
    };
    let (mut surfaces, mut rows, mut skipped): (Vec<Surface>, Vec<PlanRow>, Vec<Skipped>) = Default::default();
    let mut numbers: std::collections::HashMap<(String, String), usize> = Default::default();
    for hits in hits.chunk_by(|a, b| a.doc == b.doc) {
        let doc = hits[0].doc;
        let (text, m) = (index.text(doc), &index.meta[doc as usize]);
        let project_id = &index.projects[index.attr(doc).project as usize].as_ref().unwrap().project_id;
        let mut skip = |h: &Hit, reason: Reason| skipped.push(Skipped {
            project_id: project_id.clone(), key: index.key(doc), start_ms: m.start, text: slice(text, h.from, h.to).into(), reason,
        });
        let marks = markup(text);
        let mut edits: Vec<Edit> = Vec::new();
        for h in hits {
            let reason = why(m.protect).or(h.rest.is_some().then_some(Reason::AcrossCaptions))
                .or(marks.iter().any(|&(a, b)| h.from < b && a < h.to).then_some(Reason::InsideMarkup));
            if let Some(reason) = reason {
                skip(h, reason);
                continue;
            }
            let (from, to) = (slice(text, h.from, h.to), to(h, text));
            if from == to {
                continue;
            }
            let at = *numbers.entry((from.into(), to.clone())).or_insert_with(|| {
                let blocked = glossary.is_blocked(from, &to);
                surfaces.push(Surface { text: from.into(), to, level: h.level, places: 0, captions: 0, selected: false, blocked });
                surfaces.len() - 1
            });
            surfaces[at].level = surfaces[at].level.min(h.level);
            edits.push(Edit { chars: [h.from, h.to], surface: at });
        }
        if edits.is_empty() {
            continue;
        }
        // With several places it depends on which of them are confirmed; `finish` looks again.
        if edits.len() == 1 && replaced(text, &edits, &surfaces).trim().is_empty() {
            hits.iter().for_each(|h| skip(h, Reason::WouldBeEmpty));
            continue;
        }
        let mut seen: Vec<usize> = edits.iter().map(|e| e.surface).collect();
        seen.iter().for_each(|&s| surfaces[s].places += 1);
        seen.sort_unstable();
        seen.dedup();
        seen.iter().for_each(|&s| surfaces[s].captions += 1);
        rows.push(PlanRow {
            project_id: project_id.clone(), key: index.key(doc), cue_id: index.cue_id(doc).into(), start_ms: m.start, end_ms: m.end, before: text.into(), edits,
        });
    }
    // Closest first, then the most frequent; what only occurs in captions that were skipped is not offered.
    let mut order: Vec<usize> = (0..surfaces.len()).filter(|&i| surfaces[i].places > 0).collect();
    order.sort_by_key(|&i| (surfaces[i].level, std::cmp::Reverse(surfaces[i].places), i));
    let mut place = vec![usize::MAX; surfaces.len()];
    order.iter().enumerate().for_each(|(new, &old)| place[old] = new);
    rows.iter_mut().flat_map(|r| &mut r.edits).for_each(|e| e.surface = place[e.surface]);
    let surfaces: Vec<Surface> = order.iter().map(|&i| {
        let s = surfaces[i].clone();
        Surface { selected: s.level.literal() && !s.blocked, ..s }
    }).collect();
    let mut skipped_by_reason = BTreeMap::new();
    skipped.iter().for_each(|s| *skipped_by_reason.entry(s.reason).or_default() += 1);
    Plan { contract: CONTRACT.into(), status: Status::Ok, error: None, plan_id: identify(&surfaces, &rows), projects, surfaces, rows, skipped, skipped_by_reason }
}

fn replaced(text: &str, edits: &[Edit], surfaces: &[Surface]) -> String {
    let (mut out, mut done) = (String::with_capacity(text.len()), 0);
    for e in edits {
        out.push_str(slice(text, done, e.chars[0]));
        out.push_str(&surfaces[e.surface].to);
        done = e.chars[1];
    }
    out + &text[byte_range(text, done, done).0..]
}

/// What a person agreed to.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Confirm {
    pub plan_id: String,
    /// The words that may change, exactly as `surfaces` showed them. Words that are not listed stay.
    pub surfaces: Vec<String>,
    /// Places the person took out.
    #[serde(default)]
    pub except: Vec<Except>,
    /// Change what can be changed even when some captions moved on since the plan. Off, one of them stops everything.
    #[serde(default)]
    pub partial: bool,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Except {
    pub project_id: String,
    pub key: String,
    /// First character of one place; without it the whole caption.
    #[serde(default)]
    pub from: Option<u32>,
}

/// A text as the project holds it at this moment.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Current {
    pub text: String,
    #[serde(default)]
    pub protect: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Value {
    pub project_id: String,
    pub key: String,
    pub cue_id: String,
    pub before: String,
    pub after: String,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Finished {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    /// New texts for the host to write, each with the text it replaces.
    pub values: Vec<Value>,
    pub places: usize,
    pub refused: Vec<Skipped>,
}

/// New texts for what was confirmed, checked against the texts the project holds now.
pub fn finish(plan: &Plan, confirm: &Confirm, mut current: impl FnMut(&str, &str) -> Option<Current>) -> Finished {
    let fail = |error: String| Finished { error: Some(error), ..Default::default() };
    if plan.status != Status::Ok || plan.plan_id != identify(&plan.surfaces, &plan.rows) || plan.plan_id != confirm.plan_id {
        return fail("the confirmation belongs to another plan".into());
    }
    if let Some(unknown) = confirm.surfaces.iter().find(|s| plan.surfaces.iter().all(|p| p.text != **s)) {
        return fail(format!("the plan does not contain {unknown:?}"));
    }
    let mut out = Finished::default();
    let mut changed = false;
    for row in &plan.rows {
        let taken_out = |from: u32| confirm.except.iter().any(|x| x.project_id == row.project_id && x.key == row.key && x.from.is_none_or(|f| f == from));
        let edits: Vec<Edit> = row.edits.iter().filter(|e| confirm.surfaces.contains(&plan.surfaces[e.surface].text) && !taken_out(e.chars[0])).cloned().collect();
        if edits.is_empty() {
            continue;
        }
        let mut refuse = |reason| out.refused.push(Skipped { project_id: row.project_id.clone(), key: row.key.clone(), start_ms: row.start_ms, text: row.before.clone(), reason });
        let Some(now) = current(&row.project_id, &row.key) else {
            changed = true;
            refuse(Reason::Missing);
            continue;
        };
        if now.text != row.before {
            changed = true;
            refuse(Reason::Changed);
            continue;
        }
        match protect::of(&now.protect) {
            Ok(0) => {}
            // Locked since the plan was made; an unknown reason to leave it alone is still one.
            Ok(flags) => { refuse(why(flags).unwrap()); continue }
            Err(_) => { refuse(Reason::Special); continue }
        }
        let after = replaced(&row.before, &edits, &plan.surfaces);
        if after.trim().is_empty() {
            refuse(Reason::WouldBeEmpty);
            continue;
        }
        out.places += edits.len();
        out.values.push(Value { project_id: row.project_id.clone(), key: row.key.clone(), cue_id: row.cue_id.clone(), before: row.before.clone(), after });
    }
    if changed && !confirm.partial {
        (out.values, out.places) = (Vec::new(), 0);
        out.error = Some("captions changed since the plan was made; nothing was changed".into());
    }
    out
}
