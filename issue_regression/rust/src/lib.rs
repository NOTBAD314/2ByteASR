//! The issue cases for Rust code.
//!
//! The subtitle rules live in Python today, so the only subject here is [`PythonWorker`], which
//! asks the application through `worker.py`. When a rule is ported to Rust, implement [`Subject`]
//! for the port and run the same case files against it: both sides then answer to one list.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::{Mutex, OnceLock};

#[derive(Debug, Clone, PartialEq)]
pub struct Case {
    pub id: String,
    pub check: String,
    pub input: Value,
    pub expect: Value,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Answer {
    Value(Value),
    /// The subject has no such feature; neither right nor wrong.
    NotAvailable(String),
    Error(String),
}

/// Something that can answer a case: the Python application, or a Rust port of one rule.
pub trait Subject {
    fn ask(&mut self, check: &str, input: &Value) -> Answer;
}

/// Every part named in `expect` has to be present and equal.
pub fn compare(case: &Case, answer: &Answer) -> Result<(), String> {
    let value = match answer {
        Answer::Value(value) => value,
        Answer::NotAvailable(why) => return Err(format!("not available: {why}")),
        Answer::Error(why) => return Err(format!("error: {why}")),
    };
    let expect = case.expect.as_object().ok_or("the case has no expected answer")?;
    let wrong: Vec<String> = expect
        .iter()
        .filter(|(key, wanted)| value.get(key.as_str()) != Some(*wanted))
        .map(|(key, wanted)| format!("{key}: expected {wanted}, got {}", value.get(key.as_str()).unwrap_or(&Value::Null)))
        .collect();
    if wrong.is_empty() { Ok(()) } else { Err(wrong.join("; ")) }
}

pub fn case_from(row: &Value) -> Case {
    let text = |key: &str| row[key].as_str().unwrap_or_else(|| panic!("a case needs {key}: {row}")).to_owned();
    Case { id: text("id"), check: text("check"), input: row["input"].clone(), expect: row["expect"].clone() }
}

/// The `issue_regression/` folder. Cargo names the crate's folder again when it runs a test, which
/// stays right after the checkout was moved or a build folder is shared.
pub fn home() -> PathBuf {
    let crate_folder = std::env::var("CARGO_MANIFEST_DIR").unwrap_or_else(|_| env!("CARGO_MANIFEST_DIR").into());
    PathBuf::from(crate_folder).parent().expect("issue_regression/").to_path_buf()
}

fn read(path: PathBuf) -> Value {
    let text = std::fs::read_to_string(&path).unwrap_or_else(|error| panic!("{}: {error}", path.display()));
    serde_json::from_str(&text).unwrap_or_else(|error| panic!("{}: {error}", path.display()))
}

/// All finished data cases, in file order. Window tests are Python tests and are left out.
pub fn load_cases() -> Vec<Case> {
    let mut files: Vec<PathBuf> = std::fs::read_dir(home().join("cases"))
        .expect("cases/")
        .map(|entry| entry.expect("cases/").path())
        .filter(|path| path.extension().is_some_and(|extension| extension == "json"))
        .collect();
    files.sort();
    files
        .into_iter()
        .flat_map(|path| read(path)["cases"].as_array().expect("cases").clone())
        .filter(|row| row["check"] != "pytest" && !row["expect"].is_null())
        .map(|row| case_from(&row))
        .collect()
}

/// Cases listed in `open_defects.json`: known to fail until the product is fixed.
pub fn open_ids() -> Vec<String> {
    read(home().join("open_defects.json"))["defects"]
        .as_array()
        .expect("defects")
        .iter()
        .flat_map(|group| group["cases"].as_array().expect("cases").clone())
        .map(|id| id.as_str().expect("case id").to_owned())
        .collect()
}

/// The application itself, one long-lived `worker.py` process.
///
/// `ISSUE_REGRESSION_PYTHON` names the interpreter with the app's packages (default `python`);
/// `ISSUE_REGRESSION_TREE` names another source tree to ask (default: this checkout).
pub struct PythonWorker {
    child: Child,
    requests: Option<ChildStdin>,
    answers: BufReader<ChildStdout>,
}

impl PythonWorker {
    pub fn from_env() -> Self {
        let python = std::env::var("ISSUE_REGRESSION_PYTHON").unwrap_or_else(|_| "python".into());
        let tree = std::env::var("ISSUE_REGRESSION_TREE").map(PathBuf::from).unwrap_or_else(|_| home().parent().expect("repository").to_path_buf());
        let mut child = Command::new(&python)
            .arg(home().join("worker.py"))
            .arg(tree)
            .env("PYTHONUTF8", "1")
            .env("PYTHONDONTWRITEBYTECODE", "1")
            .env("QT_QPA_PLATFORM", "offscreen")
            .env_remove("TWOBYTEASR_TEST_ROOT")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .unwrap_or_else(|error| panic!("could not start {python}: {error}; set ISSUE_REGRESSION_PYTHON"));
        let requests = child.stdin.take();
        let answers = BufReader::new(child.stdout.take().expect("stdout"));
        Self { child, requests, answers }
    }
}

impl Subject for PythonWorker {
    fn ask(&mut self, check: &str, input: &Value) -> Answer {
        let request = json!({"id": "x", "check": check, "input": input});
        let mut line = String::new();
        let sent = self.requests.as_mut().map(|pipe| writeln!(pipe, "{request}").and_then(|()| pipe.flush()));
        if !matches!(sent, Some(Ok(()))) || self.answers.read_line(&mut line).unwrap_or(0) == 0 {
            return Answer::Error("the Python worker stopped; run the case with python -m issue_regression run to see why".into());
        }
        let answer: Value = match serde_json::from_str(&line) {
            Ok(answer) => answer,
            Err(error) => return Answer::Error(error.to_string()),
        };
        let detail = answer["detail"].as_str().unwrap_or_default().to_owned();
        match answer["status"].as_str() {
            Some("ok") => Answer::Value(answer["value"].clone()),
            Some("na") => Answer::NotAvailable(detail),
            _ => Answer::Error(detail),
        }
    }
}

impl Drop for PythonWorker {
    fn drop(&mut self) {
        self.requests = None; // end of input lets the worker remove its temporary folder
        let _ = self.child.wait();
    }
}

/// One generated case, given as JSON. All generated tests share one worker.
pub fn check(text: &str) {
    static WORKER: OnceLock<Mutex<PythonWorker>> = OnceLock::new();
    let case = case_from(&serde_json::from_str(text).expect("case"));
    // The lock ends with this statement, so a failing case does not poison it for the others.
    let answer = WORKER.get_or_init(|| Mutex::new(PythonWorker::from_env())).lock().expect("worker").ask(&case.check, &case.input);
    if let Err(problem) = compare(&case, &answer) {
        panic!("{}: {problem}", case.id);
    }
}
