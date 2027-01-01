//! One process per experiment. No application, project, or renderer needed.
//! bench/mf_probe.py samples threads and children at each handshake.
#[cfg(not(windows))]
fn main() {}

#[cfg(windows)]
#[path = "mf_probe/windows.rs"]
mod probe;
#[cfg(windows)]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    probe::run()
}
