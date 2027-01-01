//! The worker owns the MFT. No D3D12 or wgpu device is created here.
use super::*;
use crate::decoder::mf;
use windows::{
    Win32::{
        Foundation::{LUID, WAIT_OBJECT_0},
        Graphics::{
            Direct3D::D3D_DRIVER_TYPE_UNKNOWN,
            Direct3D11::*,
            Dxgi::{CreateDXGIFactory1, IDXGIAdapter, IDXGIFactory4},
        },
        Media::MediaFoundation::{
            IMFDXGIBuffer, IMFDXGIDeviceManager, IMFSample, MFCreateDXGIDeviceManager,
        },
        System::Threading::{CreateEventW, WaitForSingleObject},
    },
    core::Interface,
};

struct Output {
    manager: IMFDXGIDeviceManager,
    device: ID3D11Device5,
    context: ID3D11DeviceContext4,
    slots: Vec<ID3D11Texture2D>,
    fence: ID3D11Fence,
    event: OwnedHandle,
    value: u64,
}

impl Output {
    fn new(luid: LUID) -> windows::core::Result<Self> {
        // SAFETY: this thread owns a live MF runtime. MF may access DXVA
        // from a work queue, hence the explicit multithread protection.
        unsafe {
            let adapter: IDXGIAdapter =
                CreateDXGIFactory1::<IDXGIFactory4>()?.EnumAdapterByLuid(luid)?;
            let (mut d, mut c) = (None, None);
            D3D11CreateDevice(
                &adapter,
                D3D_DRIVER_TYPE_UNKNOWN,
                HMODULE::default(),
                D3D11_CREATE_DEVICE_VIDEO_SUPPORT | D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut d),
                None,
                Some(&mut c),
            )?;
            let device: ID3D11Device5 = d.unwrap().cast()?;
            let context: ID3D11DeviceContext4 = c.unwrap().cast()?;
            let _ = context
                .cast::<ID3D11Multithread>()?
                .SetMultithreadProtected(true);
            let (mut token, mut manager) = (0, None);
            MFCreateDXGIDeviceManager(&mut token, &mut manager)?;
            let manager = manager.unwrap();
            manager.ResetDevice(&device, token)?;
            let mut fence = None;
            device.CreateFence(0, D3D11_FENCE_FLAG_NONE, &mut fence)?;
            Ok(Self {
                device,
                context,
                manager,
                slots: Vec::new(),
                fence: fence.unwrap(),
                value: 0,
                event: OwnedHandle(CreateEventW(None, false, false, None)?),
            })
        }
    }

    fn register(
        &mut self,
        slot: usize,
        handle: Option<usize>,
        size: (u32, u32),
    ) -> Result<(), String> {
        if let Some(raw) = handle {
            if slot != self.slots.len() || slot >= MAX_SLOTS || raw == 0 {
                return Err("invalid HEVC slot grant".into());
            }
            // SAFETY: this is the transfer of a duplicate NT resource
            // handle from our parent. OpenSharedResource1 keeps its own ref.
            unsafe {
                let handle = OwnedHandle(HANDLE(raw as *mut _));
                let texture: ID3D11Texture2D = self
                    .device
                    .OpenSharedResource1(handle.0)
                    .map_err(|e| format!("HEVC slot import: {e}"))?;
                let mut d = D3D11_TEXTURE2D_DESC::default();
                texture.GetDesc(&mut d);
                if d.Format != DXGI_FORMAT_NV12
                    || (d.Width, d.Height) != size
                    || d.MipLevels != 1
                    || d.ArraySize != 1
                    || d.SampleDesc.Count != 1
                {
                    return Err("incompatible HEVC slot".into());
                }
                self.slots.push(texture);
            }
        }
        if slot >= self.slots.len() {
            return Err("unknown HEVC slot".into());
        }
        Ok(())
    }

    fn copy(
        &mut self,
        sample: &IMFSample,
        slot: usize,
        (width, height): (u32, u32),
    ) -> Result<(), Box<dyn std::error::Error>> {
        // SAFETY: keep the source sample alive through completion. Crop
        // coded padding only; reject every non-DXGI or non-NV12 layout.
        unsafe {
            let buf: IMFDXGIBuffer = sample.GetBufferByIndex(0)?.cast()?;
            let mut raw = std::ptr::null_mut();
            buf.GetResource(&ID3D11Texture2D::IID, &mut raw)?;
            if raw.is_null() {
                return Err("null HEVC DXGI texture".into());
            }
            let src = ID3D11Texture2D::from_raw(raw);
            let index = buf.GetSubresourceIndex()?;
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            src.GetDesc(&mut desc);
            if desc.Format != DXGI_FORMAT_NV12
                || desc.Width < width
                || desc.Height < height
                || desc.MipLevels != 1
                || index >= desc.ArraySize
                || desc.SampleDesc.Count != 1
                || src.GetDevice()?.cast::<ID3D11Device5>()? != self.device
            {
                return Err("unexpected HEVC surface".into());
            }
            let region = D3D11_BOX {
                right: width,
                bottom: height,
                back: 1,
                ..Default::default()
            };
            self.context.CopySubresourceRegion(
                &self.slots[slot],
                0,
                0,
                0,
                0,
                &src,
                index,
                Some(&region),
            );
            self.value += 1;
            self.context.Signal(&self.fence, self.value)?;
            self.context.Flush();
            if self.fence.GetCompletedValue() < self.value {
                self.fence.SetEventOnCompletion(self.value, self.event.0)?;
                // A delayed wake (or an interrupt near the timeout) alone
                // does not tell us which GPU command completed. The fence
                // value is authoritative. Bound the wait inside the outer
                // request timeout and check device removal while waiting.
                let deadline = Instant::now() + Duration::from_millis(1100);
                while self.fence.GetCompletedValue() < self.value {
                    self.device.GetDeviceRemovedReason()?;
                    let left = deadline.saturating_duration_since(Instant::now());
                    if left.is_zero() {
                        let done = self.fence.GetCompletedValue();
                        if done >= self.value {
                            break;
                        }
                        return Err(
                            format!("HEVC copy fence timeout at {done}/{}", self.value).into()
                        );
                    }
                    let status =
                        WaitForSingleObject(self.event.0, left.as_millis().clamp(1, 25) as u32);
                    if status != WAIT_OBJECT_0 && status != windows::Win32::Foundation::WAIT_TIMEOUT
                    {
                        return Err(windows::core::Error::from_thread().into());
                    }
                }
            }
            let done = self.fence.GetCompletedValue();
            if done == u64::MAX || done < self.value {
                return Err("HEVC device removed".into());
            }
            Ok(())
        }
    }
}

pub(super) fn serve() -> Result<(), String> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 5 || args[1] != VERSION {
        return Err("invalid HEVC worker arguments".into());
    }
    let id = LUID {
        HighPart: args[2].parse().map_err(|_| "invalid adapter")?,
        LowPart: args[3].parse().map_err(|_| "invalid adapter")?,
    };
    let _runtime = mf::Runtime::start().map_err(|e| e.to_string())?;
    let mut output = Output::new(id).map_err(|e| format!("HEVC DXVA: {e}"))?;
    let mut reader = mf::Reader::new(
        &args[4],
        None,
        Some(&output.manager),
        Some(windows::Win32::Media::MediaFoundation::MFVideoFormat_HEVC),
        Arc::new(AtomicBool::new(false)),
    )?;
    // The first sample may announce a display aperture distinct from the
    // codec's padded extent. Keep that sample for the first output request.
    reader.seek(0)?;
    let size = reader.visible();
    let mut input = std::io::stdin().lock();
    let mut out = std::io::stdout().lock();
    write_packet(&mut out, &Reply::Ready(size.0, size.1))?;
    while let Some(request) = read_packet::<Request>(&mut input)? {
        let reply = match request {
            Request::Seek(target) => {
                reader.seek(target)?;
                Reply::Sought
            }
            Request::Next {
                slot,
                handle,
                preroll,
            } => {
                output.register(slot, handle, size)?;
                if let Some(target) = preroll {
                    reader.preroll_to(target);
                }
                if let Some((sample, pts_us)) = reader.next_sample()? {
                    if reader.visible() != size {
                        return Err("HEVC resolution changed".into());
                    }
                    output
                        .copy(&sample, slot, size)
                        .map_err(|e| format!("HEVC GPU copy: {e}"))?;
                    let duration_us =
                        mf::to_us(unsafe { sample.GetSampleDuration() }.unwrap_or(0)).max(0);
                    let (bt709, full_range) = reader.color();
                    Reply::Frame {
                        slot,
                        pts_us,
                        duration_us,
                        bt709,
                        full_range,
                        keyframe: reader.keyframe(pts_us),
                    }
                } else {
                    Reply::Eof
                }
            }
        };
        write_packet(&mut out, &reply)?;
    }
    Ok(())
}
