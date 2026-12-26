//! Questions about a game stream, with the captions a person would expect. The questions and answers are data:
//! scenarios/cases.jsonl, about scenarios/stream.2byteproj.

use serde_json::Value;
use ss_core::nl::Moment;
use ss_core::query::{Match, Scope, Status, TextAsk};
use ss_core::{Applied, Engine, Glossary, Node, Query, Update};
use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;

fn root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn engine() -> Engine {
    let source = ss_files::read(&root().join("scenarios/stream.2byteproj")).unwrap();
    let glossary = Glossary::new(ss_files::read_glossary(&root().join("../.."), &[]).unwrap());
    let engine = Engine::new(Default::default(), glossary);
    assert!(matches!(engine.update(Update::Reconcile { project: source.info, rows: source.rows }), Applied::Applied { .. }));
    engine
}

fn strings(v: &Value) -> Option<Vec<String>> {
    v.as_array().map(|l| l.iter().map(|s| s.as_str().unwrap().to_string()).collect())
}

/// What is wrong with the answer to one case; empty when nothing is.
fn check(engine: &Engine, case: &Value) -> Vec<String> {
    let known = ["about", "text", "match", "find", "ask", "layers", "languages", "speakers", "sources", "from_ms", "to_ms", "at_ms", "key", "cues", "has", "not",
        "first", "groups", "spans", "levels", "sounds", "status", "total", "across", "notes", "rule"];
    let mut wrong: Vec<String> = case.as_object().unwrap().keys().filter(|k| !known.contains(&k.as_str())).map(|k| format!("unknown field {k}")).collect();
    let mut rules = Vec::new();
    let mut query = if let Some(question) = case["ask"].as_str() {
        let moment = Moment { at_ms: case["at_ms"].as_i64(), key: case["key"].as_str().map(String::from), ..Default::default() };
        let read = engine.understand(question, &moment);
        rules = read.rules.clone();
        println!("   {question} → {}", read.explain.join("；"));
        read.query
    } else if let Some(text) = case["text"].as_str() {
        let how: Match = serde_json::from_value(case["match"].clone()).unwrap();
        Query::new(Node::Text(TextAsk { text: text.into(), how, across_captions: true, ..Default::default() }))
    } else {
        Query::new(serde_json::from_value(case["find"].clone()).unwrap())
    };
    if case["ask"].is_null() {
        query.scope = Scope {
            layers: serde_json::from_value(case["layers"].clone()).unwrap(), languages: strings(&case["languages"]), speakers: strings(&case["speakers"]),
            sources: strings(&case["sources"]), from_ms: case["from_ms"].as_i64(), to_ms: case["to_ms"].as_i64(), ..Default::default()
        };
    }
    // The contract is JSON: a query and an answer must survive it.
    let query: Query = serde_json::from_str(&serde_json::to_string(&query).unwrap()).unwrap();
    let answer = engine.search(&query, None);
    assert_eq!(serde_json::from_str::<ss_core::Answer>(&serde_json::to_string(&answer).unwrap()).unwrap(), answer);
    let status: Status = case.get("status").map_or(Status::Ok, |s| serde_json::from_value(s.clone()).unwrap());
    if answer.status != status {
        wrong.push(format!("status {:?} {:?}", answer.status, answer.error));
    }
    let keys: BTreeSet<String> = answer.results.iter().flat_map(|r| r.captions.iter().map(|c| c.key.clone())).collect();
    let set = |v: &Value| strings(v).map(|l| l.into_iter().collect::<BTreeSet<_>>());
    if let Some(want) = set(&case["cues"]).filter(|w| *w != keys) {
        wrong.push(format!("missing {:?}, extra {:?}", want.difference(&keys).collect::<Vec<_>>(), keys.difference(&want).collect::<Vec<_>>()));
    }
    if let Some(missing) = set(&case["has"]).map(|w| w.difference(&keys).cloned().collect::<Vec<_>>()).filter(|m| !m.is_empty()) {
        wrong.push(format!("missing {missing:?} in {keys:?}"));
    }
    if let Some(extra) = set(&case["not"]).map(|w| w.intersection(&keys).cloned().collect::<Vec<_>>()).filter(|m| !m.is_empty()) {
        wrong.push(format!("must not find {extra:?}"));
    }
    if let Some(first) = case["first"].as_str().filter(|f| answer.results.first().is_none_or(|r| r.captions.iter().all(|c| c.key != **f))) {
        wrong.push(format!("first is {:?}, not {first}", answer.results.first().map(|r| r.captions.iter().map(|c| &c.key).collect::<Vec<_>>())));
    }
    if let Some(want) = case["groups"].as_array() {
        let want: Vec<Vec<String>> = want.iter().map(|g| strings(g).unwrap()).collect();
        let got: Vec<Vec<String>> = answer.results.iter().map(|r| r.captions.iter().map(|c| c.key.clone()).collect()).collect();
        if want != got {
            wrong.push(format!("groups {got:?}, not {want:?}"));
        }
    }
    let mut spans: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
    let mut levels: BTreeMap<&str, Vec<Value>> = BTreeMap::new();
    for c in answer.results.iter().flat_map(|r| &r.captions) {
        for s in &c.spans {
            spans.entry(&c.key).or_default().push(&s.text);
            levels.entry(&c.key).or_default().push(serde_json::to_value(s.level).unwrap());
            // Every span must be the characters it claims, in both ways of counting, inside the caption's time.
            let chars: String = c.text.chars().skip(s.chars[0] as usize).take((s.chars[1] - s.chars[0]) as usize).collect();
            let wide: Vec<u16> = c.text.encode_utf16().collect();
            let utf16 = String::from_utf16(&wide[s.utf16[0] as usize..s.utf16[1] as usize]).unwrap();
            if chars != s.text || utf16 != s.text || s.estimated_ms[0] < c.start_ms || s.estimated_ms[1] > c.end_ms {
                wrong.push(format!("span {s:?} of {:?}", c.text));
            }
        }
    }
    for (key, want) in case["spans"].as_object().into_iter().flatten() {
        let want = strings(want).unwrap();
        if spans.get(key.as_str()).is_none_or(|s| *s != want) {
            wrong.push(format!("spans of {key}: {:?}, not {want:?}", spans.get(key.as_str())));
        }
    }
    for (key, want) in case["levels"].as_object().into_iter().flatten() {
        if levels.get(key.as_str()).is_none_or(|l| !l.contains(want)) {
            wrong.push(format!("level of {key}: {:?}, not {want}", levels.get(key.as_str())));
        }
    }
    let sounds: BTreeSet<String> = answer.results.iter().flat_map(|r| r.sounds.iter().map(|s| s.id.clone())).collect();
    if let Some(want) = set(&case["sounds"]).filter(|w| *w != sounds) {
        wrong.push(format!("sounds {sounds:?}, not {want:?}"));
    }
    if let Some(total) = case["total"].as_u64().filter(|t| *t as usize != answer.total) {
        wrong.push(format!("{} results, not {total}", answer.total));
    }
    if case["across"].as_bool().is_some_and(|a| answer.results.iter().any(|r| r.across) != a) {
        wrong.push("across".into());
    }
    if let Some(notes) = strings(&case["notes"]).filter(|w| answer.results.first().is_none_or(|r| r.notes != *w)) {
        wrong.push(format!("notes {:?}, not {notes:?}", answer.results.first().map(|r| &r.notes)));
    }
    if let Some(rule) = case["rule"].as_str().filter(|r| !rules.iter().any(|x| x == r)) {
        wrong.push(format!("rules {rules:?}, not {rule}"));
    }
    wrong
}

#[test]
fn every_question_finds_what_a_person_expects() {
    let engine = engine();
    let cases: Vec<Value> = std::fs::read_to_string(root().join("scenarios/cases.jsonl")).unwrap().lines().map(|l| serde_json::from_str(l).unwrap()).collect();
    assert!(cases.len() >= 100, "{}", cases.len());
    let mut failed = Vec::new();
    for case in &cases {
        let wrong = check(&engine, case);
        if !wrong.is_empty() {
            failed.push(format!("{} {}\n      {}", case["about"], case.get("ask").or(case.get("text")).or(case.get("find")).unwrap(), wrong.join("\n      ")));
        }
    }
    assert!(failed.is_empty(), "{} of {} questions:\n   {}", failed.len(), cases.len(), failed.join("\n   "));
}
