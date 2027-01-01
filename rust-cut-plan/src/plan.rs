//! What the engine proposes, in source time. A plan never changes after it is made, so it is read only here.
use crate::json::{Object, canonical, sha, time, truthy, versioned};
use crate::{Error, Result, SCHEMA, VERSION, need};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

/// What a basis can name. Each is a text, or not there.
const BASIS: [&str; 3] = ["project_id", "revision", "captions_hash"];
/// Thousandths of confidence.
const SURE: i64 = 850;
const SOURCES: [&str; 6] = ["text", "audio", "picture", "danmaku", "person", "history"];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Keep,
    Remove,
    Review,
}

impl Action {
    pub(crate) fn read(value: Option<&Value>) -> Option<Self> {
        match value?.as_str()? {
            "keep" => Some(Self::Keep),
            "remove" => Some(Self::Remove),
            "review" => Some(Self::Review),
            _ => None,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Keep => "keep",
            Self::Remove => "remove",
            Self::Review => "review",
        }
    }
}

/// The part of a segment that decides something. Kind, reasons, evidence and the rest: `Plan::json`.
#[derive(Clone, Debug, PartialEq)]
pub struct Segment {
    pub id: String,
    pub start_ms: i64,
    pub end_ms: i64,
    pub action: Action,
    pub confidence: f64,
    pub doubtful: bool,
    pub lines_hash: String,
}

impl Segment {
    /// Sure enough to go without a person's yes. Counted as `plan_id` counts, so one name is one answer.
    pub fn sure(&self) -> bool {
        thousandths(self.confidence) >= SURE && !self.doubtful
    }
}

fn thousandths(confidence: f64) -> i64 {
    (confidence * 1000.0 + 0.5) as i64
}

fn basis_text(basis: Option<&Value>, key: &str) -> Result<String> {
    match basis.and_then(|b| b.get(key)) {
        Some(Value::String(text)) => Ok(text.clone()),
        other if !truthy(other) => Ok(String::new()),
        _ => Err(Error::new("basis", format!("{key} is not a text"))),
    }
}

/// A plan that has passed `check`. It is written back exactly as it was read, unknown fields included.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "Value", into = "Value")]
pub struct Plan {
    json: Value,
    id: String,
    source_id: String,
    segments: Vec<Segment>,
}

impl Plan {
    pub fn id(&self) -> &str {
        &self.id
    }
    pub fn source_id(&self) -> &str {
        &self.source_id
    }
    pub fn segments(&self) -> &[Segment] {
        &self.segments
    }
    pub fn segment(&self, id: &str) -> Option<&Segment> {
        self.segments.iter().find(|s| s.id == id)
    }
    pub(crate) fn by_id(&self) -> HashMap<&str, &Segment> {
        self.segments.iter().map(|s| (s.id.as_str(), s)).collect()
    }
    pub fn json(&self) -> &Value {
        &self.json
    }
    pub(crate) fn kind(&self, id: &str) -> Value {
        let rows = self.json.get("segments").and_then(Value::as_array);
        let row = rows.and_then(|r| r.iter().find(|s| s.get("id").is_some_and(|i| i == id)));
        let kind = row.and_then(|s| s.get("kind"));
        kind.cloned().unwrap_or_else(|| "".into())
    }
    /// Which captions it was made from, "" when it does not say.
    pub(crate) fn captions_hash(&self) -> String {
        basis_text(self.json.get("basis"), "captions_hash").unwrap_or_default()
    }
}

impl TryFrom<Value> for Plan {
    type Error = Error;
    fn try_from(json: Value) -> Result<Self> {
        let (id, source_id, segments) = read(&json)?;
        Ok(Self {
            json,
            id,
            source_id,
            segments,
        })
    }
}

impl From<Plan> for Value {
    fn from(plan: Plan) -> Self {
        plan.json
    }
}

/// The same place in the same recording has the same name, in every plan.
pub fn segment_id(source_id: &str, start_ms: i64, end_ms: i64) -> String {
    sha(&format!("{source_id}\n{start_ms}\n{end_ms}"), 16)
}

/// What a stretch said and when: (start, end, text) of each caption, in source time.
pub fn lines_hash<'a>(lines: impl IntoIterator<Item = (i64, i64, &'a str)>) -> String {
    let rows: Vec<_> = lines
        .into_iter()
        .map(|(a, b, text)| format!("{a}\t{b}\t{text}"))
        .collect();
    sha(&rows.join("\n"), 16)
}

/// One caption of the recording as it is now, in source time.
#[derive(Clone, Copy, Debug)]
pub struct Caption<'a> {
    pub id: &'a str,
    pub start_ms: i64,
    pub end_ms: i64,
    pub text: &'a str,
}

/// What `Options::lines_now` asks for: segment id -> hash of its captions as they are now. Pass every caption of the
/// recording. A segment names its captions by id; one the plan does not know counts where its middle falls.
pub fn lines_now(plan: &Plan, captions: &[Caption]) -> HashMap<String, String> {
    let rows = plan
        .json
        .get("segments")
        .and_then(Value::as_array)
        .map_or(&[][..], |r| r);
    let mut home = HashMap::new();
    for (n, row) in rows.iter().enumerate() {
        let named = row.get("lines").and_then(Value::as_array);
        for id in named.into_iter().flatten().filter_map(Value::as_str) {
            home.insert(id, n);
        }
    }
    let mut order: Vec<_> = captions.iter().collect();
    order.sort_by_key(|c| (c.start_ms, c.end_ms));
    let mut own = vec![Vec::new(); plan.segments.len()];
    for c in order {
        let middle = c.start_ms + (c.end_ms - c.start_ms) / 2;
        let there = plan.segments.partition_point(|s| s.start_ms <= middle);
        let n = home.get(c.id).copied().unwrap_or(there.saturating_sub(1));
        if let Some(segment) = own.get_mut(n) {
            segment.push((c.start_ms, c.end_ms, c.text));
        }
    }
    let name = |s: &Segment| s.id.clone();
    let hashes = own.into_iter().map(lines_hash);
    plan.segments.iter().map(name).zip(hashes).collect()
}

/// The name a plan should have: what it decides, not when or with which settings it was made.
/// Whole numbers and texts only, because no two languages write a fraction alike.
pub fn plan_id(plan: &Value) -> Result<String> {
    let missing = || Error::new("plan_id", "a plan is named by source, basis and segments");
    let source = plan.get("source").ok_or_else(missing)?;
    let mut data = vec![SCHEMA.into(), VERSION.into()];
    for key in ["source_id", "duration_ms"] {
        data.push(source.get(key).ok_or_else(missing)?.clone());
    }
    let basis = Some(plan.get("basis").ok_or_else(missing)?);
    for key in BASIS {
        data.push(basis_text(basis, key)?.into());
    }
    let rows = plan.get("segments").and_then(Value::as_array);
    let rows = rows.ok_or_else(missing)?.iter().map(|s| {
        let confidence = thousandths(s.get("confidence")?.as_f64()?);
        let doubts = truthy(s.get("doubts"));
        let (id, action, lines) = (s.get("id")?, s.get("action")?, s.get("lines_hash")?);
        Some(json!([id, action, confidence, doubts, lines]))
    });
    let rows: Option<Value> = rows.collect();
    data.push(rows.ok_or_else(missing)?);
    Ok(sha(&canonical(&data.into()), 24))
}

/// The first thing that is wrong with a plan, if anything is.
pub fn check(plan: &Value) -> Result<()> {
    read(plan).map(drop)
}

fn read(plan: &Value) -> Result<(String, String, Vec<Segment>)> {
    let map = plan.as_object();
    let map = map.ok_or_else(|| Error::new("schema", "not a cut plan"))?;
    versioned(map, SCHEMA, "cut plan")?;
    let source = map.get("source").and_then(Value::as_object);
    let source_id = source.and_then(|s| s.get("source_id")?.as_str());
    let source_id = source_id
        .filter(|s| !s.is_empty())
        .ok_or_else(|| Error::new("source", "no source"))?;
    let duration = time(
        source.and_then(|s| s.get("duration_ms")),
        "time",
        "duration",
    )?;
    let rows = map.get("segments").and_then(Value::as_array);
    let rows = rows
        .filter(|r| !r.is_empty())
        .ok_or_else(|| Error::new("segments", "no segments"))?;
    let (mut at, mut ids, mut segments) = (0, HashSet::new(), Vec::with_capacity(rows.len()));
    for row in rows {
        let s = segment(row, source_id, at)?;
        ids.insert(s.id.clone());
        details(row, &s)?;
        at = s.end_ms;
        segments.push(s);
    }
    need(
        at == duration,
        "coverage",
        "segments stop before the end, or run past it",
    )?;
    for (row, s) in rows.iter().zip(&segments) {
        let named = row.get("needs").is_none_or(|needs| {
            needs.as_array().is_some_and(|needs| {
                let mut names = needs.iter().map(Value::as_str);
                names.all(|n| n.is_some_and(|n| ids.contains(n)))
            })
        });
        need(named, "needs", "a need names no segment")?;
        need(
            !s.lines_hash.is_empty(),
            "lines_hash",
            "a segment without lines_hash",
        )?;
    }
    need(
        map.get("basis").is_some_and(Value::is_object),
        "basis",
        "no basis",
    )?;
    let id = map.get("plan_id").and_then(Value::as_str);
    let id = id
        .filter(|id| !id.is_empty())
        .ok_or_else(|| Error::new("plan_id", "a plan without plan_id"))?;
    need(
        id == plan_id(plan)?,
        "plan_id",
        "the plan was changed after it was made",
    )?;
    Ok((id.into(), source_id.into(), segments))
}

fn segment(row: &Value, source_id: &str, at: i64) -> Result<Segment> {
    let row = object_ref(row)?;
    let start_ms = time(row.get("start_ms"), "time", "start")?;
    let end_ms = time(row.get("end_ms"), "time", "end")?;
    need(
        start_ms == at && end_ms > start_ms,
        "tiling",
        format!("segments do not tile the recording at {at}"),
    )?;
    let action = Action::read(row.get("action"));
    let action = action.ok_or_else(|| Error::new("action", "unknown action"))?;
    let text = |key| row.get(key).and_then(Value::as_str).unwrap_or_default();
    need(
        text("id") == segment_id(source_id, start_ms, end_ms),
        "id",
        "a segment is not named after its place",
    )?;
    Ok(Segment {
        id: text("id").into(),
        start_ms,
        end_ms,
        action,
        confidence: unit(row, "confidence").unwrap_or(f64::NAN),
        doubtful: truthy(row.get("doubts")),
        lines_hash: text("lines_hash").into(),
    })
}

/// Everything a person reads before saying yes has to be there.
fn details(row: &Value, s: &Segment) -> Result<()> {
    let row = object_ref(row)?;
    for key in ["score", "confidence"] {
        need(
            unit(row, key).is_some(),
            "range",
            format!("{key} outside 0..1"),
        )?;
    }
    let reason = row.get("reason").and_then(Value::as_str);
    need(
        reason.is_some_and(|r| !r.is_empty()),
        "reason",
        "a segment without a reason",
    )?;
    for (side, edge) in [("start", s.start_ms), ("end", s.end_ms)] {
        let slack = row.get("slack").and_then(|k| k.get(side)?.as_array());
        let holds = match slack.map(Vec::as_slice) {
            Some([lo, hi]) => {
                lo.as_i64().is_some_and(|lo| lo <= edge) && hi.as_i64().is_some_and(|hi| edge <= hi)
            }
            _ => false,
        };
        need(holds, "slack", format!("slack does not hold the {side}"))?;
    }
    let evidence = row.get("evidence");
    need(truthy(evidence), "evidence", "a segment without evidence")?;
    let known = evidence.and_then(Value::as_array).is_some_and(|rows| {
        let mut sources = rows.iter().map(|e| e.get("source")?.as_str());
        sources.all(|s| s.is_some_and(|s| SOURCES.contains(&s)))
    });
    need(known, "evidence_source", "unknown evidence source")
}

fn object_ref(row: &Value) -> Result<&Object> {
    let row = row.as_object();
    row.ok_or_else(|| Error::new("segment", "segment is not an object"))
}

fn unit(row: &Object, key: &str) -> Option<f64> {
    let x = row.get(key)?.as_f64()?;
    (0.0..=1.0).contains(&x).then_some(x)
}
