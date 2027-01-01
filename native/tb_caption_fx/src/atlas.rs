//! A glyph tile holds exact raster coverage and subpixel outside distance.
//! Four independent, normalized Gaussian masks are baked on the GPU only on
//! admission. The two compute passes never sample across a tile boundary.
use crate::device::{Context, dispatch};
use crate::fonts::Mask;
use crate::layout::Layout;
use crate::scene::Cue;
use std::collections::HashMap;

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
struct Shape {
    pad: u32,
    needs_distance: bool,
    kernels: [[u32; 2]; 4],
}

pub(crate) struct Profile {
    shape: Shape,
    pub channels: Vec<Option<usize>>,
    pub motion: Option<usize>,
    pub soft_radius: f32,
}

impl Profile {
    pub fn new(cue: &Cue) -> Result<Self, String> {
        let mut kernels = Vec::new();
        let mut margin = 0_f32;
        let mut channels = Vec::new();
        for layer in &cue.layers {
            margin = margin.max(layer.radius + layer.blur * 1.5);
            if layer.blur <= 0. {
                channels.push(None);
            } else {
                let pair = [layer.blur.to_bits(), layer.radius.to_bits()];
                if !kernels.contains(&pair) {
                    kernels.push(pair);
                }
                channels.push(kernels.iter().position(|v| *v == pair));
            }
        }
        if kernels.len() > 4 {
            return Err("more than four independent Gaussian kernels".into());
        }
        let dynamic = cue.units.iter().any(|u| {
            u.frames.iter().any(|f| f.1[6] > 0. || f.1[7] > 0.)
                || u.cycle
                    .as_ref()
                    .is_some_and(|c| matches!(c.kind.as_str(), "loop_halo" | "loop_flicker"))
        }) || cue
            .tracks
            .iter()
            .any(|t| t.prop == "halo" || t.prop == "blur");
        let mut motion = None;
        let mut soft_radius = 0.;
        if dynamic {
            let preferred = cue.runs.first().map_or(8., |r| 0.2 * r.size).clamp(2., 64.);
            let mut channel = kernels.iter().position(|p| {
                p[1] == 0 && (f32::from_bits(p[0]) - preferred).abs() < preferred * 0.4
            });
            if channel.is_none() && kernels.len() < 4 {
                channel = Some(kernels.len());
                kernels.push([preferred.to_bits(), 0]);
            }
            let index = channel.unwrap_or(0);
            soft_radius = f32::from_bits(kernels[index][0]);
            margin = margin.max(1.5 * soft_radius);
            motion = Some(index);
        }
        let shape = Shape {
            pad: margin.ceil() as u32 + 2,
            needs_distance: cue.layers.iter().any(|layer| layer.radius > 0.),
            kernels: std::array::from_fn(|i| kernels.get(i).copied().unwrap_or_default()),
        };
        Ok(Self {
            shape,
            channels,
            motion,
            soft_radius,
        })
    }

    fn weights(&self) -> Vec<[f32; 4]> {
        let sigma = self.shape.kernels.map(|k| f32::from_bits(k[0]) * 0.5);
        let radius = sigma.iter().copied().fold(0., f32::max);
        let mut weights = Vec::new();
        if radius > 0. {
            for d in 0..=(3. * radius).ceil() as u32 {
                weights.push(sigma.map(|s| {
                    if s > 0. {
                        (-0.5 * (d as f32 / s).powi(2)).exp()
                    } else {
                        0.
                    }
                }));
            }
            for c in 0..4 {
                let total = weights[0][c] + 2. * weights[1..].iter().map(|w| w[c]).sum::<f32>();
                for row in &mut weights {
                    row[c] /= total.max(1.);
                }
            }
        }
        weights
    }
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct Tile {
    pub x: u32,
    pub y: u32,
    pub w: u32,
    pub h: u32,
    pub pad: u32,
}

#[repr(C)]
#[derive(Clone, Copy, bytemuck::Zeroable, bytemuck::Pod)]
struct BlurJob {
    bounds: [u32; 4],
    spread: [f32; 4],
    weights: [u32; 4],
}

#[derive(Default)]
struct Shelf {
    x: u32,
    y: u32,
    height: u32,
}

impl Shelf {
    fn place(&mut self, side: u32, mask: &Mask, pad: u32) -> Option<Tile> {
        let (w, h) = (mask.width + 2 * pad, mask.height + 2 * pad);
        if w > side || h > side {
            return None;
        }
        if self.x + w > side {
            self.x = 0;
            self.y += self.height;
            self.height = 0;
        }
        if self.y + h > side {
            return None;
        }
        let t = Tile {
            x: self.x,
            y: self.y,
            w,
            h,
            pad,
        };
        self.x += w;
        self.height = self.height.max(h);
        Some(t)
    }
}

// Lower envelope of squared distances to the covered pixels of one row.
// First along x and then y gives isotropic, round outside strokes in O(area).
fn distances(row: &mut [f32], sites: &mut Vec<usize>, boundaries: &mut Vec<f32>, tmp: &mut [f32]) {
    sites.clear();
    boundaries.clear();
    for (q, &v) in row.iter().enumerate() {
        if !v.is_finite() {
            continue;
        }
        let mut s = f32::NEG_INFINITY;
        while let Some(&p) = sites.last() {
            s = (v - row[p]) / (2. * (q - p) as f32) + (q + p) as f32 * 0.5;
            if s > *boundaries.last().unwrap() {
                break;
            }
            boundaries.pop();
            sites.pop();
        }
        sites.push(q);
        boundaries.push(s);
    }
    if sites.is_empty() {
        return;
    }
    let mut k = 0;
    for (q, out) in tmp.iter_mut().take(row.len()).enumerate() {
        while k + 1 < sites.len() && boundaries[k + 1] < q as f32 {
            k += 1;
        }
        let p = sites[k];
        *out = row[p] + (q as f32 - p as f32).powi(2);
    }
    row.copy_from_slice(&tmp[..row.len()]);
}

fn padded(data: &[u8], tile: Tile, channels: usize) -> Vec<u8> {
    let (w, h, pad) = (tile.w as usize, tile.h as usize, tile.pad as usize);
    let mut out = vec![0; w * h * channels];
    let pitch = (w - 2 * pad) * channels;
    for (i, row) in data.chunks_exact(pitch).enumerate() {
        let start = ((pad + i) * w + pad) * channels;
        out[start..start + pitch].copy_from_slice(row);
    }
    out
}

fn distance_map(mask: &Mask, tile: Tile) -> Vec<u8> {
    let (w, h, pad) = (tile.w as usize, tile.h as usize, tile.pad as usize);
    let mut rg = vec![0; w * h * 2];
    let mut dist = vec![f32::INFINITY; w * h];
    for (y, row) in mask.alpha.chunks_exact(mask.width as usize).enumerate() {
        for (x, &a) in row.iter().enumerate() {
            let k = (y + pad) * w + x + pad;
            if a > 0 {
                dist[k] = (1. - a as f32 / 255.).powi(2);
            }
        }
    }
    let (mut sites, mut bounds, mut tmp) = (vec![], vec![], vec![0.; w.max(h)]);
    for row in dist.chunks_exact_mut(w) {
        distances(row, &mut sites, &mut bounds, &mut tmp);
    }
    let mut column = vec![0.; h];
    for x in 0..w {
        for y in 0..h {
            column[y] = dist[y * w + x];
        }
        distances(&mut column, &mut sites, &mut bounds, &mut tmp);
        for (y, &d) in column.iter().enumerate() {
            // R+G are an unsigned 8.8-like encoding of the outside distance.
            // Both channels interpolate linearly, including across integers.
            let value = (d.sqrt().min(255.) * 255.).round() as u32;
            let k = (y * w + x) * 2;
            rg[k] = if x == 0 || x + 1 == w || y == 0 || y + 1 == h {
                255
            } else {
                (value / 255) as u8
            };
            rg[k + 1] = (value % 255) as u8;
        }
    }
    rg
}

fn upload(ctx: &Context, view: &wgpu::TextureView, t: Tile, channels: u32, data: &[u8]) {
    ctx.queue.write_texture(
        wgpu::TexelCopyTextureInfo {
            texture: view.texture(),
            mip_level: 0,
            origin: wgpu::Origin3d {
                x: t.x,
                y: t.y,
                z: 0,
            },
            aspect: wgpu::TextureAspect::All,
        },
        data,
        wgpu::TexelCopyBufferLayout {
            offset: 0,
            bytes_per_row: Some(t.w * channels),
            rows_per_image: Some(t.h),
        },
        wgpu::Extent3d {
            width: t.w,
            height: t.h,
            depth_or_array_layers: 1,
        },
    );
}

pub(crate) struct Atlas {
    side: u32,
    shelf: Shelf,
    tiles: HashMap<(u64, Shape), Tile>,
    pub distance: wgpu::TextureView,
    pub colors: Option<wgpu::TextureView>,
    pub base: wgpu::TextureView,
    temp: wgpu::TextureView,
    pub softened: wgpu::TextureView,
    horizontal: wgpu::ComputePipeline,
    vertical: wgpu::ComputePipeline,
    pub misses: u64,
}

impl Atlas {
    pub fn new(ctx: &Context, side: u32) -> Result<Self, String> {
        use wgpu::TextureFormat as F;
        use wgpu::TextureUsages as U;
        let sampled = |name, format| {
            ctx.texture(name, side, side, format, U::COPY_DST | U::TEXTURE_BINDING)
                .create_view(&Default::default())
        };
        let base = sampled("glyph coverage", F::R8Unorm);
        let distance = sampled("glyph stroke distance", F::Rg8Unorm);
        let blur = |name, fmt| {
            ctx.texture(
                name,
                side,
                side,
                fmt,
                U::TEXTURE_BINDING | U::STORAGE_BINDING,
            )
            .create_view(&Default::default())
        };
        let temp = blur("horizontal Gaussian", F::Rgba16Float);
        let softened = blur("glyph soft masks", F::Rgba8Unorm);
        let shader = ctx.shader("atlas Gaussian", include_str!("blur.wgsl"));
        ctx.state.check()?;
        let horizontal = ctx.compute(&shader, "horizontal");
        let vertical = ctx.compute(&shader, "vertical");
        ctx.state.check()?;
        Ok(Self {
            side,
            distance,
            colors: None,
            base,
            temp,
            softened,
            horizontal,
            vertical,
            tiles: HashMap::new(),
            shelf: Shelf::default(),
            misses: 0,
        })
    }

    pub fn tile(&self, id: u64, p: &Profile) -> Tile {
        self.tiles[&(id, p.shape)]
    }

    pub fn prepare(
        &mut self,
        ctx: &Context,
        encoder: &mut wgpu::CommandEncoder,
        items: &[(&Profile, &Layout)],
    ) -> Result<(), String> {
        // A full atlas is repacked once using just this frame's live set.
        // All older submissions already precede these uploads in the same queue.
        for attempt in 0..2 {
            if attempt > 0 {
                self.tiles.clear();
                self.shelf = Shelf::default();
            }
            let mut added = vec![];
            let mut full = false;
            'outer: for &(profile, layout) in items {
                for letter in &layout.letters {
                    let mask = &letter.mask;
                    if mask.alpha.as_slice() == [0] {
                        continue;
                    }
                    if let std::collections::hash_map::Entry::Vacant(entry) =
                        self.tiles.entry((mask.id, profile.shape))
                    {
                        let Some(tile) = self.shelf.place(self.side, mask, profile.shape.pad)
                        else {
                            full = true;
                            break 'outer;
                        };
                        entry.insert(tile);
                        added.push((mask, profile, tile));
                    }
                }
            }
            if full {
                continue;
            }
            if added.is_empty() {
                return Ok(());
            }
            let mut jobs = Vec::new();
            let mut weights = Vec::new();
            let mut ranges = HashMap::new();
            let (mut width, mut height) = (0, 0);
            for (mask, p, t) in added {
                self.misses += 1;
                upload(ctx, &self.base, t, 1, &padded(&mask.alpha, t, 1));
                // A soft shadow without spread reads only coverage. Its
                // potentially large blur margin needs no distance transform.
                if p.shape.needs_distance {
                    upload(ctx, &self.distance, t, 2, &distance_map(mask, t));
                }
                if let Some(rgba) = &mask.rgba {
                    // Match tile coordinates across independently filtered
                    // planes. Allocate the color atlas only on first use.
                    let colors = self.colors.get_or_insert_with(|| {
                        ctx.texture(
                            "premultiplied color glyphs",
                            self.side,
                            self.side,
                            wgpu::TextureFormat::Rgba8Unorm,
                            wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::TEXTURE_BINDING,
                        )
                        .create_view(&Default::default())
                    });
                    // Coverage lives in R8. Mixed glyphs use the fourth
                    // atlas channel for the text-brush weight instead.
                    let mut data = padded(rgba, t, 4);
                    if let Some(weights) = &mask.foreground {
                        for (pixel, k) in data
                            .as_chunks_mut::<4>()
                            .0
                            .iter_mut()
                            .zip(padded(weights, t, 1))
                        {
                            pixel[3] = k;
                        }
                    }
                    upload(ctx, colors, t, 4, &data);
                }
                let indices = *ranges.entry(p.shape).or_insert_with(|| {
                    let start = weights.len();
                    weights.extend(p.weights());
                    [start as u32, (weights.len() - start) as u32, 0, 0]
                });
                if indices[1] > 0 {
                    jobs.push(BlurJob {
                        bounds: [t.x, t.y, t.w, t.h],
                        spread: p.shape.kernels.map(|pair| f32::from_bits(pair[1])),
                        weights: indices,
                    });
                    width = width.max(t.w);
                    height = height.max(t.h);
                }
            }
            if !jobs.is_empty() {
                let job_buf = ctx.storage("atlas admissions", &jobs);
                let weight_buf = ctx.storage("Gaussian taps", &weights);
                for (pipeline, src, dst, first) in [
                    (&self.horizontal, &self.base, &self.temp, 0),
                    (&self.vertical, &self.temp, &self.softened, 2),
                ] {
                    let mut entries = vec![
                        wgpu::BindGroupEntry {
                            binding: first,
                            resource: wgpu::BindingResource::TextureView(src),
                        },
                        wgpu::BindGroupEntry {
                            binding: first + 1,
                            resource: wgpu::BindingResource::TextureView(dst),
                        },
                        wgpu::BindGroupEntry {
                            binding: 4,
                            resource: job_buf.as_entire_binding(),
                        },
                        wgpu::BindGroupEntry {
                            binding: 5,
                            resource: weight_buf.as_entire_binding(),
                        },
                    ];
                    if first == 0 {
                        entries.push(wgpu::BindGroupEntry {
                            binding: 6,
                            resource: wgpu::BindingResource::TextureView(&self.distance),
                        });
                    }
                    let group = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
                        label: Some("Gaussian pass"),
                        layout: &pipeline.get_bind_group_layout(0),
                        entries: &entries,
                    });
                    dispatch(
                        encoder,
                        pipeline,
                        &group,
                        [width.div_ceil(8), height.div_ceil(8), jobs.len() as u32],
                    );
                }
            }
            return ctx.state.check();
        }
        self.tiles.clear();
        self.shelf = Shelf::default();
        Err("visible glyph set exceeds atlas capacity".into())
    }
}

#[test]
fn radial_distance_and_gutter() {
    let mask = Mask {
        id: 1,
        width: 1,
        height: 1,
        alpha: vec![255],
        rgba: None,
        foreground: None,
    };
    let mut shelf = Shelf::default();
    let tile = shelf.place(11, &mask, 5).unwrap();
    assert!(shelf.place(9, &mask, 4).is_none());
    let values = distance_map(&mask, tile);
    let distance = |x: usize, y: usize| {
        let k = (11 * y + x) * 2;
        values[k] as f32 + values[k + 1] as f32 / 255.
    };
    assert_eq!(distance(5, 5), 0.);
    assert_eq!(distance(8, 9), 5.);
    assert!((distance(4, 4) - 2_f32.sqrt()).abs() < 0.005);
}
