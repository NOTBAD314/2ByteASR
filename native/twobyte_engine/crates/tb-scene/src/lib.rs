//! The scene the Python side hands to the engine for one frame.
//!
//! It is plain data: every keyframe, wiggle and parent link has already been
//! evaluated for the frame's time by the application, which stays the single
//! place where animation is interpreted. The engine only turns transforms into
//! matrices, decides the drawing order and draws.
//!
//! The JSON form is the contract with `twobyteasr/playback/gpu_scene.py`.
//! Fields may be added with a default; a change that an older engine would
//! misread raises [`IR_VERSION`].
//!
//! This crate knows nothing about the GPU or about Python.

mod frame;
mod graph;
mod ir;
mod runs;

pub use frame::*;
pub use graph::{MAX_SIDE, ResolvedCamera, SceneError};
pub use ir::*;
pub use runs::{RenderRun, RunKind};

/// Version of the scene description this engine reads.
pub const IR_VERSION: u32 = 1;
