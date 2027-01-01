//! Immutable time and colour contracts. No floating point time accumulation.
use serde::{Deserialize, Serialize};
use std::collections::VecDeque;
use tb_scene::{ChromaLocation, ColorSpec, Matrix, Range, Transfer};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub struct RationalTime {
    pub ticks: i64,
    pub scale: u32,
}
impl RationalTime {
    pub fn at(frame: i64, [num, den]: [u32; 2]) -> Result<Self, String> {
        if frame < 0 || num == 0 || den == 0 {
            return Err("invalid output clock".into());
        }
        Ok(Self {
            ticks: frame
                .checked_mul(i64::from(den))
                .ok_or("frame time overflow")?,
            scale: num,
        })
    }
    pub fn micros(self) -> Result<i64, String> {
        if self.scale == 0 || self.ticks < 0 {
            return Err("invalid project time".into());
        }
        let n = i128::from(self.ticks) * 1_000_000;
        let d = i128::from(self.scale);
        ((n + d / 2) / d)
            .try_into()
            .map_err(|_| "time out of range".into())
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Alpha {
    Opaque,
    Premultiplied,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub struct ColorDescriptor {
    pub spec: ColorSpec,
    pub bit_depth: u8,
    pub alpha: Alpha,
}
impl ColorDescriptor {
    pub fn sdr(bt709: bool, full: bool, chroma_location: ChromaLocation, alpha: Alpha) -> Self {
        Self {
            spec: ColorSpec {
                matrix: if bt709 { Matrix::Bt709 } else { Matrix::Bt601 },
                range: if full { Range::Full } else { Range::Limited },
                chroma_location,
                transfer: Transfer::Srgb,
            },
            bit_depth: 8,
            alpha,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize)]
pub enum ZeroCopy {
    Z0,
    Z1,
    Z2,
}

#[derive(Clone, Debug, Serialize)]
pub struct SourceStamp {
    pub track: String,
    pub clip: String,
    pub request_us: i64,
    pub lookup_us: i64,
    pub pts_us: i64,
    pub color: ColorDescriptor,
    pub level: ZeroCopy,
}
#[derive(Clone, Debug, Serialize)]
pub struct CaptionStamp {
    pub id: String,
    pub local_us: i64,
    pub cut_phase_us: i64,
}
#[derive(Clone, Debug, Serialize)]
pub struct FrameStamp {
    pub project: u64,
    pub revision: u64,
    pub generation: u64,
    pub frame: i64,
    pub project_time: RationalTime,
    pub sources: Vec<SourceStamp>,
    pub captions: Vec<CaptionStamp>,
}
impl FrameStamp {
    /// A black gap has no decoder and must not raise the direct-import rate.
    pub fn level(&self) -> Option<ZeroCopy> {
        self.sources.iter().map(|s| s.level).min()
    }
}

#[derive(Default, Clone, Debug, Serialize)]
pub struct StageMicros {
    pub decode_wait: u64,
    pub planes: u64,
    pub composite: u64,
    pub caption: u64,
    pub submit: u64,
    pub encode: u64,
    pub total: u64,
}
#[derive(Clone, Debug, Serialize)]
pub struct FrameTrace {
    pub session: u64,
    pub stamp: FrameStamp,
    pub level: Option<ZeroCopy>,
    pub stages_us: StageMicros,
    pub submitted_at_us: u64,
    pub presented: bool,
    pub caption_drawn: bool,
    pub gpu_copies: usize,
    pub video_uploads: usize,
    pub glyph_uploads: u64,
}
impl FrameTrace {
    pub fn new(session: u64, stamp: FrameStamp, stages_us: StageMicros) -> Self {
        let count = |level| stamp.sources.iter().filter(|s| s.level == level).count();
        Self {
            session,
            level: stamp.level(),
            gpu_copies: count(ZeroCopy::Z1),
            video_uploads: count(ZeroCopy::Z0),
            stamp,
            stages_us,
            submitted_at_us: 0,
            presented: false,
            caption_drawn: false,
            glyph_uploads: 0,
        }
    }
}

/// Bounded, drainable history. Losing diagnostics must never block playback.
#[derive(Default)]
pub struct TraceLog {
    frames: VecDeque<FrameTrace>,
    overflow: u64,
}
impl TraceLog {
    pub const LIMIT: usize = 2048;
    pub fn push(&mut self, trace: FrameTrace) {
        if self.frames.len() >= Self::LIMIT {
            self.frames.pop_front();
            self.overflow += 1;
        }
        self.frames.push_back(trace);
    }
    pub fn take(&mut self) -> (u64, VecDeque<FrameTrace>) {
        (
            std::mem::take(&mut self.overflow),
            std::mem::take(&mut self.frames),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_ntsc_and_bad_clocks() {
        let t = RationalTime::at(360000, [60000, 1001]).unwrap();
        assert_eq!(t.micros().unwrap(), 6_006_000_000);
        assert_eq!(
            RationalTime::at(1, [60, 1]).unwrap().micros().unwrap(),
            16667
        );
        for (i, r) in [(-1, [60, 1]), (0, [1, 0]), (0, [0, 1]), (i64::MAX, [1, 2])] {
            assert!(RationalTime::at(i, r).is_err())
        }
    }
    #[test]
    fn traces_report_weakest_source_and_loss() {
        let mut stamp = FrameStamp {
            project: 1,
            revision: 8,
            generation: 2,
            frame: 0,
            project_time: RationalTime::at(0, [60, 1]).unwrap(),
            sources: vec![],
            captions: vec![],
        };
        assert_eq!(stamp.level(), None);
        for level in [ZeroCopy::Z2, ZeroCopy::Z1, ZeroCopy::Z0] {
            stamp.sources.push(SourceStamp {
                track: "V1".into(),
                clip: "c".into(),
                request_us: 42,
                lookup_us: 82,
                pts_us: 40,
                color: ColorDescriptor::sdr(true, false, ChromaLocation::Left, Alpha::Opaque),
                level,
            });
            assert_eq!(stamp.level(), Some(level));
        }
        let mut log = TraceLog::default();
        for i in 0..TraceLog::LIMIT + 1 {
            stamp.frame = i as i64;
            log.push(FrameTrace::new(3, stamp.clone(), StageMicros::default()));
        }
        let (lost, frames) = log.take();
        assert_eq!(
            (
                lost,
                frames[0].stamp.frame,
                frames[0].video_uploads,
                frames[0].gpu_copies
            ),
            (1, 1, 1, 1)
        );
        assert!(log.take().1.is_empty());
    }
}
