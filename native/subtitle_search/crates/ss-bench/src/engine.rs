//! What only this engine answers: its levels, conditions of time and sound, whole questions; and how good the levels are.

use crate::corpus::{Dice, corpus, needles, terms};
use crate::{machine, memory, ms, root, spread};
use serde_json::{Map, Value, json};
use ss_core::nl::Moment;
use ss_core::query::*;
use ss_core::terms::AliasRow;
use ss_core::{Change, Engine, Glossary, Index, Node, ProjectInfo, Query, Row, Update};
use std::time::Instant;

fn text(t: &str, how: Match) -> Node {
    Node::Text(TextAsk { text: t.into(), how, across_captions: true, ..Default::default() })
}

pub fn queries(count: usize) -> Value {
    let corpus = corpus(&root(), count).unwrap();
    let mut index = Index::new();
    index.reconcile(corpus.info.clone(), corpus.rows.iter().cloned());
    let engine = Engine::new(index, Glossary::new(terms(&root()).unwrap()));
    let kinds: std::collections::HashMap<&str, Vec<String>> = needles(&corpus).into_iter().collect();
    let (two, names) = (&kinds["two"], &kinds["names"]);
    let at = corpus.rows[count / 2].start_ms;
    let mut out = Map::new();
    let mut time = |name: &str, list: Vec<Query>| {
        let (mut times, mut found) = (Vec::new(), 0usize);
        let began = Instant::now();
        for round in 0..3 {
            for q in &list {
                if times.len() >= 5 && began.elapsed().as_secs_f64() > 2.5 {
                    break;
                }
                let t = Instant::now();
                let answer = engine.search(q, None);
                times.push(ms(t));
                assert_eq!(answer.status, Status::Ok, "{:?} {q:?}", answer.error);
                if round == 0 {
                    found += answer.total;
                }
            }
        }
        let mut row = spread(times);
        row["found_on_average"] = json!(found as f64 / list.len() as f64);
        out.insert(name.into(), row);
    };
    let each = |list: &[String], how: Preset| -> Vec<Query> { list.iter().take(60).map(|t| Query::new(text(t, Match::Preset(how)))).collect() };
    let level = |list: &[String], level: Level| -> Vec<Query> { list.iter().take(60).map(|t| Query::new(text(t, Match::Levels(vec![level])))).collect() };
    for (label, how) in [("exact", Preset::Exact), ("studio", Preset::Studio), ("find", Preset::Find), ("smart", Preset::Smart), ("all", Preset::All)] {
        time(&format!("names, {label}"), each(names, how));
        time(&format!("two characters, {label}"), each(two, how));
    }
    for (label, l) in [("pinyin", Level::Homophone), ("near sound", Level::NearSound), ("asr", Level::Asr), ("fuzzy", Level::Fuzzy)] {
        time(&format!("names, only {label}"), level(names, l));
    }
    let list = |v: &[&str]| -> Vec<String> { v.iter().map(|s| s.to_string()).collect() };
    time("typed pinyin", each(&list(&["dimo", "jineng", "huoyan", "xiaoxin", "zhunbei", "jingling", "dengyixia", "fangyu"]), Preset::Smart));
    time("typed initials", each(&list(&["xlg", "jnb", "dyx", "zhb", "wmxq"]), Preset::Smart));
    let regex = |p: &str| Query::new(Node::Regex { pattern: p.into(), case_sensitive: false, any_script: false });
    time("regex with words in it", ["第.{1,3}次", "血量只剩\\d+%", "(boss|critical) ?hit", "我先.+，你去", "谢谢(你|大家)的礼物"].map(regex).to_vec());
    time("regex without words", ["\\d+", "[a-z]{4,}", "^.{4}$"].map(regex).to_vec());
    time("regex that looks back", ["(.)\\1{3,}", "(?<!第)三次", "(..)\\1"].map(regex).to_vec());
    let near = |a: &String, b: &String| Query::new(Node::All { of: vec![text(a, Match::Preset(Preset::Smart)), text(b, Match::Preset(Preset::Smart))], within_ms: Some(10_000), speaker: Who::Any });
    time("two words within ten seconds", names.iter().zip(names.iter().skip(1)).take(30).map(|(a, b)| near(a, b)).collect());
    let laugh = || Box::new(Node::Sound { kinds: vec!["laugh".into()], confirmed_only: false, written: true });
    time("somebody speaks, others laugh", vec![Query::new(Node::Then { first: Box::new(Node::By { of: Box::new(Node::Speech {}), speakers: vec!["S02".into()], not_speakers: vec![] }),
        next: laugh(), within_ms: 3000, speaker: Who::Different })]);
    time("all laughter", vec![Query::new(*laugh())]);
    time("repeated sentences", vec![Query::new(Node::Repeats { min_count: 2, min_length: 4, by: RepeatBy::default() })]);
    time("similar sentences", (0..20).map(|i| Query::new(Node::Similar { text: Some(corpus.rows[i * 7 % count].text.clone()), project_id: None, key: None, min_score: 0.5 })).collect());
    let moment = Moment { project_id: Some("bench".into()), at_ms: Some(at), ..Default::default() };
    let asked = |q: &str| engine.understand(q, &moment).query;
    time("question: 刚才说的那个BOSS", vec![asked("刚才说的那个BOSS")]);
    time("question: first introduction", names.iter().take(20).map(|n| asked(&format!("{n}第一次介绍"))).collect());

    // Reopening when the project was edited elsewhere: everything is compared, little is indexed.
    let mut rows = corpus.rows.clone();
    let t = Instant::now();
    engine.update(Update::Reconcile { project: ProjectInfo { revision: 2, ..corpus.info.clone() }, rows: rows.clone() });
    out.insert("compare a whole unchanged project, ms".into(), json!(ms(t)));
    let mut d = Dice(3);
    for _ in 0..count / 100 {
        let i = d.below(count);
        rows[i].text += "改";
    }
    let t = Instant::now();
    engine.update(Update::Reconcile { project: ProjectInfo { revision: 3, ..corpus.info.clone() }, rows: rows.clone() });
    out.insert("compare a whole project with 1% changed, ms".into(), json!(ms(t)));
    let stats = engine.stats();
    let t = Instant::now();
    engine.compact();
    out.insert("compact, ms".into(), json!(ms(t)));
    // Half the film moves by a second, as after a cut in the middle.
    let mut times = Vec::new();
    for i in 0..5 {
        let t = Instant::now();
        engine.update(Update::Apply { project_id: "bench".into(), epoch: "run".into(), base_revision: 3 + i, revision: 4 + i, changes: vec![Change::Shift { delta_ms: 1000, from_ms: Some(at), speaker_id: None }] });
        times.push(ms(t));
    }
    out.insert("move the second half, ms".into(), spread(times));
    json!({ "machine": machine(), "captions": count, "memory_mb": memory("VmRSS"), "stats": stats, "queries_ms": out })
}

/// The pairs people confirmed in game_profiles.json: what was said, and what a recognizer wrote. Without the glossary, does
/// a search for the name find the wrong writing? And how many captions of a corpus without that name does it drag in?
pub fn quality() -> Value {
    let rows = terms(&root()).unwrap();
    let mut pairs: Vec<(String, String)> = rows.terms.iter().flat_map(|t| t.aliases.iter().map(|a| match a { AliasRow::Plain(a) | AliasRow::Kind { text: a, .. } => (t.canonical.clone(), a.clone()) }))
        .filter(|(a, b)| [a, b].iter().all(|t| t.chars().count() >= 2 && t.chars().all(|c| ('\u{4e00}'..'\u{9fff}').contains(&c)))).collect();
    pairs.sort();
    pairs.dedup();
    let frames = ["我们先去找", "那个", "刚才说的", "你看", "他用了"];
    let tails = ["在哪里啊", "真的很强", "又来了", "怎么打", "吧"];
    let mut index = Index::new();
    let heard: Vec<Row> = pairs.iter().enumerate().map(|(i, (_, b))| Row {
        cue_id: format!("p{i}"), text: format!("{}{b}{}", frames[i % 5], tails[i / 5 % 5]), start_ms: i as i64 * 5000, end_ms: i as i64 * 5000 + 2000, ..Default::default()
    }).collect();
    index.reconcile(ProjectInfo { project_id: "heard".into(), ..Default::default() }, heard);
    // Captions that say other things. Those that hold any name or writing of the pairs are left out, so every hit is a mistake.
    let crowd: Vec<Row> = corpus(&root(), 40_000).unwrap().rows.into_iter().filter(|r| pairs.iter().all(|(a, b)| !r.text.contains(a.as_str()) && !r.text.contains(b.as_str()))).collect();
    let crowd_size = crowd.len();
    index.reconcile(ProjectInfo { project_id: "crowd".into(), ..Default::default() }, crowd);
    let engine = Engine::new(index, Glossary::default());
    let mut out = Vec::new();
    let mut missed = Vec::new();
    let sets: [(&str, Match); 9] = [
        ("exact", Match::Preset(Preset::Exact)), ("find", Match::Preset(Preset::Find)), ("only homophone", Match::Levels(vec![Level::Homophone])),
        ("only near_sound", Match::Levels(vec![Level::NearSound])), ("only asr", Match::Levels(vec![Level::Asr])), ("only fuzzy", Match::Levels(vec![Level::Fuzzy])),
        ("homophone + near_sound + asr", Match::Levels(vec![Level::Homophone, Level::NearSound, Level::Asr])), ("smart", Match::Preset(Preset::Smart)), ("all", Match::Preset(Preset::All)),
    ];
    for (name, how) in sets {
        let (mut found, mut wrong, mut clean) = (0, 0, 0);
        let mut worst: Vec<(usize, &str, String)> = Vec::new();
        for (i, (said, wrote)) in pairs.iter().enumerate() {
            // The whole index at once, as a person would ask it.
            let answer = engine.search(&Query { limit: 10_000, ..Query::new(text(said, how.clone())) }, None);
            assert!(answer.total <= 10_000);
            let hit = answer.results.iter().any(|r| r.project_id == "heard" && r.captions.iter().any(|c| c.cue_id == format!("p{i}")));
            found += hit as usize;
            if !hit && name == "all" {
                missed.push(format!("{said}→{wrote}"));
            }
            let strays: Vec<&str> = answer.results.iter().filter(|r| r.project_id == "crowd").map(|r| r.captions[0].spans[0].text.as_str()).collect();
            let stray = strays.len();
            worst.push((stray, said, strays.iter().step_by(stray / 5 + 1).copied().collect::<Vec<_>>().join(" ")));
            wrong += stray;
            clean += (stray == 0) as usize;
        }
        worst.sort_by(|a, b| b.cmp(a));
        worst.dedup();
        worst.truncate(6);
        out.push(json!({ "levels": name, "found": found, "of": pairs.len(), "recall": (found as f64 / pairs.len() as f64 * 1000.0).round() / 1000.0,
            "strays_per_question": (wrong as f64 / pairs.len() as f64 * 100.0).round() / 100.0, "questions_without_strays": clean,
            "worst": worst }));
    }
    json!({ "pairs": pairs.len(), "other_captions": crowd_size, "levels": out, "missed_by_all": missed })
}
