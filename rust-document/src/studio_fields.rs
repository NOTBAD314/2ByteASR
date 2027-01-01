//! Non-structural Studio transactions. Build a candidate containing only the
//! addressed rows and state entries. All checks precede the first live write.
use super::{Document, Row, Shared, apply_studio_delta, shared::Sequence};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet},
    sync::Arc,
};

impl Document {
    pub(crate) fn invalidate_cue_ranks(&mut self) {
        self.cue_keys.take();
    }

    pub(super) fn cue_keys(&self) -> &Arc<Vec<Arc<str>>> {
        self.cue_keys.get_or_init(|| self.order_after(&self.rows.changed(&self.base_rows)))
    }

    /// Mirrors stored_order: deleting or retyping alone preserves file
    /// order. Reversing a previous ripple can restore every position even
    /// though the current row Arcs are different from the imported ones.
    pub(super) fn order_after(&self, changes: &[super::caption_edit::Changed]) -> Arc<Vec<Arc<str>>> {
        let moved = changes.iter().any(|(_, now, was)| now.is_some_and(|r| {
            r.kind == "cue" && was.is_none_or(|b| super::caption_geometry(b) != super::caption_geometry(r))
        }));
        if !moved {
            if !changes.iter().any(|(_, now, was)| now.is_none() && was.is_some_and(|r| r.kind == "cue")) {
                return self.cue_order.clone();
            }
            return Arc::new(self.cue_order.iter().filter(|k| self.rows.contains_key(k)).cloned().collect());
        }
        let added = changes.iter().filter(|(_, _, was)| was.is_none());
        let mut cues: Vec<_> = self.cue_order.iter()
            .filter_map(|key| Some((key, &**self.rows.get(key)?)))
            .chain(added.filter_map(|(key, now, _)| now.map(|row| (*key, row.as_ref()))))
            .filter(|(_, r)| r.kind == "cue")
            .collect();
        cues.sort_by(|a,b| super::caption_place(a.1).cmp(&super::caption_place(b.1)));
        Arc::new(cues.into_iter().map(|(key,_)| key.clone()).collect())
    }

    fn field_key(&self, group: &str, index: usize) -> Result<&str> {
        if group == "cues" {
            return self
                .cue_keys()
                .get(index)
                .map(|key| &**key)
                .context("missing caption rank");
        }
        let kind = match group {
            "video_tracks" => "video",
            "audio_tracks" => "audio",
            _ => anyhow::bail!("invalid target group"),
        };
        self.track_order
            .iter()
            .filter(|k| self.tracks[*k].kind == kind)
            .nth(index)
            .map(String::as_str)
            .context("missing track rank")
    }

    pub(crate) fn validate_targets(&self, targets: &Value) -> Result<()> {
        if targets.is_null() {
            return Ok(());
        }
        for row in targets.as_array().context("invalid target list")? {
            let group = row[0].as_str().context("invalid target")?;
            let rank = row[1].as_u64().context("missing rank")? as usize;
            let key = self.field_key(group, rank)?;
            ensure!(
                row[2] == key.split_once(':').unwrap().1,
                "stale Studio target"
            );
        }
        Ok(())
    }

    // Resolve ownership and locks on the accepted parent. An unlock or
    // unlink in the same batch cannot authorize a simultaneous curve edit.
    pub(crate) fn check_audio_control(&self, key: &str, new: &Value) -> Result<()> {
        let old = &self.root["studio_state"][key];
        for t in self.tracks.values().filter(|t| t.kind == "audio") {
            let linked = self
                .audio_owner(&t.id)
                .and_then(|id| self.tracks.get(&format!("video:{id}")));
            if t.locked || linked.is_some_and(|v| v.locked) {
                if key == "audio_keyframes" {
                    // Ducking follows the picture even over stationary music.
                    // Manual automation stays with the locked sound instead.
                    ensure!(
                        old[&t.id].get("manual") == new[&t.id].get("manual"),
                        "locked audio keyframes"
                    );
                } else {
                    ensure!(old.get(&t.id) == new.get(&t.id), "locked audio gain");
                }
            }
        }
        Ok(())
    }

    pub(crate) fn apply_fields(
        &mut self,
        delta: &Value,
        reverse: bool,
        admit: bool,
    ) -> Result<bool> {
        let entries = delta.as_array().context("invalid field batch")?;
        // Native lock edits live on tracks until the next projection. The field
        // path below reads the imported lock lists, which can be stale in either
        // direction. A caption projection resolves the effective parent first.
        if admit && self.native_edited {
            let speaker_fields = entries.iter().any(|r| {
                r[0][0] == "cues" || (r[0][0] == "studio_state"
                    && matches!(r[0][1].as_str(), Some("locked_speakers" | "subtitle_track_locks")))
            });
            let video_fields = entries.iter().any(|r| matches!(r[0][0].as_str(), Some("video_tracks" | "edit_sequence")));
            if (speaker_fields || video_fields) && self.tracks.iter().any(|(key, track)| {
                self.base_tracks.get(key).is_some_and(|base| {
                    (speaker_fields && track.kind == "cue" && (base.locked != track.locked || base.enabled != track.enabled))
                        || (video_fields && key == "video:V1" && base.locked != track.locked)
                })
            }) {
                return Ok(false);
            }
        }
        let mut projected = json!({"studio_state":{},"generation_metadata":{}});
        let mut targets = HashMap::<(String, usize), (String, usize)>::new();
        let mut fields = HashSet::new();
        let mut edits = Vec::with_capacity(entries.len());
        for entry in entries {
            ensure!(
                entry.as_array().is_some_and(|v| matches!(v.len(), 3 | 4)),
                "invalid record"
            );
            let mut record = entry.clone();
            let path = record[0].as_array_mut().context("invalid field path")?;
            let group = path
                .first()
                .and_then(Value::as_str)
                .context("empty path")?
                .to_owned();
            match group.as_str() {
                "studio_state" | "generation_metadata" if path.len() >= 2 => {
                    let key = path[1].as_str().context("invalid entry")?;
                    if key.is_empty()
                        || !self.root[&group].is_object()
                        || matches!(
                            key,
                            "caption_timeline"
                                | "subtitle_track_visibility"
                                | "speaker_roles"
                                | "editor_branch_journal_v1"
                                | "translation_records"
                                | "translations"
                        )
                        || (key == "manual_caption_text" && admit && (self.native_edited
                            || self.tracks.values().any(|t| t.kind == "cue" && t.locked)
                            || self.root["studio_state"]["locked_cue_ids"].as_array().is_some_and(|v| !v.is_empty())))
                        || (key == "cue_statuses"
                            && self.rows.values().any(|r| {
                                r.caption_words.as_ref().is_some_and(|own| own.review)
                            }))
                    {
                        return Ok(false);
                    }
                    if fields.insert((group.clone(), key.to_owned()))
                        && let Some(value) = self.entry(&group, key)
                    {
                        projected[&group][key] = value.clone();
                    }
                }
                "cues" | "video_tracks" | "audio_tracks" if path.len() >= 3 => {
                    let rank = path[1].as_u64().context("invalid rank")? as usize;
                    let field = path[2].as_str().context("invalid field")?;
                    if group == "cues" {
                        if matches!(
                            field,
                            "id" | "speaker_id" | "start_ms" | "end_ms" | "_rust_split_parent"
                        ) {
                            return Ok(false);
                        }
                    } else if !matches!(field, "name" | "muted" | "soloed" | "enabled" | "locked")
                        || path.len() != 3
                    {
                        return Ok(false);
                    }
                    if group != "cues"
                        && matches!(field, "enabled" | "locked")
                        && (self
                            .omitted(&format!("track:{}", self.field_key(&group, rank)?), field)
                            || !entry[1].as_array().is_some_and(|v| v.len() == 1)
                            || !entry[2].as_array().is_some_and(|v| v.len() == 1))
                    {
                        return Ok(false);
                    }
                    let id = (group.clone(), rank);
                    if !targets.contains_key(&id) {
                        let key = self.field_key(&group, rank)?;
                        let value = if group == "cues" {
                            let row = &self.rows[key];
                            if self.writes_manual_text(key, row) || row.caption_words.is_some() {
                                return Ok(false);
                            }
                            let value = self.row_json(key, row);
                            if admit {
                                ensure!(
                                    !crate::studio::locked(&self.root, &value),
                                    "locked caption"
                                );
                            }
                            value
                        } else {
                            let track = &self.tracks[key];
                            let mut value = (*track.extra).clone();
                            let shape = format!("track:{key}");
                            if track.locked || !self.omitted(&shape, "locked") {
                                value["locked"] = json!(if key == "video:V1" {
                                    self.imported_v1_lock
                                } else {
                                    track.locked
                                });
                            }
                            if !track.enabled || !self.omitted(&shape, "enabled") {
                                value["enabled"] = json!(track.enabled);
                            }
                            value
                        };
                        if projected[&group].is_null() {
                            projected[&group] = json!([]);
                        }
                        let rows = projected[&group].as_array_mut().unwrap();
                        targets.insert(id.clone(), (key.to_owned(), rows.len()));
                        rows.push(value);
                    }
                    let position = targets[&id].1;
                    if admit
                        && group == "cues"
                        && field == "appearance_generation"
                        && entry[1][0]
                            .as_u64()
                            .zip(projected[&group][position][field].as_u64())
                            .is_some_and(|(claimed, current)| claimed > current)
                    {
                        return Ok(false);
                    }
                    path[1] = json!(position);
                }
                "edit_sequence"
                    if path.len() == 2
                        && path[1] == "video_track_locked"
                        && self.sequence().is_object() =>
                {
                    projected["edit_sequence"] = json!({});
                    if let Some(locked) = self.sequence().get("video_track_locked") {
                        projected["edit_sequence"]["video_track_locked"] = locked.clone();
                    }
                    fields.insert((group, "video_track_locked".into()));
                }
                "styles" | "effects" | "style_recipes" | "glossary_ids" => {
                    if fields.insert((group.clone(), String::new()))
                        && let Some(value) = self.root.get(&group)
                    {
                        projected[&group] = value.clone();
                    }
                }
                _ => return Ok(false),
            }
            edits.push(record);
        }
        apply_studio_delta(&mut projected, &Value::Array(edits), reverse, !admit)?;
        let mut locks = None;
        let mut v1_lock = self.imported_v1_lock;
        let v1_asked = fields.iter().any(|(group, _)| group == "edit_sequence")
            || targets.values().any(|(key, _)| key == "video:V1");
        let mut sequence_lock =
            v1_asked && self.sequence()["video_track_locked"].as_bool().unwrap_or(false);
        let mut v1_changed = false;
        for (group, key) in &fields {
            if admit && group == "studio_state" && matches!(key.as_str(), "audio_track_gain_db" | "audio_keyframes") {
                self.check_audio_control(key, &projected[group][key])?;
            }
            if group == "studio_state"
                && matches!(key.as_str(), "locked_speakers" | "subtitle_track_locks")
            {
                let mut ids = HashSet::new();
                for name in ["locked_speakers", "subtitle_track_locks"] {
                    let next = if fields.contains(&(group.clone(), name.into())) {
                        &projected[group]
                    } else {
                        &self.root[group]
                    };
                    if let Some(values) = next.get(name) {
                        for id in values.as_array().context("invalid speaker locks")? {
                            ids.insert(id.as_str().context("invalid speaker lock")?.to_owned());
                        }
                    }
                }
                locks = Some(ids);
            }
            if group == "edit_sequence" {
                sequence_lock = projected[group][key]
                    .as_bool()
                    .context("invalid sequence lock")?;
                v1_changed = true;
            }
        }
        let mut rows = Vec::<(String, Row)>::new();
        let mut tracks = Vec::new();
        for ((group, _), (key, index)) in targets {
            let mut value = projected[&group][index].take();
            let obj = value.as_object_mut().context("invalid row")?;
            if group == "cues" {
                if admit {
                    ensure!(
                        !crate::studio::locked(&self.root, &value),
                        "locked destination"
                    );
                }
                let mut row = (*self.rows[&key]).clone();
                row.text = value["text"].as_str().context("invalid text")?.to_owned();
                for name in ["id", "start_ms", "end_ms", "speaker_id", "text"] {
                    value.as_object_mut().unwrap().remove(name);
                }
                row.extra = Arc::new(value);
                rows.push((key, row));
            } else {
                let mut track = (*self.tracks[&key]).clone();
                let locked = obj
                    .remove("locked")
                    .map_or(Some(false), |v| v.as_bool())
                    .context("invalid lock")?;
                track.enabled = obj
                    .remove("enabled")
                    .map_or(Some(true), |v| v.as_bool())
                    .context("invalid track enabled")?;
                track.locked = locked;
                if key == "video:V1" {
                    v1_changed = true;
                    v1_lock = locked;
                    track.locked |= sequence_lock;
                }
                track.extra = Arc::new(value);
                tracks.push((key, track));
            }
        }
        // Everything below is infallible. Shared snapshots retain their prior
        // row and metadata Arcs, even while a background ticket is being read.
        if !fields.is_empty() {
            let root = Arc::make_mut(&mut self.root);
            for (group, key) in fields {
                if !key.is_empty() && Shared::holds(&group, &key) {
                    let value = projected[&group].get_mut(&key).map(Value::take);
                    self.shared.put(&group, &key, value);
                    continue;
                }
                if group == "edit_sequence" {
                    let mut sequence = self.shared.sequence().map_or(Value::Null, |held| held.value().clone());
                    sequence[&key] = projected[&group][&key].take();
                    self.shared.set_sequence(Sequence::new(|| sequence));
                    continue;
                }
                let (src, dst, key) = if key.is_empty() {
                    (&mut projected, &mut *root, group)
                } else {
                    (&mut projected[&group], &mut root[&group], key)
                };
                if let Some(value) = src.get_mut(&key) {
                    dst[&key] = value.take();
                } else {
                    dst.as_object_mut().unwrap().remove(&key);
                }
            }
        }
        for (key, row) in rows {
            if self.base_rows[&key].text != row.text {
                let base = Arc::make_mut(&mut self.base_rows).get_mut(&key).unwrap();
                Arc::make_mut(base).text.clone_from(&row.text);
            }
            self.rows.insert(key, Arc::new(row));
        }
        if let Some(ids) = locks {
            for track in self.tracks.values_mut().filter(|t| t.kind == "cue") {
                Arc::make_mut(track).locked = ids.contains(&track.id);
                Arc::make_mut(&mut self.base_tracks)
                    .insert(format!("cue:{}", track.id), track.clone());
            }
        }
        for (key, track) in tracks {
            self.tracks.insert(key.clone(), Arc::new(track));
        }
        if v1_changed && let Some(track) = self.tracks.get_mut("video:V1") {
            self.imported_v1_lock = v1_lock;
            Arc::make_mut(track).locked = v1_lock || sequence_lock;
            Arc::make_mut(&mut self.base_tracks).insert("video:V1".into(), track.clone());
        }
        Ok(true)
    }
}
