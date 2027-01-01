//! Taking a plan into one lane of clips as they are now, and giving it back.
use crate::decisions::{Decisions, Span, without};
use crate::json::{Object, canonical, object, sha, take_text, take_time, truthy};
use crate::plan::{Plan, Segment};
use crate::{Error, LATEST_MS, Result, need};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

/// A leftover shorter than one frame at 25 fps is no clip.
pub const SHORTEST_MS: i64 = 40;

/// One clip on the lane. `locked`, `rate` and every field this crate does not know live in `extra`,
/// go wherever the clip goes and are copied to both halves of a split.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "Value", into = "Value")]
pub struct Clip {
    pub id: String,
    pub source_id: String,
    pub source_in_ms: i64,
    pub source_out_ms: i64,
    pub timeline_in_ms: i64,
    pub timeline_out_ms: i64,
    pub extra: Object,
}

impl TryFrom<Value> for Clip {
    type Error = Error;
    fn try_from(value: Value) -> Result<Self> {
        const CLASS: &str = "clip";
        let mut row = object(value, CLASS, "clip")?;
        let clip = Self {
            id: take_text(&mut row, "id", CLASS)?,
            source_id: take_text(&mut row, "source_id", CLASS)?,
            source_in_ms: take_time(&mut row, "source_in_ms", CLASS)?,
            source_out_ms: take_time(&mut row, "source_out_ms", CLASS)?,
            timeline_in_ms: take_time(&mut row, "timeline_in_ms", CLASS)?,
            timeline_out_ms: take_time(&mut row, "timeline_out_ms", CLASS)?,
            extra: row,
        };
        clip.check()?;
        Ok(clip)
    }
}

impl From<Clip> for Value {
    fn from(clip: Clip) -> Self {
        let mut row = clip.extra;
        row.insert("id".into(), clip.id.into());
        row.insert("source_id".into(), clip.source_id.into());
        row.insert("source_in_ms".into(), clip.source_in_ms.into());
        row.insert("source_out_ms".into(), clip.source_out_ms.into());
        row.insert("timeline_in_ms".into(), clip.timeline_in_ms.into());
        row.insert("timeline_out_ms".into(), clip.timeline_out_ms.into());
        row.into()
    }
}

impl Clip {
    pub fn locked(&self) -> bool {
        truthy(self.extra.get("locked"))
    }

    /// One second of source is one second of timeline. A clip whose two lengths differ by more than the
    /// rounding of a millisecond has a speed, whatever its `rate` says or fails to say.
    pub fn plain_speed(&self) -> bool {
        let rate = self.extra.get("rate").map_or(Some(1.0), Value::as_f64);
        let longer =
            (self.timeline_out_ms - self.timeline_in_ms) - (self.source_out_ms - self.source_in_ms);
        rate.is_some_and(|r| (r - 1.0).abs() <= 1e-6) && longer.abs() <= 1
    }

    fn check(&self) -> Result<()> {
        let good = |a: i64, b: i64| 0 <= a && a <= b && b <= LATEST_MS;
        need(
            good(self.source_in_ms, self.source_out_ms)
                && good(self.timeline_in_ms, self.timeline_out_ms),
            "clip",
            format!("clip {:?} has impossible times", self.id),
        )
    }

    fn touches(&self, a: i64, b: i64) -> bool {
        self.source_in_ms < b && a < self.source_out_ms
    }
}

/// Where every clip stands. Lock, speed, effects and the rest are not in it.
pub fn clips_hash(clips: &[Clip]) -> String {
    let rows = clips.iter().map(|c| {
        json!([
            c.id,
            c.source_id,
            c.source_in_ms,
            c.source_out_ms,
            c.timeline_in_ms,
            c.timeline_out_ms
        ])
    });
    sha(&canonical(&rows.collect()), 24)
}

/// Every field of every clip.
pub fn rows_hash(clips: &[Clip]) -> String {
    let rows = clips.iter().map(|c| Value::from(c.clone()));
    sha(&canonical(&rows.collect()), 24)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Why {
    SourceMissing,
    AlreadyGone,
    Locked,
    SpeedChanged,
    /// The same moment stands on the timeline more than once: which one goes?
    UsedTwice,
    CaptionsChanged,
}

impl Why {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::SourceMissing => "source_missing",
            Self::AlreadyGone => "already_gone",
            Self::Locked => "locked",
            Self::SpeedChanged => "speed_changed",
            Self::UsedTwice => "used_twice",
            Self::CaptionsChanged => "captions_changed",
        }
    }
}

/// A cut that was held back, or the piece of one.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Conflict {
    pub span: Span,
    pub why: Why,
}

/// What stands in the way of each cut, in the project as it is now.
///
/// `lines_now`: segment id -> `lines_hash` of its captions as they are now. A segment that is not in it is
/// not compared. A cut comes back in pieces where some of the captions under it changed and others did not.
pub fn conflicts(
    plan: &Plan,
    spans: &[Span],
    clips: &[Clip],
    lines_now: Option<&HashMap<String, String>>,
) -> Result<Vec<Conflict>> {
    clips.iter().try_for_each(Clip::check)?;
    let changed = changed(plan, lines_now);
    Ok(held(plan, &apart(plan, spans, &changed)?, clips, &changed))
}

fn changed<'a>(plan: &'a Plan, now: Option<&HashMap<String, String>>) -> HashSet<&'a str> {
    let other = |s: &&Segment| {
        let now = now.and_then(|now| now.get(&s.id));
        now.is_some_and(|now| *now != s.lines_hash)
    };
    let rows = plan.segments().iter().filter(other);
    rows.map(|s| s.id.as_str()).collect()
}

/// A cut is split where captions changed: one corrected caption must not hold back its neighbours, and an edge
/// pulled into a changed stretch must not take any of it. A piece that names a changed segment is held back.
fn apart(plan: &Plan, spans: &[Span], changed: &HashSet<&str>) -> Result<Vec<Span>> {
    let (by_id, mut out) = (plan.by_id(), Vec::with_capacity(spans.len()));
    for span in spans {
        let (a, b) = (span.start_ms, span.end_ms);
        need(
            0 <= a && a < b && b <= LATEST_MS,
            "span",
            format!("a cut from {a} to {b}"),
        )?;
        let mine: Option<Vec<_>> = span.ids.iter().map(|i| by_id.get(i.as_str())).collect();
        let mut mine: Vec<&Segment> = mine.unwrap_or_default().into_iter().copied().collect();
        need(
            !mine.is_empty(),
            "other_plan",
            "a cut names no segment of this plan",
        )?;
        let is_changed = |s: &Segment| changed.contains(s.id.as_str());
        let over = |s: &Segment, x: i64, y: i64| s.start_ms < y && x < s.end_ms;
        let touched = plan.segments().iter();
        let touched: Vec<_> = touched.filter(|s| is_changed(s) && over(s, a, b)).collect();
        if touched.is_empty() && !mine.iter().any(|s| is_changed(s)) {
            out.push(span.clone());
            continue;
        }
        mine.sort_by_key(|s| s.start_ms);
        let edges = mine.iter().chain(&touched);
        let edges = edges.flat_map(|s| [s.start_ms, s.end_ms]);
        let mut edges: Vec<_> = edges.filter(|e| a < *e && *e < b).chain([a, b]).collect();
        edges.sort_unstable();
        edges.dedup();

        let mut before = None; // whether the last piece is held back
        for (&x, &y) in edges.iter().zip(edges.iter().skip(1)) {
            let among = |rows: &[&Segment]| -> Vec<String> {
                let rows = rows.iter().filter(|s| over(s, x, y));
                rows.map(|s| s.id.clone()).collect()
            };
            let mut names = among(&touched);
            let mut held = !names.is_empty();
            if !held {
                names = among(&mine);
            }
            if names.is_empty() {
                // Beyond its own segment: an edge a person pulled out, so it goes with the nearest.
                let far = |s: &&&Segment| ((s.start_ms - y).max(x - s.end_ms), s.start_ms);
                let near = mine.iter().min_by_key(far);
                held = near.is_some_and(|s| is_changed(s));
                names.extend(near.map(|s| s.id.clone()));
            }
            match out.last_mut() {
                Some(last) if before == Some(held) => {
                    last.end_ms = y;
                    names.retain(|n| !last.ids.contains(n));
                    last.ids.append(&mut names);
                }
                _ => out.push(Span {
                    start_ms: x,
                    end_ms: y,
                    ids: names,
                }),
            }
            before = Some(held);
        }
    }
    Ok(out)
}

fn held(plan: &Plan, spans: &[Span], clips: &[Clip], changed: &HashSet<&str>) -> Vec<Conflict> {
    // Ripple closes every hole on this lane, including gaps before clips
    // from other sources. An edit before the last lock would move that lock.
    let last_lock = clips
        .iter()
        .filter(|c| c.locked())
        .map(|c| c.timeline_in_ms)
        .max();
    let mine = clips.iter().filter(|c| c.source_id == plan.source_id());
    let mine: Vec<_> = mine.collect();
    let mut out = Vec::new();
    for span in spans {
        let (a, b) = (span.start_ms, span.end_ms);
        let on: Vec<_> = mine.iter().filter(|c| c.touches(a, b)).collect();
        let why = if mine.is_empty() {
            Why::SourceMissing
        } else if on.is_empty() {
            Why::AlreadyGone
        } else if on.iter().any(|c| c.locked())
            || last_lock.is_some_and(|t| on.iter().any(|c| c.timeline_in_ms < t))
        {
            Why::Locked
        } else if on.iter().any(|c| !c.plain_speed()) {
            Why::SpeedChanged
        } else if twice(on.iter().map(|c| (c.source_in_ms, c.source_out_ms)), a, b) {
            Why::UsedTwice
        } else if span.ids.iter().any(|i| changed.contains(i.as_str())) {
            Why::CaptionsChanged
        } else {
            continue;
        };
        out.push(Conflict {
            span: span.clone(),
            why,
        });
    }
    out
}

/// Do two of the stretches share a moment between a and b?
fn twice(stretches: impl Iterator<Item = (i64, i64)>, a: i64, b: i64) -> bool {
    let inside = stretches.map(|(x, y)| (x.max(a), y.min(b)));
    let mut inside: Vec<_> = inside.filter(|(x, y)| x < y).collect();
    inside.sort_unstable();
    let next = inside.iter().skip(1);
    inside.iter().zip(next).any(|(one, two)| two.0 < one.1)
}

/// What the caller knows besides the plan and the clips.
#[derive(Clone, Copy, Debug, Default)]
pub struct Options<'a> {
    pub lines_now: Option<&'a HashMap<String, String>>,
    /// `clips_hash` of the timeline the person looked at. Any other timeline is refused.
    pub expect: Option<&'a str>,
    /// Pass the decisions the cuts came from: what a person kept is then never dropped as a short leftover.
    pub decisions: Option<&'a Decisions>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Applied {
    /// The whole lane after the cuts, in timeline order.
    pub clips: Vec<Clip>,
    pub conflicts: Vec<Conflict>,
    pub cut: Vec<Span>,
    /// How much clip time went. A gap in front of a last clip that went is not counted.
    pub cut_ms: i64,
    /// The time of the lane, before the cuts, that went. Close the same holes on other tracks, from the back.
    /// `cut` is source time and does not name the short leftovers that went too.
    pub holes: Vec<(i64, i64)>,
    pub undo: Receipt,
}

/// The clips as they were, and what the lane must still look like for them to come back.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "Value", into = "Value")]
pub struct Receipt {
    pub clips: Vec<Clip>,
    pub only_if: String,
    /// The same for every field, not only the places. None: only the places are compared.
    pub only_if_rows: Option<String>,
    pub extra: Object,
}

impl TryFrom<Value> for Receipt {
    type Error = Error;
    fn try_from(value: Value) -> Result<Self> {
        const CLASS: &str = "receipt";
        let mut map = object(value, CLASS, "receipt")?;
        let Some(Value::Array(rows)) = map.remove("clips") else {
            return Err(Error::new(CLASS, "a receipt without clips"));
        };
        let only_if_rows = match map.get("only_if_rows") {
            None | Some(Value::Null) => None,
            Some(_) => Some(take_text(&mut map, "only_if_rows", CLASS)?),
        };
        Ok(Self {
            clips: rows
                .into_iter()
                .map(Clip::try_from)
                .collect::<Result<_>>()?,
            only_if: take_text(&mut map, "only_if", CLASS)?,
            only_if_rows,
            extra: map,
        })
    }
}

impl From<Receipt> for Value {
    fn from(receipt: Receipt) -> Self {
        let mut map = receipt.extra;
        let rows: Vec<Value> = receipt.clips.into_iter().map(Value::from).collect();
        map.insert("clips".into(), rows.into());
        map.insert("only_if".into(), receipt.only_if.into());
        if let Some(hash) = receipt.only_if_rows {
            map.insert("only_if_rows".into(), hash.into());
        }
        map.into()
    }
}

/// Ripple-delete `spans` out of the clips that show this recording.
///
/// `clips` is one lane: no two may overlap on the timeline. What stands in the way is reported, the rest goes
/// through. `Applied::cut` and `Applied::conflicts` list the pieces when a cut was split.
pub fn apply(plan: &Plan, spans: &[Span], clips: &[Clip], options: Options) -> Result<Applied> {
    simulate(plan, spans, clips, options, true)
}

/// Studio preview only. A caller must bind the exact lane a reviewer saw.
/// Never infer consent from confidence, a rejected keep, or a tiny remainder.
pub fn reviewed_preview(
    plan: &Plan,
    decisions: &Decisions,
    clips: &[Clip],
    reviewed_rows: &str,
    current: &HashMap<String, String>,
) -> Result<Applied> {
    use crate::{Action, Take, cuts};
    decisions.belong_to(plan)?;
    if rows_hash(clips) != reviewed_rows || clips.iter().any(|c| !c.plain_speed()) {
        return Err(Error::TimelineChanged);
    }
    let mut seen = HashSet::new();
    for d in &decisions.decisions {
        let s = plan
            .segments()
            .iter()
            .find(|s| s.id == d.segment_id)
            .ok_or_else(|| Error::new("other_plan", "unknown reviewed segment"))?;
        if !seen.insert(&s.id)
            || (s.action, s.start_ms, s.end_ms) != (d.action, d.start_ms, d.end_ms)
        {
            return Err(Error::new("other_plan", "duplicate or mismatched review"));
        }
    }
    let mut approved = decisions.clone();
    approved.decisions.retain(|d| d.action != Action::Keep);
    let spans = cuts(plan, Some(&approved), Take::Accepted)?;
    for span in &spans {
        for s in plan
            .segments()
            .iter()
            .filter(|s| s.start_ms < span.end_ms && s.end_ms > span.start_ms)
        {
            if s.action == Action::Keep
                || !span.ids.contains(&s.id)
                || current.get(&s.id) != Some(&s.lines_hash)
            {
                return Err(Error::TimelineChanged);
            }
        }
    }
    let options = Options {
        lines_now: Some(current),
        decisions: Some(&approved),
        expect: None,
    };
    let preview = simulate(plan, &spans, clips, options, false)?;
    // Reviewed cuts are one approval. Do not silently apply only a subset.
    if preview.conflicts.iter().any(|h| h.why == Why::Locked) {
        return Err(Error::TimelineChanged);
    }
    Ok(preview)
}

fn simulate(
    plan: &Plan,
    spans: &[Span],
    clips: &[Clip],
    options: Options,
    trim_short: bool,
) -> Result<Applied> {
    clips.iter().try_for_each(Clip::check)?;
    if options.expect.is_some_and(|e| e != clips_hash(clips)) {
        return Err(Error::TimelineChanged);
    }
    let mut order: Vec<_> = clips.iter().collect();
    order.sort_by_key(|c| (c.timeline_in_ms, c.timeline_out_ms));
    let next = order.iter().skip(1);
    if order
        .iter()
        .zip(next)
        .any(|(one, two)| two.timeline_in_ms < one.timeline_out_ms)
    {
        return Err(Error::TimelineOverlaps);
    }

    if let Some(d) = options.decisions {
        d.belong_to(plan)?;
    }
    let changed = changed(plan, options.lines_now);
    let mut cut = apart(plan, spans, &changed)?;
    let held = held(plan, &cut, clips, &changed);
    cut.retain(|s| !held.iter().any(|h| h.span == *s));
    let going: Vec<_> = cut.iter().map(|s| (s.start_ms, s.end_ms)).collect();
    // Short leftovers go, but not out of what a person kept or what was just reported as held back.
    let mut stays: Vec<_> = held
        .iter()
        .map(|h| (h.span.start_ms, h.span.end_ms))
        .collect();
    if let Some(d) = options.decisions {
        stays.extend(d.kept(plan));
    }

    let mut names: HashSet<_> = clips.iter().map(|c| c.id.clone()).collect();
    let (mut out, mut cut_ms) = (Vec::with_capacity(clips.len() + cut.len()), 0);
    let mut holes: Vec<(i64, i64)> = Vec::new();
    for c in order {
        if c.locked() && cut_ms != 0 {
            return Err(Error::TimelineChanged);
        }
        let mut at = c.timeline_in_ms - cut_ms;
        let hit = c.source_id == plan.source_id()
            && !c.locked()
            && going.iter().any(|&(a, b)| c.touches(a, b));
        if !hit {
            out.push(Clip {
                timeline_in_ms: at,
                timeline_out_ms: c.timeline_out_ms - cut_ms,
                ..c.clone()
            });
            continue;
        }
        let mut parts = without((c.source_in_ms, c.source_out_ms), &going);
        parts.retain(|&(x, y)| {
            !trim_short || y - x >= SHORTEST_MS || stays.iter().any(|&(a, b)| x < b && a < y)
        });
        let by = c.timeline_in_ms - c.source_in_ms;
        let mut mine = without((c.source_in_ms, c.source_out_ms), &parts);
        for (n, (x, y)) in parts.into_iter().enumerate() {
            let id = if n == 0 {
                c.id.clone()
            } else {
                fresh(&c.id, n, &mut names)
            };
            out.push(Clip {
                id,
                source_in_ms: x,
                source_out_ms: y,
                timeline_in_ms: at,
                timeline_out_ms: at + y - x,
                ..c.clone()
            });
            at += y - x;
        }
        // A clip may be a millisecond longer in the source than on the lane. The holes add up to what the lane lost.
        let lost = c.timeline_out_ms - at - cut_ms;
        let listed: i64 = mine.iter().map(|(x, y)| y - x).sum();
        if let Some(last) = mine.last_mut() {
            last.1 += lost - listed;
        }
        cut_ms += lost;
        for (x, y) in mine {
            match holes.last_mut() {
                Some(last) if last.1 == x + by => last.1 = y + by,
                _ if x < y => holes.push((x + by, y + by)),
                _ => {}
            }
        }
    }
    let undo = Receipt {
        clips: clips.to_vec(),
        only_if: clips_hash(&out),
        only_if_rows: Some(rows_hash(&out)),
        extra: Object::new(),
    };
    Ok(Applied {
        clips: out,
        conflicts: held,
        cut,
        cut_ms,
        holes,
        undo,
    })
}

/// `name~n`, or the next number no clip has. A clip cut a second time must not name two pieces alike.
fn fresh(name: &str, mut n: usize, names: &mut HashSet<String>) -> String {
    loop {
        let id = format!("{name}~{n}");
        if names.insert(id.clone()) {
            return id;
        }
        n += 1;
    }
}

/// All of it back, when nobody has touched the lane since.
pub fn undo(clips: &[Clip], receipt: &Receipt) -> Result<Vec<Clip>> {
    let rows = receipt.only_if_rows.as_deref();
    if clips_hash(clips) != receipt.only_if || rows.is_some_and(|r| r != rows_hash(clips)) {
        return Err(Error::TimelineChanged);
    }
    Ok(receipt.clips.clone())
}
