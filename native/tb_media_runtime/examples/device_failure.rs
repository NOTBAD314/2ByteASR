//! Run only in the isolated acceptance harness. Destroy the logical device
//! after eight real submissions, with a non-empty compressed stream on disk.
//! This does not reset a physical adapter or modify the preview's process.
#[cfg(windows)]
fn main() {
    let manifest = std::env::args_os().nth(1).expect("manifest");
    let mut injected = false;
    let result = tb_media_runtime::export::run_observed(std::path::Path::new(&manifest), |i, s| {
        if i == 8 {
            s.drain().unwrap();
            eprintln!("W15 fault probe: destroying export device at frame {i}");
            s.device.destroy();
            injected = true;
        }
    });
    assert!(
        injected && result.is_err(),
        "probe did not reach the intended device failure"
    );
    eprintln!("{}", result.unwrap_err());
    std::process::exit(71);
}
#[cfg(not(windows))]
fn main() {}
