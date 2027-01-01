//! MF/D3D11 -> wgpu/D3D12. Both devices must address the same adapter.
//! The native path leases a shared DXVA slice. Drivers without shareable
//! surfaces and frames beyond the available decoder pool use a single GPU
//! copy, never a CPU mapping or upload.
use super::alias::{Importer, Lease};
use crossbeam_queue::ArrayQueue;
use std::sync::{Arc, Weak};
use windows::{
    Win32::{
        Foundation::{CloseHandle, GENERIC_ALL, HANDLE, HMODULE, WAIT_OBJECT_0},
        Graphics::{
            Direct3D::D3D_DRIVER_TYPE_UNKNOWN,
            Direct3D11::*,
            Direct3D12::*,
            Dxgi::{
                Common::{DXGI_FORMAT_NV12, DXGI_SAMPLE_DESC},
                CreateDXGIFactory1, IDXGIAdapter, IDXGIFactory4,
            },
        },
        Media::MediaFoundation::{
            IMFDXGIBuffer, IMFDXGIDeviceManager, IMFSample, MFCreateDXGIDeviceManager,
        },
        System::Threading::{CreateEventW, WaitForSingleObject},
    },
    core::Interface,
};

type Pair = (ID3D11Texture2D, ID3D12Resource);
type Pool = ArrayQueue<Pair>;

/// Lease on a subresource of an NV12 texture. Recycle only when both the frame
/// ring and all wgpu submissions have let go. The small free list does not
/// retain an entire previous GOP after a seek or asset change.
pub struct GpuSurface {
    /// Coded dimensions may exceed the visible rectangle. Bind only the
    /// selected array layer, and retain the entire lease through GPU use.
    pub resource: ID3D12Resource,
    pub copied: bool,
    pub layer: u32,
    producer: Option<(ID3D11Fence, u64)>,
    owner: std::sync::OnceLock<Weak<wgpu::wgc::device::Device>>,
    recycle: Option<(Weak<Pool>, ID3D11Texture2D)>,
    _lease: Option<Lease>,
}

impl GpuSurface {
    /// All consumers of one lease must submit on the same logical device.
    /// A weak reference cannot keep the graphics loader alive in a cycle.
    pub(crate) fn bind_session(&self, device: &wgpu::Device) -> Result<(), String> {
        let owner = Arc::downgrade(&device.as_core().ok_or("no DX12 session")?);
        if !Weak::ptr_eq(self.owner.get_or_init(|| owner.clone()), &owner) {
            return Err("surface already belongs to another session".into());
        }
        Ok(())
    }

    /// Synchronous isolated IPC has already checked its fence in the worker.
    /// For local DXVA, verify the actual completed value again before import.
    pub(crate) fn producer_ready(&self) -> Result<Option<u64>, String> {
        let Some((fence, value)) = &self.producer else {
            return Ok(None);
        };
        // SAFETY: the surface owns a COM reference through this call.
        let done = unsafe { fence.GetCompletedValue() };
        if done == u64::MAX || done < *value {
            return Err("NV12 producer has not completed or was removed".into());
        }
        Ok(Some(*value))
    }

    pub(crate) fn isolated(&self) -> bool {
        self.producer.is_none()
    }

    /// The worker publishes only after its D3D11 signal has completed. The
    /// parent keeps a Weak<GpuSurface> for each slot to prevent early reuse.
    pub(super) fn from_isolated(resource: ID3D12Resource) -> Self {
        Self {
            resource,
            copied: true,
            layer: 0,
            producer: None,
            owner: Default::default(),
            recycle: None,
            _lease: None,
        }
    }
}

impl Drop for GpuSurface {
    fn drop(&mut self) {
        if let Some((weak, source)) = self.recycle.take()
            && let Some(pool) = weak.upgrade()
        {
            let _ = pool.push((source, self.resource.clone()));
        }
    }
}

pub(super) struct OwnedHandle(pub HANDLE);

impl Drop for OwnedHandle {
    fn drop(&mut self) {
        // SAFETY: only newly created event or shared NT handles enter here.
        unsafe {
            let _ = CloseHandle(self.0);
        }
    }
}

pub(super) struct Bridge {
    pub manager: IMFDXGIDeviceManager,
    device: ID3D11Device5,
    context: ID3D11DeviceContext4,
    target: ID3D12Device,
    fence: ID3D11Fence,
    next: u64,
    event: OwnedHandle,
    pool: Arc<Pool>,
    direct: Vec<Weak<GpuSurface>>,
    max_direct: usize,
    importer: Option<Importer>,
    pub fallback: Option<String>,
}

impl Bridge {
    pub fn new(target: ID3D12Device, shared_runtime: bool) -> windows::core::Result<Self> {
        // SAFETY: all output parameters are valid for the call. A fresh
        // manager owns its reset token. MF may call the immediate context
        // from its own work queues, so enable D3D multithread protection.
        unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory1()?;
            let adapter: IDXGIAdapter = factory.EnumAdapterByLuid(target.GetAdapterLuid())?;
            let (mut device, mut context) = (None, None);
            D3D11CreateDevice(
                &adapter,
                D3D_DRIVER_TYPE_UNKNOWN,
                HMODULE::default(),
                D3D11_CREATE_DEVICE_VIDEO_SUPPORT | D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut context),
            )?;
            let device: ID3D11Device5 = device.unwrap().cast()?;
            let context: ID3D11DeviceContext4 = context.unwrap().cast()?;
            let _ = context
                .cast::<ID3D11Multithread>()?
                .SetMultithreadProtected(true);
            let (mut token, mut manager) = (0, None);
            MFCreateDXGIDeviceManager(&mut token, &mut manager)?;
            let manager = manager.unwrap();
            manager.ResetDevice(&device, token)?;
            let mut fence = None;
            device.CreateFence(0, D3D11_FENCE_FLAG_NONE, &mut fence)?;
            let (importer, fallback) = match Importer::new(&target) {
                Ok(importer) => (Some(importer), None),
                Err(e) => (None, Some(format!("11-on-12 unavailable: {e}"))),
            };
            Ok(Self {
                importer,
                fallback,
                manager,
                device,
                context,
                target,
                fence: fence.unwrap(),
                next: 0,
                event: OwnedHandle(CreateEventW(None, false, false, None)?),
                pool: Arc::new(ArrayQueue::new(3)),
                direct: Vec::new(),
                // The runtime retains one current picture for clean grabs.
                // Leave the original three slots for W10's PTS lookahead.
                // Additional or reverse demand still uses bounded GPU copies.
                max_direct: if shared_runtime { 4 } else { 3 },
            })
        }
    }

    fn pair(&self, width: u32, height: u32) -> windows::core::Result<Pair> {
        // SAFETY: dimensions are already checked for NV12. Both interfaces
        // refer to the same resource; the NT handle is closed after import.
        unsafe {
            while let Some(pair) = self.pool.pop() {
                let desc = pair.1.GetDesc();
                if (desc.Width, desc.Height) == (u64::from(width), height) {
                    return Ok(pair);
                }
            }
            let heap = D3D12_HEAP_PROPERTIES {
                Type: D3D12_HEAP_TYPE_DEFAULT,
                CreationNodeMask: 1,
                VisibleNodeMask: 1,
                ..Default::default()
            };
            let desc = D3D12_RESOURCE_DESC {
                Dimension: D3D12_RESOURCE_DIMENSION_TEXTURE2D,
                Width: u64::from(width),
                Height: height,
                DepthOrArraySize: 1,
                MipLevels: 1,
                Format: DXGI_FORMAT_NV12,
                SampleDesc: DXGI_SAMPLE_DESC {
                    Count: 1,
                    Quality: 0,
                },
                // D3D11 OpenSharedResource1 requires render-target capability
                // on this NT-shared media surface, even for a copy-only writer.
                Flags: D3D12_RESOURCE_FLAG_ALLOW_SIMULTANEOUS_ACCESS
                    | D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET,
                ..Default::default()
            };
            let mut resource: Option<ID3D12Resource> = None;
            self.target.CreateCommittedResource(
                &heap,
                D3D12_HEAP_FLAG_SHARED,
                &desc,
                D3D12_RESOURCE_STATE_COMMON,
                None,
                &mut resource,
            )?;
            let resource = resource.unwrap();
            let handle = OwnedHandle(self.target.CreateSharedHandle(
                &resource,
                None,
                GENERIC_ALL.0,
                None,
            )?);
            Ok((self.device.OpenSharedResource1(handle.0)?, resource))
        }
    }

    fn complete(&mut self) -> Result<(), String> {
        // SAFETY: one decode thread, one fence. Do not hand a resource to
        // another device until DXVA (or the GPU copy) has actually completed.
        unsafe {
            self.next += 1;
            self.context
                .Signal(&self.fence, self.next)
                .map_err(|e| e.to_string())?;
            self.context.Flush();
            if self.fence.GetCompletedValue() < self.next {
                self.fence
                    .SetEventOnCompletion(self.next, self.event.0)
                    .map_err(|e| e.to_string())?;
                // DXVA can cross a 100 ms tick while two tracks seek under
                // encoder load. Check completion itself, never an event alone.
                let deadline = std::time::Instant::now() + std::time::Duration::from_millis(1100);
                while self.fence.GetCompletedValue() < self.next {
                    self.device
                        .GetDeviceRemovedReason()
                        .map_err(|e| format!("DXVA device removed: {e}"))?;
                    let remaining = deadline.saturating_duration_since(std::time::Instant::now());
                    if remaining.is_zero() {
                        let done = self.fence.GetCompletedValue();
                        if done >= self.next {
                            break;
                        }
                        return Err(format!("D3D11 video fence timeout at {done}/{}", self.next));
                    }
                    let status = WaitForSingleObject(
                        self.event.0,
                        remaining.as_millis().clamp(1, 25) as u32,
                    );
                    if status != WAIT_OBJECT_0 && status != windows::Win32::Foundation::WAIT_TIMEOUT
                    {
                        return Err(windows::core::Error::from_thread().to_string());
                    }
                }
            }
            let done = self.fence.GetCompletedValue();
            if done < self.next || done == u64::MAX {
                return Err("D3D11 device removed during decode".into());
            }
            Ok(())
        }
    }
    pub fn publish(
        &mut self,
        sample: &IMFSample,
        buffer: &IMFDXGIBuffer,
        width: u32,
        height: u32,
        visible: bool,
    ) -> Result<Arc<GpuSurface>, String> {
        // SAFETY: GetResource returns a retained texture reference for the
        // specified IID. Validate array index, format and extents before copy.
        unsafe {
            let mut raw = std::ptr::null_mut();
            buffer
                .GetResource(&ID3D11Texture2D::IID, &mut raw)
                .map_err(|e| e.to_string())?;
            if raw.is_null() {
                return Err("null DXGI video texture".into());
            }
            let source = ID3D11Texture2D::from_raw(raw);
            let index = buffer.GetSubresourceIndex().map_err(|e| e.to_string())?;
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            source.GetDesc(&mut desc);
            if desc.Format != DXGI_FORMAT_NV12
                || desc.Width < width
                || desc.Height < height
                || desc.MipLevels != 1
                || index >= desc.ArraySize
                || desc.SampleDesc.Count != 1
                || source
                    .GetDevice()
                    .and_then(|d| d.cast::<ID3D11Device5>())
                    .map_err(|e| e.to_string())?
                    != self.device
            {
                return Err("unsupported DXGI source layout".into());
            }
            self.direct.retain(|weak| weak.strong_count() > 0);
            // DXVA keeps reference frames in its own pool. A full reverse
            // cache must never keep all output samples checked out.
            if visible
                && self.direct.len() < self.max_direct
                && desc.MiscFlags & D3D11_RESOURCE_MISC_SHARED.0 as u32 != 0
                && desc.MiscFlags
                    & (D3D11_RESOURCE_MISC_SHARED_KEYEDMUTEX.0
                        | D3D11_RESOURCE_MISC_SHARED_NTHANDLE.0) as u32
                    == 0
                && self.importer.is_some()
            {
                self.complete()?;
                if let Some(lease) = self
                    .importer
                    .as_mut()
                    .and_then(|v| v.borrow(&source, sample))
                {
                    let surface = Arc::new(GpuSurface {
                        resource: lease.texture(),
                        copied: false,
                        layer: index,
                        producer: Some((self.fence.clone(), self.next)),
                        owner: Default::default(),
                        recycle: None,
                        _lease: Some(lease),
                    });
                    self.direct.push(Arc::downgrade(&surface));
                    return Ok(surface);
                }
                // Do not repeat a failed import or wait every frame.
                self.importer = None;
                self.fallback = Some("DXVA surface import failed; using GPU copy".into());
            } else if self.importer.is_some()
                && desc.MiscFlags & D3D11_RESOURCE_MISC_SHARED.0 as u32 == 0
            {
                self.importer = None;
                self.fallback = Some("DXVA allocator did not expose shareable textures".into());
            }
            let (dest, resource) = self
                .pair(width, height)
                .map_err(|e| format!("D3D12 NV12 sharing: {e}"))?;
            let region = D3D11_BOX {
                right: width,
                bottom: height,
                back: 1,
                ..Default::default()
            };
            self.context
                .CopySubresourceRegion(&dest, 0, 0, 0, 0, &source, index, Some(&region));
            self.complete()?;
            Ok(Arc::new(GpuSurface {
                resource,
                copied: true,
                layer: 0,
                producer: Some((self.fence.clone(), self.next)),
                owner: Default::default(),
                recycle: Some((Arc::downgrade(&self.pool), dest)),
                _lease: None,
            }))
        }
    }
}
