//! Instrumentation for a disposable Windows worker. QPC is shared with Python on this host.
use serde_json::{Value, json};
use std::cell::RefCell;
use std::sync::OnceLock;

#[link(name = "kernel32")]
unsafe extern "system" {
    fn QueryPerformanceCounter(value: *mut i64) -> i32;
    fn QueryPerformanceFrequency(value: *mut i64) -> i32;
}

pub fn now() -> u64 {
    static FREQ: OnceLock<i64> = OnceLock::new();
    let hz = *FREQ.get_or_init(|| {
        let mut n = 0;
        assert_ne!(unsafe { QueryPerformanceFrequency(&mut n) }, 0);
        n
    });
    let mut n = 0;
    assert_ne!(unsafe { QueryPerformanceCounter(&mut n) }, 0);
    (n as u128 * 1_000_000_000 / hz as u128) as u64
}

type Trace = (u64, u64, Vec<(&'static str, u64, u64)>);
thread_local! { static SAMPLE: RefCell<Option<Trace>> = const {RefCell::new(None)}; }

pub fn start(id: Option<u64>) {
    SAMPLE.with(|s| *s.borrow_mut() = id.map(|i| (i, now(), Vec::new())));
}
pub fn mark(kind: &'static str, start: u64) {
    SAMPLE.with(|s| {
        if let Some((_, _, spans)) = s.borrow_mut().as_mut() {
            if spans.len() < 64 { spans.push((kind, start, now())); }
        }
    });
}
pub fn finish(result: &mut Value) {
    if let Some((id, start, mut spans)) = SAMPLE.with(|s| s.take()) {
        if result.is_object() {
            spans.push(("worker", start, now()));
            result["_lab"] = json!([id, spans]);
        }
    }
} // Reply serialization belongs to the remaining IPC envelope.
