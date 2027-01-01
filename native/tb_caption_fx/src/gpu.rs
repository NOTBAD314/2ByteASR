use crate::atlas::{Atlas, Profile};
use crate::device::{Context, dispatch};
use crate::draw::Draw;
use crate::layout::Layout;
use crate::{Format, Frame};
use std::collections::HashMap;
use std::sync::{OnceLock, mpsc};
use std::time::Duration;
use wgpu::util::DeviceExt;

const TARGET: wgpu::TextureFormat = wgpu::TextureFormat::Rgba16Float;

struct Buffers {
    staging: wgpu::Buffer,
    packed: wgpu::Buffer,
}

pub(crate) struct Pending {
    slot: usize,
    pub region: [u32; 4],
    len: u64,
    done: std::sync::Mutex<mpsc::Receiver<Result<(), String>>>,
    submission: wgpu::SubmissionIndex,
}

pub(crate) struct Gpu {
    pub ctx: Context,
    pub atlas: Atlas,
    side: u32,
    shader: wgpu::ShaderModule,
    pipelines: HashMap<wgpu::TextureFormat, wgpu::RenderPipeline>,
    sampler: wgpu::Sampler,
    // Only standalone output needs a private full-size texture or a packer.
    packers: OnceLock<[wgpu::ComputePipeline; 2]>,
    pub output: Option<wgpu::TextureView>,
    slots: [Option<Buffers>; 2],
}

impl Gpu {
    fn pipeline(
        ctx: &Context,
        shader: &wgpu::ShaderModule,
        format: wgpu::TextureFormat,
    ) -> wgpu::RenderPipeline {
        ctx.device
            .create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some("caption vectors"),
                layout: None,
                vertex: wgpu::VertexState {
                    module: shader,
                    entry_point: Some("vertex"),
                    compilation_options: Default::default(),
                    buffers: &[],
                },
                primitive: Default::default(),
                depth_stencil: None,
                multisample: Default::default(),
                fragment: Some(wgpu::FragmentState {
                    module: shader,
                    entry_point: Some("fragment"),
                    compilation_options: Default::default(),
                    targets: &[Some(wgpu::ColorTargetState {
                        format,
                        blend: Some(wgpu::BlendState::PREMULTIPLIED_ALPHA_BLENDING),
                        write_mask: wgpu::ColorWrites::ALL,
                    })],
                }),
                multiview_mask: None,
                cache: None,
            })
    }

    pub fn new(ctx: Context) -> Result<Self, String> {
        let side = 2048;
        let atlas = Atlas::new(&ctx, side)?;
        let shader = ctx.shader("caption vectors", include_str!("draw.wgsl"));
        let sampler = ctx.device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("glyph coverage"),
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            ..Default::default()
        });
        ctx.state.check()?;
        Ok(Self {
            ctx,
            atlas,
            side,
            shader,
            pipelines: HashMap::new(),
            sampler,
            packers: OnceLock::new(),
            output: None,
            slots: Default::default(),
        })
    }

    fn target(ctx: &Context, w: u32, h: u32) -> wgpu::Texture {
        use wgpu::TextureUsages as U;
        ctx.texture(
            "premultiplied preview",
            w,
            h,
            TARGET,
            U::RENDER_ATTACHMENT | U::TEXTURE_BINDING | U::COPY_SRC,
        )
    }

    pub fn prepare(
        &mut self,
        encoder: &mut wgpu::CommandEncoder,
        items: &[(&Profile, &Layout)],
    ) -> Result<(), String> {
        self.ctx.state.check()?;
        if let Err(e) = self.atlas.prepare(&self.ctx, encoder, items) {
            self.ctx.state.check()?;
            if self.side >= 4096 {
                return Err(e);
            }
            self.atlas = Atlas::new(&self.ctx, 4096)?;
            self.side = 4096;
            self.atlas.prepare(&self.ctx, encoder, items)?;
        }
        Ok(())
    }

    fn uniform<T: bytemuck::Pod>(&self, value: &T) -> wgpu::Buffer {
        self.ctx
            .device
            .create_buffer_init(&wgpu::util::BufferInitDescriptor {
                label: Some("caption parameters"),
                contents: bytemuck::bytes_of(value),
                usage: wgpu::BufferUsages::UNIFORM,
            })
    }

    pub fn draw(
        &mut self,
        encoder: &mut wgpu::CommandEncoder,
        draw: &Draw,
        size: (u32, u32),
        overlay: Option<&wgpu::TextureView>,
    ) -> Result<(), String> {
        let (w, h) = size;
        let (view, load) = if let Some(view) = overlay {
            (view, wgpu::LoadOp::Load)
        } else {
            if self
                .output
                .as_ref()
                .is_none_or(|v| (v.texture().width(), v.texture().height()) != size)
            {
                self.output = Some(Self::target(&self.ctx, w, h).create_view(&Default::default()));
            }
            (
                self.output.as_ref().unwrap(),
                wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT),
            )
        };
        let format = view.texture().format();
        let pipeline = self
            .pipelines
            .entry(format)
            .or_insert_with(|| Self::pipeline(&self.ctx, &self.shader, format))
            .clone();
        let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
            label: Some("caption scene"),
            color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                view,
                depth_slice: None,
                resolve_target: None,
                ops: wgpu::Operations {
                    load,
                    store: wgpu::StoreOp::Store,
                },
            })],
            depth_stencil_attachment: None,
            timestamp_writes: None,
            occlusion_query_set: None,
            multiview_mask: None,
        });
        if draw.quads.is_empty() {
            return Ok(());
        }
        let quads = self.ctx.storage("caption quads", &draw.quads);
        let brushes = self.ctx.storage("caption paints", &draw.brushes);
        let params = self.uniform(&[2. / w as f32, -2. / h as f32, 1. / self.side as f32, 0.]);
        let group = self
            .ctx
            .device
            .create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("caption draw"),
                layout: &pipeline.get_bind_group_layout(0),
                entries: &[
                    wgpu::BindGroupEntry {
                        binding: 0,
                        resource: quads.as_entire_binding(),
                    },
                    wgpu::BindGroupEntry {
                        binding: 1,
                        resource: brushes.as_entire_binding(),
                    },
                    wgpu::BindGroupEntry {
                        binding: 2,
                        resource: wgpu::BindingResource::TextureView(&self.atlas.base),
                    },
                    wgpu::BindGroupEntry {
                        binding: 3,
                        resource: wgpu::BindingResource::TextureView(&self.atlas.softened),
                    },
                    wgpu::BindGroupEntry {
                        binding: 4,
                        resource: wgpu::BindingResource::Sampler(&self.sampler),
                    },
                    wgpu::BindGroupEntry {
                        binding: 5,
                        resource: params.as_entire_binding(),
                    },
                    wgpu::BindGroupEntry {
                        binding: 6,
                        resource: wgpu::BindingResource::TextureView(&self.atlas.distance),
                    },
                    wgpu::BindGroupEntry {
                        binding: 7,
                        resource: wgpu::BindingResource::TextureView(
                            self.atlas.colors.as_ref().unwrap_or(&self.atlas.base),
                        ),
                    },
                ],
            });
        // All animated quads (including glow and travelling particles) have
        // conservative screen bounds. Do not touch any uncovered video.
        let [x, y, rw, rh] = Self::region(draw, w, h);
        if rw == 0 || rh == 0 {
            return Ok(());
        }
        pass.set_scissor_rect(x, y, rw, rh);
        pass.set_pipeline(&pipeline);
        pass.set_bind_group(0, &group, &[]);
        pass.draw(0..6, 0..draw.quads.len() as u32);
        drop(pass);
        self.ctx.state.check()
    }

    fn region(draw: &Draw, w: u32, h: u32) -> [u32; 4] {
        let r = draw.bounds;
        let x = (r.x.floor() as u32).min(w);
        let y = (r.y.floor() as u32).min(h);
        let rw = (((r.x + r.w).ceil() as u32).min(w)).saturating_sub(x);
        let rh = (((r.y + r.h).ceil() as u32).min(h)).saturating_sub(y);
        [x, y, rw, rh]
    }

    pub fn readback(
        &mut self,
        mut encoder: wgpu::CommandEncoder,
        draw: &Draw,
        slot: usize,
        format: Format,
    ) -> Result<Option<Pending>, String> {
        let view = self.output.as_ref().ok_or("caption not rendered")?;
        let w = view.texture().width();
        let h = view.texture().height();
        let [rgba, nv12a] = self.packers.get_or_init(|| {
            let pack = self
                .ctx
                .shader("straight and YUV", include_str!("pack.wgsl"));
            [
                self.ctx.compute(&pack, "rgba"),
                self.ctx.compute(&pack, "nv12a"),
            ]
        });
        // Only the union of transformed quads needs to cross PCIe. Transparent
        // margins are created on the host. NV12 has a 2x2 chroma lattice.
        let (region, len, groups, pipeline) = match format {
            Format::Rgba => {
                let [x, y, rw, rh] = Self::region(draw, w, h);
                (
                    [x, y, rw, rh],
                    rw * rh * 4,
                    [rw.div_ceil(16), rh.div_ceil(8), 1],
                    rgba,
                )
            }
            Format::Nv12Alpha => (
                [0, 0, w, h],
                w.next_multiple_of(4) * h * 5 / 2,
                [w.div_ceil(32), h.div_ceil(16), 1],
                nv12a,
            ),
        };
        if len == 0 {
            // The command buffer may contain new atlas admissions.
            self.ctx.queue.submit([encoder.finish()]);
            self.ctx.state.check()?;
            return Ok(None);
        }
        let len = u64::from(len);
        if self.slots[slot]
            .as_ref()
            .is_none_or(|b| b.packed.size() < len)
        {
            use wgpu::BufferUsages as U;
            let size = len
                .next_power_of_two()
                .min(self.ctx.device.limits().max_storage_buffer_binding_size);
            if size < len {
                return Err("caption readback exceeds device limits".into());
            }
            let alloc = |name, usage| {
                self.ctx.device.create_buffer(&wgpu::BufferDescriptor {
                    label: Some(name),
                    size,
                    usage,
                    mapped_at_creation: false,
                })
            };
            self.slots[slot] = Some(Buffers {
                staging: alloc("async frame", U::MAP_READ | U::COPY_DST),
                packed: alloc("packed frame", U::STORAGE | U::COPY_SRC),
            });
            self.ctx.state.check()?;
        }
        let buf = self.slots[slot].as_ref().unwrap();
        let region_buf = self.uniform(&region);
        let group = self
            .ctx
            .device
            .create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("pack caption"),
                layout: &pipeline.get_bind_group_layout(0),
                entries: &[
                    wgpu::BindGroupEntry {
                        binding: 0,
                        resource: wgpu::BindingResource::TextureView(view),
                    },
                    wgpu::BindGroupEntry {
                        binding: 1,
                        resource: buf.packed.as_entire_binding(),
                    },
                    wgpu::BindGroupEntry {
                        binding: 2,
                        resource: region_buf.as_entire_binding(),
                    },
                ],
            });
        dispatch(&mut encoder, pipeline, &group, groups);
        encoder.copy_buffer_to_buffer(&buf.packed, 0, &buf.staging, 0, len);
        let submission = self
            .ctx
            .queue
            .submit([encoder.finish()])
            .ok_or_else(|| self.ctx.state.fail("GPU rejected caption submission"))?;
        self.ctx.state.check()?;
        let (tx, done) = mpsc::sync_channel(1);
        buf.staging
            .slice(0..len)
            .map_async(wgpu::MapMode::Read, move |v| {
                let _ = tx.send(v.map_err(|e| e.to_string()));
            });
        Ok(Some(Pending {
            slot,
            region,
            len,
            submission,
            done: std::sync::Mutex::new(done),
        }))
    }

    pub fn finish(&self, pending: Pending, frame: &mut Frame) -> Result<(), String> {
        self.ctx.wait(pending.submission)?;
        pending
            .done
            .into_inner()
            .map_err(|_| self.ctx.state.fail("caption callback poisoned"))?
            .recv_timeout(Duration::from_millis(250))
            .map_err(|_| self.ctx.state.fail("caption buffer mapping timed out"))?
            .map_err(|e| self.ctx.state.fail(e))?;
        let buffer = &self.slots[pending.slot].as_ref().unwrap().staging;
        {
            let mapped = buffer
                .slice(0..pending.len)
                .get_mapped_range()
                .map_err(|e| self.ctx.state.fail(e.to_string()))?;
            frame.region = pending.region;
            if frame.format == Format::Nv12Alpha && !frame.width.is_multiple_of(4) {
                let width = frame.width as usize;
                frame.data.reserve_exact(frame.byte_len());
                for row in mapped.chunks_exact(width.next_multiple_of(4)) {
                    frame.data.extend_from_slice(&row[..width]);
                }
            } else {
                frame.data = mapped.to_vec();
            }
        }
        buffer.unmap();
        self.ctx.state.check()
    }
}
