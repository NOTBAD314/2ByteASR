//! The Python module `twobyte_gpu`.
//!
//! This is the whole surface between the application and the engine. Scenes
//! cross as JSON text, pixels cross through the buffer protocol, and every
//! failure comes back as `twobyte_gpu.EngineError` with a message for the log.
//! The exceptions need no graphics card: `render_shapes` (shape layers, crate `tb-vector`) and the
//! text functions (text layers and fonts, crate `tb-text`) raise `ValueError` for a frame, size or
//! font they cannot use. So do the paint layers' (crate `tb-paint`), in `paint.rs`.
//!
//! Calls that wait for the graphics card release the interpreter lock, so a
//! worker thread can render while the Qt thread keeps running.

mod paint;

use std::collections::HashMap;
use std::sync::Mutex;

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use pyo3::sync::MutexExt;
use pyo3::types::{PyBytes, PyDict};

use tb_geom::rotation;
use tb_geom::{Quat, Vec3};
use tb_gpu::{
    ContextOptions, GpuContext, GpuError, NativeWindow, PixelFormat, PresentOutcome, RenderOptions, Renderer,
    TexturePool, Upload, WindowSurface,
};
use tb_gpu::readback::ReadbackRing;
use tb_gpu::yuv::{YuvConverter, YuvLayout};
use tb_scene::{ColorSpec, CompScene, RenderFrameIR, RunKind};

pyo3::create_exception!(twobyte_gpu, EngineError, PyRuntimeError, "The compositing engine could not do what was asked.");

fn failure(error: impl std::fmt::Display) -> PyErr {
    EngineError::new_err(error.to_string())
}

struct Inner {
    ctx: GpuContext,
    pool: TexturePool,
    renderer: Renderer,
    readback: ReadbackRing,
    yuv: Option<YuvConverter>,
    surfaces: HashMap<u64, WindowSurface>,
    next_surface: u64,
    /// Reused between reads so a frame is not allocated every time.
    frame: Vec<u8>,
    /// Set when a call panicked; see [`Engine::with`].
    broken: Option<String>,
}

/// One graphics device with its pictures, its renderer and its windows.
///
/// Methods may be called from any thread; they take turns.
#[pyclass(module = "twobyte_gpu")]
struct Engine {
    inner: Mutex<Inner>,
    draining: Mutex<()>,
}

impl Engine {
    /// Runs one engine call. Whatever goes wrong inside, including a panic in
    /// the graphics library, comes out as `EngineError`: the application must
    /// be able to log it and fall back, never be taken down by it.
    fn with<T>(&self, work: impl FnOnce(&mut Inner) -> Result<T, GpuError>) -> PyResult<T> {
        let mut inner = self.inner.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some(reason) = &inner.broken {
            return Err(failure(format!("the engine stopped after an internal failure: {reason}")));
        }
        match std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| work(&mut inner))) {
            Ok(result) => result.map_err(failure),
            Err(payload) => {
                let reason = payload
                    .downcast_ref::<String>()
                    .cloned()
                    .or_else(|| payload.downcast_ref::<&str>().map(|text| text.to_string()))
                    .unwrap_or_else(|| "unknown".into());
                let reason = reason.lines().filter(|line| !line.trim().is_empty()).collect::<Vec<_>>().join(" ");
                // Its state can no longer be trusted; every later call says so.
                inner.broken = Some(reason.clone());
                Err(failure(format!("the graphics library failed internally: {reason}")))
            }
        }
    }
}

/// A 64-bit hash of pixel bytes, for callers that do not have one of their own.
fn content_hash(bytes: &[u8]) -> u64 {
    const K: u64 = 0x9E37_79B9_7F4A_7C15;
    let mut hash = (bytes.len() as u64).wrapping_mul(K);
    let mut chunks = bytes.chunks_exact(8);
    for chunk in &mut chunks {
        let word = u64::from_le_bytes(chunk.try_into().expect("eight bytes"));
        hash = (hash ^ word).wrapping_mul(K).rotate_left(29);
    }
    for &byte in chunks.remainder() {
        hash = (hash ^ byte as u64).wrapping_mul(K).rotate_left(29);
    }
    hash ^ (hash >> 32)
}

fn parse_scene(scene_json: &str) -> Result<CompScene, GpuError> {
    CompScene::from_json(scene_json).map_err(GpuError::Scene)
}

fn yuv_layout(name: &str) -> PyResult<YuvLayout> {
    match name {
        "nv12" => Ok(YuvLayout::Nv12),
        "yuv420p" => Ok(YuvLayout::Yuv420p),
        _ => Err(failure("expected nv12 or yuv420p")),
    }
}

fn converter<'a>(ctx: &GpuContext, slot: &'a mut Option<YuvConverter>) -> Result<&'a mut YuvConverter, GpuError> {
    if slot.is_none() {
        *slot = Some(YuvConverter::new(ctx)?);
    }
    Ok(slot.as_mut().expect("created above"))
}

impl Inner {
    fn compose(&mut self, json: &str) -> Result<ColorSpec, GpuError> {
        let frame = RenderFrameIR::from_json(json)?;
        self.renderer.render_frame(&self.ctx, &mut self.pool, &frame)?;
        Ok(frame.color)
    }
}

#[pymethods]
impl Engine {
    /// Opens the graphics device.
    ///
    /// force_software: use the software rasteriser even if a graphics card is present.
    /// low_power: prefer the integrated adapter on machines with two.
    /// adapter_name: use the first adapter whose name contains this text.
    /// texture_budget_bytes: memory the layer pictures may take before the
    ///     ones used longest ago are dropped.
    #[new]
    #[pyo3(signature = (*, force_software=false, low_power=false, adapter_name=None, texture_budget_bytes=536_870_912))]
    fn new(
        py: Python<'_>,
        force_software: bool,
        low_power: bool,
        adapter_name: Option<String>,
        texture_budget_bytes: u64,
    ) -> PyResult<Self> {
        let inner = py
            .detach(|| {
                std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    let ctx = GpuContext::new(ContextOptions { force_software, low_power, adapter_name })?;
                    let renderer = Renderer::new(&ctx);
                    Ok::<_, GpuError>(Inner {
                        ctx,
                        pool: TexturePool::new(texture_budget_bytes),
                        renderer,
                        readback: ReadbackRing::default(),
                        yuv: None,
                        surfaces: HashMap::new(),
                        next_surface: 1,
                        frame: Vec::new(),
                        broken: None,
                    })
                }))
                .unwrap_or_else(|_| Err(GpuError::Device("the graphics library failed while opening the adapter".into())))
            })
            .map_err(failure)?;
        Ok(Self { inner: Mutex::new(inner), draining: Mutex::new(()) })
    }

    /// What was opened: name, backend, device_type, driver, max_texture_side.
    fn adapter<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let summary = self.with(|inner| Ok(inner.ctx.summary().clone()))?;
        summary_dict(py, &summary)
    }

    /// Stores a picture under `key`. Returns True if pixels were sent to the
    /// graphics card and False if the same content was already there.
    ///
    /// pixels: any contiguous bytes-like object of width * height * 4 bytes,
    ///     premultiplied, rows top to bottom.
    /// pixel_format: "bgra" (Qt's Format_ARGB32_Premultiplied) or "rgba".
    /// content_hash: an integer identifying the content; computed from the
    ///     pixels when omitted. Pass your own to avoid touching every byte.
    #[pyo3(signature = (key, width, height, pixels, *, pixel_format="bgra", content_hash=None))]
    fn upload(
        &self,
        py: Python<'_>,
        key: &str,
        width: u32,
        height: u32,
        pixels: &Bound<'_, PyAny>,
        pixel_format: &str,
        content_hash: Option<u64>,
    ) -> PyResult<bool> {
        let format = match pixel_format {
            "bgra" => PixelFormat::Bgra8Premultiplied,
            "rgba" => PixelFormat::Rgba8Premultiplied,
            other => return Err(failure(format!("pixel_format must be \"bgra\" or \"rgba\", not {other:?}"))),
        };
        let buffer = PyBuffer::<u8>::get(pixels)?;
        if !buffer.is_c_contiguous() {
            return Err(failure("pixels must be one contiguous block of bytes"));
        }
        let length = buffer.len_bytes();
        if let Some(hash) = content_hash {
            if py.detach(|| self.with(|inner| Ok(inner.pool.reuse(key, hash, width, height, format, length))))? {
                return Ok(false);
            }
        }
        // Only Python bytes have intrinsically immutable backing memory. Even a read-only
        // memoryview can alias a writable exporter, so freeze other buffers before detaching.
        let send = |data: &[u8]| {
            py.detach(|| {
                let hash = content_hash.unwrap_or_else(|| self::content_hash(data));
                self.with(|inner| inner.pool.upload(&inner.ctx, key, hash, width, height, format, data))
            })
        };
        let outcome = if let Ok(immutable) = pixels.cast::<PyBytes>() {
            send(immutable.as_bytes())?
        } else {
            // Keep allocation and page faults off subsequent frames on the same renderer.
            thread_local! { static STAGING: std::cell::RefCell<Vec<u8>> = const { std::cell::RefCell::new(Vec::new()) }; }
            STAGING.with(|slot| {
                let mut owned = slot.borrow_mut();
                owned.clear();
                // SAFETY: the contiguous exporter is held and read only while attached.
                owned.extend_from_slice(unsafe { std::slice::from_raw_parts(buffer.buf_ptr() as *const u8, length) });
                send(&owned)
            })?
        };
        Ok(outcome == Upload::Sent)
    }

    /// Tightly packed immutable YUV bytes. Conversion writes directly to a
    /// pool texture and the cache identity includes layout and colour.
    #[pyo3(signature = (key, width, height, pixels, pixel_format, color_json, *, content_hash=None))]
    fn upload_yuv(
        &self, py: Python<'_>, key: &str, width: u32, height: u32,
        pixels: &Bound<'_, PyBytes>, pixel_format: &str, color_json: &str, content_hash: Option<u64>,
    ) -> PyResult<bool> {
        let layout = yuv_layout(pixel_format)?;
        let color = ColorSpec::from_json(color_json).map_err(failure)?;
        let data = pixels.as_bytes();
        py.detach(|| self.with(|inner| {
            let hash = content_hash.unwrap_or_else(|| self::content_hash(data));
            let yuv = converter(&inner.ctx, &mut inner.yuv)?;
            Ok(yuv.upload(&inner.ctx, &mut inner.pool, key, hash, width, height, layout, color, data)? == Upload::Sent)
        }))
    }

    /// Draw one sampled preview with the very same compositor as submit_frame.
    fn render_frame_into(&self, py: Python<'_>, frame_json: &str, target: &Bound<'_, PyAny>) -> PyResult<()> {
        let buffer = writable(target)?;
        let pixels = py.detach(|| self.with(|inner| {
            inner.compose(frame_json)?;
            read_frame(inner)
        }))?;
        let copied = fill(py, &buffer, &pixels);
        self.return_frame(pixels);
        copied
    }

    /// Enqueue without waiting. A session owns its engine until it drains or
    /// discards the queue. No encoder callback runs under the engine lock.
    #[pyo3(signature = (frame_json, frame_index, *, pixel_format="bgra"))]
    fn submit_frame(&self, py: Python<'_>, frame_json: &str, frame_index: u64, pixel_format: &str) -> PyResult<usize> {
        let layout = if pixel_format == "bgra" { None } else { Some(yuv_layout(pixel_format)?) };
        py.detach(|| self.with(|inner| {
            if inner.readback.len() == ReadbackRing::CAPACITY {
                return Err(GpuError::ReadbackFull);
            }
            let color = inner.compose(frame_json)?;
            if let Some(layout) = layout {
                let yuv = converter(&inner.ctx, &mut inner.yuv)?;
                yuv.encode_to_ring(&inner.ctx, &inner.renderer, layout, color, &mut inner.readback, frame_index)?;
            } else {
                inner.readback.enqueue(&inner.ctx, &inner.renderer, frame_index)?;
            }
            Ok(inner.readback.len())
        }))
    }

    /// Oldest submitted picture and its index, or None once the tail was delivered.
    fn take_frame<'py>(&self, py: Python<'py>) -> PyResult<Option<(u64, Bound<'py, PyBytes>)>> {
        // The detached wait and the attached copy must consume the same
        // slot. A second consumer releases the GIL while this one drains.
        let _reader = self.draining.lock_py_attached(py).unwrap_or_else(|e| e.into_inner());
        if !py.detach(|| self.with(|inner| inner.readback.wait_front(&inner.ctx)))? {
            return Ok(None);
        }
        // No device wait while attached. The encoder owns the only host copy.
        self.with(|inner| inner.readback.pop_ready(&inner.ctx, |pixels| PyBytes::new(py, pixels)))
    }

    /// True when `key` already holds the picture with this content hash, so
    /// the caller need not produce the pixels at all.
    fn has(&self, key: &str, content_hash: u64) -> PyResult<bool> {
        self.with(|inner| Ok(inner.pool.contains(key, content_hash)))
    }

    /// Drops a picture. Returns whether it was there.
    fn forget(&self, key: &str) -> PyResult<bool> {
        self.with(|inner| Ok(inner.pool.remove(key)))
    }

    fn clear_textures(&self) -> PyResult<()> {
        self.with(|inner| {
            inner.pool.clear();
            Ok(())
        })
    }

    fn set_texture_budget(&self, budget_bytes: u64) -> PyResult<()> {
        self.with(|inner| {
            inner.pool.set_budget(budget_bytes);
            Ok(())
        })
    }

    /// textures, used_bytes, budget_bytes, uploads, reuses, evictions.
    fn texture_stats<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let stats = self.with(|inner| Ok(inner.pool.stats()))?;
        let out = PyDict::new(py);
        out.set_item("textures", stats.textures)?;
        out.set_item("used_bytes", stats.used_bytes)?;
        out.set_item("budget_bytes", stats.budget_bytes)?;
        out.set_item("uploads", stats.uploads)?;
        out.set_item("reuses", stats.reuses)?;
        out.set_item("evictions", stats.evictions)?;
        Ok(out)
    }

    /// Draws a scene into the offscreen frame.
    ///
    /// scale: fraction of the composition size to render at (1, 0.5, 0.25).
    /// Returns width, height, layers_drawn, runs, missing_textures, default_camera.
    #[pyo3(signature = (scene_json, *, scale=1.0))]
    fn render<'py>(&self, py: Python<'py>, scene_json: &str, scale: f64) -> PyResult<Bound<'py, PyDict>> {
        let report = py.detach(|| {
            self.with(|inner| {
                let scene = parse_scene(scene_json)?;
                inner.renderer.render(&inner.ctx, &mut inner.pool, &scene, RenderOptions { scale })
            })
        })?;
        report_dict(py, &report)
    }

    /// Draws a scene and copies the finished frame into `target` in one step,
    /// so no other thread's frame can come in between. `target` is a writable
    /// bytes-like object of exactly width * height * 4 bytes for the size the
    /// scene has at this scale. Returns what `render` returns.
    #[pyo3(signature = (scene_json, target, *, scale=1.0))]
    fn render_into<'py>(
        &self,
        py: Python<'py>,
        scene_json: &str,
        target: &Bound<'py, PyAny>,
        scale: f64,
    ) -> PyResult<Bound<'py, PyDict>> {
        let buffer = writable(target)?;
        let (report, frame) = py.detach(|| {
            self.with(|inner| {
                let scene = parse_scene(scene_json)?;
                let report = inner.renderer.render(&inner.ctx, &mut inner.pool, &scene, RenderOptions { scale })?;
                Ok((report, read_frame(inner)?))
            })
        })?;
        let copied = fill(py, &buffer, &frame);
        self.return_frame(frame);
        copied?;
        report_dict(py, &report)
    }

    /// Draws a scene and returns `(report, pixels)` in one step: what `render`
    /// returns, and the frame as bytes (premultiplied BGRA, rows top to
    /// bottom, `report["width"] * 4` bytes per row).
    #[pyo3(signature = (scene_json, *, scale=1.0))]
    fn render_bytes<'py>(
        &self,
        py: Python<'py>,
        scene_json: &str,
        scale: f64,
    ) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyBytes>)> {
        let (report, frame) = py.detach(|| {
            self.with(|inner| {
                let scene = parse_scene(scene_json)?;
                let report = inner.renderer.render(&inner.ctx, &mut inner.pool, &scene, RenderOptions { scale })?;
                Ok((report, read_frame(inner)?))
            })
        })?;
        let bytes = PyBytes::new(py, &frame);
        self.return_frame(frame);
        Ok((report_dict(py, &report)?, bytes))
    }

    /// Draws a scene and shows it in a window in one step, so no other
    /// thread's frame can come in between. Returns what `render` returns,
    /// plus `shown`: False when the window is hidden or changing size and
    /// the frame was dropped.
    #[pyo3(signature = (surface, scene_json, *, scale=1.0))]
    fn render_to_surface<'py>(&self, py: Python<'py>, surface: u64, scene_json: &str, scale: f64) -> PyResult<Bound<'py, PyDict>> {
        let (report, shown) = py.detach(|| {
            self.with(|inner| {
                let scene = parse_scene(scene_json)?;
                let Inner { ctx, pool, renderer, surfaces, .. } = inner;
                let target = surfaces.get_mut(&surface).ok_or_else(|| GpuError::Surface("no such surface".into()))?;
                let report = renderer.render(ctx, pool, &scene, RenderOptions { scale })?;
                let shown = target.present(ctx, renderer)? == PresentOutcome::Shown;
                Ok((report, shown))
            })
        })?;
        let out = report_dict(py, &report)?;
        out.set_item("shown", shown)?;
        Ok(out)
    }

    /// (width, height) of the last rendered frame, or None before the first.
    fn frame_size(&self) -> PyResult<Option<(u32, u32)>> {
        self.with(|inner| Ok(inner.renderer.frame_size()))
    }

    /// The last rendered frame as bytes: premultiplied BGRA, rows top to
    /// bottom, width * 4 bytes per row.
    fn read<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyBytes>> {
        let frame = py.detach(|| self.fetch_frame())?;
        let bytes = PyBytes::new(py, &frame);
        self.return_frame(frame);
        Ok(bytes)
    }

    /// Copies the last rendered frame into a writable bytes-like object of
    /// exactly width * height * 4 bytes, such as a bytearray, a memory map or
    /// the bits of a QImage.
    fn read_into(&self, py: Python<'_>, target: &Bound<'_, PyAny>) -> PyResult<()> {
        let buffer = writable(target)?;
        let frame = py.detach(|| self.fetch_frame())?;
        let copied = fill(py, &buffer, &frame);
        self.return_frame(frame);
        copied
    }

    /// Attaches to a native window and returns a handle for the calls below.
    ///
    /// kind: "win32" (window = HWND), "appkit" (window = NSView*),
    ///     "xlib" (window = X window id, display = Display*) or
    ///     "wayland" (window = wl_surface*, display = wl_display*).
    /// width, height: the window's size in physical pixels.
    ///
    /// The window must stay alive until destroy_surface() is called.
    #[pyo3(signature = (kind, window, width, height, *, display=0))]
    fn create_surface(&self, py: Python<'_>, kind: &str, window: usize, width: u32, height: u32, display: usize) -> PyResult<u64> {
        let native = match kind {
            "win32" => NativeWindow::Win32 { hwnd: window as isize },
            "appkit" => NativeWindow::AppKit { ns_view: window },
            "xlib" => NativeWindow::Xlib { window: window as u64, display },
            "wayland" => NativeWindow::Wayland { surface: window, display },
            other => return Err(failure(format!("unknown window kind {other:?}"))),
        };
        py.detach(|| {
            self.with(|inner| {
                // SAFETY: the caller promises the window outlives the surface;
                // GpuViewportWidget destroys the surface before its window.
                let surface = unsafe { WindowSurface::new(&inner.ctx, native, width, height) }?;
                let id = inner.next_surface;
                inner.next_surface += 1;
                inner.surfaces.insert(id, surface);
                Ok(id)
            })
        })
    }

    /// Follows a change of the window's size (physical pixels).
    fn resize_surface(&self, py: Python<'_>, surface: u64, width: u32, height: u32) -> PyResult<()> {
        py.detach(|| {
            self.with(|inner| {
                let Inner { ctx, surfaces, .. } = inner;
                let target = surfaces.get_mut(&surface).ok_or_else(|| GpuError::Surface("no such surface".into()))?;
                target.resize(ctx, width, height)
            })
        })
    }

    /// Shows the last rendered frame in the window, letterboxed. Returns
    /// False when the frame was dropped because the window is hidden or
    /// changing size; the next one will be shown.
    fn present(&self, py: Python<'_>, surface: u64) -> PyResult<bool> {
        py.detach(|| {
            self.with(|inner| {
                let Inner { ctx, surfaces, renderer, .. } = inner;
                let target = surfaces.get_mut(&surface).ok_or_else(|| GpuError::Surface("no such surface".into()))?;
                Ok(target.present(ctx, renderer)? == PresentOutcome::Shown)
            })
        })
    }

    /// Detaches from a window. Call this before the window is destroyed.
    /// Returns whether the handle was still attached.
    fn destroy_surface(&self, py: Python<'_>, surface: u64) -> PyResult<bool> {
        // A previous panic blocks rendering, never cleanup. Remove the handle
        // under the same lock even when the engine is marked broken.
        py.detach(|| {
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let mut inner = self.inner.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
                inner.surfaces.remove(&surface).is_some()
            }))
            .map_err(|_| failure("GPU surface release failed"))
        })
    }

    /// Messages the graphics driver reported since the last call.
    fn take_driver_errors(&self) -> PyResult<Vec<String>> {
        self.with(|inner| Ok(inner.ctx.take_driver_errors()))
    }
}

impl Engine {
    /// Reads the frame with the engine's spare buffer, which the caller hands
    /// back with [`Engine::return_frame`].
    fn fetch_frame(&self) -> PyResult<Vec<u8>> {
        self.with(read_frame)
    }

    fn return_frame(&self, frame: Vec<u8>) {
        self.inner.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).frame = frame;
    }
}

fn summary_dict<'py>(py: Python<'py>, summary: &tb_gpu::AdapterSummary) -> PyResult<Bound<'py, PyDict>> {
    let info = PyDict::new(py);
    info.set_item("name", &summary.name)?;
    info.set_item("backend", &summary.backend)?;
    info.set_item("device_type", &summary.device_type)?;
    info.set_item("driver", &summary.driver)?;
    info.set_item("max_texture_side", summary.max_texture_side)?;
    Ok(info)
}

/// Every graphics adapter on this machine, best choice first.
#[pyfunction]
fn list_adapters<'py>(py: Python<'py>) -> PyResult<Vec<Bound<'py, PyDict>>> {
    let adapters = py.detach(GpuContext::available_adapters);
    adapters.iter().map(|summary| summary_dict(py, summary)).collect()
}

/// Reads the last frame into the engine's spare buffer and hands the buffer
/// out; the caller gives it back with [`Engine::return_frame`].
fn read_frame(inner: &mut Inner) -> Result<Vec<u8>, GpuError> {
    let (width, height) = inner.renderer.frame_size().ok_or(GpuError::NoFrame)?;
    let mut frame = std::mem::take(&mut inner.frame);
    frame.resize(width as usize * height as usize * 4, 0);
    match inner.renderer.read_into(&inner.ctx, &mut frame) {
        Ok(()) => Ok(frame),
        Err(error) => {
            inner.frame = frame;
            Err(error)
        }
    }
}

fn writable(target: &Bound<'_, PyAny>) -> PyResult<PyBuffer<u8>> {
    let buffer = PyBuffer::<u8>::get(target)?;
    if buffer.readonly() {
        return Err(failure("the target buffer is read-only"));
    }
    if !buffer.is_c_contiguous() {
        return Err(failure("the target must be one contiguous block of bytes"));
    }
    Ok(buffer)
}

fn fill(py: Python<'_>, buffer: &PyBuffer<u8>, frame: &[u8]) -> PyResult<()> {
    if buffer.len_bytes() != frame.len() {
        return Err(failure(GpuError::BadPixels { expected: frame.len(), found: buffer.len_bytes() }));
    }
    buffer.copy_from_slice(py, frame)
}

fn report_dict<'py>(py: Python<'py>, report: &tb_gpu::RenderReport) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    out.set_item("width", report.width)?;
    out.set_item("height", report.height)?;
    out.set_item("layers_drawn", report.layers_drawn)?;
    out.set_item("runs", report.runs)?;
    out.set_item("missing_textures", &report.missing_textures)?;
    out.set_item("default_camera", report.default_camera)?;
    Ok(out)
}

/// Checks a scene without drawing it. Raises EngineError with the reason.
#[pyfunction]
fn validate_scene(scene_json: &str) -> PyResult<()> {
    let scene = parse_scene(scene_json).map_err(failure)?;
    let worlds = scene.world_matrices().map_err(failure)?;
    scene.camera(&worlds).map_err(failure)?;
    Ok(())
}

/// How a scene will be drawn: the runs of layers drawn together, bottom
/// first, and which camera it is seen through.
#[pyfunction]
fn describe_scene<'py>(py: Python<'py>, scene_json: &str) -> PyResult<Bound<'py, PyDict>> {
    let scene = parse_scene(scene_json).map_err(failure)?;
    let worlds = scene.world_matrices().map_err(failure)?;
    let camera = scene.camera(&worlds).map_err(failure)?;
    let mut runs = Vec::new();
    for run in scene.render_runs() {
        let entry = PyDict::new(py);
        entry.set_item("kind", if run.kind == RunKind::Space { "3d" } else { "2d" })?;
        entry.set_item("layers", run.layers.iter().map(|&index| scene.layers[index].id.clone()).collect::<Vec<_>>())?;
        runs.push(entry);
    }
    let out = PyDict::new(py);
    out.set_item("runs", runs)?;
    out.set_item("camera", camera.layer.map(|index| scene.layers[index].id.clone()))?;
    out.set_item("default_camera", camera.is_default)?;
    out.set_item("world_matrices", worlds.iter().map(|matrix| matrix.to_cols_array().to_vec()).collect::<Vec<_>>())?;
    // Composition space to clip space (x and y in -1..1, y up), column-major: what 3D layers are drawn through.
    out.set_item("view_projection", camera.view_projection().to_cols_array().to_vec())?;
    Ok(out)
}

/// The orientation (x, y, z, w) for Euler angles in degrees, applied X, then Y, then Z.
#[pyfunction]
fn quat_from_euler(x: f64, y: f64, z: f64) -> (f64, f64, f64, f64) {
    let q = rotation::quat_from_euler_deg(Vec3::new(x, y, z));
    (q.x, q.y, q.z, q.w)
}

/// Interpolates two orientations (x, y, z, w) along the shortest arc.
#[pyfunction]
fn slerp(from: (f64, f64, f64, f64), to: (f64, f64, f64, f64), t: f64) -> (f64, f64, f64, f64) {
    let q = rotation::slerp(
        Quat::from_xyzw(from.0, from.1, from.2, from.3),
        Quat::from_xyzw(to.0, to.1, to.2, to.3),
        t,
    );
    (q.x, q.y, q.z, q.w)
}

/// One frame of a shape layer drawn by `render_shapes`: `width * height * 4` bytes, rows top to
/// bottom, `stride` bytes per row, laid out as `layout`.
///
/// The bytes are read without a copy through the buffer protocol (`memoryview(frame)`,
/// `numpy.frombuffer(frame, numpy.uint8)`, `QImage(frame, width, height, stride, format)`; the
/// QImage keeps the frame alive). They never change: do not paint on a QImage built on them,
/// `.copy()` it first.
#[pyclass(module = "twobyte_gpu", frozen)]
struct ShapeFrame {
    data: Vec<u8>,
    width: u32,
    height: u32,
    layout: &'static str,
}

#[pymethods]
impl ShapeFrame {
    unsafe fn __getbuffer__(slf: Bound<'_, Self>, view: *mut pyo3::ffi::Py_buffer, flags: std::ffi::c_int) -> PyResult<()> {
        if view.is_null() {
            return Err(pyo3::exceptions::PyBufferError::new_err("the buffer view is null"));
        }
        let data = &slf.get().data;
        // SAFETY: `view` is the caller's buffer struct. PyBuffer_FillInfo stores a new reference
        // to the frame in it, so the frame and its bytes live as long as the view; the bytes are
        // never written or moved after the frame is made. It refuses a writable request itself.
        let status = unsafe {
            pyo3::ffi::PyBuffer_FillInfo(
                view,
                slf.as_ptr(),
                data.as_ptr() as *mut std::ffi::c_void,
                data.len() as pyo3::ffi::Py_ssize_t,
                1,
                flags,
            )
        };
        if status != 0 {
            return Err(PyErr::fetch(slf.py()));
        }
        Ok(())
    }

    #[getter]
    fn width(&self) -> u32 {
        self.width
    }

    #[getter]
    fn height(&self) -> u32 {
        self.height
    }

    /// Bytes per row: always width * 4.
    #[getter]
    fn stride(&self) -> u32 {
        self.width * 4
    }

    /// "bgra_straight" or "rgba_premul".
    #[getter]
    fn layout(&self) -> &'static str {
        self.layout
    }

    /// Address of the first byte, as an integer.
    fn address(&self) -> usize {
        self.data.as_ptr() as usize
    }

    fn __len__(&self) -> usize {
        self.data.len()
    }

    fn __repr__(&self) -> String {
        format!("<ShapeFrame {}x{} {}>", self.width, self.height, self.layout)
    }
}

fn panic_reason(payload: Box<dyn std::any::Any + Send>) -> String {
    payload
        .downcast_ref::<String>()
        .cloned()
        .or_else(|| payload.downcast_ref::<&str>().map(|text| text.to_string()))
        .unwrap_or_else(|| "unknown".into())
}

/// The pixel layout and size a caller asked for.
fn output_format(width: i64, height: i64, layout: &str) -> PyResult<(tb_vector::Layout, u32, u32)> {
    let chosen = tb_vector::Layout::from_name(layout).ok_or_else(|| {
        pyo3::exceptions::PyValueError::new_err(format!(
            "layout must be one of {}, not {layout:?}",
            tb_vector::Layout::NAMES.join(", ")
        ))
    })?;
    // Taken as i64 so that a negative size is a ValueError like any other bad size.
    let (Ok(width), Ok(height)) = (u32::try_from(width), u32::try_from(height)) else {
        return Err(pyo3::exceptions::PyValueError::new_err(format!(
            "invalid output size: {width}x{height}: width and height must be from 1 to {}",
            tb_vector::MAX_SIDE
        )));
    };
    Ok((chosen, width, height))
}

/// Draws one frame of a shape layer (the frame JSON described in `tb_vector`) into a new
/// ShapeFrame of width x height pixels. The layer's size is stretched over the picture.
///
/// layout: "bgra_straight" (B, G, R, A, straight alpha: QImage.Format_ARGB32 and export frame
///     bytes) or "rgba_premul" (R, G, B, A, premultiplied).
///
/// Does not need a graphics adapter and releases the interpreter lock while it draws. Raises
/// ValueError naming the item, path and field when the frame or the size is not acceptable, and
/// EngineError if the renderer fails internally.
#[pyfunction]
#[pyo3(signature = (frame_json, width, height, layout="bgra_straight"))]
fn render_shapes(py: Python<'_>, frame_json: &str, width: i64, height: i64, layout: &str) -> PyResult<ShapeFrame> {
    let (chosen, width, height) = output_format(width, height, layout)?;
    let drawn = py.detach(|| std::panic::catch_unwind(|| tb_vector::render(frame_json, width, height, chosen)));
    match drawn {
        Ok(Ok(data)) => Ok(ShapeFrame { data, width, height, layout: chosen.name() }),
        Ok(Err(error)) => Err(pyo3::exceptions::PyValueError::new_err(error.to_string())),
        Err(payload) => Err(failure(format!("the shape renderer failed internally: {}", panic_reason(payload)))),
    }
}

/// What the path operators (`"ops"`) of a shape frame make of its items, before trims: JSON
/// described in `tb_vector::outlines`. The application turns operators into ordinary paths with
/// it. Raises like `render_shapes`.
#[pyfunction]
fn shape_outlines(py: Python<'_>, frame_json: &str) -> PyResult<String> {
    match py.detach(|| std::panic::catch_unwind(|| tb_vector::outlines(frame_json))) {
        Ok(Ok(text)) => Ok(text),
        Ok(Err(error)) => Err(pyo3::exceptions::PyValueError::new_err(error.to_string())),
        Err(payload) => Err(failure(format!("the shape operators failed internally: {}", panic_reason(payload)))),
    }
}

/// Runs a text function without the interpreter lock: what the caller got wrong comes out as
/// `ValueError`, a panic as `EngineError`.
fn text_call<T: Send>(py: Python<'_>, work: impl FnOnce() -> Result<T, tb_text::Error> + Send) -> PyResult<T> {
    match py.detach(|| std::panic::catch_unwind(std::panic::AssertUnwindSafe(work))) {
        Ok(Ok(value)) => Ok(value),
        Ok(Err(error)) => Err(pyo3::exceptions::PyValueError::new_err(error.to_string())),
        Err(payload) => Err(failure(format!("the text renderer failed internally: {}", panic_reason(payload)))),
    }
}

/// Registers the bytes of a TTF, OTF, TTC, WOFF or WOFF2 font under a key that text frames name,
/// and returns a description as JSON: family, style, upem, weight, axes [{tag, min, default, max}].
///
/// index chooses the font of a collection (TTC). A key that is taken keeps its font: registering
/// it again only returns the description. Raises ValueError for bytes that are no usable font.
#[pyfunction]
#[pyo3(signature = (key, data, index=0))]
fn register_font(py: Python<'_>, key: &str, data: pyo3::pybacked::PyBackedBytes, index: i64) -> PyResult<String> {
    let Ok(index) = u32::try_from(index) else {
        return Err(pyo3::exceptions::PyValueError::new_err(format!("invalid font: index must not be negative, found {index}")));
    };
    text_call(py, || tb_text::register_font(key, &data, index))
}

/// Whether a font is registered under this key.
#[pyfunction]
fn font_registered(key: &str) -> bool {
    tb_text::font_registered(key)
}

/// A WOFF or WOFF2 font as TTF / OTF bytes. A font that already is one is returned as it is.
#[pyfunction]
fn font_to_sfnt(py: Python<'_>, data: pyo3::pybacked::PyBackedBytes) -> PyResult<Py<PyBytes>> {
    Ok(match text_call(py, || tb_text::font_to_sfnt(&data))? {
        Some(unpacked) => PyBytes::new(py, &unpacked).unbind(),
        None => PyBytes::new(py, &data).unbind(),
    })
}

/// Draws one frame of a text layer (the frame JSON described in `tb_text`) into a new ShapeFrame
/// of width x height pixels, like `render_shapes`.
#[pyfunction]
#[pyo3(signature = (frame_json, width, height, layout="bgra_straight"))]
fn render_text(py: Python<'_>, frame_json: &str, width: i64, height: i64, layout: &str) -> PyResult<ShapeFrame> {
    let (chosen, width, height) = output_format(width, height, layout)?;
    let data = text_call(py, || tb_text::render(frame_json, width, height, chosen))?;
    Ok(ShapeFrame { data, width, height, layout: chosen.name() })
}

/// The layout of a text frame without its animators, as JSON: block, ink, lines, clusters and the
/// characters no font had.
#[pyfunction]
fn layout_text(py: Python<'_>, frame_json: &str) -> PyResult<String> {
    text_call(py, || tb_text::layout_json(frame_json))
}

/// The outline of every cluster of a text frame, without animators, strokes and shadows, as JSON
/// paths that `render_shapes` draws.
#[pyfunction]
fn outline_text(py: Python<'_>, frame_json: &str) -> PyResult<String> {
    text_call(py, || tb_text::outline_json(frame_json))
}

/// Prints the graphics library's own messages to stderr. Off unless the
/// environment variable `TWOBYTEASR_GPU_LOG` is `warn`, `info` or `debug`
/// when the module is first imported; for finding out why a driver refuses
/// something.
struct StderrLog;

impl log::Log for StderrLog {
    fn enabled(&self, metadata: &log::Metadata) -> bool {
        metadata.level() <= log::max_level()
    }

    fn log(&self, record: &log::Record) {
        if self.enabled(record.metadata()) {
            eprintln!("[twobyte_gpu {} {}] {}", record.level(), record.target(), record.args());
        }
    }

    fn flush(&self) {}
}

fn start_logging() {
    let level = match std::env::var("TWOBYTEASR_GPU_LOG").unwrap_or_default().to_lowercase().as_str() {
        "debug" => log::LevelFilter::Debug,
        "info" | "1" => log::LevelFilter::Info,
        "warn" => log::LevelFilter::Warn,
        _ => return,
    };
    if log::set_logger(&StderrLog).is_ok() {
        log::set_max_level(level);
    }
}

/// Checks the whole frame contract without opening a device. The old scene
/// reader must never silently discard the new operators.
#[pyfunction]
fn validate_render_frame(frame_json: &str) -> PyResult<()> {
    tb_scene::RenderFrameIR::from_json(frame_json).map(|_| ()).map_err(failure)
}

#[pymodule]
fn twobyte_gpu(module: &Bound<'_, PyModule>) -> PyResult<()> {
    start_logging();
    module.add("IR_VERSION", tb_scene::IR_VERSION)?;
    module.add("RENDER_FRAME_VERSION", tb_scene::RENDER_FRAME_VERSION)?;
    module.add("READBACK_CAPACITY", ReadbackRing::CAPACITY)?;
    module.add_function(wrap_pyfunction!(validate_render_frame, module)?)?;
    // The application asks for these before it hands a scene over (added 2026-12-10 with the
    // twenty new modes; a module without the list knows the first six only).
    let blend_modes: Vec<&str> = tb_scene::BlendMode::ALL.iter().map(|mode| mode.name()).collect();
    module.add("BLEND_MODES", blend_modes)?;
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add("EngineError", module.py().get_type::<EngineError>())?;
    module.add_class::<Engine>()?;
    module.add_function(wrap_pyfunction!(list_adapters, module)?)?;
    module.add_function(wrap_pyfunction!(validate_scene, module)?)?;
    module.add_function(wrap_pyfunction!(describe_scene, module)?)?;
    module.add_function(wrap_pyfunction!(quat_from_euler, module)?)?;
    module.add_function(wrap_pyfunction!(slerp, module)?)?;
    // Shape layers (added 2026-12-10, M1): a module without SHAPES_VERSION cannot draw them.
    module.add("SHAPES_VERSION", tb_vector::VERSION)?;
    module.add_class::<ShapeFrame>()?;
    module.add_function(wrap_pyfunction!(render_shapes, module)?)?;
    // Path operators and gradients (added 2026-12-11, M4): a module without SHAPE_OPERATORS draws
    // neither and refuses a frame that has them.
    module.add("SHAPE_OPERATORS", tb_vector::OPERATORS.to_vec())?;
    module.add("SHAPE_MAX_COPIES", tb_vector::MAX_COPIES)?;
    module.add_function(wrap_pyfunction!(shape_outlines, module)?)?;
    // Soft edges (added 2026-12-11, M4): a module without SHAPE_MAX_FEATHER refuses a frame that has one.
    module.add("SHAPE_MAX_FEATHER", tb_vector::MAX_FEATHER)?;
    // Text layers (added 2026-12-11, M2): a module without TEXT_VERSION cannot draw them.
    module.add("TEXT_VERSION", tb_text::TEXT_VERSION)?;
    module.add_function(wrap_pyfunction!(register_font, module)?)?;
    module.add_function(wrap_pyfunction!(font_registered, module)?)?;
    module.add_function(wrap_pyfunction!(font_to_sfnt, module)?)?;
    module.add_function(wrap_pyfunction!(render_text, module)?)?;
    module.add_function(wrap_pyfunction!(layout_text, module)?)?;
    module.add_function(wrap_pyfunction!(outline_text, module)?)?;
    paint::add_to(module)?;
    Ok(())
}
