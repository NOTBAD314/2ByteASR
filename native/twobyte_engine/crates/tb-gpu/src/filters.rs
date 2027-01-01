//! Optional passes for the versioned frame path. No filter pipeline, buffer
//! or texture is created for the legacy renderer or an unfiltered card.

use bytemuck::{Pod, Zeroable};
use tb_geom::{Mat4, Vec3};
use tb_scene::{BasicGrade, CardNode, FrameInput};

use crate::{GpuContext, GpuError, renderer::FRAME_FORMAT};

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, PartialEq)]
pub(crate) struct Params {
    bounds: [f32; 4],
    gain_contrast: [f32; 4],
    tones: [f32; 4],
    colour: [f32; 4],
    blur: [f32; 4],
    u: [f32; 4],
    v: [f32; 4],
}

impl Params {
    pub fn source(input: &FrameInput) -> Option<Self> {
        let g = input.grade;
        let grade = g != BasicGrade::default();
        if !grade && input.crop.is_none() {
            return None;
        }
        let temp = g.temperature * 0.5;
        let tint = g.tint * 0.2;
        Some(Self {
            bounds: input.crop.map_or([0., 0., 1., 1.], |c| c.bounds),
            gain_contrast: [
                (g.exposure + temp + tint).exp2(),
                (g.exposure - 2. * tint).exp2(),
                (g.exposure - temp + tint).exp2(),
                (2. * g.contrast).exp2(),
            ],
            tones: [g.shadows, g.highlights, g.blacks, g.whites],
            colour: [g.saturation, g.vibrance, input.crop.map_or(0., |c| c.feather), f32::from(grade)],
            ..Self::zeroed()
        })
    }

    pub(crate) fn plane(input: &FrameInput, motion: Option<Self>) -> Self {
        let mut p = Self::source(input).unwrap_or(Self { bounds: [0.,0.,1.,1.], ..Self::zeroed() });
        if let Some(m) = motion {
            p.blur = m.blur;
            p.u = m.u;
            p.v = m.v;
        }
        p
    }

    pub fn motion(input: &FrameInput, card: &CardNode, world: Mat4, w: u32, h: u32) -> Result<Option<Self>, GpuError> {
        let fx = input.transition;
        let length = |v: f32| if v >= 2. { v } else { 0. };
        let dx = length(fx.blur[0] * w as f32);
        let dy = length(fx.blur[1] * h as f32);
        let reach = length(fx.zoom_blur * (w as f32).hypot(h as f32) * 0.5);
        if dx == 0. && dy == 0. && reach == 0. {
            return Ok(None);
        }
        // canvas -> card coordinates -> UV. The card may be carried by a
        // rotating parent. The same inverse is used at every sample.
        let [x, y, width, height] = card.rect;
        if width <= 0. || height <= 0. || world.determinant().abs() < 1e-12 {
            return Err(GpuError::Device("singular transition transform".into()));
        }
        let centre = world.transform_point3(Vec3::new(x + 0.5 * width, y + 0.5 * height, 0.));
        let inv = world.inverse();
        let taps = (dx.max(dy).max(reach).ceil() + 1.).clamp(3., 32.);
        Ok(Some(Self {
            blur: [dx, dy, if reach > 0. { fx.zoom_blur } else { 0. }, taps],
            u: [
                (inv.x_axis.x / width) as f32,
                (inv.y_axis.x / width) as f32,
                ((inv.w_axis.x - x) / width) as f32,
                centre.x as f32,
            ],
            v: [
                (inv.x_axis.y / height) as f32,
                (inv.y_axis.y / height) as f32,
                ((inv.w_axis.y - y) / height) as f32,
                centre.y as f32,
            ],
            ..Self::zeroed()
        }))
    }
}

struct Slot {
    size: (u32, u32),
    target: wgpu::TextureView,
    picture: wgpu::BindGroup,
    params: wgpu::Buffer,
    uniform: wgpu::BindGroup,
    cached: Option<(u64, Params)>,
    committed: bool,
}

pub(crate) struct Filters {
    pipeline: wgpu::RenderPipeline,
    slots: Vec<Slot>,
    next: usize,
    pub reused: usize,
}

impl Filters {
    pub fn new(ctx: &GpuContext) -> Self {
        let device = &ctx.device;
        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("frame-filters"),
            source: wgpu::ShaderSource::Wgsl(concat!(include_str!("shaders/colour.wgsl"), include_str!("shaders/filters.wgsl")).into()),
        });
        let params = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("filter-params"),
            entries: &[wgpu::BindGroupLayoutEntry {
                binding: 0,
                visibility: wgpu::ShaderStages::FRAGMENT,
                count: None,
                ty: wgpu::BindingType::Buffer {
                    ty: wgpu::BufferBindingType::Uniform,
                    has_dynamic_offset: false,
                    min_binding_size: None,
                },
            }],
        });
        let layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("filter-layout"),
            bind_group_layouts: &[Some(&ctx.picture_layout), Some(&params)],
            immediate_size: 0,
        });
        let pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("frame-filters"),
            layout: Some(&layout),
            vertex: wgpu::VertexState {
                module: &shader,
                entry_point: Some("fullscreen"),
                compilation_options: Default::default(),
                buffers: &[],
            },
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: None,
            multisample: Default::default(),
            fragment: Some(wgpu::FragmentState {
                module: &shader,
                entry_point: Some("filter_picture"),
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState {
                    format: FRAME_FORMAT,
                    blend: None,
                    write_mask: wgpu::ColorWrites::ALL,
                })],
            }),
            multiview_mask: None,
            cache: None,
        });
        Self { pipeline, slots: Vec::new(), next: 0, reused: 0 }
    }

    pub fn start_frame(&mut self) {
        self.slots.truncate(self.next);
        self.next = 0;
        self.reused = 0;
    }

    /// A discarded recording never establishes a cache hit.
    pub fn submitted(&mut self) {
        for slot in &mut self.slots[..self.next] {
            slot.committed = true;
        }
    }

    fn slot(&self, ctx: &GpuContext, size: (u32, u32)) -> Slot {
        let texture = ctx.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("filtered-card"),
            size: wgpu::Extent3d { width: size.0, height: size.1, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: FRAME_FORMAT,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        let target = texture.create_view(&wgpu::TextureViewDescriptor::default());
        let picture = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("filtered-card"),
            layout: &ctx.picture_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&target) },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&ctx.sampler) },
            ],
        });
        let params = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("filter-params"),
            size: size_of::<Params>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let uniform = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("filter-params"),
            layout: &self.pipeline.get_bind_group_layout(1),
            entries: &[wgpu::BindGroupEntry { binding: 0, resource: params.as_entire_binding() }],
        });
        Slot { size, target, picture, params, uniform, cached: None, committed: false }
    }

    pub fn apply(
        &mut self,
        ctx: &GpuContext,
        encoder: &mut wgpu::CommandEncoder,
        picture: &wgpu::BindGroup,
        size: (u32, u32),
        params: Params,
        upload_id: Option<u64>,
    ) -> Result<wgpu::BindGroup, GpuError> {
        ctx.check_driver()?;
        if self.next == self.slots.len() {
            self.slots.push(self.slot(ctx, size));
        } else if self.slots[self.next].size != size {
            self.slots[self.next] = self.slot(ctx, size);
        }
        let slot = &mut self.slots[self.next];
        self.next += 1;
        if slot.committed && upload_id.is_some_and(|id| slot.cached == Some((id, params))) {
            self.reused += 1;
            return Ok(slot.picture.clone());
        }
        slot.cached = upload_id.map(|id| (id, params));
        slot.committed = false;
        ctx.queue.write_buffer(&slot.params, 0, bytemuck::bytes_of(&params));
        let mut pass =
            crate::renderer::begin_pass(encoder, &slot.target, wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT));
        pass.set_pipeline(&self.pipeline);
        pass.set_bind_group(0, picture, &[]);
        pass.set_bind_group(1, &slot.uniform, &[]);
        pass.draw(0..3, 0..1);
        Ok(slot.picture.clone())
    }
}
