//! Borrow an MF decode surface without making a second copy in video memory.
//!
//! The decoder uses a native D3D11 device. Unwrapping its own DPB would make
//! reference pictures unavailable to the decoder. Instead open the allocation
//! read-only through a separate 11-on-12 device. It never renders or decodes.
//! All slices of an array share one unwrapped object. Only the final owner,
//! after wgpu's texture drop callback, returns that object to 11-on-12.
use super::interop::OwnedHandle;
use std::{
    collections::VecDeque,
    sync::{Arc, Weak},
};
use windows::{
    Win32::{
        Foundation::WAIT_OBJECT_0,
        Graphics::{
            Direct3D11::*,
            Direct3D11on12::{D3D11On12CreateDevice, ID3D11On12Device2},
            Direct3D12::*,
            Dxgi::{Common::DXGI_FORMAT_NV12, IDXGIResource},
        },
        Media::MediaFoundation::{IMFSample, MF_VERSION, MFSTARTUP_FULL, MFShutdown, MFStartup},
        System::{
            Com::{
                CO_MTA_USAGE_COOKIE, COINIT_MULTITHREADED, CoDecrementMTAUsage,
                CoIncrementMTAUsage, CoInitializeEx, CoUninitialize,
            },
            Threading::{CreateEventW, WaitForSingleObject},
        },
    },
    core::{AgileReference, IUnknown, Interface},
};

// A submitted frame can outlive its decoder's MTA thread. Keep COM and MF
// alive until the last sample is returned, even on a non-COM render thread.
struct Platform(CO_MTA_USAGE_COOKIE);

// SAFETY: COM explicitly permits pairing CoIncrementMTAUsage on one thread
// with CoDecrementMTAUsage on another. No code dereferences this opaque token.
unsafe impl Send for Platform {}
unsafe impl Sync for Platform {}

impl Platform {
    fn pin() -> windows::core::Result<Arc<Self>> {
        // SAFETY: called from the initialized decoder MTA, never an MF queue.
        unsafe {
            let token = CoIncrementMTAUsage()?;
            if let Err(e) = MFStartup(MF_VERSION, MFSTARTUP_FULL) {
                let _ = CoDecrementMTAUsage(token);
                return Err(e);
            }
            Ok(Arc::new(Self(token)))
        }
    }
}

impl Drop for Platform {
    fn drop(&mut self) {
        // SAFETY: the last owner is a decoder or presentation thread. The
        // outstanding sample references have already been released.
        unsafe {
            // A render thread can still be in COM's implicit MTA. Explicitly
            // bracket teardown so the apartment is released here. A caller
            // already in an STA retains its own initialization unchanged.
            let initialized = CoInitializeEx(None, COINIT_MULTITHREADED).is_ok();
            let _ = MFShutdown();
            let _ = CoDecrementMTAUsage(self.0);
            if initialized {
                CoUninitialize();
            }
        }
    }
}

pub(super) struct Lease {
    alias: Arc<Alias>,
    // Only the IUnknown identity needs to stay alive. IMFSample itself has
    // no registered proxy. This holder may be dropped by any wgpu thread.
    _hold: AgileReference<IUnknown>,
    _platform: Arc<Platform>,
}

impl Lease {
    pub fn texture(&self) -> ID3D12Resource {
        self.alias.resource.clone()
    }
}

struct Alias {
    device: ID3D11On12Device2,
    context: ID3D11DeviceContext,
    texture: ID3D11Texture2D,
    resource: ID3D12Resource,
    pending: Option<(ID3D12Fence, u64)>,
}

impl Drop for Alias {
    fn drop(&mut self) {
        // SAFETY: exactly one corresponding Unwrap. Successful users release
        // after their GPU work. Even if import timed out, pass its pending
        // completion fence back so 11-on-12 cannot reuse the texture early.
        unsafe {
            if let Some((fence, value)) = self.pending.take() {
                let _ =
                    self.device
                        .ReturnUnderlyingResource(&self.texture, 1, &value, &Some(fence));
            } else {
                let _ = self.device.ReturnUnderlyingResource(
                    &self.texture,
                    0,
                    std::ptr::null(),
                    std::ptr::null(),
                );
            }
            self.context.Flush();
        }
    }
}

/// One per decoder, never shared between source files. DXVA recycles a
/// small number of allocations. Opening the same KMT handle repeatedly
/// adds driver work and can repeatedly charge PDH Dedicated Usage for one
/// allocation. Only keep GPU views here, never the Lease or MF sample.
struct Views<T> {
    warm: VecDeque<(usize, u64, Arc<T>)>,
    // Eviction cannot invalidate outstanding GPU work. If a view is still
    // borrowed, reuse it rather than checking out the same resource twice.
    live: Vec<(usize, Weak<T>)>,
}

const MAX_VIEWS: usize = 16;
const MAX_VIEW_BYTES: u64 = 128 * 1024 * 1024;

impl<T> Views<T> {
    fn new() -> Self {
        Self {
            warm: VecDeque::new(),
            live: Vec::new(),
        }
    }

    fn get(&mut self, key: usize) -> Option<Arc<T>> {
        self.live.retain(|(_, weak)| weak.strong_count() != 0);
        if let Some(i) = self.warm.iter().position(|(id, _, _)| *id == key) {
            let item = self.warm.remove(i)?;
            let view = item.2.clone();
            self.warm.push_back(item);
            return Some(view);
        }
        self.live
            .iter()
            .find_map(|(id, weak)| if *id == key { weak.upgrade() } else { None })
    }

    fn insert(&mut self, key: usize, bytes: u64, view: &Arc<T>) {
        self.live.push((key, Arc::downgrade(view)));
        if bytes > MAX_VIEW_BYTES {
            return;
        }
        let mut total = self.warm.iter().map(|(_, n, _)| *n).sum::<u64>() + bytes;
        while total > MAX_VIEW_BYTES || self.warm.len() >= MAX_VIEWS {
            let Some((_, n, _)) = self.warm.pop_front() else {
                break;
            };
            total -= n;
        }
        self.warm.push_back((key, bytes, view.clone()));
    }
}

pub(super) struct Importer {
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    on12: ID3D11On12Device2,
    queue: ID3D12CommandQueue,
    fence: ID3D12Fence,
    next: u64,
    event: OwnedHandle,
    views: Views<Alias>,
    platform: Arc<Platform>,
}

impl Importer {
    pub fn new(target: &ID3D12Device) -> windows::core::Result<Self> {
        // SAFETY: the command queue is on the presenter's device, and the
        // immediate context is protected for callbacks on other threads.
        unsafe {
            let queue: ID3D12CommandQueue =
                target.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC::default())?;
            let (mut device, mut context) = (None, None);
            D3D11On12CreateDevice(
                target,
                D3D11_CREATE_DEVICE_BGRA_SUPPORT.0,
                None,
                Some(&[Some(queue.cast()?)]),
                0,
                Some(&mut device),
                Some(&mut context),
                None,
            )?;
            let device = device.unwrap();
            let context = context.unwrap();
            let _ = context
                .cast::<ID3D11Multithread>()?
                .SetMultithreadProtected(true);
            Ok(Self {
                on12: device.cast()?,
                device,
                context,
                queue,
                fence: target.CreateFence(0, D3D12_FENCE_FLAG_NONE)?,
                next: 0,
                event: OwnedHandle(CreateEventW(None, false, false, None)?),
                views: Views::new(),
                platform: Platform::pin()?,
            })
        }
    }

    pub fn borrow(&mut self, texture: &ID3D11Texture2D, sample: &IMFSample) -> Option<Lease> {
        let hold = AgileReference::new(&sample.cast::<IUnknown>().ok()?).ok()?;
        // SAFETY: the caller checked non-keyed SHARED, mip count, and NV12.
        // GetSharedHandle returns a borrowed KMT handle, never CloseHandle it.
        unsafe {
            let handle = texture
                .cast::<IDXGIResource>()
                .ok()?
                .GetSharedHandle()
                .ok()?;
            let key = handle.0 as usize;
            if let Some(alias) = self.views.get(key) {
                return Some(Lease {
                    alias,
                    _hold: hold,
                    _platform: self.platform.clone(),
                });
            }

            let mut opened: Option<ID3D11Texture2D> = None;
            self.device.OpenSharedResource(handle, &mut opened).ok()?;
            let opened = opened?;
            let resource = self
                .on12
                .UnwrapUnderlyingResource(&opened, &self.queue)
                .ok()?;
            let mut alias = Alias {
                device: self.on12.clone(),
                context: self.context.clone(),
                texture: opened,
                resource,
                pending: None,
            };

            // Unwrap may have queued work. Complete it on the importer queue
            // before the resource can be consumed on wgpu's separate queue.
            self.context.Flush();
            self.next += 1;
            self.queue.Signal(&self.fence, self.next).ok()?;
            alias.pending = Some((self.fence.clone(), self.next));
            if self.fence.GetCompletedValue() < self.next {
                self.fence
                    .SetEventOnCompletion(self.next, self.event.0)
                    .ok()?;
                if WaitForSingleObject(self.event.0, 100) != WAIT_OBJECT_0 {
                    return None;
                }
            }
            let done = self.fence.GetCompletedValue();
            let desc = alias.resource.GetDesc();
            if done == u64::MAX
                || done < self.next
                || desc.Format != DXGI_FORMAT_NV12
                || desc
                    .Flags
                    .contains(D3D12_RESOURCE_FLAG_DENY_SHADER_RESOURCE)
                || !desc
                    .Flags
                    .contains(D3D12_RESOURCE_FLAG_ALLOW_SIMULTANEOUS_ACCESS)
            {
                return None;
            }
            alias.pending = None;
            let alias = Arc::new(alias);
            // Count every slice, including coded padding, not just the
            // visible rectangle of the currently selected picture.
            let bytes =
                desc.Width * u64::from(desc.Height) * u64::from(desc.DepthOrArraySize) * 3 / 2;
            self.views.insert(key, bytes, &alias);
            Some(Lease {
                alias,
                _hold: hold,
                _platform: self.platform.clone(),
            })
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn imports_are_bounded_and_outstanding_views_survive_eviction() {
        let mut views = Views::new();
        let held = Arc::new(91);
        views.insert(1, MAX_VIEW_BYTES, &held);
        views.insert(2, MAX_VIEW_BYTES, &Arc::new(92));
        assert!(Arc::ptr_eq(&views.get(1).unwrap(), &held));
        drop(held);
        assert!(views.get(1).is_none());
        assert_eq!(*views.get(2).unwrap(), 92);
        for id in 3..=3 + MAX_VIEWS {
            views.insert(id, 1, &Arc::new(id));
        }
        assert_eq!(views.warm.len(), MAX_VIEWS);
        assert!(views.get(3).is_none());
        assert_eq!(*views.get(4).unwrap(), 4);
        views.insert(100, 1, &Arc::new(100));
        assert!(views.get(4).is_some());
        assert!(views.get(5).is_none());
        views.insert(101, MAX_VIEW_BYTES + 1, &Arc::new(101));
        assert!(views.get(101).is_none());
        assert!(Views::<usize>::new().get(4).is_none());
    }
}
