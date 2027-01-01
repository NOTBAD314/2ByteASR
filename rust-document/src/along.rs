//! What moves with a cut and is neither a clip nor a caption: the in and out points, markers,
//! chapters, volume curves and transitions. The editor works them out with the rules of its ordinary cut and sends both
//! versions; they are one step with the cut, here and on undo. The list an ignored speaker waits for is added to here.
use super::*;
use anyhow::bail;

const SEQUENCE: &str = "edit_sequence";
const STATE: &str = "studio_state";
/// The edits made while somebody is ignored (``set_aside_captions.py``); there is none until the first.
const WAITING: &str = "set_aside_edits";
const PLACES: [(&str, &str); 7] = [
    (SEQUENCE, "in_point_ms"),
    (SEQUENCE, "out_point_ms"),
    (SEQUENCE, "markers"),
    (STATE, "chapter_bar"),
    (STATE, "audio_keyframes"),
    (STATE, "clip_transitions"),
    (STATE, WAITING),
];

pub(crate) struct Along {
    group: &'static str,
    key: &'static str,
    /// Null: the field is not there. No field that goes along is ever null itself.
    was: Value,
    now: Value,
}

impl Along {
    pub(crate) fn record(&self, reverse: bool) -> Value {
        let (a, b) = if reverse { (&self.now, &self.was) } else { (&self.was, &self.now) };
        let side = |value: &Value| if value.is_null() { json!([]) } else { json!([value]) };
        json!([[self.group, self.key], side(a), side(b)])
    }
}

/// Whether the command says what becomes of this field of the project.
pub(crate) fn takes(cmd: &Value, field: &str) -> bool {
    let records = cmd.get("along").and_then(Value::as_array);
    records.is_some_and(|records| records.iter().any(|record| record[0][1] == field))
}

/// Where a moment is once `a` to `b` is cut out.
fn closed(ms: &Value, a: i64, b: i64) -> Result<i64> {
    let ms = ms.as_i64().context("a moment that is no whole number")?;
    Ok(if ms < b { ms.min(a) } else { ms - (b - a) })
}

/// The list with one more cut, as ``set_aside_captions.note`` writes it.
fn noted(was: &Value, a: i64, b: i64) -> Result<Value> {
    let mut now = if was.is_null() { json!({"version":1,"edits":[]}) } else { was.clone() };
    let edits = now.get_mut("edits").and_then(Value::as_array_mut).context("invalid edits to wait for")?;
    edits.push(json!({"kind":"cut","ranges":[[a, b]]}));
    Ok(now)
}

/// What an edit may change of a transition: the clips it is between, and how long it can still be.
const JOINED: [&str; 9] = [
    "track_id",
    "left_clip_id",
    "right_clip_id",
    "left_linked_video_clip_id",
    "right_linked_video_clip_id",
    "start_ms",
    "end_ms",
    "source_ms",
    "type",
];

/// The editor finds the clips a transition is between now. It cannot make one here, nor another look.
/// Whether those clips are there is known once the edit is worked out: `lands`.
fn fewer(was: &Value, now: &Value) -> bool {
    let (Some(was), Some(now)) = (was.as_array(), now.as_array()) else {
        return false;
    };
    let mut seen = Vec::new();
    now.iter().all(|item| {
        let (Some(id), Some(fields)) = (item["id"].as_str(), item.as_object()) else {
            return false;
        };
        let Some(old) = was.iter().find(|old| old["id"] == id).and_then(Value::as_object) else {
            return false;
        };
        let free = |key: &String| key == "duration_ms" || JOINED.contains(&key.as_str());
        let same = |a: &serde_json::Map<String, Value>, b: &serde_json::Map<String, Value>| {
            a.iter().all(|(key, value)| free(key) || b.get(key) == Some(value))
        };
        let long = |fields: &serde_json::Map<String, Value>| fields.get("duration_ms").and_then(Value::as_i64);
        let lasts = item == &Value::Object(old.clone())
            || long(fields).is_some_and(|now| now > 0 && long(old).is_none_or(|was| now <= was.max(1)));
        let once = !seen.contains(&id);
        seen.push(id);
        once && lasts && same(fields, old) && same(old, fields)
    })
}

/// A point of a volume curve: when, how loud, and how it goes on from there.
fn point(row: &Value) -> Option<(i64, f64, &str)> {
    let row = row.as_array().filter(|row| matches!(row.len(), 2 | 3))?;
    let (ms, db) = (row[0].as_i64()?, row[1].as_f64()?);
    let on = row.get(2).map_or(Some("linear"), Value::as_str)?;
    let known = ms >= 0 && (-60.0..=24.0).contains(&db) && matches!(on, "linear" | "smooth" | "hold");
    known.then_some((ms, db, on))
}

fn points(side: &Value) -> Option<Vec<(i64, f64, &str)>> {
    side.as_array()?.iter().map(point).collect()
}

/// Points outside the cut are as loud as before, where the cut puts them. The editor may add some where
/// a stretch was broken off, between the points beside the cut and no louder or softer than the curve was.
fn bends(was: &Value, now: &Value, a: i64, b: i64) -> bool {
    let (Some(old), Some(new)) = (points(was), points(now)) else {
        return false;
    };
    if new.windows(2).any(|two| two[0].0 >= two[1].0) {
        return false;
    }
    let kept: Vec<_> = old
        .iter()
        .filter(|(ms, ..)| *ms < a || *ms >= b)
        .map(|&(ms, db, on)| (if ms < a { ms } else { ms - (b - a) }, db, on))
        .collect();
    let stays = kept.iter().all(|&(ms, db, on)| {
        new.binary_search_by_key(&ms, |point| point.0).is_ok_and(|at| {
            new[at].1 == db && (new[at].2 == on || (on, new[at].2) == ("smooth", "linear"))
        })
    });
    let before = kept.iter().rev().find(|point| point.0 < a).map_or(i64::MIN, |point| point.0);
    let after = kept.iter().find(|point| point.0 >= a).map_or(i64::MAX, |point| point.0);
    let low = old.iter().fold(f64::MAX, |low, point| low.min(point.1)) - 1e-6;
    let high = old.iter().fold(f64::MIN, |high, point| high.max(point.1)) + 1e-6;
    stays
        && new.iter().all(|&(ms, db, _)| {
            kept.binary_search_by_key(&ms, |point| point.0).is_ok()
                || before < ms && ms < after && (low..=high).contains(&db)
        })
}

/// The curves of every lane after a cut. One drawn by hand stays with a sound that stays; the ducking
/// of music answers the voice, which moved. `stays` says which lanes do.
fn curves(was: &Value, now: &Value, a: i64, b: i64, stays: impl Fn(&str) -> bool) -> bool {
    let (Some(was), Some(now)) = (was.as_object(), now.as_object()) else {
        return false;
    };
    was.keys().eq(now.keys())
        && was.iter().zip(now.values()).all(|((lane, was), now)| {
            let (Some(old), Some(new)) = (was.as_object(), now.as_object()) else {
                return was == now;
            };
            old.keys().eq(new.keys())
                && old.iter().zip(new.values()).all(|((kind, was), now)| {
                    let moves = kind == "duck" || kind == "manual" && !stays(lane);
                    was == now && (!moves || was.as_array().is_none_or(Vec::is_empty))
                        || moves && bends(was, now, a, b)
                })
        })
}

/// What only has times is checked, not taken on trust.
fn follows(key: &str, was: &Value, now: &Value, a: i64, b: i64) -> Result<bool> {
    let (list, times): (_, &[&str]) = match key {
        "markers" => (was, &["time_ms"]),
        "chapter_bar" => (&was["chapters"], &["start_ms", "end_ms"]),
        _ => return Ok(now.as_i64() == Some(closed(was, a, b)?)),
    };
    let mut list = list.as_array().context("nothing to take along")?.clone();
    for item in &mut list {
        let item = item.as_object_mut().context("invalid mark")?;
        for time in times {
            let ms = closed(item.get(*time).context("a mark without a time")?, a, b)?;
            item.insert((*time).into(), json!(ms));
        }
    }
    if key == "markers" {
        return Ok(now.as_array() == Some(&list));
    }
    list.retain(|chapter| chapter["end_ms"].as_i64() > chapter["start_ms"].as_i64());
    let mut bar = was.clone();
    bar["chapters"] = Value::Array(list);
    Ok(*now == bar)
}

impl Document {
    /// The fields a cut takes along, checked against what they are now.
    pub(crate) fn along(&self, cmd: &Value) -> Result<Vec<Along>> {
        let Some(records) = cmd.get("along") else {
            return Ok(Vec::new());
        };
        // A cut closes the film. Any other edit leaves what lies beside the clips where it is.
        let cut = cmd["op"] == "ripple";
        let time = |name: &str| cmd[name].as_i64().context("invalid ripple interval");
        let (a, b) = if cut { (time("start")?, time("end")?) } else { (0, 0) };
        let mut found: Vec<Along> = Vec::new();
        for record in records.as_array().context("invalid fields of a cut")? {
            let [path, was, now] = record.as_array().map_or(&[][..], Vec::as_slice) else {
                bail!("invalid field of a cut");
            };
            let (group, key) = PLACES
                .into_iter()
                .find(|(group, key)| *path == json!([group, key]))
                .context("a cut cannot take this field along")?;
            ensure!(found.iter().all(|part| part.key != key), "a field twice in a cut");
            if key == WAITING {
                // The list can be long, and every cut adds to it: a command only says that somebody waits.
                ensure!(cut && *was == json!([]) && *now == json!([]), "{key} are written here");
                let was = self.root[STATE].get(key).cloned().unwrap_or_default();
                let now = noted(&was, a, b)?;
                found.push(Along { group, key, was, now });
                continue;
            }
            let one = |side: &Value| match side.as_array().map(Vec::as_slice) {
                Some([value]) if !value.is_null() => Ok(value.clone()),
                _ => bail!("invalid field of a cut"),
            };
            let (was, now) = (one(was)?, one(now)?);
            let held = match group {
                SEQUENCE => self.sequence().get(key),
                _ => self.root[STATE].get(key),
            };
            ensure!(held == Some(&was), "stale {key}");
            let sound = match key {
                "clip_transitions" => fewer(&was, &now),
                "audio_keyframes" if cut => curves(&was, &now, a, b, |lane| {
                    let fixed = cmd["fixed_audio"].as_array();
                    fixed.is_some_and(|lanes| lanes.iter().any(|id| id == lane))
                        || !self.tracks.contains_key(&format!("audio:{lane}"))
                }),
                "audio_keyframes" => was == now,
                _ => cut && follows(key, &was, &now, a, b)?,
            };
            ensure!(sound, "{key} that do not follow the edit");
            found.push(Along { group, key, was, now });
        }
        Ok(found)
    }

    /// Whether the clips the transitions name are there once the edit is made.
    pub(crate) fn lands(&self, along: &[Along], rows: &[(String, Option<Arc<Row>>, Option<Arc<Row>>)]) -> Result<()> {
        let Some(part) = along.iter().find(|part| part.key == "clip_transitions" && part.was != part.now) else {
            return Ok(());
        };
        for item in part.now.as_array().into_iter().flatten() {
            let media = item["media"].as_str().context("a transition of nothing")?;
            for side in ["left_clip_id", "right_clip_id"] {
                let Some(id) = item[side].as_str().filter(|id| !id.is_empty()) else {
                    continue;
                };
                let key = format!("{media}:{id}");
                let after = match rows.iter().find(|row| row.0 == key) {
                    Some((_, _, after)) => after.as_ref(),
                    None => self.rows.get(&key),
                };
                ensure!(
                    after.is_some_and(|row| item["track_id"] == row.track.as_str()),
                    "a transition beside a clip that is not there"
                );
            }
        }
        Ok(())
    }

    pub(crate) fn put_along(&mut self, part: &Along, forward: bool) {
        let value = if forward { &part.now } else { &part.was }.clone();
        let key = part.key;
        if part.group == STATE {
            let state = &mut Arc::make_mut(&mut self.root)[STATE];
            match state.as_object_mut() {
                Some(state) if value.is_null() => drop(state.remove(key)),
                _ => state[key] = value,
            }
            return;
        }
        // The list of clips in the same record is long, and nothing but a file reads it.
        let held = self.shared.sequence().cloned();
        let sequence = shared::Sequence::new(move || {
            let mut whole = held.map_or(Value::Null, |held| held.value().clone());
            whole[key] = value;
            whole
        });
        self.shared.set_sequence(sequence.clone());
        crate::beside::run(move || {
            sequence.value();
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_cut_is_added_to_what_an_ignored_speaker_waits_for() {
        let cut = json!({"kind":"cut","ranges":[[1000, 1400]]});
        assert_eq!(noted(&Value::Null, 1000, 1400).unwrap(), json!({"version":1,"edits":[cut]}));
        let was = json!({"version":1,"edits":[{"kind":"open","at":5,"width":9}],"since":{"S01":1}});
        let now = json!({"version":1,"edits":[{"kind":"open","at":5,"width":9}, cut],"since":{"S01":1}});
        assert_eq!(noted(&was, 1000, 1400).unwrap(), now);
        for wrong in [json!({}), json!([]), json!("x"), json!({"edits":{}})] {
            assert!(noted(&wrong, 1000, 1400).is_err(), "{wrong}");
        }
        let part = Along { group: STATE, key: WAITING, was: Value::Null, now: now.clone() };
        assert_eq!(part.record(false), json!([[STATE, WAITING], [], [now]]));
        assert_eq!(part.record(true), json!([[STATE, WAITING], [now], []]));
    }

    #[test]
    fn a_volume_curve_goes_where_the_cut_puts_it() {
        // 1000 to 1400 is cut out of [700, 1200, 5200].
        let was = json!([[700, -3.0, "smooth"], [1200, 6.0], [5200, 1.0, "hold"]]);
        let good = json!([[700, -3.0, "linear"], [900, 1.5, "linear"], [999, 3.0, "linear"], [1000, 5.5, "linear"], [4800, 1.0, "hold"]]);
        assert!(bends(&was, &good, 1000, 1400));
        for wrong in [
            was.clone(),
            json!([[700, -3.0, "smooth"]]),
            json!([[700, -3.0, "hold"], [4800, 1.0, "hold"]]),
            json!([[700, -3.0], [4800, 2.0, "hold"]]),
            json!([[300, -3.0], [700, -3.0], [4800, 1.0, "hold"]]),
            json!([[700, -3.0], [900, 20.0], [4800, 1.0, "hold"]]),
            json!([[700, -3.0], [900, 1.0], [900, 1.0], [4800, 1.0, "hold"]]),
            json!([[-9000, -3.0], [700, -3.0], [4800, 1.0, "hold"]]),
            json!([[700, -3.0], [4800, 1.0, "bounce"]]),
            json!("x"),
            Value::Null,
        ] {
            assert!(!bends(&was, &wrong, 1000, 1400), "{wrong}");
        }
    }

    #[test]
    fn a_curve_drawn_by_hand_stays_with_a_sound_that_stays() {
        let was = json!({"A2":{"manual":[[5000, 0.0, "linear"]],"duck":[[5000, -9.0, "linear"]],"duck_settings":{"db":-9}}});
        let with = |manual: i64, duck: i64, db: i64| {
            json!({"A2":{"manual":[[manual, 0.0, "linear"]],"duck":[[duck, -9.0, "linear"]],"duck_settings":{"db":db}}})
        };
        assert!(curves(&was, &with(4600, 4600, -9), 1000, 1400, |_| false));
        assert!(curves(&was, &with(5000, 4600, -9), 1000, 1400, |_| true));
        assert!(!curves(&was, &with(4600, 4600, -9), 1000, 1400, |_| true));
        assert!(!curves(&was, &with(5000, 4600, -9), 1000, 1400, |_| false));
        assert!(!curves(&was, &with(4600, 5000, -9), 1000, 1400, |_| false));
        assert!(!curves(&was, &with(4600, 4600, -3), 1000, 1400, |_| false));
        assert!(!curves(&was, &json!({}), 1000, 1400, |_| false));
    }

    #[test]
    fn a_transition_only_changes_its_clips_and_gets_no_longer() {
        let was = json!([{"id":"t","media":"video","left_clip_id":"a","right_clip_id":"b","duration_ms":300,"look":"wipe"}]);
        let with = |key: &str, value: Value| {
            let mut now = was.clone();
            now[0][key] = value;
            now
        };
        for good in [was.clone(), json!([]), with("left_clip_id", json!("a2")), with("duration_ms", json!(120)), with("type", json!("cross_dissolve"))] {
            assert!(fewer(&was, &good), "{good}");
        }
        let twice = json!([was[0], was[0]]);
        for wrong in [with("look", json!("zoom")), with("id", json!("u")), with("duration_ms", json!(-5)), with("duration_ms", json!(301)), with("new", json!(1)), json!([{"id":"t"}]), twice, Value::Null] {
            assert!(!fewer(&was, &wrong), "{wrong}");
        }
    }
}
