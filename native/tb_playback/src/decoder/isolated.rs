//! Isolate only the system HEVC MFT. The application owns an NV12 slot pool
//! on its existing DX12 device. The worker opens those allocations on the
//! same adapter's D3D11 device. IPC carries commands and timestamps, no pixels.
//! A slot is writable again only after the frame ring AND the last submitted
//! texture lease have dropped their Arc. Decoder death cannot revoke the
//! application's allocation, and a timeout permanently retires the channel.
mod worker;

use super::{DecoderBackend, Frame, GpuSurface, Pixels, frame_size, interop::OwnedHandle};
use crossbeam_channel::{Receiver, RecvTimeoutError, bounded};
use serde::{Deserialize, Serialize};
use std::{
    ffi::OsString,
    io::{BufRead, BufReader, Read, Write},
    os::windows::{ffi::OsStringExt, io::AsRawHandle, process::CommandExt},
    path::PathBuf,
    process::{Child, ChildStdin, Command, Stdio},
    sync::{
        Arc, Weak,
        atomic::{AtomicBool, Ordering},
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};
use windows::{
    Win32::{
        Foundation::{DUPLICATE_SAME_ACCESS, DuplicateHandle, GENERIC_ALL, HANDLE, HMODULE},
        Graphics::{
            Direct3D12::*,
            Dxgi::Common::{DXGI_FORMAT_NV12, DXGI_SAMPLE_DESC},
        },
        System::{LibraryLoader::*, Threading::GetCurrentProcess},
    },
    core::PCWSTR,
};

const VERSION: &str = "--tb-hevc-mf-dxva-v1";
const MAX_MESSAGE: u64 = 4096;
// W10's reverse ring can hold 128 frames or 384 MiB. Allow headroom for
// pending GPU submissions without permitting unbounded growth on a stall.
const MAX_SLOTS: usize = 144;
const MAX_BYTES: usize = 640 * 1024 * 1024;

#[derive(Serialize, Deserialize)]
enum Request {
    Seek(i64),
    Next {
        slot: usize,
        handle: Option<usize>,
        preroll: Option<i64>,
    },
}

#[derive(Serialize, Deserialize)]
enum Reply {
    Ready(u32, u32),
    Sought,
    Frame {
        slot: usize,
        pts_us: i64,
        duration_us: i64,
        keyframe: bool,
        bt709: bool,
        full_range: bool,
    },
    Eof,
    Fault(String),
}

fn write_packet(stream: &mut impl Write, value: &impl Serialize) -> Result<(), String> {
    let mut bytes = serde_json::to_vec(value).map_err(|e| e.to_string())?;
    bytes.push(b'\n');
    if bytes.len() as u64 > MAX_MESSAGE {
        return Err("oversized HEVC control message".into());
    }
    stream
        .write_all(&bytes)
        .and_then(|_| stream.flush())
        .map_err(|e| format!("HEVC control write: {e}"))
}

fn read_packet<T: serde::de::DeserializeOwned>(
    stream: &mut impl BufRead,
) -> Result<Option<T>, String> {
    let mut line = Vec::with_capacity(192);
    let n = stream
        .take(MAX_MESSAGE)
        .read_until(b'\n', &mut line)
        .map_err(|e| format!("HEVC control read: {e}"))?;
    if n == 0 {
        return Ok(None);
    }
    if line.last() != Some(&b'\n') {
        return Err("truncated HEVC control message".into());
    }
    serde_json::from_slice(&line)
        .map(Some)
        .map_err(|e| format!("HEVC control schema: {e}"))
}

fn executable() -> Result<PathBuf, String> {
    let path = if let Some(override_path) = std::env::var_os("TWOBYTEASR_HEVC_WORKER") {
        PathBuf::from(override_path)
    } else {
        // Resolve relative to the native module, never PATH or the project.
        let mut module = HMODULE::default();
        let mut buf = vec![0u16; 32768];
        // SAFETY: FROM_ADDRESS interprets the second argument as an address
        // inside our loaded image, not as a string. Module is only borrowed.
        let n = unsafe {
            GetModuleHandleExW(
                GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS
                    | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                PCWSTR(executable as *const () as *const u16),
                &mut module,
            )
            .map_err(|e| e.to_string())?;
            GetModuleFileNameW(Some(module), &mut buf) as usize
        };
        if n == 0 || n == buf.len() {
            return Err("cannot locate HEVC worker module".into());
        }
        PathBuf::from(OsString::from_wide(&buf[..n])).with_file_name("tb_hevc_worker.exe")
    };
    if !path.is_absolute() || !path.is_file() {
        return Err(format!("HEVC worker unavailable: {}", path.display()));
    }
    Ok(path)
}

struct Slot {
    resource: ID3D12Resource,
    lease: Weak<GpuSurface>,
}

pub(super) struct Client {
    device: ID3D12Device,
    size: (u32, u32),
    slots: Vec<Slot>,
    preroll: Option<i64>,
    process: Child,
    input: Option<ChildStdin>,
    output: Receiver<Result<Reply, String>>,
    reader: Option<JoinHandle<()>>,
    cancel: Arc<AtomicBool>,
    retired: bool,
}

impl Client {
    pub(super) fn open(
        path: &str,
        device: ID3D12Device,
        cancel: Arc<AtomicBool>,
    ) -> Result<Self, String> {
        let adapter = unsafe { device.GetAdapterLuid() };
        let mut process = Command::new(executable()?)
            .arg(VERSION)
            .arg(adapter.HighPart.to_string())
            .arg(adapter.LowPart.to_string())
            .arg(path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .creation_flags(0x0800_0000)
            .spawn()
            .map_err(|e| format!("HEVC worker launch: {e}"))?;
        let (tx, output) = bounded(2);
        let mut stream = BufReader::new(process.stdout.take().expect("piped stdout"));
        let mut this = Self {
            device,
            size: (0, 0),
            slots: Vec::new(),
            preroll: None,
            input: process.stdin.take(),
            process,
            output,
            reader: None,
            cancel,
            retired: false,
        };
        this.reader = Some(
            thread::Builder::new()
                .name("tb-hevc-replies".into())
                .spawn(move || {
                    loop {
                        let reply = match read_packet(&mut stream) {
                            Ok(Some(value)) => Ok(value),
                            Ok(None) => break,
                            Err(reason) => Err(reason),
                        };
                        let last = reply.is_err();
                        if tx.try_send(reply).is_err() || last {
                            break;
                        }
                    }
                })
                .map_err(|e| e.to_string())?,
        );
        match this.exchange(None)? {
            Reply::Ready(w, h) => {
                frame_size(w, h)?;
                this.size = (w, h);
                Ok(this)
            }
            _ => Err("invalid HEVC worker handshake".into()),
        }
    }

    fn exchange(&mut self, cmd: Option<Request>) -> Result<Reply, String> {
        if self.retired {
            return Err("HEVC worker retired".into());
        }
        self.retired = true;
        if self.cancel.load(Ordering::Acquire) {
            return Err("HEVC cancelled".into());
        }
        if let Some(req) = cmd {
            write_packet(self.input.as_mut().ok_or("HEVC closed")?, &req)?;
        }
        let until = Instant::now() + Duration::from_secs(3);
        loop {
            if self.cancel.load(Ordering::Acquire) {
                return Err("HEVC cancelled".into());
            }
            if Instant::now() >= until {
                return Err("HEVC worker timeout".into());
            }
            match self.output.recv_timeout(Duration::from_millis(5)) {
                Ok(Ok(Reply::Fault(reason))) | Ok(Err(reason)) => return Err(reason),
                Ok(Ok(reply)) => {
                    self.retired = false;
                    return Ok(reply);
                }
                Err(RecvTimeoutError::Disconnected) => return Err("HEVC worker exited".into()),
                Err(RecvTimeoutError::Timeout) => {}
            }
        }
    }

    fn acquire(&mut self) -> Result<(usize, Option<usize>), String> {
        if let Some(i) = self.slots.iter().position(|s| s.lease.strong_count() == 0) {
            return Ok((i, None));
        }
        let i = self.slots.len();
        let (width, height) = self.size;
        if i >= MAX_SLOTS || i + 1 > MAX_BYTES / frame_size(width, height)? {
            return Err("HEVC GPU pool busy: release submitted frames".into());
        }
        let (resource, handle) = self
            .allocate()
            .map_err(|e| format!("HEVC shared allocation: {e}"))?;
        self.slots.push(Slot {
            resource,
            lease: Weak::new(),
        });
        Ok((i, Some(handle)))
    }

    fn allocate(&self) -> windows::core::Result<(ID3D12Resource, usize)> {
        let heap = D3D12_HEAP_PROPERTIES {
            Type: D3D12_HEAP_TYPE_DEFAULT,
            CreationNodeMask: 1,
            VisibleNodeMask: 1,
            ..Default::default()
        };
        let desc = D3D12_RESOURCE_DESC {
            Dimension: D3D12_RESOURCE_DIMENSION_TEXTURE2D,
            Width: self.size.0 as u64,
            Height: self.size.1,
            DepthOrArraySize: 1,
            MipLevels: 1,
            Format: DXGI_FORMAT_NV12,
            SampleDesc: DXGI_SAMPLE_DESC {
                Count: 1,
                Quality: 0,
            },
            Flags: D3D12_RESOURCE_FLAG_ALLOW_SIMULTANEOUS_ACCESS
                | D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET,
            ..Default::default()
        };
        // SAFETY: share only a new application-owned NV12 texture with our
        // own child. The duplicate belongs to the child, which closes it
        // immediately after importing. We always close the local NT handle.
        unsafe {
            let mut texture = None;
            self.device.CreateCommittedResource(
                &heap,
                D3D12_HEAP_FLAG_SHARED,
                &desc,
                D3D12_RESOURCE_STATE_COMMON,
                None,
                &mut texture,
            )?;
            let texture: ID3D12Resource = texture.ok_or_else(windows::core::Error::from_thread)?;
            let shared =
                OwnedHandle(
                    self.device
                        .CreateSharedHandle(&texture, None, GENERIC_ALL.0, None)?,
                );
            let mut remote = HANDLE::default();
            DuplicateHandle(
                GetCurrentProcess(),
                shared.0,
                HANDLE(self.process.as_raw_handle()),
                &mut remote,
                0,
                false,
                DUPLICATE_SAME_ACCESS,
            )?;
            Ok((texture, remote.0 as usize))
        }
    }
}

impl DecoderBackend for Client {
    fn preroll_to(&mut self, target: i64) {
        self.preroll = Some(target)
    }
    fn seek(&mut self, target: i64) -> Result<(), String> {
        self.preroll = None;
        match self.exchange(Some(Request::Seek(target)))? {
            Reply::Sought => Ok(()),
            _ => Err("HEVC seek acknowledgement missing".into()),
        }
    }
    fn next_frame(&mut self) -> Result<Option<Frame>, String> {
        if self.retired || self.cancel.load(Ordering::Acquire) {
            return Err("HEVC worker not active".into());
        }
        let (index, handle) = self.acquire()?;
        let preroll = self.preroll.take();
        match self.exchange(Some(Request::Next {
            slot: index,
            handle,
            preroll,
        }))? {
            Reply::Eof => Ok(None),
            Reply::Frame {
                slot,
                pts_us,
                duration_us,
                keyframe,
                bt709,
                full_range,
            } if index == slot => {
                let entry = &mut self.slots[slot];
                let lease = Arc::new(GpuSurface::from_isolated(entry.resource.clone()));
                entry.lease = Arc::downgrade(&lease);
                Ok(Some(Frame {
                    pts_us,
                    duration_us,
                    keyframe,
                    bt709,
                    full_range,
                    width: self.size.0,
                    height: self.size.1,
                    pixels: Pixels::Shared(lease),
                }))
            }
            _ => Err("HEVC frame acknowledgement mismatch".into()),
        }
    }
    fn backend(&self) -> &str {
        "mf-hevc-isolated-d3d11-gpu-copy"
    }
    fn fallback_reason(&self) -> &str {
        ""
    }
}

impl Drop for Client {
    fn drop(&mut self) {
        // EOF asks the child to release MF and D3D normally. If a driver
        // hangs, stop only that decoder and join the outstanding read.
        drop(self.input.take());
        let until = Instant::now() + Duration::from_millis(if self.retired { 0 } else { 450 });
        while Instant::now() < until {
            if !matches!(self.process.try_wait(), Ok(None)) {
                break;
            }
            thread::sleep(Duration::from_millis(2));
        }
        if !matches!(self.process.try_wait(), Ok(Some(_))) {
            let _ = self.process.kill();
        }
        let _ = self.process.wait();
        if let Some(reader) = self.reader.take() {
            let _ = reader.join();
        }
    }
}

pub fn run_worker() -> Result<(), String> {
    if let Err(reason) = worker::serve() {
        let _ = write_packet(&mut std::io::stdout().lock(), &Reply::Fault(reason.clone()));
        return Err(reason);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn protocol_has_no_raw_frame_payload_and_is_bounded() {
        let mut wire = Vec::new();
        write_packet(
            &mut wire,
            &Request::Next {
                slot: MAX_SLOTS - 1,
                handle: Some(usize::MAX),
                preroll: Some(i64::MAX),
            },
        )
        .unwrap();
        assert!(wire.len() < 128);
        assert!(
            matches!(read_packet::<Request>(&mut Cursor::new(wire)).unwrap(),Some(Request::Next{slot,handle:Some(usize::MAX),preroll:Some(i64::MAX)}) if slot==MAX_SLOTS-1)
        );
        assert!(read_packet::<Request>(&mut Cursor::new(b"{\"Seek\":10}")).is_err());
        assert!(read_packet::<Reply>(&mut Cursor::new(b"{\"pixels\":[1,2]}\n")).is_err());
        let mut bytes = Cursor::new(vec![b'x'; 2 * MAX_MESSAGE as usize]);
        assert!(read_packet::<Request>(&mut bytes).is_err());
        assert_eq!(bytes.position(), MAX_MESSAGE);
        assert!(
            write_packet(
                &mut Vec::new(),
                &Reply::Fault("x".repeat(MAX_MESSAGE as usize))
            )
            .is_err()
        );
    }

    /// Optional hardware case using bench/fixtures.py's six-second clip.
    /// Diagnostic CPU readback is limited to the selected frame-code checks.
    #[test]
    fn tagged_hevc_survives_reuse_seek_and_worker_shutdown() {
        let Ok(path) = std::env::var("TB_PLAYBACK_TEST_HEVC") else {
            return;
        };
        let mut presenter = crate::gpu::Presenter::new().unwrap();
        let cancel = Arc::new(AtomicBool::new(false));
        let mut reader =
            super::super::open_runtime(&path, "", presenter.decode_device(), cancel.clone())
                .unwrap();
        assert_eq!(reader.backend(), "mf-hevc-isolated-d3d11-gpu-copy");
        let verify = |presenter: &crate::gpu::Presenter, expected: u32| {
            let grab = presenter.grab().unwrap();
            assert_eq!((grab.width, grab.height), (3840, 2160));
            let mut code = 0;
            for bit in 0..12 {
                let offset =
                    (grab.height / 16 * grab.width + (2 * bit + 1) * grab.width / 24) as usize;
                if grab.bgra[4 * offset] > 127 {
                    code |= 1 << bit;
                }
            }
            assert_eq!(code, expected);
        };
        for n in 0..360u32 {
            let f = reader.next_frame().unwrap().unwrap();
            assert!(matches!(&f.pixels,Pixels::Shared(s) if s.copied && s.layer==0));
            assert_eq!(f.pts_us, (i64::from(n) * 1_000_000 + 30) / 60);
            assert!(presenter.show(&[Arc::new(f)], || true).unwrap());
            if matches!(n, 0 | 1 | 3 | 12 | 30 | 179 | 180 | 358 | 359) {
                verify(&presenter, n);
            }
        }
        assert!(reader.next_frame().unwrap().is_none());
        for n in [150u32, 12, 359, 0, 119] {
            let target = (i64::from(n) * 1_000_000 + 30) / 60;
            reader.seek(target).unwrap();
            reader.preroll_to(target);
            let f = reader.next_frame().unwrap().unwrap();
            assert_eq!(f.pts_us, target);
            assert!(presenter.show(&[Arc::new(f)], || true).unwrap());
            verify(&presenter, n);
        }
        cancel.store(true, Ordering::Release);
        assert!(reader.next_frame().is_err());
        drop(reader);
        verify(&presenter, 119);
    }

    #[test]
    fn cancelled_iso_does_not_start_a_worker() {
        let result =
            super::super::open_runtime("missing.mp4", "", None, Arc::new(AtomicBool::new(true)));
        assert_eq!(result.err().as_deref(), Some("video decode cancelled"));
    }
}
