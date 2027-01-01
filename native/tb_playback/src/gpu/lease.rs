//! Single-slice D3D11 → D3D12 lease. A consumer may clone the lease;
//! each imported HAL texture pins its own Arc until the last GPU use.
//! Release every consumer only after its COMMON transition has been recorded.
use super::{Frame, Pixels, TextureFormat, image};
use crate::decoder::GpuSurface;
use std::sync::Arc;
use wgpu::hal::{api::Dx12, dx12};
use windows::Win32::Graphics::{Direct3D12::ID3D12Device, Dxgi::Common::DXGI_FORMAT_NV12};

#[derive(Clone)]
pub struct FrameLease {
    surface: Arc<GpuSurface>,
    visible: (u32, u32),
    generation: u64,
    pub adapter_luid: u64,
    /// None denotes the completed signal received by isolated IPC.
    pub producer_completed: Option<u64>,
}

pub struct SharedPlanes {
    pub texture: wgpu::Texture,
    pub y: wgpu::TextureView,
    pub uv: wgpu::TextureView,
    pub copied: bool,
}

impl FrameLease {
    pub fn acquire(frame: &Frame, generation: u64) -> Result<Self, String> {
        let Pixels::Shared(surface) = &frame.pixels else {
            return Err("a CPU frame cannot enter the shared pipeline".into());
        };
        let producer_completed = surface.producer_ready()?;
        // SAFETY: surface holds the underlying COM resource.
        let owner: ID3D12Device = unsafe {
            let mut device = None;
            surface
                .resource
                .GetDevice(&mut device)
                .map_err(|e| e.to_string())?;
            device.ok_or("no producer device")?
        };
        // SAFETY: the owning adapter identity is valid for this device's lifetime.
        let luid = unsafe { owner.GetAdapterLuid() };
        Ok(Self {
            surface: surface.clone(),
            visible: (frame.width, frame.height),
            generation,
            producer_completed,
            adapter_luid: ((luid.HighPart as u64) << 32) | u64::from(luid.LowPart),
        })
    }

    pub fn layer(&self) -> u32 {
        self.surface.layer
    }
    pub fn generation(&self) -> u64 {
        self.generation
    }

    pub fn import(self, device: &wgpu::Device, expected: u64) -> Result<SharedPlanes, String> {
        if self.generation != expected {
            return Err("superseded NV12 lease".into());
        }
        let (width, height) = self.visible;
        if width == 0
            || height == 0
            || (width | height) & 1 != 0
            || !device
                .features()
                .contains(wgpu::Features::TEXTURE_FORMAT_NV12)
        {
            return Err("invalid NV12 dimensions or device".into());
        }
        let layer = self.layer();
        let copied = self.surface.copied;
        let mut desc = image(
            self.visible,
            TextureFormat::NV12,
            wgpu::TextureUsages::TEXTURE_BINDING,
        );
        // SAFETY: matched device and shape, producer completed, resource
        // in COMMON. wgpu removes the view before releasing the HAL texture.
        // The deferred drop pins the MF sample (or the isolated pool slot)
        // through all submissions referencing this particular import.
        let texture = unsafe {
            let target = device
                .as_hal::<Dx12>()
                .ok_or("DX12 import unavailable")?
                .raw_device()
                .clone();
            let mut owner: Option<ID3D12Device> = None;
            self.surface
                .resource
                .GetDevice(&mut owner)
                .map_err(|e| e.to_string())?;
            let luid = target.GetAdapterLuid();
            if self.adapter_luid != (((luid.HighPart as u64) << 32) | u64::from(luid.LowPart))
                || owner.as_ref() != Some(&target)
            {
                return Err("foreign DX12 decoder device".into());
            }
            let native = self.surface.resource.GetDesc();
            if native.Width < u64::from(width)
                || native.Height < height
                || native.Width > 8192
                || native.Height > 8192
                || native.Width & 1 != 0
                || native.Height & 1 != 0
                || native.Format != DXGI_FORMAT_NV12
                || layer >= u32::from(native.DepthOrArraySize)
                || native.MipLevels != 1
                || native.SampleDesc.Count != 1
            {
                return Err("invalid shared NV12 resource".into());
            }
            // A rejected foreign import must not claim this sample.
            self.surface.bind_session(device)?;
            desc.size.width = native.Width as u32;
            desc.size.height = native.Height;
            desc.size.depth_or_array_layers = u32::from(native.DepthOrArraySize);
            let raw = dx12::Device::texture_from_raw(
                self.surface.resource.clone(),
                desc.format,
                desc.dimension,
                desc.size,
                1,
                1,
                Some(Box::new(move || drop(self))),
            );
            device.create_texture_from_hal::<Dx12>(raw, &desc, wgpu::TextureUses::PRESENT, true)
        };
        let view = |aspect, format| {
            texture.create_view(&wgpu::TextureViewDescriptor {
                format: Some(format),
                aspect,
                dimension: Some(wgpu::TextureViewDimension::D2Array),
                base_array_layer: layer,
                array_layer_count: Some(1),
                ..Default::default()
            })
        };
        let y = view(wgpu::TextureAspect::Plane0, TextureFormat::R8Unorm);
        let uv = view(wgpu::TextureAspect::Plane1, TextureFormat::Rg8Unorm);
        Ok(SharedPlanes {
            texture,
            y,
            uv,
            copied,
        })
    }
}

impl SharedPlanes {
    pub fn return_to_common<'a>(
        encoder: &mut wgpu::CommandEncoder,
        textures: impl Iterator<Item = &'a wgpu::Texture>,
    ) {
        encoder.transition_resources(
            std::iter::empty(),
            textures.map(|texture| wgpu::TextureTransition {
                texture,
                selector: None,
                state: wgpu::TextureUses::PRESENT,
            }),
        );
    }
}
