//! Working views (top, front) and picking. Each test names a mistake the unit tests did not notice.

use tb_geom::camera::{look_at_world, orthographic_view, project_to_pixels};
use tb_geom::ray::{Ray, intersect_card};
use tb_geom::rotation::{angle_between, quat_from_euler_deg, slerp};
use tb_geom::transform::Transform3D;
use tb_geom::{Mat4, Vec3};

const PICTURE: (f64, f64) = (800.0, 400.0);

fn seen(view_width: f64, point: Vec3) -> Vec3 {
    let view = look_at_world(Vec3::new(0.0, 0.0, -100.0), Vec3::ZERO).inverse();
    let projection = orthographic_view(view_width, view_width / 2.0, 20.0, 220.0);
    project_to_pixels(projection * view, point, PICTURE.0, PICTURE.1).unwrap()
}

#[test]
fn a_working_view_shows_exactly_the_width_it_was_given() {
    // 1600 units across an 800 px picture: two units per pixel, both ways.
    for (point, x, y) in [
        (Vec3::ZERO, 400.0, 200.0),
        (Vec3::new(800.0, 0.0, 0.0), 800.0, 200.0),
        (Vec3::new(-800.0, -400.0, 0.0), 0.0, 0.0),
        (Vec3::new(100.0, 60.0, 0.0), 450.0, 230.0),
    ] {
        let pixel = seen(1600.0, point);
        assert!((pixel.x - x).abs() < 1e-9 && (pixel.y - y).abs() < 1e-9, "{point:?} -> {pixel:?}");
    }
    // Zooming in to half the width doubles the size of everything.
    let closer = seen(800.0, Vec3::new(100.0, 60.0, 0.0));
    assert!((closer.x - 500.0).abs() < 1e-9 && (closer.y - 260.0).abs() < 1e-9);
}

#[test]
fn a_working_view_orders_layers_by_depth_and_ignores_perspective() {
    // The eye stands at z = -100 and sees from 20 to 220 units ahead of it.
    for (z, depth) in [(-80.0, 0.0), (20.0, 0.5), (120.0, 1.0)] {
        let pixel = seen(1600.0, Vec3::new(100.0, 60.0, z));
        assert!((pixel.z - depth).abs() < 1e-12, "z {z} -> {}", pixel.z);
        assert!((pixel.x - 450.0).abs() < 1e-9, "distance must not change the size");
    }
}

#[test]
fn only_the_picture_of_a_layer_can_be_clicked() {
    // A picture that does not start at the layer's own origin, such as a cropped or shifted one.
    let rect = [100.0, 50.0, 200.0, 80.0];
    let click = |x: f64, y: f64| {
        let ray = Ray::new(Vec3::new(x, y, -10.0), Vec3::Z).unwrap();
        intersect_card(&ray, Mat4::IDENTITY, rect).is_some()
    };
    for (x, y) in [(101.0, 51.0), (299.0, 129.0), (200.0, 90.0)] {
        assert!(click(x, y), "({x}, {y}) is on the picture");
    }
    for (x, y) in [(99.0, 90.0), (301.0, 90.0), (200.0, 49.0), (200.0, 131.0), (20.0, 10.0)] {
        assert!(!click(x, y), "({x}, {y}) is beside the picture");
    }
}

#[test]
fn a_mirrored_picture_is_clicked_where_it_is_drawn() {
    let click = |x: f64, y: f64| {
        let ray = Ray::new(Vec3::new(x, y, -10.0), Vec3::Z).unwrap();
        intersect_card(&ray, Mat4::IDENTITY, [100.0, 50.0, -60.0, -20.0]).is_some()
    };
    assert!(click(41.0, 31.0) && click(99.0, 49.0));
    assert!(!click(39.0, 40.0) && !click(101.0, 40.0) && !click(70.0, 29.0) && !click(70.0, 51.0));
}

#[test]
fn a_very_small_turn_moves_evenly() {
    // Keyframes a hundredth of a degree apart still move at a constant speed.
    for degrees in [0.01, 0.3, 5.0] {
        let from = quat_from_euler_deg(Vec3::new(20.0, 30.0, 10.0));
        let to = from * quat_from_euler_deg(Vec3::new(0.0, 0.0, degrees));
        for t in [0.25, 0.5, 0.75] {
            let turned = angle_between(from, slerp(from, to, t)).to_degrees();
            assert!((turned - degrees * t).abs() < degrees * 1e-6, "{degrees} at {t}: {turned}");
        }
    }
}

#[test]
fn a_large_layer_survives_a_round_trip_through_its_matrix() {
    // Far from the origin and enlarged: rounding grows with the numbers, and must not make it unusable.
    let layer = Transform3D {
        anchor: Vec3::new(960.0, 540.0, 0.0),
        position: Vec3::new(250_000.0, -180_000.0, 90_000.0),
        scale: Vec3::new(40.0, 25.0, 1.0),
        orientation: quat_from_euler_deg(Vec3::new(12.0, 34.0, 56.0)),
        rotation_deg: Vec3::ZERO,
    };
    let again = Transform3D::from_matrix(layer.local_matrix(), layer.anchor).expect("still a layer transform");
    for corner in [Vec3::ZERO, Vec3::new(1920.0, 1080.0, 0.0)] {
        let (a, b) = (layer.local_matrix().transform_point3(corner), again.local_matrix().transform_point3(corner));
        assert!(a.distance(b) < 1e-3, "{a:?} {b:?}");
    }
}

#[test]
fn a_turn_keeps_its_speed_whichever_way_its_ends_were_written() {
    // q and -q are the same orientation; a file may hold either.
    let from = quat_from_euler_deg(Vec3::new(20.0, 30.0, 10.0));
    let to = from * quat_from_euler_deg(Vec3::new(0.0, 0.0, 80.0));
    for end in [to, -to] {
        for t in [0.1, 0.25, 0.8] {
            let turned = angle_between(from, slerp(from, end, t)).to_degrees();
            assert!((turned - 80.0 * t).abs() < 1e-6, "at {t}: {turned}");
        }
    }
}

#[test]
fn between_two_equal_orientations_nothing_turns() {
    let still = quat_from_euler_deg(Vec3::new(20.0, 30.0, 10.0));
    for end in [still, -still] {
        let turned = angle_between(still, slerp(still, end, 0.5));
        assert!(turned < 1e-9, "{turned}");
    }
}
