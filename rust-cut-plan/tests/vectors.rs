//! The files `make_vectors.py` writes from `highlight_engine/contract.py`. Equal means equal: hashes included.
use serde_json::{Map, Value, json};
use std::collections::HashMap;
use twobyte_cut_plan::*;

fn file(name: &str) -> Value {
    let folder = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../research/game-highlight-intelligence/vectors/"
    );
    let text = std::fs::read_to_string(format!("{folder}{name}.json")).unwrap();
    serde_json::from_str(&text).unwrap()
}

/// Runs every case and names the ones that fail.
fn each(name: &str, least: usize, run: impl Fn(&Value) -> (Value, Value)) {
    let cases = file(name);
    let cases = cases.as_array().unwrap();
    assert!(cases.len() >= least, "{name}: only {} cases", cases.len());
    let mut wrong = Vec::new();
    for case in cases {
        let (got, want) = run(case);
        if got != want {
            wrong.push(format!("{}\n   got {got}\n  want {want}", case["name"]));
        }
    }
    assert!(wrong.is_empty(), "{name}:\n{}", wrong.join("\n"));
}

fn result<T>(value: Result<T>, show: impl FnOnce(T) -> Value) -> Value {
    match value {
        Ok(v) => json!({ "ok": show(v) }),
        Err(e) => json!({ "error": e.class() }),
    }
}

fn plan(value: &Value) -> Plan {
    Plan::try_from(value.clone()).unwrap()
}

fn read<T: TryFrom<Value, Error = Error>>(value: &Value) -> Result<T> {
    T::try_from(value.clone())
}

fn clips(value: &Value) -> Vec<Clip> {
    serde_json::from_value(value.clone()).unwrap()
}

fn spans(value: &Value) -> Vec<Span> {
    serde_json::from_value(value.clone()).unwrap()
}

fn hashes(value: &Value) -> Option<HashMap<String, String>> {
    serde_json::from_value(value.clone()).unwrap()
}

fn said(value: &Value) -> Result<Option<Decisions>> {
    match value {
        Value::Null => Ok(None),
        v => read(v).map(Some),
    }
}

fn show_conflicts(rows: &[Conflict]) -> Value {
    let show = |c: &Conflict| {
        let mut row = json!(c.span);
        row["why"] = c.why.as_str().into();
        row
    };
    rows.iter().map(show).collect()
}

fn change(plan: &mut Value, path: &[Value], value: Option<&Value>) {
    let (last, before) = path.split_last().unwrap();
    let mut at = plan;
    for key in before {
        at = match key.as_str() {
            Some(k) => &mut at[k],
            None => &mut at[key.as_u64().unwrap() as usize],
        };
    }
    match (value, last.as_str()) {
        (Some(v), Some(k)) => at[k] = v.clone(),
        (Some(v), None) => at[last.as_u64().unwrap() as usize] = v.clone(),
        (None, _) => drop(at.as_object_mut().unwrap().remove(last.as_str().unwrap())),
    }
}

#[test]
fn plans_are_checked_alike() {
    let plans = file("plans");
    each("check", 95, |case| {
        let mut p = plans[case["plan"].as_str().unwrap()].clone();
        if let Some(path) = case["path"].as_array() {
            change(&mut p, path, case.get("value"));
        }
        (result(check(&p), |()| Value::Null), case["result"].clone())
    });
}

#[test]
fn plans_come_back_as_they_were() {
    for (name, json) in file("plans").as_object().unwrap() {
        let p = plan(json);
        assert_eq!(serde_json::to_value(&p).unwrap(), *json, "{name}");
        assert_eq!(p.json().to_string(), json.to_string(), "{name}");
        assert_eq!(plan_id(json).unwrap(), p.id(), "{name}");
    }
}

#[test]
fn names_and_hashes() {
    let (ids, plans) = (file("ids"), file("plans"));
    let rows = |key: &str| ids[key].as_array().unwrap().clone();
    for r in rows("segment_id") {
        let (a, b) = (
            r["start_ms"].as_i64().unwrap(),
            r["end_ms"].as_i64().unwrap(),
        );
        assert_eq!(segment_id(r["source_id"].as_str().unwrap(), a, b), r["id"]);
    }
    for r in rows("plan_id") {
        let name = r["plan"].as_str().unwrap();
        assert_eq!(plan_id(&plans[name]).unwrap(), r["id"], "{name}");
    }
    for r in rows("lines_hash") {
        let lines: Vec<(i64, i64, String)> = serde_json::from_value(r["lines"].clone()).unwrap();
        let hash = lines_hash(lines.iter().map(|(a, b, t)| (*a, *b, t.as_str())));
        assert_eq!(hash, r["hash"]);
    }
    for (n, r) in rows("rows_hash").iter().enumerate() {
        let read = clips(&r["clips"]);
        assert_eq!(rows_hash(&read), r["hash"], "rows_hash {n}");
        assert_eq!(json!(read), r["clips"]);
    }
    for r in rows("clips_hash") {
        assert_eq!(clips_hash(&clips(&r["clips"])), r["hash"]);
    }
}

#[test]
fn decisions_are_written_alike() {
    let plans = file("plans");
    each("decide", 10, |case| {
        let p = plan(&plans[case["plan"].as_str().unwrap()]);
        let run = || {
            let (mut d, mut back) = (Decisions::new(&p), Vec::new());
            for step in case["steps"].as_array().unwrap() {
                let s = &p.segments()[step[0].as_u64().unwrap() as usize];
                let edge = |n: usize, own: i64| step.get(n).and_then(Value::as_i64).unwrap_or(own);
                let verdict = match step[1].as_str() {
                    None => {
                        back.push(d.take_back(&s.id));
                        continue;
                    }
                    Some("accept") => Verdict::Accept,
                    Some("reject") => Verdict::Reject,
                    Some("adjust") => Verdict::Adjust {
                        start_ms: edge(2, s.start_ms),
                        end_ms: edge(3, s.end_ms),
                    },
                    // The type has no fourth verdict; a document that has one is refused.
                    Some(other) => {
                        d.decide(&p, &s.id, Verdict::Accept, "t")?;
                        let mut doc = json!(d);
                        doc["decisions"][0]["verdict"] = other.into();
                        read::<Decisions>(&doc)?;
                        continue;
                    }
                };
                d.decide(&p, &s.id, verdict, "t")?;
            }
            assert_eq!(read::<Decisions>(&json!(d))?, d);
            Ok(json!({ "decisions": d, "taken_back": back }))
        };
        (result(run(), |v| v), case["result"].clone())
    });
}

#[test]
fn cuts_are_the_same() {
    let plans = file("plans");
    each("cuts", 90, |case| {
        let p = plan(&plans[case["plan"].as_str().unwrap()]);
        let take = match case["take"].as_str().unwrap() {
            "accepted" => Take::Accepted,
            "sure" => Take::Sure,
            _ => Take::All,
        };
        let got = said(&case["decisions"]).and_then(|d| {
            if let Some(d) = &d {
                assert_eq!(json!(d), case["decisions"]);
            }
            cuts(&p, d.as_ref(), take)
        });
        (result(got, |s| json!(s)), case["result"].clone())
    });
}

#[test]
fn conflicts_are_the_same() {
    let plans = file("plans");
    each("conflicts", 40, |case| {
        let p = plan(&plans[case["plan"].as_str().unwrap()]);
        let now = hashes(&case["lines_now"]);
        let got = conflicts(
            &p,
            &spans(&case["spans"]),
            &clips(&case["clips"]),
            now.as_ref(),
        );
        (result(got, |c| show_conflicts(&c)), case["result"].clone())
    });
}

#[test]
fn applying_is_the_same() {
    let plans = file("plans");
    each("apply", 80, |case| {
        let run = || -> Result<Value> {
            let p = plan(&plans[case["plan"].as_str().unwrap()]);
            let before = case["clips"].as_array().unwrap().iter().map(read);
            let before: Vec<Clip> = before.collect::<Result<_>>()?;
            let (now, d) = (hashes(&case["lines_now"]), said(&case["decisions"])?);
            let options = Options {
                lines_now: now.as_ref(),
                expect: case["expect"].as_str(),
                decisions: d.as_ref(),
            };
            match apply(&p, &spans(&case["spans"]), &before, options) {
                Err(e @ Error::Invalid { .. }) => Err(e),
                Err(e) => Ok(
                    json!({"ok": false, "why": e.class(), "clips": before, "conflicts": [],
                                    "cut": [], "cut_ms": 0, "holes": [], "undo": null}),
                ),
                Ok(done) => {
                    let back = undo(&done.clips, &done.undo).unwrap();
                    assert_eq!(json!(back), case["undone"]["clips"]);
                    assert_eq!(read::<Receipt>(&json!(done.undo)).unwrap(), done.undo);
                    refuses_after_any_change(&done);
                    Ok(
                        json!({"ok": true, "why": "", "clips": done.clips, "cut": done.cut,
                              "conflicts": show_conflicts(&done.conflicts), "cut_ms": done.cut_ms, "holes": done.holes, "undo": done.undo}),
                    )
                }
            }
        };
        (result(run(), |v| v), case["result"].clone())
    });
}

#[test]
fn undoing_is_the_same() {
    each("undo", 10, |case| {
        let now = clips(&case["clips"]);
        let got = match undo(&now, &read(&case["receipt"]).unwrap()) {
            Ok(back) => json!({"ok": true, "why": "", "clips": back}),
            Err(e) => json!({"ok": false, "why": e.class(), "clips": now}),
        };
        (json!({ "ok": got }), case["result"].clone())
    });
}

fn refuses_after_any_change(done: &Applied) {
    let refused = |clips: &[Clip]| undo(clips, &done.undo) == Err(Error::TimelineChanged);
    let Some(last) = done.clips.len().checked_sub(1) else {
        return;
    };
    let mut other = done.clips.clone();
    other[last].timeline_out_ms += 1;
    assert!(refused(&other));
    other = done.clips.clone();
    other[last].extra.insert("gain".into(), json!(9));
    assert!(refused(&other));
    assert!(refused(&done.clips[1..]));
}

#[test]
fn words_carried_over() {
    each("carry_over", 12, |case| {
        let d = read::<Decisions>(&case["decisions"]);
        let got = d.and_then(|d| carry_over(&plan(&case["old"]), &d, &plan(&case["new"])));
        (result(got, show_carried), case["result"].clone())
    });
}

fn show_carried((pins, again): (Vec<Pin>, Vec<Again>)) -> Value {
    let pins: Vec<_> = pins
        .iter()
        .map(|p| json!([p.start_ms, p.end_ms, p.stays]))
        .collect();
    let again: Vec<_> = again
        .iter()
        .map(|a| {
            let mut row = json!(a.decision);
            row["why"] = a.why.as_str().into();
            row
        })
        .collect();
    json!({ "pins": pins, "again": again })
}

fn some_plan() -> Plan {
    plan(&file("plans")["simple"])
}

#[test]
fn unknown_fields_survive() {
    let p = some_plan();
    let mut d = Decisions::new(&p);
    let edges = Verdict::Adjust {
        start_ms: 1,
        end_ms: 2,
    };
    d.decide(&p, &p.segments()[1].id, edges, "").unwrap();
    assert!(d.decide(&p, "gone", edges, "").is_err());
    let mut doc = json!(d);
    doc["by"] = json!({"who": 1.50});
    doc["decisions"][0]["note"] = json!(["字", null]);
    assert_eq!(json!(read::<Decisions>(&doc).unwrap()), doc);
    let clip: Value = serde_json::from_str(
        r#"{"id":"a","source_id":"s","source_in_ms":0,"source_out_ms":9,"timeline_in_ms":0,"timeline_out_ms":9,"locked":null,"rate":1.0,"x":1.50}"#,
    )
    .unwrap();
    assert_eq!(json!(read::<Clip>(&clip).unwrap()), clip);
}

#[test]
fn bad_clips_are_an_error() {
    let good = json!({"id":"a","source_id":"s","source_in_ms":0,"source_out_ms":9,"timeline_in_ms":0,"timeline_out_ms":9});
    for (key, value) in [
        ("id", json!(5)),
        ("source_in_ms", json!(10)),
        ("source_out_ms", json!(9.0)),
        ("timeline_in_ms", json!(-1)),
        ("timeline_out_ms", json!(i64::MAX)),
        ("source_id", Value::Null),
    ] {
        let mut bad = good.clone();
        bad[key] = value;
        assert_eq!(read::<Clip>(&bad).unwrap_err().class(), "clip", "{key}");
    }
    for bad in [
        json!(null),
        json!([]),
        json!("x"),
        Value::Object(Map::new()),
    ] {
        assert!(read::<Plan>(&bad).is_err() && read::<Decisions>(&bad).is_err());
        assert!(read::<Clip>(&bad).is_err() && read::<Receipt>(&bad).is_err());
        assert!(plan_id(&bad).is_err());
    }
    // Built by hand instead of read: still an error, not an overflow.
    let mut wild: Clip = read(&good).unwrap();
    wild.timeline_in_ms = i64::MIN;
    assert!(apply(&some_plan(), &[], &[wild], Options::default()).is_err());
}

#[test]
fn what_the_captions_are_now() {
    each("lines_now", 8, |case| {
        let rows: Vec<(String, i64, i64, String)> =
            serde_json::from_value(case["lines"].clone()).unwrap();
        let rows: Vec<Caption> = rows
            .iter()
            .map(|(id, a, b, text)| Caption {
                id,
                start_ms: *a,
                end_ms: *b,
                text,
            })
            .collect();
        (
            json!(lines_now(&plan(&case["plan"]), &rows)),
            case["now"].clone(),
        )
    });
}

#[test]
fn separate_clips_are_the_same() {
    let show =
        |s: &Short| json!({ "title": s.title, "card": s.card, "parts": s.parts, "hook": s.hook });
    each("shorts", 21, |case| {
        let found = shorts(&plan(&case["plan"]));
        let lanes = |rows: Vec<Short>| {
            let both = |s: &Short| json!([s.lane(false, &[]), s.lane(true, &[1])]);
            rows.iter().map(both).collect()
        };
        (
            json!([
                result(found.clone(), |rows| rows.iter().map(show).collect()),
                result(found, lanes)
            ]),
            json!([case["shorts"], case["lanes"]]),
        )
    });
}
