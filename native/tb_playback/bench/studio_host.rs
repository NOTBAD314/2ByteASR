//! Isolated desktop test host. Uses the same CPython library and environment
//! for both transports, with its own executable identity. Does not read or
//! write endpoint volume preferences. Build directly with rustc and -L native.
use std::os::windows::ffi::OsStrExt;

#[link(name = "python310")]
unsafe extern "C" {
    fn Py_Main(argc: i32, argv: *mut *mut u16) -> i32;
}

fn main() {
    let mut values: Vec<Vec<u16>> = std::env::args_os()
        .map(|s| s.encode_wide().chain([0]).collect())
        .collect();
    let mut argv: Vec<_> = values.iter_mut().map(|s| s.as_mut_ptr()).collect();
    argv.push(std::ptr::null_mut());
    // SAFETY: UTF-16 arguments and the pointer array live through Py_Main.
    let exit = unsafe { Py_Main(values.len() as i32, argv.as_mut_ptr()) };
    std::process::exit(exit);
}
