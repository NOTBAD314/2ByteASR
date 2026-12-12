//! Checking a scene, cascading parent transforms and finding the camera.

use std::collections::HashMap;
use std::fmt;

use tb_geom::camera::{
    default_camera_world, default_clip_planes, horizontal_fov, look_at_world, orthographic_view,
    perspective, view_from_world,
};
use tb_geom::{Mat4, Vec3};

use crate::ir::{CameraMode, CameraNode, CompScene, Content, LayerNode, ViewProjection};
use crate::IR_VERSION;

/// Largest composition side the engine accepts.
pub const MAX_SIDE: u32 = 16_384;

/// Why a scene cannot be drawn. The messages are for logs.
#[derive(Clone, Debug, PartialEq)]
pub enum SceneError {
    Json(String),
    UnsupportedVersion { found: u32, supported: u32 },
    BadSize { width: u32, height: u32 },
    EmptyId,
    DuplicateId(String),
    UnknownParent { layer: String, parent: String },
    ParentCycle { layer: String },
    NotFinite { layer: String },
    UnknownCamera(String),
    BadCamera { layer: String, reason: &'static str },
    BadView(&'static str),
}

impl fmt::Display for SceneError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Json(message) => write!(f, "scene is not valid JSON for this engine: {message}"),
            Self::UnsupportedVersion { found, supported } => {
                write!(f, "scene version {found} is not supported (this engine reads version {supported})")
            }
            Self::BadSize { width, height } => {
                write!(f, "composition size {width}x{height} is outside 1..={MAX_SIDE}")
            }
            Self::EmptyId => write!(f, "a layer has an empty id"),
            Self::DuplicateId(id) => write!(f, "two layers share the id {id:?}"),
            Self::UnknownParent { layer, parent } => {
                write!(f, "layer {layer:?} names a parent {parent:?} that is not in the scene")
            }
            Self::ParentCycle { layer } => write!(f, "layer {layer:?} is its own ancestor"),
            Self::NotFinite { layer } => write!(f, "layer {layer:?} has a value that is not a finite number"),
            Self::UnknownCamera(id) => write!(f, "active camera {id:?} is not a camera layer in the scene"),
            Self::BadCamera { layer, reason } => write!(f, "camera {layer:?}: {reason}"),
            Self::BadView(reason) => write!(f, "view override: {reason}"),
        }
    }
}

impl std::error::Error for SceneError {}

/// The view a frame is drawn through.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct ResolvedCamera {
    /// Camera to composition space, without scale.
    pub world: Mat4,
    /// Composition space to camera space.
    pub view: Mat4,
    pub projection: Mat4,
    /// Index of the camera layer, when the view comes from one.
    pub layer: Option<usize>,
    /// True when the composition has no camera and the standard one is used.
    pub is_default: bool,
}

impl ResolvedCamera {
    pub fn view_projection(&self) -> Mat4 {
        self.projection * self.view
    }
}

impl CompScene {
    /// An empty, transparent composition.
    pub fn new(width: u32, height: u32) -> Self {
        Self {
            ir_version: IR_VERSION,
            width,
            height,
            time_seconds: 0.0,
            background: [0.0; 4],
            color: Default::default(),
            layers: Vec::new(),
            active_camera: None,
            view: None,
            depth_occlusion: None,
            camera_track: None,
        }
    }

    /// Reads and checks a scene.
    pub fn from_json(text: &str) -> Result<Self, SceneError> {
        // The version is read first so that a newer scene is reported as such
        // rather than as whatever field this engine does not understand.
        #[derive(serde::Deserialize)]
        struct Version {
            ir_version: u32,
        }
        let version: Version = serde_json::from_str(text).map_err(|e| SceneError::Json(e.to_string()))?;
        if version.ir_version != IR_VERSION {
            return Err(SceneError::UnsupportedVersion { found: version.ir_version, supported: IR_VERSION });
        }
        let scene: Self = serde_json::from_str(text).map_err(|e| SceneError::Json(e.to_string()))?;
        scene.validate()?;
        Ok(scene)
    }

    pub fn to_json(&self) -> String {
        serde_json::to_string(self).expect("a scene is always serialisable")
    }

    /// Checks everything that does not need matrices.
    pub fn validate(&self) -> Result<(), SceneError> {
        if self.ir_version != IR_VERSION {
            return Err(SceneError::UnsupportedVersion { found: self.ir_version, supported: IR_VERSION });
        }
        if self.width == 0 || self.height == 0 || self.width > MAX_SIDE || self.height > MAX_SIDE {
            return Err(SceneError::BadSize { width: self.width, height: self.height });
        }
        let mut seen = HashMap::with_capacity(self.layers.len());
        for (index, layer) in self.layers.iter().enumerate() {
            if layer.id.is_empty() {
                return Err(SceneError::EmptyId);
            }
            if seen.insert(layer.id.as_str(), index).is_some() {
                return Err(SceneError::DuplicateId(layer.id.clone()));
            }
            if !layer_is_finite(layer) {
                return Err(SceneError::NotFinite { layer: layer.id.clone() });
            }
        }
        for layer in &self.layers {
            if let Some(parent) = &layer.parent_id {
                if !seen.contains_key(parent.as_str()) {
                    return Err(SceneError::UnknownParent { layer: layer.id.clone(), parent: parent.clone() });
                }
            }
        }
        Ok(())
    }

    /// Each layer's matrix to composition space, in layer order.
    pub fn world_matrices(&self) -> Result<Vec<Mat4>, SceneError> {
        self.validate()?;
        let index_of: HashMap<&str, usize> =
            self.layers.iter().enumerate().map(|(i, layer)| (layer.id.as_str(), i)).collect();
        let parents: Vec<Option<usize>> = self
            .layers
            .iter()
            .map(|layer| layer.parent_id.as_deref().map(|id| index_of[id]))
            .collect();

        #[derive(Clone, Copy, PartialEq)]
        enum State {
            Untouched,
            Open,
            Done,
        }
        let mut state = vec![State::Untouched; self.layers.len()];
        let mut world = vec![Mat4::IDENTITY; self.layers.len()];
        let mut chain = Vec::new();
        for start in 0..self.layers.len() {
            // Walk up to the first ancestor that is already solved, then solve
            // back down. No recursion, so a deep chain cannot overflow the stack.
            let mut at = start;
            while state[at] == State::Untouched {
                state[at] = State::Open;
                chain.push(at);
                match parents[at] {
                    Some(parent) if state[parent] == State::Open => {
                        return Err(SceneError::ParentCycle { layer: self.layers[parent].id.clone() });
                    }
                    Some(parent) => at = parent,
                    None => break,
                }
            }
            while let Some(index) = chain.pop() {
                let above = parents[index].map_or(Mat4::IDENTITY, |parent| world[parent]);
                let layer = &self.layers[index];
                let carried = layer.carry.map_or(Mat4::IDENTITY, |m| Mat4::from_cols_array(&m));
                world[index] = above * carried * local_matrix(layer);
                state[index] = State::Done;
            }
        }
        Ok(world)
    }

    /// The view to draw through, given [`CompScene::world_matrices`].
    pub fn camera(&self, worlds: &[Mat4]) -> Result<ResolvedCamera, SceneError> {
        let aspect = self.width as f64 / self.height as f64;
        if let Some(view) = &self.view {
            let world = Mat4::from_cols_array(&view.world);
            if !world.is_finite() || world.determinant().abs() < 1e-12 {
                return Err(SceneError::BadView("the view matrix cannot be inverted"));
            }
            let world = without_scale(world);
            let projection = match view.projection {
                ViewProjection::Perspective { horizontal_fov_degrees, near, far } => {
                    if !(horizontal_fov_degrees > 0.0 && horizontal_fov_degrees < 180.0) {
                        return Err(SceneError::BadView("field of view must be between 0 and 180 degrees"));
                    }
                    check_planes(near, far).map_err(SceneError::BadView)?;
                    perspective(horizontal_fov_degrees.to_radians(), aspect, near, far)
                }
                ViewProjection::Orthographic { width, near, far } => {
                    if !(width > 0.0 && width.is_finite()) {
                        return Err(SceneError::BadView("view width must be positive"));
                    }
                    if !(far > near && near.is_finite() && far.is_finite()) {
                        return Err(SceneError::BadView("far plane must be beyond the near plane"));
                    }
                    orthographic_view(width, width / aspect, near, far)
                }
            };
            return Ok(ResolvedCamera { world, view: view_from_world(world), projection, layer: None, is_default: false });
        }

        let chosen = match &self.active_camera {
            Some(id) => Some(
                self.layers
                    .iter()
                    .position(|layer| &layer.id == id && matches!(layer.content, Content::Camera(_)))
                    .ok_or_else(|| SceneError::UnknownCamera(id.clone()))?,
            ),
            None => self
                .layers
                .iter()
                .rposition(|layer| layer.visible && matches!(layer.content, Content::Camera(_))),
        };
        let Some(index) = chosen else {
            let fov = horizontal_fov(
                tb_geom::camera::DEFAULT_FOCAL_LENGTH_MM,
                tb_geom::camera::DEFAULT_FILM_WIDTH_MM,
            );
            let (near, far) = default_clip_planes(self.width as f64, fov);
            let world = default_camera_world(self.width as f64, self.height as f64, fov);
            return Ok(ResolvedCamera {
                world,
                view: view_from_world(world),
                projection: perspective(fov, aspect, near, far),
                layer: None,
                is_default: true,
            });
        };

        let layer = &self.layers[index];
        let Content::Camera(camera) = &layer.content else { unreachable!("chosen above") };
        let bad = |reason| SceneError::BadCamera { layer: layer.id.clone(), reason };
        if !(camera.focal_length_mm > 0.0 && camera.focal_length_mm.is_finite()) {
            return Err(bad("focal length must be positive"));
        }
        if !(camera.film_width_mm > 0.0 && camera.film_width_mm.is_finite()) {
            return Err(bad("film width must be positive"));
        }
        let fov = horizontal_fov(camera.focal_length_mm, camera.film_width_mm);
        let (default_near, default_far) = default_clip_planes(self.width as f64, fov);
        let near = camera.near.unwrap_or(default_near);
        let far = camera.far.unwrap_or(default_far);
        check_planes(near, far).map_err(bad)?;
        if worlds[index].determinant().abs() < 1e-12 {
            return Err(bad("a parent scales the camera to nothing"));
        }
        let world = without_scale(worlds[index]);
        Ok(ResolvedCamera {
            world,
            view: view_from_world(world),
            projection: perspective(fov, aspect, near, far),
            layer: Some(index),
            is_default: false,
        })
    }
}

fn check_planes(near: f64, far: f64) -> Result<(), &'static str> {
    if !(near > 0.0 && near.is_finite()) {
        return Err("near plane must be in front of the camera");
    }
    if !(far > near && far.is_finite()) {
        return Err("far plane must be beyond the near plane");
    }
    Ok(())
}

fn layer_is_finite(layer: &LayerNode) -> bool {
    if !layer.transform.is_finite() || !layer.opacity.is_finite() {
        return false;
    }
    if layer.carry.is_some_and(|matrix| matrix.iter().any(|v| !v.is_finite())) {
        return false;
    }
    match &layer.content {
        Content::Card(card) => card.rect.iter().chain(&card.uv).all(|v| v.is_finite()),
        Content::Camera(camera) => camera.point_of_interest.iter().all(|v| v.is_finite()),
        _ => true,
    }
}

/// A layer's matrix to its parent's space.
fn local_matrix(layer: &LayerNode) -> Mat4 {
    let transform = layer.transform.to_geom();
    match &layer.content {
        Content::Camera(camera) => camera_local_matrix(camera, &transform),
        _ => transform.local_matrix(),
    }
}

/// Cameras have no anchor and no scale. A two-node camera is first aimed at
/// its point of interest and then turned by its orientation and rotation.
fn camera_local_matrix(camera: &CameraNode, transform: &tb_geom::Transform3D) -> Mat4 {
    let own_turn = transform.rotation_matrix();
    match camera.mode {
        CameraMode::OneNode => Mat4::from_translation(transform.position) * own_turn,
        CameraMode::TwoNode => {
            look_at_world(transform.position, Vec3::from_array(camera.point_of_interest)) * own_turn
        }
    }
}

/// The same position and facing with unit-length axes, so that a scaled
/// parent moves a camera without zooming the picture.
fn without_scale(world: Mat4) -> Mat4 {
    let (_, rotation, translation) = world.to_scale_rotation_translation();
    Mat4::from_rotation_translation(rotation.normalize(), translation)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir::*;
    use tb_geom::camera::{project_to_pixels, zoom_distance};
    use tb_geom::rotation::quat_from_euler_deg;
    use tb_geom::Transform3D;

    fn card(id: &str) -> LayerNode {
        LayerNode {
            id: id.into(),
            parent_id: None,
            is_3d: false,
            visible: true,
            opacity: 1.0,
            blend: BlendMode::Normal,
            transform: TransformNode::default(),
            carry: None,
            content: Content::Card(CardNode { texture: id.into(), rect: [0.0, 0.0, 100.0, 50.0], uv: [0.0, 0.0, 1.0, 1.0] }),
        }
    }

    fn with(mut layer: LayerNode, change: impl FnOnce(&mut LayerNode)) -> LayerNode {
        change(&mut layer);
        layer
    }

    fn scene(layers: Vec<LayerNode>) -> CompScene {
        CompScene { layers, ..CompScene::new(1920, 1080) }
    }

    fn moved(x: f64, y: f64, z: f64) -> TransformNode {
        TransformNode { position: [x, y, z], ..Default::default() }
    }

    #[test]
    fn a_minimal_scene_from_python_fills_in_defaults() {
        let text = r#"{
            "ir_version": 1, "width": 1280, "height": 720,
            "layers": [
                {"id": "v1", "content": {"kind": "card", "texture": "v1@0", "rect": [0, 0, 1280, 720]}},
                {"id": "ctl", "content": {"kind": "null"}},
                {"id": "cam", "content": {"kind": "camera"}},
                {"id": "adj", "content": {"kind": "adjustment"}}
            ]
        }"#;
        let scene = CompScene::from_json(text).expect("valid");
        let v1 = &scene.layers[0];
        assert!(v1.visible && !v1.is_3d && v1.opacity == 1.0 && v1.blend == BlendMode::Normal);
        assert_eq!(v1.transform, TransformNode::default());
        let Content::Card(card) = &v1.content else { panic!() };
        assert_eq!(card.uv, [0.0, 0.0, 1.0, 1.0]);
        assert_eq!(scene.layers[1].content, Content::Null);
        assert_eq!(scene.layers[2].content, Content::Camera(CameraNode::default()));
        assert_eq!(scene.background, [0.0; 4]);
        assert_eq!(scene.color, ColorPipeline::Srgb8);
    }

    #[test]
    fn a_scene_survives_a_round_trip_through_json() {
        let mut s = scene(vec![
            with(card("a"), |l| {
                l.is_3d = true;
                l.blend = BlendMode::SoftLight;
                l.opacity = 0.4;
                l.transform = TransformNode::from_geom(&Transform3D {
                    anchor: Vec3::new(1.0, 2.0, 3.0),
                    position: Vec3::new(4.0, 5.0, 6.0),
                    scale: Vec3::new(0.5, 2.0, 1.0),
                    orientation: quat_from_euler_deg(Vec3::new(10.0, 20.0, 30.0)),
                    rotation_deg: Vec3::new(0.0, 720.0, -45.0),
                });
            }),
            with(card("cam"), |l| {
                l.parent_id = Some("a".into());
                l.content = Content::Camera(CameraNode {
                    mode: CameraMode::TwoNode,
                    point_of_interest: [960.0, 540.0, 0.0],
                    focal_length_mm: 35.0,
                    near: Some(5.0),
                    dof_enabled: true,
                    focus_distance: 1200.0,
                    ..Default::default()
                });
            }),
        ]);
        s.depth_occlusion = Some(DepthOcclusionPass { enabled: true, depth_texture: Some("depth".into()), ..Default::default() });
        s.camera_track = Some(CameraTrackSolve {
            frames: vec![TrackedCameraFrame {
                time_seconds: 0.5,
                world: Mat4::IDENTITY.to_cols_array(),
                focal_length_mm: 28.0,
                distortion: [0.1, 0.0, 0.0, 0.0, 0.0],
            }],
            points: vec![[1.0, 2.0, 3.0]],
        });
        let back = CompScene::from_json(&s.to_json()).expect("valid");
        assert_eq!(back, s);
    }

    #[test]
    fn blend_modes_use_the_names_the_project_stores() {
        let names: Vec<String> =
            BlendMode::ALL.iter().map(|mode| serde_json::to_string(mode).unwrap()).collect();
        assert_eq!(
            names,
            [
                "\"normal\"", "\"darken\"", "\"multiply\"", "\"colorBurn\"", "\"linearBurn\"", "\"darkerColor\"",
                "\"lighten\"", "\"screen\"", "\"colorDodge\"", "\"addition\"", "\"lighterColor\"", "\"overlay\"",
                "\"softLight\"", "\"hardLight\"", "\"vividLight\"", "\"linearLight\"", "\"pinLight\"", "\"hardMix\"",
                "\"difference\"", "\"exclusion\"", "\"subtract\"", "\"divide\"", "\"hue\"", "\"saturation\"",
                "\"color\"", "\"luminosity\"",
            ]
        );
        for mode in BlendMode::ALL {
            assert_eq!(serde_json::to_string(&mode).unwrap(), format!("\"{}\"", mode.name()));
        }
        assert!(serde_json::from_str::<BlendMode>("\"notAMode\"").is_err());
    }

    #[test]
    fn scenes_this_engine_cannot_read_are_refused_with_the_reason() {
        let newer = r#"{"ir_version": 2, "width": 10, "height": 10, "something_new": {"x": 1}}"#;
        assert_eq!(CompScene::from_json(newer), Err(SceneError::UnsupportedVersion { found: 2, supported: 1 }));
        assert!(matches!(CompScene::from_json("{"), Err(SceneError::Json(_))));
        assert!(matches!(CompScene::from_json(r#"{"width": 10, "height": 10}"#), Err(SceneError::Json(_))));
        assert_eq!(
            CompScene::from_json(r#"{"ir_version": 1, "width": 0, "height": 10}"#),
            Err(SceneError::BadSize { width: 0, height: 10 })
        );
        assert_eq!(
            CompScene::from_json(r#"{"ir_version": 1, "width": 20000, "height": 10}"#),
            Err(SceneError::BadSize { width: 20000, height: 10 })
        );
    }

    #[test]
    fn bad_layers_are_named() {
        assert_eq!(scene(vec![card("a"), card("a")]).validate(), Err(SceneError::DuplicateId("a".into())));
        assert_eq!(scene(vec![card("")]).validate(), Err(SceneError::EmptyId));
        let orphan = with(card("a"), |l| l.parent_id = Some("gone".into()));
        assert_eq!(
            scene(vec![orphan]).validate(),
            Err(SceneError::UnknownParent { layer: "a".into(), parent: "gone".into() })
        );
        let broken = with(card("a"), |l| l.transform.position[2] = f64::NAN);
        assert_eq!(scene(vec![broken]).validate(), Err(SceneError::NotFinite { layer: "a".into() }));
        let broken = with(card("a"), |l| l.opacity = f64::INFINITY);
        assert_eq!(scene(vec![broken]).validate(), Err(SceneError::NotFinite { layer: "a".into() }));
    }

    #[test]
    fn parent_matrices_cascade_whatever_the_layer_order() {
        let grandparent = Transform3D {
            position: Vec3::new(100.0, 0.0, 50.0),
            rotation_deg: Vec3::new(0.0, 30.0, 0.0),
            ..Default::default()
        };
        let parent = Transform3D {
            position: Vec3::new(0.0, 200.0, 0.0),
            scale: Vec3::splat(2.0),
            orientation: quat_from_euler_deg(Vec3::new(45.0, 0.0, 0.0)),
            ..Default::default()
        };
        let child = Transform3D {
            anchor: Vec3::new(50.0, 25.0, 0.0),
            position: Vec3::new(10.0, 20.0, 30.0),
            rotation_deg: Vec3::new(0.0, 0.0, 90.0),
            ..Default::default()
        };
        // The child comes first and the grandparent last: order must not matter.
        let s = scene(vec![
            with(card("child"), |l| {
                l.parent_id = Some("parent".into());
                l.transform = TransformNode::from_geom(&child);
            }),
            with(card("parent"), |l| {
                l.parent_id = Some("grand".into());
                l.transform = TransformNode::from_geom(&parent);
                l.content = Content::Null;
            }),
            with(card("grand"), |l| l.transform = TransformNode::from_geom(&grandparent)),
        ]);
        let worlds = s.world_matrices().expect("solvable");
        let expected = grandparent.local_matrix() * parent.local_matrix() * child.local_matrix();
        assert!(worlds[0].abs_diff_eq(expected, 1e-9));
        assert!(worlds[1].abs_diff_eq(grandparent.local_matrix() * parent.local_matrix(), 1e-9));
        assert!(worlds[2].abs_diff_eq(grandparent.local_matrix(), 1e-9));
    }

    #[test]
    fn a_carry_moves_a_layer_after_its_own_transform_and_before_its_parent() {
        let quarter_turn = Mat4::from_rotation_z(std::f64::consts::FRAC_PI_2);
        let s = scene(vec![
            with(card("parent"), |l| l.transform.position = [1000.0, 0.0, 0.0]),
            with(card("child"), |l| {
                l.parent_id = Some("parent".into());
                l.transform.position = [10.0, 0.0, 0.0];
                l.carry = Some(quarter_turn.to_cols_array());
            }),
        ]);
        let worlds = s.world_matrices().unwrap();
        // Own transform puts the origin at (10, 0); the carry turns that to (0, 10); the parent adds 1000.
        let origin = worlds[1].transform_point3(Vec3::ZERO);
        assert!((origin - Vec3::new(1000.0, 10.0, 0.0)).length() < 1e-9, "{origin:?}");

        let json = s.to_json();
        assert_eq!(CompScene::from_json(&json).unwrap(), s);
        assert!(!scene(vec![card("plain")]).to_json().contains("carry"), "absent carries are not written");

        let mut broken = s.clone();
        broken.layers[1].carry = Some([f64::NAN; 16]);
        assert!(matches!(broken.world_matrices(), Err(SceneError::NotFinite { .. })));
    }

    #[test]
    fn parent_cycles_are_refused() {
        let own = with(card("a"), |l| l.parent_id = Some("a".into()));
        assert_eq!(scene(vec![own]).world_matrices(), Err(SceneError::ParentCycle { layer: "a".into() }));

        let s = scene(vec![
            with(card("a"), |l| l.parent_id = Some("b".into())),
            with(card("b"), |l| l.parent_id = Some("c".into())),
            with(card("c"), |l| l.parent_id = Some("a".into())),
            with(card("d"), |l| l.parent_id = Some("a".into())),
        ]);
        assert!(matches!(s.world_matrices(), Err(SceneError::ParentCycle { .. })));
    }

    #[test]
    fn a_very_long_parent_chain_is_solved_without_recursion() {
        let count = 20_000;
        let layers: Vec<LayerNode> = (0..count)
            .map(|i| {
                with(card(&format!("l{i}")), |l| {
                    l.parent_id = (i + 1 < count).then(|| format!("l{}", i + 1));
                    l.transform = moved(1.0, 0.0, 0.0);
                    l.content = Content::Null;
                })
            })
            .collect();
        let worlds = scene(layers).world_matrices().expect("solvable");
        assert!((worlds[0].w_axis.x - count as f64).abs() < 1e-6);
    }

    #[test]
    fn without_a_camera_the_standard_one_draws_z0_at_its_own_size() {
        let s = scene(vec![card("a")]);
        let camera = s.camera(&s.world_matrices().unwrap()).unwrap();
        assert!(camera.is_default && camera.layer.is_none());
        let p = project_to_pixels(camera.view_projection(), Vec3::new(1920.0, 1080.0, 0.0), 1920.0, 1080.0).unwrap();
        assert!((p.x - 1920.0).abs() < 1e-6 && (p.y - 1080.0).abs() < 1e-6);
    }

    fn camera_layer(id: &str, node: CameraNode, transform: TransformNode) -> LayerNode {
        with(card(id), |l| {
            l.content = Content::Camera(node);
            l.transform = transform;
        })
    }

    #[test]
    fn the_topmost_visible_camera_is_used_unless_one_is_named() {
        let s = scene(vec![
            camera_layer("low", CameraNode::default(), moved(0.0, 0.0, -100.0)),
            camera_layer("high", CameraNode::default(), moved(0.0, 0.0, -200.0)),
            with(camera_layer("hidden", CameraNode::default(), moved(0.0, 0.0, -300.0)), |l| l.visible = false),
        ]);
        let worlds = s.world_matrices().unwrap();
        assert_eq!(s.camera(&worlds).unwrap().layer, Some(1));

        let named = CompScene { active_camera: Some("low".into()), ..s.clone() };
        assert_eq!(named.camera(&worlds).unwrap().layer, Some(0));
        // Naming a hidden camera still works: the name is an explicit choice.
        let named = CompScene { active_camera: Some("hidden".into()), ..s.clone() };
        assert_eq!(named.camera(&worlds).unwrap().layer, Some(2));

        let missing = CompScene { active_camera: Some("nope".into()), ..s };
        assert_eq!(missing.camera(&worlds), Err(SceneError::UnknownCamera("nope".into())));
    }

    #[test]
    fn a_one_node_camera_at_the_standard_spot_matches_the_default_camera() {
        let plain = scene(vec![card("a")]);
        let default = plain.camera(&plain.world_matrices().unwrap()).unwrap();
        let distance = zoom_distance(1920.0, horizontal_fov(50.0, 36.0));
        let s = scene(vec![card("a"), camera_layer("cam", CameraNode::default(), moved(960.0, 540.0, -distance))]);
        let camera = s.camera(&s.world_matrices().unwrap()).unwrap();
        assert!(!camera.is_default);
        assert!(camera.view_projection().abs_diff_eq(default.view_projection(), 1e-9));
    }

    #[test]
    fn a_two_node_camera_keeps_its_point_of_interest_in_the_centre() {
        let poi = [1400.0, 300.0, 250.0];
        let node = CameraNode { mode: CameraMode::TwoNode, point_of_interest: poi, focal_length_mm: 35.0, ..Default::default() };
        let s = scene(vec![camera_layer("cam", node, moved(200.0, 900.0, -1800.0))]);
        let camera = s.camera(&s.world_matrices().unwrap()).unwrap();
        let p = project_to_pixels(camera.view_projection(), Vec3::from_array(poi), 1920.0, 1080.0).unwrap();
        assert!((p.x - 960.0).abs() < 1e-6 && (p.y - 540.0).abs() < 1e-6, "{p:?}");
    }

    #[test]
    fn a_camera_follows_the_null_it_is_parented_to() {
        let node = CameraNode { mode: CameraMode::TwoNode, point_of_interest: [0.0, 0.0, 0.0], ..Default::default() };
        let rig = |turn: f64| {
            scene(vec![
                with(card("rig"), |l| {
                    l.content = Content::Null;
                    l.transform = TransformNode { position: [960.0, 540.0, 0.0], rotation: [0.0, turn, 0.0], ..Default::default() };
                }),
                with(camera_layer("cam", node.clone(), moved(0.0, 0.0, -2000.0)), |l| l.parent_id = Some("rig".into())),
            ])
        };
        let still = rig(0.0);
        let still_camera = still.camera(&still.world_matrices().unwrap()).unwrap();
        assert!(still_camera.world.transform_point3(Vec3::ZERO).abs_diff_eq(Vec3::new(960.0, 540.0, -2000.0), 1e-9));

        // Turning the null a quarter turn swings the camera round to the side,
        // still 2000 px from the null and still looking at it.
        let turned = rig(90.0);
        let camera = turned.camera(&turned.world_matrices().unwrap()).unwrap();
        let eye = camera.world.transform_point3(Vec3::ZERO);
        assert!(eye.abs_diff_eq(Vec3::new(960.0 - 2000.0, 540.0, 0.0), 1e-6), "{eye:?}");
        let centre = project_to_pixels(camera.view_projection(), Vec3::new(960.0, 540.0, 0.0), 1920.0, 1080.0).unwrap();
        assert!((centre.x - 960.0).abs() < 1e-6 && (centre.y - 540.0).abs() < 1e-6, "{centre:?}");
    }

    #[test]
    fn a_scaled_parent_moves_the_camera_but_does_not_zoom_it() {
        let s = scene(vec![
            with(card("rig"), |l| {
                l.content = Content::Null;
                l.transform = TransformNode { scale: [3.0, 3.0, 3.0], ..Default::default() };
            }),
            with(camera_layer("cam", CameraNode::default(), moved(10.0, 0.0, -100.0)), |l| l.parent_id = Some("rig".into())),
        ]);
        let camera = s.camera(&s.world_matrices().unwrap()).unwrap();
        assert!(camera.world.transform_point3(Vec3::ZERO).abs_diff_eq(Vec3::new(30.0, 0.0, -300.0), 1e-9));
        assert!((camera.world.determinant() - 1.0).abs() < 1e-9);
    }

    #[test]
    fn broken_cameras_are_refused_with_the_reason() {
        let check = |node: CameraNode, transform: TransformNode| {
            let s = scene(vec![camera_layer("cam", node, transform)]);
            s.camera(&s.world_matrices().unwrap())
        };
        assert!(matches!(
            check(CameraNode { focal_length_mm: 0.0, ..Default::default() }, TransformNode::default()),
            Err(SceneError::BadCamera { reason: "focal length must be positive", .. })
        ));
        assert!(matches!(
            check(CameraNode { near: Some(50.0), far: Some(10.0), ..Default::default() }, TransformNode::default()),
            Err(SceneError::BadCamera { reason: "far plane must be beyond the near plane", .. })
        ));
        assert!(matches!(
            check(CameraNode { near: Some(-1.0), ..Default::default() }, TransformNode::default()),
            Err(SceneError::BadCamera { .. })
        ));
        let flattened = scene(vec![
            with(card("rig"), |l| {
                l.content = Content::Null;
                l.transform = TransformNode { scale: [1.0, 0.0, 1.0], ..Default::default() };
            }),
            with(camera_layer("cam", CameraNode::default(), TransformNode::default()), |l| l.parent_id = Some("rig".into())),
        ]);
        assert!(matches!(
            flattened.camera(&flattened.world_matrices().unwrap()),
            Err(SceneError::BadCamera { reason: "a parent scales the camera to nothing", .. })
        ));
    }

    #[test]
    fn a_view_override_replaces_the_camera() {
        // Top view: above the composition, looking down (+Y), 4000 px across.
        let world = look_at_world(Vec3::new(960.0, -5000.0, 0.0), Vec3::new(960.0, 0.0, 0.0));
        let mut s = scene(vec![camera_layer("cam", CameraNode::default(), TransformNode::default())]);
        s.view = Some(ViewOverride {
            world: world.to_cols_array(),
            projection: ViewProjection::Orthographic { width: 4000.0, near: 1.0, far: 20_000.0 },
        });
        let camera = s.camera(&s.world_matrices().unwrap()).unwrap();
        assert!(camera.layer.is_none() && !camera.is_default);
        // Depth (Z) runs up the picture and X runs across it; height (Y) does not move a point.
        let a = project_to_pixels(camera.view_projection(), Vec3::new(960.0, 0.0, 0.0), 1920.0, 1080.0).unwrap();
        let deeper = project_to_pixels(camera.view_projection(), Vec3::new(960.0, 0.0, 1000.0), 1920.0, 1080.0).unwrap();
        let lower = project_to_pixels(camera.view_projection(), Vec3::new(960.0, 700.0, 0.0), 1920.0, 1080.0).unwrap();
        assert!((a.x - 960.0).abs() < 1e-6 && (a.y - 540.0).abs() < 1e-6);
        assert!((deeper.x - a.x).abs() < 1e-6 && (deeper.y - a.y).abs() > 100.0);
        assert!((lower.x - a.x).abs() < 1e-6 && (lower.y - a.y).abs() < 1e-6);

        s.view = Some(ViewOverride {
            world: Mat4::ZERO.to_cols_array(),
            projection: ViewProjection::Perspective { horizontal_fov_degrees: 40.0, near: 1.0, far: 10.0 },
        });
        assert!(matches!(s.camera(&s.world_matrices().unwrap()), Err(SceneError::BadView(_))));
    }
}
