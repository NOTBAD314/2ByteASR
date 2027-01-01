use super::*;

// Times on the wire are source-relative milliseconds. PTS remains in stream ticks.
pub(super) fn index(db: &mut Connection, id: &str, q: &Value, bytes: &[u8]) -> Result<Value> {
    let stream = number(q, "stream", 65535)?;
    let page = number(q, "pos", MAX_MS)?;
    ensure!(bytes.len() <= 4 * 1024 * 1024);
    let frames: Vec<(i64, i64, bool)> = serde_json::from_slice(bytes)?;
    ensure!(frames.len() <= 16384);
    let mut times: Vec<i64> = frames
        .iter()
        .filter(|f| f.1 >= (page * 1000) as i64)
        .map(|f| f.0)
        .collect();
    times.sort_unstable();
    times.dedup();
    let mut delta = times.windows(2).map(|p| p[1] as i128 - p[0] as i128);
    let vfr = delta.next().and_then(|first| {
        let mut lo = first;
        let mut hi = first;
        if times.len() < 3 {
            return None;
        }
        for d in delta {
            lo = lo.min(d);
            hi = hi.max(d)
        }
        Some(hi - lo > 1)
    });
    let tx = db.transaction()?;
    for &(pts, us, key) in &frames {
        if key && us >= 0 {
            put(
                &tx,
                id,
                &format!("gop/{stream}"),
                us as usize,
                &pts.to_le_bytes(),
            )?;
        }
    }
    let info = json!({"variable_ticks":vfr,"packets":frames});
    put(
        &tx,
        id,
        &format!("pts/{stream}"),
        page,
        &serde_json::to_vec(&info)?,
    )?;
    tx.commit()?;
    Ok(json!({"count":frames.len(),"variable_ticks":vfr}))
}

pub(super) fn plan(q: &Value) -> Result<Value> {
    let start = number(q, "start", MAX_MS)?;
    let end = number(q, "end", MAX_MS)?;
    let duration = number(q, "duration", MAX_MS)?;
    let slots = number(q, "slots", 64)?;
    ensure!(slots > 0 && start < end && end <= duration);
    let stride = ((end - start) / slots).max(1);
    let step = 1usize << stride.ilog2();
    let first = start / step * step;
    let visible: Vec<_> = (first..end).step_by(step).collect();
    let ahead: Vec<_> = if q["backward"] == true {
        (1..=2)
            .filter_map(|i| first.checked_sub(i * step))
            .collect()
    } else {
        (1..=2)
            .map(|i| visible.last().unwrap() + i * step)
            .filter(|&v| v < duration)
            .collect()
    };
    Ok(json!({"visible":visible,"prefetch":ahead,"step":step}))
}
