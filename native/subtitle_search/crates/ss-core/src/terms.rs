//! Names that mean the same thing: a term, its other names, and the ways recognizers mishear it.
//!
//! Read only while a query is prepared. Changing the glossary never touches the index.

use crate::fold::{Stream, fold, is_han};
use crate::pinyin::{FAR, HALF, pinyin};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum NameKind {
    /// Another name people use: 猫又 and 猫宫又奈.
    Alias,
    /// What a recognizer writes instead: 底墨 for 迪莫.
    KnownError,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(untagged)]
pub enum AliasRow {
    Plain(String),
    Kind { text: String, kind: NameKind },
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct TermRow {
    pub canonical: String,
    #[serde(default)]
    pub aliases: Vec<AliasRow>,
    #[serde(default)]
    pub category: String,
    #[serde(default)]
    pub game: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct GlossaryRows {
    #[serde(default)]
    pub terms: Vec<TermRow>,
    /// Pairs a person ruled out: the first must never be turned into the second.
    #[serde(default)]
    pub blocked: Vec<(String, String)>,
}

#[derive(Clone, Debug)]
pub struct Name {
    pub text: String,
    pub folded: Vec<char>,
    pub kind: Option<NameKind>,
}

#[derive(Clone, Debug)]
pub struct Term {
    /// The canonical name first.
    pub names: Vec<Name>,
    pub categories: Vec<String>,
    pub game: String,
}

#[derive(Default)]
pub struct Glossary {
    pub terms: Vec<Term>,
    by_name: HashMap<Vec<char>, Vec<(u32, u32)>>,
    longest: usize,
    blocked: HashSet<(String, String)>,
}

/// One rewriting of a query: a name in it replaced by another name of the same term.
#[derive(Clone, Debug)]
pub struct Rewrite {
    pub text: String,
    pub kind: NameKind,
    pub term: String,
    pub name: String,
}

/// Whether two names sound alike character for character: then one is a mishearing, not another name.
fn misheard(a: &str, b: &str) -> bool {
    let (a, b) = (Stream::of(a), Stream::of(b));
    if a.len() != b.len() || a.is_empty() {
        return false;
    }
    let p = pinyin();
    (0..a.len()).all(|i| {
        a.units[i] == b.units[i] || is_han(a.units[i]) && is_han(b.units[i])
            && p.readings(a.raw[i]).iter().flat_map(|x| p.readings(b.raw[i]).iter().map(move |y| p.cost(x.syl, y.syl))).min().unwrap_or(FAR) <= HALF
    })
}

/// Whether a name is also a word people use all the time: 可爱 and 防御 are skills, but "很可爱" speaks of no skill.
pub fn is_everyday(name: &str) -> bool {
    static WORDS: OnceLock<HashSet<String>> = OnceLock::new();
    WORDS.get_or_init(|| include_str!("../data/everyday.txt").split_whitespace().map(fold).collect()).contains(&fold(name))
}

impl Glossary {
    pub fn new(rows: GlossaryRows) -> Glossary {
        let mut g = Glossary { blocked: rows.blocked.iter().map(|(a, b)| (fold(a), fold(b))).collect(), ..Default::default() };
        for row in rows.terms {
            let mut names = vec![Name { folded: fold(&row.canonical).chars().collect(), text: row.canonical.clone(), kind: None }];
            for alias in row.aliases {
                let (text, kind) = match alias {
                    AliasRow::Plain(text) => {
                        let kind = if misheard(&row.canonical, &text) { NameKind::KnownError } else { NameKind::Alias };
                        (text, kind)
                    }
                    AliasRow::Kind { text, kind } => (text, kind),
                };
                let folded: Vec<char> = fold(&text).chars().collect();
                if !folded.is_empty() && names.iter().all(|n| n.folded != folded) {
                    names.push(Name { text, folded, kind: Some(kind) });
                }
            }
            if names[0].folded.is_empty() {
                continue;
            }
            // One name from two lists, such as a spirit that a game's profile also knows mishearings of, is one term.
            let same = g.by_name.get(&names[0].folded).and_then(|l| l.iter().find(|&&(t, i)| i == 0 && g.terms[t as usize].game == row.game)).map(|l| l.0);
            if let Some(number) = same {
                let term = &mut g.terms[number as usize];
                if !row.category.is_empty() && !term.categories.contains(&row.category) {
                    term.categories.push(row.category);
                }
                for name in names.into_iter().skip(1) {
                    if term.names.iter().all(|n| n.folded != name.folded) {
                        g.longest = g.longest.max(name.folded.len());
                        g.by_name.entry(name.folded.clone()).or_default().push((number, term.names.len() as u32));
                        term.names.push(name);
                    }
                }
                continue;
            }
            let number = g.terms.len() as u32;
            for (i, name) in names.iter().enumerate() {
                g.longest = g.longest.max(name.folded.len());
                g.by_name.entry(name.folded.clone()).or_default().push((number, i as u32));
            }
            let categories = if row.category.is_empty() { Vec::new() } else { vec![row.category] };
            g.terms.push(Term { names, categories, game: row.game });
        }
        g
    }

    pub fn is_empty(&self) -> bool {
        self.terms.is_empty()
    }

    pub fn is_blocked(&self, from: &str, to: &str) -> bool {
        !self.blocked.is_empty() && self.blocked.contains(&(fold(from), fold(to)))
    }

    /// Terms named by exactly this text.
    pub fn named(&self, text: &str) -> impl Iterator<Item = &Term> {
        let folded: Vec<char> = fold(text).chars().collect();
        self.by_name.get(&folded).into_iter().flatten().map(|&(t, _)| &self.terms[t as usize])
    }

    pub fn categories(&self) -> HashSet<&str> {
        self.terms.iter().flat_map(|t| &t.categories).map(String::as_str).collect()
    }

    /// The query with a name in it replaced by each other name of its term. Longest names win: 零号安比 is not 安比.
    pub fn rewrites(&self, query: &str) -> Vec<Rewrite> {
        let folded: Vec<char> = fold(query).chars().collect();
        let mut out: Vec<Rewrite> = Vec::new();
        let mut covered = 0;
        for from in 0..folded.len() {
            for to in (from + 1..=folded.len().min(from + self.longest)).rev() {
                let Some(found) = self.by_name.get(&folded[from..to]) else { continue };
                // One character stands for a name only when it is the whole query: 本 is a person and also "this".
                if to <= covered || to - from == 1 && folded.len() > 1 {
                    continue;
                }
                covered = to;
                for &(t, own) in found {
                    let term = &self.terms[t as usize];
                    for (i, name) in term.names.iter().enumerate() {
                        let contains = name.folded.windows(to - from).any(|w| w == &folded[from..to]);
                        if i as u32 == own || contains || name.folded.len() == 1 && folded.len() > to - from {
                            continue;
                        }
                        let text: String = folded[..from].iter().chain(&name.folded).chain(&folded[to..]).collect();
                        // From a mishearing back to the name is the same kind of step as the other way round.
                        let kind = name.kind.or(term.names[own as usize].kind).unwrap_or(NameKind::Alias);
                        if out.iter().all(|r| r.text != text) {
                            out.push(Rewrite { text, kind, term: term.names[0].text.clone(), name: name.text.clone() });
                        }
                    }
                }
                break;
            }
        }
        out.truncate(48);
        out
    }

    pub fn of_category<'a>(&'a self, category: &'a str) -> impl Iterator<Item = &'a Term> {
        self.terms.iter().filter(move |t| t.categories.iter().any(|c| c == category))
    }
}
