//! Lenses, views and projections.
//!
//! A camera looks along its own +Z with +Y down, the same axes as the
//! composition. Clip space is wgpu's: X right, Y up, depth from 0 at the near
//! plane to 1 at the far plane.

use crate::{Mat4, Vec3, Vec4};

/// Width of the film back the focal lengths refer to (35 mm full frame).
pub const DEFAULT_FILM_WIDTH_MM: f64 = 36.0;
/// The lens a composition gets when it has no camera of its own.
pub const DEFAULT_FOCAL_LENGTH_MM: f64 = 50.0;
/// Lens presets offered in the interface.
pub const LENS_PRESETS_MM: [f64; 6] = [15.0, 24.0, 35.0, 50.0, 85.0, 135.0];

/// Horizontal field of view in radians for a focal length and film width.
pub fn horizontal_fov(focal_length_mm: f64, film_width_mm: f64) -> f64 {
    2.0 * (film_width_mm / (2.0 * focal_length_mm)).atan()
}

/// Focal length in millimetres for a horizontal field of view in radians.
pub fn focal_length(horizontal_fov: f64, film_width_mm: f64) -> f64 {
    film_width_mm / (2.0 * (horizontal_fov / 2.0).tan())
}

/// The distance at which a plane `width` pixels wide exactly fills the view.
///
/// A layer at that distance from the camera is drawn at its own size.
pub fn zoom_distance(width: f64, horizontal_fov: f64) -> f64 {
    width / (2.0 * (horizontal_fov / 2.0).tan())
}

/// Perspective projection from camera space to clip space.
///
/// `aspect` is width over height.
pub fn perspective(horizontal_fov: f64, aspect: f64, near: f64, far: f64) -> Mat4 {
    let fx = 1.0 / (horizontal_fov / 2.0).tan();
    let fy = fx * aspect;
    let depth = far / (far - near);
    Mat4::from_cols(
        Vec4::new(fx, 0.0, 0.0, 0.0),
        Vec4::new(0.0, -fy, 0.0, 0.0),
        Vec4::new(0.0, 0.0, depth, 1.0),
        Vec4::new(0.0, 0.0, -near * depth, 0.0),
    )
}

/// Projection for 2D layers: composition pixels straight to clip space.
/// Z is ignored and every point lands on the near plane.
pub fn orthographic_pixels(width: f64, height: f64) -> Mat4 {
    Mat4::from_cols(
        Vec4::new(2.0 / width, 0.0, 0.0, 0.0),
        Vec4::new(0.0, -2.0 / height, 0.0, 0.0),
        Vec4::ZERO,
        Vec4::new(-1.0, 1.0, 0.0, 1.0),
    )
}

/// Orthographic projection for the top and front working views: a box
/// `width` × `height` pixels around the view axis, `near`..`far` deep.
pub fn orthographic_view(width: f64, height: f64, near: f64, far: f64) -> Mat4 {
    Mat4::from_cols(
        Vec4::new(2.0 / width, 0.0, 0.0, 0.0),
        Vec4::new(0.0, -2.0 / height, 0.0, 0.0),
        Vec4::new(0.0, 0.0, 1.0 / (far - near), 0.0),
        Vec4::new(0.0, 0.0, -near / (far - near), 1.0),
    )
}

/// A camera's matrix to the world when it sits at `eye` and looks at `target`
/// with the horizon level. Looking straight up or down keeps the top of the
/// frame toward -Z, as a camera tilted there from the default pose would.
pub fn look_at_world(eye: Vec3, target: Vec3) -> Mat4 {
    let forward = (target - eye).try_normalize().unwrap_or(Vec3::Z);
    let world_down = Vec3::Y;
    let right = world_down
        .cross(forward)
        .try_normalize()
        .unwrap_or_else(|| Vec3::X);
    let down = forward.cross(right);
    Mat4::from_cols(right.extend(0.0), down.extend(0.0), forward.extend(0.0), eye.extend(1.0))
}

/// The view matrix (world to camera) for a camera's world matrix.
pub fn view_from_world(camera_world: Mat4) -> Mat4 {
    camera_world.inverse()
}

/// The world matrix of the camera a composition has before the user adds one:
/// centred, level, and far enough back that layers at z = 0 are drawn 1:1.
pub fn default_camera_world(width: f64, height: f64, horizontal_fov: f64) -> Mat4 {
    Mat4::from_translation(Vec3::new(
        width / 2.0,
        height / 2.0,
        -zoom_distance(width, horizontal_fov),
    ))
}

/// Near and far planes that suit a composition of the given width when the
/// camera does not set its own.
pub fn default_clip_planes(width: f64, horizontal_fov: f64) -> (f64, f64) {
    let distance = zoom_distance(width, horizontal_fov);
    (distance * 0.01, distance * 100.0)
}

/// Where a world point lands on a `width` × `height` picture.
///
/// Returns pixel X and Y and the clip-space depth (0 near, 1 far), or `None`
/// for points at or behind the camera.
pub fn project_to_pixels(view_projection: Mat4, world: Vec3, width: f64, height: f64) -> Option<Vec3> {
    let clip = view_projection * world.extend(1.0);
    if clip.w <= 1e-12 {
        return None;
    }
    let ndc = clip.truncate() / clip.w;
    Some(Vec3::new((ndc.x + 1.0) * 0.5 * width, (1.0 - ndc.y) * 0.5 * height, ndc.z))
}

#[cfg(test)]
mod tests {
    use super::*;

    const W: f64 = 1920.0;
    const H: f64 = 1080.0;

    fn default_view_projection() -> Mat4 {
        let fov = horizontal_fov(DEFAULT_FOCAL_LENGTH_MM, DEFAULT_FILM_WIDTH_MM);
        let (near, far) = default_clip_planes(W, fov);
        perspective(fov, W / H, near, far) * view_from_world(default_camera_world(W, H, fov))
    }

    #[test]
    fn lens_and_field_of_view_convert_both_ways() {
        let fov = horizontal_fov(50.0, 36.0);
        assert!((fov.to_degrees() - 39.5978).abs() < 1e-3, "{}", fov.to_degrees());
        for mm in LENS_PRESETS_MM {
            let back = focal_length(horizontal_fov(mm, DEFAULT_FILM_WIDTH_MM), DEFAULT_FILM_WIDTH_MM);
            assert!((back - mm).abs() < 1e-9);
        }
        // A longer lens sees less.
        assert!(horizontal_fov(135.0, 36.0) < horizontal_fov(15.0, 36.0));
    }

    #[test]
    fn the_default_camera_draws_z0_layers_at_their_own_size() {
        let vp = default_view_projection();
        for (x, y) in [(0.0, 0.0), (W, 0.0), (0.0, H), (W, H), (960.0, 540.0), (123.0, 777.0)] {
            let p = project_to_pixels(vp, Vec3::new(x, y, 0.0), W, H).expect("in front");
            assert!((p.x - x).abs() < 1e-6 && (p.y - y).abs() < 1e-6, "({x}, {y}) → {p:?}");
            assert!(p.z > 0.0 && p.z < 1.0);
        }
    }

    #[test]
    fn farther_layers_look_smaller_and_get_a_larger_depth() {
        let vp = default_view_projection();
        let at = |z: f64| project_to_pixels(vp, Vec3::new(W, H / 2.0, z), W, H).unwrap();
        let (near, zero, far) = (at(-500.0), at(0.0), at(2000.0));
        // The right edge moves toward the centre as the layer recedes.
        assert!(near.x > zero.x && zero.x > far.x);
        assert!(near.z < zero.z && zero.z < far.z);
        // Twice the camera distance: half the size.
        let d = zoom_distance(W, horizontal_fov(50.0, 36.0));
        let half = at(d);
        assert!((half.x - (W / 2.0 + W / 4.0)).abs() < 1e-6, "{half:?}");
    }

    #[test]
    fn points_behind_the_camera_are_not_projected() {
        let vp = default_view_projection();
        assert!(project_to_pixels(vp, Vec3::new(960.0, 540.0, -1.0e6), W, H).is_none());
    }

    #[test]
    fn near_and_far_planes_map_to_depth_zero_and_one() {
        let p = perspective(1.0, 16.0 / 9.0, 10.0, 5000.0);
        let near = p * Vec4::new(0.0, 0.0, 10.0, 1.0);
        let far = p * Vec4::new(0.0, 0.0, 5000.0, 1.0);
        assert!((near.z / near.w).abs() < 1e-12);
        assert!((far.z / far.w - 1.0).abs() < 1e-12);
    }

    #[test]
    fn the_2d_projection_maps_corners_to_clip_corners() {
        let o = orthographic_pixels(W, H);
        let tl = o * Vec4::new(0.0, 0.0, 345.0, 1.0);
        let br = o * Vec4::new(W, H, -9.0, 1.0);
        assert_eq!((tl.x, tl.y, tl.z, tl.w), (-1.0, 1.0, 0.0, 1.0));
        assert_eq!((br.x, br.y, br.z, br.w), (1.0, -1.0, 0.0, 1.0));
    }

    #[test]
    fn look_at_points_the_camera_and_keeps_it_level() {
        let eye = Vec3::new(960.0, 540.0, -2000.0);
        let straight = look_at_world(eye, Vec3::new(960.0, 540.0, 0.0));
        assert!(straight.abs_diff_eq(Mat4::from_translation(eye), 1e-12));

        let target = Vec3::new(1500.0, 300.0, 400.0);
        let world = look_at_world(eye, target);
        let forward = world.transform_vector3(Vec3::Z);
        assert!(forward.abs_diff_eq((target - eye).normalize(), 1e-12));
        // Level horizon: the camera's right axis has no vertical part.
        assert!(world.transform_vector3(Vec3::X).y.abs() < 1e-12);
        // Still a rotation: right-handed and orthonormal.
        assert!((world.determinant() - 1.0).abs() < 1e-9);
        // The target sits on the view axis.
        let in_camera = view_from_world(world).transform_point3(target);
        assert!(in_camera.x.abs() < 1e-9 && in_camera.y.abs() < 1e-9 && in_camera.z > 0.0);
    }

    #[test]
    fn look_at_survives_degenerate_directions() {
        let eye = Vec3::new(0.0, 0.0, 0.0);
        for target in [eye, Vec3::new(0.0, 500.0, 0.0), Vec3::new(0.0, -500.0, 0.0)] {
            let world = look_at_world(eye, target);
            assert!(world.is_finite());
            assert!((world.determinant() - 1.0).abs() < 1e-9, "{target:?}");
        }
    }
}
