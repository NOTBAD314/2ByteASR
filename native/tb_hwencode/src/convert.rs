//! Render directly into both planes of one NV12 resource. No intermediate
//! RGB copies, packed buffers, mapped upload or readback surfaces.
use crate::Config;
use wgpu::wgc::resource::ParentDevice;
use wgpu::{
    hal::{api::Dx12, dx12},
    *,
};
use windows::Win32::Graphics::Direct3D12::ID3D12Resource;

pub(super) struct Planes {
    target: Texture,
    views: [TextureView; 2],
}

impl Planes {
    pub(super) fn new(device: &Device, config: Config, raw: ID3D12Resource) -> Self {
        let desc = TextureDescriptor {
            label: Some("NVENC D3D12 NV12"),
            size: Extent3d {
                width: config.width,
                height: config.height,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: TextureDimension::D2,
            format: TextureFormat::NV12,
            usage: TextureUsages::RENDER_ATTACHMENT,
            view_formats: &[],
            texture_binding_view_dimension: None,
        };
        // SAFETY: a single wrapper covers the exact D3D12 NV12 allocation
        // on the same device. Initial state COMMON; the first passes clear
        // both planes. Only reuse after NVENC output completion and unmap.
        let target = unsafe {
            let texture = dx12::Device::texture_from_raw(
                raw,
                desc.format,
                desc.dimension,
                desc.size,
                1,
                1,
                None,
            );
            device.create_texture_from_hal::<Dx12>(texture, &desc, TextureUses::PRESENT, false)
        };
        let plane = |aspect, format| {
            target.create_view(&TextureViewDescriptor {
                label: Some("NVENC plane"),
                aspect,
                format: Some(format),
                ..Default::default()
            })
        };
        let views = [
            plane(TextureAspect::Plane0, TextureFormat::R8Unorm),
            plane(TextureAspect::Plane1, TextureFormat::Rg8Unorm),
        ];
        Self { target, views }
    }
}

pub(super) struct Convert {
    pipelines: [RenderPipeline; 2],
    layout: BindGroupLayout,
    cached: Option<(Texture, BindGroup)>,
}

impl Convert {
    pub(super) fn new(device: &Device) -> Self {
        let shader = device.create_shader_module(ShaderModuleDescriptor {
            label: Some("NV12 BT.709 limited"),
            source: ShaderSource::Wgsl(include_str!("convert.wgsl").into()),
        });
        let layout = device.create_bind_group_layout(&BindGroupLayoutDescriptor {
            label: Some("composited SDR"),
            entries: &[BindGroupLayoutEntry {
                binding: 0,
                visibility: ShaderStages::FRAGMENT,
                ty: BindingType::Texture {
                    sample_type: TextureSampleType::Float { filterable: false },
                    view_dimension: TextureViewDimension::D2,
                    multisampled: false,
                },
                count: None,
            }],
        });
        let pipeline_layout = device.create_pipeline_layout(&PipelineLayoutDescriptor {
            label: Some("RGB to NV12"),
            bind_group_layouts: &[Some(&layout)],
            immediate_size: 0,
        });
        let pipeline = |name, format| {
            device.create_render_pipeline(&RenderPipelineDescriptor {
                label: Some(name),
                layout: Some(&pipeline_layout),
                vertex: VertexState {
                    module: &shader,
                    entry_point: Some("vs"),
                    buffers: &[],
                    compilation_options: Default::default(),
                },
                primitive: Default::default(),
                depth_stencil: None,
                multisample: Default::default(),
                fragment: Some(FragmentState {
                    module: &shader,
                    entry_point: Some(name),
                    compilation_options: Default::default(),
                    targets: &[Some(ColorTargetState {
                        format,
                        blend: None,
                        write_mask: ColorWrites::ALL,
                    })],
                }),
                multiview_mask: None,
                cache: None,
            })
        };
        Self {
            pipelines: [
                pipeline("y_plane", TextureFormat::R8Unorm),
                pipeline("uv_plane", TextureFormat::Rg8Unorm),
            ],
            layout,
            cached: None,
        }
    }

    pub(super) fn bind(
        &mut self,
        device: &Device,
        config: Config,
        rgba: &Texture,
    ) -> Result<(), String> {
        // The cached wgpu handle can still have been destroyed by its owner.
        // SAFETY: only check that the backing resource is present, release
        // the destruction guard immediately and never touch its raw handle.
        if unsafe { rgba.as_hal::<Dx12>() }.is_none() {
            return Err("NVENC texture is not live on DX12".into());
        }
        if self.cached.as_ref().is_some_and(|(t, _)| t == rgba) {
            return Ok(());
        }
        if rgba.width() != config.width
            || rgba.height() != config.height
            || rgba.sample_count() != 1
            || rgba.depth_or_array_layers() != 1
            || rgba.dimension() != TextureDimension::D2
            || !matches!(
                rgba.format(),
                TextureFormat::Bgra8Unorm | TextureFormat::Rgba8Unorm
            )
            || !rgba.usage().contains(TextureUsages::TEXTURE_BINDING)
        {
            return Err(
                "NVENC requires a matching single-sample BGRA8/RGBA8 Unorm sampled texture".into(),
            );
        }
        // Two wgpu sessions can share a native ID3D12Device on one adapter.
        // Check wgpu ownership too, so a preview texture cannot enter export.
        rgba.as_core()
            .ok_or("not a native texture")?
            .same_device(device.as_core().as_deref().ok_or("not a native device")?)
            .map_err(|e| format!("foreign NVENC texture: {e}"))?;
        let view = rgba.create_view(&TextureViewDescriptor {
            mip_level_count: Some(1),
            usage: Some(TextureUsages::TEXTURE_BINDING),
            ..Default::default()
        });
        let bind = device.create_bind_group(&BindGroupDescriptor {
            label: Some("NVENC source"),
            layout: &self.layout,
            entries: &[BindGroupEntry {
                binding: 0,
                resource: BindingResource::TextureView(&view),
            }],
        });
        self.cached = Some((rgba.clone(), bind));
        Ok(())
    }

    pub(super) fn record(&self, commands: &mut CommandEncoder, output: &Planes) {
        for (pipeline, view) in self.pipelines.iter().zip(&output.views) {
            let mut pass = commands.begin_render_pass(&RenderPassDescriptor {
                label: Some("SDR to NV12"),
                color_attachments: &[Some(RenderPassColorAttachment {
                    view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: Operations {
                        load: LoadOp::Clear(Color::BLACK),
                        store: StoreOp::Store,
                    },
                })],
                ..Default::default()
            });
            pass.set_pipeline(pipeline);
            pass.set_bind_group(0, &self.cached.as_ref().expect("bind before record").1, &[]);
            pass.draw(0..3, 0..1);
        }
        // Dx12 maps PRESENT to COMMON. Keep the two planes under a single
        // tracker, and return them to COMMON before the fence signal.
        commands.transition_resources(
            std::iter::empty(),
            std::iter::once(TextureTransition {
                texture: &output.target,
                selector: None,
                state: TextureUses::PRESENT,
            }),
        );
    }
}
