//! Readings of Chinese characters and how close two syllables sound.

use crate::fold::tables;
use std::collections::HashMap;
use std::sync::OnceLock;

/// A syllable number, without its tone.
pub type Syl = u16;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Reading {
    pub syl: Syl,
    pub tone: u8,
    /// At least a tenth of the character's use. 的 is "di" only in a few words.
    pub common: bool,
}

/// How far apart two syllables are.
pub const SAME: u8 = 0;
/// z/zh c/ch s/sh n/l an/ang en/eng in/ing: one difference, or two.
pub const NEAR_MAX: u8 = 2;
/// Related initials with the same final, or the same initial with a final that shares its main vowel.
pub const CONFUSED: u8 = 4;
/// The same initial and another final, or an unrelated initial and the same final.
pub const HALF: u8 = 6;
pub const FAR: u8 = 9;

pub struct Pinyin {
    pub names: Vec<String>,
    ids: HashMap<String, Syl>,
    /// Up to five readings per BMP character: `offsets[c]..offsets[c + 1]` in `rows`.
    offsets: Vec<u32>,
    rows: Vec<Reading>,
    /// Syllables that differ only by [`NEAR_MAX`] differences share a class, numbered from 1.
    class: Vec<u16>,
    pub classes: usize,
    cost: Vec<u8>,
    /// Classes holding a syllable at most [`CONFUSED`] away.
    confused: Vec<Vec<u16>>,
}

pub fn pinyin() -> &'static Pinyin {
    static P: OnceLock<Pinyin> = OnceLock::new();
    P.get_or_init(Pinyin::load)
}

fn split(s: &str) -> (&str, &str) {
    let cut = if s.starts_with("zh") || s.starts_with("ch") || s.starts_with("sh") { 2 } else { usize::from(!"aeiouv".contains(&s[..1])) };
    s.split_at(cut)
}

/// The final as it sounds: ju -> v, yan -> ian, wen -> uen.
fn sound(initial: &str, rest: &str) -> (String, String) {
    let (i, f) = match initial {
        "y" => ("", match rest {
            "u" | "ue" | "uan" | "un" => rest.replacen('u', "v", 1),
            "i" | "in" | "ing" => rest.to_string(),
            "ou" => "iou".into(),
            _ => format!("i{rest}"),
        }),
        "w" => ("", if rest == "u" { "u".into() } else { format!("u{rest}") }),
        "j" | "q" | "x" if rest.starts_with('u') => (initial, rest.replacen('u', "v", 1)),
        _ => (initial, match rest { "iu" => "iou".into(), "ui" => "uei".into(), "un" => "uen".into(), _ => rest.to_string() }),
    };
    (i.to_string(), f)
}

fn near_initial(i: &str) -> &str {
    match i { "zh" => "z", "ch" => "c", "sh" => "s", "n" => "l", _ => i }
}

fn near_final(f: &str) -> String {
    match f {
        "ang" | "iang" | "uang" | "eng" | "ing" | "ueng" => f[..f.len() - 1].to_string(),
        "uen" => "uen".into(),
        _ => f.to_string(),
    }
}

/// Initials a recognizer trades: the same place of articulation, or f/h and l/r.
fn related_initials(a: &str, b: &str) -> bool {
    const GROUPS: [&[&str]; 10] = [&["b", "p", "m", "f"], &["d", "t"], &["g", "k", "h"], &["j", "q", "x"], &["z", "c", "s"], &["f", "h"],
        &["l", "r"], &["j", "z"], &["q", "c"], &["x", "s"]];
    let (a, b) = (near_initial(a), near_initial(b));
    GROUPS.iter().any(|g| g.contains(&a) && g.contains(&b)) || a.is_empty() || b.is_empty()
}

/// Finals with the same main vowel or the same ending: ong/ou, ao/o, an/en, ian/ie.
fn related_finals(a: &str, b: &str) -> bool {
    const GROUPS: [&[&str]; 9] = [&["a", "ia", "ua", "an", "ian", "uan", "ai", "uai", "ao"], &["o", "uo", "ao", "ou", "ong", "e", "u"],
        &["e", "en", "ie", "ei", "uen", "ve"], &["i", "in", "ie", "ei", "v", "vn"], &["ong", "iong", "en", "ou", "uen", "uan"],
        &["iou", "ou", "iao", "iong", "io"], &["uei", "ei", "ui", "i"], &["an", "en", "ian", "in", "van", "vn", "uan", "uen"], &["ao", "iao", "a", "ou"]];
    let (a, b) = (near_final(a), near_final(b));
    a == b || GROUPS.iter().any(|g| g.contains(&a.as_str()) && g.contains(&b.as_str()))
}

impl Pinyin {
    fn load() -> Pinyin {
        let mut ids: HashMap<String, Syl> = HashMap::new();
        let mut names = Vec::new();
        let mut own: Vec<Vec<Reading>> = vec![Vec::new(); 0x10000];
        for line in include_str!("../data/pinyin.txt").lines() {
            let Some((head, chars)) = line.split_once(' ') else { continue };
            let (name, tone) = head.split_at(head.len() - 1);
            let syl = *ids.entry(name.to_string()).or_insert_with(|| {
                names.push(name.to_string());
                (names.len() - 1) as Syl
            });
            let tone = tone.parse().unwrap_or(0);
            let mut chars = chars.chars().peekable();
            while let Some(c) = chars.next() {
                let common = chars.next_if_eq(&'*').is_some();
                if (c as u32) < 0x10000 {
                    own[c as usize].push(Reading { syl, tone, common });
                }
            }
        }
        for row in &mut own {
            row.sort_by_key(|r| !r.common);
        }
        // A form the dictionary lacks is read as the others of its group are.
        let (mut offsets, mut rows) = (Vec::with_capacity(0x10001), Vec::new());
        for code in 0..0x10000usize {
            offsets.push(rows.len() as u32);
            let from = rows.len();
            let key = char::from_u32(code as u32).map_or(code, |c| if !own[code].is_empty() || !crate::fold::is_han(code as u32) { code } else { tables().one(c) as usize });
            for reading in own[code].iter().chain(if key != code && key < 0x10000 { own[key].iter() } else { [].iter() }) {
                if rows.len() - from < 5 && !rows[from..].iter().any(|r: &Reading| r.syl == reading.syl) {
                    rows.push(*reading);
                }
            }
        }
        offsets.push(rows.len() as u32);

        let parts: Vec<(String, String)> = names.iter().map(|n| { let (i, f) = split(n); sound(i, f) }).collect();
        let mut seen: HashMap<(String, String), u16> = HashMap::new();
        let class: Vec<u16> = parts.iter().map(|(i, f)| {
            let next = seen.len() as u16 + 1;
            *seen.entry((near_initial(i).to_string(), near_final(f))).or_insert(next)
        }).collect();
        let n = names.len();
        let mut cost = vec![FAR; n * n];
        let mut confused = vec![Vec::new(); n];
        for a in 0..n {
            for b in 0..n {
                let ((ia, fa), (ib, fb)) = (&parts[a], &parts[b]);
                let c = if a == b { SAME } else if class[a] == class[b] { u8::from(ia != ib) + u8::from(fa != fb) }
                    else {
                        let (same_i, same_f) = (near_initial(ia) == near_initial(ib), near_final(fa) == near_final(fb));
                        if same_f && related_initials(ia, ib) { 3 } else if same_i && related_finals(fa, fb) { 4 }
                        else if same_i || same_f { HALF } else { FAR }
                    };
                cost[a * n + b] = c;
                if c <= CONFUSED {
                    confused[a].push(class[b]);
                }
            }
            confused[a].sort_unstable();
            confused[a].dedup();
        }
        Pinyin { names, ids, offsets, rows, class, classes: seen.len(), cost, confused }
    }

    /// Readings of a raw character, the common ones first; empty when it has none.
    #[inline]
    pub fn readings(&self, c: char) -> &[Reading] {
        let code = c as usize;
        if code >= 0x10000 {
            return &[];
        }
        &self.rows[self.offsets[code] as usize..self.offsets[code + 1] as usize]
    }

    #[inline]
    pub fn class(&self, s: Syl) -> u16 {
        self.class[s as usize]
    }

    #[inline]
    pub fn cost(&self, a: Syl, b: Syl) -> u8 {
        self.cost[a as usize * self.names.len() + b as usize]
    }

    pub fn confused(&self, s: Syl) -> &[u16] {
        &self.confused[s as usize]
    }

    pub fn id(&self, name: &str) -> Option<Syl> {
        self.ids.get(name).copied()
    }

    pub fn starting_with(&self, prefix: &str) -> Vec<Syl> {
        (0..self.names.len()).filter(|&i| self.names[i].starts_with(prefix)).map(|i| i as Syl).collect()
    }
}

/// One typed piece of pinyin.
#[derive(Clone, PartialEq, Eq, Debug)]
pub enum Piece {
    Full(Syl),
    /// The start of a syllable still being typed.
    Begun(String),
    /// Only the first letter(s): the j of jn.
    Initial(String),
}

/// The ways to read letters as pinyin: every split into whole syllables (the last may be unfinished), otherwise the
/// split with the fewest lone initials; and, for up to eight letters, one initial per letter.
pub fn spell(letters: &str) -> Vec<Vec<Piece>> {
    let p = pinyin();
    let letters = letters.replace("lue", "lve").replace("nue", "nve").replace('ü', "v");
    if letters.is_empty() || letters.len() > 48 || !letters.bytes().all(|b| b.is_ascii_lowercase()) {
        return Vec::new();
    }
    fn walk(p: &Pinyin, rest: &str, loose: usize, now: &mut Vec<Piece>, out: &mut Vec<Vec<Piece>>) {
        if out.len() >= 16 {
            return;
        }
        if rest.is_empty() {
            out.push(now.clone());
            return;
        }
        for size in (1..=rest.len().min(6)).rev() {
            if let Some(id) = p.id(&rest[..size]) {
                now.push(Piece::Full(id));
                walk(p, &rest[size..], loose, now, out);
                now.pop();
            }
        }
        if !now.is_empty() && rest.len() < 6 && p.id(rest).is_none() && p.names.iter().any(|n| n.starts_with(rest)) {
            now.push(Piece::Begun(rest.to_string()));
            out.push(now.clone());
            now.pop();
        }
        if loose > 0 {
            for size in [2, 1] {
                if rest.len() >= size && (size == 1 && !rest.starts_with(['i', 'u', 'v']) || size == 2 && matches!(&rest[..2], "zh" | "ch" | "sh")) {
                    now.push(Piece::Initial(rest[..size].to_string()));
                    walk(p, &rest[size..], loose - 1, now, out);
                    now.pop();
                }
            }
        }
    }
    let mut out = Vec::new();
    for loose in 0..=2 {
        walk(p, &letters, loose, &mut Vec::new(), &mut out);
        if !out.is_empty() {
            break;
        }
    }
    if (2..=8).contains(&letters.len()) && !letters.contains(['i', 'u', 'v']) {
        let row: Vec<Piece> = letters.chars().map(|c| Piece::Initial(c.to_string())).collect();
        if !out.contains(&row) {
            out.push(row);
        }
    }
    out
}
