//! Direct, single-pass rendering to a child HWND. Readback is opt-in and
//! exclusively for validation; normal frames never copy pixel data to Qt.
use crate::atlas::{SIDE, Tile};
use std::sync::{Arc, OnceLock, mpsc};
use std::time::Duration;
use wgpu::{BufferUsages as B, TextureUsages as T};

const POLL_LIMIT: Duration = Duration::from_millis(1250);
const MAX_INSTANCES: usize = 1 << 20;

#[derive(Default)]
struct DeviceState(OnceLock<String>);

impl DeviceState {
    fn fail(&self, message: impl Into<String>) -> String {
        self.0.get_or_init(|| message.into()).clone()
    }
    fn check(&self) -> Result<(), String> {
        self.0.get().map_or(Ok(()), |s| Err(s.clone()))
    }
}

#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable)]
#[repr(C)]
pub struct Quad {
    pub rect: [f32; 4],
    pub tile: [f32; 4],
    pub params: [f32; 4],
    pub colors: [u32; 2],
    pub clip_y: [f32; 2],
}

struct Window {
    surface: wgpu::Surface<'static>,
    config: wgpu::SurfaceConfiguration,
}

pub struct Gpu {
    // Drop the surface before any of the objects it depends on.
    window: Option<Window>,
    state: Arc<DeviceState>,
    device: wgpu::Device,
    queue: wgpu::Queue,
    pipeline: wgpu::RenderPipeline,
    format: wgpu::TextureFormat,
    atlas: wgpu::Texture,
    group: wgpu::BindGroup,
    size: wgpu::Buffer,
    instances: wgpu::Buffer,
    pub adapter: String,
}

#[cfg(windows)]
fn surface(instance: &wgpu::Instance, handle: isize) -> Result<wgpu::Surface<'static>, String> {
    use raw_window_handle::{
        RawDisplayHandle, RawWindowHandle, Win32WindowHandle, WindowsDisplayHandle,
    };
    use std::num::NonZeroIsize;
    use windows_sys::Win32::{System::Threading::GetCurrentThreadId, UI::WindowsAndMessaging::*};
    let id = NonZeroIsize::new(handle).ok_or("null HWND")?;
    let mut win = Win32WindowHandle::new(id);
    // SAFETY: queries only. A Python caller cannot bind a stale handle or
    // a window owned by a different GUI thread. Qt releases us on the same
    // thread during SurfaceAboutToBeDestroyed, before destroying the HWND.
    unsafe {
        if GetWindowThreadProcessId(handle as _, std::ptr::null_mut()) != GetCurrentThreadId() {
            return Err("timeline HWND does not belong to this thread".into());
        }
        win.hinstance = NonZeroIsize::new(GetWindowLongPtrW(handle as _, GWLP_HINSTANCE));
        instance
            .create_surface_unsafe(wgpu::SurfaceTargetUnsafe::RawHandle {
                raw_display_handle: Some(RawDisplayHandle::Windows(WindowsDisplayHandle::new())),
                raw_window_handle: RawWindowHandle::Win32(win),
            })
            .map_err(|e| e.to_string())
    }
}

#[cfg(not(windows))]
fn surface(_: &wgpu::Instance, _: isize) -> Result<wgpu::Surface<'static>, String> {
    Err("only Windows child windows are supported".into())
}

fn buffer(device: &wgpu::Device, size: u64, usage: B) -> wgpu::Buffer {
    device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("timeline"),
        size,
        usage,
        mapped_at_creation: false,
    })
}

impl Gpu {
    pub fn new(hwnd: Option<isize>) -> Result<Self, String> {
        let mut desc = wgpu::InstanceDescriptor::new_without_display_handle();
        desc.backends = if cfg!(windows) && hwnd.is_some() {
            wgpu::Backends::DX12
        } else {
            wgpu::Backends::PRIMARY
        };
        let instance = wgpu::Instance::new(desc);
        let target = hwnd.map(|h| surface(&instance, h)).transpose()?;
        let adapter = pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
            power_preference: wgpu::PowerPreference::HighPerformance,
            compatible_surface: target.as_ref(),
            force_fallback_adapter: false,
            ..Default::default()
        }))
        .map_err(|e| e.to_string())?;
        let info = adapter.get_info();
        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("Studio timeline"),
            ..Default::default()
        }))
        .map_err(|e| e.to_string())?;
        let state = Arc::new(DeviceState::default());
        let errors = state.clone();
        device.on_uncaptured_error(Arc::new(move |e: wgpu::Error| {
            errors.fail(e.to_string());
        }));
        let lost = state.clone();
        device.set_device_lost_callback(move |reason, why| {
            if reason != wgpu::DeviceLostReason::Destroyed {
                lost.fail(format!("device lost: {why}"));
            }
        });
        let mut format = wgpu::TextureFormat::Rgba8Unorm;
        let window = if let Some(surface) = target {
            let caps = surface.get_capabilities(&adapter);
            let mut config = surface
                .get_default_config(&adapter, 1, 1)
                .ok_or("no supported timeline surface")?;
            config.format = caps
                .formats
                .into_iter()
                .find(|f| {
                    matches!(
                        f.remove_srgb_suffix(),
                        wgpu::TextureFormat::Bgra8Unorm | wgpu::TextureFormat::Rgba8Unorm
                    )
                })
                .ok_or("timeline requires an 8-bit RGB surface")?;
            format = config.format.remove_srgb_suffix();
            if format != config.format {
                config.view_formats = vec![format];
            }
            config.present_mode = wgpu::PresentMode::AutoNoVsync;
            config.desired_maximum_frame_latency = 1;
            config.width = 0; // first non-zero client size configures the swapchain
            Some(Window { surface, config })
        } else {
            None
        };
        let atlas = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("timeline tiles"),
            size: wgpu::Extent3d {
                width: SIDE,
                height: SIDE,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Rgba8Unorm,
            usage: T::TEXTURE_BINDING | T::COPY_DST,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("timeline"),
            source: wgpu::ShaderSource::Wgsl(include_str!("timeline.wgsl").into()),
        });
        let pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label:Some("timeline"),
            layout:None,
            vertex:wgpu::VertexState {
                module:&shader,entry_point:Some("vs"),compilation_options:Default::default(),
                buffers:&[Some(wgpu::VertexBufferLayout {
                    array_stride:std::mem::size_of::<Quad>() as u64,
                    step_mode:wgpu::VertexStepMode::Instance,
                    attributes:&wgpu::vertex_attr_array![0=>Float32x4,1=>Float32x4,2=>Float32x4,3=>Uint32x2,4=>Float32x2],
                })],
            },
            fragment:Some(wgpu::FragmentState {
                module:&shader,entry_point:Some("fs"),compilation_options:Default::default(),
                targets:&[Some(wgpu::ColorTargetState {
                    format,blend:Some(wgpu::BlendState::ALPHA_BLENDING),write_mask:wgpu::ColorWrites::ALL,
                })],
            }),
            primitive:Default::default(),multisample:Default::default(),
            depth_stencil:None,multiview_mask:None,cache:None,
        });
        state.check()?;
        let size = buffer(&device, 16, B::UNIFORM | B::COPY_DST);
        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            min_filter: wgpu::FilterMode::Linear,
            mag_filter: wgpu::FilterMode::Linear,
            ..Default::default()
        });
        let group = device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("timeline"),
            layout: &pipeline.get_bind_group_layout(0),
            entries: &[
                wgpu::BindGroupEntry {
                    binding: 0,
                    resource: size.as_entire_binding(),
                },
                wgpu::BindGroupEntry {
                    binding: 1,
                    resource: wgpu::BindingResource::TextureView(
                        &atlas.create_view(&Default::default()),
                    ),
                },
                wgpu::BindGroupEntry {
                    binding: 2,
                    resource: wgpu::BindingResource::Sampler(&sampler),
                },
            ],
        });
        let instances = buffer(&device, 65536, B::VERTEX | B::COPY_DST);
        state.check()?;
        Ok(Self {
            window,
            state,
            device,
            queue,
            pipeline,
            format,
            atlas,
            group,
            size,
            instances,
            adapter: format!(
                "{} / {:?} / {:?}",
                info.name, info.backend, info.device_type
            ),
        })
    }

    pub fn wait(&self) -> Result<(), String> {
        self.state.check()?;
        self.device
            .poll(wgpu::PollType::Wait {
                submission_index: None,
                timeout: Some(POLL_LIMIT),
            })
            .map_err(|e| self.state.fail(format!("timeline GPU wait failed: {e}")))?;
        self.state.check()
    }

    pub fn upload(&self, tile: Tile, rgba: &[u8]) -> Result<(), String> {
        self.state.check()?;
        self.queue.write_texture(
            wgpu::TexelCopyTextureInfo {
                texture: &self.atlas,
                mip_level: 0,
                origin: wgpu::Origin3d {
                    x: tile.x,
                    y: tile.y,
                    z: 0,
                },
                aspect: wgpu::TextureAspect::All,
            },
            rgba,
            wgpu::TexelCopyBufferLayout {
                offset: 0,
                bytes_per_row: Some(tile.w * 4),
                rows_per_image: None,
            },
            wgpu::Extent3d {
                width: tile.w,
                height: tile.h,
                depth_or_array_layers: 1,
            },
        );
        self.state.check()
    }

    fn check(&self, w: u32, h: u32, quads: &[Quad]) -> Result<(), String> {
        self.state.check()?;
        if w == 0
            || h == 0
            || w.max(h) > self.device.limits().max_texture_dimension_2d
            || quads.len() > MAX_INSTANCES
        {
            return Err("timeline frame outside device limits".into());
        }
        Ok(())
    }

    fn encode(
        &mut self,
        view: &wgpu::TextureView,
        w: u32,
        h: u32,
        quads: &[Quad],
        dirty_from: usize,
    ) -> wgpu::CommandEncoder {
        let data = bytemuck::cast_slice(quads);
        let grow = data.len() as u64 > self.instances.size();
        if grow {
            self.instances = buffer(
                &self.device,
                data.len().next_power_of_two() as u64,
                B::VERTEX | B::COPY_DST,
            );
        }
        self.queue
            .write_buffer(&self.size, 0, bytemuck::cast_slice(&[w as f32, h as f32]));
        let offset = if grow {
            0
        } else {
            dirty_from.min(quads.len()) * std::mem::size_of::<Quad>()
        };
        if offset < data.len() {
            self.queue
                .write_buffer(&self.instances, offset as u64, &data[offset..]);
        }
        let mut encoder = self.device.create_command_encoder(&Default::default());
        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("timeline"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view,
                    resolve_target: None,
                    depth_slice: None,
                    ops: wgpu::Operations {
                        load: wgpu::LoadOp::Clear(wgpu::Color::BLACK),
                        store: wgpu::StoreOp::Store,
                    },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
            pass.set_pipeline(&self.pipeline);
            pass.set_bind_group(0, &self.group, &[]);
            pass.set_vertex_buffer(0, self.instances.slice(..));
            pass.draw(0..6, 0..quads.len() as u32);
        }
        encoder
    }

    pub fn present(
        &mut self,
        w: u32,
        h: u32,
        quads: &[Quad],
        dirty_from: usize,
    ) -> Result<bool, String> {
        self.check(w, h, quads)?;
        let window = self.window.as_mut().ok_or("no window attached")?;
        if (window.config.width, window.config.height) != (w, h) {
            window.config.width = w;
            window.config.height = h;
            window.surface.configure(&self.device, &window.config);
            self.state.check()?;
        }
        use wgpu::CurrentSurfaceTexture as Frame;
        let frame = match window.surface.get_current_texture() {
            Frame::Success(f) | Frame::Suboptimal(f) => f,
            Frame::Outdated => {
                window.config.width = 0;
                return Ok(false);
            }
            Frame::Occluded => return Ok(false),
            Frame::Timeout => return Err(self.state.fail("surface acquisition timed out")),
            Frame::Lost | Frame::Validation => {
                return Err(self.state.fail("timeline surface failed"));
            }
        };
        let view = frame.texture.create_view(&wgpu::TextureViewDescriptor {
            format: Some(self.format),
            ..Default::default()
        });
        let encoder = self.encode(&view, w, h, quads, dirty_from);
        self.queue.submit([encoder.finish()]);
        self.queue.present(frame);
        self.device
            .poll(wgpu::PollType::Poll)
            .map_err(|e| self.state.fail(e.to_string()))?;
        self.state.check()?;
        Ok(true)
    }

    /// Re-render the exact instance buffer into a readable sibling target.
    /// No swapchain COPY_SRC capability (or desktop capture) is assumed.
    pub fn snapshot(&mut self, w: u32, h: u32, quads: &[Quad]) -> Result<Vec<u8>, String> {
        self.check(w, h, quads)?;
        let size = wgpu::Extent3d {
            width: w,
            height: h,
            depth_or_array_layers: 1,
        };
        let texture = self.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("timeline probe"),
            size,
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: self.format,
            usage: T::RENDER_ATTACHMENT | T::COPY_SRC,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        let view = texture.create_view(&Default::default());
        let mut encoder = self.encode(&view, w, h, quads, 0);
        let stride = (w * 4).next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
        let pixels = buffer(
            &self.device,
            stride as u64 * h as u64,
            B::MAP_READ | B::COPY_DST,
        );
        encoder.copy_texture_to_buffer(
            texture.as_image_copy(),
            wgpu::TexelCopyBufferInfo {
                buffer: &pixels,
                layout: wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(stride),
                    rows_per_image: None,
                },
            },
            size,
        );
        self.queue.submit([encoder.finish()]);
        let (tx, rx) = mpsc::sync_channel(1);
        pixels.slice(..).map_async(wgpu::MapMode::Read, move |r| {
            let _ = tx.send(r);
        });
        self.wait()?;
        rx.recv_timeout(POLL_LIMIT)
            .map_err(|e| self.state.fail(e.to_string()))?
            .map_err(|e| self.state.fail(e.to_string()))?;
        let mut rgba = Vec::with_capacity((w * h * 4) as usize);
        {
            let data = pixels
                .slice(..)
                .get_mapped_range()
                .map_err(|e| self.state.fail(e.to_string()))?;
            for line in data.chunks_exact(stride as usize) {
                rgba.extend_from_slice(&line[..(4 * w) as usize]);
            }
        }
        pixels.unmap();
        if self.format == wgpu::TextureFormat::Bgra8Unorm {
            for p in rgba.as_chunks_mut::<4>().0 {
                p.swap(0, 2);
            }
        }
        Ok(rgba)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn first_device_error_is_permanent() {
        let state = DeviceState::default();
        assert!(state.check().is_ok());
        state.fail("driver lost");
        assert_eq!(state.fail("poll limit"), "driver lost");
        assert_eq!(state.check(), Err("driver lost".into()));
    }

    #[test]
    fn invalid_hwnd_is_refused_before_configuration() {
        assert!(Gpu::new(Some(0)).is_err());
    }
}
