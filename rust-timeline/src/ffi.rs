//! C ABI v1. Every pointer names a caller-owned, aligned i64 array, live
//! for this call only. Null is accepted for a zero count. No shared mutable
//! buffers across concurrent calls. See README for sizes and error codes.
use super::*;
use std::collections::HashMap;
use std::sync::{
    Arc, LazyLock, RwLock,
    atomic::{AtomicI64, Ordering},
};
type Handle = Arc<RwLock<Timeline>>;
static LIVE: LazyLock<RwLock<HashMap<i64, Handle>>> = LazyLock::new(Default::default);
static NEXT: AtomicI64 = AtomicI64::new(1);
fn call(f: impl FnOnce() -> Result<i64> + std::panic::UnwindSafe) -> i64 {
    std::panic::catch_unwind(f)
        .unwrap_or(Err(-5))
        .unwrap_or_else(|e| e)
}
fn handle(h: i64) -> Result<Handle> {
    LIVE.read().map_err(|_| -5)?.get(&h).cloned().ok_or(-2)
}
fn read(h: i64, f: impl FnOnce(&Timeline) -> Result<i64> + std::panic::UnwindSafe) -> i64 {
    call(|| {
        let live = handle(h)?;
        let t = live.read().map_err(|_| -5)?;
        f(&t)
    })
}
fn write(h: i64, f: impl FnOnce(&mut Timeline) -> Result<i64> + std::panic::UnwindSafe) -> i64 {
    call(|| {
        let live = handle(h)?;
        let mut t = live.write().map_err(|_| -5)?;
        f(&mut t)
    })
}
fn size(p: *const i64, n: i64) -> Result<usize> {
    if n < 0 || n > isize::MAX as i64 / 8 || (n > 0 && (p.is_null() || !p.is_aligned())) {
        return Err(INVALID);
    }
    Ok(n as usize)
}
unsafe fn array<'a>(p: *const i64, n: i64) -> Result<&'a [i64]> {
    if n == 0 {
        return Ok(&[]);
    }
    Ok(unsafe { std::slice::from_raw_parts(p, size(p, n)?) })
}

#[unsafe(no_mangle)]
pub extern "C" fn tl_version() -> i64 {
    1
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_new() -> i64 {
    call(|| {
        let h = NEXT.fetch_add(1, Ordering::Relaxed);
        if h <= 0 {
            return Err(-5);
        }
        LIVE.write().map_err(|_| -5)?.insert(h, Handle::default());
        Ok(h)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_free(h: i64) -> i64 {
    call(|| {
        let old = LIVE.write().map_err(|_| -5)?.remove(&h);
        old.map(|_| 0).ok_or(-2)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_revision(h: i64) -> i64 {
    read(h, |t| Ok(t.revision))
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_undo(h: i64) -> i64 {
    write(h, |t| t.history(false))
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_redo(h: i64) -> i64 {
    write(h, |t| t.history(true))
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_get(h: i64, id: i64, out: *mut i64) -> i64 {
    read(h, |t| {
        size(out, 5)?;
        let Some(c) = t.get(id) else {
            return Ok(0);
        };
        unsafe {
            out.copy_from_nonoverlapping([c.id, c.track, c.start, c.end, c.source].as_ptr(), 5);
        }
        Ok(1)
    })
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_query(
    h: i64,
    track: i64,
    a: i64,
    b: i64,
    out: *mut i64,
    cap: i64,
) -> i64 {
    read(h, |t| {
        let count = size(out, cap)?;
        if track < 0 || b < a {
            return Err(INVALID);
        }
        let rows = t.query(track, a, b);
        for (i, c) in rows.iter().take(count).enumerate() {
            unsafe {
                out.add(i).write(c.id);
            }
        }
        Ok(rows.len() as i64)
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_snap(h: i64, track: i64, t: i64, radius: i64, exclude: i64) -> i64 {
    read(h, |s| {
        if track < 0 || radius < 0 {
            return Err(INVALID);
        }
        s.snap(track, t, radius, exclude).ok_or(-1)
    })
}
unsafe fn update(h: i64, p: *const i64, n: i64, r: *const i64, m: i64, record: bool) -> i64 {
    write(h, |t| {
        let rows = unsafe { array(p, n.checked_mul(5).ok_or(INVALID)?)? }
            .as_chunks::<5>()
            .0
            .iter()
            .map(|a| Clip {
                id: a[0],
                track: a[1],
                start: a[2],
                end: a[3],
                source: a[4],
            })
            .collect::<Vec<_>>();
        t.apply(&rows, unsafe { array(r, m)? }, record)
    })
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_sync(h: i64, p: *const i64, n: i64, r: *const i64, m: i64) -> i64 {
    unsafe { update(h, p, n, r, m, false) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_apply(h: i64, p: *const i64, n: i64, r: *const i64, m: i64) -> i64 {
    unsafe { update(h, p, n, r, m, true) }
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_boundary(number: i64, num: i64, den: i64, ticks: i64) -> i64 {
    call(|| boundary(number, num, den, ticks))
}
#[unsafe(no_mangle)]
pub extern "C" fn tl_split(h: i64, id: i64, at: i64, right: i64) -> i64 {
    write(h, |t| t.split(id, at, right))
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_shift(h: i64, p: *const i64, n: i64, by: i64) -> i64 {
    write(h, |t| t.shift(unsafe { array(p, n)? }, by))
}
unsafe fn pairs<'a>(r: *const i64, m: i64) -> Result<&'a [[i64; 2]]> {
    Ok(unsafe { array(r, m.checked_mul(2).ok_or(INVALID)?)? }
        .as_chunks::<2>()
        .0)
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_ripple(
    h: i64,
    a: i64,
    b: i64,
    p: *const i64,
    n: i64,
    r: *const i64,
    m: i64,
) -> i64 {
    write(h, |t| unsafe { t.ripple(a, b, array(p, n)?, pairs(r, m)?) })
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_trim(
    h: i64,
    id: i64,
    at: i64,
    before: i64,
    p: *const i64,
    n: i64,
    r: *const i64,
    m: i64,
) -> i64 {
    write(h, |t| unsafe {
        if !matches!(before, 0 | 1) {
            return Err(INVALID);
        }
        t.trim(id, at, before == 1, array(p, n)?, pairs(r, m)?)
    })
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tl_history(h: i64, out: *mut i64) -> i64 {
    read(h, |t| {
        size(out, 3)?;
        unsafe {
            out.copy_from_nonoverlapping(t.history_stats().as_ptr(), 3);
        }
        Ok(0)
    })
}
