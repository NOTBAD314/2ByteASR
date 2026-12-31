//! Benchmark only. Visible reading-card rows intersecting a dirty strip.
//! Return a half-open interval of row indices packed into a u64. No pointer
//! crossing the ABI, no document state or persistent storage.
#[no_mangle]
pub extern "C" fn visible_rows(count: u32, height: u32, scroll: u32, top: u32, end: u32) -> u64 {
    if height == 0 || top >= end {
        return 0;
    }
    let lo = (u64::from(scroll) + u64::from(top)) / u64::from(height);
    let hi = (u64::from(scroll) + u64::from(end)).div_ceil(u64::from(height));
    (lo.min(count.into()) << 32) | hi.min(count.into())
}
