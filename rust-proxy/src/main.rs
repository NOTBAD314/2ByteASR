use anyhow::Result;
use serde_json::Value;
use std::io::{self, BufRead, Write};
fn main() -> Result<()> {
    #[cfg(windows)]
    contain_children()?;
    let arg = std::env::args_os().nth(1);
    if arg.as_deref() == Some(std::ffi::OsStr::new("--serve")) {
        let mut lines = io::stdin().lock().lines();
        let j: Value = serde_json::from_str(
            &lines
                .next()
                .ok_or_else(|| anyhow::anyhow!("binding missing"))??,
        )?;
        let mut reader = tubai_proxy::Reader::open(
            std::path::Path::new(
                j["cache"]
                    .as_str()
                    .ok_or_else(|| anyhow::anyhow!("cache missing"))?,
            ),
            serde_json::from_value(j["binding"].clone())?,
        )?;
        let mut out = io::stdout().lock();
        for line in lines {
            let row: Value = serde_json::from_str(&line?)?;
            writeln!(out, "{}", reader.select(&row)?)?;
            out.flush()?;
        }
        return Ok(());
    }
    let j: Value = if let Some(p) = arg {
        serde_json::from_reader(std::fs::File::open(p)?)?
    } else {
        serde_json::from_reader(io::stdin().lock())?
    };
    println!("{}", tubai_proxy::run(&j)?);
    Ok(())
}

#[cfg(windows)]
fn contain_children() -> Result<()> {
    use windows_sys::Win32::System::{JobObjects::*, Threading::GetCurrentProcess};
    // SAFETY: private unnamed job, no inherited handle. Its final handle is
    // intentionally held until process exit, including forced termination.
    unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        anyhow::ensure!(!job.is_null(), "job unavailable");
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        anyhow::ensure!(
            SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
                size_of_val(&limits) as u32
            ) != 0
                && AssignProcessToJobObject(job, GetCurrentProcess()) != 0,
            "cannot contain proxy children: {}",
            std::io::Error::last_os_error()
        );
    }
    Ok(())
}
