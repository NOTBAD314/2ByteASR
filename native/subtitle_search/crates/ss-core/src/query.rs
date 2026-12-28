//! What a host may ask and what it gets back. Everything here is plain JSON; see docs/CONTRACT.md.

use crate::index::{Layer, Storage};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const CONTRACT: &str = "subtitle-search/1";

/// How a piece of text answers a query, closest first.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[repr(u8)]
pub enum Level {
    /// The same characters.
    Exact,
    /// Upper and lower case differ.
    Case,
    /// A regular expression matched.
    Pattern,
    /// 简/繁/variant, width, accents, kana, or blanks and punctuation in between.
    Fold,
    /// The same number written another way.
    Number,
    /// Another name of the same term.
    Alias,
    /// A mishearing the glossary knows.
    KnownError,
    /// The query is pinyin.
    Pinyin,
    /// The same syllables, whatever the tone.
    Homophone,
    /// The query is the first letters of the pinyin.
    Initials,
    /// z/zh, c/ch, s/sh, n/l, an/ang, en/eng, in/ing.
    NearSound,
    /// One syllable is one a recognizer trades for the asked one.
    Asr,
    /// A few characters added, missing or different.
    Fuzzy,
    /// A sentence that shares most of its characters.
    Similar,
    /// Close in meaning according to vectors the host supplied.
    Meaning,
    /// Not text: a sound, or a caption asked for by speaker or time only.
    Event,
}

impl Level {
    pub const ALL: [Level; 16] = [Level::Exact, Level::Case, Level::Pattern, Level::Fold, Level::Number, Level::Alias, Level::KnownError,
        Level::Pinyin, Level::Homophone, Level::Initials, Level::NearSound, Level::Asr, Level::Fuzzy, Level::Similar, Level::Meaning, Level::Event];

    /// The words found are the words asked for. Only these are chosen for replacement without a person saying so.
    pub fn literal(self) -> bool {
        matches!(self, Level::Exact | Level::Case | Level::Pattern)
    }

    pub fn weight(self) -> f32 {
        [1.0, 0.98, 0.97, 0.94, 0.88, 0.86, 0.84, 0.80, 0.74, 0.62, 0.60, 0.48, 0.40, 0.50, 0.45, 0.30][self as usize]
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Match {
    Preset(Preset),
    Levels(Vec<Level>),
}

impl Default for Match {
    fn default() -> Self {
        Match::Preset(Preset::Find)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Preset {
    Exact,
    /// What the Studio's 查找 does today: the characters, case ignored.
    Studio,
    /// Also 简/繁, width, blanks in between, and numbers.
    Find,
    /// Also names, pinyin and sounds; character errors only when nothing else was found.
    Smart,
    /// Every level, always.
    All,
}

impl Match {
    pub fn levels(&self) -> Vec<Level> {
        use Level::*;
        match self {
            Match::Levels(levels) => levels.clone(),
            Match::Preset(Preset::Exact) => vec![Exact],
            Match::Preset(Preset::Studio) => vec![Exact, Case],
            Match::Preset(Preset::Find) => vec![Exact, Case, Fold, Number],
            Match::Preset(Preset::Smart | Preset::All) =>
                vec![Exact, Case, Fold, Number, Alias, KnownError, Pinyin, Homophone, Initials, NearSound, Asr, Fuzzy],
        }
    }

    pub fn is_smart(&self) -> bool {
        *self == Match::Preset(Preset::Smart)
    }
}

fn yes() -> bool {
    true
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TextAsk {
    pub text: String,
    #[serde(default, rename = "match")]
    pub how: Match,
    #[serde(default)]
    pub case_sensitive: bool,
    #[serde(default)]
    pub whole_word: bool,
    /// Also find it where it runs over the end of a caption into the same speaker's next one.
    #[serde(default = "yes")]
    pub across_captions: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max_errors: Option<u8>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Who {
    #[default]
    Any,
    Same,
    Different,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Per {
    #[default]
    Project,
    Speaker,
    All,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Side {
    #[default]
    Before,
    After,
    Both,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RepeatBy {
    #[default]
    Text,
    /// The same syllables count as the same sentence.
    Sound,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
/// A field this version does not know is refused: a condition left out in silence would give wrong results.
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Node {
    Text(TextAsk),
    Regex {
        pattern: String,
        #[serde(default)]
        case_sensitive: bool,
        /// Match against the text with 简/繁 joined; positions still count in the original.
        #[serde(default)]
        any_script: bool,
    },
    /// Any glossary term of a category, by any of its names.
    Category { category: String },
    /// Any caption; for conditions on who speaks and when.
    Speech {},
    Sound {
        /// laugh, applause, music, …; empty for all.
        #[serde(default)]
        kinds: Vec<String>,
        #[serde(default)]
        confirmed_only: bool,
        /// Also captions that are written laughter: 哈哈哈, 233, [笑声].
        #[serde(default = "yes")]
        written: bool,
    },
    /// All of them in one caption, or within `within_ms` of each other.
    All {
        of: Vec<Node>,
        #[serde(default)]
        within_ms: Option<i64>,
        #[serde(default)]
        speaker: Who,
    },
    Any { of: Vec<Node> },
    Without {
        of: Box<Node>,
        not: Box<Node>,
        #[serde(default)]
        within_ms: Option<i64>,
    },
    /// `next` begins after `first` begins and at most `within_ms` after it ends.
    Then {
        first: Box<Node>,
        next: Box<Node>,
        within_ms: i64,
        #[serde(default)]
        speaker: Who,
    },
    /// The first, last or n-th (from 1, or from the end with a negative number).
    Pick {
        of: Box<Node>,
        nth: i64,
        #[serde(default)]
        per: Per,
    },
    /// The ones near a moment, nearest first.
    Near {
        of: Box<Node>,
        project_id: String,
        at_ms: i64,
        #[serde(default)]
        side: Side,
        #[serde(default)]
        within_ms: Option<i64>,
    },
    By {
        of: Box<Node>,
        #[serde(default)]
        speakers: Vec<String>,
        #[serde(default)]
        not_speakers: Vec<String>,
    },
    /// Where a name is first said, and where it is explained.
    Introduction { of: Box<Node> },
    /// Sentences said more than once.
    Repeats {
        #[serde(default)]
        by: RepeatBy,
        /// Shorter sentences (counted in characters without punctuation) are left out.
        #[serde(default = "four")]
        min_length: usize,
        #[serde(default = "two")]
        min_count: usize,
    },
    Similar {
        #[serde(default)]
        text: Option<String>,
        #[serde(default)]
        project_id: Option<String>,
        #[serde(default)]
        key: Option<String>,
        #[serde(default = "most")]
        min_score: f32,
    },
}

fn four() -> usize {
    4
}

fn two() -> usize {
    2
}

fn most() -> f32 {
    0.6
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Scope {
    pub projects: Option<Vec<String>>,
    pub layers: Option<Vec<Layer>>,
    pub languages: Option<Vec<String>>,
    pub speakers: Option<Vec<String>>,
    pub tracks: Option<Vec<String>>,
    pub sources: Option<Vec<String>>,
    /// Texts by key; for "in the selected captions".
    pub keys: Option<Vec<String>>,
    pub from_ms: Option<i64>,
    pub to_ms: Option<i64>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Order {
    #[default]
    Time,
    Relevance,
}

/// The revision the host holds. The answer says whether the index shows the same one.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Expect {
    pub project_id: String,
    #[serde(default)]
    pub epoch: String,
    pub revision: u64,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Stale {
    /// Answer nothing from an index that is behind.
    #[default]
    Refuse,
    /// Answer, and mark the project.
    Report,
}

fn page() -> usize {
    200
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Query {
    #[serde(default)]
    pub contract: Option<String>,
    pub find: Node,
    #[serde(default)]
    pub scope: Scope,
    #[serde(default)]
    pub order: Order,
    #[serde(default = "page")]
    pub limit: usize,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub cursor: Option<String>,
    #[serde(default)]
    pub expect: Vec<Expect>,
    #[serde(default)]
    pub stale: Stale,
}

impl Query {
    pub fn new(find: Node) -> Query {
        Query { contract: None, find, scope: Scope::default(), order: Order::Time, limit: page(), cursor: None, expect: Vec::new(), stale: Stale::Refuse }
    }

    pub fn text(text: &str, how: Preset) -> Query {
        Query::new(Node::Text(TextAsk { text: text.into(), how: Match::Preset(how), across_captions: true, ..Default::default() }))
    }
}

/// Which term connected the query with other words.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Via {
    pub term: String,
    pub name: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Span {
    /// Characters (code points, as in Python) `start..end` of the stored text.
    pub chars: [u32; 2],
    /// The same range for Qt and JavaScript.
    pub utf16: [u32; 2],
    /// Exactly what stands there.
    pub text: String,
    pub level: Level,
    /// Which part of the query it answers, counted from 0.
    pub part: u16,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub via: Option<Via>,
    /// Interpolated from the caption's times by character position; never a word time.
    pub estimated_ms: [i64; 2],
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Caption {
    pub key: String,
    pub cue_id: String,
    pub layer: Layer,
    pub storage: Storage,
    pub language: String,
    pub track_id: String,
    pub speaker_id: String,
    pub source: String,
    pub start_ms: i64,
    pub end_ms: i64,
    pub text: String,
    pub spans: Vec<Span>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub protect: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SoundHit {
    pub id: String,
    pub kind: String,
    pub start_ms: i64,
    pub end_ms: i64,
    pub confirmed: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub speaker_id: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Found {
    pub project_id: String,
    pub start_ms: i64,
    pub end_ms: i64,
    pub level: Level,
    pub score: f32,
    /// In time order. More than one when the match runs over captions or the query combines conditions.
    pub captions: Vec<Caption>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub sounds: Vec<SoundHit>,
    /// The match runs from one caption into the next.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub across: bool,
    /// Results that belong together, such as the places of one repeated sentence.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub group: Option<u32>,
    /// Things a person should know, such as "the laughing speaker is unknown".
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub notes: Vec<String>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum State {
    Current,
    /// The host is ahead of the index, or counts in another run.
    Stale,
    /// The project is not in the index.
    Missing,
    /// The host did not say what it holds.
    Unchecked,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Version {
    pub project_id: String,
    pub epoch: String,
    pub revision: u64,
    pub state: State,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Ok,
    /// The index does not show what the host holds; no results. Bring it up to date and ask again.
    Stale,
    /// The index changed since the page before this one; start from the first page.
    CursorExpired,
    Cancelled,
    /// The query cannot be answered; `error` says why.
    Invalid,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Answer {
    pub contract: String,
    pub status: Status,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    pub projects: Vec<Version>,
    pub generation: u64,
    /// Results in all, on every page.
    pub total: usize,
    /// Marked places in all these results: a caption with the word twice is one result and two places.
    pub places: usize,
    /// How many results have this as their closest level.
    pub levels: BTreeMap<Level, usize>,
    pub results: Vec<Found>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub cursor: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub notes: Vec<String>,
    pub elapsed_us: u64,
}
