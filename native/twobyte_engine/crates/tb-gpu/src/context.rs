//! Opening the graphics device.

use std::sync::{Arc, Mutex};

use crate::GpuError;

/// How to pick the graphics adapter.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ContextOptions {
    /// Use the software rasteriser even when a graphics card is present.
    pub force_software: bool,
    /// Prefer the integrated adapter on machines that have two.
    pub low_power: bool,
    /// Use the first adapter whose name contains this text (ignoring case),
    /// whatever its kind. Falls back to the usual choice when none matches.
    pub adapter_name: Option<String>,
}

/// What was opened, for logs and the diagnostics page.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AdapterSummary {
    pub name: String,
    /// "Vulkan", "Dx12", "Metal", ...
    pub backend: String,
    /// "DiscreteGpu", "IntegratedGpu", "Cpu", ...
    pub device_type: String,
    pub driver: String,
    pub max_texture_side: u32,
}

/// The opened device and the few objects every part of the compositor shares.
pub struct GpuContext {
    pub(crate) instance: wgpu::Instance,
    pub(crate) adapter: wgpu::Adapter,
    pub(crate) device: wgpu::Device,
    pub(crate) queue: wgpu::Queue,
    /// Layout of the bind group every layer picture is drawn with.
    pub(crate) picture_layout: wgpu::BindGroupLayout,
    pub(crate) sampler: wgpu::Sampler,
    summary: AdapterSummary,
    driver_errors: Arc<Mutex<Vec<String>>>,
}

impl GpuContext {
    /// Opens the best adapter available: Direct3D 12 or Vulkan on Windows,
    /// Metal on macOS, Vulkan on Linux.
    pub fn new(options: ContextOptions) -> Result<Self, GpuError> {
        let instance = new_instance();
        let adapter = choose_adapter(&instance, &options)?;

        let side = adapter.limits().max_texture_dimension_2d.min(tb_scene::MAX_SIDE);
        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("twobyte-engine"),
            required_features: wgpu::Features::empty(),
            required_limits: wgpu::Limits { max_texture_dimension_2d: side, ..wgpu::Limits::default() },
            ..Default::default()
        }))
        .map_err(|error| GpuError::Device(error.to_string()))?;

        // A rejected operation must come back as an error the application can
        // log and fall back from, never as a panic inside its process.
        let driver_errors = Arc::new(Mutex::new(Vec::new()));
        let sink = driver_errors.clone();
        device.on_uncaptured_error(Arc::new(move |error: wgpu::Error| {
            if let Ok(mut errors) = sink.lock() {
                if errors.len() < 16 {
                    errors.push(error.to_string());
                }
            }
        }));

        // A device the driver has given up on answers nothing afterwards; the
        // next check reports it, and the application falls back.
        let sink = driver_errors.clone();
        device.set_device_lost_callback(move |reason, message| {
            if matches!(reason, wgpu::DeviceLostReason::Destroyed) {
                return; // the engine was closed on purpose
            }
            if let Ok(mut errors) = sink.lock() {
                errors.insert(0, format!("the graphics device was lost: {message}"));
            }
        });

        let picture_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("picture"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: true },
                        view_dimension: wgpu::TextureViewDimension::D2,
                        multisampled: false,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 1,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
                    count: None,
                },
            ],
        });
        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("picture"),
            address_mode_u: wgpu::AddressMode::ClampToEdge,
            address_mode_v: wgpu::AddressMode::ClampToEdge,
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            ..Default::default()
        });

        let summary = AdapterSummary { max_texture_side: side, ..summarise(&adapter) };
        Ok(Self { instance, adapter, device, queue, picture_layout, sampler, summary, driver_errors })
    }

    /// Every adapter the machine offers, in the order they would be chosen
    /// with default options. For the diagnostics page and for logs.
    pub fn available_adapters() -> Vec<AdapterSummary> {
        let instance = new_instance();
        let mut adapters = pollster::block_on(instance.enumerate_adapters(wgpu::Backends::PRIMARY));
        adapters.sort_by_key(|adapter| std::cmp::Reverse(rank(adapter, &ContextOptions::default())));
        adapters.iter().map(summarise).collect()
    }

    pub fn summary(&self) -> &AdapterSummary {
        &self.summary
    }

    /// Largest picture or frame side this device accepts.
    pub fn max_texture_side(&self) -> u32 {
        self.summary.max_texture_side
    }

    pub(crate) fn check_size(&self, width: u32, height: u32) -> Result<(), GpuError> {
        let limit = self.max_texture_side();
        if width == 0 || height == 0 || width > limit || height > limit {
            return Err(GpuError::TooLarge { width, height, limit });
        }
        Ok(())
    }

    /// Errors the driver reported since the last call, oldest first.
    pub fn take_driver_errors(&self) -> Vec<String> {
        self.driver_errors.lock().map(|mut errors| std::mem::take(&mut *errors)).unwrap_or_default()
    }

    /// Turns any driver error reported since the last check into a failure.
    pub(crate) fn check_driver(&self) -> Result<(), GpuError> {
        let errors = self.take_driver_errors();
        match errors.first() {
            Some(first) => Err(GpuError::Driver(first.clone())),
            None => Ok(()),
        }
    }

    /// Blocks until the device has finished everything submitted so far.
    pub(crate) fn wait(&self) -> Result<(), GpuError> {
        self.device
            .poll(wgpu::PollType::Wait { submission_index: None, timeout: None })
            .map(|_| ())
            .map_err(|error| GpuError::Driver(error.to_string()))
    }
}

fn new_instance() -> wgpu::Instance {
    let mut descriptor = wgpu::InstanceDescriptor::new_without_display_handle();
    descriptor.backends = wgpu::Backends::PRIMARY;
    wgpu::Instance::new(descriptor)
}

fn summarise(adapter: &wgpu::Adapter) -> AdapterSummary {
    let info = adapter.get_info();
    AdapterSummary {
        name: info.name,
        backend: format!("{:?}", info.backend),
        device_type: format!("{:?}", info.device_type),
        driver: format!("{} {}", info.driver, info.driver_info).trim().to_string(),
        max_texture_side: adapter.limits().max_texture_dimension_2d.min(tb_scene::MAX_SIDE),
    }
}

/// Higher is better. The graphics library's own "high performance" request
/// follows the operating system's idea of the preferred card, which on a
/// desktop whose monitor hangs off the integrated chip is the integrated
/// chip. A compositor wants the fastest card present, so the choice is made
/// here from the adapter kinds.
fn rank(adapter: &wgpu::Adapter, options: &ContextOptions) -> u8 {
    use wgpu::DeviceType::{Cpu, DiscreteGpu, IntegratedGpu, Other, VirtualGpu};
    let kind = adapter.get_info().device_type;
    match (options.force_software, options.low_power, kind) {
        (true, _, Cpu) => 4,
        (true, _, _) => 0,
        (false, false, DiscreteGpu) | (false, true, IntegratedGpu) => 4,
        (false, false, IntegratedGpu) | (false, true, DiscreteGpu) => 3,
        (false, _, VirtualGpu) => 2,
        (false, _, Other) => 1,
        (false, _, Cpu) => 0,
    }
}

fn choose_adapter(instance: &wgpu::Instance, options: &ContextOptions) -> Result<wgpu::Adapter, GpuError> {
    let adapters = pollster::block_on(instance.enumerate_adapters(wgpu::Backends::PRIMARY));
    if let Some(wanted) = options.adapter_name.as_deref().map(str::to_lowercase).filter(|name| !name.is_empty()) {
        if let Some(named) = adapters.iter().find(|adapter| adapter.get_info().name.to_lowercase().contains(&wanted)) {
            return Ok(named.clone());
        }
    }
    // `max_by_key` keeps the last of equals; reversing first keeps the
    // library's own order among adapters of the same kind.
    let best = adapters.iter().rev().max_by_key(|adapter| rank(adapter, options));
    match best {
        Some(adapter) if !options.force_software || adapter.get_info().device_type == wgpu::DeviceType::Cpu => {
            Ok(adapter.clone())
        }
        _ => {
            // Nothing suitable was listed. Ask the library directly: it knows
            // how to open the software rasteriser where one exists.
            pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
                power_preference: wgpu::PowerPreference::HighPerformance,
                force_fallback_adapter: options.force_software,
                compatible_surface: None,
                ..Default::default()
            }))
            .map_err(|error| GpuError::NoAdapter(error.to_string()))
        }
    }
}
