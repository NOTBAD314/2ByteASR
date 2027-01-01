use serde_json::json;
use std::{
    error::Error,
    io::{self, Write},
    mem::ManuallyDrop,
    sync::{Arc, atomic::AtomicBool},
    time::{Duration, Instant},
};
use tb_playback::decoder::{self, Pixels};
use windows::{
    Win32::{
        Foundation::{CloseHandle, HANDLE, HMODULE},
        Graphics::{
            Direct3D::{D3D_DRIVER_TYPE_UNKNOWN, D3D_FEATURE_LEVEL_11_0},
            Direct3D11::*,
            Direct3D11on12::D3D11On12CreateDevice,
            Direct3D12::*,
            Dxgi::*,
        },
        Media::MediaFoundation::*,
        System::{Com::*, Threading::*},
    },
    core::{HSTRING, Interface},
};
type R<T> = Result<T, Box<dyn Error>>;
const VIDEO: u32 = MF_SOURCE_READER_FIRST_VIDEO_STREAM.0 as u32;
const AUDIO: u32 = MF_SOURCE_READER_FIRST_AUDIO_STREAM.0 as u32;

// Native process snapshot, restricted to the probe itself. Determine this
// boot's semaphore type from a known live sentinel, never a fixed type number.
#[repr(C)]
struct Entry {
    handle: usize,
    handles: usize,
    pointers: usize,
    access: u32,
    kind: u32,
    flags: u32,
    reserved: u32,
}
#[link(name = "ntdll")]
unsafe extern "system" {
    fn NtQueryInformationProcess(
        process: HANDLE,
        class: u32,
        data: *mut usize,
        len: u32,
        used: *mut u32,
    ) -> i32;
}
fn semaphores(sentinel: HANDLE) -> R<usize> {
    let mut storage = vec![0usize; 32768];
    let mut used = 0;
    // SAFETY: 2 pointer-sized header words, followed by count naturally aligned entries.
    let status = unsafe {
        NtQueryInformationProcess(
            GetCurrentProcess(),
            51,
            storage.as_mut_ptr(),
            (storage.len() * size_of::<usize>()) as u32,
            &mut used,
        )
    };
    let n = storage[0];
    if status != 0
        || n > (storage.len() - 2) * size_of::<usize>() / size_of::<Entry>()
        || (used as usize) < n * size_of::<Entry>() + 2 * size_of::<usize>()
    {
        return Err(format!("self handle snapshot unavailable {status:#x}").into());
    }
    let rows = unsafe { std::slice::from_raw_parts(storage.as_ptr().add(2).cast::<Entry>(), n) };
    let kind = rows
        .iter()
        .find(|e| e.handle == sentinel.0 as usize)
        .ok_or("missing sentinel")?
        .kind;
    Ok(rows.iter().filter(|e| e.kind == kind).count() - 1)
}
fn snapshot(
    adapter: &IDXGIAdapter3,
    sentinel: HANDLE,
    phase: &str,
    round: usize,
    backend: &str,
    elapsed: Duration,
) -> R<()> {
    let mut handles = 0;
    let mut local = DXGI_QUERY_VIDEO_MEMORY_INFO::default();
    let mut other = DXGI_QUERY_VIDEO_MEMORY_INFO::default();
    unsafe {
        adapter.QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &mut local)?;
        adapter.QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_NON_LOCAL, &mut other)?;
        GetProcessHandleCount(GetCurrentProcess(), &mut handles)?;
    }
    println!(
        "{}",
        json!({"round":round,"phase":phase,"backend":backend,"handles":handles-1,"semaphores":semaphores(sentinel)?,"local":local.CurrentUsage,"nonlocal":other.CurrentUsage,"elapsed_us":elapsed.as_micros()})
    );
    io::stdout().flush()?;
    if io::stdin().read_line(&mut String::new())? == 0 {
        return Err("driver exited".into());
    }
    Ok(())
}
fn sample(reader: &IMFSourceReader, index: u32) -> R<IMFSample> {
    let mut result = None;
    for _ in 0..32 {
        let mut flags = 0;
        unsafe { reader.ReadSample(index, 0, None, Some(&mut flags), None, Some(&mut result))? }
        if let Some(v) = result {
            return Ok(v);
        }
        if flags & (MF_SOURCE_READERF_ENDOFSTREAM.0 as u32 | MF_SOURCE_READERF_ERROR.0 as u32) != 0
        {
            break;
        }
    }
    Err("missing media sample".into())
}
fn nv12(mft: &IMFTransform) -> R<()> {
    for i in 0..32 {
        let ty = unsafe { mft.GetOutputAvailableType(0, i)? };
        if unsafe { ty.GetGUID(&MF_MT_SUBTYPE) }? == MFVideoFormat_NV12 {
            unsafe { mft.SetOutputType(0, &ty, 0)? }
            return Ok(());
        }
    }
    Err("no NV12 transform output".into())
}
fn activate(ty: &IMFMediaType) -> R<IMFActivate> {
    unsafe {
        let filter = MFT_REGISTER_TYPE_INFO {
            guidMajorType: MFMediaType_Video,
            guidSubtype: ty.GetGUID(&MF_MT_SUBTYPE)?,
        };
        let (mut raw, mut n) = (std::ptr::null_mut(), 0);
        MFTEnumEx(
            MFT_CATEGORY_VIDEO_DECODER,
            MFT_ENUM_FLAG_SYNCMFT | MFT_ENUM_FLAG_SORTANDFILTER,
            Some(&filter),
            None,
            &mut raw,
            &mut n,
        )?;
        if raw.is_null() {
            return Err("no synchronous MFT".into());
        }
        // SAFETY: MFTEnumEx returns n owned interface refs in task-allocated memory.
        let items = std::slice::from_raw_parts_mut(raw, n as usize);
        let selected = items.iter().flatten().next().cloned();
        for slot in items {
            drop(slot.take())
        }
        CoTaskMemFree(Some(raw.cast()));
        selected.ok_or("no synchronous transform".into())
    }
}
fn transform(mode: &str, reader: &IMFSourceReader) -> R<String> {
    unsafe {
        let ty = reader.GetNativeMediaType(VIDEO, 0)?;
        let activation = activate(&ty)?;
        let mut name = [0u16; 256];
        activation.GetString(&MFT_FRIENDLY_NAME_Attribute, &mut name, None)?;
        let name = String::from_utf16_lossy(name.split(|&c| c == 0).next().unwrap());
        let mft: IMFTransform = activation.ActivateObject()?;
        if mode != "mft-create" {
            mft.SetInputType(0, &ty, 0)?;
            if mode == "mft-input" {
                drop(mft);
                activation.ShutdownObject()?;
                return Ok(name);
            }
            nv12(&mft)?;
            if mode == "mft-output" {
                drop(mft);
                activation.ShutdownObject()?;
                return Ok(name);
            }
            mft.ProcessMessage(MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0)?;
            mft.ProcessMessage(MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0)?;
            if mode == "mft" {
                let mut need_input = true;
                let mut done = false;
                for _ in 0..64 {
                    if need_input {
                        mft.ProcessInput(0, &sample(reader, VIDEO)?, 0)?;
                    }
                    let info = mft.GetOutputStreamInfo(0)?;
                    let mut out = MFT_OUTPUT_DATA_BUFFER::default();
                    if info.dwFlags & MFT_OUTPUT_STREAM_PROVIDES_SAMPLES.0 as u32 == 0 {
                        let picture = MFCreateSample()?;
                        picture.AddBuffer(&MFCreateMemoryBuffer(info.cbSize)?)?;
                        out.pSample = ManuallyDrop::new(Some(picture));
                    }
                    let result = mft.ProcessOutput(0, std::slice::from_mut(&mut out), &mut 0);
                    let frame = ManuallyDrop::take(&mut out.pSample);
                    drop(ManuallyDrop::take(&mut out.pEvents));
                    match result {
                        Ok(()) if frame.is_some() => {
                            done = true;
                            break;
                        }
                        Ok(()) => need_input = false,
                        Err(e) if e.code() == MF_E_TRANSFORM_STREAM_CHANGE => {
                            nv12(&mft)?;
                            need_input = false;
                        }
                        Err(e) if e.code() == MF_E_TRANSFORM_NEED_MORE_INPUT => need_input = true,
                        Err(e) => return Err(e.into()),
                    }
                }
                if !done {
                    return Err("transform produced no output".into());
                }
            }
            mft.ProcessMessage(MFT_MESSAGE_COMMAND_FLUSH, 0)?;
            mft.ProcessMessage(MFT_MESSAGE_NOTIFY_END_STREAMING, 0)?;
        }
        drop(mft);
        activation.ShutdownObject()?;
        Ok(name)
    }
}
fn reader_test(mode: &str, path: &str, adapter: &IDXGIAdapter3) -> R<String> {
    unsafe {
        let mut attrs = None;
        MFCreateAttributes(&mut attrs, 4)?;
        let attrs = attrs.unwrap();
        if mode == "dxva" {
            let (mut dev, mut ctx, mut mgr) = (None, None, None);
            D3D11CreateDevice(
                adapter,
                D3D_DRIVER_TYPE_UNKNOWN,
                HMODULE::default(),
                D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut dev),
                None,
                Some(&mut ctx),
            )?;
            let dev = dev.unwrap();
            let _ = ctx
                .unwrap()
                .cast::<ID3D11Multithread>()?
                .SetMultithreadProtected(true);
            let mut token = 0;
            MFCreateDXGIDeviceManager(&mut token, &mut mgr)?;
            let mgr = mgr.unwrap();
            mgr.ResetDevice(&dev, token)?;
            attrs.SetUnknown(&MF_SOURCE_READER_D3D_MANAGER, &mgr)?;
            attrs.SetUINT32(&MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, 1)?;
        }
        let reader = MFCreateSourceReaderFromURL(&HSTRING::from(path), &attrs)?;
        let index = if mode == "audio" { AUDIO } else { VIDEO };
        reader.SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS.0 as u32, false)?;
        reader.SetStreamSelection(index, true)?;
        if mode.starts_with("mft") {
            return transform(mode, &reader);
        }
        if mode != "source" {
            let ty = MFCreateMediaType()?;
            ty.SetGUID(
                &MF_MT_MAJOR_TYPE,
                if index == AUDIO {
                    &MFMediaType_Audio
                } else {
                    &MFMediaType_Video
                },
            )?;
            ty.SetGUID(
                &MF_MT_SUBTYPE,
                if index == AUDIO {
                    &MFAudioFormat_Float
                } else {
                    &MFVideoFormat_NV12
                },
            )?;
            reader.SetCurrentMediaType(index, None, &ty)?;
        }
        let frame = sample(&reader, index)?;
        let dxgi = frame.GetBufferByIndex(0)?.cast::<IMFDXGIBuffer>().is_ok();
        if dxgi != (mode == "dxva") {
            return Err("unexpected DXGI storage".into());
        }
        Ok(mode.into())
    }
}
fn cycle(
    mode: &str,
    path: &str,
    adapter: &IDXGIAdapter3,
    sentinel: HANDLE,
    i: usize,
    session: Option<&ID3D12Device>,
) -> R<()> {
    let start = Instant::now();
    if matches!(mode, "11on12" | "gpu" | "runtime" | "session") {
        let mut device = session.cloned();
        if device.is_none() {
            unsafe { D3D12CreateDevice(adapter, D3D_FEATURE_LEVEL_11_0, &mut device)? }
        }
        let dev = device.unwrap();
        if mode == "11on12" {
            let queue: ID3D12CommandQueue =
                unsafe { dev.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC::default())? };
            let mut dx11 = None;
            unsafe {
                D3D11On12CreateDevice(
                    &dev,
                    0,
                    None,
                    Some(&[Some(queue.cast()?)]),
                    0,
                    Some(&mut dx11),
                    None,
                    None,
                )?
            }
            snapshot(adapter, sentinel, "open", i, mode, start.elapsed())?;
        } else {
            let open = if matches!(mode, "runtime" | "session") {
                decoder::open_runtime
            } else {
                decoder::open
            };
            let mut reader = open(path, "", Some(dev), Arc::new(AtomicBool::new(false)))?;
            reader.seek(200_000)?;
            reader.preroll_to(200_000);
            let first = reader.next_frame()?.ok_or("empty decode")?;
            if !matches!(first.pixels, Pixels::Shared(_)) || first.pts_us != 200_000 {
                return Err("unexpected surface/PTS".into());
            }
            if matches!(mode, "runtime" | "session")
                && reader.backend() == "mf-hevc-isolated-d3d11-gpu-copy"
            {
                let Pixels::Shared(ref held) = first.pixels else {
                    unreachable!()
                };
                let pinned = held.clone();
                let id = held.resource.clone();
                drop(first);
                let second = reader.next_frame()?.ok_or("missing frame 2")?;
                let Pixels::Shared(ref second_slot) = second.pixels else {
                    return Err("lost shared texture".into());
                };
                if second_slot.resource == id || second.pts_us != 216_667 {
                    return Err("live slot overwritten or wrong second PTS".into());
                }
                drop(pinned);
                let third = reader.next_frame()?.ok_or("missing frame 3")?;
                let Pixels::Shared(ref third_slot) = third.pixels else {
                    return Err("lost shared texture".into());
                };
                if third_slot.resource != id || third.pts_us != 233_333 {
                    return Err("slot not recycled or wrong third PTS".into());
                }
                reader.seek(0)?;
                let back = reader.next_frame()?.ok_or("missing seek frame")?;
                if back.pts_us != 0 || !back.keyframe {
                    return Err("failed to return to first keyframe".into());
                }
                snapshot(
                    adapter,
                    sentinel,
                    "open",
                    i,
                    reader.backend(),
                    start.elapsed(),
                )?;
            } else {
                snapshot(
                    adapter,
                    sentinel,
                    "open",
                    i,
                    reader.backend(),
                    start.elapsed(),
                )?;
            }
        }
    } else {
        let backend = reader_test(mode, path, adapter)?;
        snapshot(adapter, sentinel, "decoded", i, &backend, start.elapsed())?;
    }
    Ok(())
}
pub fn run() -> R<()> {
    let args: Vec<_> = std::env::args().collect();
    let (mode, path, n) = (&args[1], &args[2], args[3].parse::<usize>()?);
    unsafe {
        CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
        // The isolated path does not load the HEVC transform in the parent.
        // No unrelated MF pools should be needed to exercise it.
        let use_mf = !matches!(mode.as_str(), "runtime" | "session" | "11on12" | "gpu");
        if use_mf {
            MFStartup(MF_VERSION, MFSTARTUP_FULL)?;
        }
        let adapter: IDXGIAdapter3 = CreateDXGIFactory1::<IDXGIFactory1>()?
            .EnumAdapters1(0)?
            .cast()?;
        let sentinel = CreateSemaphoreW(None, 0, 1, None)?;
        snapshot(&adapter, sentinel, "startup", 0, mode, Duration::ZERO)?;
        let mut device = None;
        if mode == "session" {
            D3D12CreateDevice(&adapter, D3D_FEATURE_LEVEL_11_0, &mut device)?;
            snapshot(&adapter, sentinel, "device", 0, mode, Duration::ZERO)?;
        }
        for i in 1..=n {
            let start = Instant::now();
            cycle(mode, path, &adapter, sentinel, i, device.as_ref())?;
            std::thread::sleep(Duration::from_millis(180));
            snapshot(&adapter, sentinel, "closed", i, mode, start.elapsed())?;
        }
        drop(device);
        std::thread::sleep(Duration::from_millis(800));
        snapshot(&adapter, sentinel, "settled", n, mode, Duration::ZERO)?;
        CloseHandle(sentinel)?;
        drop(adapter);
        if use_mf {
            MFShutdown()?;
        }
        CoUninitialize();
    }
    Ok(())
}
