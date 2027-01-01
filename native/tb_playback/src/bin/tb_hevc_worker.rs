//! Per-source HEVC decoder. Control messages only on stdin/stdout.
#![cfg_attr(windows, windows_subsystem = "windows")]

#[cfg(windows)]
fn main() -> Result<(), String> {
    tb_playback::decoder::run_worker()
}

#[cfg(not(windows))]
fn main() {}
