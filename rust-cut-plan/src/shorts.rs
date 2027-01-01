//! Separate clips a plan offers beside its cut. An offer only: the segments of the plan do not know them.
use crate::clips::Clip;
use crate::json::time;
use crate::plan::{Plan, segment_id};
use crate::{Error, Result, need};
use serde_json::Value;

const CLASS: &str = "clips";

/// One clip: spans of the source in order, that may lie minutes apart.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Short {
    pub title: String,
    /// What a stranger has to read first, as words on the picture. May be empty.
    pub card: String,
    pub parts: Vec<(i64, i64)>,
    /// A span that can be shown before the parts.
    pub hook: Option<(i64, i64)>,
    source_id: String,
}

/// `notes.clips`, best first. A plan without any offers none.
pub fn shorts(plan: &Plan) -> Result<Vec<Short>> {
    let rows = match plan.json().get("notes").and_then(|n| n.get("clips")) {
        None | Some(Value::Null) => return Ok(Vec::new()),
        Some(Value::Array(rows)) => rows,
        Some(_) => return Err(Error::new(CLASS, "clips is not a list")),
    };
    rows.iter().map(|row| read(plan, row)).collect()
}

fn read(plan: &Plan, row: &Value) -> Result<Short> {
    need(row.is_object(), CLASS, "a clip is not an object")?;
    let end = plan.segments().last().map_or(0, |s| s.end_ms);
    let parts = match given(row, "parts") {
        None => vec![times(row.get("start_ms"), row.get("end_ms"), end)?],
        Some(Value::Array(parts)) if !parts.is_empty() => {
            let parts = parts.iter().map(|p| span(p, end));
            parts.collect::<Result<Vec<_>>>()?
        }
        Some(_) => return Err(Error::new(CLASS, "a clip without parts")),
    };
    let ordered = parts
        .iter()
        .zip(parts.iter().skip(1))
        .all(|(x, y)| x.1 <= y.0);
    need(ordered, CLASS, "parts out of order")?;
    Ok(Short {
        title: words(row, "title")?,
        card: words(row, "card")?,
        hook: given(row, "hook").map(|h| span(h, end)).transpose()?,
        source_id: plan.source_id().to_owned(),
        parts,
    })
}

fn given<'a>(row: &'a Value, key: &str) -> Option<&'a Value> {
    row.get(key).filter(|v| !v.is_null())
}

fn words(row: &Value, key: &str) -> Result<String> {
    match given(row, key) {
        None => Ok(String::new()),
        Some(Value::String(text)) => Ok(text.clone()),
        Some(_) => Err(Error::new(CLASS, format!("{key} is not a text"))),
    }
}

fn span(value: &Value, end: i64) -> Result<(i64, i64)> {
    match value.as_array().map(Vec::as_slice) {
        Some([a, b]) => times(Some(a), Some(b), end),
        _ => Err(Error::new(CLASS, "a part is not two times")),
    }
}

fn times(a: Option<&Value>, b: Option<&Value>, end: i64) -> Result<(i64, i64)> {
    let (a, b) = (time(a, CLASS, "part")?, time(b, CLASS, "part")?);
    need(a < b && b <= end, CLASS, "a part is not in the recording")?;
    Ok((a, b))
}

impl Short {
    /// A timeline of its own: the parts one after another from nought. `without`: parts a person took out.
    pub fn lane(&self, cold_open: bool, without: &[usize]) -> Vec<Clip> {
        let open = self.hook.filter(|_| cold_open).map(|h| ("open-", h));
        let parts = self.parts.iter().enumerate();
        let parts = parts
            .filter(|(n, _)| !without.contains(n))
            .map(|(_, p)| ("", *p));
        let mut at = 0;
        let place = |(lead, (a, b)): (&str, (i64, i64))| {
            let start = at;
            at += b - a;
            Clip {
                id: format!("{lead}{}", segment_id(&self.source_id, a, b)),
                source_id: self.source_id.clone(),
                source_in_ms: a,
                source_out_ms: b,
                timeline_in_ms: start,
                timeline_out_ms: at,
                extra: Default::default(),
            }
        };
        open.into_iter().chain(parts).map(place).collect()
    }
}
