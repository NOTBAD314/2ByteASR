use serde::Serialize;
use serde_json::json;
use std::fs::File;
use std::io::{BufWriter, Write};
use std::mem::ManuallyDrop;
use std::os::windows::io::AsRawHandle;
use std::sync::mpsc;
use std::time::{Duration, Instant};
use windows::Win32::Foundation::{HANDLE, WAIT_FAILED, WAIT_OBJECT_0};
use windows::Win32::Media::Audio::*;
use windows::Win32::System::{
    Com::{BLOB, COINIT_MULTITHREADED, CoInitializeEx, CoUninitialize, StructuredStorage::*},
    Performance::{QueryPerformanceCounter, QueryPerformanceFrequency},
    Pipes::PeekNamedPipe,
    Threading::{CreateEventW, OpenProcess, PROCESS_SYNCHRONIZE, WaitForMultipleObjects},
    Variant::VT_BLOB,
};
use windows::core::{HRESULT, Interface, Owned, Ref, implement};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const RATE: u32 = 48000;
const FRAME_BYTES: usize = 4;

#[implement(IActivateAudioInterfaceCompletionHandler)]
struct Completed(mpsc::SyncSender<()>);

impl IActivateAudioInterfaceCompletionHandler_Impl for Completed_Impl {
    fn ActivateCompleted(
        &self,
        _: Ref<'_, IActivateAudioInterfaceAsyncOperation>,
    ) -> windows::core::Result<()> {
        let _ = self.0.try_send(());
        Ok(())
    }
}

fn activate(pid: u32) -> Result<IAudioClient> {
    let mut params = AUDIOCLIENT_ACTIVATION_PARAMS {
        ActivationType: AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK,
        Anonymous: AUDIOCLIENT_ACTIVATION_PARAMS_0 {
            ProcessLoopbackParams: AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS {
                TargetProcessId: pid,
                ProcessLoopbackMode: PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE,
            },
        },
    };
    // The BLOB borrows stack storage. windows 0.62's PROPVARIANT::drop
    // would run PropVariantClear and free it as COM task-allocator memory.
    // Suppress that destructor on every exit, including activation failure.
    let activation = ManuallyDrop::new(PROPVARIANT {
        Anonymous: PROPVARIANT_0 {
            Anonymous: ManuallyDrop::new(PROPVARIANT_0_0 {
                vt: VT_BLOB,
                Anonymous: PROPVARIANT_0_0_0 {
                    blob: BLOB {
                        cbSize: size_of_val(&params) as u32,
                        pBlobData: std::ptr::from_mut(&mut params).cast(),
                    },
                },
                ..Default::default()
            }),
        },
    });
    let (tx, rx) = mpsc::sync_channel(1);
    let cb: IActivateAudioInterfaceCompletionHandler = Completed(tx).into();
    // SAFETY: the local structures outlive the activation call, and the
    // callback only notifies; COM interfaces stay in the caller's apartment.
    let op = unsafe {
        ActivateAudioInterfaceAsync(
            VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
            &IAudioClient::IID,
            Some(&*activation),
            &cb,
        )?
    };
    rx.recv_timeout(Duration::from_secs(5))?;
    let mut hr = HRESULT::default();
    let mut audio = None;
    unsafe {
        op.GetActivateResult(&mut hr, &mut audio)?;
    }
    hr.ok()?;
    Ok(audio.ok_or("no process audio interface")?.cast()?)
}

fn qpc(freq: i64) -> Result<u64> {
    let mut ticks = 0;
    unsafe {
        QueryPerformanceCounter(&mut ticks)?;
    }
    Ok((ticks as i128 * 10_000_000 / freq as i128) as u64)
}

#[derive(Serialize)]
struct Packet {
    offset_frames: u64,
    frames: u32,
    qpc_100ns: u64,
    device_position: u64,
    flags: u32,
    received_100ns: u64,
    gap_100ns: Option<i64>,
}

#[derive(Default)]
struct Trace {
    packets: Vec<Packet>,
    total_frames: u64,
    peak: u16,
    discontinuities: usize,
    timestamp_errors: usize,
    missing_frames: u64,
    device_resets: usize,
    qpc_gaps: usize,
    qpc_overlaps: usize,
}

impl Trace {
    fn packet(
        &mut self,
        input: &IAudioCaptureClient,
        output: &mut impl Write,
        freq: i64,
    ) -> Result<()> {
        let mut ptr = std::ptr::null_mut();
        let (mut frames, mut flags, mut pos, mut ts) = (0, 0, 0, 0);
        unsafe {
            input.GetBuffer(
                &mut ptr,
                &mut frames,
                &mut flags,
                Some(&mut pos),
                Some(&mut ts),
            )?;
        }
        if frames == 0 {
            return Ok(());
        }
        let received = qpc(freq);
        let bytes = frames as usize * FRAME_BYTES;
        // Copy before releasing the WASAPI packet, including on a disk error.
        let mut data = vec![0_u8; bytes];
        let silent = flags & AUDCLNT_BUFFERFLAGS_SILENT.0 as u32 != 0;
        if !silent && !ptr.is_null() {
            // SAFETY: the successful GetBuffer borrows exactly 'frames'
            // stereo i16 samples until ReleaseBuffer on this same thread.
            unsafe {
                std::ptr::copy_nonoverlapping(ptr, data.as_mut_ptr(), bytes);
            }
        }
        unsafe {
            input.ReleaseBuffer(frames)?;
        }
        if !silent && ptr.is_null() {
            return Err("null non-silent buffer".into());
        }
        for &v in data.as_chunks::<2>().0 {
            self.peak = self.peak.max(i16::from_le_bytes(v).unsigned_abs());
        }
        let timestamp_invalid = |value: u64, f: u32| {
            value == 0 || (f & AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR.0 as u32) != 0
        };
        let mut gap = None;
        if let Some(prev) = self.packets.last() {
            // The process endpoint may return a constant zero device
            // position even with valid QPC. In that case only QPC can show
            // blind intervals, including render-client activation/teardown.
            if !timestamp_invalid(ts, flags) && !timestamp_invalid(prev.qpc_100ns, prev.flags) {
                let duration = (prev.frames as i64 * 10_000_000 + RATE as i64 / 2) / RATE as i64;
                let diff = ts as i64 - prev.qpc_100ns as i64 - duration;
                gap = Some(diff);
                // Tolerate less than one sample of rounding.
                self.qpc_gaps += usize::from(diff > 10_000_000 / RATE as i64);
                self.qpc_overlaps += usize::from(diff < -10_000_000 / RATE as i64);
            }
            let expected = prev.device_position + prev.frames as u64;
            self.missing_frames += pos.saturating_sub(expected);
            self.device_resets += usize::from(pos < expected);
            self.discontinuities +=
                usize::from(flags & AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY.0 as u32 != 0);
        }
        self.timestamp_errors += usize::from(timestamp_invalid(ts, flags));
        output.write_all(&data)?;
        self.packets.push(Packet {
            offset_frames: self.total_frames,
            frames,
            qpc_100ns: ts,
            device_position: pos,
            flags,
            received_100ns: received?,
            gap_100ns: gap,
        });
        self.total_frames += frames as u64;
        Ok(())
    }
}

struct Apartment;
impl Drop for Apartment {
    fn drop(&mut self) {
        unsafe { CoUninitialize() }
    }
}

pub fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 4 {
        return Err("expected PID MAX_MS PREFIX".into());
    }
    let pid = args[1].parse::<u32>()?;
    let limit_ms = args[2].parse::<u64>()?;
    if pid == 0 || pid == std::process::id() || !(1..=600_000).contains(&limit_ms) {
        return Err("test PID and 1..600000 ms required".into());
    }
    let prefix = &args[3];
    let mut freq = 0;
    unsafe {
        QueryPerformanceFrequency(&mut freq)?;
        CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
    }
    let _apartment = Apartment;
    let target = unsafe { Owned::new(OpenProcess(PROCESS_SYNCHRONIZE, false, pid)?) };
    let event = unsafe { Owned::new(CreateEventW(None, false, false, None)?) };
    let client = activate(pid)?;
    let format = WAVEFORMATEX {
        wFormatTag: WAVE_FORMAT_PCM as u16,
        nChannels: 2,
        nSamplesPerSec: RATE,
        nAvgBytesPerSec: RATE * FRAME_BYTES as u32,
        nBlockAlign: FRAME_BYTES as u16,
        wBitsPerSample: 16,
        cbSize: 0,
    };
    let input: IAudioCaptureClient = unsafe {
        client.Initialize(
            AUDCLNT_SHAREMODE_SHARED,
            AUDCLNT_STREAMFLAGS_LOOPBACK
                | AUDCLNT_STREAMFLAGS_EVENTCALLBACK
                | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM,
            200_000,
            0,
            &format,
            None,
        )?;
        client.SetEventHandle(*event)?;
        client.GetService()?
    };
    let mut out = BufWriter::new(File::create_new(format!("{prefix}.pcm"))?);
    let meta = File::create_new(format!("{prefix}.json"))?;
    let mut trace = Trace::default();
    let stdin = std::io::stdin();
    let pipe = HANDLE(stdin.as_raw_handle());
    let start = qpc(freq)?;
    unsafe {
        client.Start()?;
    }
    let deadline = Instant::now() + Duration::from_millis(limit_ms);
    println!("READY");
    std::io::stdout().flush()?;
    let reason = loop {
        let wait = unsafe { WaitForMultipleObjects(&[*target, *event], false, 10) };
        if wait == WAIT_FAILED {
            return Err(windows::core::Error::from_thread().into());
        }
        while Instant::now() < deadline && unsafe { input.GetNextPacketSize()? } > 0 {
            trace.packet(&input, &mut out, freq)?;
        }
        if wait == WAIT_OBJECT_0 {
            break "target exited";
        }
        if Instant::now() >= deadline {
            break "timeout";
        }
        let mut bytes = 0;
        if unsafe { PeekNamedPipe(pipe, None, 0, None, Some(&mut bytes), None) }.is_ok()
            && bytes > 0
        {
            break "stop";
        }
    };
    unsafe {
        client.Stop()?;
    }
    let end = qpc(freq)?;
    out.flush()?;
    let has_device_position = trace.packets.iter().any(|pkt| pkt.device_position != 0);
    let report = json!({
        "pid":pid,"scope":"process_tree","format":"s16le","channels":2,"sample_rate":RATE,
        "start_100ns":start,"end_100ns":end,"qpc_frequency":freq,"stop_reason":reason,
        "total_frames":trace.total_frames,"peak":trace.peak,"no_data":trace.total_frames==0,"silent":trace.peak==0,
        "discontinuities_after_first":trace.discontinuities,"timestamp_errors":trace.timestamp_errors,
        "device_position_available":has_device_position,
        "missing_frames":has_device_position.then_some(trace.missing_frames),
        "device_resets":has_device_position.then_some(trace.device_resets),
        "qpc_gaps":trace.qpc_gaps,"qpc_overlaps":trace.qpc_overlaps,
        "noise_floor_only":trace.peak<=1,"packets":trace.packets,
    });
    let mut metadata = BufWriter::new(meta);
    serde_json::to_writer(&mut metadata, &report)?;
    metadata.flush()?;
    if trace.total_frames == 0 {
        return Err("no WASAPI packets".into());
    }
    println!("frames={} peak={}", trace.total_frames, trace.peak);
    Ok(())
}
