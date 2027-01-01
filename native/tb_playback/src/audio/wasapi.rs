//! Event-driven shared mode. The control event interrupts a sleeping endpoint
//! immediately, even while the producer is seeking or blocked on a slow file.
use super::*;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use windows::Win32::{
    Foundation::{HANDLE, WAIT_OBJECT_0, WAIT_TIMEOUT},
    Media::Audio::*,
    System::{Com::*, Threading::*},
};
use windows::core::{Interface, Result, w};

pub(super) struct Event(OwnedHandle);
impl Event {
    pub fn new() -> Result<Self> {
        // A new, auto-reset event with a single owner. All borrows end before
        // the Shared or device event is released.
        let raw = unsafe { CreateEventW(None, false, false, None)? };
        Ok(Self(unsafe { OwnedHandle::from_raw_handle(raw.0) }))
    }
    fn handle(&self) -> HANDLE {
        HANDLE(self.0.as_raw_handle())
    }
    pub fn signal(&self) {
        let _ = unsafe { SetEvent(self.handle()) };
    }
}

pub(super) struct Apartment;
impl Apartment {
    pub fn enter() -> Result<Self> {
        unsafe {
            CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
        }
        Ok(Self)
    }
}
impl Drop for Apartment {
    fn drop(&mut self) {
        unsafe { CoUninitialize() };
    }
}

struct Schedule(HANDLE);
impl Drop for Schedule {
    fn drop(&mut self) {
        let _ = unsafe { AvRevertMmThreadCharacteristics(self.0) };
    }
}

fn shortest(period: EndpointPeriod) -> Option<u32> {
    let step = period.fundamental_frames;
    if step == 0 {
        return None;
    }
    let first = period.min_frames.max(1).div_ceil(step).checked_mul(step)?;
    (first <= period.max_frames).then_some(first)
}

fn observe(client: &IAudioClient3, period: &mut EndpointPeriod) {
    let (mut ptr, mut frames) = (std::ptr::null_mut(), 0);
    // SAFETY: the API returns one task-allocated format. Capture the
    // instantaneous device rate before freeing that allocation.
    unsafe {
        let ok = client
            .GetCurrentSharedModeEnginePeriod(&mut ptr, &mut frames)
            .is_ok();
        if !ptr.is_null() {
            if ok && frames > 0 {
                period.current_frames = frames;
                period.current_rate = ptr.read_unaligned().nSamplesPerSec;
            }
            CoTaskMemFree(Some(ptr.cast()));
        }
    }
}

fn connect(endpoint: Option<&str>) -> Result<(IAudioClient, &'static str, EndpointPeriod)> {
    let format = WAVEFORMATEX {
        wFormatTag: 3, // WAVE_FORMAT_IEEE_FLOAT
        nChannels: 2,
        nSamplesPerSec: HZ,
        nAvgBytesPerSec: HZ * 8,
        nBlockAlign: 8,
        wBitsPerSample: 32,
        cbSize: 0,
    };
    // All COM pointers stay in this MTA thread. No endpoint mix-format or
    // volume settings are written. Different mix rates use WASAPI's SRC.
    unsafe {
        let devices: IMMDeviceEnumerator = CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)?;
        let device = match endpoint {
            Some(id) => devices.GetDevice(&windows::core::HSTRING::from(id))?,
            None => devices.GetDefaultAudioEndpoint(eRender, eMultimedia)?,
        };
        let flags = AUDCLNT_STREAMFLAGS_EVENTCALLBACK | AUDCLNT_STREAMFLAGS_NOPERSIST;
        let low_latency_requested = std::env::var("TWOBYTEASR_MEDIA_RUNTIME").as_deref() == Ok("1");
        let mut period = EndpointPeriod {
            low_latency_requested,
            ..Default::default()
        };
        if let Ok(client) = device.Activate::<IAudioClient3>(CLSCTX_ALL, None) {
            let (mut default, mut step, mut min, mut max) = (0, 0, 0, 0);
            if client
                .GetSharedModeEnginePeriod(&format, &mut default, &mut step, &mut min, &mut max)
                .is_ok()
                && step > 0
                && max >= min
            {
                period.default_frames = default;
                period.fundamental_frames = step;
                period.min_frames = min;
                period.max_frames = max;
                let wanted = if low_latency_requested {
                    shortest(period)
                } else {
                    Some(
                        (HZ / 200)
                            .div_ceil(step)
                            .saturating_mul(step)
                            .clamp(min, max),
                    )
                };
                if let Some(requested) = wanted
                    && client
                        .InitializeSharedAudioStream(
                            AUDCLNT_STREAMFLAGS_EVENTCALLBACK,
                            requested,
                            &format,
                            None,
                        )
                        .is_ok()
                {
                    period.requested_frames = requested;
                    observe(&client, &mut period);
                    return Ok((client.cast()?, "WASAPI/IAudioClient3", period));
                }
            }
        }
        let client: IAudioClient = device.Activate(CLSCTX_ALL, None)?;
        client.Initialize(
            AUDCLNT_SHAREMODE_SHARED,
            flags | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,
            0,
            0,
            &format,
            None,
        )?;
        let mut default_ticks = 0;
        client.GetDevicePeriod(Some(&mut default_ticks), None)?;
        period.default_frames = (default_ticks.max(0) as u64 * HZ as u64 / 10_000_000) as u32;
        if let Ok(v3) = client.cast::<IAudioClient3>() {
            observe(&v3, &mut period);
        }
        Ok((client, "WASAPI/shared", period))
    }
}

/// The clock and the process-loopback capture are independent. Preserve
/// Windows' actual QPC values and HRESULTs; never treat S_FALSE as precise.
#[derive(Default, Copy, Clone, serde::Serialize)]
struct Position {
    stream_ticks: u64,
    stream_qpc_100ns: u64,
    stream_status: i32,
    device_frame: u64,
    device_qpc_100ns: u64,
    device_status: Option<i32>,
}
#[derive(serde::Serialize)]
pub(super) struct CutAudit {
    epoch: u64,
    frequency: u64,
    latency_100ns: Option<i64>,
    started: Position,
    before_stop: Position,
    after_stop: Position,
    submitted: u64,
    pending: usize,
    retired: u64,
}
pub(super) type AuditQueue = Arc<ArrayQueue<CutAudit>>;
struct Observer<'a> {
    out: &'a AuditQueue,
    clock: IAudioClock,
    hardware: Option<IAudioClock2>,
    frequency: u64,
    latency: Option<i64>,
    started: Position,
}
impl<'a> Observer<'a> {
    fn new(out: &'a AuditQueue, client: &IAudioClient) -> Result<Self> {
        unsafe {
            let clock: IAudioClock = client.GetService()?;
            let hardware = clock.cast::<IAudioClock2>().ok();
            let frequency = clock.GetFrequency()?;
            let latency = client.GetStreamLatency().ok();
            Ok(Self {
                out,
                clock,
                hardware,
                frequency,
                latency,
                started: Position::default(),
            })
        }
    }
    fn sample(&self) -> Position {
        let mut p = Position::default();
        // SAFETY: the generated wrappers erase S_FALSE. Call the same COM
        // methods with valid, disjoint out parameters and retain HRESULT.
        unsafe {
            p.stream_status = (self.clock.vtable().GetPosition)(
                self.clock.as_raw(),
                &mut p.stream_ticks,
                &mut p.stream_qpc_100ns,
            )
            .0;
            if let Some(hw) = &self.hardware {
                p.device_status = Some(
                    (hw.vtable().GetDevicePosition)(
                        hw.as_raw(),
                        &mut p.device_frame,
                        &mut p.device_qpc_100ns,
                    )
                    .0,
                );
            }
        }
        p
    }
}

pub fn serve(
    shared: &Shared,
    endpoint: Option<&str>,
    audit: Option<&AuditQueue>,
) -> std::result::Result<(), String> {
    let wake = shared.wake.as_ref().ok_or("no transport event")?;
    run(shared, wake, endpoint, audit).map_err(|e| e.to_string())
}

fn run(
    shared: &Shared,
    wake: &Event,
    endpoint: Option<&str>,
    audit: Option<&AuditQueue>,
) -> Result<()> {
    let _apt = Apartment::enter()?;
    let event = Event::new()?;
    let (client, backend, period) = connect(endpoint)?;
    let period_us = if period.low_latency_requested && period.current_rate > 0 {
        period.current_frames as u64 * 1_000_000 / period.current_rate as u64
    } else {
        let n = if period.requested_frames > 0 {
            period.requested_frames
        } else {
            period.default_frames
        };
        n as u64 * 1_000_000 / HZ as u64
    };
    // WASAPI owns the buffer between GetBuffer and ReleaseBuffer. The source
    // and target formats are both interleaved f32 stereo.
    let (frames, writer) = unsafe {
        client.SetEventHandle(event.handle())?;
        (
            client.GetBufferSize()? as usize,
            client.GetService::<IAudioRenderClient>()?,
        )
    };
    if frames == 0 || frames > HZ as usize {
        return Err(windows::core::Error::from_hresult(
            windows::Win32::Foundation::E_FAIL,
        ));
    }
    let mut observer = audit.map(|out| Observer::new(out, &client)).transpose()?;
    let mut output = render::Output::new(frames);
    {
        let mut info = shared.info.lock().unwrap_or_else(|e| e.into_inner());
        info.backend = backend.into();
        info.frames = frames;
        info.period = period;
    }
    let _schedule = unsafe { AvSetMmThreadCharacteristicsW(w!("Pro Audio"), &mut 0) }
        .ok()
        .map(Schedule);
    let handles = [wake.handle(), event.handle()];
    let mut running = false;
    let mut last = Instant::now();
    while !shared.closed.load(Acquire) && !shared.failed.load(Acquire) {
        let epoch = shared.epoch.load(Acquire);
        if epoch != output.epoch {
            if running {
                unsafe {
                    let cut = shared.stats.cut_epoch.load(Acquire) == output.epoch;
                    let mut pending = frames;
                    if cut {
                        // The mixer may already be retiring a quantum without
                        // having updated padding. A waitable event alone is
                        // insufficient (it can be a stale wake, or return up to
                        // one clock tick early). Use the measured device count.
                        // Do not request or submit any more audio in this path.
                        output.quiet(shared, epoch);
                        let begun = Instant::now();
                        let age = begun.saturating_duration_since(last).as_micros() as u64;
                        shared.stats.cut_phase_us.store(age, Relaxed);
                        shared.stats.cut_period_us.store(period_us, Relaxed);
                        pending = client.GetCurrentPadding()? as usize;
                        if age.saturating_add(1750) >= period_us && pending == frames {
                            let limit = begun + Duration::from_micros(2250);
                            while pending == frames && Instant::now() < limit {
                                if limit.saturating_duration_since(Instant::now())
                                    > Duration::from_micros(1100)
                                {
                                    let _ = WaitForSingleObject(event.handle(), 1);
                                } else {
                                    std::thread::yield_now();
                                }
                                pending = client.GetCurrentPadding()? as usize;
                            }
                        }
                        shared
                            .stats
                            .cut_wait_us
                            .store(begun.elapsed().as_micros() as u64, Relaxed);
                    }
                    let clock = observer.as_ref().filter(|_| cut);
                    let before = clock.map(Observer::sample);
                    client.Stop()?;
                    pending = pending.min(client.GetCurrentPadding()? as usize);
                    if cut {
                        shared.stats.cut_pending.store(pending as u64, Relaxed);
                    }
                    output.retire(shared, pending);
                    shared
                        .stats
                        .retired_frames
                        .store(shared.stats.played.load(Acquire), Release);
                    shared.stats.retired_epoch.store(output.epoch, Release);
                    if let (Some(o), Some(before_stop)) = (clock, before) {
                        let _ = o.out.push(CutAudit {
                            epoch: output.epoch,
                            frequency: o.frequency,
                            latency_100ns: o.latency,
                            started: o.started,
                            before_stop,
                            after_stop: o.sample(),
                            submitted: shared.stats.submitted.load(Acquire),
                            pending,
                            retired: shared.stats.retired_frames.load(Acquire),
                        });
                    }
                    client.Reset()?;
                }
                shared.stats.resets.fetch_add(1, Relaxed);
                running = false;
            }
            output.switch(shared, epoch);
        }
        let start = !running && output.ready(shared) && shared.primed.load(Acquire) == epoch;
        if !start {
            let waited = unsafe { WaitForMultipleObjects(&handles, false, 250) };
            if waited == WAIT_OBJECT_0 {
                continue;
            }
            if waited == WAIT_TIMEOUT {
                if running && last.elapsed() > Duration::from_secs(1) {
                    return Err(windows::core::Error::from_hresult(
                        AUDCLNT_E_DEVICE_INVALIDATED,
                    ));
                }
                continue;
            }
            if waited.0 != WAIT_OBJECT_0.0 + 1 {
                return Err(windows::core::Error::from_thread());
            }
            if !running || shared.stale(epoch) {
                continue;
            }
        }
        last = Instant::now();
        let padding = unsafe { client.GetCurrentPadding()? } as usize;
        if output.retire(shared, padding) {
            unsafe {
                client.Stop()?;
                client.Reset()?;
            }
            running = false;
            continue;
        }
        let n = frames.saturating_sub(padding);
        if n == 0 {
            continue;
        }
        // A generation change racing this grant invalidates the *entire*
        // outstanding grant, before releasing it back to the audio engine.
        unsafe {
            let data = writer.GetBuffer(n as u32)?;
            let target = std::slice::from_raw_parts_mut(data.cast::<Stereo>(), n);
            let valid = output.fill(shared, target) && !shared.stale(epoch);
            writer.ReleaseBuffer(
                n as u32,
                if valid {
                    0
                } else {
                    AUDCLNT_BUFFERFLAGS_SILENT.0 as u32
                },
            )?;
            if start {
                if !valid || shared.stale(epoch) {
                    client.Reset()?;
                    continue;
                }
                client.Start()?;
                if let Some(o) = observer.as_mut() {
                    o.started = o.sample();
                }
                running = true;
            }
        }
    }
    if running {
        unsafe {
            client.Stop()?;
            client.Reset()?;
        }
    }
    Ok(())
}

/// The decode worker may be in a synchronous metadata read (e.g. the ISO
/// edit list) or a synchronous COM call. Interrupt only this thread, never
/// the whole process. Rust retains ownership of the handle until join.
pub(super) fn interrupt_io(thread: &JoinHandle<()>) {
    use std::os::windows::io::AsRawHandle;
    use windows::Win32::System::IO::CancelSynchronousIo;
    let handle = HANDLE(thread.as_raw_handle());
    let until = Instant::now() + Duration::from_secs(2);
    unsafe {
        while Instant::now() < until && WaitForSingleObject(handle, 10) == WAIT_TIMEOUT {
            let _ = CancelSynchronousIo(handle);
            let id = GetThreadId(handle);
            if id != 0 {
                let _ = CoCancelCall(id, 0);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn shortest_is_a_supported_integral_multiple() {
        let choose = |min_frames, fundamental_frames, max_frames| {
            shortest(EndpointPeriod {
                min_frames,
                fundamental_frames,
                max_frames,
                ..Default::default()
            })
        };
        assert_eq!(choose(48, 48, 480), Some(48));
        assert_eq!(choose(82, 48, 480), Some(96));
        assert_eq!(choose(480, 480, 480), Some(480));
        assert_eq!(choose(120, 48, 125), None);
        assert_eq!(choose(10, 0, 100), None);
        assert_eq!(choose(u32::MAX, 2, u32::MAX), None);
    }
}
