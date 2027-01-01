//! Cancellable MF URL resolution shared by the video and audio workers.
//! The worker owns an initialized MTA and an MF startup reference. A late
//! completion must pair Begin/End and shut down an unclaimed source.
use crossbeam_channel::{Receiver, RecvTimeoutError, Sender, bounded};
use std::time::{Duration, Instant};
use windows::{
    Win32::{
        Foundation::{E_NOTIMPL, E_UNEXPECTED},
        Media::MediaFoundation::*,
    },
    core::{HRESULT, HSTRING, Interface, Ref, implement},
};

struct Delivery(Option<IMFMediaSource>);

// SAFETY: the only producer is an MF work-queue callback in the MTA. The
// private channel has exactly one consumer in that same COM apartment.
unsafe impl Send for Delivery {}

impl Drop for Delivery {
    fn drop(&mut self) {
        if let Some(source) = &self.0 {
            // SAFETY: this source was never handed to a reader.
            unsafe {
                let _ = source.Shutdown();
            }
        }
    }
}

#[implement(IMFAsyncCallback)]
struct Completion(Sender<windows::core::Result<Delivery>>);

impl IMFAsyncCallback_Impl for Completion_Impl {
    fn GetParameters(&self, _: *mut u32, _: *mut u32) -> windows::core::Result<()> {
        Err(E_NOTIMPL.into()) // default MF queue
    }

    fn Invoke(&self, result: Ref<IMFAsyncResult>) -> windows::core::Result<()> {
        let outcome = result.ok().and_then(|r| {
            // SAFETY: Begin passes its own retained resolver as callback state.
            // End also consumes cancelled and failed operations.
            unsafe {
                let resolver: IMFSourceResolver = r.GetState()?.cast()?;
                let mut kind = MF_OBJECT_INVALID;
                let mut object = None;
                resolver.EndCreateObjectFromURL(r, &mut kind, &mut object)?;
                if kind != MF_OBJECT_MEDIASOURCE {
                    return Err(E_UNEXPECTED.into());
                }
                let source = object
                    .ok_or_else(|| windows::core::Error::from(E_UNEXPECTED))?
                    .cast()?;
                Ok(Delivery(Some(source)))
            }
        });
        let _ = self.0.try_send(outcome);
        Ok(())
    }
}

/// Caller transfers the returned source to a SourceReader (default shutdown
/// semantics) or calls Shutdown itself if constructing that reader fails.
pub(crate) fn open(path: &str, cancelled: impl Fn() -> bool) -> Result<IMFMediaSource, String> {
    if cancelled() || path.contains('\0') {
        return Err("MF open cancelled or invalid path".into());
    }
    let deadline = Instant::now() + Duration::from_secs(2);
    let (tx, rx) = bounded(1);
    let callback: IMFAsyncCallback = Completion(tx).into();
    let mut cookie = None;
    // SAFETY: all input interfaces and path data are valid through Begin.
    let resolver = unsafe {
        let resolver = MFCreateSourceResolver().map_err(|e| e.to_string())?;
        resolver
            .BeginCreateObjectFromURL(
                &HSTRING::from(path),
                MF_RESOLUTION_MEDIASOURCE.0 as u32,
                None,
                Some(&mut cookie),
                &callback,
                &resolver,
            )
            .map_err(|e| e.to_string())?;
        resolver
    };
    let expired = || cancelled() || Instant::now() >= deadline;
    while !expired() {
        match rx.recv_timeout(Duration::from_millis(10)) {
            Ok(outcome) => {
                let mut delivery = outcome.map_err(|e| format!("MF resolve: {e}"))?;
                if expired() {
                    return Err("MF open completed after cancellation or timeout".into());
                }
                return delivery
                    .0
                    .take()
                    .ok_or_else(|| "MF returned no media source".into());
            }
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => break,
        }
    }
    if let Some(cookie) = cookie {
        // SAFETY: cookie belongs to this resolver and this request. Completion
        // racing this call is safe; Delivery cleans up on either MTA thread.
        unsafe {
            let _ = resolver.CancelObjectCreation(&cookie);
        }
    }
    Err("MF open cancelled or timed out".into())
}

pub(crate) struct Packet {
    pub flags: u32,
    pub timestamp: i64,
    pub sample: Option<IMFSample>,
}

// SAFETY: Packet is private to the MF work-queue callback and its single
// MTA consumer, which both run in the same COM apartment. Readers are not Send.
// A packet is consumed or dropped before the consumer leaves the MTA. Never
// expose IMFSample to a GUI, STA, or arbitrary presentation thread.
unsafe impl Send for Packet {}

#[implement(IMFSourceReaderCallback)]
struct Callback(Sender<windows::core::Result<Packet>>);

impl IMFSourceReaderCallback_Impl for Callback_Impl {
    fn OnReadSample(
        &self,
        status: HRESULT,
        _: u32,
        flags: u32,
        timestamp: i64,
        sample: Ref<IMFSample>,
    ) -> windows::core::Result<()> {
        let packet = status.ok().map(|()| Packet {
            flags,
            timestamp,
            sample: sample.cloned(),
        });
        let _ = self.0.try_send(packet);
        Ok(())
    }

    fn OnFlush(&self, _: u32) -> windows::core::Result<()> {
        Ok(())
    }
    fn OnEvent(&self, _: u32, _: Ref<IMFMediaEvent>) -> windows::core::Result<()> {
        Ok(())
    }
}

/// One channel per reader. The caller allows one in-flight ReadSample;
/// cancellation retires the reader before another request may be issued.
pub(crate) fn callback() -> (
    IMFSourceReaderCallback,
    Receiver<windows::core::Result<Packet>>,
) {
    let (tx, rx) = bounded(1);
    (Callback(tx).into(), rx)
}

#[cfg(test)]
mod tests {
    use super::open;

    #[test]
    fn pre_cancelled_or_nul_never_starts_mf() {
        assert!(open("unused.mp4", || true).is_err());
        assert!(open("invalid\0.mp4", || false).is_err());
    }
}
