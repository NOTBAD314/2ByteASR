//! Live requested Rust allocation sizes. Excludes allocator metadata, stack and DLL pages.
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
static BYTES: AtomicUsize = AtomicUsize::new(0);
pub fn live() -> usize {
    BYTES.load(Relaxed)
}
struct Meter;
// SAFETY: forward the unmodified pointer/layout to System and update an allocation-free counter.
unsafe impl GlobalAlloc for Meter {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let p = unsafe { System.alloc(layout) };
        if !p.is_null() {
            BYTES.fetch_add(layout.size(), Relaxed);
        }
        p
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        BYTES.fetch_sub(layout.size(), Relaxed);
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, size: usize) -> *mut u8 {
        let p = unsafe { System.realloc(ptr, layout, size) };
        if !p.is_null() {
            if size >= layout.size() {
                BYTES.fetch_add(size - layout.size(), Relaxed);
            } else {
                BYTES.fetch_sub(layout.size() - size, Relaxed);
            }
        }
        p
    }
}
#[global_allocator]
static GLOBAL: Meter = Meter;
