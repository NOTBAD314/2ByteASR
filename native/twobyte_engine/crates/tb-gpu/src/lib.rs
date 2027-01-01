//! The compositor: uploads layer pictures, draws a scene and hands the frame
//! back as bytes or shows it in a window.
//!
//! The same [`Renderer::render`] produces the frame for the preview, for the
//! working views and for export, so they cannot disagree.
//!
//! This crate knows nothing about Python.

mod context;
mod filters;
mod pool;
pub mod readback;
pub mod reference;
mod renderer;
mod surface;
pub mod yuv;

use std::fmt;

pub use context::{AdapterSummary, ContextOptions, GpuContext};
pub use pool::{PixelFormat, PoolStats, TexturePool, Upload};
pub use renderer::{RenderOptions, RenderReport, Renderer};
pub use surface::{NativeWindow, PresentOutcome, WindowSurface};

/// Why the compositor could not do what was asked. The messages are for logs.
#[derive(Clone, Debug, PartialEq)]
pub enum GpuError {
    /// No graphics adapter could be opened.
    NoAdapter(String),
    Device(String),
    Scene(tb_scene::SceneError),
    /// A picture or frame is larger than this graphics card allows.
    TooLarge { width: u32, height: u32, limit: u32 },
    /// The bytes handed over do not match the stated size.
    BadPixels { expected: usize, found: usize },
    /// Nothing has been rendered yet.
    NoFrame,
    /// FIFO backpressure. No frame has been dropped.
    ReadbackFull,
    Surface(String),
    /// The graphics driver rejected an operation.
    Driver(String),
}

impl fmt::Display for GpuError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NoAdapter(message) => write!(f, "no usable graphics adapter: {message}"),
            Self::Device(message) => write!(f, "could not open the graphics device: {message}"),
            Self::Scene(error) => write!(f, "{error}"),
            Self::TooLarge { width, height, limit } => {
                write!(f, "{width}x{height} is larger than this graphics card allows ({limit} per side)")
            }
            Self::BadPixels { expected, found } => {
                write!(f, "expected {expected} bytes of pixels, got {found}")
            }
            Self::NoFrame => write!(f, "no frame has been rendered yet"),
            Self::ReadbackFull => write!(f, "readback queue is full, pop the oldest frame first"),
            Self::Surface(message) => write!(f, "window surface: {message}"),
            Self::Driver(message) => write!(f, "graphics driver error: {message}"),
        }
    }
}

impl std::error::Error for GpuError {}

impl From<tb_scene::SceneError> for GpuError {
    fn from(error: tb_scene::SceneError) -> Self {
        Self::Scene(error)
    }
}
