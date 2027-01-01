use super::{
    Config, Packet, RateControl, Stats,
    convert::{Convert, Planes},
    driver::Session,
};
use std::collections::VecDeque;
use wgpu::{hal::api::Dx12, wgc::resource::ParentDevice};
use windows::{
    Win32::{
        Foundation::WAIT_OBJECT_0,
        Graphics::{Direct3D12::*, Dxgi::Common::*},
        System::Threading::{CreateEventW, WaitForSingleObject},
    },
    core::Owned,
};

const SLOTS: u32 = 4;

struct Slot {
    input: ID3D12Resource,
    output: ID3D12Resource,
    planes: Planes,
}

fn allocate(
    dev: &ID3D12Device,
    heap: D3D12_HEAP_TYPE,
    desc: D3D12_RESOURCE_DESC,
    state: D3D12_RESOURCE_STATES,
) -> Result<ID3D12Resource, String> {
    let props = D3D12_HEAP_PROPERTIES {
        Type: heap,
        CreationNodeMask: 1,
        VisibleNodeMask: 1,
        ..Default::default()
    };
    let mut resource = None;
    // SAFETY: descriptors below describe a committed DEFAULT NV12 image
    // or a row-major READBACK destination for compressed bitstream only.
    unsafe {
        dev.CreateCommittedResource(
            &props,
            D3D12_HEAP_FLAG_NONE,
            &desc,
            state,
            None,
            &mut resource,
        )
    }
    .map_err(|e| format!("NVENC committed resource: {e}"))?;
    resource.ok_or_else(|| "null D3D12 resource".into())
}

impl Slot {
    fn new(
        device: &wgpu::Device,
        raw: &ID3D12Device,
        cfg: Config,
        capacity: u32,
    ) -> Result<Self, String> {
        let base = D3D12_RESOURCE_DESC {
            SampleDesc: DXGI_SAMPLE_DESC {
                Count: 1,
                Quality: 0,
            },
            DepthOrArraySize: 1,
            MipLevels: 1,
            ..Default::default()
        };
        let input = allocate(
            raw,
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_DESC {
                Dimension: D3D12_RESOURCE_DIMENSION_TEXTURE2D,
                Width: u64::from(cfg.width),
                Height: cfg.height,
                Format: DXGI_FORMAT_NV12,
                Flags: D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET,
                ..base
            },
            D3D12_RESOURCE_STATE_COMMON,
        )?;
        let output = allocate(
            raw,
            D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_DESC {
                Dimension: D3D12_RESOURCE_DIMENSION_BUFFER,
                Width: u64::from(capacity),
                Height: 1,
                Layout: D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
                ..base
            },
            D3D12_RESOURCE_STATE_COPY_DEST,
        )?;
        let planes = Planes::new(device, cfg, input.clone());
        Ok(Self {
            input,
            output,
            planes,
        })
    }
}

struct Pending {
    slot: u32,
    fence: u64,
    pts: u64,
}

pub(super) struct Encoder {
    // Field order matters: unlock, unmap, unregister and destroy the driver
    // session before dropping the four textures, output buffers and fences.
    session: Session,
    slots: Vec<Slot>,
    ready: ID3D12Fence,
    done: ID3D12Fence,
    raw: ID3D12Device,
    commands: ID3D12CommandQueue,
    converter: Convert,
    device: wgpu::Device,
    queue: wgpu::Queue,
    pending: VecDeque<Pending>,
    available: usize,
    eos: bool,
    failed: bool,
    last_pts: Option<u64>,
    config: Config,
    capacity: u32,
    pub stats: Stats,
}

impl Encoder {
    pub(super) fn new(
        device: &wgpu::Device,
        queue: &wgpu::Queue,
        config: Config,
        rate: RateControl,
    ) -> Result<Self, String> {
        if device.adapter_info().vendor != 0x10de {
            return Err("NVENC requires an NVIDIA adapter".into());
        }
        if !device
            .features()
            .contains(wgpu::Features::TEXTURE_FORMAT_NV12)
        {
            return Err("NVENC needs the shared device's NV12 feature".into());
        }
        device
            .as_core()
            .ok_or("not a native device")?
            .check_is_valid()
            .map_err(|e| e.to_string())?;
        queue
            .as_core()
            .ok_or("not a native queue")?
            .same_device(device.as_core().as_deref().ok_or("not a native device")?)
            .map_err(|e| format!("foreign NVENC queue: {e}"))?;
        // SAFETY: retain COM references without assuming ownership of the
        // wgpu objects. Reject foreign queues instead of racing the producer.
        let (raw, commands, ready, done) = unsafe {
            let d = device.as_hal::<Dx12>().ok_or("NVENC requires DX12")?;
            let q = queue
                .as_hal::<Dx12>()
                .ok_or("NVENC requires a DX12 queue")?;
            if d.raw_queue() != q.as_raw() {
                return Err("foreign DX12 queue".into());
            }
            let fence = || {
                d.raw_device()
                    .CreateFence::<ID3D12Fence>(0, D3D12_FENCE_FLAG_NONE)
                    .map_err(|e| e.to_string())
            };
            (
                d.raw_device().clone(),
                q.as_raw().clone(),
                fence()?,
                fence()?,
            )
        };
        // NVENC recommends twice the size of the YUV input. All resource
        // allocations are bounded by the validated 4096² dimensions.
        let capacity = (config.width * config.height * 3).max(1 << 20);
        let mut slots = Vec::with_capacity(SLOTS as usize);
        let mut session = Session::new(&raw, config, rate, SLOTS)?;
        let errors = device.push_error_scope(wgpu::ErrorFilter::Validation);
        let converter = Convert::new(device);
        for i in 0..SLOTS {
            slots.push(Slot::new(device, &raw, config, capacity)?);
            let slot = &slots[i as usize];
            session.register(i, &slot.input, &slot.output, capacity, &ready, &done)?;
        }
        if let Some(e) = pollster::block_on(errors.pop()) {
            return Err(format!("NV12 target setup: {e}"));
        }
        Ok(Self {
            session,
            slots,
            ready,
            done,
            raw,
            commands,
            converter,
            device: device.clone(),
            queue: queue.clone(),
            pending: VecDeque::with_capacity(SLOTS as usize),
            available: 0,
            eos: false,
            failed: false,
            last_pts: None,
            config,
            capacity,
            stats: Stats::default(),
        })
    }

    fn wait(&self, value: u64) -> Result<(), String> {
        // SAFETY: a private event is closed on all paths; it belongs only to
        // this fence point. UINT64_MAX signifies a removed device, not success.
        unsafe {
            if self.done.GetCompletedValue() < value {
                let event =
                    Owned::new(CreateEventW(None, false, false, None).map_err(|e| e.to_string())?);
                self.done
                    .SetEventOnCompletion(value, *event)
                    .map_err(|e| e.to_string())?;
                if WaitForSingleObject(*event, 2000) != WAIT_OBJECT_0 {
                    return Err(format!(
                        "NVENC output fence {value} timed out (completed {}, input {})",
                        self.done.GetCompletedValue(),
                        self.ready.GetCompletedValue()
                    ));
                }
            }
            let complete = self.done.GetCompletedValue();
            if complete == u64::MAX || complete < value {
                return Err(format!(
                    "NVENC output fence failed: {:?}",
                    self.raw.GetDeviceRemovedReason()
                ));
            }
        }
        Ok(())
    }

    fn pop(&mut self) -> Result<Packet, String> {
        let pending = self.pending.front().ok_or("NVENC empty queue")?;
        if self.available == 0 {
            return Err("NVENC exceeded bounded reorder window".into());
        }
        self.wait(pending.fence)?;
        let packet = self.session.read(pending.slot, self.capacity)?;
        if self.stats.packets == 0 && !packet.keyframe {
            return Err("NVENC stream did not start with an IDR".into());
        }
        if packet.pts != pending.pts {
            return Err(format!(
                "NVENC unexpected PTS {} != {}",
                packet.pts, pending.pts
            ));
        }
        self.stats.output_fence = pending.fence;
        self.stats.packets += 1;
        self.stats.compressed_bytes += packet.data.len() as u64;
        self.pending.pop_front();
        self.available -= 1;
        Ok(packet)
    }

    pub(super) fn push(
        &mut self,
        commands: Option<wgpu::CommandEncoder>,
        rgba: &wgpu::Texture,
        pts: u64,
    ) -> Result<Vec<Packet>, String> {
        if self.eos || self.failed {
            return Err("NVENC session ended".into());
        }
        if self.last_pts.is_some_and(|old| pts <= old) {
            return Err("NVENC non-increasing PTS".into());
        }
        self.device
            .as_core()
            .ok_or("not a native device")?
            .check_is_valid()
            .map_err(|e| e.to_string())?;
        if let Some(ref cmd) = commands {
            cmd.as_core()
                .ok_or("not a native command encoder")?
                .same_device(
                    self.device
                        .as_core()
                        .as_deref()
                        .ok_or("not a native device")?,
                )
                .map_err(|e| format!("foreign NVENC command encoder: {e}"))?;
        }
        self.converter.bind(&self.device, self.config, rgba)?;
        // Fail closed after any partially-submitted frame; reusing the
        // slot at that point would race the driver or duplicate a packet.
        self.failed = true;
        let mut packets = Vec::new();
        if self.pending.len() == SLOTS as usize {
            packets.push(self.pop()?);
        }
        let i = (self.stats.submitted % u64::from(SLOTS)) as u32;
        let fence = self
            .stats
            .submitted
            .checked_add(1)
            .filter(|v| *v < u64::MAX)
            .ok_or("NVENC fence exhausted")?;
        let mut encoder =
            commands.unwrap_or_else(|| self.device.create_command_encoder(&Default::default()));
        self.converter
            .record(&mut encoder, &self.slots[i as usize].planes);
        self.queue
            .submit([encoder.finish()])
            .ok_or("NV12 submission rejected")?;
        // SAFETY: this is the same direct queue wgpu just submitted to.
        // NVENC waits on ready=fence and signals done=fence for this slot.
        unsafe { self.commands.Signal(&self.ready, fence) }.map_err(|e| e.to_string())?;
        if self.session.submit(i, fence, pts)? {
            self.available += 1;
        }
        self.pending.push_back(Pending {
            slot: i,
            fence,
            pts,
        });
        self.stats.submitted = fence;
        self.stats.peak_pending = self.stats.peak_pending.max(self.pending.len() as u32);
        self.last_pts = Some(pts);
        self.failed = false;
        Ok(packets)
    }

    pub(super) fn finish(&mut self) -> Result<Vec<Packet>, String> {
        if self.failed {
            return Err("NVENC session failed".into());
        }
        if self.eos {
            return Ok(Vec::new());
        }
        self.eos = true;
        self.failed = true;
        if self.stats.submitted != 0 {
            self.session.eos()?;
        }
        self.available = self.pending.len();
        let mut packets = Vec::with_capacity(self.available);
        while !self.pending.is_empty() {
            packets.push(self.pop()?);
        }
        self.failed = false;
        Ok(packets)
    }
}

impl Drop for Encoder {
    fn drop(&mut self) {
        // Cancellation may leave already queued work. The normal path
        // explicitly drains and returns packets before destruction.
        if self.pending.is_empty() {
            return;
        }
        if !self.failed {
            let _ = self.finish();
        }
        if !self.pending.is_empty() {
            // A later submission can fail with earlier slots still owned
            // by NVENC. Drain those writes before unmapping any resource.
            if !self.eos {
                let _ = self.session.eos();
            }
            if self.wait(self.stats.submitted).is_err() {
                self.session.abort();
            }
        }
    }
}
