//! Run from bench/audio_cut.py with the local, synthetic stereo marker.
//! This plays only that fixture, at low in-app gain. No device settings change.
#[cfg(not(windows))]
fn main() {}

#[cfg(windows)]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    use serde_json::json;
    use std::{
        io::{self, Write},
        sync::Arc,
        thread,
        time::{Duration, Instant},
    };
    use tb_playback::{audio::Audio, edl::Plan};
    use windows::Win32::System::Performance::{QueryPerformanceCounter, QueryPerformanceFrequency};
    let args: Vec<_> = std::env::args().collect();
    let count = args[3].parse::<usize>()?;
    if !(1..=24).contains(&count) {
        return Err("expected 1..24 cuts".into());
    }
    let mut frequency = 0i64;
    unsafe {
        QueryPerformanceFrequency(&mut frequency)?;
    }
    let now = || {
        let mut ticks = 0i64;
        unsafe {
            QueryPerformanceCounter(&mut ticks).unwrap();
        }
        ticks as f64 / frequency as f64
    };
    let mut plans = Vec::new();
    for n in 0..=count {
        let text=json!({"duration_ms":1000,"fps":[60,1],"audio":[{
            "track_id":"A1","path":args[1],"timeline_out_ms":1000,"source_in_ms":n*1000,"source_out_ms":(n+1)*1000
        }]}).to_string();
        plans.push(Arc::new(Plan::parse(&text)?));
    }
    use windows::Win32::{Media::Audio::*, System::Com::*};
    unsafe {
        CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
    }
    struct Apt;
    impl Drop for Apt {
        fn drop(&mut self) {
            unsafe { CoUninitialize() }
        }
    }
    let _apt = Apt;
    let id = std::env::var("TB_PLAYBACK_TEST_ENDPOINT").ok();
    let mut audio = if let Some(id) = &id {
        Audio::on_endpoint(args[2].clone(), id.clone())?
    } else {
        Audio::new(args[2].clone())
    };
    audio.set_volume(if id.is_some() { 0.08 } else { 0.25 });
    audio.enable_clock_audit()?;
    // Independent observer: do not query COM or allocate inside the callback.
    let observer: IAudioClient3 = unsafe {
        let devices: IMMDeviceEnumerator = CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)?;
        let device = match &id {
            Some(id) => devices.GetDevice(&windows::core::HSTRING::from(id))?,
            None => devices.GetDefaultAudioEndpoint(eRender, eMultimedia)?,
        };
        device.Activate(CLSCTX_ALL, None)?
    };
    println!("READY");
    io::stdout().flush()?;
    if io::stdin().read_line(&mut String::new())? == 0 {
        return Err("missing start".into());
    }
    let mut epoch = 1;
    audio.update(plans[0].clone(), epoch, 0., 1., true, false);
    let mut records = Vec::new();
    for (n, next) in plans.iter().enumerate().skip(1) {
        let until = Instant::now() + Duration::from_secs(3);
        while audio.position_ms(epoch).unwrap_or(0.) < 145. {
            if Instant::now() >= until {
                return Err(format!("missing audio: {}", audio.state()).into());
            }
            thread::sleep(Duration::from_millis(2));
        }
        thread::sleep(Duration::from_micros(
            60_000 + ((n as u64 * 13991) % 55_000),
        ));
        let (mut ptr, mut observed_frames) = (std::ptr::null_mut(), 0u32);
        let observed_rate = unsafe {
            observer.GetCurrentSharedModeEnginePeriod(&mut ptr, &mut observed_frames)?;
            if ptr.is_null() {
                return Err("missing mix format".into());
            }
            let rate = ptr.read_unaligned().nSamplesPerSec;
            CoTaskMemFree(Some(ptr.cast()));
            rate
        };
        let begin = now();
        let cut_ms = audio.cut_point().ok_or("missing old stream")?;
        let ack = now();
        audio.update(next.clone(), epoch + 2, 0., 1., true, false);
        let returned = now();
        // Poll only after issuing the replacement. Slow JSON construction
        // must not lengthen the measured hand-off or the device gap.
        thread::sleep(Duration::from_millis(16));
        let state = audio.state();
        let audit = audio
            .take_cut_audit()
            .ok_or("missing hardware clock audit")?;
        if audit["epoch"] != epoch {
            return Err("stale clock audit".into());
        }
        records.push(
            json!({"clock":audit,"index":n,"old_epoch":epoch,"begin":begin,"ack":ack,"returned":returned,
            "observed_frames":observed_frames,"observed_rate":observed_rate,
            "cut_ms":cut_ms,"old_source_ms":(n-1)*1000,"new_source_ms":n*1000,"state":state}),
        );
        epoch += 2;
    }
    thread::sleep(Duration::from_millis(300));
    audio.close();
    println!("{}", json!({"cuts":records,"frequency":frequency}));
    io::stdout().flush()?;
    let _ = io::stdin().read_line(&mut String::new());
    Ok(())
}
