use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, OnceLock};
use std::time::Duration;
use tb_gpu::TexturePool;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    Preview,
    Export,
}

/// The first failure permanently retires this device. Never reset a failed
/// session, even if a late callback makes the driver appear responsive.
#[derive(Clone, Default)]
pub struct DeviceHealth(pub(crate) Arc<OnceLock<String>>);
impl DeviceHealth {
    pub fn fail(&self, reason: impl Into<String>) -> String {
        self.0.get_or_init(|| reason.into()).clone()
    }
    pub fn check(&self) -> Result<(), String> {
        self.0.get().map_or(Ok(()), |e| Err(e.clone()))
    }
}

pub struct GpuSession {
    pub id: u64,
    pub role: Role,
    pub health: DeviceHealth,
    pub pool: TexturePool,
    pub queue: wgpu::Queue,
    pub device: wgpu::Device,
    pub adapter: wgpu::Adapter,
    pub instance: wgpu::Instance,
}

impl GpuSession {
    pub fn new(role: Role) -> Result<Self, String> {
        static NEXT: AtomicU64 = AtomicU64::new(1);
        if !cfg!(target_os = "windows") {
            return Err("the shared media runtime requires Windows DX12".into());
        }
        let mut desc = wgpu::InstanceDescriptor::new_without_display_handle();
        desc.backends = wgpu::Backends::DX12;
        let instance = wgpu::Instance::new(desc);
        let required = wgpu::Features::TEXTURE_FORMAT_NV12;
        let adapter = pollster::block_on(instance.enumerate_adapters(wgpu::Backends::DX12))
            .into_iter()
            .rev()
            .filter(|a| {
                a.features().contains(required) && a.get_info().device_type != wgpu::DeviceType::Cpu
            })
            .max_by_key(|a| {
                let info = a.get_info();
                (
                    role == Role::Export && info.vendor == 0x10de,
                    info.device_type == wgpu::DeviceType::DiscreteGpu,
                )
            })
            .ok_or("no DX12 hardware adapter with NV12 plane sampling")?;
        let (device, queue) = pollster::block_on(
            adapter.request_device(&wgpu::DeviceDescriptor {
                label: Some(match role {
                    Role::Preview => "Studio preview",
                    Role::Export => "Studio export",
                }),
                required_features: required,
                required_limits: wgpu::Limits {
                    max_texture_dimension_2d: adapter
                        .limits()
                        .max_texture_dimension_2d
                        .min(tb_scene::MAX_SIDE),
                    ..Default::default()
                },
                ..Default::default()
            }),
        )
        .map_err(|e| e.to_string())?;
        let health = DeviceHealth::default();
        let errors = health.clone();
        device.on_uncaptured_error(Arc::new(move |e: wgpu::Error| {
            errors.fail(e.to_string());
        }));
        let lost = health.clone();
        device.set_device_lost_callback(move |reason, message| {
            if reason != wgpu::DeviceLostReason::Destroyed {
                lost.fail(format!("DX12 device lost: {message}"));
            }
        });
        Ok(Self {
            id: NEXT.fetch_add(1, Ordering::Relaxed),
            role,
            health,
            pool: TexturePool::new(384 << 20),
            queue,
            device,
            adapter,
            instance,
        })
    }
    pub fn drain(&self) -> Result<(), String> {
        // Even when latched, retire submitted GPU references with a bounded wait.
        self.device
            .poll(wgpu::PollType::Wait {
                submission_index: None,
                timeout: Some(Duration::from_millis(1500)),
            })
            .map_err(|e| self.health.fail(format!("GPU retirement failed: {e}")))?;
        self.health.check()
    }
    pub fn decoder_device(&self) -> tb_playback::decoder::GpuDevice {
        #[cfg(windows)]
        // SAFETY: keep a COM reference, never borrow the HAL guard across calls.
        return unsafe {
            self.device
                .as_hal::<wgpu::hal::api::Dx12>()
                .map(|d| d.raw_device().clone())
        };
        #[cfg(not(windows))]
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fault_is_sticky_for_consumers_but_not_other_sessions() {
        let preview = DeviceHealth::default();
        let export = DeviceHealth::default();
        let callback = export.clone();
        callback.fail("timeout");
        assert_eq!(export.fail("late error"), "timeout");
        assert_eq!(callback.check(), Err("timeout".into()));
        preview.check().unwrap();
    }
    #[test]
    #[cfg(windows)]
    fn independent_logical_devices_and_queues() {
        let Ok(preview) = GpuSession::new(Role::Preview) else {
            return;
        };
        let export = GpuSession::new(Role::Export).unwrap();
        assert_ne!(preview.device, export.device);
        assert_ne!(preview.queue, export.queue);
        // D3D12CreateDevice is a per-process singleton for a given LUID.
        // Production exports therefore run in their own process.
        assert!(preview.decoder_device().is_some() && export.decoder_device().is_some());
        assert_eq!(preview.adapter.get_info().backend, wgpu::Backend::Dx12);
        export.health.fail("lost");
        assert!(export.drain().is_err());
        preview.drain().unwrap();
    }
}
