//! Text as the index sees it: one folded unit per character that carries meaning.
//!
//! Folding joins width (Ａ/A), case, 简/繁/variant shapes, Latin accents and katakana/hiragana. Everything
//! else (blanks, punctuation, symbols) is a *gap*: skipped, but remembered. Folding works character by
//! character, so the units of a piece of text are always a piece of the units of the whole text, and every
//! unit knows the raw character it came from.

use std::collections::HashMap;
use std::sync::OnceLock;
use unicode_normalization::{UnicodeNormalization, char::is_combining_mark};

/// A folded character code. 0 is never a unit.
pub type Unit = u32;

const EXPAND: u32 = 1 << 31;
pub const DAKUTEN: u32 = 0x3099;
pub const HANDAKUTEN: u32 = 0x309A;

/// Signs that mean something: 50% is not 50, and C++ is not C.
const SIGNS: &str = "%‰+#@=$€£¥°";

pub struct Tables {
    bmp: Vec<u32>,
    expand: Vec<Box<[Unit]>>,
    group: HashMap<char, char>,
}

pub fn tables() -> &'static Tables {
    static T: OnceLock<Tables> = OnceLock::new();
    T.get_or_init(Tables::load)
}

impl Tables {
    fn load() -> Tables {
        let mut group = HashMap::new();
        for line in include_str!("../data/fold.txt").lines() {
            let mut chars = line.chars();
            if let Some(key) = chars.next() {
                group.insert(key, key);
                group.extend(chars.map(|c| (c, key)));
            }
        }
        let mut t = Tables { bmp: vec![0; 0x10000], expand: Vec::new(), group };
        for code in 0..0x10000u32 {
            let Some(c) = char::from_u32(code) else { continue };
            let units = t.compute(c);
            t.bmp[code as usize] = match units.len() {
                0 => 0,
                1 => units[0],
                _ => {
                    t.expand.push(units.into_boxed_slice());
                    EXPAND | (t.expand.len() - 1) as u32
                }
            };
        }
        t
    }

    fn compute(&self, c: char) -> Vec<Unit> {
        let code = c as u32;
        if c.is_whitespace() || c.is_control() || is_combining_mark(c) && code != DAKUTEN && code != HANDAKUTEN {
            return Vec::new();
        }
        let parts: Vec<char> = if (0xAC00..=0xD7A3).contains(&code) || (0xBC..=0xBE).contains(&code) || (0x2150..=0x215F).contains(&code) {
            vec![c] // a Hangul syllable stays whole; ½ is not 12
        } else {
            let open: Vec<char> = c.nfkd().collect();
            if open[0].is_ascii_alphanumeric() {
                open.into_iter().filter(char::is_ascii_alphanumeric).collect()
            } else if is_kana(open[0] as u32) {
                open
            } else {
                c.nfkc().collect()
            }
        };
        let mut units = Vec::new();
        for part in parts {
            for low in part.to_lowercase() {
                let mut low = *self.group.get(&low).unwrap_or(&low);
                if ('\u{30A1}'..='\u{30F6}').contains(&low) {
                    low = char::from_u32(low as u32 - 0x60).unwrap();
                }
                match low {
                    'ß' => units.extend(['s' as u32; 2]),
                    'ı' => units.push('i' as u32),
                    _ if low.is_alphanumeric() || low as u32 == DAKUTEN || low as u32 == HANDAKUTEN || SIGNS.contains(low) => units.push(low as u32),
                    _ => {}
                }
            }
        }
        units
    }

    /// Calls `f` with each unit of `c`; nothing for a gap character.
    #[inline]
    pub fn units(&self, c: char, mut f: impl FnMut(Unit)) {
        let code = c as u32;
        if code < 0x10000 {
            let v = self.bmp[code as usize];
            if v & EXPAND == 0 {
                if v != 0 {
                    f(v)
                }
            } else {
                for &u in self.expand[(v & !EXPAND) as usize].iter() {
                    f(u)
                }
            }
        } else {
            for u in self.compute(c) {
                f(u)
            }
        }
    }

    /// The single unit of `c`, or 0.
    pub fn one(&self, c: char) -> Unit {
        let mut found = 0;
        self.units(c, |u| found = if found == 0 { u } else { found });
        found
    }

    /// Whether `c` is skipped when folded text is compared.
    pub fn is_gap(&self, c: char) -> bool {
        self.one(c) == 0
    }
}

pub fn is_han(u: u32) -> bool {
    matches!(u, 0x3400..=0x4DBF | 0x4E00..=0x9FFF | 0xF900..=0xFAFF | 0x20000..=0x323AF | 0x3007)
}

pub fn is_kana(u: u32) -> bool {
    matches!(u, 0x3041..=0x30FF | 0x31F0..=0x31FF | 0xFF66..=0xFF9F)
}

/// Written with blanks between words, so a blank there means something: "hel[lo w]orld" is not "low".
pub fn is_spaced(u: u32) -> bool {
    u < 0x2E80 || (0xAC00..=0xD7A3).contains(&u)
}

pub fn is_ascii_alnum(u: u32) -> bool {
    u < 128 && (u as u8).is_ascii_alphanumeric()
}

/// The folded units of one text, each with the raw character it came from.
#[derive(Default, Clone, Debug)]
pub struct Stream {
    pub units: Vec<Unit>,
    /// Index of the raw character (code points, like a Python string index).
    pub at: Vec<u32>,
    pub raw: Vec<char>,
    /// Something was skipped between the previous unit and this one.
    pub gap: Vec<bool>,
    /// It was more than blanks.
    pub mark: Vec<bool>,
}

impl Stream {
    pub fn of(text: &str) -> Stream {
        let mut s = Stream::default();
        s.fill(text);
        s
    }

    pub fn clear(&mut self) {
        self.units.clear();
        self.at.clear();
        self.raw.clear();
        self.gap.clear();
        self.mark.clear();
    }

    pub fn fill(&mut self, text: &str) {
        self.clear();
        self.append(text, 0);
    }

    /// Adds `text` after what is there; its characters count from `base`.
    pub fn append(&mut self, text: &str, base: u32) {
        let t = tables();
        let (mut skipped, mut marked) = (false, false);
        for (index, c) in text.chars().enumerate() {
            let before = self.units.len();
            t.units(c, |u| {
                self.gap.push(skipped);
                self.mark.push(marked);
                self.units.push(u);
                self.at.push(base + index as u32);
                self.raw.push(c);
                (skipped, marked) = (false, false);
            });
            if self.units.len() == before && !is_combining_mark(c) {
                skipped = true;
                marked |= !c.is_whitespace();
            }
        }
    }

    pub fn len(&self) -> usize {
        self.units.len()
    }

    pub fn is_empty(&self) -> bool {
        self.units.is_empty()
    }

    /// A match may run over the gap before unit `i`.
    #[inline]
    pub fn joins(&self, i: usize, asked: bool) -> bool {
        !self.gap[i] || asked || !(is_spaced(self.units[i]) && is_spaced(self.units[i - 1]))
    }

    /// Unit `i` is not the tail of a kana the match would cut in half.
    #[inline]
    pub fn whole_at(&self, i: usize) -> bool {
        i >= self.units.len() || !matches!(self.units[i], DAKUTEN | HANDAKUTEN)
    }

    /// Where the raw characters of units `from..to` begin and end.
    pub fn chars(&self, from: usize, to: usize) -> (u32, u32) {
        (self.at[from], self.at[to - 1] + 1)
    }
}

/// `end` moved past combining marks and variation selectors that belong to the character before it.
pub fn whole_end(text: &str, end: u32) -> u32 {
    let extra = text.chars().skip(end as usize)
        .take_while(|&c| is_combining_mark(c) || matches!(c as u32, 0xFE00..=0xFE0F | 0xE0100..=0xE01EF)).count();
    end + extra as u32
}

/// `text` folded, gaps left out.
pub fn fold(text: &str) -> String {
    Stream::of(text).units.iter().filter_map(|&u| char::from_u32(u)).collect()
}

/// Byte range of a character range.
pub fn byte_range(text: &str, start: u32, end: u32) -> (usize, usize) {
    let mut iter = text.char_indices().map(|(at, _)| at).chain(std::iter::once(text.len()));
    let a = iter.nth(start as usize).unwrap_or(text.len());
    let b = if end > start { iter.nth((end - start - 1) as usize).unwrap_or(text.len()) } else { a };
    (a, b)
}

pub fn slice(text: &str, start: u32, end: u32) -> &str {
    let (a, b) = byte_range(text, start, end);
    &text[a..b]
}

pub fn utf16_range(text: &str, start: u32, end: u32) -> (u32, u32) {
    let (mut a, mut b, mut at) = (0, 0, 0);
    for (index, c) in text.chars().enumerate() {
        if index as u32 == start {
            a = at;
        }
        if index as u32 == end {
            b = at;
        }
        at += c.len_utf16() as u32;
    }
    let count = text.chars().count() as u32;
    (if start >= count { at } else { a }, if end >= count { at } else { b })
}
