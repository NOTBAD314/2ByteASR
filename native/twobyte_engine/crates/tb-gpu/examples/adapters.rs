//! Prints every graphics adapter each backend offers. For diagnosing a
//! machine where the engine picks an unexpected card:
//! `cargo run -p tb-gpu --example adapters`.

struct Stderr;

impl log::Log for Stderr {
    fn enabled(&self, metadata: &log::Metadata) -> bool {
        metadata.level() <= log::Level::Debug
    }
    fn log(&self, record: &log::Record) {
        if self.enabled(record.metadata()) {
            eprintln!("    [{} {}] {}", record.level(), record.target(), record.args());
        }
    }
    fn flush(&self) {}
}

fn main() {
    // `-v` shows why the graphics library passed an adapter over.
    if std::env::args().any(|argument| argument == "-v") {
        log::set_logger(&Stderr).expect("no logger yet");
        log::set_max_level(log::LevelFilter::Debug);
    }
    for (label, backends) in [
        ("Vulkan", wgpu::Backends::VULKAN),
        ("Dx12", wgpu::Backends::DX12),
        ("Metal", wgpu::Backends::METAL),
        ("GL", wgpu::Backends::GL),
    ] {
        let mut descriptor = wgpu::InstanceDescriptor::new_without_display_handle();
        descriptor.backends = backends;
        let instance = wgpu::Instance::new(descriptor);
        let adapters = pollster::block_on(instance.enumerate_adapters(backends));
        println!("{label}: {} adapter(s)", adapters.len());
        for adapter in adapters {
            let info = adapter.get_info();
            println!(
                "  {:?}  {}  vendor {:#06x} device {:#06x}  {} {}",
                info.device_type, info.name, info.vendor, info.device, info.driver, info.driver_info
            );
        }
    }
    println!("chosen by default:");
    for summary in tb_gpu::GpuContext::available_adapters().iter().take(1) {
        println!("  {summary:?}");
    }
}
