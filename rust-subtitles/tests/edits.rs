use serde_json::{Value, json};
use tubai_subtitles::{Stamp, edit::*};
fn fixture() -> Value {
    json!({
     "cues":[{"id":"a","style_id":"s","text":"🦊回","start_ms":0,"end_ms":100,"evidence_refs":["r"],"extra":1},
     {"id":"b","style_id":"s","text":"家了","start_ms":100,"end_ms":200,"evidence_refs":["s"],"extra":2}],
     "studio_state":{"caption_timeline":{"instances":{
     "a":{"text":"🦊回","source_ms":[20,120],"words":[{"word_id":"w","char_start":0,"char_end":1,"start_ms":1,"end_ms":40,"text":"🦊"},{"id":"x","char_start":1,"char_end":2,"start_ms":50,"end_ms":95,"text":"回"}]},
     "b":{"text":"家了","words":[{"id":"y","char_start":0,"char_end":1,"start_ms":105,"end_ms":145,"text":"家"},{"id":"z","char_start":1,"char_end":2,"start_ms":151,"end_ms":187,"text":"了"}]}}}},
     "generation_metadata":{"translations":{"a":"fox","b":"home"},"translation_records":{"records":{"b":{"text":"home","source":"家了","keep":42}}}}
    })
}
fn plan(p: &Value, n: usize, a: Action) -> anyhow::Result<Value> {
    Selection {
        stamp: &Stamp {
            head: "a".into(),
            revision: 9,
        },
        state: p,
        rows: (0..n).map(|i| (i + 7, &p["cues"][i])).collect(),
    }
    .plan("b", a)
}
fn new(q: &Value, path: Value) -> &Value {
    &q["delta"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r[0] == path)
        .unwrap()[2][0]
}
fn receipt<'a>(q: &'a Value, id: &str) -> &'a Value {
    new(
        q,
        json!(["studio_state", "caption_timeline", "instances", id]),
    )
}
#[test]
fn word_length_and_original() {
    let p = fixture();
    let q = plan(
        &p,
        1,
        Action::Word {
            word_id: "w",
            text: "狐狸",
        },
    )
    .unwrap();
    assert_eq!(new(&q, json!(["cues", 7, "text"])), "狐狸回");
    assert_eq!(receipt(&q, "a")["words"][1]["char_start"], 2);
    assert_eq!(receipt(&q, "a")["words"][0]["end_ms"], 40);
    assert_eq!(receipt(&q, "a")["words"][0]["word_id"], "w");
    assert_eq!(p["cues"][0]["text"], "🦊回");
    assert!(
        plan(
            &p,
            1,
            Action::Word {
                word_id: "unknown",
                text: "!"
            }
        )
        .is_err()
    );
}
#[test]
fn transfer_and_languages() {
    let p = fixture();
    let mut parts = [
        Part {
            id: "a",
            start: 0,
            end: 50,
            until: 1,
            translation: Some("Fox"),
        },
        Part {
            id: "b",
            start: 50,
            end: 200,
            until: 4,
            translation: Some("went home"),
        },
    ];
    let q = plan(&p, 2, Action::Partition(&parts)).unwrap();
    assert_eq!(receipt(&q, "b")["words"][0]["id"], "x");
    assert_eq!(receipt(&q, "b")["words"][0]["char_start"], 0);
    assert_eq!(receipt(&q, "b")["words"][2]["end_ms"], 187);
    let record = new(
        &q,
        json!(["generation_metadata", "translation_records", "records", "b"]),
    );
    assert_eq!(
        *record,
        json!({"source":"回家了","text":"went home","keep":42})
    );
    let rows = q["delta"].as_array().unwrap().last().unwrap();
    assert_eq!(rows[3], 7);
    assert_eq!(rows[2][1]["extra"], 2);
    assert_eq!(rows[2][1]["evidence_refs"], json!(["r", "s"]));
    parts[0].translation = None;
    assert!(plan(&p, 2, Action::Partition(&parts)).is_err());
}
#[test]
fn crossing_word_is_not_fabricated() {
    let p = fixture();
    let parts = [
        Part {
            id: "a",
            start: 0,
            end: 20,
            until: 1,
            translation: Some("Fox"),
        },
        Part {
            id: "c",
            start: 20,
            end: 100,
            until: 2,
            translation: Some("back"),
        },
    ];
    let q = plan(&p, 1, Action::Partition(&parts)).unwrap();
    assert_eq!(receipt(&q, "a")["words"], json!([]));
    assert!(receipt(&q, "a")["needs_review"].is_string());
    assert_eq!(receipt(&q, "c")["words"][0]["id"], "x");
}
#[test]
fn batch_and_shift() {
    let p = fixture();
    let q = plan(&p, 2, Action::Shift(15)).unwrap();
    assert_eq!(receipt(&q, "a")["source_ms"], json!([20, 120]));
    assert_eq!(receipt(&q, "b")["words"][1]["start_ms"], 166);
    assert!(plan(&p, 2, Action::Shift(-1)).is_err());
    let q = plan(
        &p,
        2,
        Action::Replace {
            from: "家",
            to: "老家",
        },
    )
    .unwrap();
    assert!(
        q["delta"]
            .as_array()
            .unwrap()
            .iter()
            .all(|r| r[0][1] != 7 && r[0].as_array().unwrap().last().unwrap() != "a")
    );
    assert_eq!(receipt(&q, "b")["words"][1]["char_start"], 2);
}
#[test]
fn refuse_ambiguous_material() {
    let mut p = fixture();
    p["studio_state"]["term_word_overrides"] = json!({"a":[1]});
    assert!(plan(&p, 1, Action::Shift(1)).is_err());
    let mut p = fixture();
    p["cues"][0]["appearance_override"] = json!({"text_marks":[{}]});
    assert!(
        plan(
            &p,
            1,
            Action::Replace {
                from: "回",
                to: "來"
            }
        )
        .is_err()
    );
}
