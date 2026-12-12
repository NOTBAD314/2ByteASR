//! The data types of a scene.

use serde::{Deserialize, Serialize};
use tb_geom::{Quat, Transform3D, Vec3};

fn yes() -> bool {
    true
}
fn one() -> f64 {
    1.0
}
fn ones() -> [f64; 3] {
    [1.0; 3]
}
fn identity_quat() -> [f64; 4] {
    [0.0, 0.0, 0.0, 1.0]
}
fn whole_texture() -> [f64; 4] {
    [0.0, 0.0, 1.0, 1.0]
}
fn film_width() -> f64 {
    tb_geom::camera::DEFAULT_FILM_WIDTH_MM
}
fn focal_length() -> f64 {
    tb_geom::camera::DEFAULT_FOCAL_LENGTH_MM
}

/// One frame of one composition.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct CompScene {
    pub ir_version: u32,
    /// Composition size in pixels.
    pub width: u32,
    pub height: u32,
    #[serde(default)]
    pub time_seconds: f64,
    /// Premultiplied RGBA, 0..1. Transparent by default.
    #[serde(default)]
    pub background: [f32; 4],
    #[serde(default)]
    pub color: ColorPipeline,
    /// Bottom layer first, the same order the tracks are drawn in.
    #[serde(default)]
    pub layers: Vec<LayerNode>,
    /// Id of the camera layer to look through. Without one, the topmost
    /// visible camera layer is used, and failing that the default camera.
    #[serde(default)]
    pub active_camera: Option<String>,
    /// Replaces the camera for the working views (custom, top, front).
    #[serde(default)]
    pub view: Option<ViewOverride>,
    /// Reserved for hiding 3D layers behind filmed foreground.
    #[serde(default)]
    pub depth_occlusion: Option<DepthOcclusionPass>,
    /// Reserved for a solved camera track.
    #[serde(default)]
    pub camera_track: Option<CameraTrackSolve>,
}

/// How colours are combined.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ColorPipeline {
    /// 8-bit display-referred sRGB, blended on the encoded values: what the
    /// application's own compositor does.
    #[default]
    Srgb8,
    /// Reserved: blend in linear light.
    Linear,
}

/// The blend modes the application offers, under the names it stores
/// (`twobyteasr/playback/blend_modes.py`). Until 2026-12-10 there were six:
/// normal, screen, multiply, overlay, soft light, addition; the other twenty
/// complete the Photoshop / After Effects list. An engine built before then
/// refuses a scene naming one of them, so the application asks the loaded
/// module for `BLEND_MODES` first.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum BlendMode {
    #[default]
    #[serde(rename = "normal")]
    Normal,
    #[serde(rename = "darken")]
    Darken,
    #[serde(rename = "multiply")]
    Multiply,
    #[serde(rename = "colorBurn")]
    ColorBurn,
    #[serde(rename = "linearBurn")]
    LinearBurn,
    #[serde(rename = "darkerColor")]
    DarkerColor,
    #[serde(rename = "lighten")]
    Lighten,
    #[serde(rename = "screen")]
    Screen,
    #[serde(rename = "colorDodge")]
    ColorDodge,
    #[serde(rename = "addition")]
    Addition,
    #[serde(rename = "lighterColor")]
    LighterColor,
    #[serde(rename = "overlay")]
    Overlay,
    #[serde(rename = "softLight")]
    SoftLight,
    #[serde(rename = "hardLight")]
    HardLight,
    #[serde(rename = "vividLight")]
    VividLight,
    #[serde(rename = "linearLight")]
    LinearLight,
    #[serde(rename = "pinLight")]
    PinLight,
    #[serde(rename = "hardMix")]
    HardMix,
    #[serde(rename = "difference")]
    Difference,
    #[serde(rename = "exclusion")]
    Exclusion,
    #[serde(rename = "subtract")]
    Subtract,
    #[serde(rename = "divide")]
    Divide,
    #[serde(rename = "hue")]
    Hue,
    #[serde(rename = "saturation")]
    Saturation,
    #[serde(rename = "color")]
    Color,
    #[serde(rename = "luminosity")]
    Luminosity,
}

impl BlendMode {
    /// In the order of the application's menu.
    pub const ALL: [BlendMode; 26] = [
        BlendMode::Normal,
        BlendMode::Darken,
        BlendMode::Multiply,
        BlendMode::ColorBurn,
        BlendMode::LinearBurn,
        BlendMode::DarkerColor,
        BlendMode::Lighten,
        BlendMode::Screen,
        BlendMode::ColorDodge,
        BlendMode::Addition,
        BlendMode::LighterColor,
        BlendMode::Overlay,
        BlendMode::SoftLight,
        BlendMode::HardLight,
        BlendMode::VividLight,
        BlendMode::LinearLight,
        BlendMode::PinLight,
        BlendMode::HardMix,
        BlendMode::Difference,
        BlendMode::Exclusion,
        BlendMode::Subtract,
        BlendMode::Divide,
        BlendMode::Hue,
        BlendMode::Saturation,
        BlendMode::Color,
        BlendMode::Luminosity,
    ];

    /// The stored name (the same as the serde name).
    pub fn name(self) -> &'static str {
        match self {
            BlendMode::Normal => "normal",
            BlendMode::Darken => "darken",
            BlendMode::Multiply => "multiply",
            BlendMode::ColorBurn => "colorBurn",
            BlendMode::LinearBurn => "linearBurn",
            BlendMode::DarkerColor => "darkerColor",
            BlendMode::Lighten => "lighten",
            BlendMode::Screen => "screen",
            BlendMode::ColorDodge => "colorDodge",
            BlendMode::Addition => "addition",
            BlendMode::LighterColor => "lighterColor",
            BlendMode::Overlay => "overlay",
            BlendMode::SoftLight => "softLight",
            BlendMode::HardLight => "hardLight",
            BlendMode::VividLight => "vividLight",
            BlendMode::LinearLight => "linearLight",
            BlendMode::PinLight => "pinLight",
            BlendMode::HardMix => "hardMix",
            BlendMode::Difference => "difference",
            BlendMode::Exclusion => "exclusion",
            BlendMode::Subtract => "subtract",
            BlendMode::Divide => "divide",
            BlendMode::Hue => "hue",
            BlendMode::Saturation => "saturation",
            BlendMode::Color => "color",
            BlendMode::Luminosity => "luminosity",
        }
    }
}

/// One layer: a clip, a caption, a null, a camera.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct LayerNode {
    pub id: String,
    #[serde(default)]
    pub parent_id: Option<String>,
    /// 3D layers are drawn through the camera and sorted in depth with their
    /// 3D neighbours; 2D layers are drawn flat in track order.
    #[serde(default)]
    pub is_3d: bool,
    #[serde(default = "yes")]
    pub visible: bool,
    #[serde(default = "one")]
    pub opacity: f64,
    #[serde(default)]
    pub blend: BlendMode,
    #[serde(default)]
    pub transform: TransformNode,
    /// A movement added after the layer's own transform and before its
    /// parent's: 4x4, column-major. The application's own parents ("moved by
    /// what the parent has done since it was bound") arrive here already
    /// solved, since they are not a plain chain of matrices.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub carry: Option<[f64; 16]>,
    pub content: Content,
}

/// A layer's transform as it travels in JSON.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct TransformNode {
    #[serde(default)]
    pub anchor: [f64; 3],
    #[serde(default)]
    pub position: [f64; 3],
    #[serde(default = "ones")]
    pub scale: [f64; 3],
    /// Quaternion as x, y, z, w.
    #[serde(default = "identity_quat")]
    pub orientation: [f64; 4],
    /// Degrees about X, Y, Z; may exceed a full turn.
    #[serde(default)]
    pub rotation: [f64; 3],
}

impl Default for TransformNode {
    fn default() -> Self {
        Self {
            anchor: [0.0; 3],
            position: [0.0; 3],
            scale: ones(),
            orientation: identity_quat(),
            rotation: [0.0; 3],
        }
    }
}

impl TransformNode {
    pub fn to_geom(&self) -> Transform3D {
        let q = Quat::from_array(self.orientation);
        Transform3D {
            anchor: Vec3::from_array(self.anchor),
            position: Vec3::from_array(self.position),
            scale: Vec3::from_array(self.scale),
            orientation: if q.length_squared() > 1e-24 { q.normalize() } else { Quat::IDENTITY },
            rotation_deg: Vec3::from_array(self.rotation),
        }
    }

    pub fn from_geom(t: &Transform3D) -> Self {
        Self {
            anchor: t.anchor.to_array(),
            position: t.position.to_array(),
            scale: t.scale.to_array(),
            orientation: t.orientation.to_array(),
            rotation: t.rotation_deg.to_array(),
        }
    }

    pub fn is_finite(&self) -> bool {
        self.anchor.iter().chain(&self.position).chain(&self.scale).chain(&self.rotation).all(|v| v.is_finite())
            && self.orientation.iter().all(|v| v.is_finite())
    }
}

/// What a layer is.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Content {
    /// A flat picture: a video frame, an image, a rendered caption.
    Card(CardNode),
    /// Drives its children and draws nothing.
    Null,
    Camera(CameraNode),
    /// Draws nothing itself; ends the run of 3D layers below it.
    Adjustment,
    /// Reserved.
    Light(LightNode),
    /// Reserved.
    Model3d(Model3DNode),
    /// Reserved.
    ExtrudedText(ExtrudedTextNode),
}

impl Content {
    /// Whether the layer puts pixels on screen in this version of the engine.
    pub fn draws(&self) -> bool {
        matches!(self, Content::Card(_))
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct CardNode {
    /// Key of a texture uploaded to the engine.
    pub texture: String,
    /// `[x, y, width, height]` of the picture in the layer's own space, z = 0.
    pub rect: [f64; 4],
    /// `[u0, v0, u1, v1]` of the part of the texture shown.
    #[serde(default = "whole_texture")]
    pub uv: [f64; 4],
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CameraMode {
    /// Aimed by its own orientation and rotation.
    #[default]
    OneNode,
    /// Aimed at its point of interest; orientation and rotation turn it further.
    TwoNode,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct CameraNode {
    #[serde(default)]
    pub mode: CameraMode,
    /// In the camera's parent space. Only used by two-node cameras.
    #[serde(default)]
    pub point_of_interest: [f64; 3],
    #[serde(default = "focal_length")]
    pub focal_length_mm: f64,
    #[serde(default = "film_width")]
    pub film_width_mm: f64,
    /// Clip planes in pixels from the camera. Chosen from the composition size when absent.
    #[serde(default)]
    pub near: Option<f64>,
    #[serde(default)]
    pub far: Option<f64>,
    /// Reserved for depth of field.
    #[serde(default)]
    pub dof_enabled: bool,
    #[serde(default)]
    pub focus_distance: f64,
    #[serde(default)]
    pub aperture: f64,
    #[serde(default)]
    pub blur_level: f64,
}

impl Default for CameraNode {
    fn default() -> Self {
        Self {
            mode: CameraMode::OneNode,
            point_of_interest: [0.0; 3],
            focal_length_mm: focal_length(),
            film_width_mm: film_width(),
            near: None,
            far: None,
            dof_enabled: false,
            focus_distance: 0.0,
            aperture: 0.0,
            blur_level: 0.0,
        }
    }
}

/// A view that is not a camera layer: the custom, top and front working views.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ViewOverride {
    /// The view's matrix to composition space, column-major.
    pub world: [f64; 16],
    pub projection: ViewProjection,
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum ViewProjection {
    Perspective { horizontal_fov_degrees: f64, near: f64, far: f64 },
    /// `width` composition pixels span the picture.
    Orthographic { width: f64, near: f64, far: f64 },
}

/// Reserved: a light for the advanced 3D renderer.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct LightNode {
    #[serde(default)]
    pub light_type: String,
    #[serde(default)]
    pub color: [f32; 3],
    #[serde(default)]
    pub intensity: f64,
    #[serde(default)]
    pub casts_shadows: bool,
}

/// Reserved: an imported glTF / GLB model.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Model3DNode {
    #[serde(default)]
    pub asset: String,
}

/// Reserved: text extruded into geometry.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct ExtrudedTextNode {
    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub font: String,
    #[serde(default)]
    pub depth: f64,
    #[serde(default)]
    pub bevel: f64,
}

/// Reserved: per-pixel depth and matte of the filmed footage, so 3D layers can
/// pass behind people in the shot.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct DepthOcclusionPass {
    #[serde(default)]
    pub enabled: bool,
    /// Texture key of a depth map aligned with the composition.
    #[serde(default)]
    pub depth_texture: Option<String>,
    /// Texture key of a foreground matte aligned with the composition.
    #[serde(default)]
    pub matte_texture: Option<String>,
    /// Scene distances the depth map's 0 and 1 stand for.
    #[serde(default)]
    pub near: f64,
    #[serde(default)]
    pub far: f64,
}

/// Reserved: a camera solved from footage, one entry per frame.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct CameraTrackSolve {
    #[serde(default)]
    pub frames: Vec<TrackedCameraFrame>,
    /// Sparse point cloud in composition space.
    #[serde(default)]
    pub points: Vec<[f64; 3]>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TrackedCameraFrame {
    pub time_seconds: f64,
    /// Camera matrix to composition space, column-major.
    pub world: [f64; 16],
    pub focal_length_mm: f64,
    /// Radial k1, k2, k3 and tangential p1, p2.
    #[serde(default)]
    pub distortion: [f64; 5],
}
