#![allow(dead_code)]
// Adapter fixture only. Compile the actual production modules without editing them.
#[rustfmt::skip] #[path="../../rust-document/src/allocation.rs"] mod allocation;
#[rustfmt::skip] #[path="../../rust-document/src/ancestry.rs"] mod ancestry;
#[rustfmt::skip] #[path="../../rust-document/src/beside.rs"] mod beside;
use crate::model::{Document, Row, Track};
use serde::{Deserialize, Serialize};
use std::sync::Arc;
#[rustfmt::skip] #[path="../../rust-document/src/edit.rs"] mod edit;
#[rustfmt::skip] #[path="../../rust-document/src/fields.rs"] mod fields;
#[rustfmt::skip] #[path="../../rust-document/src/history.rs"] mod history;
#[rustfmt::skip] #[path="../../rust-document/src/listen.rs"] mod listen;
#[rustfmt::skip] #[path="../../rust-document/src/model.rs"] mod model;
#[rustfmt::skip] #[path="../../rust-document/src/playback.rs"] mod playback;
#[rustfmt::skip] #[path="../../rust-document/src/store.rs"] mod store;
#[rustfmt::skip] #[path="../../rust-document/src/studio.rs"] mod studio;
#[rustfmt::skip] #[path="../../rust-document/src/words.rs"] mod words;
#[rustfmt::skip] #[path="../../rust-document/src/studio_ticket.rs"] mod studio_ticket;
type RowEdit = (String, Option<Arc<Row>>, Option<Arc<Row>>);
#[derive(Default, Debug, Serialize, Deserialize)]
pub struct Delta {
    pub suffix: Option<(i64, i64)>,
    pub rows: Vec<RowEdit>,
    pub tracks: Vec<(String, Arc<Track>, Arc<Track>)>,
}
mod session {
    include!("../../rust-document/src/session.rs");
    impl Session {
        pub fn projected(
            &self,
            start: usize,
            rows: impl Iterator<Item = tubai_subtitles::Cue>,
        ) -> Value {
            Value::Array(
                rows.enumerate()
                    .map(|(n, c)| {
                        let mut v = row(&self.doc.rows[&format!("cue:{}", c.id)]);
                        v["index"] = json!(start + n);
                        v
                    })
                    .collect(),
            )
        }
        pub fn document(&self) -> &Document {
            &self.doc
        }
    }
}
use anyhow::{Context, Result};
use serde_json::{Value, json};
use std::{
    fs,
    io::{self, BufRead},
    time::{Duration, Instant},
};
use tubai_subtitles::{
    Cue, Filter, Fold, Index, Stamp,
    edit::{Action, Part, Selection},
};
fn stamp(v: u64, h: &str) -> Stamp {
    Stamp {
        head: h.into(),
        revision: v,
    }
}
fn hot(doc: &Document, r: &Row) -> Cue {
    Cue {
        id: r.id.as_str().into(),
        start: r.start,
        end: r.end,
        text: r.text.as_str().into(),
        speaker: r.extra["speaker_id"].as_str().unwrap_or(&r.track).into(),
        review: r.needs_a_look() || doc.status(r.source_id()) == "issue",
        translated: doc.translation(&r.id).is_some_and(|a| {
            a[0].as_str().is_some_and(|s| !s.is_empty())
                || a[1]["text"].as_str().is_some_and(|s| !s.is_empty())
        }),
    }
}
fn script() -> Result<Fold> {
    #[cfg(windows)]
    {
        Fold::chinese()
    }
    #[cfg(not(windows))]
    {
        Ok(Fold::new([('臺', '台'), ('灣', '湾')]))
    }
}
fn index(doc: &Document) -> Result<Index> {
    Index::build(
        stamp(0, "base"),
        doc.rows
            .values()
            .filter(|r| r.kind == "cue")
            .map(|r| hot(doc, r))
            .collect(),
        script()?,
    )
}
fn fixture(n: usize) -> Value {
    let cues:Vec<_>=(0..n).map(|i|json!({"id":format!("c{i}"),"start_ms":i*1000,"end_ms":i*1000+850,"text":"臺灣","speaker_id":"S00","style_id":"s","evidence_refs":["a"]})).collect();
    json!({"schema_version":1,"project_id":"test","media":{"path":"test.mp4","duration_ms":n*1000},"cues":cues,"speakers":[{"id":"S00","name":"A"}],"styles":[{"id":"s"}],"edit_sequence":null,"media_pool":[],"av_track_groups":[],"video_tracks":[],"audio_tracks":[],"studio_state":{"manual_caption_text":{},"cue_statuses":{},"caption_timeline":{"version":2,"instances":{"c0":{"display_interval":[0,850],"word_clock_offset_ms":0,"text":"臺灣","words":[{"id":"a","text":"臺","char_start":0,"char_end":1,"start_ms":10,"end_ms":350},{"id":"b","text":"灣","char_start":1,"char_end":2,"start_ms":450,"end_ms":800}]}}}},"generation_metadata":{"translations":{},"translation_records":{"target":"en","records":{}}}})
}
fn open(dir: &std::path::Path, p: &Value) -> Result<session::Session> {
    let f = dir.join("doc");
    fs::create_dir_all(&f)?;
    let path = f.join("project.json");
    fs::write(&path, serde_json::to_vec(p)?)?;
    let mut s = session::Session::open(&path)?;
    s.run(&json!({"op":"studio_bind","revision":0,"head":"base"}))?;
    Ok(s)
}
fn freeze(s: &mut session::Session, dir: &std::path::Path) -> Result<Value> {
    let p = dir.join(format!("studio-ticket-{}", s.revision()));
    fs::create_dir(&p)?;
    let start = Instant::now();
    s.run(&json!({"op":"studio_freeze","storage":true,"path":p,"revision":s.revision()}))?;
    while !p.join("sha256").exists() {
        anyhow::ensure!(
            start.elapsed() < Duration::from_secs(20) && !p.join("error").exists(),
            "ticket failed {:?}",
            fs::read_to_string(p.join("error"))
        );
        std::thread::sleep(Duration::from_millis(1));
    }
    Ok(
        json!({"us":start.elapsed().as_micros(),"bytes":fs::metadata(p.join("revision.json"))?.len()}),
    )
}
fn timed(mut f: impl FnMut() -> Value) -> u128 {
    let start = Instant::now();
    for _ in 0..200 {
        std::hint::black_box(f());
    }
    start.elapsed().as_nanos() / 200
}
fn compare(n: usize) -> Result<()> {
    let dir = tempfile::tempdir()?;
    let p = fixture(n);
    let mut s = open(dir.path(), &p)?;
    let mut idx = index(s.document())?;
    let v = stamp(0, "base");
    let view = idx.read(&v)?;
    let t = n * 500;
    let q = json!({"op":"range","revision":0,"start":t,"end":t+1});
    let page = json!({"op":"page","revision":0,"offset":n/2,"limit":64});
    let a = s.run(&q)?;
    assert_eq!(
        a[0]["id"],
        view.playing(t as i64).next().unwrap().id.as_ref()
    );
    let a = s.run(&page)?;
    assert_eq!(a[0]["id"], view.nth(n / 2).unwrap().id.as_ref());
    assert_eq!(s.projected(n / 2, view.page(n / 2, 64).into_iter()), a);
    assert_eq!(s.projected(n / 2, view.playing(t as i64)), s.run(&q)?);
    let old = timed(|| s.run(&q).unwrap());
    let new = timed(|| json!(view.playing(t as i64).collect::<Vec<_>>()));
    let op = timed(|| s.run(&page).unwrap());
    let np = timed(|| json!(view.page(n / 2, 64)));
    let same_page = timed(|| s.projected(n / 2, view.page(n / 2, 64).into_iter()));
    let same_point = timed(|| s.projected(n / 2, view.playing(t as i64)));
    let before = freeze(&mut s, dir.path())?;
    let edit = Selection {
        stamp: &v,
        state: &p,
        rows: vec![(n / 2, &p["cues"][n / 2])],
    }
    .plan(
        "typed",
        Action::Replace {
            from: "灣",
            to: "北",
        },
    )?;
    let start = Instant::now();
    let reply = s.run(&edit)?;
    let commit = start.elapsed().as_micros();
    let key = format!("cue:c{}", n / 2);
    let doc = s.document();
    let c = hot(doc, &doc.rows[&key]);
    assert_eq!(&*c.text, "臺北");
    let next: Stamp = serde_json::from_value(reply.clone())?;
    idx.accepted(&v, next.clone(), &[], vec![c])?;
    let after = freeze(&mut s, dir.path())?;
    let start = Instant::now();
    let undo =
        s.run(&json!({"op":"studio_checkout","revision":1,"parent":"typed","target":"base"}))?;
    let undo_us = start.elapsed().as_micros();
    let doc = s.document();
    let c = hot(doc, &doc.rows[&key]);
    assert_eq!(&*c.text, "臺灣");
    idx.accepted(&next, serde_json::from_value(undo)?, &[], vec![c])?;
    println!(
        "{}",
        json!({"n":n,"range_ns":[old,same_point,new],"page_ns":[op,same_page,np],"commit_us":commit,"undo_us":undo_us,"before":before,"after":after,"edit_bytes":serde_json::to_vec(&edit)?.len(),"history_bytes":reply["history_bytes"]})
    );
    Ok(())
}
fn verify() -> Result<()> {
    let p = fixture(3);
    let v = stamp(0, "base");
    let parts = [
        Part {
            id: "c0",
            until: 1,
            start: 0,
            end: 400,
            translation: None,
        },
        Part {
            id: "new",
            until: 2,
            start: 400,
            end: 850,
            translation: None,
        },
    ];
    let joined = [Part {
        id: "c0",
        until: 4,
        start: 0,
        end: 1850,
        translation: None,
    }];
    for (i, action) in [
        Action::Word {
            word_id: "a",
            text: "台",
        },
        Action::Shift(20),
        Action::Partition(&parts),
        Action::Translation("Taiwan"),
        Action::Partition(&joined),
        Action::Replace {
            from: "臺",
            to: "台",
        },
    ]
    .into_iter()
    .enumerate()
    {
        let dir = tempfile::tempdir()?;
        let mut s = open(dir.path(), &p)?;
        let mut rows = vec![(0, &p["cues"][0])];
        if i >= 4 {
            rows.push((1, &p["cues"][1]));
        }
        let snap = |s: &mut session::Session| {
            s.run(&json!({"op":"studio_snapshot","revision":s.revision()}))
        };
        let before = snap(&mut s)?;
        let q = Selection {
            stamp: &v,
            state: &p,
            rows,
        }
        .plan("edited", action)?;
        s.run(&q).with_context(|| format!("case {i}"))?;
        assert!(s.run(&q).is_err());
        let after = snap(&mut s)?;
        assert_ne!(before, after);
        let receipt = &after["studio_state"]["caption_timeline"]["instances"];
        match i {
            0 => assert_eq!(receipt["c0"]["words"][0]["text"], "台"),
            1 => assert_eq!(receipt["c0"]["words"][0]["start_ms"], 30),
            2 => assert_eq!(receipt["new"]["words"][0]["id"], "b"),
            3 => assert_eq!(after["generation_metadata"]["translations"]["c0"], "Taiwan"),
            4 => assert_eq!(after["cues"][0]["text"], "臺灣臺灣"),
            _ => assert_eq!(after["cues"][1]["text"], "台灣"),
        }
        s.run(&json!({"op":"studio_checkout","parent":"edited","target":"base","revision":1}))?;
        assert_eq!(snap(&mut s)?, before, "case {i}");
    }
    let mut locked = p.clone();
    locked["studio_state"]["locked_cue_ids"] = json!(["c0"]);
    let dir = tempfile::tempdir()?;
    let mut s = open(dir.path(), &locked)?;
    let q = Selection {
        stamp: &v,
        state: &locked,
        rows: vec![(0, &locked["cues"][0])],
    }
    .plan("locked", Action::Shift(10))?;
    assert!(s.run(&q).is_err());
    assert_eq!(s.revision(), 0);
    println!("Studio transactions verified");
    Ok(())
}
fn main() -> Result<()> {
    match std::env::args().nth(1).as_deref() {
        Some("compare") => {
            compare(1000)?;
            compare(10000)?;
            compare(100000)
        }
        Some("serve") => serve(),
        _ => verify(),
    }
}
fn serve() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let p = fixture(10000);
    let mut s = open(dir.path(), &p)?;
    drop(p);
    let mut idx = index(s.document())?;
    for line in io::stdin().lock().lines() {
        let q: Value = serde_json::from_str(&line?)?;
        let result = (|| -> Result<Value> {
            let stamp: Stamp = serde_json::from_value(q.clone())?;
            let v = idx.read(&stamp)?;
            let id = q["id"].as_str().unwrap_or("");
            Ok(match q["op"].as_str() {
                Some("page") => json!(v.page(q["offset"].as_u64().unwrap_or(0) as usize, 64)),
                Some("at") => json!(
                    v.playing(q["ms"].as_i64().context("ms")?)
                        .take(64)
                        .collect::<Vec<_>>()
                ),
                Some("find") => json!(v.search(
                    Filter {
                        terms: &[q["text"].as_str().context("text")?],
                        equivalent: true,
                        ..Default::default()
                    },
                    64
                )),
                Some("locate") => json!(v.get(id)),
                Some("panel") => {
                    let doc = s.document();
                    let key = format!("cue:{id}");
                    let r = doc.rows.get(&key).context("unknown cue")?;
                    json!({"row":doc.studio_row(&key,r)?,"translation":doc.translation(id),"status":doc.status(id)})
                }
                Some("replace") => {
                    let (rank, _) = v.get(id).context("id")?;
                    // Only for this sorted fixture. The authority validates file rank + ID.
                    let key = format!("cue:{id}");
                    let doc = s.document();
                    let r = &doc.rows[&key];
                    anyhow::ensure!(
                        doc.receipt(&key, r)?.is_null(),
                        "example edits plain rows only"
                    );
                    let row = json!({"id":id,"text":r.text,"start_ms":r.start,"end_ms":r.end});
                    let mut state = json!({"studio_state":{"manual_caption_text":{}}});
                    if let Some(m) = doc.wording(&key, r) {
                        state["studio_state"]["manual_caption_text"][id] = m;
                    }
                    let target = format!("e{}", stamp.revision + 1);
                    let cmd = Selection {
                        stamp: &stamp,
                        state: &state,
                        rows: vec![(rank, &row)],
                    }
                    .plan(
                        &target,
                        Action::Replace {
                            from: q["from"].as_str().context("from")?,
                            to: q["to"].as_str().context("to")?,
                        },
                    )?;
                    let receipt = s.run(&cmd)?;
                    let doc = s.document();
                    json!(idx.accepted(
                        &stamp,
                        serde_json::from_value(receipt)?,
                        &[],
                        vec![hot(doc, &doc.rows[&key])]
                    )?)
                }
                _ => anyhow::bail!("unknown op"),
            })
        })();
        println!(
            "{}",
            match result {
                Ok(v) => json!({"stamp":idx.stamp(),"data":v}),
                Err(e) => json!({"error":e.to_string()}),
            }
        );
    }
    Ok(())
}
