//! Requests as JSON, for hosts that talk to the engine over a pipe or from another language. docs/CONTRACT.md lists them.

use crate::nl::Moment;
use crate::query::CONTRACT;
use crate::replace::{Confirm, Current, Plan, ReplaceAsk, finish};
use crate::{Engine, Glossary, GlossaryRows, Query, Update};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::sync::atomic::AtomicBool;

#[derive(Deserialize)]
#[serde(tag = "do", rename_all = "snake_case")]
pub enum Request {
    Hello,
    Update { update: Update },
    Search { query: Query },
    /// Reads a question and answers it.
    Ask {
        question: String,
        #[serde(default)]
        moment: Moment,
        #[serde(default)]
        limit: Option<usize>,
    },
    Plan { ask: ReplaceAsk },
    /// `current` holds the texts of the plan's rows as the project has them now.
    Finish { plan: Plan, confirm: Confirm, current: Vec<Now> },
    Glossary { rows: GlossaryRows },
    Stats,
    Compact,
}

#[derive(Deserialize)]
pub struct Now {
    project_id: String,
    key: String,
    #[serde(flatten)]
    now: Current,
}

fn value(v: impl Serialize) -> Result<Value, String> {
    serde_json::to_value(v).map_err(|e| e.to_string())
}

/// A request as it arrived; `Err` says what is wrong with it.
pub fn read(message: Value) -> Result<Request, String> {
    if message.is_null() { Err("not JSON".into()) } else { serde_json::from_value(message).map_err(|e| e.to_string()) }
}

pub fn reply(engine: &Engine, request: Request, cancel: &AtomicBool) -> Result<Value, String> {
    match request {
        Request::Hello => Ok(json!({ "contract": CONTRACT, "engine": env!("CARGO_PKG_VERSION"),
            "projects": engine.index().projects().map(|p| json!({ "project_id": p.project_id, "epoch": p.epoch, "revision": p.revision, "stamp": p.stamp })).collect::<Vec<_>>() })),
        Request::Update { update } => value(engine.update(update)),
        Request::Search { query } => value(engine.search(&query, Some(cancel))),
        Request::Ask { question, moment, limit } => {
            let read = engine.understand(&question, &moment);
            let query = Query { limit: limit.unwrap_or(read.query.limit), ..read.query.clone() };
            Ok(json!({ "understood": value(read)?, "answer": value(engine.search(&query, Some(cancel)))? }))
        }
        Request::Plan { ask } => value(engine.plan(&ask, Some(cancel))),
        Request::Finish { plan, confirm, current } => {
            let texts: HashMap<(String, String), Current> = current.into_iter().map(|c| ((c.project_id, c.key), c.now)).collect();
            value(finish(&plan, &confirm, |p, k| texts.get(&(p.to_string(), k.to_string())).cloned()))
        }
        Request::Glossary { rows } => {
            let count = rows.terms.len();
            engine.set_glossary(Glossary::new(rows));
            Ok(json!({ "terms": count }))
        }
        Request::Stats => value(engine.stats()),
        Request::Compact => Ok(json!({ "done": engine.compact() })),
    }
}
