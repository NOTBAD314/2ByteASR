//! One asynchronous MF read at a time. A cancelled or timed-out reader is
//! discarded along with its channel, so a late completion cannot cross a seek.
pub(super) use crate::mf_source::Packet;
use crossbeam_channel::{Receiver, RecvTimeoutError};
use std::time::{Duration, Instant};
use windows::{
    Win32::{
        Foundation::{E_FAIL, ERROR_TIMEOUT},
        Media::MediaFoundation::*,
    },
    core::{Error, HRESULT, Result},
};

pub(super) struct Budget<'a> {
    deadline: Instant,
    cancel: &'a dyn Fn() -> bool,
}

impl<'a> Budget<'a> {
    pub fn new(cancel: &'a dyn Fn() -> bool) -> Self {
        Self {
            deadline: Instant::now() + Duration::from_secs(2),
            cancel,
        }
    }

    pub fn check(&self) -> Result<()> {
        if (self.cancel)() {
            return Err(MF_E_OPERATION_CANCELLED.into());
        }
        if Instant::now() >= self.deadline {
            return Err(HRESULT::from_win32(ERROR_TIMEOUT.0).into());
        }
        Ok(())
    }

    fn wait<T>(&self, rx: &Receiver<Result<T>>) -> Result<T> {
        loop {
            self.check()?;
            let delay = self
                .deadline
                .saturating_duration_since(Instant::now())
                .min(Duration::from_millis(5));
            match rx.recv_timeout(delay) {
                Ok(packet) => {
                    self.check()?;
                    return packet;
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => return Err(MF_E_SHUTDOWN.into()),
            }
        }
    }
}

pub(super) struct Source {
    pub reader: IMFSourceReader,
    rx: Receiver<Result<Packet>>,
}

impl Source {
    pub fn open(path: &str, budget: &Budget<'_>) -> Result<Self> {
        budget.check()?;
        let (callback, rx) = crate::mf_source::callback();
        // The callback and attributes are retained by MF. Ownership of the
        // media source passes to the reader only on successful construction.
        unsafe {
            let mut attrs = None;
            MFCreateAttributes(&mut attrs, 1)?;
            let attrs = attrs.ok_or_else(|| Error::from_hresult(E_FAIL))?;
            attrs.SetUnknown(&MF_SOURCE_READER_ASYNC_CALLBACK, &callback)?;
            let media = crate::mf_source::open(path, || budget.check().is_err())
                .map_err(|e| Error::new(E_FAIL, e))?;
            let reader = match MFCreateSourceReaderFromMediaSource(&media, &attrs) {
                Ok(reader) => reader,
                Err(e) => {
                    let _ = media.Shutdown();
                    return Err(e);
                }
            };
            budget.check()?;
            reader.SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS.0 as u32, false)?;
            Ok(Self { reader, rx })
        }
    }

    pub fn next(&self, stream: u32, budget: &Budget<'_>) -> Result<Packet> {
        budget.check()?;
        // In async mode the four output pointers must be null. Any failure
        // retires this reader; no subsequent call can consume an old sample.
        unsafe {
            self.reader.ReadSample(stream, 0, None, None, None, None)?;
        }
        let packet = budget.wait(&self.rx);
        if packet.is_err() {
            unsafe {
                let _ = self.reader.Flush(stream);
            }
        }
        packet
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stalled_audio_callback_obeys_one_budget_and_cancellation() {
        let (sender, rx) = crossbeam_channel::bounded::<Result<u32>>(1);
        let expired = Budget {
            deadline: Instant::now() + Duration::from_millis(15),
            cancel: &|| false,
        };
        assert_eq!(
            expired.wait(&rx).unwrap_err().code(),
            HRESULT::from_win32(ERROR_TIMEOUT.0)
        );
        sender.send(Ok(41)).unwrap();
        // Completing after expiry cannot buy a new two-second budget.
        assert!(expired.wait(&rx).is_err());
        assert_eq!(
            Budget::new(&|| true).wait(&rx).unwrap_err().code(),
            MF_E_OPERATION_CANCELLED
        );
        assert_eq!(rx.try_recv().unwrap().unwrap(), 41);
    }
}
