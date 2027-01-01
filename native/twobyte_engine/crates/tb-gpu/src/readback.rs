//! Double-buffered export. Enqueue after drawing; when both buffers are in
//! flight, take the oldest frame and send it to the encoder while the GPU
//! finishes the newer one. Drain the tail before closing the encoder.

use std::collections::VecDeque;
use std::sync::mpsc;
use std::time::Duration;

use crate::{GpuContext, GpuError, Renderer};

struct Pending {
    frame_index: u64,
    row: usize,
    pitch: usize,
    height: usize,
    buffer: wgpu::Buffer,
    submission: wgpu::SubmissionIndex,
    ready: mpsc::Receiver<Result<(), wgpu::BufferAsyncError>>,
    mapped: bool,
}

impl Pending {
    fn wait(&self, ctx: &GpuContext) -> Result<(), GpuError> {
        // Submitting the next frame can already have fired the callback.
        let result = match self.ready.try_recv() {
            Ok(result) => result,
            Err(mpsc::TryRecvError::Empty) => {
                ctx.wait_for(Some(self.submission.clone()))?;
                self.ready
                    .recv_timeout(Duration::from_millis(250))
                    .map_err(|error| ctx.fail(format!("readback callback failed: {error}")))?
            }
            Err(mpsc::TryRecvError::Disconnected) => return Err(ctx.fail("readback callback dropped".into())),
        };
        result.map_err(|error| ctx.fail(format!("readback mapping failed: {error}")))
    }
}

/// Each ring belongs to one device. Dropping a ring cancels delivery without
/// waiting: callbacks only own a sender and never touch the ring or its buffers.
#[derive(Default)]
pub struct ReadbackRing {
    device: Option<wgpu::Device>,
    pending: VecDeque<Pending>,
    idle: Vec<wgpu::Buffer>,
}

impl ReadbackRing {
    pub const CAPACITY: usize = 2;

    pub fn len(&self) -> usize {
        self.pending.len()
    }

    pub fn is_empty(&self) -> bool {
        self.pending.is_empty()
    }

    fn check_device(&self, ctx: &GpuContext) -> Result<(), GpuError> {
        if self.device.as_ref().is_some_and(|device| device != &ctx.device) {
            return Err(GpuError::Device("readback belongs to another device".into()));
        }
        ctx.check_driver()
    }

    /// Capture the current target before another render can overwrite it.
    /// A full ring refuses the new frame without consuming any queued frame.
    pub fn enqueue(&mut self, ctx: &GpuContext, renderer: &Renderer, frame_index: u64) -> Result<(), GpuError> {
        if renderer.device != ctx.device {
            return Err(GpuError::Device("renderer belongs to another device".into()));
        }
        let texture = renderer.frame_texture()?;
        let size = texture.size();
        let row = size.width as usize * 4;
        let pitch = row.next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT as usize);
        self.submit_copy(ctx, frame_index, row, pitch, size.height as usize, |encoder, buffer| {
            encoder.copy_texture_to_buffer(
                texture.as_image_copy(),
                wgpu::TexelCopyBufferInfo {
                    buffer,
                    layout: wgpu::TexelCopyBufferLayout {
                        offset: 0,
                        bytes_per_row: Some(pitch as u32),
                        rows_per_image: Some(size.height),
                    },
                },
                size,
            );
        })
    }

    /// Copy an already packed YUV frame. Only the GPU copy includes the
    /// alignment bytes at the end, never the payload sent to the encoder.
    pub(crate) fn enqueue_packed(
        &mut self,
        ctx: &GpuContext,
        buffer: &wgpu::Buffer,
        byte_len: usize,
        frame_index: u64,
    ) -> Result<(), GpuError> {
        let pitch = byte_len
            .checked_next_multiple_of(wgpu::COPY_BUFFER_ALIGNMENT as usize)
            .filter(|&size| size > 0 && size as u64 <= buffer.size())
            .ok_or_else(|| GpuError::BadPixels { expected: byte_len, found: buffer.size() as usize })?;
        if !buffer.usage().contains(wgpu::BufferUsages::COPY_SRC) {
            return Err(GpuError::Device("packed buffer cannot be copied".into()));
        }
        self.submit_copy(ctx, frame_index, byte_len, pitch, 1, |encoder, destination| {
            encoder.copy_buffer_to_buffer(buffer, 0, destination, 0, pitch as u64);
        })
    }

    fn submit_copy(
        &mut self,
        ctx: &GpuContext,
        frame_index: u64,
        row: usize,
        pitch: usize,
        height: usize,
        copy: impl FnOnce(&mut wgpu::CommandEncoder, &wgpu::Buffer),
    ) -> Result<(), GpuError> {
        self.check_device(ctx)?;
        if self.len() == Self::CAPACITY {
            return Err(GpuError::ReadbackFull);
        }
        let bytes = (pitch * height) as u64;
        if bytes > ctx.device.limits().max_buffer_size {
            return Err(GpuError::Device("readback exceeds the device buffer size limit".into()));
        }
        let buffer = match self.idle.pop() {
            Some(buffer) if buffer.size() == bytes => buffer,
            _ => ctx.device.create_buffer(&wgpu::BufferDescriptor {
                label: Some("stream-readback"),
                size: bytes,
                usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
                mapped_at_creation: false,
            }),
        };
        ctx.check_driver()?;
        let mut encoder =
            ctx.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("stream-copy") });
        copy(&mut encoder, &buffer);
        let submission = ctx.queue.submit([encoder.finish()]);
        ctx.check_driver()?;
        let submission = submission.ok_or_else(|| ctx.fail("readback was not submitted".into()))?;
        let (sender, ready) = mpsc::channel();
        buffer.map_async(wgpu::MapMode::Read, .., move |result| {
            let _ = sender.send(result);
        });
        self.device.get_or_insert_with(|| ctx.device.clone());
        self.pending.push_back(Pending { frame_index, row, pitch, height, buffer, submission, ready, mapped: false });
        Ok(())
    }

    /// Tightly packed BGRA8 (premultiplied) or YUV, paired with the original frame index.
    pub fn pop(&mut self, ctx: &GpuContext) -> Result<Option<(u64, Vec<u8>)>, GpuError> {
        let mut out = Vec::new();
        Ok(self.pop_into(ctx, &mut out)?.map(|id| (id, out)))
    }

    /// Reuse the caller's CPU allocation. No frame leaves the queue until
    /// its bytes have been copied and its GPU buffer successfully unmapped.
    pub fn pop_into(&mut self, ctx: &GpuContext, out: &mut Vec<u8>) -> Result<Option<u64>, GpuError> {
        self.wait_front(ctx)?;
        Ok(self
            .pop_ready(ctx, |pixels| {
                out.clear();
                out.extend_from_slice(pixels);
            })?
            .map(|(index, ())| index))
    }

    /// Wait without the interpreter lock. This is idempotent until the head
    /// is consumed. A caller cannot consume a different, still pending slot.
    pub fn wait_front(&mut self, ctx: &GpuContext) -> Result<bool, GpuError> {
        self.check_device(ctx)?;
        let Some(head) = self.pending.front_mut() else { return Ok(false) };
        if !head.mapped {
            head.wait(ctx)?;
            head.mapped = true;
        }
        Ok(true)
    }

    /// Copy an already mapped frame directly into the consumer's allocation.
    /// The callback must not retain the borrowed bytes after the unmap.
    pub fn pop_ready<T>(
        &mut self,
        ctx: &GpuContext,
        copy: impl FnOnce(&[u8]) -> T,
    ) -> Result<Option<(u64, T)>, GpuError> {
        self.check_device(ctx)?;
        let Some(head) = self.pending.front() else { return Ok(None) };
        if !head.mapped {
            return Ok(None);
        }
        let result = {
            let mapped = head
                .buffer
                .get_mapped_range(..)
                .map_err(|error| ctx.fail(format!("readback range failed: {error}")))?;
            if head.row == head.pitch || head.height == 1 {
                copy(&mapped[..head.row * head.height])
            } else {
                let mut out = Vec::with_capacity(head.row * head.height);
                for line in mapped.chunks_exact(head.pitch) {
                    out.extend_from_slice(&line[..head.row]);
                }
                copy(&out)
            }
        };
        head.buffer.unmap();
        ctx.check_driver().map_err(|error| ctx.fail(error.to_string()))?;
        let frame = self.pending.pop_front().expect("the mapped frame is still queued");
        self.idle.push(frame.buffer);
        Ok(Some((frame.frame_index, result)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::TexturePool;
    use tb_scene::CompScene;

    fn queued() -> Option<(GpuContext, Renderer, ReadbackRing)> {
        let ctx = match GpuContext::new(Default::default()) {
            Ok(ctx) => ctx,
            Err(error) if std::env::var_os("TB_GPU_TESTS_REQUIRED").is_none() => {
                eprintln!("skipped: {error}");
                return None;
            }
            Err(error) => panic!("a graphics adapter is required: {error}"),
        };
        let mut renderer = Renderer::new(&ctx);
        renderer.render(&ctx, &mut TexturePool::new(0), &CompScene::new(2, 2), Default::default()).unwrap();
        let mut ring = ReadbackRing::default();
        ring.enqueue(&ctx, &renderer, 0).unwrap();
        Some((ctx, renderer, ring))
    }

    #[test]
    fn pending_buffer_cannot_be_read_early_and_double_wait_does_not_consume_it() {
        let Some((ctx, _, mut ring)) = queued() else { return };
        assert_eq!(ring.pop_ready(&ctx, |p| p.len()).unwrap(), None);
        assert!(ring.wait_front(&ctx).unwrap());
        assert!(ring.wait_front(&ctx).unwrap());
        assert_eq!(ring.pop_ready(&ctx, |p| p.to_vec()).unwrap(), Some((0, vec![0; 16])));
        assert!(!ring.wait_front(&ctx).unwrap());
    }

    #[test]
    fn packed_yuv_discards_copy_padding_and_checks_bounds() {
        let Some((ctx, _, mut ring)) = queued() else { return };
        let source = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("test-yuv"),
            size: 8,
            usage: wgpu::BufferUsages::COPY_SRC | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        ctx.queue.write_buffer(&source, 0, &[16, 235, 16, 235, 128, 128, 99, 99]);
        for size in [0, 9, usize::MAX] {
            assert!(matches!(ring.enqueue_packed(&ctx, &source, size, 1), Err(GpuError::BadPixels { .. })));
        }
        ring.enqueue_packed(&ctx, &source, 6, 1).unwrap();
        assert_eq!(ring.pop(&ctx).unwrap(), Some((0, vec![0; 16])));
        assert_eq!(ring.pop(&ctx).unwrap(), Some((1, vec![16, 235, 16, 235, 128, 128])));
    }

    #[test]
    fn missing_callback_trips_device_even_when_it_arrives_late() {
        let Some((ctx, renderer, mut ring)) = queued() else { return };
        // Keep an actual submission in flight but withhold its notification.
        let (sender, ready) = mpsc::channel();
        ring.pending[0].ready = ready;
        let failure = ring.pop(&ctx).unwrap_err();
        assert!(matches!(&failure, GpuError::Driver(reason) if reason.contains("callback failed")));
        sender.send(Ok(())).unwrap();
        ctx.take_driver_errors();
        assert_eq!(ring.enqueue(&ctx, &renderer, 1), Err(failure.clone()));
        assert_eq!(ring.pop(&ctx), Err(failure.clone()));
        assert_eq!(ctx.wait(), Err(failure));
    }

    #[test]
    fn failed_mapping_cannot_be_reused() {
        let Some((ctx, renderer, mut ring)) = queued() else { return };
        let (sender, ready) = mpsc::channel();
        ring.pending[0].ready = ready;
        sender.send(Err(wgpu::BufferAsyncError)).unwrap();
        let failure = ring.pop(&ctx).unwrap_err();
        assert!(matches!(&failure, GpuError::Driver(reason) if reason.contains("mapping failed")));
        assert_eq!(ring.enqueue(&ctx, &renderer, 1), Err(failure));
    }

    #[test]
    fn device_lost_between_submit_and_pop_never_returns_stale_pixels() {
        let Some((ctx, renderer, mut ring)) = queued() else { return };
        let failure = ctx.fail("device lost".into());
        let mut out = vec![7; 16];
        assert_eq!(ring.pop_into(&ctx, &mut out), Err(failure.clone()));
        assert_eq!(out, vec![7; 16]);
        assert_eq!(ring.enqueue(&ctx, &renderer, 1), Err(failure));
    }
}
