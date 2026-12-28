//! Replacement: a person sees the very words that would change, and nothing that is protected changes.

use ss_core::query::{Expect, Level, Match, Preset, Scope, Status, TextAsk};
use ss_core::replace::{Confirm, Current, Except, Plan, Reason, ReplaceAsk, finish};
use ss_core::terms::{AliasRow, TermRow};
use ss_core::{Change, Engine, Glossary, GlossaryRows, Index, Node, ProjectInfo, Row, Update};
use std::collections::BTreeMap;

const TEXTS: [(&str, &str, &[&str]); 16] = [
    ("a", "迪莫和迪莫的朋友", &[]), ("b", "底墨来了", &[]), ("c", "敌毛也来了", &[]), ("d", "迪莫被锁住", &["locked"]), ("e", "迪莫的轨道锁住", &["speaker_locked"]),
    ("f", "迪莫人看过了", &["confirmed"]), ("g", "迪莫人改过了", &["manual"]), ("h", "迪莫很特别", &["special"]), ("i", "{\\fn迪莫体}你好迪莫", &[]),
    ("j", "公式 $迪莫+1$ 旁边的迪莫", &[]), ("k", "迪莫", &[]), ("l", "一百元", &[]), ("m", "100元", &[]), ("n", "我喜欢迪", &[]), ("o", "莫大的光荣", &[]),
    ("p", "BOSS 和 boss", &[]),
];

fn engine() -> Engine {
    let rows: Vec<Row> = TEXTS.iter().enumerate().map(|(i, (id, text, protect))| Row {
        cue_id: id.to_string(), text: text.to_string(), start_ms: i as i64 * 1000, end_ms: i as i64 * 1000 + 900,
        protect: protect.iter().map(|p| p.to_string()).collect(), ..Default::default()
    }).collect();
    let glossary = Glossary::new(GlossaryRows {
        terms: vec![TermRow { canonical: "迪莫".into(), aliases: vec![AliasRow::Plain("底墨".into()), AliasRow::Plain("敌毛".into())], category: String::new(), game: String::new() }],
        blocked: vec![("敌毛".into(), "迪莫".into()), ("迪莫".into(), "暖机".into())],
    });
    let engine = Engine::new(Index::new(), glossary);
    engine.update(Update::Reconcile { project: ProjectInfo { project_id: "p".into(), revision: 3, ..Default::default() }, rows });
    engine
}

fn find(text: &str, how: Preset) -> Node {
    Node::Text(TextAsk { text: text.into(), how: Match::Preset(how), across_captions: true, ..Default::default() })
}

fn ask(find: Node, replacement: &str) -> ReplaceAsk {
    ReplaceAsk { find, replacement: replacement.into(), scope: Scope::default(), expect: vec![Expect { project_id: "p".into(), epoch: String::new(), revision: 3 }] }
}

/// The project itself: what the index was told, unless somebody edited meanwhile.
fn project() -> BTreeMap<String, Current> {
    TEXTS.iter().map(|(id, text, protect)| (id.to_string(), Current { text: text.to_string(), protect: protect.iter().map(|p| p.to_string()).collect() })).collect()
}

fn yes(plan: &Plan, words: &[&str]) -> Confirm {
    Confirm { plan_id: plan.plan_id.clone(), surfaces: words.iter().map(|w| w.to_string()).collect(), ..Default::default() }
}

fn after(plan: &Plan, confirm: &Confirm, project: &BTreeMap<String, Current>) -> BTreeMap<String, String> {
    let done = finish(plan, confirm, |_, key| project.get(key).cloned());
    assert_eq!(done.error, None);
    done.values.into_iter().map(|v| (v.key, v.after)).collect()
}

fn words(plan: &Plan) -> Vec<(&str, Level, usize, bool)> {
    plan.surfaces.iter().map(|s| (s.text.as_str(), s.level, s.places, s.selected)).collect()
}

#[test]
fn only_the_very_words_are_chosen_beforehand() {
    let e = engine();
    let plan = e.plan(&ask(find("迪莫", Preset::Smart), "迪摩"), None);
    assert_eq!(plan.status, Status::Ok);
    // Every spelling that stands in the captions is its own line, as it is written there.
    assert_eq!(words(&plan)[0], ("迪莫", Level::Exact, 5, true));
    let others: Vec<_> = words(&plan).into_iter().skip(1).collect();
    assert_eq!(others, [("底墨", Level::KnownError, 1, false), ("敌毛", Level::KnownError, 1, false)]);
    let got = after(&plan, &yes(&plan, &["迪莫"]), &project());
    let want = [("a", "迪摩和迪摩的朋友"), ("i", "{\\fn迪莫体}你好迪摩"), ("j", "公式 $迪莫+1$ 旁边的迪摩"), ("k", "迪摩")];
    assert_eq!(got, want.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect());
}

#[test]
fn nothing_is_changed_that_was_not_confirmed() {
    let e = engine();
    let plan = e.plan(&ask(find("迪莫", Preset::Smart), "迪摩"), None);
    assert!(after(&plan, &yes(&plan, &[]), &project()).is_empty());
    assert_eq!(after(&plan, &yes(&plan, &["底墨"]), &project()), BTreeMap::from([("b".into(), "迪摩来了".into())]));
    // Words the plan did not show, and a confirmation of another plan, are refused.
    assert!(finish(&plan, &yes(&plan, &["迪墨"]), |_, _| None).error.is_some());
    let other = e.plan(&ask(find("迪莫", Preset::Smart), "迪墨"), None);
    assert!(finish(&plan, &yes(&other, &["迪莫"]), |_, key| project().get(key).cloned()).error.is_some());
    let mut forged = plan.clone();
    forged.surfaces[0].to = "别的".into();
    assert!(finish(&forged, &yes(&plan, &["迪莫"]), |_, key| project().get(key).cloned()).error.is_some());
}

#[test]
fn single_places_can_be_taken_out() {
    let e = engine();
    let plan = e.plan(&ask(find("迪莫", Preset::Exact), "迪摩"), None);
    let mut confirm = yes(&plan, &["迪莫"]);
    confirm.except = vec![Except { project_id: "p".into(), key: "a".into(), from: Some(0) }, Except { project_id: "p".into(), key: "k".into(), from: None }];
    let got = after(&plan, &confirm, &project());
    assert_eq!((got.get("a").map(String::as_str), got.contains_key("k")), (Some("迪莫和迪摩的朋友"), false));
}

#[test]
fn protected_captions_are_listed_and_left_alone() {
    let e = engine();
    let plan = e.plan(&ask(find("迪莫", Preset::Smart), "迪摩"), None);
    let skipped: BTreeMap<&str, Reason> = plan.skipped.iter().map(|s| (s.key.as_str(), s.reason)).collect();
    assert_eq!(skipped, BTreeMap::from([("d", Reason::Locked), ("e", Reason::SpeakerLocked), ("f", Reason::Confirmed), ("g", Reason::Manual), ("h", Reason::Special),
        ("i", Reason::InsideMarkup), ("j", Reason::InsideMarkup), ("n", Reason::AcrossCaptions)]));
    assert_eq!(plan.skipped_by_reason[&Reason::InsideMarkup], 2);
    for key in ["d", "e", "f", "g", "h", "n", "o"] {
        assert!(plan.rows.iter().all(|r| r.key != key), "{key}");
    }
}

#[test]
fn a_pair_a_person_ruled_out_is_marked() {
    let e = engine();
    let plan = e.plan(&ask(find("底墨", Preset::Smart), "迪莫"), None);
    let blocked: Vec<(&str, bool)> = plan.surfaces.iter().map(|s| (s.text.as_str(), s.blocked)).collect();
    assert_eq!(blocked, [("底墨", false), ("敌毛", true)]);
    // Even the very word that was asked for is not ticked beforehand when the pair is ruled out.
    let plan = e.plan(&ask(find("迪莫", Preset::Exact), "暖机"), None);
    assert_eq!((plan.surfaces[0].blocked, plan.surfaces[0].selected), (true, false));
}

#[test]
fn what_changed_since_the_plan_stops_it() {
    let e = engine();
    let plan = e.plan(&ask(find("迪莫", Preset::Exact), "迪摩"), None);
    let mut now = project();
    now.get_mut("a").unwrap().text = "迪莫刚刚被改过".into();
    now.remove("k");
    now.get_mut("i").unwrap().protect = vec!["locked".into()];
    let confirm = yes(&plan, &["迪莫"]);
    let stopped = finish(&plan, &confirm, |_, key| now.get(key).cloned());
    assert!(stopped.error.is_some() && stopped.values.is_empty() && stopped.places == 0);
    let reasons: BTreeMap<&str, Reason> = stopped.refused.iter().map(|s| (s.key.as_str(), s.reason)).collect();
    assert_eq!(reasons, BTreeMap::from([("a", Reason::Changed), ("i", Reason::Locked), ("k", Reason::Missing)]));
    // With the person's word for it, the rest goes on.
    let partly = finish(&plan, &Confirm { partial: true, ..confirm }, |_, key| now.get(key).cloned());
    assert_eq!(partly.values.iter().map(|v| v.key.as_str()).collect::<Vec<_>>(), ["j"]);
    // A protection this engine has never heard of is still one.
    let strange = finish(&plan, &Confirm { partial: true, ..yes(&plan, &["迪莫"]) }, |_, key| project().get(key).cloned().map(|c| Current { protect: vec!["future".into()], ..c }));
    assert!(strange.values.is_empty());
}

#[test]
fn an_index_that_is_behind_makes_no_plan() {
    let e = engine();
    let late = ReplaceAsk { expect: vec![Expect { project_id: "p".into(), epoch: String::new(), revision: 4 }], ..ask(find("迪莫", Preset::Exact), "迪摩") };
    assert_eq!((e.plan(&late, None).status, e.plan(&late, None).rows.len()), (Status::Stale, 0));
    let silent = ReplaceAsk { expect: vec![], ..ask(find("迪莫", Preset::Exact), "迪摩") };
    assert_eq!(e.plan(&silent, None).status, Status::Invalid);
    e.update(Update::Apply { project_id: "p".into(), epoch: String::new(), base_revision: 3, revision: 4, changes: vec![Change::Remove { key: "a".into() }] });
    assert_eq!(e.plan(&late, None).rows.len(), 3);
}

#[test]
fn a_project_the_host_did_not_name_is_out_of_reach() {
    let e = engine();
    let row = Row { cue_id: "z".into(), text: "迪莫".into(), start_ms: 0, end_ms: 1, ..Default::default() };
    e.update(Update::Reconcile { project: ProjectInfo { project_id: "q".into(), ..Default::default() }, rows: vec![row] });
    let plan = e.plan(&ask(find("迪莫", Preset::Exact), "迪摩"), None);
    assert!(plan.rows.iter().all(|r| r.project_id == "p") && plan.rows.len() == 4);
}

#[test]
fn numbers_and_letters_show_how_they_are_written() {
    let e = engine();
    let plan = e.plan(&ask(find("100", Preset::Find), "200"), None);
    assert_eq!(words(&plan), [("100", Level::Exact, 1, true), ("一百", Level::Number, 1, false)]);
    let plan = e.plan(&ask(find("boss", Preset::Studio), "首领"), None);
    assert_eq!(words(&plan), [("boss", Level::Exact, 1, true), ("BOSS", Level::Case, 1, true)]);
    assert_eq!(after(&plan, &yes(&plan, &["BOSS"]), &project())["p"], "首领 和 boss");
}

#[test]
fn templates_work_as_in_python() {
    let e = engine();
    let regex = |pattern: &str, any_script| Node::Regex { pattern: pattern.into(), case_sensitive: false, any_script };
    let plan = e.plan(&ask(regex("(\\d+)(?P<unit>元)", false), "\\g<unit>\\1\\\\"), None);
    assert_eq!(after(&plan, &yes(&plan, &["100元"]), &project())["m"], "元100\\");
    // Look-behind needs the other engine; its groups count the same way.
    let plan = e.plan(&ask(regex("(?<=喜)(欢)", false), "<\\1>"), None);
    assert_eq!(after(&plan, &yes(&plan, &["欢"]), &project())["n"], "我喜<欢>迪");
    // Matching without 繁簡 still copies the characters that stand there.
    let plan = e.plan(&ask(regex("(光榮)", true), "[\\1]"), None);
    assert_eq!(after(&plan, &yes(&plan, &["光荣"]), &project())["o"], "莫大的[光荣]");
    for (pattern, to) in [("(a)", "\\2"), ("a", "\\g<x>"), ("a", "\\q"), ("(", "")] {
        assert_eq!(e.plan(&ask(regex(pattern, false), to), None).status, Status::Invalid, "{pattern} {to}");
    }
}

#[test]
fn a_caption_is_never_emptied() {
    let e = engine();
    let plan = e.plan(&ask(find("迪莫", Preset::Exact), ""), None);
    assert!(plan.skipped.iter().any(|s| s.key == "k" && s.reason == Reason::WouldBeEmpty));
    let got = after(&plan, &yes(&plan, &["迪莫"]), &project());
    assert_eq!((got["a"].as_str(), got.contains_key("k")), ("和的朋友", false));
}

#[test]
fn conditions_are_not_replaced() {
    let e = engine();
    assert_eq!(e.plan(&ask(Node::Speech {}, "x"), None).status, Status::Invalid);
    assert_eq!(e.plan(&ask(find("", Preset::Exact), "x"), None).status, Status::Invalid);
}
