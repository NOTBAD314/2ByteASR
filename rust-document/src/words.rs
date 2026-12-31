//! A cut through a caption whose words were measured. Whole words stay on their side of the
//! cut and carry their text along; a word the cut goes through leaves with it.
use crate::{Row, history::json_heap};
use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::sync::Arc;

impl Row {
    /// The caption this one was derived from. Its status is kept under that name.
    pub(crate) fn source_id(&self) -> &str {
        self.id.split('#').next().unwrap_or(&self.id)
    }

    pub(crate) fn needs_a_look(&self) -> bool {
        self.caption_words.as_ref().is_some_and(|own| own.review)
    }
}

const CLOCK: &str = "evidence_clock_offset_ms";

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct Measured {
    // Where the caption began when this was written. A later move shifts every clock by the rest.
    start: i64,
    receipt: Value,
    pub review: bool,
    // A person's wording from before the cut. The cut takes words away, not that wording.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub said: Option<String>,
}

fn add(value: &Value, by: i64) -> Result<i64> {
    value
        .as_i64()
        .and_then(|n| n.checked_add(by))
        .context("invalid or overflowing caption clock")
}

fn moved(words: &[Value], by: i64) -> Result<Vec<Value>> {
    let mut words = words.to_vec();
    for word in &mut words {
        for name in ["start_ms", "end_ms"] {
            word[name] = json!(add(&word[name], by)?);
        }
    }
    Ok(words)
}

impl Measured {
    pub fn heap(&self) -> usize {
        size_of::<Self>() + json_heap(&self.receipt) + self.said.as_ref().map_or(0, String::capacity)
    }

    pub fn has_receipt(&self) -> bool {
        !self.receipt.is_null()
    }

    pub fn receipt(&self, start: i64, end: i64) -> Result<Value> {
        let mut receipt = self.receipt.clone();
        let by = start - self.start;
        if by != 0 && !receipt.is_null() {
            let words = receipt["words"].as_array().context("missing words")?;
            let words = json!(moved(words, by)?);
            // As for every caption that moves: the base stays, the way since is noted beside it.
            receipt["display_interval"] = json!([start, end]);
            receipt["word_clock_offset_ms"] = json!(add(&receipt["word_clock_offset_ms"], by)?);
            receipt["words"] = words;
            if receipt.get(CLOCK).is_some() {
                receipt[CLOCK] = json!(add(&receipt[CLOCK], by)?);
            }
        }
        Ok(receipt)
    }
}

/// `clock`: how far the evidence moved, or none where one clock no longer fits.
fn piece(
    row: &Row,
    held: &Value,
    (start, end): (i64, i64),
    words: Vec<Value>,
    basis: &Value,
    review: Option<String>,
    clock: Option<i64>,
) -> Result<Row> {
    let mut receipt = if held.is_null() { json!({}) } else { held.clone() };
    ensure!(receipt.is_object(), "invalid caption receipt");
    let mut next = row.clone();
    next.start = start;
    next.end = end;
    next.caption_trim_ms = 0;
    next.caption_cuts = None;
    let words = Value::Array(words);
    receipt["text"] = json!(next.text);
    receipt["display_interval"] = json!([start, end]);
    receipt["word_base_interval"] = json!([start, end]);
    receipt["word_base_words"] = words.clone();
    receipt["words"] = words;
    receipt["word_alignment"] = basis.clone();
    receipt["word_base_alignment"] = basis.clone();
    receipt["word_clock_offset_ms"] = json!(0);
    match clock {
        Some(by) if receipt.get(CLOCK).is_some() => {
            receipt[CLOCK] = json!(add(&receipt[CLOCK], by)?);
        }
        Some(_) => (),
        None => {
            receipt.as_object_mut().unwrap().remove(CLOCK);
        }
    }
    let review = review.map(|note| receipt["needs_review"] = json!(note)).is_some();
    next.caption_words = Some(Arc::new(Measured {
        start,
        receipt,
        review: review || row.caption_words.as_ref().is_some_and(|own| own.review),
        said: row.caption_words.as_ref().and_then(|own| own.said.clone()),
    }));
    Ok(next)
}

/// Captions of a cut the editor worked out itself, with the id of each new one: their words come from
/// the recording's evidence, a person rewrote them, or they give way to a neighbour. The writer takes
/// them after its own checks: this is the caption the editor saw, the text is what was there and in
/// that order, nothing reaches into time that is not the caption's, and what is new says so.
pub(crate) fn settled(
    row: &Row,
    plan: &Value,
    said: Option<String>,
    a: i64,
    b: i64,
) -> Result<Vec<(Option<String>, Row)>> {
    let by = a - b;
    ensure!(
        plan["was"] == json!([row.start, row.end, row.text]),
        "the caption changed since the cut was worked out"
    );
    ensure!(row.start < b, "a caption after the cut only moves");
    let crossed = row.end > a;
    ensure!(!(row.start >= a && row.end <= b), "the cut takes this caption away");
    // Where its end may come back to when it had given way to a caption that is cut.
    let own_end = row.extra["transform"]["display_handoff"]["base_display_interval_ms"][1].as_i64();
    let limit = if row.end > b { row.end + by } else { row.end.min(a) };
    let limit = limit.max(own_end.unwrap_or(limit));
    let pieces = plan["pieces"].as_array().context("missing caption pieces")?;
    ensure!((1..=2).contains(&pieces.len()), "invalid caption pieces");
    let mut rest = row.text.as_str();
    let mut from = if crossed { row.start.min(a) } else { row.start };
    let mut result = Vec::with_capacity(pieces.len());
    for (index, piece) in pieces.iter().enumerate() {
        let text = piece["text"].as_str().context("missing caption text")?;
        let start = piece["start_ms"].as_i64().context("missing caption start")?;
        let end = piece["end_ms"].as_i64().context("missing caption end")?;
        ensure!(!text.trim().is_empty(), "empty caption after a cut");
        ensure!(crossed || pieces.len() == 1 && text == row.text && start == row.start,
            "the cut does not reach this caption");
        let at = rest.find(text).context("a cut cannot write new words")?;
        rest = &rest[at + text.len()..];
        ensure!(from <= start && start < end && end <= limit, "caption outside its own time");
        from = end;
        let id = match (index, piece.get("id")) {
            (0, None) => None,
            (1, Some(id)) => {
                let id = id.as_str().context("invalid caption id")?;
                ensure!(id.starts_with(&format!("{}-part-", row.id)), "invalid id of a caption piece");
                Some(id.to_owned())
            }
            _ => anyhow::bail!("invalid caption pieces"),
        };
        let receipt = piece["receipt"].clone();
        ensure!(receipt.is_object() || receipt.is_null(), "invalid caption receipt");
        let own = receipt["text"].as_str().unwrap_or(text);
        let length = own.chars().count() as u64;
        let mut spoken = false;
        for word in receipt["words"].as_array().into_iter().flatten() {
            let (first, last) = (add(&word["start_ms"], 0)?, add(&word["end_ms"], 0)?);
            ensure!(first <= last, "invalid word times");
            let place = |name: &str| word[name].as_u64().context("invalid word place");
            let (from, to) = (place("char_start")?, place("char_end")?);
            ensure!(from <= to && to <= length, "word outside its caption");
            spoken = true;
        }
        ensure!(
            receipt.is_null() || receipt["words"].is_array() || receipt.get("words").is_none(),
            "invalid caption words"
        );
        let mut next = row.clone();
        text.clone_into(&mut next.text);
        next.start = start;
        next.end = end;
        next.manual_text = false;
        next.caption_trim_ms = 0;
        next.caption_cuts = None;
        if let Some(transform) = piece.get("transform") {
            ensure!(transform.is_object(), "invalid caption transform");
            Arc::make_mut(&mut next.extra)
                .as_object_mut()
                .context("invalid cue metadata")?
                .insert("transform".into(), transform.clone());
        }
        let review = piece["review"].as_bool().context("missing caption review")?;
        ensure!(!spoken || own == text || review, "the words belong to another text, and nobody is told");
        let before = row.caption_words.as_ref().filter(|_| index == 0);
        next.caption_words = Some(Arc::new(Measured {
            start,
            receipt,
            review: review || before.is_some_and(|own| own.review),
            said: said.clone().filter(|_| index == 0),
        }));
        result.push((id, next));
    }
    Ok(result)
}

fn slice(text: &str, from: usize, to: usize) -> String {
    text.chars().skip(from).take(to.saturating_sub(from)).collect()
}

/// What stays of `row` when [a,b) is removed: one piece, or two when the cut leaves words on both
/// sides. `unmeasured` names the captions without word times, with the reason; those keep their
/// whole text, for a person to look at.
pub(crate) fn cut(row: &Row, held: Value, unmeasured: &Value, a: i64, b: i64) -> Result<Vec<Row>> {
    let by = a - b;
    let mut basis = unmeasured.get(&row.id).cloned();
    if basis.is_none() {
        let words = held["words"]
            .as_array()
            .filter(|w| !w.is_empty())
            .context("caption words are not known")?;
        ensure!(held["text"] == row.text.as_str(), "caption words belong to another text");
        let length = row.text.chars().count();
        let time = |w: &Value, name: &str| w[name].as_i64().context("invalid word");
        let spot = |w: &Value, name: &str| -> Result<usize> {
            let at = usize::try_from(w[name].as_u64().context("invalid word")?)?;
            ensure!(at <= length, "word outside caption");
            Ok(at)
        };
        let (mut left, mut right) = (0, words.len());
        let mut crossed = false;
        for (i, word) in words.iter().enumerate() {
            let (start, end) = (time(word, "start_ms")?, time(word, "end_ms")?);
            if end <= a {
                ensure!(left == i, "words out of order");
                left = i + 1;
            } else if start >= b {
                right = right.min(i);
            } else {
                ensure!(right == words.len(), "words out of order");
                crossed = true;
            }
        }
        let note = || crossed.then(|| "word_crosses_deleted_boundary".to_owned());
        let mut pieces = Vec::new();
        for (range, shift) in [(0..left, 0), (right..words.len(), by)] {
            if range.is_empty() {
                continue;
            }
            let kept = &words[range.clone()];
            let (first, last) = (&kept[0], &kept[kept.len() - 1]);
            let from = if range.start == 0 { 0 } else { spot(first, "char_start")? };
            let to = if range.end == words.len() { length } else { spot(last, "char_end")? };
            let start = row.start.max(time(first, "start_ms")?) + shift;
            let end = row.end.min(time(last, "end_ms")?) + shift;
            let text = slice(&row.text, from, to);
            if end <= start || text.trim().is_empty() {
                continue;
            }
            let mut rows = moved(kept, shift)?;
            for word in &mut rows {
                for name in ["char_start", "char_end"] {
                    word[name] = json!(add(&word[name], 0)? - from as i64);
                }
            }
            let mut part = row.clone();
            part.text = text;
            if !pieces.is_empty() {
                part.caption_words = None; // a new caption: an earlier remark was made of the first
            }
            let basis = held.get("word_alignment").cloned();
            let basis = basis.unwrap_or_else(|| json!("exact_token_text"));
            pieces.push(piece(&part, &held, (start, end), rows, &basis, note(), Some(shift))?);
        }
        if !pieces.is_empty() {
            return Ok(pieces);
        }
        basis = Some(json!("no_complete_surviving_token"));
    }
    let basis = basis.unwrap();
    let reason = basis.as_str().context("invalid word state")?;
    let start = row.start.min(a);
    let end = if row.end > b { row.end + by } else { a };
    let clock = match (row.start < a, row.end > b) {
        (true, true) => None,
        (true, false) => Some(0),
        _ => Some(by),
    };
    let note = format!("ripple_boundary_requires_manual_text_review:{reason}");
    Ok(vec![piece(row, &held, (start, end), Vec::new(), &basis, Some(note), clock)?])
}
