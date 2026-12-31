//! Streaming matcher over borrowed Studio rows. No second copy of the document.
use crate::Fold;
use anyhow::{Result, ensure};
use std::{borrow::Cow, sync::OnceLock};
static SCRIPT: OnceLock<Fold> = OnceLock::new();

pub struct Matcher {
    terms: Vec<String>,
    smart: bool,
    direct: bool,
}
fn simplified() -> Result<&'static Fold> {
    if let Some(f) = SCRIPT.get() {
        return Ok(f);
    }
    #[cfg(windows)]
    let fold = Fold::chinese()?;
    #[cfg(not(windows))]
    let fold = Fold::default();
    Ok(SCRIPT.get_or_init(|| fold))
}
fn normalize(s: &str, smart: bool) -> Cow<'_, str> {
    if !smart && !s.chars().any(char::is_uppercase) {
        return Cow::Borrowed(s);
    }
    if !smart && s.is_ascii() {
        return Cow::Owned(s.to_ascii_lowercase());
    }
    let lower = s.to_lowercase().replace('ß', "ss").replace('ς', "σ");
    if !smart {
        return Cow::Owned(lower);
    }
    let fold = SCRIPT.get().expect("initialized at query admission");
    Cow::Owned(
        lower
            .chars()
            .filter(|c| {
                !c.is_ascii_punctuation()
                    && !c.is_whitespace()
                    && !"。，！？、；：「」『』【】（）《》“”‘’…—·".contains(*c)
            })
            .map(|c| fold.0.get(&c).copied().unwrap_or(c))
            .collect(),
    )
}
impl Matcher {
    pub fn new(text: &str, smart: bool) -> Result<Self> {
        ensure!(
            !text.is_empty() && text.len() <= 4096,
            "invalid search length"
        );
        if smart {
            simplified()?;
        }
        let terms = if smart {
            text.split_whitespace()
                .map(|s| normalize(s, true).into_owned())
                .filter(|s| !s.is_empty())
                .collect()
        } else {
            vec![normalize(text, false).into_owned()]
        };
        // A literal containing only uncased CJK, digits or ASCII marks
        // cannot be created or destroyed by the lowercase transform.
        // In particular, never use this shortcut for combining marks.
        let direct = !smart && terms[0].chars().all(|c| {
            c.is_ascii() && !c.is_ascii_alphabetic()
                || matches!(c as u32, 0x3000..=0x30ff | 0x3400..=0x9fff | 0xac00..=0xd7a3)
        });
        Ok(Self { terms, smart, direct })
    }
    pub fn matches(&self, fields: &[&str]) -> bool {
        if self.terms.is_empty() {
            return false;
        }
        if self.direct {
            return fields.iter().any(|s| s.contains(&self.terms[0]));
        }
        if !self.smart {
            return fields
                .iter()
                .any(|s| normalize(s, false).contains(&self.terms[0]));
        }
        let normalized: Vec<_> = fields.iter().map(|s| normalize(s, true)).collect();
        self.terms
            .iter()
            .all(|t| normalized.iter().any(|s| s.contains(t)))
    }
}
/// Little-endian bits by chronological rank, encoded as ordinary hex bytes.
pub fn packed(bits: impl IntoIterator<Item = bool>) -> String {
    use std::fmt::Write;
    let mut out = String::new();
    let mut byte = 0;
    let mut n = 0;
    for bit in bits {
        byte |= u8::from(bit) << n;
        n += 1;
        if n == 8 {
            write!(out, "{byte:02x}").unwrap();
            n = 0;
            byte = 0;
        }
    }
    if n > 0 {
        write!(out, "{byte:02x}").unwrap();
    }
    out
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn literal_case_paths_match_the_reference() {
        for term in ["字", "第0003行", "テスト", "123", "！？", "İ", "\u{307}", "S01",
                     "eND", "點 A", "ñ", "ß", "σ", "⼤", "한글"] {
            let m = Matcher::new(term, false).unwrap();
            for body in ["字S01", "第0003行? ABC", "テスト 123", "enD 點 a", "İ",
                         "ßσ", "Ñ", "⼤", "한글"] {
                let expected = normalize(body, false).contains(normalize(term, false).as_ref());
                assert_eq!(m.matches(&[body]), expected, "{term} in {body}");
            }
        }
    }

    #[test]
    fn page_and_languages() {
        assert_eq!(
            packed([true, false, true, false, false, false, false, true, true]),
            "8501"
        );
        assert!(Matcher::new("hello", false).unwrap().matches(&["HELLO"]));
        assert!(
            Matcher::new("長句 Test", true)
                .unwrap()
                .matches(&["長，句", "TEST"])
        );
        assert!(!Matcher::new("a b", false).unwrap().matches(&["a", "b"]));
        assert!(!Matcher::new("！", true).unwrap().matches(&["任意"]));
    }
}
