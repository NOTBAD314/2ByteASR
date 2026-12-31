use serde::{
    Deserializer,
    de::{MapAccess, Visitor},
};
use serde_json::value::RawValue;
use std::{
    collections::BTreeMap,
    ffi::OsString,
    fmt, fs,
    io::{self, Write},
};
type Fields<'a> = BTreeMap<String, &'a RawValue>;

// Read the state map directly from the outer parser. Scanning a 380 MB borrowed
// state a second time would double the cost even if deltas were never decoded.
struct Project<'a> {
    root: Fields<'a>,
    state: Option<Fields<'a>>,
}
struct Reader;
impl<'a> Visitor<'a> for Reader {
    type Value = Project<'a>;
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a Studio project object")
    }
    fn visit_map<M: MapAccess<'a>>(self, mut map: M) -> Result<Project<'a>, M::Error> {
        let mut root = Fields::new();
        let mut state = None;
        while let Some(k) = map.next_key::<String>()? {
            if k == "studio_state" {
                if state.is_some() {
                    return Err(serde::de::Error::duplicate_field("studio_state"));
                }
                state = Some(map.next_value::<Fields>()?);
            } else {
                let val = map.next_value::<&RawValue>()?;
                if !matches!(
                    k.as_str(),
                    "edit_history" | "asr_evidence" | "recognition_evidence_files"
                ) && root.insert(k, val).is_some()
                {
                    return Err(serde::de::Error::custom("duplicate project field"));
                }
            }
        }
        Ok(Project { root, state })
    }
}
pub fn strip(path: OsString) -> anyhow::Result<()> {
    let data = fs::read(path)?;
    let mut parser = serde_json::Deserializer::from_slice(&data);
    let Project { mut root, state } = parser.deserialize_map(Reader)?;
    parser.end()?;
    let edit;
    if let Some(e) = root.remove("edit_sequence") {
        let mut f: Fields = serde_json::from_str(e.get())?;
        f.remove("segment_lineage");
        edit = serde_json::value::to_raw_value(&f)?;
        root.insert("edit_sequence".into(), &edit);
    }
    let reduced;
    if let Some(mut f) = state {
        f.remove("editor_branch_journal_v1");
        f.remove("segmentation_review_records");
        let timeline;
        if let Some(t) = f.remove("caption_timeline") {
            let mut body: Fields = serde_json::from_str(t.get())?;
            body.remove("source_archive");
            timeline = serde_json::value::to_raw_value(&body)?;
            f.insert("caption_timeline".into(), &timeline);
        }
        reduced = serde_json::value::to_raw_value(&f)?;
        root.insert("studio_state".into(), &reduced);
    }
    let mut output = io::BufWriter::new(io::stdout().lock());
    serde_json::to_writer(&mut output, &root)?;
    output.flush()?;
    Ok(())
}
