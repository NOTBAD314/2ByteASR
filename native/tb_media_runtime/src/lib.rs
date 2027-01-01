//! One device per preview or export. The engine crates remain standalone.
pub mod composer;
mod projection;
#[cfg(feature = "python")]
mod python;
mod session;
pub mod stamp;
pub use session::{DeviceHealth, GpuSession, Role};

pub const API_VERSION: u32 = 1;

pub use tb_caption_fx::Scene as CaptionScene;
#[cfg(windows)]
pub mod export;
