//! 8-bit 4:2:0 conversion on the same device as the compositor.
//!
//! Y followed by UV (NV12) or U and V (YUV420P), without row padding.
//! Chroma dimensions round up. A decoded picture stays in the pool on the
//! GPU. No specialised video adapter features or CPU colour conversion.

use bytemuck::{Pod, Zeroable};
use tb_scene::{ChromaLocation, ColorSpec, Matrix, Range, Transfer};

use crate::{GpuContext, GpuError, Renderer, TexturePool, Upload, pool::Source, readback::ReadbackRing};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum YuvLayout {
    Nv12,
    Yuv420p,
}

// Keep in sync with shaders/yuv.wgsl. The device limit on textures is at
// most 16384 per side, so all byte offsets fit in u32 after check_size.
#[derive(Clone, Copy, Pod, Zeroable)]
#[repr(C)]
struct Params {
    width: u32,
    height: u32,
    nv12: u32,
    linear_rgb: u32,
    kr: f32,
    kb: f32,
    y_min: f32,
    y_scale: f32,
    c_scale: f32,
    phase_x: f32,
    phase_y: f32,
    bytes: u32,
}

impl Params {
    fn new(ctx: &GpuContext, width: u32, height: u32, layout: YuvLayout, spec: ColorSpec) -> Result<Self, GpuError> {
        ctx.check_size(width, height)?;
        let (kr, kb) = match spec.matrix {
            Matrix::Bt601 => (0.299, 0.114),
            Matrix::Bt709 => (0.2126, 0.0722),
        };
        let (y_min, y_scale, c_scale) = match spec.range {
            Range::Limited => (16.0, 219.0, 224.0),
            Range::Full => (0.0, 255.0, 255.0),
        };
        let (phase_x, phase_y) = match spec.chroma_location {
            ChromaLocation::Left => (0.0, 0.5),
            ChromaLocation::Center => (0.5, 0.5),
            ChromaLocation::TopLeft => (0.0, 0.0),
        };
        let bytes = width * height + 2 * width.div_ceil(2) * height.div_ceil(2);
        let limits = ctx.device.limits();
        let limit = limits.max_buffer_size.min(u64::from(limits.max_storage_buffer_binding_size));
        if u64::from(bytes.next_multiple_of(4)) > limit {
            return Err(GpuError::Driver(format!("YUV buffer needs {bytes} bytes, device limit is {limit}")));
        }
        Ok(Self {
            width,
            height,
            nv12: u32::from(layout == YuvLayout::Nv12),
            linear_rgb: u32::from(spec.transfer == Transfer::Linear),
            kr,
            kb,
            y_min,
            y_scale,
            c_scale,
            phase_x,
            phase_y,
            bytes,
        })
    }

    fn aligned(&self) -> u64 {
        u64::from(self.bytes.next_multiple_of(4))
    }
}

/// Typed, already narrowed array views. The caller returns the resources
/// to COMMON on the same command encoder after their final use.
pub struct PlaneViews<'a> {
    pub layer_id: &'a str,
    pub visible: (u32, u32),
    pub coded: (u32, u32),
    pub y: &'a wgpu::TextureView,
    pub uv: &'a wgpu::TextureView,
}

pub(crate) fn plane_layout(ctx: &GpuContext) -> &wgpu::BindGroupLayout {
    ctx.plane_layout.get_or_init(|| {
        use wgpu::{BindingType as T, BindGroupLayoutEntry as E};
        let entry = |binding, ty| E { binding, ty, count: None, visibility: wgpu::ShaderStages::FRAGMENT };
        let plane = T::Texture {
            sample_type: wgpu::TextureSampleType::Float { filterable: true },
            view_dimension: wgpu::TextureViewDimension::D2Array, multisampled: false,
        };
        let param = T::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None };
        ctx.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("NV12 array slice"),
            entries: &[entry(0, plane), entry(1, plane),
                entry(3, param), entry(4, param)],
        })
    })
}

/// Reuse one converter per device. Buffer writes and conversions are
/// submitted in queue order, including when several layers share a frame.
pub struct YuvConverter {
    device: wgpu::Device,
    decode: wgpu::ComputePipeline,
    encode: wgpu::ComputePipeline,
    encode_rows: wgpu::ComputePipeline,
    params: wgpu::Buffer,
    packed: Option<wgpu::Buffer>,
}

impl YuvConverter {
    /// Bind the producer's planes directly for a layer draw. Only uniforms
    /// are allocated. No packed pixels, colour-sized intermediate or submit.
    pub fn record_plane_views(
        ctx: &GpuContext, planes: &PlaneViews<'_>, input: &tb_scene::FrameInput,
        motion: Option<(&tb_scene::CardNode, tb_geom::Mat4, u32, u32)>,
    ) -> Result<wgpu::BindGroup, GpuError> {
        use wgpu::util::DeviceExt;
        let (w,h) = planes.visible;
        let (cw,ch) = planes.coded;
        if planes.layer_id != input.layer_id || input.color.transfer != Transfer::Srgb ||
            input.kind != tb_scene::PictureKind::Video || (w|h|cw|ch)&1 != 0 || w>cw || h>ch ||
            (planes.y.texture().width(), planes.y.texture().height()) != (cw,ch) ||
            !matches!((planes.y.texture().format(), planes.uv.texture().format()),
                (wgpu::TextureFormat::NV12, wgpu::TextureFormat::NV12) |
                (wgpu::TextureFormat::R8Unorm, wgpu::TextureFormat::Rg8Unorm))
        {
            return Err(GpuError::Device("unmatched SDR NV12 input".into()));
        }
        let (y, uv) = (planes.y.texture(), planes.uv.texture());
        if (y.format() == wgpu::TextureFormat::NV12 && y != uv) ||
            (y.format() == wgpu::TextureFormat::R8Unorm && (uv.width(), uv.height()) != (cw/2,ch/2)) {
            return Err(GpuError::Device("unmatched plane pair".into()));
        }
        #[cfg(windows)]
        for texture in [y,uv] {
            use wgpu::wgc::resource::ParentDevice;
            let invalid = || GpuError::Device("not a native plane".into());
            texture.as_core().ok_or_else(invalid)?
                .same_device(ctx.device.as_core().as_deref().ok_or_else(invalid)?)
                .map_err(|e|GpuError::Device(format!("foreign NV12 plane: {e}")))?;
        }
        ctx.check_size(cw,ch)?;
        let c = Params::new(ctx, w, h, YuvLayout::Nv12, input.color)?;
        let values = [w as f32,h as f32,cw as f32,ch as f32,c.kr,c.kb,c.y_min,c.y_scale,
            c.phase_x,c.phase_y,c.c_scale,0.0];
        let blur = if let Some((card, world, width, height)) = motion {
            crate::filters::Params::motion(input, card, world, width, height)?
        } else { None };
        let fx = crate::filters::Params::plane(input, blur);
        let uniform = |bytes| ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("NV12 source constants"), contents: bytes, usage: wgpu::BufferUsages::UNIFORM,
        });
        let colour = uniform(bytemuck::bytes_of(&values));
        let filters = uniform(bytemuck::bytes_of(&fx));
        let entry = |binding, resource| wgpu::BindGroupEntry { binding, resource };
        let picture = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("leased NV12 planes"), layout: plane_layout(ctx),
            entries: &[entry(0, wgpu::BindingResource::TextureView(planes.y)),
                       entry(1, wgpu::BindingResource::TextureView(planes.uv)),
                       entry(3, colour.as_entire_binding()), entry(4, filters.as_entire_binding())],
        });
        ctx.check_driver()?;
        Ok(picture)
    }

    pub fn new(ctx: &GpuContext) -> Result<Self, GpuError> {
        ctx.check_driver()?;
        let shader = ctx.device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("yuv420"),
            source: wgpu::ShaderSource::Wgsl(include_str!("shaders/yuv.wgsl").into()),
        });
        ctx.check_driver()?;
        let pipeline = |name| {
            ctx.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor {
                label: Some(name),
                layout: None,
                module: &shader,
                entry_point: Some(name),
                compilation_options: Default::default(),
                cache: None,
            })
        };
        let decode = pipeline("decode");
        let encode = pipeline("encode");
        let encode_rows = pipeline("encode_rows");
        let params = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("yuv-params"),
            size: size_of::<Params>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        ctx.check_driver()?;
        Ok(Self { device: ctx.device.clone(), decode, encode, encode_rows, params, packed: None })
    }

    fn check_device(&self, ctx: &GpuContext) -> Result<(), GpuError> {
        if self.device != ctx.device {
            return Err(GpuError::Device("YUV converter belongs to another device".into()));
        }
        ctx.check_driver()
    }

    /// Upload a video picture. Its layout and colour metadata are part of
    /// the cache identity, so the same bytes may be reinterpreted safely.
    pub fn upload(
        &mut self,
        ctx: &GpuContext,
        pool: &mut TexturePool,
        key: &str,
        hash: u64,
        width: u32,
        height: u32,
        layout: YuvLayout,
        spec: ColorSpec,
        pixels: &[u8],
    ) -> Result<Upload, GpuError> {
        self.check_device(ctx)?;
        let params = Params::new(ctx, width, height, layout, spec)?;
        if pixels.len() != params.bytes as usize {
            return Err(GpuError::BadPixels { expected: params.bytes as usize, found: pixels.len() });
        }
        pool.store(ctx, key, hash, width, height, Source::Yuv(layout, spec), |texture| {
            self.convert(ctx, params, texture, Some(pixels))
        })
    }

    /// Convert the most recent frame to tightly packed YUV420. The
    /// premultiplied frame is interpreted over black (YUV has no alpha).
    /// Returns only after a bounded readback of the packed bytes.
    pub fn encode(
        &mut self,
        ctx: &GpuContext,
        renderer: &Renderer,
        layout: YuvLayout,
        spec: ColorSpec,
    ) -> Result<Vec<u8>, GpuError> {
        let mut ring = ReadbackRing::default();
        self.encode_to_ring(ctx, renderer, layout, spec, &mut ring, 0)?;
        ring.pop(ctx)?.map(|(_, pixels)| pixels).ok_or(GpuError::NoFrame)
    }

    /// Enqueue packed video without waiting for this frame to finish.
    /// Pop the oldest pending frame before reusing a full ring.
    pub fn encode_to_ring(
        &mut self,
        ctx: &GpuContext,
        renderer: &Renderer,
        layout: YuvLayout,
        spec: ColorSpec,
        ring: &mut ReadbackRing,
        frame_index: u64,
    ) -> Result<(), GpuError> {
        self.check_device(ctx)?;
        if renderer.device != ctx.device {
            return Err(GpuError::Device("renderer belongs to another device".into()));
        }
        if ring.len() == ReadbackRing::CAPACITY {
            return Err(GpuError::ReadbackFull);
        }
        let texture = renderer.frame_texture()?;
        let params = Params::new(ctx, texture.width(), texture.height(), layout, spec)?;
        self.convert(ctx, params, texture, None)?;
        let packed = self.packed.as_ref().expect("allocated by convert");
        ring.enqueue_packed(ctx, packed, params.bytes as usize, frame_index)
    }

    fn convert(
        &mut self,
        ctx: &GpuContext,
        params: Params,
        texture: &wgpu::Texture,
        pixels: Option<&[u8]>,
    ) -> Result<(), GpuError> {
        let size = params.aligned();
        if self.packed.as_ref().is_none_or(|buffer| buffer.size() < size) {
            self.packed = Some(ctx.device.create_buffer(&wgpu::BufferDescriptor {
                label: Some("packed-yuv"),
                size,
                usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC | wgpu::BufferUsages::COPY_DST,
                mapped_at_creation: false,
            }));
        }
        ctx.check_driver()?;
        let buffer = self.packed.as_ref().expect("allocated above");
        ctx.queue.write_buffer(&self.params, 0, bytemuck::bytes_of(&params));
        let (pipeline, binding, x, y) = if let Some(data) = pixels {
            // wgpu writes whole words. Only the last 1–3 bytes need a copy.
            let (whole, tail) = data.split_at(data.len() / 4 * 4);
            if !whole.is_empty() {
                ctx.queue.write_buffer(buffer, 0, whole);
            }
            if !tail.is_empty() {
                let mut word = [0; 4];
                word[..tail.len()].copy_from_slice(tail);
                ctx.queue.write_buffer(buffer, whole.len() as u64, &word);
            }
            (&self.decode, 2, params.width.div_ceil(8), params.height.div_ceil(8))
        } else if params.width % 8 == 0 && params.height % 2 == 0 && params.phase_y == 0.5 && params.linear_rgb == 0 {
            (&self.encode_rows, 3, params.width.div_ceil(64), params.height.div_ceil(16))
        } else {
            // 64 threads × four output bytes. Split across rows to stay
            // within the minimum guaranteed dispatch limit of 65535.
            let groups = params.bytes.div_ceil(256);
            let cols = groups.min(1024);
            (&self.encode, 3, cols, groups.div_ceil(cols))
        };
        let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
        let group = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("yuv"),
            layout: &pipeline.get_bind_group_layout(0),
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.params.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: buffer.as_entire_binding() },
                wgpu::BindGroupEntry { binding, resource: wgpu::BindingResource::TextureView(&view) },
            ],
        });
        ctx.check_driver()?;
        let mut commands = ctx.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("yuv") });
        {
            let mut pass = commands
                .begin_compute_pass(&wgpu::ComputePassDescriptor { label: Some("yuv"), timestamp_writes: None });
            pass.set_pipeline(pipeline);
            pass.set_bind_group(0, &group, &[]);
            pass.dispatch_workgroups(x, y, 1);
        }
        let submitted = ctx.queue.submit([commands.finish()]);
        ctx.check_driver()?;
        submitted.ok_or_else(|| ctx.fail("YUV conversion was not submitted".into()))?;
        Ok(())
    }
}
