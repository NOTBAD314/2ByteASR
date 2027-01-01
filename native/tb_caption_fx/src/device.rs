//! One strike invalidates all outstanding mappings. Never poll a lost device again.
use std::sync::{Arc, OnceLock};
use std::time::Duration;
use wgpu::util::DeviceExt;

pub const POLL_LIMIT: Duration = Duration::from_millis(1250);

#[derive(Default)]
pub(crate) struct DeviceState(OnceLock<String>);
impl DeviceState {
    pub fn check(&self) -> Result<(), String> {
        self.0.get().map_or(Ok(()), |s| Err(s.clone()))
    }
    pub fn fail(&self, message: impl Into<String>) -> String {
        self.0.get_or_init(|| message.into()).clone()
    }
}

pub(crate) struct Context {
    pub device: wgpu::Device,
    pub queue: wgpu::Queue,
    pub info: String,
    pub state: Arc<DeviceState>,
}

impl Context {
    /// Error and device-lost callbacks belong to the runtime that created this
    /// device. The local state only tracks this renderer's own operations.
    pub fn shared(device: &wgpu::Device, queue: &wgpu::Queue) -> Self {
        Self {
            device: device.clone(),
            queue: queue.clone(),
            info: "shared compositor".to_owned(),
            state: Arc::default(),
        }
    }

    pub fn new() -> Result<Self, String> {
        let mut settings = wgpu::InstanceDescriptor::new_without_display_handle();
        settings.backends = wgpu::Backends::PRIMARY;
        let instance = wgpu::Instance::new(settings);
        let adapter = pollster::block_on(instance.enumerate_adapters(wgpu::Backends::PRIMARY))
            .into_iter()
            .rev()
            .filter(|a| a.get_info().device_type != wgpu::DeviceType::Cpu)
            .max_by_key(|a| {
                (
                    match a.get_info().device_type {
                        wgpu::DeviceType::DiscreteGpu => 3,
                        wgpu::DeviceType::IntegratedGpu => 2,
                        _ => 1,
                    },
                    a.get_info().backend == wgpu::Backend::Vulkan,
                )
            })
            .ok_or("no hardware adapter for caption FX")?;
        let info = adapter.get_info();
        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("tb_caption_fx"),
            ..Default::default()
        }))
        .map_err(|e| e.to_string())?;
        let state = Arc::new(DeviceState::default());
        let errors = state.clone();
        device.on_uncaptured_error(Arc::new(move |e: wgpu::Error| {
            errors.fail(e.to_string());
        }));
        let lost = state.clone();
        device.set_device_lost_callback(move |reason, message| {
            if !matches!(reason, wgpu::DeviceLostReason::Destroyed) {
                lost.fail(format!("caption device lost: {message}"));
            }
        });
        Ok(Self {
            device,
            queue,
            info: format!(
                "{} / {:?} / {:?} / {}",
                info.name, info.backend, info.device_type, info.driver_info
            ),
            state,
        })
    }

    pub fn wait(&self, index: wgpu::SubmissionIndex) -> Result<(), String> {
        self.state.check()?;
        self.device
            .poll(wgpu::PollType::Wait {
                submission_index: Some(index),
                timeout: Some(POLL_LIMIT),
            })
            .map_err(|e| self.state.fail(format!("caption GPU wait: {e}")))?;
        self.state.check()
    }

    pub fn texture(
        &self,
        name: &str,
        width: u32,
        height: u32,
        format: wgpu::TextureFormat,
        usage: wgpu::TextureUsages,
    ) -> wgpu::Texture {
        self.device.create_texture(&wgpu::TextureDescriptor {
            label: Some(name),
            size: wgpu::Extent3d {
                width,
                height,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format,
            usage,
            view_formats: &[],
            texture_binding_view_dimension: None,
        })
    }

    pub fn storage<T: bytemuck::Pod>(&self, label: &str, rows: &[T]) -> wgpu::Buffer {
        self.device
            .create_buffer_init(&wgpu::util::BufferInitDescriptor {
                label: Some(label),
                contents: bytemuck::cast_slice(rows),
                usage: wgpu::BufferUsages::STORAGE,
            })
    }

    pub fn shader(&self, label: &str, source: &'static str) -> wgpu::ShaderModule {
        self.device
            .create_shader_module(wgpu::ShaderModuleDescriptor {
                label: Some(label),
                source: wgpu::ShaderSource::Wgsl(source.into()),
            })
    }

    pub fn compute(&self, module: &wgpu::ShaderModule, entry: &str) -> wgpu::ComputePipeline {
        self.device
            .create_compute_pipeline(&wgpu::ComputePipelineDescriptor {
                label: Some(entry),
                layout: None,
                module,
                entry_point: Some(entry),
                compilation_options: Default::default(),
                cache: None,
            })
    }
}

pub fn dispatch(
    encoder: &mut wgpu::CommandEncoder,
    pipeline: &wgpu::ComputePipeline,
    group: &wgpu::BindGroup,
    groups: [u32; 3],
) {
    let mut pass = encoder.begin_compute_pass(&wgpu::ComputePassDescriptor::default());
    pass.set_pipeline(pipeline);
    pass.set_bind_group(0, group, &[]);
    pass.dispatch_workgroups(groups[0], groups[1], groups[2]);
}

#[test]
fn timeout_and_device_loss_are_permanent() {
    let s = DeviceState::default();
    assert!(s.check().is_ok());
    assert_eq!(POLL_LIMIT.as_millis(), 1250);
    s.fail("map timeout");
    assert_eq!(s.fail("device lost"), "map timeout");
    for _ in 0..3 {
        assert_eq!(s.check().unwrap_err(), "map timeout");
    }
}
