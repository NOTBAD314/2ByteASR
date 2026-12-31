//! Stateless command compiler. All inputs are borrowed from the pinned document.
use super::Stamp;
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::collections::HashSet;
const INST: &[&str] = &["studio_state", "caption_timeline", "instances"];
const MAN: &[&str] = &["studio_state", "manual_caption_text"];
const QA: &[&str] = &["studio_state", "cue_statuses"];
const TR: &[&str] = &["generation_metadata", "translations"];
const REC: &[&str] = &["generation_metadata", "translation_records", "records"];
fn field<'a>(root: &'a Value, path: &[&str]) -> &'a Value {
    path.iter().fold(root, |r, k| &r[*k])
}
fn number(v: &Value) -> Result<i64> {
    v.as_i64().context("expected time")
}
fn string(v: &Value) -> Result<&str> {
    v.as_str().context("expected string")
}
fn at(w: &Value, key: &str) -> Result<usize> {
    Ok(w[key]
        .as_u64()
        .context("missing character position")?
        .try_into()?)
}
fn interval(r: &Value) -> Result<(i64, i64)> {
    let (a, b) = (number(&r["start_ms"])?, number(&r["end_ms"])?);
    ensure!(a >= 0 && b > a, "invalid interval");
    Ok((a, b))
}
fn chars(t: &str, lo: usize, hi: usize) -> String {
    t.chars().skip(lo).take(hi - lo).collect()
}

/// 'state' is a borrowed root or a sparse projection containing the addressed
/// entries and their real parent containers. Ranks are file ranks, never view ranks.
pub struct Selection<'a> {
    pub stamp: &'a Stamp,
    pub state: &'a Value,
    pub rows: Vec<(usize, &'a Value)>,
}
pub struct Part<'a> {
    pub id: &'a str,
    pub until: usize,
    pub start: i64,
    pub end: i64,
    pub translation: Option<&'a str>,
}
pub enum Action<'a> {
    Word {
        word_id: &'a str,
        text: &'a str,
    },
    Replace {
        from: &'a str,
        to: &'a str,
    },
    Shift(i64),
    Translation(&'a str),
    /// Split, join and cross-row transfers share a lossless character partition.
    Partition(&'a [Part<'a>]),
}
struct Delta<'a> {
    state: &'a Value,
    records: Vec<Value>,
    created: HashSet<Vec<&'static str>>,
}
impl Delta<'_> {
    fn side(&mut self, path: &'static [&'static str], id: &str, new: Option<Value>) -> Result<()> {
        let old = field(self.state, path).get(id);
        if old == new.as_ref() {
            return Ok(());
        }
        let mut parent = self.state;
        for i in 0..path.len() {
            let prefix = &path[..=i];
            if let Some(v) = parent.get(path[i]) {
                ensure!(v.is_object(), "invalid map");
                parent = v;
            } else {
                if self.created.insert(prefix.to_vec()) {
                    self.records.push(json!([prefix, [], [{}]]));
                }
                parent = &Value::Null;
            }
        }
        let mut key = path.to_vec();
        key.push(id);
        self.records.push(json!([
            key,
            old.into_iter().collect::<Vec<_>>(),
            new.into_iter().collect::<Vec<_>>()
        ]));
        Ok(())
    }
    fn translation(&mut self, id: &str, text: Option<&str>, source: &str) -> Result<()> {
        self.side(TR, id, text.map(Value::from))?;
        if let Some(record) = field(self.state, REC).get(id) {
            ensure!(record.is_object(), "bad translation record");
            self.side(
                REC,
                id,
                text.map(|t| {
                    let mut r = record.clone();
                    r["text"] = json!(t);
                    r["source"] = json!(source);
                    r
                }),
            )?;
        }
        Ok(())
    }
}
fn shift(v: &Value, d: i64) -> Result<Value> {
    let t = number(v)?.checked_add(d).context("time overflow")?;
    Ok(json!(t))
}
fn move_receipt(mut r: Value, a: i64, b: i64, d: i64) -> Result<Value> {
    ensure!(r.is_object(), "invalid receipt");
    r["display_interval"] = json!([a, b]);
    if let Some(ws) = r.get_mut("words") {
        for w in ws.as_array_mut().context("bad words")? {
            for k in ["start_ms", "end_ms"] {
                w[k] = shift(&w[k], d)?;
            }
        }
    }
    for k in ["word_clock_offset_ms", "evidence_clock_offset_ms"] {
        if r.get(k).is_some() || k == "word_clock_offset_ms" {
            r[k] = shift(r.get(k).unwrap_or(&json!(0)), d)?;
        }
    }
    Ok(r)
}
fn measured(r: &Value, t: &str) -> Result<Vec<Value>> {
    if r.is_null() {
        return Ok(vec![]);
    }
    ensure!(
        r.is_object() && r.get("text").is_none_or(|s| s == t),
        "unaligned receipt"
    );
    let mut end = 0;
    let mut result = vec![];
    if let Some(ws) = r.get("words") {
        for w in ws.as_array().context("bad words")? {
            let (x, y) = (at(w, "char_start")?, at(w, "char_end")?);
            ensure!(
                x >= end && y > x && y <= t.chars().count() && w["text"] == chars(t, x, y),
                "ambiguous word alignment"
            );
            interval(w)?;
            result.push(w.clone());
            end = y;
        }
    }
    Ok(result)
}
fn rebase(mut r: Value, text: &str, a: i64, b: i64, words: Vec<Value>) -> Value {
    let complete = words
        .iter()
        .filter_map(|w| w["text"].as_str())
        .collect::<String>()
        == text;
    if !complete {
        if r.get("needs_review").is_none() {
            r["needs_review"] = json!("word_crosses_deleted_boundary");
        }
        for k in ["word_alignment", "word_base_alignment"] {
            if r[k] == "exact_token_text" {
                r.as_object_mut().unwrap().remove(k);
            }
        }
    }
    r["text"] = json!(text);
    r["display_interval"] = json!([a, b]);
    r["word_base_interval"] = json!([a, b]);
    r["words"] = json!(words);
    r["word_base_words"] = json!(words);
    r["word_clock_offset_ms"] = json!(0);
    r
}
impl Selection<'_> {
    pub fn plan(&self, target: &str, action: Action) -> Result<Value> {
        ensure!(
            !self.rows.is_empty() && !target.is_empty() && target != self.stamp.head,
            "invalid edge"
        );
        let mut ids = HashSet::new();
        let mut ranks = HashSet::new();
        let mut targets = vec![];
        for &(rank, row) in &self.rows {
            let id = string(&row["id"])?;
            ensure!(
                !id.is_empty() && ids.insert(id) && ranks.insert(rank),
                "duplicate target"
            );
            interval(row)?;
            ensure!(
                matches!(action, Action::Translation(_))
                    || self.state["studio_state"]["term_word_overrides"]
                        .get(id)
                        .is_none(),
                "requires term override adapter"
            );
            string(&row["text"])?;
            targets.push(json!(["cues", rank, id]));
        }
        let mut d = Delta {
            state: self.state,
            records: vec![],
            created: HashSet::new(),
        };
        if let Action::Partition(parts) = action {
            self.partition(parts, &mut d)?;
        } else {
            for &(rank, row) in &self.rows {
                let id = string(&row["id"])?;
                let text = string(&row["text"])?;
                let r = &field(self.state, INST)[id];
                match action {
                    Action::Shift(by) => {
                        if by == 0 {
                            continue;
                        }
                        let a = shift(&row["start_ms"], by)?;
                        let b = shift(&row["end_ms"], by)?;
                        ensure!(number(&a)? >= 0, "negative start");
                        for (k, v) in [("start_ms", &a), ("end_ms", &b)] {
                            d.records.push(json!([["cues", rank, k], [row[k]], [v]]));
                        }
                        if !r.is_null() {
                            d.side(
                                INST,
                                id,
                                Some(move_receipt(r.clone(), number(&a)?, number(&b)?, by)?),
                            )?;
                        }
                    }
                    Action::Translation(t) => {
                        ensure!(self.rows.len() == 1, "select one translation");
                        d.translation(id, Some(t), text)?;
                    }
                    Action::Replace { .. } | Action::Word { .. } => {
                        if let Action::Replace { from, .. } = action {
                            ensure!(!from.is_empty(), "empty needle");
                            if !text.contains(from) {
                                continue;
                            }
                        }
                        ensure!(
                            row["appearance_override"].get("text_marks").is_none(),
                            "requires marked-text adapter"
                        );
                        let mut words = measured(r, text)?;
                        let spans: Vec<(usize, usize, &str)> = match action {
                            Action::Replace { from, to } => {
                                ensure!(!from.is_empty(), "empty needle");
                                text.match_indices(from)
                                    .map(|(i, _)| {
                                        let x = text[..i].chars().count();
                                        (x, x + from.chars().count(), to)
                                    })
                                    .collect()
                            }
                            Action::Word { word_id, text: to } => {
                                ensure!(
                                    self.rows.len() == 1 && !word_id.is_empty(),
                                    "select a single word"
                                );
                                let mut found = words
                                    .iter()
                                    .filter(|w| w["id"] == word_id || w["word_id"] == word_id);
                                let w = found.next().context("unknown word")?;
                                ensure!(found.next().is_none(), "duplicate word");
                                vec![(at(w, "char_start")?, at(w, "char_end")?, to)]
                            }
                            _ => unreachable!(),
                        };
                        let mut value: Vec<_> = text.chars().collect();
                        for (x, y, to) in spans.into_iter().rev() {
                            let n = to.chars().count();
                            value.splice(x..y, to.chars());
                            for w in &mut words {
                                let (i, j) = (at(w, "char_start")?, at(w, "char_end")?);
                                if i >= y {
                                    w["char_start"] = json!(i - y + x + n);
                                    w["char_end"] = json!(j - y + x + n);
                                } else if j > x {
                                    if i <= x && j >= y {
                                        let end = j - (y - x) + n;
                                        w["char_end"] = json!(end);
                                        w["text"] = json!(value[i..end].iter().collect::<String>());
                                    } else {
                                        w["char_end"] = json!(i);
                                    }
                                }
                            }
                            words.retain(|w| w["char_start"] != w["char_end"]);
                        }
                        let new: String = value.iter().collect();
                        if new == text {
                            continue;
                        }
                        ensure!(!new.is_empty(), "empty caption");
                        d.records
                            .push(json!([["cues", rank, "text"], [text], [new]]));
                        d.side(MAN, id, Some(json!(new)))?;
                        if !r.is_null() {
                            let (a, b) = interval(row)?;
                            d.side(INST, id, Some(rebase(r.clone(), &new, a, b, words)))?;
                        }
                        if field(self.state, TR).get(id).is_some()
                            || field(self.state, REC).get(id).is_some()
                            || !r.is_null()
                        {
                            d.side(QA, id, Some(json!("issue")))?;
                        }
                    }
                    Action::Partition(_) => unreachable!(),
                }
            }
        }
        ensure!(!d.records.is_empty(), "unchanged");
        Ok(
            json!({"op":"studio_edit","revision":self.stamp.revision,"parent":self.stamp.head,"target":target,"targets":targets,"delta":d.records}),
        )
    }
    fn partition(&self, parts: &[Part], d: &mut Delta) -> Result<()> {
        ensure!(!parts.is_empty(), "missing partition");
        let first = self.rows[0].0;
        let mut text = String::new();
        let mut words = vec![];
        let mut old = vec![];
        let mut refs = vec![];
        let mut translated = false;
        let mut receipts = vec![];
        let mut word_ids = HashSet::new();
        for (n, &(rank, row)) in self.rows.iter().enumerate() {
            ensure!(
                first.checked_add(n) == Some(rank),
                "noncontiguous file ranks"
            );
            let id = string(&row["id"])?;
            let t = string(&row["text"])?;
            for k in [
                "speaker_id",
                "style_id",
                "appearance_override",
                "transform",
                "effect_id",
                "base_preset_id",
                "raw_ass_override",
            ] {
                ensure!(
                    row[k] == self.rows[0].1[k],
                    "incompatible caption properties"
                );
            }
            ensure!(
                row["appearance_override"].get("text_marks").is_none(),
                "requires marked-text adapter"
            );
            if let Some(e) = row.get("evidence_refs") {
                for v in e.as_array().context("bad evidence")? {
                    if !refs.contains(v) {
                        refs.push(v.clone());
                    }
                }
            }
            let r = &field(self.state, INST)[id];
            receipts.push(r);
            let offset = text.chars().count();
            for mut w in measured(r, t)? {
                if let Some(key) = w
                    .get("word_id")
                    .or_else(|| w.get("id"))
                    .and_then(Value::as_str)
                {
                    ensure!(word_ids.insert(key.to_owned()), "duplicate word ID");
                }
                for k in ["char_start", "char_end"] {
                    w[k] = json!(at(&w, k)? + offset);
                }
                words.push(w);
            }
            translated |=
                field(self.state, TR).get(id).is_some() || field(self.state, REC).get(id).is_some();
            old.push(row);
            text.push_str(t);
        }
        let mut next = vec![];
        let mut used = HashSet::new();
        let mut pos = 0;
        for p in parts {
            ensure!(
                !p.id.is_empty()
                    && used.insert(p.id)
                    && p.until > pos
                    && p.until <= text.chars().count()
                    && p.start >= 0
                    && p.start < p.end,
                "bad partition"
            );
            ensure!(
                !translated || p.translation.is_some(),
                "explicit translations required"
            );
            let src = old.iter().position(|r| r["id"] == p.id);
            if src.is_none() {
                for m in [INST, MAN, QA, TR, REC] {
                    ensure!(
                        field(self.state, m).get(p.id).is_none(),
                        "occupied side entry"
                    );
                }
            }
            let mut row = old[src.unwrap_or(0)].clone();
            let t = chars(&text, pos, p.until);
            row["id"] = json!(p.id);
            row["text"] = json!(t);
            row["start_ms"] = json!(p.start);
            row["end_ms"] = json!(p.end);
            if !refs.is_empty() {
                row["evidence_refs"] = json!(refs);
            }
            let mut kept = vec![];
            for w in &words {
                let (x, y) = (at(w, "char_start")?, at(w, "char_end")?);
                if x >= pos && y <= p.until {
                    let (a, b) = interval(w)?;
                    if a >= p.start && b <= p.end {
                        let mut w = w.clone();
                        w["char_start"] = json!(x - pos);
                        w["char_end"] = json!(y - pos);
                        kept.push(w);
                    }
                }
            }
            if let Some(r) = receipts
                .get(src.unwrap_or(0))
                .filter(|r| !r.is_null())
                .or_else(|| receipts.iter().find(|r| !r.is_null()))
            {
                let mut r = rebase((*r).clone(), &t, p.start, p.end, kept);
                if receipts
                    .iter()
                    .any(|other| other["evidence_clock_offset_ms"] != r["evidence_clock_offset_ms"])
                {
                    r.as_object_mut()
                        .unwrap()
                        .remove("evidence_clock_offset_ms");
                }
                d.side(INST, p.id, Some(r))?;
            }
            d.side(MAN, p.id, Some(json!(t)))?;
            d.side(QA, p.id, Some(json!("issue")))?;
            if p.translation.is_some() {
                d.translation(p.id, p.translation, &t)?;
            }
            next.push(row);
            pos = p.until;
        }
        ensure!(pos == text.chars().count(), "partition drops text");
        for row in &old {
            let id = string(&row["id"])?;
            if !used.contains(id) {
                for path in [INST, MAN, QA, TR, REC] {
                    d.side(path, id, None)?;
                }
            }
        }
        d.records.push(json!([["cues"], old, next, first]));
        Ok(())
    }
}
