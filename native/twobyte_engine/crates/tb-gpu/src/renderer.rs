//! Drawing a scene into an offscreen frame and reading it back.

use std::sync::mpsc;

use bytemuck::{Pod, Zeroable};
use tb_geom::camera::orthographic_pixels;
use tb_geom::{Mat4, Vec3, Vec4};
use tb_scene::{BlendMode, CompScene, Content, FrameInput, RenderFrameIR, RunKind};

use crate::filters::{Filters, Params};
use crate::yuv::{PlaneViews, YuvConverter, plane_layout};
use crate::{GpuContext, GpuError, TexturePool};

/// Pixel format of the frame: premultiplied BGRA, 8 bits, not sRGB-encoded by
/// the GPU. The bytes read back are what Qt's `Format_ARGB32_Premultiplied`
/// and mpv's `bgra` overlays hold, so nothing has to be swizzled.
pub(crate) const FRAME_FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::Bgra8Unorm;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct RenderOptions {
    /// Fraction of the composition size to render at: 1, 0.5 or 0.25 while
    /// the user is dragging, 1 for the finished frame and for export.
    pub scale: f64,
}

impl Default for RenderOptions {
    fn default() -> Self {
        Self { scale: 1.0 }
    }
}

/// What a render did.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct RenderReport {
    /// Size of the frame in pixels.
    pub width: u32,
    pub height: u32,
    pub layers_drawn: usize,
    pub runs: usize,
    /// Pixels copied for destination-dependent blend modes.
    pub backdrop_pixels: u64,
    pub reused_filter_layers: usize,
    /// Texture keys the scene names that have not been uploaded. Those layers
    /// are left out of the frame.
    pub missing_textures: Vec<String>,
    /// True when the composition has no camera and the standard one was used.
    pub default_camera: bool,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Vertex {
    clip: [f32; 4],
    uv: [f32; 2],
    edge: [f32; 2],
    opacity: f32,
    mode: u32,
}

struct Draw {
    picture: wgpu::BindGroup,
    first_vertex: u32,
    mode: BlendMode,
    dirty: Option<(wgpu::Origin3d, wgpu::Extent3d)>,
}

pub(crate) struct Targets {
    pub(crate) width: u32,
    pub(crate) height: u32,
    color: wgpu::Texture,
    color_view: wgpu::TextureView,
    /// A copy of the frame for the blend modes that read what is underneath.
    scratch: wgpu::Texture,
    scratch_bind: wgpu::BindGroup,
    /// The frame as a picture, for showing it in a window.
    pub(crate) frame_bind: wgpu::BindGroup,
}

pub struct Renderer {
    pub(crate) device: wgpu::Device,
    filters: Option<Filters>,
    pictures: Option<Pipelines>,
    planes: Option<Pipelines>,
    motion_planes: Option<Pipelines>,
    backdrop_layout: wgpu::BindGroupLayout,
    pub(crate) targets: Option<Targets>,
    vertices: Option<wgpu::Buffer>,
    readback: Option<wgpu::Buffer>,
}

/// The number `shaders/layer.wgsl` knows the mode by (its `MODE_` constants).
fn mode_code(mode: BlendMode) -> u32 {
    match mode {
        BlendMode::Normal => 0,
        BlendMode::Screen => 1,
        BlendMode::Multiply => 2,
        BlendMode::Overlay => 3,
        BlendMode::SoftLight => 4,
        BlendMode::Addition => 5,
        BlendMode::Darken => 6,
        BlendMode::ColorBurn => 7,
        BlendMode::LinearBurn => 8,
        BlendMode::DarkerColor => 9,
        BlendMode::Lighten => 10,
        BlendMode::ColorDodge => 11,
        BlendMode::LighterColor => 12,
        BlendMode::HardLight => 13,
        BlendMode::VividLight => 14,
        BlendMode::LinearLight => 15,
        BlendMode::PinLight => 16,
        BlendMode::HardMix => 17,
        BlendMode::Difference => 18,
        BlendMode::Exclusion => 19,
        BlendMode::Subtract => 20,
        BlendMode::Divide => 21,
        BlendMode::Hue => 22,
        BlendMode::Saturation => 23,
        BlendMode::Color => 24,
        BlendMode::Luminosity => 25,
    }
}

/// Modes the GPU's fixed blending cannot express; they read a copy of the frame.
fn reads_backdrop(mode: BlendMode) -> bool {
    !matches!(mode, BlendMode::Normal | BlendMode::Screen)
}

struct Pipelines {
    over: wgpu::RenderPipeline,
    screen: wgpu::RenderPipeline,
    blend: Option<wgpu::RenderPipeline>,
}

impl Pipelines {
    fn new(ctx: &GpuContext, backdrop_layout: &wgpu::BindGroupLayout,
           planes: bool, motion: bool, backdrop: bool) -> Self {
        let device = &ctx.device;
        let (source, layer_layout) = if planes {
            let common = concat!(include_str!("shaders/colour.wgsl"), include_str!("shaders/planes.wgsl"));
            let sampling = if motion {
                include_str!("shaders/plane_motion.wgsl")
            } else {
                "fn sample_card(uv: vec2<f32>, xy: vec2<f32>) -> vec4<f32> {return resample(uv); }"
            };
            (std::borrow::Cow::Owned([common, sampling, include_str!("shaders/layer.wgsl")].join("\n")), plane_layout(ctx))
        } else {
            (std::borrow::Cow::Borrowed(concat!(include_str!("shaders/picture.wgsl"), include_str!("shaders/layer.wgsl"))), &ctx.picture_layout)
        };
        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("layer"),
            source: wgpu::ShaderSource::Wgsl(source),
        });
        let plain_layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("layer"),
            bind_group_layouts: &[Some(layer_layout)],
            immediate_size: 0,
        });
        let blend_layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("layer-blend"),
            bind_group_layouts: &[Some(layer_layout), Some(backdrop_layout)],
            immediate_size: 0,
        });

        let attributes = wgpu::vertex_attr_array![
            0 => Float32x4, 1 => Float32x2, 2 => Float32x2, 3 => Float32, 4 => Uint32
        ];
        let pipeline = |label, layout: &wgpu::PipelineLayout, entry, blend| {
            device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(label),
                layout: Some(layout),
                vertex: wgpu::VertexState {
                    module: &shader,
                    entry_point: Some("vs_main"),
                    compilation_options: Default::default(),
                    buffers: &[Some(wgpu::VertexBufferLayout {
                        array_stride: std::mem::size_of::<Vertex>() as u64,
                        step_mode: wgpu::VertexStepMode::Vertex,
                        attributes: &attributes,
                    })],
                },
                // Both faces of a layer are visible, as in the 2D compositor.
                primitive: wgpu::PrimitiveState::default(),
                depth_stencil: None,
                multisample: wgpu::MultisampleState::default(),
                fragment: Some(wgpu::FragmentState {
                    module: &shader,
                    entry_point: Some(entry),
                    compilation_options: Default::default(),
                    targets: &[Some(wgpu::ColorTargetState {
                        format: FRAME_FORMAT,
                        blend,
                        write_mask: wgpu::ColorWrites::ALL,
                    })],
                }),
                multiview_mask: None,
                cache: None,
            })
        };
        let screen_component = wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::OneMinusDst,
            dst_factor: wgpu::BlendFactor::One,
            operation: wgpu::BlendOperation::Add,
        };
        let over = pipeline("layer-over", &plain_layout, "fs_source", Some(wgpu::BlendState::PREMULTIPLIED_ALPHA_BLENDING));
        let screen = pipeline(
            "layer-screen",
            &plain_layout,
            "fs_source",
            Some(wgpu::BlendState { color: screen_component, alpha: screen_component }),
        );
        let blend = backdrop.then(|| pipeline("layer-blend", &blend_layout, "fs_blend", None));

        Self { over, screen, blend }
    }
}

impl Renderer {
    pub fn new(ctx: &GpuContext) -> Self {
        Self::construct(ctx, true)
    }

    /// The video path never needs the legacy RGB pipelines for black gaps.
    pub fn for_planes(ctx: &GpuContext) -> Result<Self, GpuError> {
        let mut video = Self::construct(ctx, false);
        video.prepare_planes(ctx)?;
        Ok(video)
    }

    fn construct(ctx: &GpuContext, legacy: bool) -> Self {
        let device = &ctx.device;
        let backdrop_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("backdrop"),
            entries: &[wgpu::BindGroupLayoutEntry {
                binding: 0,
                visibility: wgpu::ShaderStages::FRAGMENT,
                ty: wgpu::BindingType::Texture {
                    sample_type: wgpu::TextureSampleType::Float { filterable: true },
                    view_dimension: wgpu::TextureViewDimension::D2,
                    multisampled: false,
                },
                count: None,
            }],
        });
        Self { device: device.clone(), filters: None, pictures: legacy.then(|| Pipelines::new(ctx, &backdrop_layout, false, false, true)),
               planes: None, motion_planes: None, backdrop_layout, targets: None, vertices: None, readback: None }
    }

    pub fn prepare_planes(&mut self, ctx: &GpuContext) -> Result<(), GpuError> {
        if self.device != ctx.device {
            return Err(GpuError::Device("renderer belongs to another device".into()));
        }
        self.planes.get_or_insert_with(|| Pipelines::new(ctx, &self.backdrop_layout, true, false, false));
        ctx.check_driver()
    }

    /// The last composited frame, prior to readback or YUV encoding.
    pub fn frame_texture(&self) -> Result<&wgpu::Texture, GpuError> {
        self.targets.as_ref().map(|t| &t.color).ok_or(GpuError::NoFrame)
    }

    /// Size of the last rendered frame.
    pub fn frame_size(&self) -> Option<(u32, u32)> {
        self.targets.as_ref().map(|targets| (targets.width, targets.height))
    }

    /// Draws the scene into the offscreen frame.
    pub fn render(
        &mut self,
        ctx: &GpuContext,
        pool: &mut TexturePool,
        scene: &CompScene,
        options: RenderOptions,
    ) -> Result<RenderReport, GpuError> {
        let mut encoder = ctx.device.create_command_encoder(&Default::default());
        let report = self.draw(ctx, pool, scene, options, None, &[], &mut encoder)?;
        self.submit(ctx, encoder, report)
    }

    /// Render a complete frame or fail. Missing inputs and unsupported
    /// operators may never turn into invisible layers in a finished movie.
    pub fn render_frame(
        &mut self,
        ctx: &GpuContext,
        pool: &mut TexturePool,
        frame: &RenderFrameIR,
    ) -> Result<RenderReport, GpuError> {
        let mut encoder = ctx.device.create_command_encoder(&Default::default());
        let report = self.record_frame(ctx, pool, frame, &[], &mut encoder)?;
        self.submit(ctx, encoder, report)
    }

    fn submit(&mut self, ctx: &GpuContext, encoder: wgpu::CommandEncoder, report: RenderReport) -> Result<RenderReport, GpuError> {
        ctx.queue.submit([encoder.finish()]).ok_or_else(|| ctx.fail("frame submission failed".into()))?;
        ctx.check_driver()?;
        if let Some(filters) = &mut self.filters {
            filters.submitted();
        }
        Ok(report)
    }

    /// Record exactly one frame. When planes are supplied each visible card
    /// must match one producer in paint order. Never submit or read pixels.
    /// Submit before recording the next frame (vertex buffers are reusable).
    pub fn record_frame(
        &mut self, ctx: &GpuContext, pool: &mut TexturePool, frame: &RenderFrameIR,
        planes: &[PlaneViews<'_>], encoder: &mut wgpu::CommandEncoder,
    ) -> Result<RenderReport, GpuError> {
        frame.validate()?;
        #[cfg(windows)]
        {
            use wgpu::wgc::resource::ParentDevice;
            let invalid = || GpuError::Device("not a native command encoder".into());
            encoder.as_core().ok_or_else(invalid)?
                .same_device(ctx.device.as_core().as_deref().ok_or_else(invalid)?)
                .map_err(|e|GpuError::Device(format!("foreign command encoder: {e}")))?;
        }
        if !planes.is_empty() {
            if planes.len() != frame.inputs.len() || !planes.iter().zip(&frame.inputs).all(|(p,i)| p.layer_id == i.layer_id) {
                return Err(GpuError::NoFrame);
            }
            self.prepare_planes(ctx)?;
        }
        if self.device != ctx.device {
            return Err(GpuError::Device("renderer belongs to another device".into()));
        }
        for (layer, input) in frame.scene.layers.iter().zip(&frame.inputs) {
            let Content::Card(card) = &layer.content else { return Err(GpuError::NoFrame) };
            let motion = input.transition;
            if !input.deferred.is_empty() || !input.masks.is_empty() || input.looks.is_some()
                || input.color.transfer != frame.color.transfer
                || (layer.is_3d && (motion.blur != [0.; 2] || motion.zoom_blur > 0.))
            {
                return Err(GpuError::Scene(tb_scene::SceneError::Json(format!("unsupported frame input {}", layer.id))));
            }
            if planes.is_empty() && !pool.matches_color(&card.texture, input.color) {
                return Err(GpuError::NoFrame);
            }
        }
        self.draw(ctx, pool, &frame.scene, RenderOptions::default(), Some(&frame.inputs), planes, encoder)
    }

    fn draw(
        &mut self, ctx: &GpuContext, pool: &mut TexturePool, scene: &CompScene,
        options: RenderOptions, inputs: Option<&[FrameInput]>,
        planes: &[PlaneViews<'_>], encoder: &mut wgpu::CommandEncoder,
    ) -> Result<RenderReport, GpuError> {
        let worlds = scene.world_matrices()?;
        let camera = scene.camera(&worlds)?;

        let scale = if options.scale.is_finite() { options.scale.clamp(1.0 / 64.0, 1.0) } else { 1.0 };
        let width = ((scene.width as f64 * scale).round() as u32).max(1);
        let height = ((scene.height as f64 * scale).round() as u32).max(1);
        ctx.check_size(width, height)?;
        self.ensure_targets(ctx, width, height);

        let flat = orthographic_pixels(scene.width as f64, scene.height as f64);
        let through_camera = camera.view_projection();
        let runs = scene.render_runs();
        let mut report = RenderReport {
            width,
            height,
            runs: runs.len(),
            default_camera: camera.is_default,
            ..Default::default()
        };

        let mut vertices: Vec<Vertex> = Vec::new();
        let mut draws: Vec<Draw> = Vec::new();
        let mut motion_planes = false;
        if let Some(filters) = &mut self.filters {
            filters.start_frame();
        }
        for run in &runs {
            let (projection, order) = match run.kind {
                RunKind::Flat => (flat, run.layers.clone()),
                RunKind::Space => {
                    // Farthest first, so nearer layers are drawn over them.
                    // Layers at the same depth keep their track order.
                    let mut order: Vec<(usize, f64)> = run
                        .layers
                        .iter()
                        .map(|&index| (index, card_depth(&scene.layers[index].content, camera.view * worlds[index])))
                        .collect();
                    order.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
                    (through_camera, order.into_iter().map(|(index, _)| index).collect())
                }
            };
            for index in order {
                let layer = &scene.layers[index];
                let Content::Card(card) = &layer.content else { continue };
                let opacity = crate::reference::quantised_opacity(layer.opacity);
                if opacity <= 0.0 {
                    continue;
                }
                let first_vertex = vertices.len() as u32;
                let mut matrix = projection * worlds[index];
                let mut rect = card.rect;
                let picture = if let Some(plane) = planes.get(index) {
                    let input = &inputs.ok_or(GpuError::NoFrame)?[index];
                    let motion = Params::motion(input, card, worlds[index], width, height)?;
                    if motion.is_some() {
                        motion_planes = true;
                        matrix = flat;
                        rect = [0., 0., width as f64, height as f64];
                    }
                    YuvConverter::record_plane_views(ctx, plane, input, motion.as_ref().map(|_|
                        (card, worlds[index], width, height)))?
                } else {
                    let Some(mut picture) = pool.picture(&card.texture) else {
                        if !report.missing_textures.contains(&card.texture) {
                            report.missing_textures.push(card.texture.clone());
                        }
                        continue;
                    };
                    if let Some(input) = inputs.map(|all| &all[index]) {
                        if let Some(params) = Params::source(input) {
                            let size = pool.dimensions(&card.texture).ok_or(GpuError::NoFrame)?;
                            let filters = self.filters.get_or_insert_with(|| Filters::new(ctx));
                            picture = filters.apply(ctx, encoder, &picture, size, params, pool.upload_id(&card.texture))?;
                        }
                        if let Some(params) = Params::motion(input, card, worlds[index], width, height)? {
                            let filters = self.filters.get_or_insert_with(|| Filters::new(ctx));
                            picture = filters.apply(ctx, encoder, &picture, (width, height), params, None)?;
                            matrix = flat;
                            rect = [0., 0., width as f64, height as f64];
                        }
                    }
                    picture
                };
                push_quad(&mut vertices, matrix, rect, card.uv, opacity, mode_code(layer.blend));
                let dirty = if reads_backdrop(layer.blend) {
                    let Some(region) = coverage_rect(&vertices[first_vertex as usize..], width, height) else { continue };
                    Some(region)
                } else { None };
                draws.push(Draw { picture, first_vertex, mode: layer.blend, dirty });
            }
        }
        report.layers_drawn = draws.len();
        report.reused_filter_layers = self.filters.as_ref().map_or(0, |f| f.reused);

        let vertex_bytes: &[u8] = bytemuck::cast_slice(&vertices);
        if !vertex_bytes.is_empty() {
            let needed = vertex_bytes.len() as u64;
            if self.vertices.as_ref().is_none_or(|buffer| buffer.size() < needed) {
                self.vertices = Some(ctx.device.create_buffer(&wgpu::BufferDescriptor {
                    label: Some("layer-vertices"),
                    size: needed.next_power_of_two().max(4096),
                    usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
                    mapped_at_creation: false,
                }));
            }
            ctx.queue.write_buffer(self.vertices.as_ref().expect("just created"), 0, vertex_bytes);
        }

        let targets = self.targets.as_ref().expect("ensured above");
        let background = wgpu::Color {
            r: scene.background[0] as f64,
            g: scene.background[1] as f64,
            b: scene.background[2] as f64,
            a: scene.background[3] as f64,
        };
        // Do not compile full-screen RGB, blur and destination-dependent
        // shaders for an NV12 normal/screen project. Cache each variant.
        let pipelines = if planes.is_empty() && (!draws.is_empty() || self.planes.is_none()) {
            self.pictures.get_or_insert_with(|| Pipelines::new(ctx, &self.backdrop_layout, false, false, true))
        } else {
            let variant = if motion_planes { &mut self.motion_planes } else { &mut self.planes };
            let backdrop = draws.iter().any(|draw| draw.dirty.is_some());
            if variant.as_ref().is_some_and(|p| backdrop && p.blend.is_none()) {
                *variant = None;
            }
            variant.get_or_insert_with(|| Pipelines::new(ctx, &self.backdrop_layout, true, motion_planes, backdrop))
        };
        let mut clear = Some(wgpu::LoadOp::Clear(background));
        if draws.is_empty() || draws[0].dirty.is_some() {
            drop(begin_pass(encoder, &targets.color_view, clear.take().unwrap()));
        }

        let mut cursor = 0;
        while cursor < draws.len() {
            let end = if let Some((origin, extent)) = draws[cursor].dirty {
                let mut src = targets.color.as_image_copy();
                let mut dst = targets.scratch.as_image_copy();
                src.origin = origin;
                dst.origin = origin;
                encoder.copy_texture_to_texture(src, dst, extent);
                report.backdrop_pixels += u64::from(extent.width) * u64::from(extent.height);
                cursor + 1
            } else {
                cursor + draws[cursor..].iter().take_while(|draw| draw.dirty.is_none()).count()
            };
            let mut pass = begin_pass(encoder, &targets.color_view, clear.take().unwrap_or(wgpu::LoadOp::Load));
            pass.set_vertex_buffer(0, self.vertices.as_ref().expect("draws imply vertices").slice(..));
            for draw in &draws[cursor..end] {
                match draw.mode {
                    BlendMode::Normal => pass.set_pipeline(&pipelines.over),
                    BlendMode::Screen => pass.set_pipeline(&pipelines.screen),
                    _ => {
                        pass.set_pipeline(pipelines.blend.as_ref().ok_or(GpuError::NoFrame)?);
                        pass.set_bind_group(1, &targets.scratch_bind, &[]);
                    }
                }
                pass.set_bind_group(0, &draw.picture, &[]);
                pass.draw(draw.first_vertex..draw.first_vertex + 6, 0..1);
            }
            drop(pass);
            cursor = end;
        }

        pool.finish_frame();
        ctx.check_driver()?;
        Ok(report)
    }

    /// Copies the last rendered frame into `out` as premultiplied BGRA, rows
    /// top to bottom with no padding. `out` must be exactly
    /// `width * height * 4` bytes for the size [`Renderer::frame_size`] gives.
    pub fn read_into(&mut self, ctx: &GpuContext, out: &mut [u8]) -> Result<(), GpuError> {
        ctx.check_driver()?;
        let targets = self.targets.as_ref().ok_or(GpuError::NoFrame)?;
        let (width, height) = (targets.width, targets.height);
        let row = width as usize * 4;
        let expected = row * height as usize;
        if out.len() != expected {
            return Err(GpuError::BadPixels { expected, found: out.len() });
        }
        let padded_row = row.next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT as usize);
        let needed = (padded_row * height as usize) as u64;
        if self.readback.as_ref().is_none_or(|buffer| buffer.size() != needed) {
            self.readback = Some(ctx.device.create_buffer(&wgpu::BufferDescriptor {
                label: Some("frame-readback"),
                size: needed,
                usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
                mapped_at_creation: false,
            }));
        }
        let buffer = self.readback.as_ref().expect("just created");

        let mut encoder = ctx.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("readback") });
        encoder.copy_texture_to_buffer(
            targets.color.as_image_copy(),
            wgpu::TexelCopyBufferInfo {
                buffer,
                layout: wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(padded_row as u32),
                    rows_per_image: Some(height),
                },
            },
            wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
        );
        ctx.queue.submit([encoder.finish()]).ok_or_else(|| ctx.fail("readback submission failed".into()))?;

        let (sender, receiver) = mpsc::channel();
        buffer.slice(..).map_async(wgpu::MapMode::Read, move |result| {
            let _ = sender.send(result);
        });
        ctx.wait()?;
        receiver
            .recv_timeout(std::time::Duration::from_millis(250))
            .map_err(|_| ctx.fail("the frame was never handed back".into()))?
            .map_err(|error| ctx.fail(error.to_string()))?;
        {
            let mapped = buffer.slice(..).get_mapped_range().map_err(|error| ctx.fail(error.to_string()))?;
            for (source, target) in mapped.chunks_exact(padded_row).zip(out.chunks_exact_mut(row)) {
                target.copy_from_slice(&source[..row]);
            }
        }
        buffer.unmap();
        ctx.check_driver()
    }

    /// The last rendered frame as a new buffer. See [`Renderer::read_into`].
    pub fn read(&mut self, ctx: &GpuContext) -> Result<Vec<u8>, GpuError> {
        let (width, height) = self.frame_size().ok_or(GpuError::NoFrame)?;
        let mut pixels = vec![0; width as usize * height as usize * 4];
        self.read_into(ctx, &mut pixels)?;
        Ok(pixels)
    }

    fn ensure_targets(&mut self, ctx: &GpuContext, width: u32, height: u32) {
        if self.targets.as_ref().is_some_and(|targets| targets.width == width && targets.height == height) {
            return;
        }
        let texture = |label, usage| {
            ctx.device.create_texture(&wgpu::TextureDescriptor {
                label: Some(label),
                size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format: FRAME_FORMAT,
                usage,
                view_formats: &[],
                texture_binding_view_dimension: None,
            })
        };
        let color = texture(
            "frame",
            wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC | wgpu::TextureUsages::TEXTURE_BINDING,
        );
        let scratch = texture("frame-backdrop", wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::TEXTURE_BINDING);
        let color_view = color.create_view(&wgpu::TextureViewDescriptor::default());
        let scratch_view = scratch.create_view(&wgpu::TextureViewDescriptor::default());
        let scratch_bind = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("backdrop"),
            layout: &self.backdrop_layout,
            entries: &[wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&scratch_view) }],
        });
        let frame_bind = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("frame"),
            layout: &ctx.picture_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&color_view) },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&ctx.sampler) },
            ],
        });
        self.targets = Some(Targets { width, height, color, color_view, scratch, scratch_bind, frame_bind });
    }
}

pub(crate) fn begin_pass<'a>(
    encoder: &'a mut wgpu::CommandEncoder,
    view: &wgpu::TextureView,
    load: wgpu::LoadOp<wgpu::Color>,
) -> wgpu::RenderPass<'a> {
    encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
        label: Some("layers"),
        color_attachments: &[Some(wgpu::RenderPassColorAttachment {
            view,
            depth_slice: None,
            resolve_target: None,
            ops: wgpu::Operations { load, store: wgpu::StoreOp::Store },
        })],
        depth_stencil_attachment: None,
        timestamp_writes: None,
        occlusion_query_set: None,
        multiview_mask: None,
    })
}

/// Conservative projected coverage, including one rasterisation guard pixel.
/// A quad crossing the camera plane is not bounded by its divided corners.
fn coverage_rect(vertices: &[Vertex], width: u32, height: u32) -> Option<(wgpu::Origin3d, wgpu::Extent3d)> {
    let full = wgpu::Extent3d { width, height, depth_or_array_layers: 1 };
    let (mut lo, mut hi) = ([f64::INFINITY; 2], [f64::NEG_INFINITY; 2]);
    for v in vertices {
        let [x, y, _, w] = v.clip;
        if w <= 1e-6 || ![x,y,w].iter().all(|n| n.is_finite()) {
            return Some((wgpu::Origin3d::ZERO, full));
        }
        for (i,(a,b)) in [(x,width),(-y,height)].into_iter().enumerate() {
            let value = (1.0 + f64::from(a)/f64::from(w)) * f64::from(b) * 0.5;
            lo[i] = lo[i].min(value);
            hi[i] = hi[i].max(value);
        }
    }
    let x = ((lo[0].floor()-1.0) as u32).min(width);
    let y = ((lo[1].floor()-1.0) as u32).min(height);
    let right = ((hi[0].ceil()+1.0) as u32).min(width);
    let bottom = ((hi[1].ceil()+1.0) as u32).min(height);
    if right <= x || bottom <= y { return None; }
    Some((wgpu::Origin3d {x,y,z:0}, wgpu::Extent3d {width:right-x,height:bottom-y,..full}))
}

/// Distance of a layer's centre in front of the camera.
fn card_depth(content: &Content, to_camera: Mat4) -> f64 {
    let Content::Card(card) = content else { return 0.0 };
    let [x, y, width, height] = card.rect;
    to_camera.transform_point3(Vec3::new(x + width / 2.0, y + height / 2.0, 0.0)).z
}

fn push_quad(vertices: &mut Vec<Vertex>, matrix: Mat4, rect: [f64; 4], uv: [f64; 4], opacity: f32, mode: u32) {
    let [x, y, width, height] = rect;
    let [u0, v0, u1, v1] = uv;
    let corner = |px: f64, py: f64, u: f64, v: f64, ex: f32, ey: f32| {
        let clip: Vec4 = matrix * Vec4::new(px, py, 0.0, 1.0);
        Vertex {
            clip: [clip.x as f32, clip.y as f32, clip.z as f32, clip.w as f32],
            uv: [u as f32, v as f32],
            edge: [ex, ey],
            opacity,
            mode,
        }
    };
    let top_left = corner(x, y, u0, v0, 0.0, 0.0);
    let top_right = corner(x + width, y, u1, v0, 1.0, 0.0);
    let bottom_right = corner(x + width, y + height, u1, v1, 1.0, 1.0);
    let bottom_left = corner(x, y + height, u0, v1, 0.0, 1.0);
    vertices.extend([top_left, top_right, bottom_right, top_left, bottom_right, bottom_left]);
}
