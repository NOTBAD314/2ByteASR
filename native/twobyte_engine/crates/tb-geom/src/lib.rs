//! Math for the 2ByteASR compositing engine.
//!
//! Everything here works in the project's own space unless a function says
//! otherwise: units are composition pixels, the origin is the top-left corner
//! of the composition, +X points right, +Y points down and +Z points into the
//! screen. That makes the space right-handed, and a positive rotation about
//! +Z turns clockwise on screen, which is what the 2D layers already do.
//!
//! This crate knows nothing about the GPU or about Python.

pub use glam::{
    DMat3 as Mat3, DMat4 as Mat4, DQuat as Quat, DVec2 as Vec2, DVec3 as Vec3, DVec4 as Vec4,
};

pub mod camera;
pub mod coords;
pub mod ray;
pub mod rotation;
pub mod transform;

pub use transform::Transform3D;
