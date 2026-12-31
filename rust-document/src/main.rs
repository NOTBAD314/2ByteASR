mod rescue;
mod allocation;
mod ancestry;
mod beside;
use crate::model::{Document, Row, Track};
use serde::{Deserialize, Serialize};
use std::sync::Arc;
mod edit;
mod fields;
mod history;
mod listen;
mod model;
mod playback;
mod store;
mod studio;
mod words;
mod studio_ticket;
type RowEdit = (String, Option<Arc<Row>>, Option<Arc<Row>>);
#[derive(Default, Debug, Serialize, Deserialize)]
pub struct Delta {
    pub suffix: Option<(i64, i64)>,
    pub rows: Vec<RowEdit>,
    pub tracks: Vec<(String, Arc<Track>, Arc<Track>)>,
}
mod session;
use anyhow::{Context, Result};
use serde_json::{Value, json};
use std::{
    io::{self, BufRead, Write},
    path::Path,
};

fn serve() -> Result<()> {
    let mut args = std::env::args_os().skip(1);
    let path = args
        .next()
        .context("usage: twobyte-document PROJECT | recover BROKEN NEW")?;
    if path == "--studio-build-info" {
        println!("{}", json!({
            "role": "document",
            "version": env!("CARGO_PKG_VERSION"),
            "commit": option_env!("TWOBYTE_BUILD_COMMIT"),
            "tree": option_env!("TWOBYTE_BUILD_TREE"),
        }));
        return Ok(());
    }
    if path == "rescue" { return rescue::serve(); }
    if path == "recover" {
        let src = args.next().context("missing source")?;
        let dst = args.next().context("missing output")?;
        let records = store::recover(Path::new(&src), Path::new(&dst))?;
        println!("{}", json!({"ok":true,"records":records}));
        return Ok(());
    }
    let mut session = session::Session::open(Path::new(&path))?;
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let line = line?;
        let request = serde_json::from_str::<Value>(&line);
        if matches!(&request,Ok(q) if q["op"]=="close") {
            break;
        }
        // The answer says which question it belongs to: the order alone would shift every later answer by one.
        let ask = request.as_ref().map_or(Value::Null, |q| q["ask"].clone());
        let result = request
            .map_err(anyhow::Error::from)
            .and_then(|q| session.run(&q));
        let reply = match result {
            Ok(v) => json!({"ok":true,"ask":ask,"revision":session.revision(),"result":v}),
            Err(e) => json!({"ok":false,"ask":ask,"revision":session.revision(),"error":format!("{e:#}")}),
        };
        serde_json::to_writer(&mut out, &reply)?;
        writeln!(out)?;
        out.flush()?;
    }
    Ok(())
}
fn main() {
    if let Err(e) = serve() {
        eprintln!("{e:#}");
        std::process::exit(1)
    }
}
