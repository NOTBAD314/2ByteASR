//! Captions and their timed words.

use crate::state::*;
use crate::{no, unpredicted, Ids, Res};
use std::collections::{BTreeSet, HashSet};
use std::sync::Arc;
use tl_contract::{Id, Ms, RejectCode::*, Word, SPACED};
use unicode_segmentation::UnicodeSegmentation;

pub fn shifted(c: &Caption, by: Ms) -> Caption {
    let mut c = c.clone();
    c.cue.start_ms += by;
    c.cue.end_ms += by;
    for w in &mut c.cue.words {
        w.start_ms += by;
        w.end_ms += by;
    }
    for w in &mut c.heard {
        *w = (w.0 + by, w.1 + by);
    }
    c
}

pub fn shift(s: &mut State, cues: &[Id], by: Ms) {
    let names: HashSet<&Id> = cues.iter().collect();
    for c in s.captions.iter_mut().filter(|c| names.contains(&c.cue.id)) {
        *c = Arc::new(shifted(c, by));
    }
}

/// `quiet`: speakers whose captions are locked or do not follow a ripple.
pub fn remove_time(s: &mut State, a: Ms, b: Ms, quiet: &BTreeSet<Id>, ids: &mut Ids) {
    let mut out = Vec::new();
    for c in &s.captions {
        if quiet.contains(&c.cue.speaker_id) || c.cue.end_ms <= a {
            out.push(c.clone());
        } else if c.cue.start_ms >= b {
            out.push(Arc::new(shifted(c, a - b)));
        } else if c.cue.start_ms < a || c.cue.end_ms > b {
            out.extend(survivors(c, a, b, ids).into_iter().map(Arc::new));
        }
    }
    s.captions = out;
}

/// A caption that is partly inside the removed time. Only words that lie
/// wholly outside it survive; a word is never divided. When no word is left,
/// or the words were never timed, the text is kept once in the time that
/// remains and carries no word times.
fn survivors(c: &Caption, a: Ms, b: Ms, ids: &mut Ids) -> Vec<Caption> {
    let (cue, all) = (&c.cue, c.cue.words.len());
    let chars: Vec<char> = cue.text.chars().collect();
    let mut out: Vec<Caption> = Vec::new();
    let earlier: Vec<usize> = (0..all).filter(|&i| cue.words[i].end_ms <= a).collect();
    let later: Vec<usize> = (0..all).filter(|&i| cue.words[i].start_ms >= b).collect();
    for (group, by) in [(earlier, 0), (later, a - b)] {
        let (Some(&first), Some(&last)) = (group.first(), group.last()) else { continue };
        let from = if first == 0 { 0 } else { cue.words[first].char_start };
        let to = if last == all - 1 { chars.len() } else { cue.words[last].char_end };
        let start = cue.start_ms.max(cue.words[first].start_ms) + by;
        let end = cue.end_ms.min(cue.words[last].end_ms) + by;
        if end <= start {
            continue;
        }
        let mut piece = c.clone();
        piece.heard.clear();
        if !out.is_empty() {
            piece.cue.id = ids.next();
            piece.manual_by_descent = cue.manual_text;
        }
        piece.cue.text = chars[from..to].iter().collect();
        (piece.cue.start_ms, piece.cue.end_ms) = (start, end);
        piece.cue.words = group.iter().map(|&i| {
            let w = &cue.words[i];
            Word { char_start: w.char_start - from, char_end: w.char_end - from, start_ms: w.start_ms + by, end_ms: w.end_ms + by, ..w.clone() }
        }).collect();
        piece.replaced = group.iter().enumerate().filter(|(_, i)| c.replaced.contains(i)).map(|(k, _)| k).collect();
        out.push(piece);
    }
    if let [first, second] = &mut out[..] {
        divide_translation(first, second);
    }
    if out.is_empty() {
        let mut piece = c.clone();
        piece.cue.start_ms = cue.start_ms.min(a);
        piece.cue.end_ms = if cue.end_ms > b { cue.end_ms - (b - a) } else { a };
        piece.cue.words.clear();
        piece.replaced.clear();
        piece.heard.clear();
        if piece.cue.end_ms > piece.cue.start_ms {
            out.push(piece);
        }
    }
    out
}

/// Spaces and punctuation take no time of their own.
fn is_silent(c: char) -> bool {
    use unicode_general_category::{get_general_category, GeneralCategory::*};
    c.is_whitespace() || matches!(get_general_category(c), ConnectorPunctuation | DashPunctuation | OpenPunctuation | ClosePunctuation
        | InitialPunctuation | FinalPunctuation | OtherPunctuation | SpaceSeparator | LineSeparator | ParagraphSeparator)
}

/// Is everything that is spoken inside a timed word?
fn all_timed(c: &tl_contract::Cue) -> bool {
    c.text.chars().enumerate().all(|(i, x)| is_silent(x) || c.words.iter().any(|w| w.char_start <= i && i < w.char_end))
}

/// One space between words, none before closing punctuation or after an
/// opening bracket. Returns the text and, for each old character, its place.
fn tidy(text: &str) -> (String, Vec<usize>) {
    let chars: Vec<char> = text.chars().collect();
    let closing = |c: char| ",.!?;:%)]}…".contains(c);
    let (mut out, mut place): (Vec<char>, Vec<usize>) = (Vec::new(), Vec::new());
    for (i, &c) in chars.iter().enumerate() {
        place.push(out.len());
        if !c.is_whitespace() {
            out.push(c);
            continue;
        }
        let next = chars[i..].iter().find(|x| !x.is_whitespace());
        let useful = next.is_some_and(|&n| !closing(n)) && out.last().is_some_and(|&l| l != ' ' && !"([{".contains(l));
        if useful {
            out.push(' ');
        }
    }
    (out.into_iter().collect(), place)
}

/// The translation is divided together with the text, by an estimate. This
/// model does not estimate: like a translation of one word, all of it stays
/// with the first part and the second one waits for its own.
fn divide_translation(first: &mut Caption, second: &mut Caption) {
    if first.cue.translation.is_empty() && first.estimated.is_none() {
        return;
    }
    let from = first.estimated.clone().unwrap_or_else(|| Estimated { from: bare(&first.cue.translation), manual: first.cue.manual_translation });
    second.cleared = false;
    second.cue.translation.clear();
    second.cue.manual_translation = false;
    (first.estimated, second.estimated) = (Some(from.clone()), Some(from));
}

fn bare(text: &str) -> String {
    text.chars().filter(|c| !c.is_whitespace()).collect()
}

fn open(s: &State, id: &Id, locked: &BTreeSet<Id>) -> Res<Arc<Caption>> {
    match s.caption(id) {
        None => no(NotFound, "no such caption"),
        Some(c) if locked.contains(&c.cue.speaker_id) => no(Locked, "the caption lane is locked"),
        Some(c) => Ok(c.clone()),
    }
}

fn replace(s: &mut State, id: &Id, new: impl IntoIterator<Item = Caption>) {
    let k = s.captions.iter().position(|c| c.cue.id == *id).unwrap();
    s.captions.splice(k..=k, new.into_iter().map(Arc::new));
}

pub fn split(s: &mut State, id: &Id, at: Ms, chars: usize, locked: &BTreeSet<Id>, ids: &mut Ids) -> Res<()> {
    let c = open(s, id, locked)?;
    if at <= c.cue.start_ms || at >= c.cue.end_ms {
        return no(Boundary, "the cut must be inside the caption");
    }
    let text: Vec<char> = c.cue.text.chars().collect();
    if chars == 0 || chars >= text.len() {
        return no(Range, "both halves need text");
    }
    let (left, right): (String, String) = (text[..chars].iter().collect(), text[chars..].iter().collect());
    if left.trim().is_empty() || right.trim().is_empty() {
        return no(Range, "both halves need text");
    }
    if !c.cue.text.grapheme_indices(true).any(|(i, _)| i == left.len()) {
        return no(Invalid, "the cut would take one character apart");
    }
    // A word cut in two has no known time in either half, and a half whose
    // words leave out something that is spoken keeps none.
    let whole = c.cue.words.iter().all(|w| w.char_end <= chars || w.char_start >= chars);
    let (mut l, mut r) = ((*c).clone(), (*c).clone());
    l.cue.end_ms = at;
    l.cue.text = text[..chars].iter().collect();
    r.cue.id = ids.next();
    r.manual_by_descent = c.cue.manual_text;
    r.cue.start_ms = at;
    r.cue.text = text[chars..].iter().collect();
    let cut = c.cue.words.iter().filter(|w| w.char_end <= chars).count();
    l.cue.words = if whole { c.cue.words[..cut].to_vec() } else { Vec::new() };
    r.cue.words = if whole { c.cue.words[cut..].to_vec() } else { Vec::new() };
    for w in &mut r.cue.words {
        w.char_start -= chars;
        w.char_end -= chars;
    }
    l.replaced = c.replaced.iter().copied().filter(|&i| whole && i < cut).collect();
    r.replaced = c.replaced.iter().filter(|&&i| whole && i >= cut).map(|i| i - cut).collect();
    for half in [&mut l, &mut r] {
        half.heard.clear();
        if !all_timed(&half.cue) {
            half.cue.words.clear();
            half.replaced.clear();
        }
    }
    divide_translation(&mut l, &mut r);
    replace(s, id, [l, r]);
    Ok(())
}

pub fn merge(s: &mut State, names: &[Id], locked: &BTreeSet<Id>) -> Res<()> {
    let names: BTreeSet<&Id> = names.iter().collect();
    let mut parts = Vec::new();
    for id in &names {
        parts.push(open(s, id, locked)?);
    }
    if parts.len() < 2 {
        return no(Invalid, "two captions are needed");
    }
    parts.sort_by_key(|c| (c.cue.start_ms, c.cue.end_ms));
    if parts.windows(2).any(|w| (w[0].cue.start_ms, w[0].cue.end_ms) == (w[1].cue.start_ms, w[1].cue.end_ms)) {
        return unpredicted("captions with equal times are joined in order of identity");
    }
    let mut m = (*parts[0]).clone();
    m.cue.end_ms = parts.iter().map(|c| c.cue.end_ms).max().unwrap();
    // Languages that write spaces keep exactly one between two words.
    let between = if SPACED.contains(&s.language.as_str()) { " " } else { "" };
    let joined = parts.iter().map(|c| c.cue.text.as_str()).collect::<Vec<_>>().join(between);
    let (text, place) = if between.is_empty() { (joined.clone(), (0..joined.chars().count()).collect()) } else { tidy(&joined) };
    m.cue.text = text;
    m.manual_by_descent = parts.iter().any(|c| c.cue.manual_text) && (!m.cue.manual_text || m.manual_by_descent);
    m.cue.manual_text = parts.iter().any(|c| c.cue.manual_text);
    m.cue.words.clear();
    m.replaced.clear();
    m.heard.clear();
    let (mut at, timed) = (0, parts.iter().all(|c| all_timed(&c.cue)));
    for c in &parts {
        if timed {
            let shift = m.cue.words.len();
            m.replaced.extend(c.replaced.iter().map(|i| i + shift));
            m.cue.words.extend(c.cue.words.iter().map(|w| Word { char_start: place[w.char_start + at], char_end: place[w.char_end + at - 1] + 1, ..w.clone() }));
        }
        at += c.cue.text.chars().count() + between.len();
    }
    if m.cue.words.windows(2).any(|w| w[1].start_ms < w[0].start_ms) {
        return unpredicted("the joined words would run backwards");
    }
    m.cue.translation = parts.iter().map(|c| c.cue.translation.as_str()).filter(|t| !t.is_empty()).collect::<Vec<_>>().join(" ");
    // One part that a person translated, or cleared, makes the whole a person's.
    let decided = parts.iter().any(|c| c.cue.manual_translation || c.cleared);
    m.cue.manual_translation = decided && !m.cue.translation.is_empty();
    m.cleared = decided && m.cue.translation.is_empty();
    // Joined from nothing it is still a record: taking it away again may count as an edit.
    m.estimated = Some(Estimated {
        from: parts.iter().map(|c| c.estimated.as_ref().map_or_else(|| bare(&c.cue.translation), |e| e.from.clone())).collect(),
        manual: decided || parts.iter().any(|c| c.estimated.as_ref().is_some_and(|e| e.manual)),
    });
    let first = parts[0].cue.id.clone();
    s.captions.retain(|c| c.cue.id == first || !names.contains(&c.cue.id));
    replace(s, &first, [m]);
    Ok(())
}

pub fn delete(s: &mut State, names: &[Id], locked: &BTreeSet<Id>) -> Res<()> {
    for id in names {
        open(s, id, locked)?;
    }
    if names.is_empty() {
        return no(Nothing, "no caption named");
    }
    s.captions.retain(|c| !names.contains(&c.cue.id));
    Ok(())
}

pub fn edit_word(s: &mut State, id: &Id, word: usize, text: &str, locked: &BTreeSet<Id>) -> Res<()> {
    let c = open(s, id, locked)?;
    if word >= c.cue.words.len() {
        return no(NotFound, "no such word");
    }
    if text.trim().is_empty() {
        return no(Range, "a word needs text");
    }
    let mut c = (*c).clone();
    put_word(&mut c, word, text);
    c.cue.manual_text = true;
    c.manual_by_descent = false;
    replace(s, id, [c]);
    Ok(())
}

/// The new text stands in the time of the old word; the other words keep theirs.
pub fn put_word(c: &mut Caption, word: usize, text: &str) {
    if c.heard.is_empty() {
        c.heard = c.cue.words.iter().map(|w| (w.start_ms, w.end_ms)).collect();
    }
    let chars: Vec<char> = c.cue.text.chars().collect();
    let (lo, hi) = (c.cue.words[word].char_start, c.cue.words[word].char_end);
    let new = text.chars().count();
    c.cue.text = chars[..lo].iter().collect::<String>() + text + &chars[hi..].iter().collect::<String>();
    c.cue.words[word].text = text.to_string();
    c.cue.words[word].char_end = lo + new;
    for w in &mut c.cue.words[word + 1..] {
        w.char_start = w.char_start + new - (hi - lo);
        w.char_end = w.char_end + new - (hi - lo);
    }
    c.replaced.insert(word);
}

pub fn set_interval(s: &mut State, id: &Id, start: Ms, end: Ms, speaker: &Id, locked: &BTreeSet<Id>) -> Res<()> {
    let c = open(s, id, locked)?;
    if locked.contains(speaker) {
        return no(Locked, "the target caption lane is locked");
    }
    if start < 0 || end - start < 50 {
        return no(Range, "a caption lasts at least 50 ms");
    }
    let by = start - c.cue.start_ms;
    // Moving takes the words along; pulling an edge leaves them where they were spoken.
    let mut c = if end - start == c.cue.end_ms - c.cue.start_ms { shifted(&c, by) } else { (*c).clone() };
    (c.cue.start_ms, c.cue.end_ms) = (start, end);
    c.cue.speaker_id = speaker.clone();
    replace(s, id, [c]);
    Ok(())
}
