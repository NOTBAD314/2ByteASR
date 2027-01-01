//! Private, bounded export worker. A separate process is required because
//! ID3D12Device is a process singleton for each adapter LUID.
#[cfg(windows)]
fn main() {
    let Some(path) = std::env::args_os().nth(1) else {
        eprintln!("expected a private export manifest");
        std::process::exit(2);
    };
    if let Err(e) = tb_media_runtime::export::run(std::path::Path::new(&path)) {
        eprintln!("{e}");
        std::process::exit(1);
    }
}
#[cfg(not(windows))]
fn main() {
    eprintln!("Windows DX12 is required");
    std::process::exit(2);
}
