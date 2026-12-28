//! What an index may say when the project has moved on, and what a file on disk may do to it.

use ss_core::query::{Expect, Preset, State, Status};
use ss_core::store::OpenError;
use ss_core::{Applied, Change, Engine, Glossary, Index, ProjectInfo, Query, Row, Update};

fn rows(n: usize) -> Vec<Row> {
    (0..n).map(|i| Row { cue_id: format!("c{i}"), text: format!("迪莫第{i}次出现"), start_ms: i as i64 * 1000, end_ms: i as i64 * 1000 + 900, ..Default::default() }).collect()
}

fn info(epoch: &str, revision: u64) -> ProjectInfo {
    ProjectInfo { project_id: "p".into(), epoch: epoch.into(), revision, ..Default::default() }
}

fn engine() -> Engine {
    let engine = Engine::new(Index::new(), Glossary::default());
    engine.update(Update::Reconcile { project: info("run-1", 5), rows: rows(300) });
    engine
}

fn put(i: usize, text: &str) -> Change {
    Change::Put { row: Row { text: text.into(), ..rows(i + 1).pop().unwrap() } }
}

fn apply(engine: &Engine, epoch: &str, base: u64, to: u64, changes: Vec<Change>) -> Applied {
    engine.update(Update::Apply { project_id: "p".into(), epoch: epoch.into(), base_revision: base, revision: to, changes })
}

fn expecting(epoch: &str, revision: u64) -> Query {
    Query { expect: vec![Expect { project_id: "p".into(), epoch: epoch.into(), revision }], ..Query::text("迪莫", Preset::Exact) }
}

#[test]
fn an_answer_says_whether_it_is_about_what_the_host_holds() {
    let e = engine();
    let now = e.search(&expecting("run-1", 5), None);
    assert_eq!((now.status, now.projects[0].state, now.total), (Status::Ok, State::Current, 300));
    // The host typed one more character than the index heard of.
    let late = e.search(&expecting("run-1", 6), None);
    assert_eq!((late.status, late.projects[0].state, late.results.len()), (Status::Stale, State::Stale, 0));
    // Revisions of another run of the Studio count from somewhere else.
    assert_eq!(e.search(&expecting("run-2", 5), None).status, Status::Stale);
    // A host may ask for old results, and is told that they are old.
    let old = e.search(&Query { stale: ss_core::query::Stale::Report, ..expecting("run-1", 6) }, None);
    assert_eq!((old.status, old.projects[0].state, old.total), (Status::Ok, State::Stale, 300));
    // Without saying what it holds, a host gets results marked as unchecked.
    assert_eq!(e.search(&Query::text("迪莫", Preset::Exact), None).projects[0].state, State::Unchecked);
    let gone = Query { expect: vec![Expect { project_id: "other".into(), epoch: String::new(), revision: 1 }], ..Query::text("迪莫", Preset::Exact) };
    assert_eq!((e.search(&gone, None).status, e.search(&gone, None).projects[0].state), (Status::Stale, State::Missing));
}

#[test]
fn edits_that_do_not_start_from_what_the_index_holds_change_nothing() {
    let e = engine();
    for (epoch, base) in [("run-1", 4), ("run-1", 6), ("run-2", 5)] {
        assert!(matches!(apply(&e, epoch, base, base + 1, vec![put(0, "别的")]), Applied::OutOfSync { index_revision: Some(5), .. }));
    }
    assert!(matches!(e.update(Update::Apply { project_id: "new".into(), epoch: String::new(), base_revision: 0, revision: 1, changes: vec![] }), Applied::OutOfSync { index_revision: None, .. }));
    assert_eq!(e.search(&expecting("run-1", 5), None).total, 300);
    // The way back is the whole project; what did not change is not indexed again.
    let mut all = rows(300);
    all[7].text = "改过了".into();
    let done = e.update(Update::Reconcile { project: info("run-2", 1), rows: all });
    assert_eq!(done, Applied::Applied { revision: 1, inserted: 0, retexted: 1, retimed: 0, removed: 0, unchanged: 299 });
    assert_eq!(e.search(&expecting("run-2", 1), None).total, 299);
}

#[test]
fn a_batch_is_applied_whole_or_not_at_all() {
    let e = engine();
    let bad = [
        vec![put(0, "甲"), Change::Remove { key: "nobody".into() }],
        vec![put(0, "甲"), Change::Retime { key: "c1".into(), start_ms: 10, end_ms: 5 }],
        vec![put(0, "甲"), Change::Protect { key: "c1".into(), protect: vec!["unheard of".into()] }],
        vec![Change::Remove { key: "c1".into() }, Change::Remove { key: "c1".into() }],
        vec![put(0, "甲"), Change::Put { row: Row { cue_id: String::new(), ..Default::default() } }],
    ];
    for changes in bad {
        assert!(matches!(apply(&e, "run-1", 5, 6, changes.clone()), Applied::Invalid { .. }), "{changes:?}");
        assert_eq!((e.search(&expecting("run-1", 5), None).status, e.search(&expecting("run-1", 5), None).total), (Status::Ok, 300));
    }
    // Removed and put again within one batch is fine.
    assert!(matches!(apply(&e, "run-1", 5, 6, vec![Change::Remove { key: "c1".into() }, put(1, "回来了"), Change::Retime { key: "c1".into(), start_ms: 0, end_ms: 1 }]), Applied::Applied { .. }));
    assert_eq!(e.search(&expecting("run-1", 6), None).total, 299);
}

#[test]
fn a_project_with_two_rows_of_one_key_is_refused_whole() {
    let e = Engine::new(Index::new(), Glossary::default());
    let mut twice = rows(3);
    twice[2].cue_id = "c0".into();
    assert!(matches!(e.update(Update::Reconcile { project: info("", 1), rows: twice }), Applied::Invalid { .. }));
    assert_eq!(e.search(&expecting("", 1), None).projects[0].state, State::Missing);
    assert_eq!(e.stats().captions, 0);
}

#[test]
fn pages_belong_to_one_state_of_the_index() {
    let e = engine();
    let first = e.search(&Query { limit: 100, ..expecting("run-1", 5) }, None);
    let mut keys: Vec<String> = first.results.iter().map(|r| r.captions[0].key.clone()).collect();
    let mut cursor = first.cursor.clone();
    while let Some(at) = cursor {
        let page = e.search(&Query { limit: 100, cursor: Some(at), ..expecting("run-1", 5) }, None);
        assert_eq!((page.status, page.total), (Status::Ok, 300));
        keys.extend(page.results.iter().map(|r| r.captions[0].key.clone()));
        cursor = page.cursor;
    }
    assert_eq!(keys, (0..300).map(|i| format!("c{i}")).collect::<Vec<_>>());
    // The page after an edit would repeat or lose results.
    apply(&e, "run-1", 5, 6, vec![Change::Remove { key: "c0".into() }]);
    let next = Query { limit: 100, cursor: first.cursor.clone(), ..expecting("run-1", 6) };
    assert_eq!((e.search(&next, None).status, e.search(&next, None).results.len()), (Status::CursorExpired, 0));
    let other = Query { limit: 100, cursor: first.cursor, ..Query::text("别的", Preset::Exact) };
    assert_eq!(e.search(&other, None).status, Status::Invalid);
}

#[test]
fn a_cancelled_search_says_so() {
    let stop = std::sync::atomic::AtomicBool::new(true);
    let answer = engine().search(&expecting("run-1", 5), Some(&stop));
    assert_eq!((answer.status, answer.results.len()), (Status::Cancelled, 0));
}

#[test]
fn a_damaged_file_is_never_opened() {
    let folder = std::env::temp_dir().join(format!("ss-damage-{}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    let path = folder.join("a.ssidx");
    let e = engine();
    e.save(&path).unwrap();
    assert_eq!(Engine::open(&path, Glossary::default()).unwrap_or_else(|e| panic!("{e}")).search(&expecting("run-1", 5), None).total, 300);
    let whole = std::fs::read(&path).unwrap();
    // One bit anywhere, or an end anywhere.
    for i in (0..whole.len()).step_by(whole.len() / 400 + 1) {
        let mut bytes = whole.clone();
        bytes[i] ^= 0x10;
        std::fs::write(&path, &bytes).unwrap();
        assert!(matches!(Index::open(&path), Err(OpenError::Damaged(_) | OpenError::Outdated)), "bit at {i}");
        std::fs::write(&path, &whole[..i]).unwrap();
        assert!(matches!(Index::open(&path), Err(OpenError::Damaged(_))), "cut at {i}");
    }
    // A failed save leaves the old file alone.
    std::fs::write(&path, &whole).unwrap();
    assert!(e.save(&folder.join("missing/b.ssidx")).is_err());
    assert_eq!(std::fs::read(&path).unwrap(), whole);
    assert_eq!(std::fs::read_dir(&folder).unwrap().count(), 1);
    std::fs::remove_dir_all(&folder).unwrap();
}

#[test]
fn compaction_waits_for_nobody_and_loses_nothing() {
    let e = engine();
    for i in 0..200 {
        apply(&e, "run-1", 5 + i, 6 + i, vec![put(i as usize % 50, &format!("迪莫改了{i}次"))]);
    }
    assert!(e.stats().dead > 0);
    let before = e.search(&Query { limit: 1000, ..expecting("run-1", 205) }, None);
    assert!(e.compact());
    assert_eq!((e.stats().dead, e.stats().recent), (0, 0));
    let after = e.search(&Query { limit: 1000, ..expecting("run-1", 205) }, None);
    assert_eq!((before.total, before.results), (after.total, after.results));
}

#[test]
fn a_level_a_text_cannot_be_asked_at_is_refused() {
    let e = engine();
    // An empty list of results would look as if nothing were there.
    for levels in ["[\"meaning\"]", "[\"exact\",\"meaning\"]", "[\"similar\"]", "[\"event\"]", "[\"pattern\"]", "[]"] {
        let query: Query = serde_json::from_str(&format!(r#"{{"find":{{"kind":"text","text":"迪莫","match":{levels}}}}}"#)).unwrap();
        let answer = e.search(&query, None);
        assert_eq!((answer.status, answer.total), (Status::Invalid, 0), "{levels}");
        assert!(answer.error.unwrap().starts_with("match: "), "{levels}");
    }
}
