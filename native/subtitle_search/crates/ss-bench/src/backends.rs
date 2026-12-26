//! Five ways to answer one question: which captions hold these very characters, how many are there, and what are the first
//! hundred in time order. Every way must give the same answer; `main` compares them.

use crate::corpus::Corpus;
use rayon::prelude::*;
use rusqlite::{Connection, params};
use ss_core::query::Preset;
use ss_core::{Applied, Change, Engine, Glossary, Index, Query, Row, Update};
use std::path::{Path, PathBuf};
use tantivy::collector::{Count, TopDocs};
use tantivy::query::{FuzzyTermQuery, PhraseQuery, Query as TantivyQuery, TermQuery};
use tantivy::schema::{FAST, Field, INDEXED, IndexRecordOption, STORED, Schema, TextFieldIndexing, TextOptions, Value};
use tantivy::tokenizer::{Token, TokenStream, Tokenizer};
use tantivy::{IndexReader, IndexWriter, Order, ReloadPolicy, TantivyDocument, Term, doc};

pub const PAGE: usize = 100;
pub type Rows = Vec<(String, i64)>;

pub trait Backend: Sized {
    fn build(corpus: &Corpus, folder: &Path) -> Self;
    fn find(&self, needle: &str) -> (usize, Rows);
    /// Gives a caption a new text; the next `find` must know.
    fn edit(&mut self, at: usize, row: &Row);
    /// Moves everything. False when this way has to build again.
    fn shift(&mut self, delta: i64) -> bool;
    /// Writes what `open` needs and says how large it is. None when there is no such form.
    fn save(&mut self, folder: &Path) -> Option<u64>;
    fn open(folder: &Path) -> Self;
}

fn size(folder: &Path) -> u64 {
    std::fs::read_dir(folder).into_iter().flatten().flatten().map(|e| if e.path().is_dir() { size(&e.path()) } else { e.metadata().map_or(0, |m| m.len()) }).sum()
}

// ------------------------------------------------------------------ this engine

pub struct Ours {
    pub engine: Engine,
    revision: u64,
}

impl Ours {
    fn change(&mut self, change: Change) {
        let done = self.engine.update(Update::Apply { project_id: "bench".into(), epoch: "run".into(), base_revision: self.revision, revision: self.revision + 1, changes: vec![change] });
        assert!(matches!(done, Applied::Applied { .. }), "{done:?}");
        self.revision += 1;
    }
}

impl Backend for Ours {
    fn build(corpus: &Corpus, _: &Path) -> Self {
        let mut index = Index::new();
        index.reconcile(corpus.info.clone(), corpus.rows.iter().cloned());
        Ours { engine: Engine::new(index, Glossary::default()), revision: 1 }
    }

    fn find(&self, needle: &str) -> (usize, Rows) {
        let answer = self.engine.search(&Query { limit: PAGE, ..Query::text(needle, Preset::Exact) }, None);
        // A phrase over two captions is this engine's own; the others cannot see it.
        let across = answer.results.iter().any(|r| r.across);
        assert!(!across, "exact search does not cross captions");
        (answer.total, answer.results.into_iter().map(|r| (r.captions[0].cue_id.clone(), r.start_ms)).collect())
    }

    fn edit(&mut self, _: usize, row: &Row) {
        self.change(Change::Put { row: row.clone() });
    }

    fn shift(&mut self, delta: i64) -> bool {
        self.change(Change::Shift { delta_ms: delta, from_ms: None, speaker_id: None });
        true
    }

    fn save(&mut self, folder: &Path) -> Option<u64> {
        Some(self.engine.save(&folder.join("a.ssidx")).unwrap())
    }

    fn open(folder: &Path) -> Self {
        let engine = Engine::open(&folder.join("a.ssidx"), Glossary::default()).unwrap_or_else(|e| panic!("{e}"));
        let revision = engine.index().project("bench").unwrap().revision;
        Ours { engine, revision }
    }
}

// ------------------------------------------------------------------ SQLite

/// `KIND` 0: no index, 1: FTS5 with its trigram tokenizer, 2: FTS5 over pairs of characters written as words.
pub struct Sqlite<const KIND: u8> {
    db: Connection,
}

/// Pairs of neighbours, and the last character with nothing after it, as words FTS5 keeps whole.
fn pairs(text: &str, closed: bool) -> String {
    let chars: Vec<u32> = text.chars().map(|c| c as u32).collect();
    let mut out = String::with_capacity(chars.len() * 13);
    for (i, &c) in chars.iter().enumerate() {
        match chars.get(i + 1) {
            Some(&next) => out += &format!("{c:06x}{next:06x} "),
            None if closed => out += &format!("{c:06x}000000"),
            None => {}
        }
    }
    out
}

impl<const KIND: u8> Sqlite<KIND> {
    fn connect(folder: &Path) -> Connection {
        let db = Connection::open(folder.join(format!("{KIND}.sqlite"))).unwrap();
        db.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA cache_size=-65536;").unwrap();
        db
    }

    /// The condition and its argument for a needle.
    fn ask(needle: &str) -> (&'static str, String) {
        let count = needle.chars().count();
        match KIND {
            1 if count >= 3 => ("SELECT rowid FROM f WHERE f MATCH ?1", format!("\"{}\"", needle.replace('"', "\"\""))),
            2 if count >= 2 => ("SELECT rowid FROM f WHERE f MATCH ?1", format!("\"{}\"", pairs(needle, false).trim_end())),
            2 => ("SELECT rowid FROM f WHERE f MATCH ?1", format!("{:06x}*", needle.chars().next().unwrap() as u32)),
            _ => ("SELECT id FROM cue WHERE instr(text, ?1) > 0", needle.into()),
        }
    }
}

impl<const KIND: u8> Backend for Sqlite<KIND> {
    fn build(corpus: &Corpus, folder: &Path) -> Self {
        let mut db = Self::connect(folder);
        db.execute_batch("CREATE TABLE cue(id INTEGER PRIMARY KEY, cue_id TEXT, start INTEGER, end INTEGER, speaker TEXT, text TEXT);").unwrap();
        match KIND {
            1 => db.execute_batch("CREATE VIRTUAL TABLE f USING fts5(text, content='cue', content_rowid='id', tokenize='trigram case_sensitive 1');").unwrap(),
            2 => db.execute_batch("CREATE VIRTUAL TABLE f USING fts5(grams, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 0');").unwrap(),
            _ => {}
        }
        let write = db.transaction().unwrap();
        {
            let mut row = write.prepare("INSERT INTO cue VALUES(?1,?2,?3,?4,?5,?6)").unwrap();
            let mut fts = (KIND > 0).then(|| write.prepare(if KIND == 1 { "INSERT INTO f(rowid, text) VALUES(?1,?2)" } else { "INSERT INTO f(rowid, grams) VALUES(?1,?2)" }).unwrap());
            for (i, r) in corpus.rows.iter().enumerate() {
                row.execute(params![i as i64, r.cue_id, r.start_ms, r.end_ms, r.speaker_id, r.text]).unwrap();
                if let Some(fts) = &mut fts {
                    if KIND == 1 { fts.execute(params![i as i64, r.text]) } else { fts.execute(params![i as i64, pairs(&r.text, true)]) }.unwrap();
                }
            }
        }
        write.commit().unwrap();
        db.execute_batch("CREATE INDEX times ON cue(start);").unwrap();
        Sqlite { db }
    }

    fn find(&self, needle: &str) -> (usize, Rows) {
        let (which, argument) = Self::ask(needle);
        let mut count = self.db.prepare_cached(&format!("SELECT count(*) FROM ({which})")).unwrap();
        let total: i64 = count.query_row([&argument], |r| r.get(0)).unwrap();
        // Rows were inserted in time order, so the first hundred row numbers would do until something moves; the time index is the honest way.
        let mut page = self.db.prepare_cached(&format!("SELECT cue_id, start FROM cue WHERE id IN ({which}) ORDER BY start LIMIT {PAGE}")).unwrap();
        let rows = page.query_map([&argument], |r| Ok((r.get(0)?, r.get(1)?))).unwrap().map(Result::unwrap).collect();
        (total as usize, rows)
    }

    fn edit(&mut self, at: usize, row: &Row) {
        let write = self.db.transaction().unwrap();
        match KIND {
            1 => {
                let old: String = write.query_row("SELECT text FROM cue WHERE id=?1", [at as i64], |r| r.get(0)).unwrap();
                write.execute("INSERT INTO f(f, rowid, text) VALUES('delete', ?1, ?2)", params![at as i64, old]).unwrap();
                write.execute("INSERT INTO f(rowid, text) VALUES(?1, ?2)", params![at as i64, row.text]).unwrap();
            }
            2 => {
                write.execute("UPDATE f SET grams=?2 WHERE rowid=?1", params![at as i64, pairs(&row.text, true)]).unwrap();
            }
            _ => {}
        }
        write.execute("UPDATE cue SET text=?2 WHERE id=?1", params![at as i64, row.text]).unwrap();
        write.commit().unwrap();
    }

    fn shift(&mut self, delta: i64) -> bool {
        self.db.execute("UPDATE cue SET start=start+?1, end=end+?1", [delta]).unwrap();
        true
    }

    fn save(&mut self, folder: &Path) -> Option<u64> {
        self.db.execute_batch("PRAGMA wal_checkpoint(TRUNCATE);").unwrap();
        Some(size(folder))
    }

    fn open(folder: &Path) -> Self {
        Sqlite { db: Self::connect(folder) }
    }
}

// ------------------------------------------------------------------ Tantivy

/// Pairs of neighbours with positions, so that a phrase of pairs is a run of characters.
#[derive(Clone)]
struct Pairs;

struct PairStream {
    list: Vec<String>,
    at: usize,
    token: Token,
}

impl Tokenizer for Pairs {
    type TokenStream<'a> = PairStream;

    fn token_stream<'a>(&'a mut self, text: &'a str) -> PairStream {
        PairStream { list: grams(text, true), at: 0, token: Token::default() }
    }
}

impl TokenStream for PairStream {
    fn advance(&mut self) -> bool {
        let Some(text) = self.list.get_mut(self.at) else { return false };
        self.token = Token { position: self.at, text: std::mem::take(text), offset_from: 0, offset_to: 0, position_length: 1 };
        self.at += 1;
        true
    }

    fn token(&self) -> &Token {
        &self.token
    }

    fn token_mut(&mut self) -> &mut Token {
        &mut self.token
    }
}

fn grams(text: &str, closed: bool) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    let mut out: Vec<String> = chars.windows(2).map(|w| w.iter().collect()).collect();
    if closed {
        out.extend(chars.last().map(char::to_string));
    }
    out
}

pub struct Tantivy {
    reader: IndexReader,
    writer: IndexWriter,
    number: Field,
    cue: Field,
    start: Field,
    text: Field,
}

impl Tantivy {
    fn with(index: tantivy::Index) -> Self {
        index.tokenizers().register("pairs", Pairs);
        let s = index.schema();
        let field = |name| s.get_field(name).unwrap();
        let reader = index.reader_builder().reload_policy(ReloadPolicy::Manual).try_into().unwrap();
        Tantivy { reader, writer: index.writer(200_000_000).unwrap(), number: field("number"), cue: field("cue"), start: field("start"), text: field("text") }
    }

    fn add(&self, at: usize, row: &Row) {
        self.writer.add_document(doc!(self.number => at as u64, self.cue => row.cue_id.as_str(), self.start => row.start_ms, self.text => row.text.as_str())).unwrap();
    }
}

impl Backend for Tantivy {
    fn build(corpus: &Corpus, folder: &Path) -> Self {
        let mut schema = Schema::builder();
        schema.add_u64_field("number", INDEXED);
        schema.add_text_field("cue", STORED);
        schema.add_i64_field("start", FAST | STORED);
        let indexing = TextFieldIndexing::default().set_tokenizer("pairs").set_index_option(IndexRecordOption::WithFreqsAndPositions).set_fieldnorms(false);
        schema.add_text_field("text", TextOptions::default().set_indexing_options(indexing).set_stored());
        let folder = folder.join("tantivy");
        std::fs::create_dir_all(&folder).unwrap();
        let mut this = Self::with(tantivy::Index::create_in_dir(folder, schema.build()).unwrap());
        corpus.rows.iter().enumerate().for_each(|(i, r)| this.add(i, r));
        this.writer.commit().unwrap();
        this.reader.reload().unwrap();
        this
    }

    fn find(&self, needle: &str) -> (usize, Rows) {
        let term = |t: &str| Term::from_field_text(self.text, t);
        let list = grams(needle, false);
        let query: Box<dyn TantivyQuery> = match &list[..] {
            [] => Box::new(FuzzyTermQuery::new_prefix(term(needle), 0, true)),
            [one] => Box::new(TermQuery::new(term(one), IndexRecordOption::Basic)),
            many => Box::new(PhraseQuery::new(many.iter().map(|t| term(t)).collect())),
        };
        let searcher = self.reader.searcher();
        let (total, top) = searcher.search(&query, &(Count, TopDocs::with_limit(PAGE).order_by_fast_field::<i64>("start", Order::Asc))).unwrap();
        let rows = top.into_iter().map(|(start, at)| {
            let doc: TantivyDocument = searcher.doc(at).unwrap();
            (doc.get_first(self.cue).and_then(|v| v.as_str()).unwrap_or("").to_string(), start)
        }).collect();
        (total, rows)
    }

    fn edit(&mut self, at: usize, row: &Row) {
        self.writer.delete_term(Term::from_field_u64(self.number, at as u64));
        self.add(at, row);
        self.writer.commit().unwrap();
        self.reader.reload().unwrap();
    }

    fn shift(&mut self, _: i64) -> bool {
        false
    }

    fn save(&mut self, folder: &Path) -> Option<u64> {
        Some(size(&folder.join("tantivy")))
    }

    fn open(folder: &Path) -> Self {
        Self::with(tantivy::Index::open_in_dir(folder.join("tantivy")).unwrap())
    }
}

// ------------------------------------------------------------------ one list per character

/// The simplest inverted index: character -> captions. Several characters are intersected, then the texts are read.
pub struct Characters {
    lists: hashbrown::HashMap<char, Vec<u32>>,
    rows: Vec<(String, i64, String)>,
}

impl Backend for Characters {
    fn build(corpus: &Corpus, _: &Path) -> Self {
        let mut lists: hashbrown::HashMap<char, Vec<u32>> = Default::default();
        for (i, r) in corpus.rows.iter().enumerate() {
            for c in r.text.chars() {
                let list = lists.entry(c).or_default();
                if list.last() != Some(&(i as u32)) {
                    list.push(i as u32);
                }
            }
        }
        Characters { lists, rows: corpus.rows.iter().map(|r| (r.cue_id.clone(), r.start_ms, r.text.clone())).collect() }
    }

    fn find(&self, needle: &str) -> (usize, Rows) {
        let mut lists: Vec<&[u32]> = needle.chars().map(|c| self.lists.get(&c).map_or(&[][..], |l| l)).collect();
        lists.sort_by_key(|l| l.len());
        let holds = memchr::memmem::Finder::new(needle);
        let hits: Vec<u32> = lists[0].iter().copied()
            .filter(|d| lists[1..].iter().all(|l| l.binary_search(d).is_ok()) && holds.find(self.rows[*d as usize].2.as_bytes()).is_some()).collect();
        (hits.len(), hits.iter().take(PAGE).map(|&d| (self.rows[d as usize].0.clone(), self.rows[d as usize].1)).collect())
    }

    fn edit(&mut self, at: usize, row: &Row) {
        let old = std::mem::replace(&mut self.rows[at].2, row.text.clone());
        for c in old.chars() {
            if let Some(list) = self.lists.get_mut(&c) {
                if let Ok(i) = list.binary_search(&(at as u32)) {
                    list.remove(i);
                }
            }
        }
        for c in row.text.chars() {
            let list = self.lists.entry(c).or_default();
            if let Err(i) = list.binary_search(&(at as u32)) {
                list.insert(i, at as u32);
            }
        }
    }

    fn shift(&mut self, delta: i64) -> bool {
        self.rows.iter_mut().for_each(|r| r.1 += delta);
        true
    }

    fn save(&mut self, _: &Path) -> Option<u64> {
        None
    }

    fn open(_: &Path) -> Self {
        unreachable!()
    }
}

// ------------------------------------------------------------------ no index

/// Reads every text, on all cores.
pub struct Scan {
    rows: Vec<(String, i64, String)>,
}

impl Backend for Scan {
    fn build(corpus: &Corpus, _: &Path) -> Self {
        Scan { rows: corpus.rows.iter().map(|r| (r.cue_id.clone(), r.start_ms, r.text.clone())).collect() }
    }

    fn find(&self, needle: &str) -> (usize, Rows) {
        let holds = memchr::memmem::Finder::new(needle);
        let hits: Vec<&(String, i64, String)> = self.rows.par_iter().with_min_len(4096).filter(|r| holds.find(r.2.as_bytes()).is_some()).collect();
        (hits.len(), hits.iter().take(PAGE).map(|r| (r.0.clone(), r.1)).collect())
    }

    fn edit(&mut self, at: usize, row: &Row) {
        self.rows[at].2 = row.text.clone();
    }

    fn shift(&mut self, delta: i64) -> bool {
        self.rows.iter_mut().for_each(|r| r.1 += delta);
        true
    }

    fn save(&mut self, _: &Path) -> Option<u64> {
        None
    }

    fn open(_: &Path) -> Self {
        unreachable!()
    }
}

pub fn fresh(folder: &Path) -> PathBuf {
    let _ = std::fs::remove_dir_all(folder);
    std::fs::create_dir_all(folder).unwrap();
    folder.to_path_buf()
}
