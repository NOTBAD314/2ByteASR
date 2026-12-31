//! Read-only projection, ordered by the same (start, end, ID) as CaptionTree.
use super::{Document, Row};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::time::Instant;
use tubai_subtitles::scan::{Matcher, packed};

fn translation<'a>(banks: [&'a Value; 2], id: &str) -> (&'a str, bool) {
    let source = id.split_once('#').map(|(s, _)| s);
    // Display priority is instance, source, then their records. A hit in
    // the text bank never needs the larger per-caption record.
    for (n, bank) in banks.into_iter().enumerate() {
        if !bank.is_object() {
            continue;
        }
        for key in std::iter::once(id).chain(source) {
            let Some(value) = bank.get(key) else { continue };
            let field = if n == 0 { value } else { &value["text"] };
            if let Some(t) = field.as_str() {
                if !t.is_empty() {
                    return (t, false);
                }
            } else if !field.is_null() {
                return ("", true);
            }
        }
    }
    ("", false)
}

// Python casefold and Rust lowercase need not agree on arbitrary Unicode.
// Keep exceptional glyphs on the display path. CJK, emoji, joiners and
// variation selectors are caseless. The display tests exhaust the additional
// symbol ranges against the host casefold. Do not include circled letters.
fn uncommon_case(text: &str) -> bool {
    !text.is_ascii()
        && text.chars().any(|c| {
            !(c.is_ascii()
                || matches!(c as u32,
            0x3000..=0x30ff | 0x3400..=0x9fff | 0xac00..=0xd7a3 |
            0x200d | 0x2010..=0x2027 | 0x20e3 | 0x2300..=0x23ff | 0x2600..=0x27bf |
            0xfe0e..=0xfe0f | 0xff01..=0xff20 | 0xff3b..=0xff40 | 0xff5b..=0xff9f |
            0x1f1e6..=0x1f1ff | 0x1f300..=0x1faff))
        })
}

// Only for a casefolded display needle and known case-stable scripts.
// Anything outside the envelope still goes through the display verifier.
fn contains_token(field: &str, token: &str) -> bool {
    field.len() >= token.len() && (field.contains(token)
        || (token.bytes().any(|b| b.is_ascii_lowercase())
            && field.bytes().any(|b| b.is_ascii_uppercase())
            && field.to_ascii_lowercase().contains(token)))
}

fn expressive(c: char) -> bool {
    matches!(c, '?' | '!' | '？' | '！' | '‼' | '⁇' | '⁈' | '⁉')
}

pub(super) struct Query<'q> {
    mode: &'q str,
    term: &'q str,
    names: &'q serde_json::Map<String, Value>,
    matcher: Matcher,
    smart: bool,
    only: bool,
    display: bool,
    phrase: bool,
    sensitive: bool,
    pub offset: usize,
    imported: Option<&'q serde_json::Map<String, Value>>,
}

impl<'q> Query<'q> {
    pub fn parse(q: &'q Value) -> Result<Self> {
        let mode = q["layer"].as_str().context("missing layer")?;
        ensure!(
            matches!(
                mode,
                "original" | "translation" | "bilingual" | "speaker" | "pair"
            ),
            "invalid search field"
        );
        let smart = q["smart"] == true;
        let term = q["text"].as_str().context("missing text")?;
        let display = !smart && q["literal_display"] == true;
        Ok(Self {
            display,
            phrase: display && term.contains(' '),
            // Stripping an expressive mark may also strip its variation selector.
            sensitive: !display || term.chars().any(|c| {
                expressive(c) || c.is_whitespace() || matches!(c, '\u{fe0e}' | '\u{fe0f}')
            }),
            mode,
            term,
            smart,
            names: q["names"].as_object().context("missing speaker names")?,
            matcher: Matcher::new(term, smart)?,
            only: q["only"] == true,
            offset: q["offset"].as_u64().context("missing offset")?.try_into()?,
            imported: q["imported"].as_object(),
        })
    }

    /// The caller supplies a chronological walk at the requested rank. A
    /// missing row, wrong interval or truncated page invalidates the entire
    /// result; partial match bits can never escape to Qt.
    pub fn page<'a>(
        &self,
        doc: &Document,
        total: usize,
        ordered: impl Iterator<Item = (&'a str, i64, i64)>,
        head: &str,
        revision: usize,
        started: Instant,
    ) -> Result<Option<Value>> {
        let start = self.offset;
        ensure!(start <= total, "bad search offset");
        let size = (total - start).min(32768);
        let mut exceptional = Vec::new();
        let mut rows = ordered
            .map(|(key, a, b)| {
                doc.rows
                    .get(key)
                    .filter(|r| r.kind == "cue" && (r.start, r.end) == (a, b))
                    .map(|r| r.as_ref())
            })
            .peekable();
        let banks = doc.translation_banks();
        let mut hits = Vec::with_capacity(size);
        for i in 0..size {
            let Some(Some(row)) = rows.next() else {
                return Ok(None);
            };
            let next = if self.mode == "pair" && start + i + 1 < total {
                let Some(Some(r)) = rows.peek() else {
                    return Ok(None);
                };
                Some(*r)
            } else {
                None
            };
            let (hit, verify) = self.evaluate(banks, row, next);
            hits.push(hit);
            if verify {
                exceptional.push(i);
            }
        }
        let bits = packed(hits);
        Ok(Some(
            json!({"revision":revision,"head":head,"total":total,"offset":start,
            "size":size,"literal_display":self.display,"bits":bits,"verify":exceptional,"core_us":started.elapsed().as_micros()}),
        ))
    }

    fn evaluate(&self, banks: [&Value; 2], r: &Row, next: Option<&Row>) -> (bool, bool) {
        let name = self
            .names
            .get(&r.track)
            .and_then(Value::as_str)
            .unwrap_or(&r.track);
        let (tr, odd) = if matches!(self.mode, "translation" | "bilingual") {
            translation(banks, &r.id)
        } else {
            ("", false)
        };
        if !self.smart && !self.only && !matches!(self.mode, "pair" | "speaker") {
            // A raw match in either language is visible in bilingual mode.
            // In a single layer punctuation styling can remove marks and add
            // spaces. In original mode it never joins two non-space runs.
            let fields = match self.mode {
                "original" => [r.text.as_str(), "", &r.track, name],
                "translation" => [tr, "", &r.track, name],
                _ => [r.text.as_str(), tr, &r.track, name],
            };
            let check = odd
                || fields.iter().any(|v| uncommon_case(v))
                || (self.mode == "translation"
                    && self.imported.is_none_or(|t| t.contains_key(&r.track)));
            let marks = self.sensitive
                && (fields[0].contains(expressive) || fields[1].contains(expressive));
            // Field separators and punctuation stripping can introduce
            // spaces but not a missing word. Avoid allocating a joined
            // phrase on every miss. Unsupported case mappings stay checked.
            let plain_phrase = self.phrase && !check
                && !self.term.bytes().any(|b| b.is_ascii_uppercase());
            if plain_phrase && !self.term.split_whitespace()
                .all(|part| fields.iter().any(|f| contains_token(f, part))) {
                return (false, false);
            }
            let raw = self.matcher.matches(&fields);
            if self.phrase {
                if raw && (!marks || self.mode == "bilingual") {
                    return (true, check);
                }
                // Include the exact separators and duplicate raw/styled
                // fields from CueTableModel.matches_query. Missing tokens
                // cannot be introduced by stripping expressive punctuation.
                let joined = if self.mode == "bilingual" {
                    format!("{tr} {tr} {} {} {} {name}", r.text, r.text, r.track)
                } else {
                    format!("{} {} {name}", fields[0], r.track)
                };
                return (self.matcher.matches(&[&joined]), check || marks);
            }
            return (raw, check || marks);
        }
        let found = if self.only {
            self.matcher.matches(&[if self.mode == "translation" {
                tr
            } else {
                &r.text
            }])
        } else {
            match self.mode {
                "speaker" => self.matcher.matches(&[&r.track, name]),
                "pair" => next.is_some_and(|other| {
                    (1..self.term.len()).any(|k| {
                        self.term.is_char_boundary(k)
                            && r.text.ends_with(&self.term[..k])
                            && other.text.starts_with(&self.term[k..])
                    })
                }),
                "translation" => self.matcher.matches(&[tr, &r.track, name]),
                "bilingual" => self.matcher.matches(&[&r.text, tr, &r.track, name]),
                _ => self.matcher.matches(&[&r.text, &r.track, name]),
            }
        };
        (found, odd)
    }
}
