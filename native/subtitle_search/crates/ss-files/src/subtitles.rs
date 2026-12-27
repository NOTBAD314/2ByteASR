use ss_core::Row;
use std::fmt::Write as _;
use std::fs::OpenOptions;
use std::io::Write as _;
use std::path::Path;

/// `01:02:03,456`, `02:03.456` and ASS's `1:02:03.45`.
fn time(text: &str) -> Option<i64> {
    let (whole, part) = text.trim().split_once([',', '.'])?;
    let seconds = whole.split(':').try_fold(0i64, |t, p| Some(t * 60 + p.trim().parse::<i64>().ok()?))?;
    let digits: String = part.chars().take_while(char::is_ascii_digit).take(3).collect();
    Some(seconds * 1000 + format!("{digits:0<3}").parse::<i64>().ok()?)
}

/// SRT and WebVTT. Cues keep their number as ID when the numbers are unique; otherwise they are counted.
pub fn read_srt(text: &str) -> Result<Vec<Row>, String> {
    let text = text.replace("\r\n", "\n").replace('\r', "\n");
    let mut rows: Vec<Row> = Vec::new();
    let lines: Vec<&str> = text.lines().collect();
    let mut i = 0;
    while i < lines.len() {
        let Some((a, b)) = lines[i].split_once("-->") else {
            i += 1;
            continue;
        };
        let fault = || format!("line {}: bad time {}", i + 1, lines[i]);
        let start = time(a).ok_or_else(fault)?;
        let end = time(b.split_whitespace().next().unwrap_or("")).ok_or_else(fault)?;
        let id = i.checked_sub(1).map(|k| lines[k].trim()).filter(|l| !l.is_empty()).unwrap_or("").to_string();
        i += 1;
        let mut body: Vec<&str> = Vec::new();
        // Some files put blank lines inside a cue: it ends where the next number and time begin.
        while i < lines.len() && !lines[i].contains("-->") && !(lines[i].trim().is_empty()) {
            body.push(lines[i]);
            i += 1;
        }
        if start > end {
            return Err(format!("line {}: ends before it starts", i));
        }
        rows.push(Row { cue_id: id, text: body.join("\n"), start_ms: start, end_ms: end, ..Default::default() });
    }
    let mut seen = std::collections::HashSet::new();
    if rows.iter().any(|r| r.cue_id.is_empty() || !seen.insert(r.cue_id.clone())) {
        rows.iter_mut().enumerate().for_each(|(i, r)| r.cue_id = (i + 1).to_string());
    }
    Ok(rows)
}

/// Dialogue lines; the actor (or else the style) is the speaker. Override tags stay in the text and are never replaced.
pub fn read_ass(text: &str) -> Result<Vec<Row>, String> {
    let mut fields: Vec<String> = Vec::new();
    let mut rows = Vec::new();
    let mut events = false;
    for line in text.lines() {
        let line = line.trim_end();
        if line.starts_with('[') {
            events = line.eq_ignore_ascii_case("[Events]");
        } else if let Some(list) = line.strip_prefix("Format:").filter(|_| events) {
            fields = list.split(',').map(|f| f.trim().to_ascii_lowercase()).collect();
        } else if let Some(values) = line.strip_prefix("Dialogue:").filter(|_| events && !fields.is_empty()) {
            let values: Vec<&str> = values.trim_start().splitn(fields.len(), ',').collect();
            let get = |name: &str| fields.iter().position(|f| f == name).and_then(|i| values.get(i)).copied().unwrap_or("");
            let fault = || format!("bad time in: {line}");
            let speaker = if get("name").trim().is_empty() { get("style") } else { get("name") };
            rows.push(Row {
                cue_id: format!("ass-{}", rows.len() + 1), text: get("text").into(), start_ms: time(get("start")).ok_or_else(fault)?,
                end_ms: time(get("end")).ok_or_else(fault)?, speaker_id: speaker.trim().into(), ..Default::default()
            });
        }
    }
    Ok(rows)
}

/// One JSON object per line, as in [`Row`].
pub fn read_rows(text: &str) -> Result<Vec<Row>, String> {
    text.lines().enumerate().filter(|(_, l)| !l.trim().is_empty())
        .map(|(i, l)| serde_json::from_str(l).map_err(|e| format!("line {}: {e}", i + 1))).collect()
}

fn create(path: &Path, content: &str) -> Result<(), String> {
    // A new file only. This program never writes over somebody's subtitles.
    let mut file = OpenOptions::new().write(true).create_new(true).open(path).map_err(|e| format!("{}: {e}", path.display()))?;
    file.write_all(content.as_bytes()).map_err(|e| format!("{}: {e}", path.display()))
}

pub fn write_srt(path: &Path, rows: &[Row]) -> Result<(), String> {
    let stamp = |ms: i64| format!("{:02}:{:02}:{:02},{:03}", ms / 3_600_000, ms / 60_000 % 60, ms / 1000 % 60, ms % 1000);
    let mut out = String::new();
    for r in rows {
        writeln!(out, "{}\n{} --> {}\n{}\n", r.cue_id, stamp(r.start_ms), stamp(r.end_ms), r.text).unwrap();
    }
    create(path, &out)
}

pub fn write_rows(path: &Path, rows: &[Row]) -> Result<(), String> {
    create(path, &rows.iter().map(|r| serde_json::to_string(r).unwrap() + "\n").collect::<String>())
}
