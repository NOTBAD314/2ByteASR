use super::*;
use wgpu::util::DeviceExt;

pub(super) fn image<'a>(
    size: (u32, u32),
    format: TextureFormat,
    usage: wgpu::TextureUsages,
) -> wgpu::TextureDescriptor<'a> {
    wgpu::TextureDescriptor {
        label: Some("playback"),
        size: wgpu::Extent3d {
            width: size.0,
            height: size.1,
            depth_or_array_layers: 1,
        },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format,
        usage,
        view_formats: &[],
        texture_binding_view_dimension: None,
    }
}

pub(super) fn matrices(
    device: &wgpu::Device,
    (w, h, cw, ch): (u32, u32, u32, u32),
) -> [wgpu::Buffer; 4] {
    std::array::from_fn(|i| {
        let (kr, kb) = if i & 1 == 1 {
            (0.2126_f32, 0.0722)
        } else {
            (0.299, 0.114)
        };
        let kg = 1. - kr - kb;
        let (off, sy, sc) = if i & 2 == 2 {
            (0., 1., 1.)
        } else {
            (16. / 255., 255. / 219., 255. / 224.)
        };
        let m = [
            off,
            sy,
            128. / 255.,
            sc,
            2. * (1. - kr),
            -2. * kb * (1. - kb) / kg,
            -2. * kr * (1. - kr) / kg,
            2. * (1. - kb),
            w as f32 / cw as f32,
            h as f32 / ch as f32,
            0.5 / cw as f32,
            0.5 / ch as f32,
        ];
        let data: Vec<_> = m.into_iter().flat_map(f32::to_ne_bytes).collect();
        device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("YUV matrix"),
            contents: &data,
            usage: wgpu::BufferUsages::UNIFORM,
        })
    })
}

pub(super) fn style_buffer(
    device: &wgpu::Device,
    style: &crate::paint::Style,
    t: i64,
) -> wgpu::Buffer {
    let data: Vec<u8> = style
        .words(t)
        .into_iter()
        .flat_map(f32::to_ne_bytes)
        .collect();
    device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("clip placement and privacy covers"),
        contents: &data,
        usage: wgpu::BufferUsages::UNIFORM,
    })
}

pub(super) struct Picture {
    pub bind: wgpu::BindGroup,
    pub y: wgpu::TextureView,
    pub uv: wgpu::TextureView,
    pub coded: (u32, u32),
    pub shared: Option<wgpu::Texture>,
}

impl Presenter {
    pub(super) fn upload(
        &self,
        size: (u32, u32),
        fmt: TextureFormat,
        stride: u32,
        data: &[u8],
    ) -> wgpu::TextureView {
        let desc = image(
            size,
            fmt,
            wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        );
        let texture = self.device.create_texture(&desc);
        self.queue.write_texture(
            texture.as_image_copy(),
            data,
            wgpu::TexelCopyBufferLayout {
                offset: 0,
                bytes_per_row: Some(stride),
                rows_per_image: Some(size.1),
            },
            desc.size,
        );
        texture.create_view(&wgpu::TextureViewDescriptor {
            dimension: Some(if fmt == FORMAT {
                wgpu::TextureViewDimension::D2
            } else {
                wgpu::TextureViewDimension::D2Array
            }),
            ..Default::default()
        })
    }

    pub(super) fn bind(
        &mut self,
        frame: &Frame,
        _generation: u64,
        _current: Option<&std::sync::atomic::AtomicU64>,
        style: Option<&crate::paint::Style>,
    ) -> Result<Picture, String> {
        let (w, h) = (frame.width, frame.height);
        self.check_size((w, h))?;
        let n = w as usize * h as usize;
        let (y, uv, shared) = match &frame.pixels {
            Pixels::Nv12(data) => {
                if data.len() != n * 3 / 2 || (w | h) & 1 != 0 {
                    return Err("invalid NV12 rows".into());
                }
                (
                    self.upload((w, h), TextureFormat::R8Unorm, w, &data[..n]),
                    self.upload((w / 2, h / 2), TextureFormat::Rg8Unorm, w, &data[n..]),
                    None,
                )
            }
            #[cfg(windows)]
            Pixels::Shared(_) => {
                // A cached PTS may legitimately serve a new seek. Issue the
                // lease for the demand, then compare with the live transport.
                let lease = FrameLease::acquire(frame, _generation)?;
                let expected = _current.map_or(_generation, |v| {
                    v.load(std::sync::atomic::Ordering::Acquire)
                });
                let planes = lease.import(&self.device, expected)?;
                (planes.y, planes.uv, Some(planes.texture))
            }
        };
        let index = usize::from(frame.bt709) + 2 * usize::from(frame.full_range);
        let (cw, ch) = shared.as_ref().map_or((w, h), |t| (t.width(), t.height()));
        let key = (w, h, cw, ch);
        if self.matrices.len() > 8 {
            self.matrices.clear();
        }
        let buffers = self
            .matrices
            .entry(key)
            .or_insert_with(|| matrices(&self.device, key));
        let placement = style
            .filter(|s| {
                s.inverse != [1., 0., 0., 1., 0., 0.]
                    || s.opacity != 1.
                    || s.crop != [0., 0., 1., 1.]
                    || !s.covers.is_empty()
                    || s.protected
            })
            .map(|s| style_buffer(&self.device, s, frame.pts_us));
        let bind = self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("NV12 picture"),
            layout: &self.video.get_bind_group_layout(0),
            entries: &[
                wgpu::BindGroupEntry {
                    binding: 0,
                    resource: wgpu::BindingResource::TextureView(&y),
                },
                wgpu::BindGroupEntry {
                    binding: 1,
                    resource: wgpu::BindingResource::TextureView(&uv),
                },
                wgpu::BindGroupEntry {
                    binding: 2,
                    resource: wgpu::BindingResource::Sampler(&self.sampler),
                },
                wgpu::BindGroupEntry {
                    binding: 3,
                    resource: buffers[index].as_entire_binding(),
                },
                wgpu::BindGroupEntry {
                    binding: 5,
                    resource: placement
                        .as_ref()
                        .unwrap_or(&self.normal)
                        .as_entire_binding(),
                },
            ],
        });
        self.state.check()?;
        Ok(Picture {
            bind,
            shared,
            y,
            uv,
            coded: (cw, ch),
        })
    }
}
