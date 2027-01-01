//! Direct H.264 Annex B packets from the compositor's DX12 device.
//!
//! Each accepted input has one output, in presentation order. Call finish
//! at end of stream. On failure discard the partial stream and restart via
//! the caller's compatibility backend; never splice two encoders mid-GOP.
#[cfg(windows)]
mod convert;
#[cfg(windows)]
mod driver;
#[cfg(windows)]
mod dx12;

#[derive(Clone, Copy, Debug)]
pub struct Config {
    pub width: u32,
    pub height: u32,
    pub fps_num: u32,
    pub fps_den: u32,
    /// Target bits per second. Must be zero for RateControl::Quality.
    pub bitrate: u32,
}

/// H.264 rate control; these choices never change the preset or frame size.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RateControl {
    Constant,
    /// Maximum bits per second. Zero lets NVENC choose the peak rate.
    Variable {
        max_bitrate: u32,
    },
    /// VBR target CQ 1..=51 with no requested bitrate or maximum.
    Quality(u8),
}

impl Config {
    fn validate(self, rate: RateControl) -> Result<(), String> {
        if !matches!(self.width, 2..=4096)
            || !matches!(self.height, 2..=4096)
            || (self.width | self.height) & 1 != 0
        {
            return Err("H.264 NV12 needs even dimensions in 2..=4096".into());
        }
        if self.fps_num == 0
            || self.fps_den == 0
            || (self.bitrate == 0 && !matches!(rate, RateControl::Quality(_)))
            // The two-second GOP must fit u32 without colliding with
            // NVENC_INFINITE_GOPLENGTH (UINT32_MAX).
            || (2 * u64::from(self.fps_num)).div_ceil(u64::from(self.fps_den)) >= u64::from(u32::MAX)
        {
            return Err("invalid NVENC frame rate or bitrate".into());
        }
        match rate {
            RateControl::Variable { max_bitrate }
                if max_bitrate != 0 && max_bitrate < self.bitrate =>
            {
                Err("NVENC peak bitrate is below target bitrate".into())
            }
            RateControl::Quality(cq) if self.bitrate != 0 || !(1..=51).contains(&cq) => {
                Err("NVENC target quality needs CQ 1..=51 and bitrate zero".into())
            }
            _ => Ok(()),
        }
    }
}

#[derive(Debug)]
pub struct Packet {
    pub pts: u64,
    pub data: Vec<u8>,
    pub keyframe: bool,
}

#[derive(Debug, Default, Copy, Clone)]
pub struct Stats {
    pub submitted: u64,
    pub packets: u64,
    pub compressed_bytes: u64,
    pub peak_pending: u32,
    pub output_fence: u64,
}

/// The same final premultiplied SDR texture can be used by a future AMF backend.
pub trait HardwareEncoder: Send {
    fn push(&mut self, rgba: &wgpu::Texture, pts: u64) -> Result<Vec<Packet>, String>;
    fn finish(&mut self) -> Result<Vec<Packet>, String>;
}

pub struct NvEncoder {
    #[cfg(windows)]
    inner: dx12::Encoder,
    #[cfg(not(windows))]
    _private: (),
}

#[cfg(not(windows))]
const UNAVAILABLE: &str = "D3D12 NVENC requires Windows";

impl NvEncoder {
    pub fn new(device: &wgpu::Device, queue: &wgpu::Queue, config: Config) -> Result<Self, String> {
        Self::with_rate_control(device, queue, config, RateControl::Constant)
    }

    pub fn with_rate_control(
        device: &wgpu::Device,
        queue: &wgpu::Queue,
        config: Config,
        rate: RateControl,
    ) -> Result<Self, String> {
        config.validate(rate)?;
        #[cfg(windows)]
        {
            Ok(Self {
                inner: dx12::Encoder::new(device, queue, config, rate)?,
            })
        }
        #[cfg(not(windows))]
        {
            let _ = (device, queue);
            Err(UNAVAILABLE.into())
        }
    }

    /// Standalone conversion, after composition has already been submitted.
    pub fn push(&mut self, rgba: &wgpu::Texture, pts: u64) -> Result<Vec<Packet>, String> {
        #[cfg(windows)]
        {
            self.inner.push(None, rgba, pts)
        }
        #[cfg(not(windows))]
        {
            let _ = (rgba, pts);
            Err(UNAVAILABLE.into())
        }
    }

    /// Append NV12 conversion to the compositor's commands and submit once.
    pub fn push_with_encoder(
        &mut self,
        commands: wgpu::CommandEncoder,
        rgba: &wgpu::Texture,
        pts: u64,
    ) -> Result<Vec<Packet>, String> {
        #[cfg(windows)]
        {
            self.inner.push(Some(commands), rgba, pts)
        }
        #[cfg(not(windows))]
        {
            let _ = (commands, rgba, pts);
            Err(UNAVAILABLE.into())
        }
    }

    pub fn finish(&mut self) -> Result<Vec<Packet>, String> {
        #[cfg(windows)]
        {
            self.inner.finish()
        }
        #[cfg(not(windows))]
        {
            Err(UNAVAILABLE.into())
        }
    }

    pub fn stats(&self) -> Stats {
        #[cfg(windows)]
        {
            self.inner.stats
        }
        #[cfg(not(windows))]
        {
            Stats::default()
        }
    }
}

impl HardwareEncoder for NvEncoder {
    fn push(&mut self, rgba: &wgpu::Texture, pts: u64) -> Result<Vec<Packet>, String> {
        NvEncoder::push(self, rgba, pts)
    }
    fn finish(&mut self) -> Result<Vec<Packet>, String> {
        NvEncoder::finish(self)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const UHD: Config = Config {
        width: 3840,
        height: 2160,
        fps_num: 60000,
        fps_den: 1001,
        bitrate: 70_000_000,
    };

    #[test]
    fn reject_conflicting_rate_settings_instead_of_clamping() {
        use RateControl::{Quality, Variable};
        let no_rate = Config { bitrate: 0, ..UHD };
        for cq in [1, 18, 51] {
            assert!(no_rate.validate(Quality(cq)).is_ok());
            assert!(UHD.validate(Quality(cq)).is_err());
        }
        for cq in [0, 52, 255] {
            assert!(no_rate.validate(Quality(cq)).is_err());
        }
        for max_bitrate in [0, UHD.bitrate, UHD.bitrate + 1] {
            assert!(UHD.validate(Variable { max_bitrate }).is_ok());
            assert!(no_rate.validate(Variable { max_bitrate }).is_err());
        }
        assert!(
            UHD.validate(Variable {
                max_bitrate: UHD.bitrate - 1
            })
            .is_err()
        );
    }

    #[test]
    fn fractional_fps_and_even_uhd() {
        assert!(UHD.validate(RateControl::Constant).is_ok());
        for invalid in [
            Config { width: 3839, ..UHD },
            Config {
                height: 2159,
                ..UHD
            },
            Config { width: 0, ..UHD },
            Config {
                height: u32::MAX,
                ..UHD
            },
            Config { fps_num: 0, ..UHD },
            Config { fps_den: 0, ..UHD },
            Config { bitrate: 0, ..UHD },
            Config {
                fps_num: u32::MAX,
                fps_den: 1,
                ..UHD
            },
        ] {
            assert!(invalid.validate(RateControl::Constant).is_err());
        }
    }
}
