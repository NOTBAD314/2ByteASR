use super::{Bridge, Counts, Op, Turn, audit::*, cuts};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use twobyte_document::StudioDriver;

struct Node {
    name: String,
    parent: usize,
    // First full-film node, before one or more successive highlights.
    full: Option<usize>,
    root: Value,
}

pub struct Scene {
    doc: StudioDriver,
    nodes: Vec<Node>,
    head: usize,
    saved: Option<usize>,
}

pub(crate) fn film(seed: u64) -> Value {
    let cues: Vec<_> = (0..6)
        .map(|i| {
            let start = i * 1800 + ((seed >> (i * 5)) % 197) as i64;
            json!({"id":format!("c{i}"),"speaker_id":if i<3 {"S00"} else {"S01"},
            "text":format!("第{i}句🧭"), "start_ms":start,"end_ms":start+1450})
        })
        .collect();
    let media = |audio: bool| -> Vec<_> {
        (0..3)
            .map(|i| {
                let mut row = json!({"asset_id":"m","id":format!("v{i}"),
                "source_in_ms":i*4000,"source_out_ms":(i+1)*4000,
                "timeline_in_ms":i*4000,"timeline_out_ms":(i+1)*4000});
                if audio {
                    row["linked_video_clip_id"] = row["id"].clone();
                    row["id"] = json!(format!("a{i}"));
                }
                row
            })
            .collect()
    };
    let segments: Vec<_> = (0..3)
        .map(|i| {
            json!({"id":format!("v{i}"),
        "source_path":"m.mp4","source_in_ms":i*4000,"source_out_ms":(i+1)*4000,
        "timeline_in_ms":i*4000,"timeline_out_ms":(i+1)*4000})
        })
        .collect();
    json!({"schema_version":1,"project_id":"chaos","media":{"path":"m.mp4","duration_ms":12000},
        "created_at":"2027-01-01","updated_at":"2027-01-01",
        "media_pool":[{"asset_id":"m","canonical_source":"m.mp4"}],
        "speakers":[{"id":"S00","name":"A"},{"id":"S01","name":"B"}],
        "render_settings":{"_cue_domain":"timeline"},"cues":cues,
        "video_tracks":[{"id":"V1","name":"V1","locked":false,"clips":media(false)}],
        "audio_tracks":[{"id":"A1","name":"A1","linked_video_track_id":"V1","locked":false,"clips":media(true)},
            {"id":"A2","name":"A2","locked":false,"clips":[{"id":"s","asset_id":"m","source_in_ms":0,
            "source_out_ms":2000,"timeline_in_ms":0,"timeline_out_ms":2000,"playback_rate":1.0}]}],
        "av_track_groups":[{"id":"g","video_track_id":"V1","audio_track_id":"A1","linked":true}],
        "edit_sequence":{"version":1,"source_path":"m.mp4","segments":segments,
            "selected_segment_id":"v0","video_track_locked":false},
        "generation_metadata":{"translations":{},"translation_records":{"target":"en","records":{}}},
        "studio_state":{"locked_speakers":[],"manual_caption_text":{"c0":"第0句🧭"},"subtitle_track_visibility":{}}})
}

fn diff(actual: &Value, expected: &Value) -> String {
    let records = StudioDriver::delta(expected, actual);
    format!("{:?}", &records[..records.len().min(3)])
}

impl Scene {
    pub fn new(seed: u64) -> Result<Self> {
        let root = film(seed);
        let doc = StudioDriver::open(&serde_json::to_vec(&root)?)?;
        let actual = doc.snapshot()?;
        ensure!(
            actual == root,
            "I13 initial read changed film: {}",
            diff(&actual, &root)
        );
        let node = Node {
            name: "root".to_owned(),
            root,
            parent: 0,
            full: None,
        };
        Ok(Self {
            doc,
            nodes: vec![node],
            head: 0,
            saved: None,
        })
    }

    fn root(&self) -> &Value {
        &self.nodes[self.head].root
    }

    fn check(&self, code: &str) -> Result<()> {
        let actual = self.doc.snapshot()?;
        ensure!(
            self.doc.status()["head"] == self.nodes[self.head].name && actual == *self.root(),
            "{code}: {} {}",
            self.nodes[self.head].name,
            diff(&actual, self.root())
        );
        Ok(())
    }

    fn visit(&mut self, target: usize, stats: &mut Counts) -> Result<bool> {
        if self.head == target {
            return Ok(false);
        }
        let q = json!({"op":"studio_checkout","parent":self.nodes[self.head].name,"target":self.nodes[target].name});
        self.doc
            .apply(&q)
            .with_context(|| format!("I14 checkout: {q}"))?;
        self.head = target;
        stats.checkouts += 1;
        self.check(if target == 0 {
            "I13 root mismatch"
        } else {
            "I14 history mismatch"
        })?;
        Ok(true)
    }

    fn travel(&mut self, t: Turn, stats: &mut Counts) -> Result<bool> {
        let before = self.head;
        match t.op {
            Op::Undo | Op::Redo => {
                for _ in 0..=t.pick(4) {
                    let target = if t.op == Op::Undo {
                        self.nodes[self.head].parent
                    } else {
                        let kids: Vec<_> = (1..self.nodes.len())
                            .filter(|&n| self.nodes[n].parent == self.head)
                            .collect();
                        let Some(&n) = kids.get(t.pick(kids.len())) else {
                            break;
                        };
                        n
                    };
                    if !self.visit(target, stats)? {
                        break;
                    }
                }
            }
            Op::Jump => {
                self.visit(t.pick(self.nodes.len()), stats)?;
            }
            Op::Whole => {
                if let Some(node) = self.nodes[self.head].full {
                    self.visit(node, stats)?;
                }
            }
            _ => unreachable!(),
        };
        Ok(self.head != before)
    }

    fn command(&self, t: Turn) -> Option<Value> {
        let root = self.root();
        let cues = rows(root, "cues");
        let video = clips(root, "video_tracks", 0);
        let fresh = format!("r{}", t.rank);
        let inner = |start: i64, end: i64| {
            let len = (end - start).max(1);
            start
                + match (t.bits >> 41) % 8 {
                    0 => 0,
                    1 => 1,
                    2 => len - 1,
                    3 => len,
                    _ => (t.bits >> 30) as i64 % len,
                }
        };
        Some(match t.op {
            Op::Split => {
                let v = video.get(t.pick(video.len()))?;
                json!({"op":"split","id":format!("video:{}",id(v)),
                    "at":inner(ms(v,"timeline_in_ms"),ms(v,"timeline_out_ms")),"new_id":fresh})
            }
            Op::Ripple => {
                let start = if t.bits.is_multiple_of(4) && !cues.is_empty() {
                    let c = &cues[t.pick(cues.len())];
                    (ms(c, "start_ms") + ((t.bits >> 10) % 3) as i64 - 1).max(0)
                } else {
                    t.pick(11500) as i64
                };
                json!({"op":"ripple","start":start,"end":start+1+((t.bits>>16)%2400) as i64})
            }
            Op::Merge => {
                let i = t.pick(cues.len().saturating_sub(1));
                json!({"op":"merge","id":format!("cue:{}",id(cues.get(i)?)),
                    "other":format!("cue:{}",id(cues.get(i+1)?))})
            }
            Op::Divide | Op::Text => {
                let c = cues.get(t.pick(cues.len()))?;
                let key = format!("cue:{}", id(c));
                if t.op == Op::Text {
                    json!({"op":"manual_text","id":key,"original":c["text"],"epoch":0,
                           "text":format!("手改{}👩‍💻",t.bits%9999)})
                } else {
                    json!({"op":"split","id":key,"at":inner(ms(c,"start_ms"),ms(c,"end_ms")),"new_id":fresh})
                }
            }
            Op::Lock => {
                let (key, was) = match t.pick(5) {
                    0 => ("video:V1", root["video_tracks"][0]["locked"] == true),
                    1 => ("audio:A1", root["audio_tracks"][0]["locked"] == true),
                    2 => ("audio:A2", root["audio_tracks"][1]["locked"] == true),
                    3 => ("cue:S00", locked(root, "S00")),
                    _ => ("cue:S01", locked(root, "S01")),
                };
                json!({"op":"lock","id":key,"locked":!was})
            }
            Op::Visibility => json!({"op":"visibility","id":"cue:S01",
                "enabled":root["studio_state"]["subtitle_track_visibility"]["S01"]==false}),
            _ => return None,
        })
    }

    fn candidate(&self, t: Turn) -> Option<Value> {
        let mut next = self.root().clone();
        if t.op == Op::Translate {
            let cues = rows(self.root(), "cues");
            let cue = cues.get(t.pick(cues.len()))?;
            let key = id(cue);
            let tr = if t.bits.is_multiple_of(5) {
                String::new()
            } else {
                format!("manual {}", t.bits % 99)
            };
            let meta = &mut next["generation_metadata"];
            if tr.is_empty() {
                meta["translations"].as_object_mut()?.remove(key);
            } else {
                meta["translations"][key] = json!(tr);
            }
            meta["translation_records"]["records"][key] = json!({
                "text":tr,"origin":"manual","cleared":tr.is_empty(),"source_text":cue["text"],
                "target":"en","status":if tr.is_empty() {"cleared"} else {"done"}});
        } else {
            let list = next["audio_tracks"][1]["clips"].as_array_mut()?;
            let clip = list.last_mut()?;
            let rate = [0.5, 1., 1.25, 1.5, 2., 4.][t.pick(6)];
            let length = ((ms(clip, "source_out_ms") - ms(clip, "source_in_ms")) as f64 / rate)
                .round_ties_even() as i64;
            if length < 1 {
                return None;
            }
            clip["playback_rate"] = json!(rate);
            clip["timeline_out_ms"] = json!(ms(clip, "timeline_in_ms") + length);
        }
        Some(next)
    }

    fn commit(
        &mut self,
        t: Turn,
        command: Option<Value>,
        candidate: Option<Value>,
    ) -> Result<bool> {
        let parent = self.head;
        let name = format!("n{}_{}", t.rank, self.nodes.len());
        let mut q = json!({"parent":self.nodes[parent].name,"target":name});
        if let Some(cmd) = &command {
            q["op"] = json!("studio_native");
            q["command"] = cmd.clone();
        } else if let Some(after) = &candidate {
            q["op"] = json!("studio_edit");
            if after == self.root() {
                return Ok(false);
            }
            if t.op == Op::Translate && t.bits.is_multiple_of(2) {
                let cues = rows(self.root(), "cues");
                let key = id(&cues[t.pick(cues.len())]);
                let bank = &self.root()["generation_metadata"];
                q["field_intent"] = json!({"kind":"translation","id":key,"had_records":true,
                    "had_view":true,"before":bank["translations"][key].as_str().unwrap_or(""),
                    "before_record":bank["translation_records"]["records"][key],
                    "record":after["generation_metadata"]["translation_records"]["records"][key]});
                q["publish_token"] = json!(format!("{:032x}", t.bits));
            } else {
                q["delta"] = json!(StudioDriver::delta(self.root(), after));
            }
        } else if t.op == Op::Stale {
            q["op"] = json!("studio_edit");
            q["delta"] = json!([[["cues", 0, "text"], ["stale"], ["lost"]]]);
        } else {
            return Ok(false);
        }
        let status = self.doc.status();
        if let Err(error) = self.doc.apply(&q) {
            ensure!(
                self.doc.status() == status,
                "I12 rejected request moved history: {error:#}"
            );
            self.check("I12 rejected request mutated document")?;
            // Distinguish an expected policy refusal from a broken happy path.
            let root = self.root();
            let must_accept = match t.op {
                Op::Lock => true,
                Op::Visibility => !locked(root, "S01"),
                Op::Speed => {
                    root["audio_tracks"][1]["locked"] != true && candidate.as_ref() != Some(root)
                }
                Op::Translate => {
                    let cues = rows(root, "cues");
                    let c = &cues[t.pick(cues.len())];
                    !locked(root, c["speaker_id"].as_str().unwrap())
                        && candidate.as_ref() != Some(root)
                }
                Op::Text => {
                    let cues = rows(root, "cues");
                    let c = &cues[t.pick(cues.len())];
                    let meta = &root["generation_metadata"];
                    !locked(root, c["speaker_id"].as_str().unwrap())
                        && q["command"]["text"] != c["text"]
                        && meta["translations"].get(id(c)).is_none()
                        && meta["translation_records"]["records"].get(id(c)).is_none()
                }
                _ => false,
            };
            if must_accept {
                anyhow::bail!("I12 legal command refused: {q} {error:#}");
            }
            return Ok(false);
        }
        ensure!(t.op != Op::Stale, "I12 stale delta committed");
        let new = self.doc.snapshot()?;
        let old = self.root();
        if let Some(expected) = candidate {
            ensure!(
                new == expected,
                "I07 wrong field delta: {}",
                diff(&new, &expected)
            );
        }
        shape(&new)?;
        retained(old, &new, t.op)?;
        edited(old, &new, command.as_ref().unwrap_or(&Value::Null), t.op)?;
        timeline(old, &new, t, command.as_ref())?;
        let full = self.nodes[parent]
            .full
            .or_else(|| (t.op == Op::Highlight).then_some(parent));
        self.nodes.push(Node {
            name,
            root: new,
            parent,
            full,
        });
        self.head = self.nodes.len() - 1;
        Ok(true)
    }

    fn highlight(&mut self, t: Turn, stats: &mut Counts) -> Result<bool> {
        let plan = cuts::plan(self.root(), t.bits)?;
        let origin = self.head;
        for &(a, b) in plan.holes.iter().rev() {
            if !self.commit(t, Some(json!({"op":"ripple","start":a,"end":b})), None)? {
                self.visit(origin, stats)?;
                return Ok(false);
            }
        }
        plan.verify(self.root())?;
        Ok(origin != self.head)
    }

    pub fn step(&mut self, t: Turn, bridge: &mut Bridge, stats: &mut Counts) -> Result<bool> {
        let before = self.head;
        let ok = match t.op {
            Op::Jump | Op::Undo | Op::Redo | Op::Whole => self.travel(t, stats)?,
            Op::Translate | Op::Speed => self.commit(t, None, self.candidate(t))?,
            Op::Highlight => self.highlight(t, stats)?,
            Op::Save | Op::Open | Op::Flip | Op::Truncate | Op::MissingSeal | Op::Speaker => {
                let prev = self.saved.unwrap_or(self.nodes[self.head].parent);
                let current = if t.op == Op::Open {
                    self.saved.unwrap_or(self.head)
                } else {
                    self.head
                };
                let start = std::time::Instant::now();
                let ticket = if t.op == Op::MissingSeal {
                    Some(self.doc.ticket()?)
                } else {
                    None
                };
                let outcome = bridge.check(
                    t,
                    &self.nodes[prev].root,
                    &self.nodes[current].root,
                    self.saved.is_some(),
                    ticket,
                )?;
                *stats.bridge_ms.entry(format!("{:?}", t.op)).or_default() +=
                    start.elapsed().as_millis();
                *stats.faults.entry(outcome).or_default() += 1;
                if t.op == Op::Save {
                    self.saved = Some(self.head);
                }
                true
            }
            _ => self.commit(t, self.command(t), None)?,
        };
        shape(self.root())?;
        if !ok || before == self.head || matches!(t.op, Op::Jump | Op::Undo | Op::Redo | Op::Whole)
        {
            timeline(&self.nodes[before].root, self.root(), t, None)?;
        }
        // A real checkout to the root and back after *every* step, including refusals.
        let here = self.head;
        self.visit(0, stats)?;
        self.check("I13 root mismatch")?;
        self.visit(here, stats)?;
        self.check("I14 redo mismatch")?;
        Ok(ok)
    }
}

#[cfg(test)]
mod long_history {
    use super::*;

    #[test]
    fn undo_each_of_192_edits_then_cross_a_cold_branch() -> Result<()> {
        let mut scene = Scene::new(13)?;
        let mut counts = Counts::default();
        let mut bridge = Bridge::default();
        // Each text change targets the same manual caption. Translation
        // changes on the other branch target a different caption.
        for rank in 0..192 {
            let t = Turn {
                op: Op::Text,
                rank,
                bits: (rank as u64 + 1) * 6,
            };
            ensure!(
                scene.step(t, &mut bridge, &mut counts)?,
                "missing text step {rank}"
            );
        }
        let tip = scene.head;
        for target in (0..tip).rev() {
            scene.visit(target, &mut counts)?;
        }
        for target in 1..=tip {
            scene.visit(target, &mut counts)?;
        }
        scene.visit(64, &mut counts)?;
        for rank in 192..256 {
            let t = Turn {
                op: Op::Translate,
                rank,
                bits: rank as u64 * 6 + 2,
            };
            ensure!(
                scene.step(t, &mut bridge, &mut counts)?,
                "missing translation step {rank}"
            );
        }
        let branch = scene.head;
        for target in [tip, branch, 0, tip, 64, branch, 0] {
            scene.visit(target, &mut counts)?;
        }
        scene.check("long history root mismatch")
    }
}
