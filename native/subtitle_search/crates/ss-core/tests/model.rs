//! Random projects, random edits, random questions. The index must say what a plain look at every caption says, after any
//! number of edits, after compaction, and after being saved and opened again.

use ss_core::fold::Stream;
use ss_core::query::*;
use ss_core::terms::{AliasRow, TermRow};
use ss_core::{Answer, Applied, Change, Glossary, GlossaryRows, Index, Layer, Node, ProjectInfo, Query, Row, SoundEvent, Storage, run, run_scan};
use std::collections::BTreeMap;
use std::time::Duration;

struct Dice(u64);

impl Dice {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    fn below(&mut self, n: usize) -> usize {
        (self.next() % n as u64) as usize
    }

    fn pick<'a, T>(&mut self, list: &'a [T]) -> &'a T {
        &list[self.below(list.len())]
    }
}

/// Few characters, chosen to collide: the same sounds, 繁簡 pairs, digits, letters, marks, blanks, kana with marks, an emoji.
const PIECES: [&str; 58] = ["迪", "底", "敌", "莫", "墨", "毛", "技", "能", "智", "只", "机", "機", "级", "級", "里", "裡", "裏", "一", "二", "三", "十", "百", "万", "五",
    "1", "2", "3", "5", "0", "00", ",", "，", "。", " ", "a", "A", "b", "boss", "BOSS", "cat", "c", "哈", "哈哈", "笑", "的", "没", "行", "银", "か", "が", "カ",
    "パ", "%", "é", "e\u{301}", "👍🏽", "(", "）"];

fn text(d: &mut Dice, most: usize) -> String {
    (0..1 + d.below(most)).map(|_| *d.pick(&PIECES)).collect()
}

fn row(d: &mut Dice, id: usize) -> Row {
    let start = d.below(120_000) as i64;
    let storage = *d.pick(&[Storage::Cue, Storage::Cue, Storage::Translation]);
    let translated = storage == Storage::Translation;
    Row {
        cue_id: format!("c{id}"), text: text(d, 9), start_ms: start, end_ms: start + d.below(6000) as i64, speaker_id: d.pick(&["A", "B", ""]).to_string(),
        layer: if translated { Layer::Translation } else { Layer::Original }, storage, language: if translated { "en" } else { "zh" }.into(),
        track_id: if translated { "t" } else { "" }.into(), source: d.pick(&["asr", "import"]).to_string(),
        protect: if d.below(8) == 0 { vec!["locked".into()] } else { vec![] },
    }
}

fn glossary() -> Glossary {
    Glossary::new(GlossaryRows {
        terms: vec![
            TermRow { canonical: "迪莫".into(), aliases: vec![AliasRow::Plain("底墨".into()), AliasRow::Plain("boss".into())], category: "spirit".into(), game: String::new() },
            TermRow { canonical: "技能".into(), aliases: vec![AliasRow::Plain("cat".into())], category: "skill".into(), game: String::new() },
        ],
        blocked: vec![],
    })
}

fn leaf(d: &mut Dice) -> Node {
    match d.below(12) {
        0 => Node::Sound { kinds: vec!["laugh".into()], confirmed_only: false, written: true },
        1 => Node::Category { category: d.pick(&["spirit", "skill"]).to_string() },
        2 => Node::Regex { pattern: d.pick(&["迪.", "[迪底](莫|墨)", "(哈)\\1", "\\d+级", "boss|技能", "(?=莫)莫", "a.*b"]).to_string(), case_sensitive: d.below(2) == 0, any_script: d.below(2) == 0 },
        3 => Node::Speech {},
        _ => Node::Text(TextAsk {
            text: text(d, 4), how: Match::Preset(*d.pick(&[Preset::Exact, Preset::Studio, Preset::Find, Preset::Smart, Preset::All])),
            case_sensitive: d.below(6) == 0, whole_word: d.below(6) == 0, across_captions: d.below(3) > 0, max_errors: None,
        }),
    }
}

fn node(d: &mut Dice, depth: usize) -> Node {
    if depth == 0 || d.below(2) == 0 {
        return leaf(d);
    }
    let who = *d.pick(&[Who::Any, Who::Same, Who::Different]);
    let sub = |d: &mut Dice| Box::new(node(d, depth - 1));
    match d.below(10) {
        0 => Node::Any { of: vec![*sub(d), *sub(d)] },
        1 => Node::All { of: vec![*sub(d), *sub(d)], within_ms: None, speaker: Who::Any },
        2 => Node::All { of: vec![*sub(d), *sub(d)], within_ms: Some(d.below(9000) as i64), speaker: who },
        3 => Node::Without { of: sub(d), not: sub(d), within_ms: if d.below(2) == 0 { None } else { Some(d.below(5000) as i64) } },
        4 => Node::Then { first: sub(d), next: sub(d), within_ms: d.below(9000) as i64, speaker: who },
        5 => Node::Pick { of: sub(d), nth: *d.pick(&[1, -1, 2]), per: *d.pick(&[Per::Project, Per::Speaker, Per::All]) },
        6 => Node::Near { of: sub(d), project_id: "p".into(), at_ms: d.below(120_000) as i64, side: *d.pick(&[Side::Before, Side::After, Side::Both]), within_ms: None },
        7 => Node::By { of: sub(d), speakers: vec!["A".into()], not_speakers: vec![] },
        8 => Node::Introduction { of: sub(d) },
        _ => Node::Similar { text: Some(text(d, 6)), project_id: None, key: None, min_score: 0.5 },
    }
}

fn scope(d: &mut Dice) -> Scope {
    Scope {
        layers: (d.below(3) == 0).then(|| vec![Layer::Original]), speakers: (d.below(4) == 0).then(|| vec!["A".into()]),
        from_ms: (d.below(4) == 0).then(|| d.below(60_000) as i64), to_ms: (d.below(4) == 0).then(|| 60_000 + d.below(60_000) as i64), ..Default::default()
    }
}

fn same(mut a: Answer, mut b: Answer) -> bool {
    for x in [&mut a, &mut b] {
        (x.generation, x.elapsed_us, x.cursor) = (0, 0, None);
        x.projects.iter_mut().for_each(|p| p.revision = 0);
    }
    a == b
}

/// The first results of one answer that the other lacks, short.
fn told(a: &Answer, b: &Answer) -> Vec<String> {
    a.results.iter().filter(|r| !b.results.contains(r)).take(3)
        .map(|r| format!("{:?} {:?}", r.level, r.captions.iter().map(|c| (&c.key, &c.text, c.spans.iter().map(|s| (&s.text, s.level)).collect::<Vec<_>>())).collect::<Vec<_>>())).collect()
}

fn sorted(model: &BTreeMap<String, Row>) -> Vec<Row> {
    let mut rows: Vec<Row> = model.values().cloned().collect();
    rows.sort_by_key(|r| (r.start_ms, r.end_ms));
    rows
}

fn info(revision: u64) -> ProjectInfo {
    let events = vec![SoundEvent { id: "n".into(), kind: "laugh".into(), start_ms: 50_000, end_ms: 51_000, confirmed: true, speaker_id: None }];
    ProjectInfo { project_id: "p".into(), revision, events, ..Default::default() }
}

/// Rows in time order; rows of the same time in any order.
fn check_rows(index: &Index, model: &BTreeMap<String, Row>) {
    let rows: Vec<Row> = index.rows("p").collect();
    assert!(rows.windows(2).all(|w| (w[0].start_ms, w[0].end_ms) <= (w[1].start_ms, w[1].end_ms)));
    let got: BTreeMap<String, Row> = rows.into_iter().map(|r| (r.key(), r)).collect();
    assert_eq!(&got, model);
    assert_eq!(index.len(), model.len());
}

fn ask(d: &mut Dice, index: &Index, glossary: &Glossary, count: usize) {
    for _ in 0..count {
        let query = Query { scope: scope(d), order: *d.pick(&[Order::Time, Order::Relevance]), limit: 10_000, ..Query::new(node(d, 2)) };
        let (fast, slow) = (run(index, glossary, &query, None, || Duration::ZERO), run_scan(index, glossary, &query));
        assert!(same(fast.clone(), slow.clone()), "{}\nindex only: {:?}\nscan only: {:?}\n{} and {} results, notes {:?} {:?}", serde_json::to_string(&query).unwrap(),
            told(&fast, &slow), told(&slow, &fast), fast.total, slow.total, fast.notes, slow.notes);
    }
}

fn edited(seed: u64) {
    let mut d = Dice(seed);
    let glossary = glossary();
    let mut model: BTreeMap<String, Row> = BTreeMap::new();
    for id in 0..150 {
        let r = row(&mut d, id);
        model.insert(r.key(), r);
    }
    let mut index = Index::new();
    assert!(matches!(index.reconcile(info(0), sorted(&model)), Applied::Applied { inserted: 150, .. }));
    check_rows(&index, &model);
    ask(&mut d, &index, &glossary, 60);
    let mut revision = 0;
    let folder = std::env::temp_dir().join(format!("ss-model-{}-{seed}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    for step in 0..40 {
        // One edit, a few, or hundreds: they take different paths.
        let count = *d.pick(&[1, 1, 3, 300]);
        let mut changes = Vec::new();
        for _ in 0..count {
            let keys: Vec<String> = model.keys().cloned().collect();
            let any = d.pick(&keys).clone();
            match d.below(8) {
                0..=2 => {
                    let mut r = model[&any].clone();
                    r.text = text(&mut d, 9);
                    model.insert(any, r.clone());
                    changes.push(Change::Put { row: r });
                }
                3 => {
                    let id = d.below(400);
                    let r = row(&mut d, id);
                    model.insert(r.key(), r.clone());
                    changes.push(Change::Put { row: r });
                }
                4 if model.len() > 50 => {
                    model.remove(&any);
                    changes.push(Change::Remove { key: any });
                }
                5 => {
                    let delta = d.below(20_000) as i64 - 10_000;
                    let from = (d.below(2) == 0).then(|| d.below(60_000) as i64);
                    let who = (d.below(3) == 0).then(|| "A".to_string());
                    if count < 300 || d.below(40) == 0 {
                        for r in model.values_mut().filter(|r| from.is_none_or(|f| r.start_ms >= f) && who.as_ref().is_none_or(|w| r.speaker_id == *w)) {
                            let length = r.end_ms - r.start_ms;
                            r.start_ms = (r.start_ms + delta).max(0);
                            r.end_ms = r.start_ms + length;
                        }
                        changes.push(Change::Shift { delta_ms: delta, from_ms: from, speaker_id: who });
                    }
                }
                6 => {
                    let names = if d.below(2) == 0 { vec!["confirmed".to_string()] } else { vec![] };
                    model.get_mut(&any).unwrap().protect = names.clone();
                    changes.push(Change::Protect { key: any, protect: names });
                }
                _ => {
                    let (start, length) = (d.below(120_000) as i64, d.below(5000) as i64);
                    let r = model.get_mut(&any).unwrap();
                    (r.start_ms, r.end_ms) = (start, start + length);
                    changes.push(Change::Retime { key: any, start_ms: start, end_ms: start + length });
                }
            }
        }
        let done = index.apply("p", "", revision, revision + 1, &changes);
        assert!(matches!(done, Applied::Applied { .. }), "{done:?}");
        revision += 1;
        check_rows(&index, &model);
        ask(&mut d, &index, &glossary, 12);
        match step % 10 {
            4 => {
                index.compact();
                assert_eq!(index.stats().dead, 0);
                check_rows(&index, &model);
                ask(&mut d, &index, &glossary, 12);
            }
            7 => {
                let path = folder.join("index.ssidx");
                index.save(&path).unwrap();
                index = Index::open(&path).unwrap();
                check_rows(&index, &model);
                ask(&mut d, &index, &glossary, 12);
            }
            9 => {
                // A whole snapshot with a few differences, as after an edit nobody reported.
                let keys: Vec<String> = model.keys().cloned().collect();
                model.remove(d.pick(&keys));
                let key = d.pick(&keys).clone();
                if let Some(r) = model.get_mut(&key) {
                    r.text = text(&mut d, 5);
                }
                revision += 1;
                let mut now = info(revision);
                now.events = index.project("p").unwrap().events.clone();
                let done = index.reconcile(now, sorted(&model));
                assert!(matches!(done, Applied::Applied { inserted: 0, retexted: 0..=1, retimed: 0, .. }), "{done:?}");
                check_rows(&index, &model);
            }
            _ => {}
        }
    }
    // What many edits made is what a fresh start makes.
    let mut fresh = Index::new();
    let mut last = info(revision);
    last.events = index.project("p").unwrap().events.clone();
    fresh.reconcile(last, index.rows("p").collect::<Vec<_>>());
    index.compact();
    for _ in 0..120 {
        // Captions of exactly the same time may stand in another order, so only what does not depend on order is compared.
        let mut find = leaf(&mut d);
        if let Node::Text(ask) = &mut find {
            ask.across_captions = false;
        }
        let query = Query { scope: scope(&mut d), limit: 10_000, ..Query::new(find) };
        let told = |index: &Index| -> BTreeMap<String, Vec<Span>> {
            let answer = run(index, &glossary, &query, None, || Duration::ZERO);
            assert_eq!((answer.levels.values().sum::<usize>(), answer.results.len()), (answer.total, answer.total));
            answer.results.into_iter().flat_map(|r| r.captions).map(|c| (c.key, c.spans)).collect()
        };
        assert_eq!(told(&index), told(&fresh), "{query:?}");
    }
    std::fs::remove_dir_all(&folder).unwrap();
}

/// `SS_SEEDS=2000` tries more projects than the usual twelve.
fn seeds(from: u64) -> std::ops::Range<u64> {
    from..from + std::env::var("SS_SEEDS").ok().and_then(|n| n.parse().ok()).unwrap_or(12)
}

#[test]
fn the_index_agrees_with_a_scan_after_any_edits_1() {
    seeds(0).for_each(edited);
}

#[test]
fn the_index_agrees_with_a_scan_after_any_edits_2() {
    seeds(1_000_000).for_each(edited);
}

#[test]
fn the_index_agrees_with_a_scan_after_any_edits_3() {
    seeds(2_000_000).for_each(edited);
}

/// Exact and folded search, written again in the simplest way.
#[test]
fn literal_matches_are_what_a_plain_program_finds() {
    let mut d = Dice(7);
    let none = Glossary::default();
    for _ in 0..60 {
        let rows: Vec<Row> = (0..80).map(|i| Row { storage: Storage::Cue, ..row(&mut d, i) }).collect();
        let mut index = Index::new();
        index.reconcile(info(0), rows.clone());
        for _ in 0..40 {
            let needle = text(&mut d, 3);
            let found = |how: Preset| -> BTreeMap<String, Vec<[u32; 2]>> {
                let ask = TextAsk { text: needle.clone(), how: Match::Preset(how), across_captions: false, ..Default::default() };
                let query = Query { limit: 10_000, ..Query::new(Node::Text(ask)) };
                run(&index, &none, &query, None, || Duration::ZERO).results.into_iter().flat_map(|r| r.captions)
                    .map(|c| (c.key, c.spans.iter().map(|s| s.chars).collect())).collect()
            };
            if needle.trim() != "" && !matches!(needle.as_str(), "," | "，" | "。") {
                let plain: BTreeMap<String, Vec<[u32; 2]>> = rows.iter().filter_map(|r| {
                    let list: Vec<[u32; 2]> = r.text.match_indices(&needle).map(|(at, _)| {
                        let from = r.text[..at].chars().count() as u32;
                        [from, from + needle.chars().count() as u32]
                    }).collect();
                    (!list.is_empty()).then(|| (r.cue_id.clone(), list))
                }).collect();
                assert_eq!(found(Preset::Exact), plain, "{needle:?}");
            }
            // Folded: the same units side by side, a blank between two letters counting.
            let asked = Stream::of(&needle);
            if asked.is_empty() {
                continue;
            }
            let folded = found(Preset::Find);
            for r in &rows {
                let s = Stream::of(&r.text);
                let is_mark = |u: u32| matches!(u, 0x3099 | 0x309A);
                let letter = |u: u32| u < 0x2E80;
                let holds = (0..s.len()).any(|i| i + asked.len() <= s.len() && s.units[i..i + asked.len()] == asked.units[..] && !is_mark(s.units[i])
                    && s.units.get(i + asked.len()).is_none_or(|&u| !is_mark(u))
                    && (1..asked.len()).all(|k| !s.gap[i + k] || asked.gap[k] || !(letter(s.units[i + k]) && letter(s.units[i + k - 1]))));
                if holds {
                    assert!(folded.contains_key(&r.cue_id), "{needle:?} in {:?}", r.text);
                }
            }
        }
    }
}

/// Everything within a distance, and what follows something, by trying every pair.
#[test]
fn time_conditions_are_what_trying_every_pair_finds() {
    let mut d = Dice(11);
    let none = Glossary::default();
    let word = |t: &str| Node::Text(TextAsk { text: t.into(), how: Match::Preset(Preset::Exact), across_captions: false, ..Default::default() });
    for round in 0..300 {
        let rows: Vec<Row> = (0..30).map(|i| {
            let start = d.below(60_000) as i64;
            Row { cue_id: format!("c{i}"), text: d.pick(&["甲", "乙", "甲乙", "丙"]).to_string(), start_ms: start, end_ms: start + d.below(3000) as i64,
                speaker_id: d.pick(&["A", "B"]).to_string(), ..Default::default() }
        }).collect();
        let mut index = Index::new();
        index.reconcile(ProjectInfo { project_id: "p".into(), ..Default::default() }, rows.clone());
        let within = d.below(6000) as i64;
        let who = *d.pick(&[Who::Any, Who::Same, Who::Different]);
        let agree = |a: &Row, b: &Row| match who { Who::Any => true, Who::Same => a.speaker_id == b.speaker_id, Who::Different => a.speaker_id != b.speaker_id };
        let answer = |find: Node| -> Vec<Vec<String>> {
            run(&index, &none, &Query { limit: 10_000, ..Query::new(find) }, None, || Duration::ZERO).results.into_iter()
                .map(|r| { let mut ids: Vec<String> = r.captions.into_iter().map(|c| c.cue_id).collect(); ids.sort(); ids }).collect()
        };
        // Close: every pair near enough, without those that contain another one.
        let mut pairs: Vec<(i64, i64, Vec<String>)> = Vec::new();
        for a in rows.iter().filter(|r| r.text.contains('甲')) {
            for b in rows.iter().filter(|r| r.text.contains('乙')) {
                let apart = (b.start_ms - a.end_ms).max(a.start_ms - b.end_ms).max(0);
                if apart <= within && agree(a, b) {
                    let mut ids = vec![a.cue_id.clone(), b.cue_id.clone()];
                    ids.sort();
                    ids.dedup();
                    pairs.push((a.start_ms.min(b.start_ms), a.end_ms.max(b.end_ms), ids));
                }
            }
        }
        let shortest: Vec<Vec<String>> = pairs.iter().filter(|p| !pairs.iter().any(|q| (q.0, q.1) != (p.0, p.1) && q.0 >= p.0 && q.1 <= p.1)).map(|p| p.2.clone()).collect();
        let got = answer(Node::All { of: vec![word("甲"), word("乙")], within_ms: Some(within), speaker: who });
        for ids in &got {
            let times: Vec<_> = rows.iter().filter(|r| ids.contains(&r.cue_id)).map(|r| (&r.cue_id, &r.text, r.start_ms, r.end_ms, &r.speaker_id)).collect();
            assert!(shortest.contains(ids), "round {round}: {ids:?} is not one of {shortest:?}; {times:?} {who:?} {within}");
        }
        // Several pairs may cover exactly the same time; one of them is enough.
        for p in pairs.iter().filter(|p| shortest.contains(&p.2)) {
            let covered = got.iter().any(|ids| pairs.iter().any(|q| q.2 == *ids && (q.0, q.1) == (p.0, p.1)));
            assert!(covered, "round {round}: missing {p:?} in {got:?}, within {within} {who:?}");
        }
        // Then: 甲, and the next 乙 after it began.
        let got = answer(Node::Then { first: Box::new(word("甲")), next: Box::new(word("乙")), within_ms: within, speaker: who });
        let follows = |a: &Row, b: &Row| a.cue_id != b.cue_id && b.start_ms >= a.start_ms && b.start_ms <= a.end_ms + within && agree(a, b);
        for ids in &got {
            assert!(rows.iter().any(|a| rows.iter().any(|b| a.text.contains('甲') && b.text.contains('乙') && follows(a, b)
                && { let mut x = vec![a.cue_id.clone(), b.cue_id.clone()]; x.sort(); x == *ids })), "round {round}: {ids:?}");
        }
        let any = rows.iter().any(|a| a.text.contains('甲') && rows.iter().any(|b| b.text.contains('乙') && follows(a, b)));
        assert_eq!(any, !got.is_empty(), "round {round}");
    }
}
