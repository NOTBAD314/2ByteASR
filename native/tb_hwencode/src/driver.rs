//! Keep all C ABI calls here. Only the compressed output has a CPU pointer.
use super::{Config, Packet, RateControl};
use std::{
    ffi::{CStr, c_char, c_void},
    ptr::{NonNull, null},
    time::{Duration, Instant},
};
use windows::{Win32::Graphics::Direct3D12::*, core::Interface};

type Ptr = *mut c_void;

unsafe extern "C" {
    fn tb_nv_alloc(slots: u32) -> Ptr;
    fn tb_nv_error(session: Ptr) -> *const c_char;
    fn tb_nv_open(
        session: Ptr,
        device: Ptr,
        w: u32,
        h: u32,
        fps_num: u32,
        fps_den: u32,
        bitrate: u32,
        vbr: u32,
        maximum: u32,
        quality: u8,
    ) -> i32;
    fn tb_nv_register(
        session: Ptr,
        i: u32,
        texture: Ptr,
        buffer: Ptr,
        capacity: u32,
        ready: Ptr,
        done: Ptr,
    ) -> i32;
    fn tb_nv_submit(session: Ptr, i: u32, fence: u64, pts: u64) -> i32;
    fn tb_nv_lock(
        session: Ptr,
        i: u32,
        data: *mut *const u8,
        len: *mut u32,
        pts: *mut u64,
        key: *mut u32,
    ) -> i32;
    fn tb_nv_release(session: Ptr, i: u32) -> i32;
    fn tb_nv_eos(session: Ptr) -> i32;
    fn tb_nv_abort(session: Ptr);
    fn tb_nv_close(session: Ptr);
}

pub(super) struct Session(NonNull<c_void>);

// SAFETY: only one owner, all mutations need &mut self, no thread-local
// graphics context, callbacks or apartment-affine D3D11 interfaces.
unsafe impl Send for Session {}

impl Drop for Session {
    fn drop(&mut self) {
        // SAFETY: unique owner of this session. dx12::Encoder drops it
        // before its registered D3D12 objects. Handles partial construction.
        unsafe { tb_nv_close(self.0.as_ptr()) }
    }
}

impl Session {
    fn check(&self, status: i32) -> Result<bool, String> {
        if status < 0 {
            // SAFETY: error storage is internal to the live session, NUL-terminated.
            let msg = unsafe { CStr::from_ptr(tb_nv_error(self.0.as_ptr())) };
            Err(msg.to_string_lossy().into_owned())
        } else {
            Ok(status == 0)
        }
    }

    pub fn new(
        device: &ID3D12Device,
        config: Config,
        rate: RateControl,
        slots: u32,
    ) -> Result<Self, String> {
        let (vbr, maximum, quality) = match rate {
            RateControl::Constant => (0, config.bitrate, 0),
            RateControl::Variable { max_bitrate } => (1, max_bitrate, 0),
            RateControl::Quality(q) => (1, 0, q),
        };
        // SAFETY: on success the allocation is owned by Session from here on.
        let session =
            Self(NonNull::new(unsafe { tb_nv_alloc(slots) }).ok_or("NVENC allocation failed")?);
        // SAFETY: device belongs to the caller's DX12 session, retained by Encoder.
        session.check(unsafe {
            tb_nv_open(
                session.0.as_ptr(),
                device.as_raw(),
                config.width,
                config.height,
                config.fps_num,
                config.fps_den,
                config.bitrate,
                vbr,
                maximum,
                quality,
            )
        })?;
        Ok(session)
    }

    pub fn register(
        &mut self,
        i: u32,
        input: &ID3D12Resource,
        output: &ID3D12Resource,
        capacity: u32,
        ready: &ID3D12Fence,
        done: &ID3D12Fence,
    ) -> Result<(), String> {
        // SAFETY: resources were allocated on this session's device. Encoder
        // keeps both resources and both monotonic fences live until unregister.
        self.check(unsafe {
            tb_nv_register(
                self.0.as_ptr(),
                i,
                input.as_raw(),
                output.as_raw(),
                capacity,
                ready.as_raw(),
                done.as_raw(),
            )
        })?;
        Ok(())
    }

    pub fn submit(&mut self, i: u32, fence: u64, pts: u64) -> Result<bool, String> {
        // SAFETY: registered slot i is idle and the input signal is queued.
        self.check(unsafe { tb_nv_submit(self.0.as_ptr(), i, fence, pts) })
    }

    pub fn read(&mut self, i: u32, capacity: u32) -> Result<Packet, String> {
        let (mut data, mut len, mut pts, mut key) = (null(), 0, 0, 0);
        let start = Instant::now();
        // SAFETY: i is the oldest pending slot, its output fence has fired.
        // All out-parameters live across the call. Never lock a raw texture.
        while !self.check(unsafe {
            tb_nv_lock(self.0.as_ptr(), i, &mut data, &mut len, &mut pts, &mut key)
        })? {
            if start.elapsed() > Duration::from_secs(2) {
                return Err("NVENC compressed packet lock timeout".into());
            }
            std::thread::sleep(Duration::from_millis(1));
        }
        let packet = if data.is_null() || len == 0 || len > capacity {
            Err(format!("invalid encoded packet size: {len}"))
        } else {
            // SAFETY: the lock owns at least len readable compressed bytes;
            // make the packet independent before unlocking and recycling.
            let bytes = unsafe { std::slice::from_raw_parts(data, len as usize) };
            if !bytes.starts_with(&[0, 0, 1]) && !bytes.starts_with(&[0, 0, 0, 1]) {
                Err("NVENC returned a non-Annex-B packet".into())
            } else {
                Ok(Packet {
                    pts,
                    data: bytes.to_vec(),
                    keyframe: key != 0,
                })
            }
        };
        // SAFETY: this slot is locked above, and the borrowed slice is gone.
        self.check(unsafe { tb_nv_release(self.0.as_ptr(), i) })?;
        packet
    }

    pub fn abort(&mut self) {
        // SAFETY: terminal cleanup only, never re-enter this handle.
        unsafe { tb_nv_abort(self.0.as_ptr()) }
    }

    pub fn eos(&mut self) -> Result<(), String> {
        // SAFETY: one EOS per open encoder.
        self.check(unsafe { tb_nv_eos(self.0.as_ptr()) })?;
        Ok(())
    }
}
