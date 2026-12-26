//! The program as a person or a script starts it.

use serde_json::{Value, json};
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

fn stream() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../scenarios/stream.2byteproj")
}

fn run(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_subsearch")).args(args).output().unwrap()
}

fn folder(name: &str) -> PathBuf {
    let folder = std::env::temp_dir().join(format!("subsearch-{name}-{}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    folder
}

fn good(out: Output) -> String {
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    String::from_utf8(out.stdout).unwrap()
}

#[test]
fn every_command_explains_itself() {
    let list = good(run(&["--help"]));
    for command in ["index", "search", "ask", "query", "replace", "serve", "rows", "stats", "check"] {
        assert!(list.contains(command));
        good(run(&[command, "--help"]));
    }
}

#[test]
fn a_json_query_gives_a_json_answer() {
    let folder = folder("query");
    let file = folder.join("query.json");
    std::fs::write(&file, json!({"find": {"kind": "text", "text": "迪莫", "match": "exact"}, "limit": 2}).to_string()).unwrap();
    let source = stream();
    let answer: Value = serde_json::from_str(&good(run(&["query", file.to_str().unwrap(), source.to_str().unwrap(), "--json"]))).unwrap();
    assert_eq!((answer["status"].as_str(), answer["results"].as_array().unwrap().len()), (Some("ok"), 2));
    assert_eq!(answer["results"][0]["captions"][0]["key"], "dimo1");
    std::fs::remove_dir_all(folder).unwrap();
}

#[test]
fn a_replacement_writes_only_a_new_file_and_only_confirmed_words() {
    let folder = folder("replace");
    let (old, new) = (folder.join("a.srt"), folder.join("b.srt"));
    let text = "1\n00:00:01,000 --> 00:00:02,000\n迪莫来了\n\n2\n00:00:03,000 --> 00:00:04,000\n低模来了\n";
    std::fs::write(&old, text).unwrap();
    let (from, to) = (old.to_str().unwrap(), new.to_str().unwrap());
    let shown = good(run(&["replace", "迪莫", "迪摩", from]));
    assert!(shown.contains("「迪莫」→「迪摩」"));
    assert!(!new.exists());
    good(run(&["replace", "迪莫", "迪摩", from, "--confirm", "迪莫", "--out", to]));
    assert_eq!(std::fs::read_to_string(&old).unwrap(), text);
    let written = std::fs::read_to_string(&new).unwrap();
    assert!(written.contains("迪摩来了") && written.contains("低模来了"), "{written}");
    // Never over the file it was read from.
    assert!(!run(&["replace", "迪莫", "迪摩", from, "--confirm", "迪莫", "--out", from]).status.success());
    assert_eq!(std::fs::read_to_string(&old).unwrap(), text);
    // A number is a new text, not the end of the time range.
    let third = folder.join("c.srt");
    good(run(&["replace", "低模", "2", from, "--confirm", "低模", "--out", third.to_str().unwrap()]));
    assert!(std::fs::read_to_string(&third).unwrap().contains("\n2来了\n"));
    // Nor over any file that is there.
    assert!(!run(&["replace", "低模", "3", from, "--confirm", "低模", "--out", to]).status.success());
    assert_eq!(std::fs::read_to_string(&new).unwrap(), written);
    std::fs::remove_dir_all(folder).unwrap();
}

#[test]
fn a_mistake_ends_with_an_error() {
    let source = stream();
    let source = source.to_str().unwrap();
    for args in [vec!["search", "迪莫", "no-such-file.srt"], vec!["search", "迪莫"], vec!["search", "(", source, "-m", "regex"], vec!["query", "no-such-query.json", source]] {
        let out = run(&args);
        assert!(!out.status.success(), "{args:?}: {}", String::from_utf8_lossy(&out.stdout));
        assert!(!out.stderr.is_empty(), "{args:?}");
    }
}
