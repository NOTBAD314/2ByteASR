//! DX12 surface presenter and explicit, on-demand readback. No Python pixel
//! traffic or CPU mapping on the shared-texture presentation path.
#[cfg(windows)]
mod lease;
mod texture;
use crate::decoder::{Frame, GpuDevice, Pixels};
#[cfg(windows)]
pub use lease::{FrameLease, SharedPlanes};
use std::collections::BTreeMap;
use std::sync::{Arc, OnceLock, mpsc};
use std::time::Duration;
use texture::{Picture, image};
use wgpu::TextureFormat;

const FORMAT: TextureFormat = TextureFormat::Bgra8Unorm;
const TIMEOUT: Duration = Duration::from_millis(1100);

#[derive(Default)]
struct DeviceState(Arc<OnceLock<String>>);
impl DeviceState {
    fn fail(&self, why: String) -> String {
        self.0.get_or_init(|| why).clone()
    }
    fn check(&self) -> Result<(), String> {
        self.0.get().map_or(Ok(()), |err| Err(err.clone()))
    }
}

/// Premultiplied BGRA, in normalised picture coordinates. The canvas owns the
/// input bytes until upload. A GPU producer can bind an existing BGRA view.
pub struct Overlay {
    pub size: (u32, u32),
    pub rect: [f32; 4],
    pub pixels: Vec<u8>,
}
struct Layer {
    bind: wgpu::BindGroup,
    rect: [f32; 4],
}

pub struct Grab {
    pub width: u32,
    pub height: u32,
    pub bgra: Vec<u8>,
}

struct Window {
    surface: wgpu::Surface<'static>,
    config: wgpu::SurfaceConfiguration,
}

pub struct Presenter {
    pub(crate) renderer: Option<Box<dyn crate::frame_ir::FrameRenderer>>,
    pub(crate) render_warning: Option<String>,
    window: Option<Window>,
    headless: Option<wgpu::Texture>,
    pictures: Vec<Picture>,
    composed: Option<wgpu::BindGroup>,
    layers: BTreeMap<i32, Layer>,
    video: wgpu::RenderPipeline,
    normal: wgpu::Buffer,
    overlay: wgpu::RenderPipeline,
    matrices: BTreeMap<(u32, u32, u32, u32), [wgpu::Buffer; 4]>,
    sampler: wgpu::Sampler,
    device: wgpu::Device,
    queue: wgpu::Queue,
    adapter: wgpu::Adapter,
    instance: wgpu::Instance,
    state: Arc<DeviceState>,
    last_size: (u32, u32),
    pub name: String,
}

fn pipeline(
    device: &wgpu::Device,
    shader: &wgpu::ShaderModule,
    entry: &str,
    blend: Option<wgpu::BlendState>,
) -> wgpu::RenderPipeline {
    device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
        label: Some(entry),
        layout: None,
        vertex: wgpu::VertexState {
            module: shader,
            entry_point: Some("vs"),
            compilation_options: Default::default(),
            buffers: &[],
        },
        primitive: Default::default(),
        depth_stencil: None,
        multisample: Default::default(),
        fragment: Some(wgpu::FragmentState {
            module: shader,
            entry_point: Some(entry),
            compilation_options: Default::default(),
            targets: &[Some(wgpu::ColorTargetState {
                format: FORMAT,
                blend,
                write_mask: wgpu::ColorWrites::ALL,
            })],
        }),
        multiview_mask: None,
        cache: None,
    })
}

impl Presenter {
    pub fn new() -> Result<Self, String> {
        let mut desc = wgpu::InstanceDescriptor::new_without_display_handle();
        desc.backends = if cfg!(windows) {
            wgpu::Backends::DX12
        } else {
            wgpu::Backends::PRIMARY
        };
        let instance = wgpu::Instance::new(desc);
        let adapter = pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
            power_preference: wgpu::PowerPreference::HighPerformance,
            ..Default::default()
        }))
        .map_err(|e| e.to_string())?;
        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("tb_playback"),
            required_features: adapter.features() & wgpu::Features::TEXTURE_FORMAT_NV12,
            ..Default::default()
        }))
        .map_err(|e| e.to_string())?;
        let state = Arc::new(DeviceState::default());
        let error = state.clone();
        device.on_uncaptured_error(Arc::new(move |e| {
            error.fail(format!("wgpu: {e}"));
        }));
        let lost = state.clone();
        device.set_device_lost_callback(move |reason, msg| {
            if !matches!(reason, wgpu::DeviceLostReason::Destroyed) {
                lost.fail(format!("lost device: {msg}"));
            }
        });
        Self::assemble(instance, adapter, device, queue, state)
    }

    /// Use the owner's device, queue and error latch. Never install callbacks
    /// over the owner's device-lost handler or open another graphics device.
    pub fn from_shared_device(
        instance: &wgpu::Instance,
        adapter: &wgpu::Adapter,
        device: &wgpu::Device,
        queue: &wgpu::Queue,
        failure: Arc<OnceLock<String>>,
    ) -> Result<Self, String> {
        Self::assemble(
            instance.clone(),
            adapter.clone(),
            device.clone(),
            queue.clone(),
            Arc::new(DeviceState(failure)),
        )
    }

    fn assemble(
        instance: wgpu::Instance,
        adapter: wgpu::Adapter,
        device: wgpu::Device,
        queue: wgpu::Queue,
        state: Arc<DeviceState>,
    ) -> Result<Self, String> {
        state.check()?;
        #[cfg(windows)]
        {
            use wgpu::wgc::resource::ParentDevice;
            queue
                .as_core()
                .ok_or("not a native queue")?
                .same_device(device.as_core().as_deref().ok_or("not a native device")?)
                .map_err(|e| format!("foreign playback queue: {e}"))?;
        }
        let info = adapter.get_info();
        let name = format!("{:?} {}", info.backend, info.name);
        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("NV12 and overlays"),
            source: wgpu::ShaderSource::Wgsl(include_str!("video.wgsl").into()),
        });
        let video = pipeline(
            &device,
            &shader,
            "video",
            Some(wgpu::BlendState::PREMULTIPLIED_ALPHA_BLENDING),
        );
        let normal = texture::style_buffer(&device, &crate::paint::Style::default(), 0);
        let overlay = pipeline(
            &device,
            &shader,
            "overlay",
            Some(wgpu::BlendState::PREMULTIPLIED_ALPHA_BLENDING),
        );
        let matrices = BTreeMap::new();
        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            ..Default::default()
        });
        state.check()?;
        Ok(Self {
            renderer: None,
            render_warning: None,
            window: None,
            headless: None,
            pictures: vec![],
            composed: None,
            layers: BTreeMap::new(),
            video,
            normal,
            overlay,
            matrices,
            sampler,
            device,
            queue,
            adapter,
            instance,
            state,
            name,
            last_size: (1, 1),
        })
    }

    pub fn output_size(&self) -> (u32, u32) {
        self.last_size
    }

    pub fn clear_scene(&mut self) -> Result<(), String> {
        self.composed = None;
        if let Some(renderer) = &mut self.renderer {
            renderer.clear();
        }
        self.pictures.clear();
        self.layers.clear();
        self.headless = None;
        self.last_size = (1, 1);
        // Complete the last texture drop callbacks before the MF reader
        // holding that decoder pool leaves its apartment.
        self.device
            .poll(wgpu::PollType::Wait {
                submission_index: None,
                timeout: Some(TIMEOUT),
            })
            .map_err(|e| self.state.fail(format!("surface retirement: {e}")))?;
        self.state.check()
    }

    pub fn decode_device(&self) -> GpuDevice {
        #[cfg(windows)]
        if self
            .device
            .features()
            .contains(wgpu::Features::TEXTURE_FORMAT_NV12)
        {
            // SAFETY: clone the reference-counted native device, no raw
            // resources are released or modified through the wgpu guard.
            return unsafe {
                self.device
                    .as_hal::<wgpu::hal::api::Dx12>()
                    .map(|d| d.raw_device().clone())
            };
        }
        None
    }

    fn check_size(&self, (w, h): (u32, u32)) -> Result<(), String> {
        self.state.check()?;
        let max = self.device.limits().max_texture_dimension_2d;
        if w == 0 || h == 0 || w.max(h) > max {
            return Err(format!("invalid surface {w} x {h}"));
        }
        Ok(())
    }

    /// # Safety
    /// The UI owns this HWND, keeps it alive until the surface is detached or
    /// the presenter is joined and passes physical pixel sizes.
    pub unsafe fn attach(&mut self, hwnd: isize, size: (u32, u32)) -> Result<(), String> {
        use raw_window_handle::{
            RawDisplayHandle, RawWindowHandle, Win32WindowHandle, WindowsDisplayHandle,
        };
        use std::num::NonZeroIsize;
        self.state.check()?;
        self.window = None;
        if hwnd == 0 {
            return Ok(());
        }
        if !cfg!(windows) {
            return Err("native HWND presentation requires Windows".into());
        }
        self.check_size(size)?;
        let handle = Win32WindowHandle::new(NonZeroIsize::new(hwnd).ok_or("missing HWND")?);
        // SAFETY: the owning Qt canvas releases this surface before destruction.
        let surface = unsafe {
            self.instance
                .create_surface_unsafe(wgpu::SurfaceTargetUnsafe::RawHandle {
                    raw_display_handle: Some(
                        RawDisplayHandle::Windows(WindowsDisplayHandle::new()),
                    ),
                    raw_window_handle: RawWindowHandle::Win32(handle),
                })
        }
        .map_err(|e| e.to_string())?;
        let caps = surface.get_capabilities(&self.adapter);
        if !caps.formats.contains(&FORMAT) {
            return Err("window has no display-referred BGRA surface".into());
        }
        let mut config = surface
            .get_default_config(&self.adapter, size.0, size.1)
            .ok_or("no swap chain")?;
        config.format = FORMAT;
        config.present_mode = wgpu::PresentMode::AutoVsync;
        config.desired_maximum_frame_latency = 2;
        surface.configure(&self.device, &config);
        self.state.check()?;
        self.window = Some(Window { surface, config });
        self.headless = None;
        Ok(())
    }

    pub fn resize(&mut self, size: (u32, u32)) -> Result<(), String> {
        self.check_size(size)?;
        if let Some(w) = self.window.as_mut()
            && (w.config.width, w.config.height) != size
        {
            (w.config.width, w.config.height) = size;
            w.surface.configure(&self.device, &w.config);
        }
        self.state.check()
    }

    pub fn set_overlay(&mut self, id: i32, overlay: Option<Overlay>) -> Result<(), String> {
        if let Some(Overlay { size, rect, pixels }) = overlay {
            self.check_size(size)?;
            if pixels.len() != size.0 as usize * size.1 as usize * 4 {
                return Err("wrong overlay byte length".into());
            }
            let view = self.upload(size, FORMAT, size.0 * 4, &pixels);
            // Queue writes must not accumulate while the window is occluded.
            self.queue
                .submit([])
                .ok_or_else(|| self.state.fail("overlay upload rejected".into()))?;
            self.bind_overlay(id, &view, rect)
        } else {
            self.layers.remove(&id);
            Ok(())
        }
    }

    /// Extension point for a RenderFrameIR producer using the same wgpu device,
    /// queue and display-referred, premultiplied BGRA contract.
    pub fn bind_overlay(
        &mut self,
        id: i32,
        view: &wgpu::TextureView,
        rect: [f32; 4],
    ) -> Result<(), String> {
        let [x, y, w, h] = rect;
        if !rect.iter().all(|v| v.is_finite())
            || x < 0.
            || y < 0.
            || w <= 0.
            || h <= 0.
            || x + w > 1.00001
            || y + h > 1.00001
        {
            return Err("invalid normalised overlay rectangle".into());
        }
        let bind = self.overlay_group(view);
        self.state.check()?;
        self.layers.insert(id, Layer { bind, rect });
        Ok(())
    }

    fn overlay_group(&self, view: &wgpu::TextureView) -> wgpu::BindGroup {
        self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("overlay"),
            layout: &self.overlay.get_bind_group_layout(0),
            entries: &[
                wgpu::BindGroupEntry {
                    binding: 4,
                    resource: wgpu::BindingResource::TextureView(view),
                },
                wgpu::BindGroupEntry {
                    binding: 2,
                    resource: wgpu::BindingResource::Sampler(&self.sampler),
                },
            ],
        })
    }

    fn draw(
        &self,
        encoder: &mut wgpu::CommandEncoder,
        view: &wgpu::TextureView,
        size: (u32, u32),
        pictures: &[Picture],
        composed: Option<&wgpu::BindGroup>,
        base: (u32, u32),
        overlay: bool,
    ) {
        let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
            label: Some("present"),
            color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                view,
                depth_slice: None,
                resolve_target: None,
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
        let viewport = |(w, h): (u32, u32)| {
            let scale = (size.0 as f32 / w as f32).min(size.1 as f32 / h as f32);
            let (ww, hh) = (
                (w as f32 * scale).min(size.0 as f32),
                (h as f32 * scale).min(size.1 as f32),
            );
            (
                (size.0 as f32 - ww) * 0.5,
                (size.1 as f32 - hh) * 0.5,
                ww,
                hh,
            )
        };
        let (x, y, w, h) = viewport(base);
        pass.set_viewport(x, y, w, h, 0., 1.);
        if let Some(ready) = composed {
            pass.set_pipeline(&self.overlay);
            pass.set_bind_group(0, ready, &[]);
            pass.draw(0..3, 0..1);
        } else {
            pass.set_pipeline(&self.video);
            for picture in pictures {
                pass.set_bind_group(0, &picture.bind, &[]);
                pass.draw(0..3, 0..1);
            }
        }
        pass.set_pipeline(&self.overlay);
        for layer in self.layers.values().filter(|_| overlay) {
            let [lx, ly, lw, lh] = layer.rect;
            let (left, top) = (x + lx * w, y + ly * h);
            pass.set_viewport(
                left,
                top,
                (lw * w).min(size.0 as f32 - left),
                (lh * h).min(size.1 as f32 - top),
                0.,
                1.,
            );
            pass.set_bind_group(0, &layer.bind, &[]);
            pass.draw(0..3, 0..1);
        }
        drop(pass);
        // Return D3D11-owned resources to COMMON before releasing the lease.
        encoder.transition_resources(
            std::iter::empty(),
            pictures
                .iter()
                .filter_map(|p| p.shared.as_ref())
                .map(|texture| wgpu::TextureTransition {
                    texture,
                    selector: None,
                    state: wgpu::TextureUses::PRESENT,
                }),
        );
    }

    fn output(&self, size: (u32, u32)) -> wgpu::Texture {
        self.device.create_texture(&image(
            size,
            FORMAT,
            wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
        ))
    }

    /// A superseded decode is never submitted. Report PTS only after present,
    /// even for the first picture following an out-of-date window surface.
    pub fn show(
        &mut self,
        frames: &[Arc<Frame>],
        valid: impl Fn() -> bool,
    ) -> Result<bool, String> {
        self.show_styled(frames, &[], valid)
    }
    pub fn show_styled(
        &mut self,
        frames: &[Arc<Frame>],
        styles: &[&crate::paint::Style],
        valid: impl Fn() -> bool,
    ) -> Result<bool, String> {
        self.render(frames, styles, crate::frame_ir::Stamp::default(), valid)
    }

    pub(crate) fn render(
        &mut self,
        frames: &[Arc<Frame>],
        styles: &[&crate::paint::Style],
        stamp: crate::frame_ir::Stamp<'_>,
        valid: impl Fn() -> bool,
    ) -> Result<bool, String> {
        self.state.check()?;
        if !valid() {
            return Ok(false);
        }
        let owner = self.renderer.as_ref().and_then(|r| r.canvas());
        if owner.is_some()
            && (frames.len() != stamp.sources.len()
                || styles.iter().any(|s| s.protected || !s.covers.is_empty())
                || frames.iter().any(|f| matches!(&f.pixels, Pixels::Nv12(_))))
        {
            return Err("shared compositor requires complete unprotected GPU layers".into());
        }
        let base = owner.unwrap_or_else(|| {
            frames
                .first()
                .map_or(self.last_size, |f| (f.width, f.height))
        });
        self.check_size(base)?;
        let mut back = None;
        let (view, size) = if let Some(w) = self.window.as_ref() {
            use wgpu::CurrentSurfaceTexture as Status;
            let buffer = match w.surface.get_current_texture() {
                Status::Success(b) | Status::Suboptimal(b) => b,
                Status::Timeout | Status::Occluded => return Ok(false),
                Status::Outdated => {
                    w.surface.configure(&self.device, &w.config);
                    return Ok(false);
                }
                _ => {
                    return Err(self
                        .state
                        .fail("window surface lost or rejected a frame".into()));
                }
            };
            let view = buffer.texture.create_view(&Default::default());
            back = Some(buffer);
            (view, (w.config.width, w.config.height))
        } else {
            if self
                .headless
                .as_ref()
                .is_none_or(|t| (t.width(), t.height()) != base)
            {
                self.headless = Some(self.output(base));
            }
            (
                self.headless
                    .as_ref()
                    .unwrap()
                    .create_view(&Default::default()),
                base,
            )
        };
        let mut composed = None;
        let pictures = frames
            .iter()
            .enumerate()
            .map(|(i, f)| self.bind(f, stamp.epoch, stamp.generation, styles.get(i).copied()))
            .collect::<Result<Vec<_>, _>>();
        if !valid() {
            return Ok(false);
        }
        let pictures = pictures?;
        let mut encoder = self.device.create_command_encoder(&Default::default());
        self.render_warning = None;
        if let Some(renderer) = self.renderer.as_mut()
            && (owner.is_some() || !frames.is_empty())
            && frames.len() == stamp.sources.len()
            && !styles.iter().any(|s| s.protected || !s.covers.is_empty())
        {
            let inputs: Vec<_> = frames
                .iter()
                .zip(&pictures)
                .zip(stamp.sources)
                .map(|((frame, p), (track_id, clip_id, source_us, lookup_us))| {
                    crate::frame_ir::PlaneInput {
                        track_id,
                        clip_id,
                        source_us,
                        lookup_us,
                        pts_us: frame.pts_us,
                        gpu_copy: match &frame.pixels {
                            Pixels::Nv12(_) => None,
                            #[cfg(windows)]
                            Pixels::Shared(s) => Some(s.copied),
                        },
                        visible: (frame.width, frame.height),
                        coded: p.coded,
                        bt709: frame.bt709,
                        full_range: frame.full_range,
                        y: &p.y,
                        uv: &p.uv,
                    }
                })
                .collect();
            let image = renderer.render(crate::frame_ir::RenderFrame {
                started: stamp.started.unwrap_or_else(std::time::Instant::now),
                device: &self.device,
                encoder: &mut encoder,
                project_epoch: stamp.project,
                edit_epoch: stamp.edit,
                transport_epoch: stamp.epoch,
                frame: stamp.frame,
                project_us: stamp.project_us,
                size: base,
                inputs: &inputs,
            });
            let usable = image.and_then(|view| {
                if let Some(v) = &view {
                    let texture = v.texture();
                    if !matches!(
                        texture.format(),
                        TextureFormat::Bgra8Unorm | TextureFormat::Rgba8Unorm
                    ) || (texture.width(), texture.height()) != base
                        || texture.sample_count() != 1
                        || texture.depth_or_array_layers() != 1
                        || !texture
                            .usage()
                            .contains(wgpu::TextureUsages::TEXTURE_BINDING)
                    {
                        return Err("incompatible compositor output".into());
                    }
                    #[cfg(windows)]
                    {
                        use wgpu::wgc::resource::ParentDevice;
                        texture
                            .as_core()
                            .ok_or("non-native output")?
                            .same_device(
                                self.device
                                    .as_core()
                                    .as_deref()
                                    .ok_or("non-native device")?,
                            )
                            .map_err(|e| format!("foreign compositor session: {e}"))?;
                    }
                    #[cfg(windows)]
                    if let Some(device) = self.decode_device() {
                        // SAFETY: inspect ownership only, within the HAL borrow.
                        unsafe {
                            let raw = texture
                                .as_hal::<wgpu::hal::api::Dx12>()
                                .ok_or("non-DX12 output")?;
                            let mut owner = None;
                            raw.raw_resource()
                                .GetDevice::<windows::Win32::Graphics::Direct3D12::ID3D12Device>(
                                    &mut owner,
                                )
                                .map_err(|e| e.to_string())?;
                            if owner.as_ref() != Some(&device) {
                                return Err("foreign compositor device".into());
                            }
                        }
                    }
                }
                Ok(view)
            });
            match usable {
                Ok(Some(image)) => composed = Some(self.overlay_group(&image)),
                Ok(None) if owner.is_some() => {
                    return Err("shared compositor declined an owned frame".into());
                }
                Err(error) if owner.is_some() => return Err(error),
                Ok(None) => {}
                Err(error) => {
                    // Discard the incomplete external command list. A real
                    // device loss is still fatal, checked after the local draw.
                    self.render_warning = Some(format!("external compositor: {error}"));
                    encoder = self.device.create_command_encoder(&Default::default());
                }
            }
        }
        let submitting = std::time::Instant::now();
        self.draw(
            &mut encoder,
            &view,
            size,
            &pictures,
            composed.as_ref(),
            base,
            true,
        );
        self.state.check()?;
        if !valid() {
            if let Some(r) = self.renderer.as_mut() {
                r.discarded();
            }
            self.queue.submit([]);
            return Ok(false);
        }
        self.queue
            .submit([encoder.finish()])
            .ok_or_else(|| self.state.fail("presentation rejected".into()))?;
        if !valid() {
            // Work is already in flight, but this epoch is no longer visible.
            if let Some(r) = self.renderer.as_mut() {
                r.discarded();
            }
            return Ok(false);
        }
        if let Some(buffer) = back {
            self.queue.present(buffer);
        }
        self.state.check()?;
        if let Some(r) = self.renderer.as_mut() {
            r.submitted(self.window.is_some(), submitting.elapsed());
        }
        // A composed frame is the sole source for later diagnostic grabs.
        // No extra lease on an MF decoder slice is needed after submission.
        self.pictures = if composed.is_some() {
            Vec::new()
        } else {
            pictures
        };
        self.composed = composed;
        self.last_size = base;
        Ok(true)
    }

    /// Reuse the exact bound textures and draw path for readback at source
    /// resolution. The interactive path does not require a swapchain copy.
    pub fn grab(&self) -> Result<Grab, String> {
        self.readback(false)
    }
    pub fn readback(&self, video_only: bool) -> Result<Grab, String> {
        self.state.check()?;
        let (w, h) = self.last_size;
        let target = self.output(self.last_size);
        let view = target.create_view(&Default::default());
        let stride = (4 * w).next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
        let buffer = self.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("grab"),
            size: u64::from(stride) * u64::from(h),
            usage: wgpu::BufferUsages::MAP_READ | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let mut encoder = self.device.create_command_encoder(&Default::default());
        let clean = if video_only && let Some(renderer) = &self.renderer {
            renderer
                .clean_view(&mut encoder)?
                .map(|v| self.overlay_group(&v))
        } else {
            None
        };
        self.draw(
            &mut encoder,
            &view,
            self.last_size,
            &self.pictures,
            clean.as_ref().or(self.composed.as_ref()),
            self.last_size,
            !video_only,
        );
        encoder.copy_texture_to_buffer(
            target.as_image_copy(),
            wgpu::TexelCopyBufferInfo {
                buffer: &buffer,
                layout: wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(stride),
                    rows_per_image: Some(h),
                },
            },
            target.size(),
        );
        let index = self
            .queue
            .submit([encoder.finish()])
            .ok_or_else(|| self.state.fail("readback submission failed".into()))?;
        let (tx, rx) = mpsc::sync_channel(1);
        buffer.slice(..).map_async(wgpu::MapMode::Read, move |res| {
            let _ = tx.try_send(res);
        });
        self.device
            .poll(wgpu::PollType::Wait {
                submission_index: Some(index),
                timeout: Some(TIMEOUT),
            })
            .map_err(|e| self.state.fail(format!("GPU timeout: {e}")))?;
        rx.recv_timeout(Duration::from_millis(150))
            .map_err(|_| self.state.fail("readback timeout".into()))?
            .map_err(|e| self.state.fail(e.to_string()))?;
        let mut bgra = Vec::with_capacity((w * h * 4) as usize);
        {
            let map = buffer
                .slice(..)
                .get_mapped_range()
                .map_err(|e| e.to_string())?;
            for row in map.chunks_exact(stride as usize) {
                bgra.extend_from_slice(&row[..4 * w as usize]);
            }
        }
        buffer.unmap();
        self.state.check()?;
        Ok(Grab {
            width: w,
            height: h,
            bgra,
        })
    }
}

#[cfg(test)]
mod tests;
