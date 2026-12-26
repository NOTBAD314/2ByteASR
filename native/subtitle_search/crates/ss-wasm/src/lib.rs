//! `room(len)` gives a place for a request, `call(place, len)` answers it. The reply stands at `reply_at()`, `reply_len()`
//! long, until the next call. Requests and replies are the JSON of docs/CONTRACT.md without the envelope's `id`.

use ss_core::Engine;
use ss_core::service::{read, reply};
use std::cell::RefCell;
use std::sync::atomic::AtomicBool;

thread_local! {
    static ENGINE: Engine = Engine::default();
    static REPLY: RefCell<String> = const { RefCell::new(String::new()) };
}

#[unsafe(no_mangle)]
pub extern "C" fn room(len: usize) -> *mut u8 {
    Box::into_raw(vec![0u8; len].into_boxed_slice()).cast()
}

/// # Safety
/// `at` must come from `room(len)` with the same `len`, and is given back here.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn call(at: *mut u8, len: usize) {
    let bytes = unsafe { Box::from_raw(std::ptr::slice_from_raw_parts_mut(at, len)) };
    let message = serde_json::from_slice(&bytes).unwrap_or_default();
    let result = ENGINE.with(|engine| read(message).and_then(|r| reply(engine, r, &AtomicBool::new(false))));
    let line = match result {
        Ok(value) => serde_json::json!({ "ok": value }),
        Err(error) => serde_json::json!({ "error": error }),
    };
    REPLY.set(line.to_string());
}

#[unsafe(no_mangle)]
pub extern "C" fn reply_at() -> *const u8 {
    REPLY.with_borrow(|r| r.as_ptr())
}

#[unsafe(no_mangle)]
pub extern "C" fn reply_len() -> usize {
    REPLY.with_borrow(String::len)
}
