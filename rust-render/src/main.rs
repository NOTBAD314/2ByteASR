mod media;
mod model;
mod process;
mod render;
mod staging;
mod strip;
use anyhow::{Context, Result, ensure};
use model::{Audio, Job, Video};
use serde_json::json;
use std::{env, fs, path::PathBuf, time::Instant};

fn execute() -> Result<()> {
    let mut args = env::args_os().skip(1);
    let input = args
        .next()
        .context("usage: twobyte-render-worker SNAPSHOT.json NEW.mp4 | strip PROJECT")?;
    if input == "--studio-build-info" {
        println!(
            "{}",
            json!({
                "role": "render",
                "studio_fonts": true,
                "version": env!("CARGO_PKG_VERSION"),
                "commit": option_env!("TWOBYTE_BUILD_COMMIT"),
                "tree": option_env!("TWOBYTE_BUILD_TREE"),
            })
        );
        return Ok(());
    }
    let out = args.next().context("missing path")?;
    ensure!(args.next().is_none(), "unexpected argument");
    if input == "strip" {
        return strip::strip(out);
    }
    if input == "--check-snapshot" {
        let job: Job = serde_json::from_slice(&fs::read(out)?)?;
        job.validate()?;
        for asset in &job.assets {
            asset.check()?;
        }
        println!("{}", json!({"event":"valid","version":job.version}));
        return Ok(());
    }
    let output = std::path::absolute(PathBuf::from(out))?;
    ensure!(
        output
            .extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("mp4"))
            && !output.try_exists()?,
        "expected unused MP4 path"
    );
    let clock = Instant::now();
    let j: Job = serde_json::from_slice(&fs::read(input)?)?;
    j.validate()?;
    process::init((j.duration_ms * j.fps).div_ceil(1000))?;
    let (dir, _owner) = staging::create(output.parent().context("output directory")?)?;
    fs::write(dir.path().join("movie.ass"), &j.ass)?;
    let _guards = media::preflight(&j)?;
    println!(
        "{}",
        json!({"event":"ready","elapsed_ms":clock.elapsed().as_millis()})
    );
    render::render(&j, dir.path())?;
    let movie = dir.path().join("movie.mp4");
    media::verify(&j, &movie)?;
    for a in &j.assets {
        a.check()?;
    }
    let mut bytes = 0;
    for f in fs::read_dir(dir.path())? {
        bytes += f?.metadata()?.len();
    }
    process::check()?;
    // Same-volume, atomic no-clobber publication. Only the private name is removed.
    tempfile::TempPath::try_from_path(movie)?
        .persist_noclobber(&output)
        .context("cannot publish (output already exists or inaccessible)")?;
    println!(
        "{}",
        json!({"event":"done","elapsed_ms":clock.elapsed().as_millis(),"staging_bytes":bytes,"output":output})
    );
    Ok(())
}
fn main() {
    if let Err(e) = execute() {
        eprintln!("{}", json!({"event":"error","message":format!("{e:#}")}));
        std::process::exit(1);
    }
}
