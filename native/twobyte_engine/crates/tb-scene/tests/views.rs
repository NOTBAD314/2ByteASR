//! Scenes and views that cannot be drawn are refused; the largest and widest ones that can be are not.

use tb_geom::camera::{look_at_world, project_to_pixels};
use tb_geom::{Mat4, Vec3};
use tb_scene::{
    CameraNode, CardNode, CompScene, Content, LayerNode, MAX_SIDE, SceneError, TransformNode, ViewOverride, ViewProjection,
};

fn layer(id: &str, content: Content) -> LayerNode {
    LayerNode {
        id: id.into(),
        parent_id: None,
        is_3d: true,
        visible: true,
        opacity: 1.0,
        blend: Default::default(),
        transform: TransformNode::default(),
        carry: None,
        content,
    }
}

fn card(rect: [f64; 4], uv: [f64; 4]) -> CompScene {
    let mut scene = CompScene::new(1920, 1080);
    scene.layers = vec![layer("card", Content::Card(CardNode { texture: "t".into(), rect, uv }))];
    scene
}

fn view(projection: ViewProjection) -> Result<Mat4, SceneError> {
    let mut scene = CompScene::new(1920, 1080);
    let world = look_at_world(Vec3::new(960.0, 540.0, -1000.0), Vec3::new(960.0, 540.0, 0.0));
    scene.view = Some(ViewOverride { world: world.to_cols_array(), projection });
    scene.camera(&[]).map(|camera| camera.view_projection())
}

fn lens(camera: CameraNode) -> Result<(), SceneError> {
    let mut scene = CompScene::new(1920, 1080);
    scene.layers = vec![layer("cam", Content::Camera(camera))];
    let worlds = scene.world_matrices()?;
    scene.camera(&worlds).map(|_| ())
}

#[test]
fn the_working_view_keeps_the_picture_in_proportion() {
    // 3840 units across a 1920 x 1080 picture: half size both ways, so circles stay round.
    let seen = view(ViewProjection::Orthographic { width: 3840.0, near: 1.0, far: 5000.0 }).unwrap();
    let centre = project_to_pixels(seen, Vec3::new(960.0, 540.0, 0.0), 1920.0, 1080.0).unwrap();
    let moved = project_to_pixels(seen, Vec3::new(1160.0, 740.0, 0.0), 1920.0, 1080.0).unwrap();
    assert!((moved.x - centre.x - 100.0).abs() < 1e-6, "{moved:?}");
    assert!((moved.y - centre.y - 100.0).abs() < 1e-6, "{moved:?}");
}

#[test]
fn impossible_working_views_are_refused() {
    let flat = |width, near, far| view(ViewProjection::Orthographic { width, near, far });
    assert!(flat(4000.0, 1.0, 2.0).is_ok());
    assert!(flat(4000.0, -50.0, 50.0).is_ok(), "a flat view may start behind the eye");
    for (width, near, far) in [
        (0.0, 1.0, 2.0),
        (-5.0, 1.0, 2.0),
        (f64::INFINITY, 1.0, 2.0),
        (f64::NAN, 1.0, 2.0),
        (4000.0, 2.0, 2.0),
        (4000.0, 3.0, 2.0),
        (4000.0, 1.0, f64::INFINITY),
        (4000.0, f64::NEG_INFINITY, 2.0),
        (4000.0, f64::NAN, 2.0),
    ] {
        assert!(matches!(flat(width, near, far), Err(SceneError::BadView(_))), "{width} {near} {far}");
    }
}

#[test]
fn impossible_fields_of_view_are_refused() {
    let deep = |degrees| view(ViewProjection::Perspective { horizontal_fov_degrees: degrees, near: 1.0, far: 9000.0 });
    for degrees in [0.5, 40.0, 179.0] {
        assert!(deep(degrees).is_ok(), "{degrees}");
    }
    for degrees in [0.0, -40.0, 180.0, 270.0, f64::NAN] {
        assert!(matches!(deep(degrees), Err(SceneError::BadView(_))), "{degrees}");
    }
}

#[test]
fn impossible_lenses_are_refused() {
    assert!(lens(CameraNode::default()).is_ok());
    let endless = |change: fn(&mut CameraNode)| {
        let mut camera = CameraNode::default();
        change(&mut camera);
        lens(camera)
    };
    for broken in [
        endless(|c| c.focal_length_mm = f64::INFINITY),
        endless(|c| c.film_width_mm = 0.0),
        endless(|c| c.film_width_mm = f64::INFINITY),
        endless(|c| c.near = Some(0.0)),
        endless(|c| (c.near, c.far) = (Some(10.0), Some(10.0))),
        endless(|c| c.far = Some(f64::INFINITY)),
    ] {
        assert!(matches!(broken, Err(SceneError::BadCamera { .. })), "{broken:?}");
    }
}

#[test]
fn the_largest_composition_is_accepted_and_one_pixel_more_is_not() {
    assert_eq!(CompScene::new(MAX_SIDE, MAX_SIDE).validate(), Ok(()));
    for (width, height) in [(MAX_SIDE + 1, 1080), (1920, MAX_SIDE + 1), (0, 1080), (1920, 0)] {
        assert_eq!(CompScene::new(width, height).validate(), Err(SceneError::BadSize { width, height }));
    }
}

#[test]
fn a_layer_with_a_missing_number_is_named_instead_of_drawn() {
    let whole = [0.0, 0.0, 1.0, 1.0];
    assert_eq!(card([0.0, 0.0, 10.0, 10.0], whole).validate(), Ok(()));
    let refused = Err(SceneError::NotFinite { layer: "card".into() });
    assert_eq!(card([0.0, f64::NAN, 10.0, 10.0], whole).validate(), refused);
    assert_eq!(card([0.0, 0.0, 10.0, 10.0], [0.0, 0.0, f64::INFINITY, 1.0]).validate(), refused);
    let mut scene = CompScene::new(1920, 1080);
    scene.layers =
        vec![layer("cam", Content::Camera(CameraNode { point_of_interest: [0.0, f64::NAN, 0.0], ..Default::default() }))];
    assert_eq!(scene.validate(), Err(SceneError::NotFinite { layer: "cam".into() }));
}

#[test]
fn a_camera_that_turns_in_place_looks_where_it_is_turned() {
    // Standing left of the composition and turned a quarter to the right, it faces along +X.
    let mut scene = CompScene::new(1920, 1080);
    let mut camera = layer("cam", Content::Camera(CameraNode { mode: tb_scene::CameraMode::OneNode, ..Default::default() }));
    camera.transform = TransformNode { position: [-500.0, 540.0, 300.0], rotation: [0.0, 90.0, 0.0], ..Default::default() };
    scene.layers = vec![camera];
    let seen = scene.camera(&scene.world_matrices().unwrap()).unwrap().view_projection();
    let ahead = project_to_pixels(seen, Vec3::new(700.0, 540.0, 300.0), 1920.0, 1080.0).expect("in front of the camera");
    assert!((ahead.x - 960.0).abs() < 1e-6 && (ahead.y - 540.0).abs() < 1e-6, "{ahead:?}");
    assert!(project_to_pixels(seen, Vec3::new(-1700.0, 540.0, 300.0), 1920.0, 1080.0).is_none(), "that is behind it");
}

#[test]
fn the_standard_camera_does_not_cut_off_layers_in_front_of_or_behind_the_picture() {
    let scene = CompScene::new(1920, 1080);
    let seen = scene.camera(&[]).unwrap().view_projection();
    // Its eye stands about 2667 px in front of the picture.
    for z in [-2500.0, -900.0, 0.0, 5000.0, 100_000.0] {
        let point = project_to_pixels(seen, Vec3::new(960.0, 540.0, z), 1920.0, 1080.0).unwrap();
        assert!(point.z > 0.0 && point.z < 1.0, "z {z} is outside the clip planes: {}", point.z);
    }
}
