//! Layer pictures held on the graphics card.
//!
//! Each picture is stored under a key chosen by the caller, together with a
//! hash of its content. Uploading a picture that is already there with the
//! same hash does nothing, so a still image or an unchanged caption costs one
//! upload however many frames it stays on screen.
//!
//! The pool has a memory budget. When an upload takes it over the budget, the
//! pictures that were used longest ago are dropped until it fits again.
//! Pictures uploaded or drawn since the last finished frame are never dropped:
//! the frame being prepared still needs them.

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};

// Replacing pixels in the same allocation must invalidate an old filtered
// card, even across pools with identical layer keys or user content hashes.
fn next_upload() -> u64 {
    static SERIAL: AtomicU64 = AtomicU64::new(1);
    SERIAL.fetch_add(1, Ordering::Relaxed)
}

use crate::{GpuContext, GpuError};

/// Byte order of the pixels handed to [`TexturePool::upload`]. Both carry
/// premultiplied alpha.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PixelFormat {
    /// What Qt's `Format_ARGB32_Premultiplied` holds on a little-endian machine.
    Bgra8Premultiplied,
    Rgba8Premultiplied,
}

/// Identical bytes can produce different pixels after interpreting their
/// plane layout, matrix, range, transfer or chroma sample position.
#[derive(Clone, Copy, PartialEq)]
pub(crate) enum Source {
    Pixels(PixelFormat),
    Yuv(crate::yuv::YuvLayout, tb_scene::ColorSpec),
}

/// What an upload did.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Upload {
    /// The picture was already there with the same content.
    Reused,
    /// New pixels were sent to the graphics card.
    Sent,
}

/// Counters for diagnostics and tests.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct PoolStats {
    pub textures: usize,
    pub used_bytes: u64,
    pub budget_bytes: u64,
    pub uploads: u64,
    pub reuses: u64,
    pub evictions: u64,
}

struct Entry {
    texture: wgpu::Texture,
    bind_group: wgpu::BindGroup,
    hash: u64,
    width: u32,
    height: u32,
    source: Source,
    bytes: u64,
    last_used: u64,
    upload_id: u64,
}

pub struct TexturePool {
    entries: HashMap<String, Entry>,
    budget_bytes: u64,
    used_bytes: u64,
    clock: u64,
    /// Clock value when the last frame finished. Anything used after it is
    /// part of the frame being prepared.
    frame_start: u64,
    uploads: u64,
    reuses: u64,
    evictions: u64,
}

impl TexturePool {
    pub fn new(budget_bytes: u64) -> Self {
        Self {
            entries: HashMap::new(),
            budget_bytes,
            used_bytes: 0,
            clock: 0,
            frame_start: 0,
            uploads: 0,
            reuses: 0,
            evictions: 0,
        }
    }

    pub fn set_budget(&mut self, budget_bytes: u64) {
        self.budget_bytes = budget_bytes;
        self.evict(None);
    }

    /// True when `key` holds a picture with this content hash, so the caller
    /// can skip producing the pixels at all.
    pub fn contains(&self, key: &str, hash: u64) -> bool {
        self.entries.get(key).is_some_and(|entry| entry.hash == hash)
    }

    /// Touch an exact resident surface before a foreign mutable buffer has to be copied.
    pub fn reuse(&mut self, key: &str, hash: u64, width: u32, height: u32, format: PixelFormat, bytes: usize) -> bool {
        let Some(entry) = self.entries.get_mut(key) else { return false };
        if entry.hash != hash || entry.width != width || entry.height != height || entry.source != Source::Pixels(format)
            || (width as usize).checked_mul(height as usize).and_then(|n| n.checked_mul(4)) != Some(bytes) {
            return false;
        }
        self.clock += 1;
        entry.last_used = self.clock;
        self.reuses += 1;
        true
    }

    /// Stores a picture under `key`.
    ///
    /// `pixels` is `width * height * 4` bytes, rows top to bottom with no
    /// padding. `hash` identifies the content; any value works as long as
    /// equal pictures get equal hashes and different pictures different ones.
    pub fn upload(
        &mut self,
        ctx: &GpuContext,
        key: &str,
        hash: u64,
        width: u32,
        height: u32,
        format: PixelFormat,
        pixels: &[u8],
    ) -> Result<Upload, GpuError> {
        ctx.check_size(width, height)?;
        let expected = width as usize * height as usize * 4;
        if pixels.len() != expected {
            return Err(GpuError::BadPixels { expected, found: pixels.len() });
        }
        self.store(ctx, key, hash, width, height, Source::Pixels(format), |texture| {
            write_pixels(ctx, texture, width, height, pixels);
            Ok(())
        })
    }

    /// The writer receives an allocated destination only on a cache miss.
    pub(crate) fn store(
        &mut self,
        ctx: &GpuContext,
        key: &str,
        hash: u64,
        width: u32,
        height: u32,
        source: Source,
        write: impl FnOnce(&wgpu::Texture) -> Result<(), GpuError>,
    ) -> Result<Upload, GpuError> {
        self.clock += 1;
        let now = self.clock;

        let same_shape = |entry: &Entry| entry.width == width && entry.height == height && entry.source == source;
        match self.entries.get_mut(key) {
            Some(entry) if entry.hash == hash && same_shape(entry) => {
                entry.last_used = now;
                self.reuses += 1;
                return Ok(Upload::Reused);
            }
            Some(entry) if same_shape(entry) => {
                // Same size: overwrite in place rather than allocate again.
                if let Err(error) = write(&entry.texture) {
                    // A failed conversion may already have changed the texture.
                    self.remove(key);
                    return Err(error);
                }
                entry.hash = hash;
                entry.upload_id = next_upload();
                entry.last_used = now;
                self.uploads += 1;
                return Ok(Upload::Sent);
            }
            _ => {}
        }

        if let Some(old) = self.entries.remove(key) {
            self.used_bytes -= old.bytes;
        }
        use wgpu::{TextureFormat as F, TextureUsages as U};
        let (format, usage) = match source {
            Source::Pixels(PixelFormat::Bgra8Premultiplied) => (F::Bgra8Unorm, U::COPY_DST),
            Source::Pixels(PixelFormat::Rgba8Premultiplied) => (F::Rgba8Unorm, U::COPY_DST),
            Source::Yuv(..) => (F::Rgba8Unorm, U::STORAGE_BINDING),
        };
        let texture = ctx.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("picture"),
            size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format,
            usage: U::TEXTURE_BINDING | usage,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        write(&texture)?;
        let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
        let bind_group = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("picture"),
            layout: &ctx.picture_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&view) },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&ctx.sampler) },
            ],
        });
        let bytes = u64::from(width) * u64::from(height) * 4;
        self.entries.insert(
            key.to_owned(),
            Entry { texture, bind_group, hash, width, height, source, bytes, last_used: now, upload_id: next_upload() },
        );
        self.used_bytes += bytes;
        self.uploads += 1;
        self.evict(Some(key));
        ctx.check_driver()?;
        Ok(Upload::Sent)
    }

    /// Drops a picture. Returns whether it was there.
    pub fn remove(&mut self, key: &str) -> bool {
        match self.entries.remove(key) {
            Some(entry) => {
                self.used_bytes -= entry.bytes;
                true
            }
            None => false,
        }
    }

    pub fn clear(&mut self) {
        self.entries.clear();
        self.used_bytes = 0;
    }

    pub fn stats(&self) -> PoolStats {
        PoolStats {
            textures: self.entries.len(),
            used_bytes: self.used_bytes,
            budget_bytes: self.budget_bytes,
            uploads: self.uploads,
            reuses: self.reuses,
            evictions: self.evictions,
        }
    }

    pub(crate) fn upload_id(&self, key: &str) -> Option<u64> {
        self.entries.get(key).map(|entry| entry.upload_id)
    }

    pub(crate) fn dimensions(&self, key: &str) -> Option<(u32, u32)> {
        self.entries.get(key).map(|entry| (entry.width, entry.height))
    }

    pub(crate) fn matches_color(&self, key: &str, expected: tb_scene::ColorSpec) -> bool {
        self.entries.get(key).is_some_and(|entry| match entry.source {
            Source::Pixels(_) => true, // decoded by the existing display converter
            Source::Yuv(_, spec) => spec == expected,
        })
    }

    /// The bind group to draw `key` with, marking the picture as used now.
    pub(crate) fn picture(&mut self, key: &str) -> Option<wgpu::BindGroup> {
        self.clock += 1;
        let now = self.clock;
        self.entries.get_mut(key).map(|entry| {
            entry.last_used = now;
            entry.bind_group.clone()
        })
    }

    /// Called when a frame has been drawn: what it used may be dropped by
    /// later uploads if memory runs short.
    pub(crate) fn finish_frame(&mut self) {
        self.frame_start = self.clock;
    }

    fn evict(&mut self, keep: Option<&str>) {
        while self.used_bytes > self.budget_bytes {
            let victim = self
                .entries
                .iter()
                .filter(|(key, entry)| entry.last_used <= self.frame_start && Some(key.as_str()) != keep)
                .min_by_key(|(_, entry)| entry.last_used)
                .map(|(key, _)| key.clone());
            let Some(key) = victim else {
                // Everything left belongs to the frame being prepared. Going
                // over the budget for one frame is better than a missing layer.
                break;
            };
            if let Some(entry) = self.entries.remove(&key) {
                self.used_bytes -= entry.bytes;
                self.evictions += 1;
            }
        }
    }
}

fn write_pixels(ctx: &GpuContext, texture: &wgpu::Texture, width: u32, height: u32, pixels: &[u8]) {
    ctx.queue.write_texture(
        wgpu::TexelCopyTextureInfo {
            texture,
            mip_level: 0,
            origin: wgpu::Origin3d::ZERO,
            aspect: wgpu::TextureAspect::All,
        },
        pixels,
        wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(width * 4), rows_per_image: Some(height) },
        wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
    );
}
