//! Windows-only validation helper for a controlled playback test process.
//! process_loopback.exe PID MAX_MS PREFIX
//! Wait for READY, start the workload, then send "stop\n" on the stdin pipe.
//! PREFIX.pcm is packed stereo PCM without inserted gaps. Use PREFIX.json's
//! per-packet QPC in 100 ns units when matching edit times. Sample i in a packet
//! starts at qpc_100ns / 1e7 + i / 48000 in Windows Python perf_counter seconds.
//! gap_100ns is measured from the preceding packet's end. Do not classify a
//! cut spanning a gap, bad timestamp, discontinuity or missing reference tone.
//! Allow at least 1 s for the render session to open and verify the positive
//! control. Silence can contain 1 LSB of PCM dither. Always use a fresh prefix.
//! This is the target process tree's render mix, not a microphone or proof of
//! acoustic output at the transducer. Never fall back to desktop capture.

#[cfg(not(windows))]
fn main() {
    eprintln!("Process loopback needs Windows.");
    std::process::exit(2);
}

#[cfg(windows)]
#[path = "process_loopback/capture.rs"]
mod capture;

#[cfg(windows)]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    capture::run()
}
