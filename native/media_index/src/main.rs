use serde_json::{Value, json};
use std::io::{self, BufRead, Read, Write};
use tubai_media::Index;
fn main() -> anyhow::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let root = args.next().expect("cache directory");
    let mut db = Index::open(
        root.as_ref(),
        args.next()
            .map_or(Ok(4096), |n| n.to_string_lossy().parse())?,
    )?;
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    loop {
        let mut line = String::new();
        if input.by_ref().take(16385).read_line(&mut line)? == 0 {
            break;
        }
        anyhow::ensure!(line.len() <= 16384);
        let q: Value = serde_json::from_str(&line)?;
        let n = q["size"].as_u64().unwrap_or(0);
        anyhow::ensure!(n <= 16 * 1024 * 1024);
        let mut data = vec![0; n as usize];
        input.read_exact(&mut data)?;
        let reply = match db.run(&q, &data) {
            Ok(v) => json!({"ok":v}),
            Err(e) => json!({"error":format!("{e:#}")}),
        };
        writeln!(output, "{reply}")?;
        output.flush()?;
    }
    Ok(())
}
