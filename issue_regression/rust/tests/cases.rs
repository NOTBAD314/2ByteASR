use issue_regression::{compare, load_cases, open_ids, Answer, Case, PythonWorker, Subject};
use serde_json::{json, Value};

/// The solved cases, asked through one worker. Open defects are left out, as in the Python tests.
#[test]
fn solved_issues_stay_solved() {
    let open = open_ids();
    let cases: Vec<Case> = load_cases().into_iter().filter(|case| !open.contains(&case.id)).collect();
    assert!(!cases.is_empty());
    let mut application = PythonWorker::from_env();
    let failed: Vec<String> = cases
        .iter()
        .filter_map(|case| compare(case, &application.ask(&case.check, &case.input)).err().map(|why| format!("{}: {why}", case.id)))
        .collect();
    assert!(failed.is_empty(), "{} of {} failed:\n{}", failed.len(), cases.len(), failed.join("\n"));
}

#[test]
fn every_open_defect_is_a_known_case() {
    let known: Vec<String> = load_cases().into_iter().map(|case| case.id).collect();
    let unknown: Vec<String> = open_ids().into_iter().filter(|id| !known.contains(id)).collect();
    assert!(unknown.is_empty(), "{unknown:?}");
}

/// How a rule ported to Rust joins in: answer the same question, meet the same cases.
struct AcceptsEverything;

impl Subject for AcceptsEverything {
    fn ask(&mut self, check: &str, _input: &Value) -> Answer {
        match check {
            "translation.validate" => Answer::Value(json!({"error": ""})),
            other => Answer::NotAvailable(other.to_owned()),
        }
    }
}

/// Switching the number check off would solve every report of #28; the guard cases forbid it.
#[test]
fn a_port_that_accepts_every_translation_does_not_pass() {
    let (mut wrong, mut right) = (0, 0);
    for case in load_cases().iter().filter(|case| case.id.starts_with("28-") && case.check == "translation.validate") {
        match compare(case, &AcceptsEverything.ask(&case.check, &case.input)) {
            Ok(()) => right += 1,
            Err(_) => wrong += 1,
        }
    }
    assert!(wrong > 0 && right > 0, "wrong {wrong}, right {right}");
}

#[test]
fn a_missing_part_is_not_equal_to_null() {
    let case = Case { id: "x".into(), check: "x".into(), input: json!({}), expect: json!({"gone": null}) };
    assert!(compare(&case, &Answer::Value(json!({}))).is_err());
    assert!(compare(&case, &Answer::Value(json!({"gone": null}))).is_ok());
    assert!(compare(&case, &Answer::NotAvailable("x".into())).is_err());
}
