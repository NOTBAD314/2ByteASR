//! Source-time decisions -> actual cut-plan holes -> Studio timeline-time edits.
use crate::audit::{clips, id, ms};
use anyhow::{Result, ensure};
use serde_json::{Value, json};
use twobyte_cut_plan as cut;

pub struct Highlight {
    pub holes: Vec<(i64, i64)>,
    pub result: Vec<cut::Clip>,
}

pub fn plan(root: &Value, bits: u64) -> Result<Highlight> {
    let locked = root["video_tracks"][0]["locked"] == true;
    let lane = clips(root, "video_tracks", 0)
        .iter()
        .map(|c| {
            cut::Clip::try_from(
                json!({"id":id(c),"source_id":"m","source_in_ms":ms(c,"source_in_ms"),
            "source_out_ms":ms(c,"source_out_ms"),"timeline_in_ms":ms(c,"timeline_in_ms"),
            "timeline_out_ms":ms(c,"timeline_out_ms"),"locked":locked,"note":{"id":id(c)}}),
            )
        })
        .collect::<cut::Result<Vec<_>>>()?;
    let a = (bits % 10_500) as i64;
    let b = a + 1 + ((bits >> 21) % 1500) as i64;
    let parts: Vec<_> = [(0, a, "keep"), (a, b, "remove"), (b, 12_000, "keep")]
        .into_iter()
        .filter(|(x, y, _)| x < y)
        .map(|(x, y, action)| {
            json!({
                "id":cut::segment_id("m",x,y),"start_ms":x,"end_ms":y,"score":0.9,"reason":"edit",
                "action":action,"confidence":1.0,"doubts":[],"lines_hash":"unchanged",
                "slack":{"start":[x,x],"end":[y,y]},"evidence":[{"source":"text"}]
            })
        })
        .collect();
    let mut data = json!({"schema":cut::SCHEMA,"version":cut::VERSION,
        "source":{"source_id":"m","duration_ms":12000},"basis":{},"segments":parts});
    data["plan_id"] = json!(cut::plan_id(&data)?);
    let plan = cut::Plan::try_from(data)?;
    let spans = cut::cuts(&plan, None, cut::Take::All)?;
    let done = cut::apply(&plan, &spans, &lane, cut::Options::default())?;
    ensure!(!locked || done.clips == lane, "I11 cut through lock");
    ensure!(
        done.holes.iter().all(|(a, b)| a < b)
            && done.holes.windows(2).all(|p| p[0].1 <= p[1].0)
            && done.holes.iter().map(|(a, b)| b - a).sum::<i64>() == done.cut_ms,
        "I11 holes do not account for removed time"
    );
    ensure!(
        cut::undo(&done.clips, &done.undo)? == lane,
        "I11 incomplete cut undo"
    );
    if !done.clips.is_empty() {
        let mut changed = done.clips.clone();
        changed[0].extra.insert("manual".to_owned(), json!(true));
        ensure!(
            cut::undo(&changed, &done.undo).is_err(),
            "I11 stale receipt accepted"
        );
    }
    Ok(Highlight {
        holes: done.holes,
        result: done.clips,
    })
}

impl Highlight {
    pub fn verify(&self, root: &Value) -> Result<()> {
        let video = clips(root, "video_tracks", 0);
        ensure!(
            self.result.len() == video.len()
                && self.result.iter().zip(video).all(|(a, b)| (
                    a.source_in_ms,
                    a.source_out_ms,
                    a.timeline_in_ms,
                    a.timeline_out_ms
                ) == (
                    ms(b, "source_in_ms"),
                    ms(b, "source_out_ms"),
                    ms(b, "timeline_in_ms"),
                    ms(b, "timeline_out_ms")
                )),
            "I11 cut plan disagrees with Studio: {:?} {video:?}",
            self.result
        );
        Ok(())
    }
}
