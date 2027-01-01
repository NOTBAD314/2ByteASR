//! What a person said to a plan, and the source spans that follow from it.
use crate::json::{Object, object, take_text, take_time, time, versioned};
use crate::plan::{Action, Plan};
use crate::{DECISIONS, Error, Result, VERSION, need};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashMap;

/// `Adjust` is a yes with other edges.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Verdict {
    Accept,
    Reject,
    Adjust { start_ms: i64, end_ms: i64 },
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "Value", into = "Value")]
pub struct Decision {
    pub segment_id: String,
    pub start_ms: i64,
    pub end_ms: i64,
    pub action: Action,
    pub verdict: Verdict,
    /// `kind`, `at` (when it was said, in the caller's words) and whatever this version does not know.
    /// Never read here, always written back.
    pub extra: Object,
}

impl TryFrom<Value> for Decision {
    type Error = Error;
    fn try_from(value: Value) -> Result<Self> {
        const CLASS: &str = "decision";
        let mut row = object(value, CLASS, "decision")?;
        let action = Action::read(row.get("action"));
        let action = action.ok_or_else(|| Error::new(CLASS, "a decision on an unknown action"))?;
        row.remove("action");
        let segment_id = take_text(&mut row, "segment_id", CLASS)?;
        need(!segment_id.is_empty(), CLASS, "a decision on nothing")?;
        let verdict = take_text(&mut row, "verdict", "verdict")?;
        need(
            ["accept", "reject", "adjust"].contains(&verdict.as_str()),
            "verdict",
            format!("verdict {verdict:?}"),
        )?;
        let start_ms = take_time(&mut row, "start_ms", CLASS)?;
        let end_ms = take_time(&mut row, "end_ms", CLASS)?;
        let verdict = match verdict.as_str() {
            "accept" => Verdict::Accept,
            "reject" => Verdict::Reject,
            _ => {
                let start_ms = take_time(&mut row, "to_start_ms", "edges")?;
                let end_ms = take_time(&mut row, "to_end_ms", "edges")?;
                need(start_ms < end_ms, "edges", "adjusted edges")?;
                Verdict::Adjust { start_ms, end_ms }
            }
        };
        Ok(Self {
            segment_id,
            start_ms,
            end_ms,
            action,
            verdict,
            extra: row,
        })
    }
}

impl From<Decision> for Value {
    fn from(d: Decision) -> Self {
        let mut row = d.extra;
        let mut put = |key: &str, value: Value| row.insert(key.into(), value);
        put("segment_id", d.segment_id.into());
        put("start_ms", d.start_ms.into());
        put("end_ms", d.end_ms.into());
        put("action", d.action.as_str().into());
        let verdict = match d.verdict {
            Verdict::Accept => "accept",
            Verdict::Reject => "reject",
            Verdict::Adjust { start_ms, end_ms } => {
                put("to_start_ms", start_ms.into());
                put("to_end_ms", end_ms.into());
                "adjust"
            }
        };
        put("verdict", verdict.into());
        row.into()
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "Value", into = "Value")]
pub struct Decisions {
    pub plan_id: String,
    pub decisions: Vec<Decision>,
    /// `source_id` and whatever this version does not know.
    pub extra: Object,
}

impl TryFrom<Value> for Decisions {
    type Error = Error;
    fn try_from(value: Value) -> Result<Self> {
        let mut map = object(value, "schema", "the decisions document")?;
        versioned(&map, DECISIONS, "decisions document")?;
        map.remove("schema");
        map.remove("version");
        let Some(Value::Array(rows)) = map.remove("decisions") else {
            return Err(Error::new("decision", "no list of decisions"));
        };
        let rows = rows.into_iter().map(Decision::try_from);
        Ok(Self {
            decisions: rows.collect::<Result<_>>()?,
            plan_id: take_text(&mut map, "plan_id", "other_plan")?,
            extra: map,
        })
    }
}

impl From<Decisions> for Value {
    fn from(d: Decisions) -> Self {
        let mut map = d.extra;
        map.insert("schema".into(), DECISIONS.into());
        map.insert("version".into(), VERSION.into());
        map.insert("plan_id".into(), d.plan_id.into());
        let rows: Vec<Value> = d.decisions.into_iter().map(Value::from).collect();
        map.insert("decisions".into(), rows.into());
        map.into()
    }
}

impl Decisions {
    pub fn new(plan: &Plan) -> Self {
        let source = ("source_id".to_string(), plan.source_id().into());
        Self {
            plan_id: plan.id().into(),
            decisions: Vec::new(),
            extra: Object::from_iter([source]),
        }
    }

    /// The latest word on a segment of this plan replaces an earlier one.
    pub fn decide(
        &mut self,
        plan: &Plan,
        segment_id: &str,
        verdict: Verdict,
        at: &str,
    ) -> Result<()> {
        self.belong_to(plan)?;
        let segment = plan.segment(segment_id);
        let segment = segment.ok_or_else(|| Error::new("other_plan", "no such segment"))?;
        if let Verdict::Adjust { start_ms, end_ms } = verdict {
            time(Some(&start_ms.into()), "edges", "adjusted start")?;
            time(Some(&end_ms.into()), "edges", "adjusted end")?;
            need(start_ms < end_ms, "edges", "adjusted edges")?;
        }
        self.take_back(&segment.id);
        self.decisions.push(Decision {
            segment_id: segment.id.clone(),
            start_ms: segment.start_ms,
            end_ms: segment.end_ms,
            action: segment.action,
            verdict,
            extra: Object::from_iter([
                ("kind".to_string(), plan.kind(segment_id)),
                ("at".to_string(), at.into()),
            ]),
        });
        Ok(())
    }

    /// False when nothing had been said about it.
    pub fn take_back(&mut self, segment_id: &str) -> bool {
        let before = self.decisions.len();
        self.decisions.retain(|d| d.segment_id != segment_id);
        self.decisions.len() != before
    }

    pub(crate) fn belong_to(&self, plan: &Plan) -> Result<()> {
        need(
            self.plan_id == plan.id(),
            "other_plan",
            "the decisions belong to another plan",
        )
    }

    fn by_segment(&self) -> HashMap<&str, &Decision> {
        let rows = self.decisions.iter();
        rows.map(|d| (d.segment_id.as_str(), d)).collect()
    }

    /// Source spans a person wants to stay.
    pub(crate) fn kept(&self, plan: &Plan) -> Vec<(i64, i64)> {
        let said = self.by_segment();
        let spans = plan.segments().iter().filter_map(|s| {
            match (said.get(s.id.as_str())?.verdict, s.action) {
                (Verdict::Adjust { start_ms, end_ms }, Action::Keep) => Some((start_ms, end_ms)),
                (Verdict::Reject, Action::Remove | Action::Review) => Some((s.start_ms, s.end_ms)),
                _ => None,
            }
        });
        spans.collect()
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Take {
    /// Only what a person said yes to.
    Accepted,
    /// Also what the plan is sure of: confidence .85 and no doubts.
    Sure,
    /// Every proposed removal nobody turned down. `review` still needs a yes.
    All,
}

/// A stretch of source to cut, and the segments behind it.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Span {
    pub start_ms: i64,
    pub end_ms: i64,
    pub ids: Vec<String>,
}

/// Source spans to cut, in order, none touching another.
pub fn cuts(plan: &Plan, decisions: Option<&Decisions>, take: Take) -> Result<Vec<Span>> {
    if let Some(d) = decisions {
        d.belong_to(plan)?;
    }
    let said = decisions.map(Decisions::by_segment).unwrap_or_default();
    // What a person wanted kept wins over a neighbour whose edge was pulled across it.
    let kept = decisions.map(|d| d.kept(plan)).unwrap_or_default();
    let mut out: Vec<(i64, i64, &str)> = Vec::new();
    for s in plan.segments() {
        let go = match (said.get(s.id.as_str()).map(|d| d.verdict), s.action) {
            (Some(Verdict::Reject), Action::Keep) => Some((s.start_ms, s.end_ms)),
            (Some(Verdict::Reject), _) | (_, Action::Keep) => None,
            (Some(Verdict::Accept), _) => Some((s.start_ms, s.end_ms)),
            (Some(Verdict::Adjust { start_ms, end_ms }), _) => Some((start_ms, end_ms)),
            (None, Action::Remove) if take == Take::All || take == Take::Sure && s.sure() => {
                Some((s.start_ms, s.end_ms))
            }
            (None, _) => None,
        };
        if let Some(span) = go {
            let parts = without(span, &kept);
            out.extend(parts.into_iter().map(|(a, b)| (a, b, s.id.as_str())));
        }
    }
    out.sort_by_key(|&(a, b, _)| (a, b));
    let mut merged: Vec<Span> = Vec::new();
    for (start_ms, end_ms, id) in out {
        match merged.last_mut() {
            Some(last) if start_ms <= last.end_ms => {
                last.end_ms = last.end_ms.max(end_ms);
                if !last.ids.iter().any(|i| i == id) {
                    last.ids.push(id.into());
                }
            }
            _ => merged.push(Span {
                start_ms,
                end_ms,
                ids: vec![id.into()],
            }),
        }
    }
    Ok(merged)
}

/// What is left of a span when the holes are taken out.
pub(crate) fn without(span: (i64, i64), holes: &[(i64, i64)]) -> Vec<(i64, i64)> {
    let mut parts = vec![span];
    for &(a, b) in holes {
        if parts.iter().any(|&(x, y)| x < b && a < y) {
            let cut = parts
                .iter()
                .flat_map(|&(x, y)| [(x, y.min(a)), (x.max(b), y)]);
            parts = cut.filter(|(x, y)| y > x).collect();
        }
    }
    parts
}

/// A decided stretch for the next plan. `stays`: it has to stay, otherwise it has to go.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Pin {
    pub start_ms: i64,
    pub end_ms: i64,
    pub stays: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Doubt {
    /// The captions of the segment are not the ones that were decided on. Not pinned.
    CaptionsChanged,
    /// The old plan has no such segment. Not pinned.
    UnknownSegment,
    /// The captions of the recording changed and the new plan is cut up differently there, so nobody can tell
    /// from here. Pinned all the same.
    CaptionsMayHaveChanged,
}

impl Doubt {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::CaptionsChanged => "captions_changed",
            Self::UnknownSegment => "unknown_segment",
            Self::CaptionsMayHaveChanged => "captions_may_have_changed",
        }
    }
}

/// A decision to look at again.
#[derive(Clone, Debug, PartialEq)]
pub struct Again {
    pub decision: Decision,
    pub why: Doubt,
}

/// A person's word taken to a new plan of the same recording: what to pin, and what to look at again.
pub fn carry_over(old: &Plan, decisions: &Decisions, new: &Plan) -> Result<(Vec<Pin>, Vec<Again>)> {
    need(
        old.source_id() == new.source_id(),
        "other_recording",
        "another recording",
    )?;
    decisions.belong_to(old)?;
    let (before, after) = (old.by_id(), new.by_id());
    let edited = old.captions_hash() != new.captions_hash();
    let (mut pins, mut again) = (Vec::new(), Vec::new());
    for d in &decisions.decisions {
        let mut look = |why| {
            let decision = d.clone();
            again.push(Again { decision, why });
        };
        let id = d.segment_id.as_str();
        let Some(s) = before.get(id) else {
            look(Doubt::UnknownSegment);
            continue;
        };
        match after.get(id) {
            Some(now) if now.lines_hash != s.lines_hash => {
                look(Doubt::CaptionsChanged);
                continue;
            }
            None if edited => look(Doubt::CaptionsMayHaveChanged),
            _ => {}
        }
        let (start_ms, end_ms) = match d.verdict {
            Verdict::Adjust { start_ms, end_ms } => (start_ms, end_ms),
            _ => (s.start_ms, s.end_ms),
        };
        pins.push(Pin {
            start_ms,
            end_ms,
            stays: (s.action == Action::Keep) != (d.verdict == Verdict::Reject),
        });
    }
    Ok((pins, again))
}
