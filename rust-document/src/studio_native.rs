//! Native Studio history uses the same validated Delta as the standalone editor.
//! Its portable journal stores the intent and a digest of the deterministic patch.
use crate::{Document, Row, edit, history::Step};
use anyhow::{Context, Result, ensure};
use flate2::{Decompress, FlushDecompress, Status};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

pub(crate) struct Native {
    pub step: Step,
    op: String,
    pub wire: String,
}

fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

pub(super) fn anchor(value: &Value) -> Result<Document> {
    const LIMIT: usize = 256 * 1024 * 1024;
    let data = value["data"].as_str().context("missing anchor data")?;
    let size = value["size"].as_u64().context("missing anchor size")?;
    ensure!(
        size <= LIMIT as u64
            && data.len() <= 2 * LIMIT
            && data.len().is_multiple_of(2)
            && data.is_ascii(),
        "invalid anchor size"
    );
    let packed = (0..data.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&data[i..i + 2], 16))
        .collect::<Result<Vec<_>, _>>()?;
    let mut decoder = Decompress::new(true);
    let mut plain = Vec::with_capacity(size as usize + 1);
    let status = decoder.decompress_vec(&packed, &mut plain, FlushDecompress::Finish)?;
    ensure!(
        status == Status::StreamEnd
            && plain.len() == size as usize
            && decoder.total_in() == packed.len() as u64
            && value["sha256"] == digest(&plain),
        "invalid anchor checksum"
    );
    crate::model::parse(&plain)
}

pub(super) fn marker(records: &Value) -> Result<Option<&str>> {
    if records[0][0][0] != "@studio_native" {
        return Ok(None);
    }
    let wire = records[0][2][0]
        .as_str()
        .context("missing native history wire")?;
    ensure!(
        records == &json!([[["@studio_native"], [], [wire]]]),
        "invalid native marker"
    );
    Ok(Some(wire))
}

impl Native {
    /// Nothing has changed when this fails, and the ordinary command decides instead. It has its own
    /// checks, and it can edit what this path cannot: retimed clips, translated or styled captions,
    /// envelopes and transitions.
    pub fn prepare(
        doc: &Document,
        parent: &str,
        target: &str,
        cmd: &Value,
    ) -> Result<(Self, Value)> {
        let planned = Self::plan(doc, parent, target, cmd).and_then(|(native, patch)| {
            doc.lands(&native.step.along, &native.step.delta.rows)?;
            Ok((native, patch))
        });
        Self::told(cmd, planned)
    }

    fn told<T>(cmd: &Value, planned: Result<T>) -> Result<T> {
        planned.map_err(|error| {
            // A lock is an answer. Everything else is for the ordinary command, typed words above all:
            // they may not end here without anybody being told.
            if cmd["op"] == "manual_text" && error.to_string().starts_with("locked ") {
                error
            } else {
                error.context("unsupported")
            }
        })
    }

    /// What this command would do, for an editor that has to say what follows from it.
    pub fn foresee(doc: &Document, target: &str, cmd: &Value) -> Result<Value> {
        let (native, patch) = Self::told(cmd, Self::plan(doc, "", target, cmd))?;
        Ok(json!({"patch":patch,"suffix":native.step.delta.suffix}))
    }

    fn plan(doc: &Document, parent: &str, target: &str, cmd: &Value) -> Result<(Self, Value)> {
        let op = cmd["op"].as_str().context("missing native command")?;
        ensure!(cmd.get("_studio_node").is_none(), "reserved Studio node");
        let mut intent = cmd.clone();
        intent["_studio_node"] = json!(target);
        let fixed: Vec<String> = match cmd.get("fixed_audio") {
            None => Vec::new(),
            Some(lanes) => {
                let lanes: Vec<String> = serde_json::from_value(lanes.clone())?;
                ensure!(
                    op == "ripple" && !lanes.is_empty() && lanes.len() <= doc.tracks.len(),
                    "invalid stationary audio scope"
                );
                for id in &lanes {
                    ensure!(
                        doc.tracks.contains_key(&format!("audio:{id}"))
                            && doc.audio_owner(id).is_none()
                            && !doc.detached(id),
                        "cannot exclude a linked track"
                    );
                }
                ensure!(
                    !doc.rows.values().any(|r| r.kind == "audio"
                        && !r.link.is_empty()
                        && lanes.contains(&r.track)),
                    "linked clip in excluded track"
                );
                lanes
            }
        };
        let along = doc.along(cmd)?;
        let mut delta = edit::prepare_scoped(doc, &intent, &fixed)?;
        doc.check_edit(cmd, &delta.rows)?;
        // HashMap traversal cannot determine journal or patch order.
        delta.rows.sort_unstable_by(|a, b| a.0.cmp(&b.0));
        let mut step = Step::prepare(doc, delta, None)?;
        step.fixed_audio = fixed;
        step.along = along;
        if matches!(op, "ripple" | "q" | "w") {
            ensure!(
                step.offsets.iter().map(|(_, v)| v.len()).sum::<usize>() <= 128,
                "ripple requires coordinated suffix mapping"
            );
            // Only our validated uniform cut preserves alignment in both
            // directions. Each linked pair has the same geometry and gets
            // the same trim, split, deletion or translation. Never trust a
            // serialized standalone history step to assert this property.
            step.aligned_ripple = step.delta.suffix.is_some() && step.offsets.is_empty();
        }
        let mut native = Self {
            step,
            op: op.to_owned(),
            wire: String::new(),
        };
        let patch = native.patch(doc, false)?;
        let content = json!({"version":1,"parent":parent,"target":target,"command":cmd,
            "suffix":native.step.delta.suffix,
            "patch_sha256":digest(&serde_json::to_vec(&patch)?)});
        native.wire = serde_json::to_string(&json!({
            "sha256":digest(&serde_json::to_vec(&content)?),"body":content
        }))?;
        Ok((native, patch))
    }

    pub fn restore(
        doc: &Document,
        parent: &str,
        target: &str,
        wire: &str,
    ) -> Result<(Self, Value)> {
        let envelope: Value = serde_json::from_str(wire)?;
        let body = &envelope["body"];
        ensure!(
            body["version"] == 1
                && body["parent"] == parent
                && body["target"] == target
                && envelope["sha256"] == digest(&serde_json::to_vec(body)?),
            "invalid native revision or checksum"
        );
        let (native, patch) = Self::prepare(doc, parent, target, &body["command"])?;
        ensure!(native.wire == wire, "conflicting native edit or payload");
        Ok((native, patch))
    }

    fn patch(&self, doc: &Document, reverse: bool) -> Result<Value> {
        let mut rows = Vec::new();
        let render = |k: &str, r: Option<&Row>| {
            r.map(|v| -> Result<Value> {
                let mut value = doc.studio_row(k, v)?;
                if self.op == "manual_text" {
                    value["_manual_container"] = json!(doc.manual_container(k, v));
                }
                Ok(value)
            })
            .transpose()
        };
        for (key, before, after) in &self.step.delta.rows {
            let (a, b) = if reverse {
                (after, before)
            } else {
                (before, after)
            };
            rows.push(json!([
                key,
                render(key, a.as_deref())?,
                render(key, b.as_deref())?
            ]));
        }
        for (by, ids) in &self.step.offsets {
            for key in ids.iter() {
                let row = doc.rows.get(key).context("missing move target")?;
                let mut next = (**row).clone();
                let by = if reverse { -*by } else { *by };
                next.start = next.start.checked_add(by).context("invalid shift")?;
                next.end = next.end.checked_add(by).context("invalid shift")?;
                rows.push(json!([
                    key,
                    doc.studio_row(key, row)?,
                    doc.studio_row(key, &next)?
                ]));
            }
        }
        let tracks = self.step.delta.tracks.iter().map(|(key,before,after)| {
            let (a,b) = if reverse { (after,before) } else { (before,after) };
            json!([key,{"locked":a.locked,"enabled":a.enabled},{"locked":b.locked,"enabled":b.enabled}])
        }).collect::<Vec<_>>();
        let mut patch = json!({"op":self.op,"reverse":reverse,"rows":rows,"tracks":tracks});
        for (_, before, after) in &self.step.delta.rows {
            let (a, b) = if reverse { (after, before) } else { (before, after) };
            let look = |row: &Option<std::sync::Arc<Row>>| {
                row.as_ref().is_some_and(|r| r.needs_a_look())
            };
            if let Some(row) = b.as_ref().or(a.as_ref())
                && (look(a) || look(b))
            {
                let id = row.source_id();
                patch["statuses"][id] = if look(b) {
                    json!("issue")
                } else {
                    doc.status(id)
                };
                patch["statuses_only_from_cuts"] = json!(!doc.has_statuses());
            }
        }
        if !self.step.fixed_audio.is_empty() {
            patch["fixed_audio"] = json!(self.step.fixed_audio);
        }
        if !self.step.along.is_empty() {
            patch["along"] = self.step.along.iter().map(|part| part.record(reverse)).collect();
        }
        Ok(patch)
    }

    pub fn apply(
        &self,
        doc: &mut Document,
        reverse: bool,
        prepared: Option<Value>,
        known_order: Option<&str>,
    ) -> Result<(Value, Value)> {
        let mut patch = match prepared {
            Some(patch) => patch,
            None => self.patch(doc, reverse)?,
        };
        let mut receipt = self.step.apply(doc, !reverse);
        if self.op == "manual_text" {
            receipt["geometry_unchanged"] = json!(true);
        }
        if !self.step.fixed_audio.is_empty() {
            receipt["fixed_audio"] = json!(self.step.fixed_audio);
        }
        if !self.step.delta.tracks.is_empty() || self.op == "ripple" {
            // What the captions around a cut cannot tell the editor by themselves.
            if let Some(parent) = known_order.filter(|_| self.op == "ripple") {
                patch["order_from"] = json!(parent);
            } else if let Some(order) = doc.order_beside_time() {
                patch["order"] = json!(order);
            }
            if !doc.keeps_receipts() {
                patch["timeline"] = json!(doc.has_receipts());
            }
            // The translation of a caption and a person's wording of it go and come back with it.
            for (key, before, after) in &self.step.delta.rows {
                let Some(row) = before.as_ref().filter(|r| r.kind == "cue" && after.is_none()) else {
                    continue;
                };
                let here = doc.rows.contains_key(key);
                if let Some(held) = doc.translation(&row.id) {
                    patch["translations"][&row.id] = if here { json!(held) } else { json!([null, null]) };
                }
                if let Some(text) = doc.wording(key, row) {
                    patch["wording"][&row.id] = if here { text } else { Value::Null };
                    patch["wording_container"] = json!(doc.has_wording());
                }
            }
        }
        patch["translate"] = receipt["translate"].clone();
        patch["shifted"] = receipt["shifted"].clone();
        Ok((patch, receipt))
    }
}
