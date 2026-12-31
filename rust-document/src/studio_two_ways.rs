//! Every edit two ways: with only the captions it names read again, and with the whole project
//! written out and read again. The answers, the refusals and the documents have to be the same.
use super::*;
use crate::model::{exactly, long_way, receipts_written, rows_read, short_edits};

struct Dice(u64);
impl Dice {
    fn roll(&mut self, sides: usize) -> usize {
        self.0 = self.0.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        (self.0 >> 33) as usize % sides
    }
    fn one<'a, T>(&mut self, list: &'a [T]) -> &'a T {
        &list[self.roll(list.len())]
    }
}

const CUES: usize = 14;

fn clip(id: &str, at: i64, len: i64, source: i64) -> Value {
    json!({"id":id,"asset_id":"m","timeline_in_ms":at,"timeline_out_ms":at+len,
        "source_in_ms":source,"source_out_ms":source+len,"name":id})
}

fn words(at: i64, text: &str) -> Vec<Value> {
    (0i64..).zip(text.chars())
        .map(|(i, c)| json!({"text":c.to_string(),"start_ms":at+i*200,"end_ms":at+i*200+170,
            "char_start":i,"char_end":i+1}))
        .collect()
}

/// A film with everything a caption edit has to carry along, a little different for each seed.
fn film(dice: &mut Dice) -> Value {
    let mut cues = Vec::new();
    let mut receipts = json!({});
    let mut translations = json!({});
    let mut records = json!({});
    for i in 0..CUES as i64 {
        let id = format!("c{i}");
        let start = i * 1000 + dice.roll(200) as i64;
        let text = ["一", "二", "三", "四"][..2 + dice.roll(3)].concat();
        let mut cue = json!({"id":id,"start_ms":start,"end_ms":start + 700 + dice.roll(600) as i64,"text":text,
            "speaker_id":dice.one(&["S00","S00","S01","S02"]),"style_id":"s"});
        match dice.roll(8) {
            0 => {
                cue.as_object_mut().unwrap().remove("speaker_id");
            }
            1 => cue["original_text"] = cue["text"].clone(),
            2 => cue["appearance_generation"] = json!(3),
            3 => cue["appearance_override"] = json!({"text_marks":[{"start":0,"end":1}]}),
            4 => cue["transform"] = json!({"display_handoff":{"base_display_interval_ms":[start,start+900]}}),
            _ => (),
        }
        cues.push(cue);
        if dice.roll(5) > 0 {
            receipts[&id] = json!({"words":words(start, &text),"text":text,"word_clock_offset_ms":0,"display_interval":[start,start+700]});
            if dice.roll(3) == 0 {
                receipts[&id]["evidence_clock_offset_ms"] = json!(7);
            }
        }
        if dice.roll(4) == 0 {
            translations[&id] = json!(format!("T{i}"));
            records[&id] = json!({"text":format!("T{i}"),"source":text});
        }
    }
    if dice.roll(3) == 0 {
        cues.swap(3, 7);
    }
    let video: Vec<_> = (0..5).map(|i| clip(&format!("v{i}"), i * 3000, 3000, i * 3000)).collect();
    let audio: Vec<_> = (0..5)
        .map(|i| {
            let mut row = clip(&format!("a{i}"), i * 3000, 3000, i * 3000);
            row["linked_video_clip_id"] = json!(format!("v{i}"));
            row["gain_db"] = json!(-1.5);
            row
        })
        .collect();
    let mut music = vec![clip("m0", 500, 4000, 100), clip("m1", 6000, 5000, 900)];
    if dice.roll(2) == 0 {
        for name in ["timeline_out_ms", "source_in_ms"] {
            music[0].as_object_mut().unwrap().remove(name);
        }
    }
    if dice.roll(4) == 0 {
        music.push(json!({"id":"m2","asset_id":"n","source_out_ms":300}));
    }
    if dice.roll(4) == 0 {
        music[1]["playback_rate"] = json!(2.0);
        music[1]["timeline_out_ms"] = json!(8500);
    }
    let segments: Vec<_> = (0..5i64)
        .map(|i| json!({"id":format!("v{i}"),"source_path":"m.mp4","timeline_in_ms":i*3000,"timeline_out_ms":i*3000+3000,
            "source_in_ms":i*3000,"source_out_ms":i*3000+3000,"note":i}))
        .collect();
    let mut p = json!({"media":{"path":"m.mp4","duration_ms":60_000},"schema_version":1,"project_id":"p","cues":cues,
        "speakers":[{"id":"S00","name":"A"},{"id":"S01","name":"B","hidden":true}],
        "styles":[{"id":"s"}],
        "media_pool":[{"asset_id":"m","canonical_source":"m.mp4"},{"asset_id":"n","canonical_source":"n.wav"}],
        "av_track_groups":[{"id":"g","video_track_id":"V1","audio_track_id":"A1"}],
        "edit_sequence":{"version":1,"source_path":"m.mp4","segments":segments,"selected_segment_id":"v2","video_track_locked":false},
        "video_tracks":[{"id":"V1","name":"V1","locked":false,"clips":video},
            {"id":"V2","name":"V2","clips":[clip("o0", 2000, 1500, 0), clip("o1", 9000, 2500, 100)]}],
        "audio_tracks":[{"id":"A1","name":"A1","clips":audio},{"id":"A2","name":"A2","clips":music}],
        "asr_evidence":{"runs":[{"score":0.25}]},
        "generation_metadata":{"translations":translations,
            "translation_records":{"target":"en","records":records},"speech_coverage":{"ratio":0.5}},
        "studio_state":{"cue_statuses":{"c1":"ok"},"review_risks":{"c2":1},
            "chapters":[{"at_ms":4000,"name":"x"}],
            "caption_timeline":{"version":2,"source_archive":{"o":1},"instances":receipts}}});
    match dice.roll(16) {
        0 => p["studio_state"]["locked_speakers"] = json!(["S01"]),
        1 => p["studio_state"]["locked_cue_ids"] = json!(["c4"]),
        2 => p["studio_state"]["subtitle_track_locks"] = json!(["translation"]),
        3 => p["studio_state"]["clip_transitions"] = json!([{"id":"t","left":"v0","right":"v1"}]),
        4 => p["studio_state"]["audio_keyframes"] = json!({"A2":[{"at_ms":700,"db":-3}]}),
        5 => p["studio_state"]["caption_timeline"] = json!({"version":2}),
        6 => {
            p.as_object_mut().unwrap().remove("edit_sequence");
        }
        7 => p["edit_sequence"]["segments"][1]["id"] = json!("other"),
        8 => p["av_track_groups"][0]["linked"] = json!(false),
        9 => p["video_tracks"][0]["locked"] = json!(true),
        10 => p["generation_metadata"] = json!({}),
        11 => p["edit_sequence"] = json!({"version":1}),
        13 | 14 => {
            p.as_object_mut().unwrap().remove("media_pool");
            if dice.roll(2) == 0 {
                p["media"].as_object_mut().unwrap().remove("path");
                for segment in p["edit_sequence"]["segments"].as_array_mut().unwrap() {
                    segment.as_object_mut().unwrap().remove("source_path");
                }
            }
        }
        12 => p["video_tracks"].as_array_mut().unwrap().push(json!({"id":"V3"})),
        _ => (),
    }
    p
}

fn native(dice: &mut Dice, p: &Value) -> Value {
    let cues = p["cues"].as_array().unwrap();
    let lane = |field: &str| -> Vec<Value> {
        p[field].as_array().into_iter().flatten().flat_map(|t| t["clips"].as_array().cloned().unwrap_or_default()).collect()
    };
    let (video, audio) = (lane("video_tracks"), lane("audio_tracks"));
    let clips: Vec<(&str, &Value)> = video.iter().map(|c| ("video", c)).chain(audio.iter().map(|c| ("audio", c))).collect();
    let end = cues.iter().filter_map(|c| c["end_ms"].as_i64()).max().unwrap_or(2000).max(2000);
    let a = dice.roll(end as usize) as i64;
    let b = a + 1 + dice.roll(1800) as i64;
    let fresh = format!("n{}", dice.roll(1_000_000_000));
    if !cues.is_empty() && dice.roll(2) == 0 {
        let i = dice.roll(cues.len());
        let c = &cues[i];
        let id = format!("cue:{}", c["id"].as_str().unwrap());
        let (start, stop) = (c["start_ms"].as_i64().unwrap(), c["end_ms"].as_i64().unwrap());
        let at = start + dice.roll((stop - start) as usize + 1) as i64;
        return match dice.roll(11) {
            0 => json!({"op":"q","id":id,"at":at}),
            1 => json!({"op":"w","id":id,"at":at}),
            2 => json!({"op":"move","ids":[id],"by":dice.roll(900) as i64 - 400}),
            3 => json!({"op":"move","ids":[id],"by":50,"target_track":"S02"}),
            4 => json!({"op":"delete","ids":[id]}),
            5 => json!({"op":"split","id":id,"at":at,"new_id":fresh}),
            6 => json!({"op":"merge","id":id,"other":format!("cue:{}", cues[(i + 1) % cues.len()]["id"].as_str().unwrap())}),
            7 => json!({"op":"trim_end","id":id,"at":at}),
            8 => json!({"op":"trim_start","id":id,"at":at}),
            9 => json!({"op":"manual_text","id":id,"original":c["text"],"text":format!("w{fresh}"),"epoch":0}),
            _ => json!({"op":"style","id":id,"style_id":"s"}),
        };
    }
    if !clips.is_empty() && dice.roll(3) == 0 {
        let (kind, c) = *dice.one(&clips);
        let id = format!("{kind}:{}", c["id"].as_str().unwrap());
        let start = c["timeline_in_ms"].as_i64().unwrap_or(0);
        return match dice.roll(6) {
            0 => json!({"op":"delete","ids":[id]}),
            1 => json!({"op":"move","ids":[id],"by":dice.roll(900) as i64 - 400}),
            2 => json!({"op":"trim_end","id":id,"at":start + 200 + dice.roll(900) as i64}),
            3 => json!({"op":"split","id":id,"at":start + 200 + dice.roll(900) as i64,"new_id":fresh}),
            4 => json!({"op":"gain","id":id,"gain":-3.0}),
            _ => json!({"op":"lock","id":"audio:A2","locked":dice.roll(2) == 0}),
        };
    }
    let mut cut = json!({"op":"ripple","start":a,"end":b});
    match dice.roll(6) {
        0 => cut["fixed_audio"] = json!(["A2"]),
        1 | 2 => cut["unmeasured"] = json!({"basis":"text","note":"n"}),
        _ => (),
    }
    cut
}

/// The project after an edit of the kinds the window does itself.
fn edited(dice: &mut Dice, p: &mut Value) {
    let count = p["cues"].as_array().unwrap().len();
    let n = dice.roll(1_000_000);
    if count == 0 {
        p["cues"] = json!([{"id":format!("n{n}"),"start_ms":0,"end_ms":500,"text":"one"}]);
        return;
    }
    let i = dice.roll(count);
    match dice.roll(20) {
        0 => p["cues"][i]["start_ms"] = json!(dice.roll(16_000)),
        1 | 2 => {
            let by = dice.roll(800) as i64 - 300;
            for name in ["start_ms", "end_ms"] {
                p["cues"][i][name] = json!(p["cues"][i][name].as_i64().unwrap() + by);
            }
        }
        3 => p["cues"][i]["end_ms"] = json!(p["cues"][i]["start_ms"].as_i64().unwrap() + 40),
        4 | 5 if i + 1 < count => {
            let gone = p["cues"].as_array_mut().unwrap().remove(i + 1);
            p["cues"][i]["end_ms"] = gone["end_ms"].clone();
            p["cues"][i]["text"] = json!(format!("{}{}", p["cues"][i]["text"].as_str().unwrap(), gone["text"].as_str().unwrap()));
            let id = gone["id"].as_str().unwrap();
            if let Some(rows) = p.pointer_mut("/studio_state/caption_timeline/instances").and_then(Value::as_object_mut) {
                rows.remove(id);
            }
            if let Some(rows) = p.pointer_mut("/generation_metadata/translations").and_then(Value::as_object_mut) {
                rows.remove(id);
            }
        }
        6 | 7 => {
            let mut right = p["cues"][i].clone();
            let (a, b) = (right["start_ms"].as_i64().unwrap(), right["end_ms"].as_i64().unwrap());
            if b - a > 2 {
                p["cues"][i]["end_ms"] = json!((a + b) / 2);
                right["start_ms"] = json!((a + b) / 2);
                right["id"] = json!(format!("n{n}"));
                p["cues"].as_array_mut().unwrap().insert(i + 1, right);
            }
        }
        8 => {
            p["cues"].as_array_mut().unwrap().remove(i);
        }
        9 => {
            let at = dice.roll(15_000);
            let mut row = json!({"id":format!("n{n}"),"start_ms":at,"end_ms":at+400,"text":"new","speaker_id":"S00"});
            if dice.roll(2) == 0 {
                row["speaker_id"] = json!(format!("S{}", 3 + n % 3));
            }
            p["cues"].as_array_mut().unwrap().insert(i, row);
        }
        10 => p["cues"][i]["speaker_id"] = json!(format!("S0{}", n % 5)),
        11 => {
            let id = p["cues"][i]["id"].as_str().unwrap().to_owned();
            p["generation_metadata"]["translations"][&id] = json!(format!("X{n}"));
            p["generation_metadata"]["translation_records"]["records"][&id] = json!({"text":n});
        }
        12 => p["speakers"].as_array_mut().unwrap().push(json!({"id":format!("S{n}")})),
        13 => p["studio_state"]["subtitle_track_visibility"]["S01"] = json!(n % 2 == 0),
        14 => p["studio_state"]["locked_speakers"] = json!(if n % 2 == 0 { vec!["S01"] } else { vec![] }),
        15 => p["studio_state"]["speaker_roles"] = json!({"grouped":true,"manual":{"S01":"secondary"}}),
        16 => {
            let track = dice.roll(2);
            if let Some(clips) = p["video_tracks"][track]["clips"].as_array_mut()
                && !clips.is_empty()
            {
                clips.remove(dice.roll(clips.len()));
            }
        }
        17 => p["cues"][i]["end_ms"] = json!(p["cues"][i]["start_ms"].as_i64().unwrap() - 5),
        18 => p["cues"][i]["id"] = p["cues"][(i + 1) % count]["id"].clone(),
        _ => p["cues"][i]["text"] = json!(format!("t{n}")),
    }
}

/// Sets have no order: the tracks of an answer come in any.
fn settled(mut answer: (Value, Option<Value>)) -> (Value, Option<Value>) {
    if let Some(Value::Object(receipt)) = &mut answer.1
        && let Some(Value::Array(tracks)) = receipt.get_mut("tracks")
    {
        tracks.sort_by_key(ToString::to_string);
    }
    answer
}

struct Pair {
    short: (Studio, Document),
    long: (Studio, Document),
}

impl Pair {
    fn send(&mut self, q: &Value) -> Result<bool> {
        let path = Path::new("not-read");
        let short = self.short.0.apply(q, &mut self.short.1, path);
        let long = long_way(|| self.long.0.apply(q, &mut self.long.1, path));
        let result = match (short, long) {
            (Ok(a), Ok(b)) => {
                assert_eq!(settled(a), settled(b), "{q}");
                true
            }
            (Err(a), Err(b)) => {
                let (a, b) = (format!("{a:#}"), format!("{b:#}"));
                // Which of several locked clips a cut meets first is up to the table they stand in.
                assert!(a == b || q["op"] == "studio_native", "{a} / {b}: {q}");
                false
            }
            (a, b) => anyhow::bail!("{:?} / {:?}: {q}", a.err(), b.err()),
        };
        exactly(&self.short.1, &self.long.1);
        assert_eq!(self.short.1.can_translate_suffix(|_| false), self.long.1.can_translate_suffix(|_| false));
        assert_eq!(self.short.1.studio_projection()?, self.long.1.studio_projection()?);
        Ok(result)
    }
}

fn session(seed: u64, steps: usize) -> Result<[usize; 6]> {
    let mut dice = Dice(seed);
    let project = film(&mut dice);
    let raw = serde_json::to_vec(&project)?;
    let studio = || {
        let doc = model::parse(&raw)?;
        let mut studio = Studio::new("n0".into());
        studio.anchor = Some(doc.pin_studio());
        Ok::<_, anyhow::Error>((studio, doc))
    };
    let mut pair = Pair { short: studio()?, long: studio()? };
    let mut nodes = vec!["n0".to_owned()];
    // native, edited, edited after a move, undone or redone, refused, jumps
    let mut counted = [0; 6];
    for step in 0..steps {
        let head = pair.short.0.head.clone();
        let target = format!("s{step}");
        let q = match dice.roll(12) {
            0..=3 => {
                let snapshot = pair.short.1.studio_snapshot()?;
                json!({"op":"studio_native","parent":head,"target":target,"command":native(&mut dice, &snapshot)})
            }
            4..=8 => {
                let before = pair.short.1.studio_snapshot()?;
                let mut after = before.clone();
                for _ in 0..=dice.roll(3) {
                    edited(&mut dice, &mut after);
                }
                let mut records = Vec::new();
                model::differences(&before, &after, &mut Vec::new(), &mut records);
                if dice.roll(12) == 0 && !records.is_empty() {
                    let i = dice.roll(records.len());
                    records[i][1] = json!(["never was there"]);
                }
                json!({"op":"studio_edit","parent":head,"target":target,"delta":records})
            }
            9 | 10 => {
                let up = pair.short.0.edges.get(&head).map(|edge| edge.parent.clone());
                let down = pair.short.0.edges.iter().filter(|(_, e)| e.parent == head).map(|(id, _)| id.clone()).max();
                let Some(to) = (if dice.roll(3) < 2 { up.or(down) } else { down }) else {
                    continue;
                };
                json!({"op":"studio_checkout","parent":head,"target":to})
            }
            _ => json!({"op":"studio_checkout","parent":head,"target":dice.one(&nodes)}),
        };
        let moved = !pair.short.1.media_as_read();
        let done = pair.send(&q).with_context(|| format!("step {step}"))?;
        let kind = match q["op"].as_str().unwrap() {
            _ if !done => 4,
            "studio_native" => 0,
            "studio_edit" if moved => 2,
            "studio_edit" => 1,
            _ if step % 2 == 0 => 3,
            _ => 5,
        };
        counted[kind] += 1;
        if done && q["op"] != "studio_checkout" {
            nodes.push(target);
        }
    }
    Ok(counted)
}

#[test]
fn a_session_of_edits_is_the_same_both_ways() -> Result<()> {
    let seeds: u64 = std::env::var("TWOBYTE_WAYS_SEEDS").ok().and_then(|v| v.parse().ok()).unwrap_or(120);
    let mut total = [0; 6];
    let short = short_edits();
    for seed in 0..seeds {
        let counted = session(seed, 60).with_context(|| format!("seed {seed}"))?;
        total.iter_mut().zip(counted).for_each(|(a, b)| *a += b);
    }
    let short = short_edits() - short;
    eprintln!("native, edits, edits after a move, back and forth, refused, jumps: {total:?}; short {short}");
    let share = seeds as usize;
    assert!(total.iter().all(|&n| n > share) && short as usize > share * 5, "{total:?} {short}");
    Ok(())
}

/// 2,000 captions, 600 clips and as many sounds, cut near the beginning: everything behind it moved.
#[test]
fn an_edit_after_a_cut_reads_a_few_rows() -> Result<()> {
    let count = 2_000i64;
    let cues: Vec<_> = (0..count)
        .map(|i| json!({"id":format!("c{i}"),"start_ms":i*1000,"end_ms":i*1000+800,"text":"one two","speaker_id":"S00"}))
        .collect();
    let receipts: serde_json::Map<_, _> = (0..count)
        .map(|i| (format!("c{i}"), json!({"words":[{"text":"one","start_ms":i*1000,"end_ms":i*1000+300}],"word_clock_offset_ms":0})))
        .collect();
    let lane = |name: &str| -> Vec<Value> { (0..600).map(|i| clip(&format!("{name}{i}"), i * 3000, 3000, i * 3000)).collect() };
    let mut sounds = lane("a");
    for (i, row) in sounds.iter_mut().enumerate() {
        row["linked_video_clip_id"] = json!(format!("v{i}"));
    }
    let film = json!({"media":{"path":"m.mp4"},"schema_version":1,"cues":cues,"media_pool":[{"asset_id":"m","canonical_source":"m.mp4"}],
        "video_tracks":[{"id":"V1","clips":lane("v")}],"audio_tracks":[{"id":"A1","clips":sounds}],
        "studio_state":{"caption_timeline":{"version":2,"instances":receipts}}});
    let mut doc = model::parse(&serde_json::to_vec(&film)?)?;
    let mut studio = Studio::new("n0".into());
    let path = Path::new("not-read");
    let mut send = |q: Value| -> Result<usize> {
        let before = (rows_read(), receipts_written());
        studio.apply(&q, &mut doc, path)?;
        assert!(receipts_written() - before.1 <= 2, "{}", receipts_written() - before.1);
        Ok(rows_read() - before.0)
    };
    let cut = json!({"op":"ripple","start":4_100,"end":4_500});
    assert_eq!(send(json!({"op":"studio_native","parent":"n0","target":"cut","command":cut}))?, 0);
    // What the cut went through, both clips it made of one, and the caption that is trimmed.
    let trim = json!([[["cues", 900, "end_ms"], [900 * 1000 + 800 - 400], [900 * 1000 + 300]]]);
    let read = send(json!({"op":"studio_edit","parent":"cut","target":"trim","delta":trim}))?;
    assert!((1..=6).contains(&read), "{read}");
    let trim = json!([[["cues", 901, "end_ms"], [901 * 1000 + 800 - 400], [901 * 1000 + 300]]]);
    assert_eq!(send(json!({"op":"studio_edit","parent":"trim","target":"again","delta":trim}))?, 1);
    Ok(())
}

#[test]
#[ignore = "set TWOBYTE_BENCH_PROJECT to a JSON project"]
fn cost_of_a_session() -> Result<()> {
    let raw = std::fs::read(std::env::var("TWOBYTE_BENCH_PROJECT")?)?;
    let mut doc = Arc::new(model::parse(&raw)?);
    let found = serde_json::from_slice::<Value>(&raw)?["studio_state"].get("speaker_roles").cloned();
    let noted = Some(json!([{"n":1}]));
    let mut studio = Studio::new("n0".into());
    let path = Path::new("not-read");
    let mut took = HashMap::<String, Vec<u128>>::new();
    let mut head = "n0".to_owned();
    let at = doc.rows.values().filter(|r| r.kind == "cue").map(|r| r.end).min().unwrap() + 500;
    let mut send = |name: &str, q: Value, pinned: bool| -> Result<()> {
        // A save or a check holds the version before.
        let held = pinned.then(|| doc.clone());
        let clock = std::time::Instant::now();
        studio.apply(&q, Arc::make_mut(&mut doc), path)?;
        took.entry(name.to_owned()).or_default().push(clock.elapsed().as_micros());
        drop(held);
        Ok(())
    };
    for i in 0..12i64 {
        for (name, pinned) in [("", false), (" while saved", true)] {
            let node = format!("{i}{pinned}");
            let project = json!({"op":"ripple","start":at,"end":at + 40});
            let mut step = |label: &str, id: String, q: Value| -> Result<()> {
                let mut q = q;
                q["parent"] = json!(head);
                q["target"] = json!(id);
                send(&format!("{label}{name}"), q, pinned)?;
                head = id;
                Ok(())
            };
            step("ripple", format!("r{node}"), json!({"op":"studio_native","command":project}))?;
            step("undo ripple", if i == 0 && !pinned { "n0".into() } else { format!("e{}", last(i, pinned)) }, json!({"op":"studio_checkout"}))?;
            step("redo ripple", format!("r{node}"), json!({"op":"studio_checkout"}))?;
            let roles = |from: &Option<Value>, to: &Option<Value>| {
                json!({"op":"studio_edit","delta":[[["studio_state","speaker_roles"], from.iter().collect::<Vec<_>>(), to.iter().collect::<Vec<_>>()]]})
            };
            step("edit after it", format!("a{node}"), roles(&found, &noted))?;
            step("edit", format!("e{node}"), roles(&noted, &found))?;
        }
    }
    let mut names: Vec<_> = took.into_iter().collect();
    names.sort();
    for (name, mut list) in names {
        list.sort_unstable();
        eprintln!("COST {name:28} P50 {:7} us, least {:7} us", list[list.len() / 2], list[0]);
    }
    Ok(())
}

fn last(i: i64, pinned: bool) -> String {
    if pinned { format!("{i}false") } else { format!("{}true", i - 1) }
}
