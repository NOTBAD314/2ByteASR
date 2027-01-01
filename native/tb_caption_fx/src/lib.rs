//! Browser-free caption renderer. All times are local integer microseconds.
#![cfg_attr(test, recursion_limit = "256")]
mod atlas;
mod device;
mod draw;
mod fonts;
mod gpu;
mod layout;
mod motion;
#[cfg(feature = "python")]
mod python;
mod scene;

pub use device::POLL_LIMIT;
pub use scene::Scene;

use atlas::Profile;
use device::Context;
use draw::Draw;
use fonts::Fonts;
use gpu::{Gpu, Pending};
use layout::Layout;
use std::collections::{HashMap, VecDeque};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Format {
    Rgba,
    Nv12Alpha,
}

/// Compact transfer plus deterministic transparent margins. The public wire
/// format is always full-size straight RGBA8, or BT.709 limited Y, UV, A.
pub struct Frame {
    pub width: u32,
    pub height: u32,
    pub format: Format,
    pub time_us: i64,
    pub region: [u32; 4],
    data: Vec<u8>,
}

impl Frame {
    pub fn byte_len(&self) -> usize {
        let pixels = (self.width * self.height) as usize;
        match self.format {
            Format::Rgba => pixels * 4,
            Format::Nv12Alpha => pixels * 5 / 2,
        }
    }

    pub fn write_into(&self, out: &mut [u8]) -> Result<(), String> {
        if out.len() != self.byte_len() {
            return Err("incorrect caption frame size".into());
        }
        out.fill(0);
        self.write_zeroed(out);
        Ok(())
    }

    fn write_zeroed(&self, out: &mut [u8]) {
        if self.format == Format::Nv12Alpha {
            if self.data.is_empty() {
                let n = (self.width * self.height) as usize;
                out[..n].fill(16);
                out[n..n + n / 2].fill(128);
            } else {
                out.copy_from_slice(&self.data);
            }
            return;
        }
        let [x, y, w, _] = self.region;
        if w == 0 {
            return;
        }
        let pitch = self.width as usize * 4;
        let start = (y * self.width + x) as usize * 4;
        for (src, dst) in self
            .data
            .chunks_exact(w as usize * 4)
            .zip(out[start..].chunks_mut(pitch))
        {
            dst[..src.len()].copy_from_slice(src);
        }
    }

    pub fn bytes(self) -> Vec<u8> {
        if self.data.len() == self.byte_len() {
            return self.data;
        }
        let mut out = vec![0; self.byte_len()];
        self.write_zeroed(&mut out);
        out
    }
}

struct Prepared {
    layout: Layout,
    profile: Profile,
}

#[derive(Default)]
struct Layouts {
    bytes: usize,
    cache: HashMap<usize, Prepared>,
}

struct Queued {
    pending: Option<Pending>,
    time_us: i64,
    format: Format,
}

/// The reusable texture is RGBA16Float, premultiplied. A compositor can sample
/// it on this queue until the next draw, without any GPU -> CPU round trip.
pub struct PreviewTexture<'a> {
    pub device: &'a wgpu::Device,
    pub queue: &'a wgpu::Queue,
    pub texture: &'a wgpu::Texture,
}

/// Explicit name for callers combining video and caption renderers.
pub type CaptionRenderer = Renderer;

pub struct Renderer {
    shared: bool,
    scene: Scene,
    fonts: Fonts,
    layouts: Layouts,
    gpu: Option<Gpu>,
    pending: VecDeque<Queued>,
    next: usize,
    fault: Option<String>,
}

impl Renderer {
    pub fn new(scene: Scene, font_sources: &[String]) -> Result<Self, String> {
        Ok(Self {
            shared: false,
            scene,
            fonts: Fonts::new(font_sources)?,
            layouts: Layouts::default(),
            gpu: None,
            pending: VecDeque::new(),
            next: 0,
            fault: None,
        })
    }

    /// Adopt the compositor's handles without replacing its error callbacks.
    /// No private video-size surface, submission, or readback is needed here.
    pub fn from_shared_device(
        scene: Scene,
        font_sources: &[String],
        device: &wgpu::Device,
        queue: &wgpu::Queue,
    ) -> Result<Self, String> {
        #[cfg(windows)]
        {
            use wgpu::wgc::resource::ParentDevice;
            queue
                .as_core()
                .ok_or("missing caption queue")?
                .same_device(
                    device
                        .as_core()
                        .as_deref()
                        .ok_or("missing caption device")?,
                )
                .map_err(|e| format!("foreign caption queue: {e}"))?;
        }
        let mut renderer = Self::new(scene, font_sources)?;
        renderer.gpu = Some(Gpu::new(Context::shared(device, queue))?);
        renderer.shared = true;
        Ok(renderer)
    }

    pub fn set_scene(&mut self, scene: Scene) -> Result<(), String> {
        self.idle()?;
        self.layouts = Layouts::default();
        self.scene = scene;
        Ok(())
    }

    pub fn scene(&self) -> &Scene {
        &self.scene
    }
    pub fn adapter(&self) -> Option<&str> {
        self.gpu.as_ref().map(|g| g.ctx.info.as_str())
    }
    pub fn uploads(&self) -> u64 {
        self.gpu.as_ref().map_or(0, |g| g.atlas.misses)
    }
    pub fn queued(&self) -> usize {
        self.pending.len()
    }

    fn check(&self) -> Result<(), String> {
        if let Some(e) = &self.fault {
            return Err(e.clone());
        }
        if let Some(gpu) = &self.gpu {
            gpu.ctx.state.check()?;
        }
        Ok(())
    }

    fn idle(&self) -> Result<(), String> {
        self.check()?;
        if !self.pending.is_empty() {
            return Err("drain caption stream first".into());
        }
        Ok(())
    }

    fn prepare(&mut self, us: i64) -> Result<Vec<usize>, String> {
        let mut active: Vec<_> = self
            .scene
            .active(us)
            .filter(|(_, c)| !c.text.trim().is_empty())
            .map(|(i, _)| i)
            .collect();
        if active.len() > 128 {
            return Err("too many simultaneous captions".into());
        }
        active.sort_unstable();
        if self.layouts.bytes >= 32 << 20 || self.layouts.cache.len() >= 128 {
            self.layouts = Layouts::default();
        }
        for &i in &active {
            let c = &self.scene.cues[i];
            if let std::collections::hash_map::Entry::Vacant(e) = self.layouts.cache.entry(i) {
                let layout = Layout::new(&mut self.fonts, c)?;
                self.layouts.bytes += layout.bytes;
                if self.layouts.bytes > 96 << 20 {
                    return Err("active caption layout budget exceeded".into());
                }
                e.insert(Prepared {
                    layout,
                    profile: Profile::new(c)?,
                });
            }
        }
        Ok(active)
    }

    fn record(
        &mut self,
        us: i64,
        active: &[usize],
        encoder: &mut wgpu::CommandEncoder,
        overlay: Option<&wgpu::TextureView>,
    ) -> Result<Draw, String> {
        let gpu = self.gpu.as_mut().unwrap();
        let items: Vec<_> = active
            .iter()
            .map(|i| {
                let p = &self.layouts.cache[i];
                (&p.profile, &p.layout)
            })
            .collect();
        gpu.prepare(encoder, &items)?;
        let mut draw = Draw::default();
        for (&i, (p, layout)) in active.iter().zip(items) {
            let cue = &self.scene.cues[i];
            draw.cue(
                cue,
                layout,
                p,
                &gpu.atlas,
                us - cue.start_us + cue.offset_us,
            )?;
        }
        gpu.draw(
            encoder,
            &draw,
            (self.scene.width, self.scene.height),
            overlay,
        )?;
        Ok(draw)
    }

    /// Record premultiplied source-over directly onto a freshly composed
    /// full-size, single-sample, default-format view. A gap leaves the new
    /// background untouched. No previous caption surface is reused.
    ///
    /// Use the same device and queue for every frame. Submit this encoder
    /// before recording another frame; discard this renderer if submission
    /// fails or is cancelled (atlas blur jobs live in the caller's encoder).
    pub fn record_overlay(
        &mut self,
        encoder: &mut wgpu::CommandEncoder,
        us: i64,
        target: &wgpu::TextureView,
    ) -> Result<bool, String> {
        self.idle()?;
        if !self.shared {
            return Err("record_overlay requires from_shared_device".into());
        }
        let texture = target.texture();
        #[cfg(windows)]
        {
            use wgpu::wgc::resource::ParentDevice;
            let device = self
                .gpu
                .as_ref()
                .ok_or("missing caption GPU")?
                .ctx
                .device
                .as_core()
                .ok_or("not a native caption device")?;
            encoder
                .as_core()
                .ok_or("not a native command encoder")?
                .same_device(&*device)
                .map_err(|e| format!("foreign caption commands: {e}"))?;
            texture
                .as_core()
                .ok_or("not a native caption target")?
                .same_device(&*device)
                .map_err(|e| format!("foreign caption target: {e}"))?;
        }
        if texture.width() != self.scene.width
            || texture.height() != self.scene.height
            || texture.sample_count() != 1
            || !texture
                .usage()
                .contains(wgpu::TextureUsages::RENDER_ATTACHMENT)
            || !matches!(
                texture.format(),
                wgpu::TextureFormat::Bgra8Unorm | wgpu::TextureFormat::Rgba8Unorm
            )
        {
            return Err("invalid shared caption target size, format or usage".into());
        }
        let active = self.prepare(us)?;
        if active.is_empty() {
            return Ok(false);
        }
        self.record(us, &active, encoder, Some(target))
            .map(|draw| !draw.quads.is_empty())
            .inspect_err(|e| self.fault = Some(e.clone()))
    }

    fn encode(&mut self, us: i64) -> Result<Option<(wgpu::CommandEncoder, Draw)>, String> {
        let active = self.prepare(us)?;
        if active.is_empty() {
            return Ok(None);
        }
        if self.gpu.is_none() {
            self.gpu = Some(Gpu::new(Context::new()?)?);
        }
        let gpu = self.gpu.as_ref().unwrap();
        let mut encoder = gpu.ctx.device.create_command_encoder(&Default::default());
        let draw = self.record(us, &active, &mut encoder, None)?;
        Ok(Some((encoder, draw)))
    }

    /// None is a fully transparent frame, not permission to reuse the old image.
    pub fn preview_texture(&mut self, us: i64) -> Result<Option<PreviewTexture<'_>>, String> {
        self.idle()?;
        let Some((encoder, _)) = self
            .encode(us)
            .inspect_err(|e| self.fault = Some(e.clone()))?
        else {
            return Ok(None);
        };
        let gpu = self.gpu.as_ref().unwrap();
        gpu.ctx
            .queue
            .submit([encoder.finish()])
            .ok_or_else(|| gpu.ctx.state.fail("caption texture submission rejected"))?;
        gpu.ctx.state.check()?;
        Ok(Some(PreviewTexture {
            device: &gpu.ctx.device,
            queue: &gpu.ctx.queue,
            texture: gpu.output.as_ref().unwrap().texture(),
        }))
    }

    /// Submit at most two independent frame mappings. Consume in submission order.
    pub fn submit(&mut self, us: i64, format: Format) -> Result<(), String> {
        self.check()?;
        if self.pending.len() >= 2 {
            return Err("caption stream full; receive before submitting".into());
        }
        if format == Format::Nv12Alpha
            && (!self.scene.width.is_multiple_of(2) || !self.scene.height.is_multiple_of(2))
        {
            return Err("NV12+Alpha requires even dimensions".into());
        }
        let pending = match self
            .encode(us)
            .inspect_err(|e| self.fault = Some(e.clone()))?
        {
            None => None,
            Some((encoder, draw)) => self
                .gpu
                .as_mut()
                .unwrap()
                .readback(encoder, &draw, self.next, format)
                .inspect_err(|e| self.fault = Some(e.clone()))?,
        };
        self.next ^= 1;
        self.pending.push_back(Queued {
            pending,
            time_us: us,
            format,
        });
        Ok(())
    }

    pub fn receive(&mut self) -> Result<Frame, String> {
        self.check()?;
        let job = self.pending.pop_front().ok_or("no queued caption frame")?;
        let mut frame = Frame {
            width: self.scene.width,
            height: self.scene.height,
            format: job.format,
            time_us: job.time_us,
            region: [0; 4],
            data: Vec::new(),
        };
        if let Some(p) = job.pending {
            self.gpu.as_ref().unwrap().finish(p, &mut frame)?;
        }
        Ok(frame)
    }

    pub fn render(&mut self, us: i64, format: Format) -> Result<Frame, String> {
        self.idle()?;
        self.submit(us, format)?;
        self.receive()
    }
}

#[cfg(test)]
mod tests;
