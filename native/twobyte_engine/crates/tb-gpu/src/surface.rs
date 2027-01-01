//! Showing the rendered frame in a window the application owns.

use std::ffi::c_void;
use std::num::NonZeroIsize;
use std::ptr::NonNull;

use wgpu::rwh;

use crate::renderer::Renderer;
use crate::{GpuContext, GpuError};

/// A native window to draw into, as the handles the toolkit gives out.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NativeWindow {
    /// Windows: an `HWND`.
    Win32 { hwnd: isize },
    /// macOS: a pointer to an `NSView`.
    AppKit { ns_view: usize },
    /// Linux under X11: the window id and the `Display*`.
    Xlib { window: u64, display: usize },
    /// Linux under Wayland: the `wl_surface*` and the `wl_display*`.
    Wayland { surface: usize, display: usize },
}

/// What happened to a frame handed to [`WindowSurface::present`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PresentOutcome {
    Shown,
    /// The window is hidden, minimised or mid-resize; the frame was dropped
    /// and the next one will be shown.
    Skipped,
}

/// A window the engine can present frames to.
pub struct WindowSurface {
    surface: wgpu::Surface<'static>,
    config: wgpu::SurfaceConfiguration,
    blit: wgpu::RenderPipeline,
}

fn pointer(address: usize, what: &str) -> Result<NonNull<c_void>, GpuError> {
    NonNull::new(address as *mut c_void).ok_or_else(|| GpuError::Surface(format!("{what} is null")))
}

/// The module a window was created by; when the window does not say, the
/// program itself. Vulkan needs one to create a surface, Direct3D does not.
#[cfg(windows)]
fn window_instance(hwnd: NonZeroIsize) -> Option<NonZeroIsize> {
    #[link(name = "user32")]
    unsafe extern "system" {
        fn GetWindowLongPtrW(hwnd: isize, index: i32) -> isize;
    }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetModuleHandleW(name: *const u16) -> isize;
    }
    const GWLP_HINSTANCE: i32 = -6;
    // SAFETY: both calls only read; an invalid window handle makes the first
    // return zero, which is handled.
    let from_window = unsafe { GetWindowLongPtrW(hwnd.get(), GWLP_HINSTANCE) };
    NonZeroIsize::new(from_window).or_else(|| NonZeroIsize::new(unsafe { GetModuleHandleW(std::ptr::null()) }))
}

#[cfg(not(windows))]
fn window_instance(_hwnd: NonZeroIsize) -> Option<NonZeroIsize> {
    None
}

impl NativeWindow {
    fn handles(self) -> Result<(rwh::RawDisplayHandle, rwh::RawWindowHandle), GpuError> {
        Ok(match self {
            Self::Win32 { hwnd } => {
                let hwnd = NonZeroIsize::new(hwnd).ok_or_else(|| GpuError::Surface("window handle is null".into()))?;
                let mut handle = rwh::Win32WindowHandle::new(hwnd);
                // Vulkan refuses a window without the module it belongs to.
                handle.hinstance = window_instance(hwnd);
                (rwh::RawDisplayHandle::Windows(rwh::WindowsDisplayHandle::new()), rwh::RawWindowHandle::Win32(handle))
            }
            Self::AppKit { ns_view } => (
                rwh::RawDisplayHandle::AppKit(rwh::AppKitDisplayHandle::new()),
                rwh::RawWindowHandle::AppKit(rwh::AppKitWindowHandle::new(pointer(ns_view, "view")?)),
            ),
            Self::Xlib { window, display } => (
                rwh::RawDisplayHandle::Xlib(rwh::XlibDisplayHandle::new(Some(pointer(display, "display")?), 0)),
                rwh::RawWindowHandle::Xlib(rwh::XlibWindowHandle::new(window as _)),
            ),
            Self::Wayland { surface, display } => (
                rwh::RawDisplayHandle::Wayland(rwh::WaylandDisplayHandle::new(pointer(display, "display")?)),
                rwh::RawWindowHandle::Wayland(rwh::WaylandWindowHandle::new(pointer(surface, "surface")?)),
            ),
        })
    }
}

impl WindowSurface {
    /// Attaches to a window. `width` and `height` are its size in physical
    /// pixels (logical size times the screen's scale factor).
    ///
    /// # Safety
    ///
    /// The handles must belong to a live window, and the window must outlive
    /// the returned surface: drop the surface before the window is destroyed.
    pub unsafe fn new(ctx: &GpuContext, window: NativeWindow, width: u32, height: u32) -> Result<Self, GpuError> {
        ctx.check_driver()?;
        let (display, handle) = window.handles()?;
        // SAFETY: the caller guarantees the handles are valid for the life of the surface.
        let surface = unsafe {
            ctx.instance.create_surface_unsafe(wgpu::SurfaceTargetUnsafe::RawHandle {
                raw_display_handle: Some(display),
                raw_window_handle: handle,
            })
        }
        .map_err(|error| GpuError::Surface(error.to_string()))?;

        let capabilities = surface.get_capabilities(&ctx.adapter);
        let cannot_present = || {
            GpuError::Surface(format!(
                "{} ({}) cannot present to this window",
                ctx.summary().name,
                ctx.summary().backend
            ))
        };
        // The frame holds display-referred values. A format the GPU would
        // sRGB-encode on write would brighten them a second time.
        let format = capabilities
            .formats
            .iter()
            .copied()
            .find(|format| format.remove_srgb_suffix() == *format)
            .or_else(|| capabilities.formats.first().copied())
            .ok_or_else(cannot_present)?;
        let view_format = format.remove_srgb_suffix();
        let alpha_mode = if capabilities.alpha_modes.contains(&wgpu::CompositeAlphaMode::Opaque) {
            wgpu::CompositeAlphaMode::Opaque
        } else {
            wgpu::CompositeAlphaMode::Auto
        };
        let mut config = surface
            .get_default_config(&ctx.adapter, width.max(1), height.max(1))
            .ok_or_else(cannot_present)?;
        config.format = format;
        config.view_formats = if view_format == format { vec![] } else { vec![view_format] };
        config.alpha_mode = alpha_mode;
        config.present_mode = wgpu::PresentMode::AutoVsync;
        clamp_size(ctx, &mut config);
        surface.configure(&ctx.device, &config);
        // Some drivers accept everything up to here and fail to set the
        // window up; the device reports it a moment later.
        ctx.wait()?;
        ctx.check_driver()?;

        let shader = ctx.device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("blit"),
            source: wgpu::ShaderSource::Wgsl(include_str!("shaders/blit.wgsl").into()),
        });
        let layout = ctx.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("blit"),
            bind_group_layouts: &[Some(&ctx.picture_layout)],
            immediate_size: 0,
        });
        let blit = ctx.device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("blit"),
            layout: Some(&layout),
            vertex: wgpu::VertexState {
                module: &shader,
                entry_point: Some("vs_main"),
                compilation_options: Default::default(),
                buffers: &[],
            },
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: None,
            multisample: wgpu::MultisampleState::default(),
            fragment: Some(wgpu::FragmentState {
                module: &shader,
                entry_point: Some("fs_main"),
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState { format: view_format, blend: None, write_mask: wgpu::ColorWrites::ALL })],
            }),
            multiview_mask: None,
            cache: None,
        });
        ctx.check_driver()?;
        Ok(Self { surface, config, blit })
    }

    /// Size the surface is configured for, in physical pixels.
    pub fn size(&self) -> (u32, u32) {
        (self.config.width, self.config.height)
    }

    /// Follows a change of the window's size (in physical pixels).
    pub fn resize(&mut self, ctx: &GpuContext, width: u32, height: u32) -> Result<(), GpuError> {
        ctx.check_driver()?;
        let before = (self.config.width, self.config.height);
        self.config.width = width.max(1);
        self.config.height = height.max(1);
        clamp_size(ctx, &mut self.config);
        if before != (self.config.width, self.config.height) {
            self.surface.configure(&ctx.device, &self.config);
        }
        ctx.check_driver()
    }

    /// Shows the renderer's last frame, scaled to fit with black bars where
    /// the shapes differ.
    pub fn present(&mut self, ctx: &GpuContext, renderer: &Renderer) -> Result<PresentOutcome, GpuError> {
        ctx.check_driver()?;
        let targets = renderer.targets.as_ref().ok_or(GpuError::NoFrame)?;
        let frame = match self.surface.get_current_texture() {
            wgpu::CurrentSurfaceTexture::Success(frame) | wgpu::CurrentSurfaceTexture::Suboptimal(frame) => frame,
            wgpu::CurrentSurfaceTexture::Lost => {
                return Err(ctx.check_driver().err().unwrap_or_else(|| GpuError::Surface("window surface lost".into())));
            }
            wgpu::CurrentSurfaceTexture::Outdated => {
                ctx.check_driver()?;
                self.surface.configure(&ctx.device, &self.config);
                ctx.check_driver()?;
                return Ok(PresentOutcome::Skipped);
            }
            wgpu::CurrentSurfaceTexture::Timeout | wgpu::CurrentSurfaceTexture::Occluded => {
                ctx.check_driver()?;
                return Ok(PresentOutcome::Skipped);
            }
            wgpu::CurrentSurfaceTexture::Validation => {
                return Err(ctx.check_driver().err().unwrap_or_else(|| GpuError::Surface("the window refused a frame".into())));
            }
        };
        let view = frame.texture.create_view(&wgpu::TextureViewDescriptor {
            format: Some(self.config.format.remove_srgb_suffix()),
            ..Default::default()
        });

        let (x, y, width, height) = fit(targets.width, targets.height, self.config.width, self.config.height);
        let mut encoder = ctx.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("present") });
        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("present"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
            pass.set_viewport(x, y, width, height, 0.0, 1.0);
            pass.set_pipeline(&self.blit);
            pass.set_bind_group(0, &targets.frame_bind, &[]);
            pass.draw(0..3, 0..1);
        }
        ctx.queue.submit([encoder.finish()]);
        ctx.queue.present(frame);
        ctx.check_driver()?;
        Ok(PresentOutcome::Shown)
    }
}

fn clamp_size(ctx: &GpuContext, config: &mut wgpu::SurfaceConfiguration) {
    let limit = ctx.max_texture_side();
    config.width = config.width.clamp(1, limit);
    config.height = config.height.clamp(1, limit);
}

/// The largest rectangle of the frame's shape that fits in the window, centred.
fn fit(frame_width: u32, frame_height: u32, window_width: u32, window_height: u32) -> (f32, f32, f32, f32) {
    let (fw, fh, ww, wh) = (frame_width as f64, frame_height as f64, window_width as f64, window_height as f64);
    // Whichever side is the tighter one is filled exactly.
    let (width, height) = if ww * fh <= wh * fw { (ww, ww * fh / fw) } else { (wh * fw / fh, wh) };
    let (width, height) = (width.clamp(1.0, ww.max(1.0)), height.clamp(1.0, wh.max(1.0)));
    (((ww - width) / 2.0) as f32, ((wh - height) / 2.0) as f32, width as f32, height as f32)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_frame_is_letterboxed_into_a_window_of_another_shape() {
        assert_eq!(fit(1920, 1080, 1920, 1080), (0.0, 0.0, 1920.0, 1080.0));
        assert_eq!(fit(1920, 1080, 960, 540), (0.0, 0.0, 960.0, 540.0));
        // A square window: bars above and below.
        assert_eq!(fit(1920, 1080, 1000, 1000), (0.0, 218.75, 1000.0, 562.5));
        // A wide window: bars left and right.
        assert_eq!(fit(1000, 1000, 3000, 1000), (1000.0, 0.0, 1000.0, 1000.0));
        // A tiny window still gets a visible rectangle inside its bounds.
        let (x, y, width, height) = fit(1920, 1080, 1, 1);
        assert!(x >= 0.0 && y >= 0.0 && width >= 1.0 && height >= 1.0 && x + width <= 1.0 + 1e-3);
    }

    #[test]
    fn null_handles_are_refused() {
        assert!(NativeWindow::Win32 { hwnd: 0 }.handles().is_err());
        assert!(NativeWindow::AppKit { ns_view: 0 }.handles().is_err());
        assert!(NativeWindow::Xlib { window: 5, display: 0 }.handles().is_err());
        assert!(NativeWindow::Wayland { surface: 0, display: 8 }.handles().is_err());
        assert!(NativeWindow::Win32 { hwnd: 0x1234 }.handles().is_ok());
    }
}
