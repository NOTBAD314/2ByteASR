"""Create an instrumented sibling of a frozen checkout. Never edit a product tree.

The counters are logical visits on the worker thread. Do not compare these
binaries for timing. A visit to a row can occur in multiple phases.
"""
from pathlib import Path
import argparse
import hashlib
import json
import shutil

def make(tree, output):
    tree, output = tree.resolve(), output.resolve()
    if output == tree or tree in output.parents:
        raise ValueError("choose an unused sibling directory for the probe")
    output.mkdir(parents=True)
    for folder in ('rust-document','rust-subtitles'):
        for part in ('Cargo.toml','Cargo.lock','src'):
            src=tree/folder/part
            dest=output/folder/part
            dest.parent.mkdir(exist_ok=True)
            if src.is_dir():
                shutil.copytree(src,dest)
            else:
                shutil.copyfile(src,dest)
    schema=Path('twobyteasr/projects/project_fields.json')
    (output/schema.parent).mkdir(parents=True)
    shutil.copyfile(tree/schema,output/schema)
    folder=output/'rust-document/src'
    def patch(file, old, new, count=1):
        p=folder/(file+'.rs')
        src=p.read_text(encoding='utf8')
        if src.count(old)!=count:
            raise ValueError((p,old,src.count(old)))
        p.write_bytes(src.replace(old,new).encode())
    counts=['iterate','iterate_mut','row_get','window_patch','window_build','slot_changes',
            'manual_container','has_words','order_sort','table_rank','payload_clones','suffix_checks',
            'display_checked','row_output','window_prefix','manual_any','index_built','population','projection_rank_check']
    n=len(counts)
    head=f"""
thread_local! {{
    static VISITS: std::cell::Cell<[usize; {n}]> = const {{ std::cell::Cell::new([0; {n}]) }};
}}
fn mark(i: usize, n:usize) {{
    VISITS.with(|c|{{let mut v=c.get();v[i]+=n;c.set(v)}});
}}
fn take_counts()->Value {{
    let names = {json.dumps(counts)};
    let counts = VISITS.with(|c|c.replace([0; {n}]));
    Value::Object(names.into_iter().zip(counts).map(|(k,n)|(k.into(),json!(n))).collect())
}}
"""
    patch("main","fn serve() -> Result<()> {",head+"fn serve() -> Result<()> {")
    patch("main","let reply = match result {","let mut reply = match result {")
    patch("main","serde_json::to_writer(&mut out, &reply)?;",
          'reply["counts"]=take_counts();serde_json::to_writer(&mut out, &reply)?;')
    patch("shelves","self.tables.iter().flat_map(|table| table.iter())",
          "self.tables.iter().flat_map(|table| table.iter()).inspect(|_|crate::mark(0,1))")
    patch("shelves","self.tables.iter_mut().flat_map(|table| Arc::make_mut(table).iter_mut())",
          "self.tables.iter_mut().flat_map(|table| Arc::make_mut(table).iter_mut()).inspect(|_|crate::mark(1,1))")
    patch("shelves","pub fn get(&self, key: &str) -> Option<&V> {",
          "pub fn get(&self, key: &str) -> Option<&V> {crate::mark(2,1);")
    patch("session","self.entries.retain_mut(|x| {","self.entries.retain_mut(|x| {crate::mark(3,1);")
    patch("session","entries.sort_unstable();","crate::mark(4,entries.len());entries.sort_unstable();")
    patch("shelves","let old = was.get(key);","crate::mark(5,1);let old = was.get(key);")
    patch("model","pub(crate) fn manual_container(&self, key: &str, endpoint: &Row) -> bool {",
          "pub(crate) fn manual_container(&self, key: &str, endpoint: &Row) -> bool {crate::mark(6,1);")
    if 'fn population(' not in (folder/'model.rs').read_text():
        patch("model",".any(|r| r.caption_words.as_ref().is_some_and(|own| own.has_receipt()))",
              ".inspect(|_|crate::mark(7,1)).any(|r| r.caption_words.as_ref().is_some_and(|own| own.has_receipt()))")
    patch("model","pub(crate) fn stored_order(&self, list: &mut [(&str, &Row)]) {",
          "pub(crate) fn stored_order(&self, list: &mut [(&str, &Row)]) {crate::mark(8,list.len());")
    if "fn order_after(" in (folder/'studio_fields.rs').read_text():
        patch("studio_fields","let moved = changes.iter()", "crate::mark(18,changes.len());let moved = changes.iter()")
        patch("studio_fields","cues.sort_by(", "crate::mark(9,cues.len());cues.sort_by(")
    else:
        patch("studio_fields","self.cue_keys.get_or_init(|| {","self.cue_keys.get_or_init(|| {crate::mark(9,self.cue_order.len());")
    patch("history","let row = Arc::make_mut(row);",
          "if Arc::strong_count(row)>1 {crate::mark(10,1);}let row = Arc::make_mut(row);")
    patch("edit","doc.check_suffix_clock(key, r, by)?;","crate::mark(11,1);doc.check_suffix_clock(key, r, by)?;")
    if 'let r = &doc.rows[&w.entries[i].2];' in (folder/'list_query.rs').read_text():
        patch("list_query","let r = &doc.rows[&w.entries[i].2];","crate::mark(12,1);let r = &doc.rows[&w.entries[i].2];")
    else:
        patch("list_query","let (hit, verify) = self.evaluate","crate::mark(12,1);let (hit, verify) = self.evaluate")
    patch("session","fn row(r: &Row) -> Value {","fn row(r: &Row) -> Value {crate::mark(13,1);")
    patch("session","self.max_ends.truncate(first);","crate::mark(14,self.entries.len()-first);self.max_ends.truncate(first);")
    if 'fn population(' not in (folder/'model.rs').read_text():
        patch("model",".any(|(id, row)| **id != *key", ".inspect(|_|crate::mark(15,1)).any(|(id, row)| **id != *key")
    else:
        patch("model","let mut counts = CaptionCounts::default();",
              "let mut counts = CaptionCounts::default();crate::mark(17,self.rows.len());")
    patch("subtitle_lookup","self.builds += 1;", "crate::mark(16,doc.rows.len());self.builds += 1;")
    with (output/'files.json').open('x') as f:
        json.dump({str(p.relative_to(output)):hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in output.rglob('*.rs')},f,indent=2)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument("tree",type=Path)
    ap.add_argument("output",type=Path)
    a=ap.parse_args()
    make(a.tree,a.output)
