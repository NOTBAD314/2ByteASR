//! Rotations: Euler angles that may exceed a full turn, and orientations that
//! interpolate along the shortest arc.

use crate::{Mat4, Quat, Vec3};

/// Rotation matrix for Euler angles in degrees, applied as `Rx · Ry · Rz`.
///
/// The angles are not wrapped, so 720° about one axis is two full turns when
/// it is animated from 0.
pub fn euler_matrix_deg(degrees: Vec3) -> Mat4 {
    Mat4::from_rotation_x(degrees.x.to_radians())
        * Mat4::from_rotation_y(degrees.y.to_radians())
        * Mat4::from_rotation_z(degrees.z.to_radians())
}

/// Orientation for Euler angles in degrees, in the same `Rx · Ry · Rz` order
/// as [`euler_matrix_deg`].
pub fn quat_from_euler_deg(degrees: Vec3) -> Quat {
    (Quat::from_rotation_x(degrees.x.to_radians())
        * Quat::from_rotation_y(degrees.y.to_radians())
        * Quat::from_rotation_z(degrees.z.to_radians()))
    .normalize()
}

/// Spherical interpolation along the shortest arc.
///
/// The result is always a unit quaternion and the angular speed is constant
/// in `t`, whatever the two orientations are. Interpolating Euler angles
/// component by component does not have that property near a 90° pitch.
pub fn slerp(from: Quat, to: Quat, t: f64) -> Quat {
    let from = from.normalize();
    let mut to = to.normalize();
    let mut cosine = from.dot(to);
    if cosine < 0.0 {
        to = -to;
        cosine = -cosine;
    }
    if cosine > 1.0 - 1e-10 {
        // The arc is too short for the sine form to be stable.
        return from.lerp(to, t).normalize();
    }
    let angle = cosine.clamp(-1.0, 1.0).acos();
    let sine = angle.sin();
    let a = ((1.0 - t) * angle).sin() / sine;
    let b = (t * angle).sin() / sine;
    (from * a + to * b).normalize()
}

/// The angle in radians of the shortest rotation taking `a` to `b`.
pub fn angle_between(a: Quat, b: Quat) -> f64 {
    // atan2 keeps its precision for tiny angles, where acos of a dot product does not.
    let step = a.normalize().conjugate() * b.normalize();
    2.0 * step.xyz().length().atan2(step.w.abs())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: f64, b: f64) -> bool {
        (a - b).abs() < 1e-9
    }

    #[test]
    fn z_rotation_matches_the_2d_layers() {
        // Qt's QTransform.rotate(90) sends (1, 0) to (0, 1): clockwise with Y down.
        let turned = euler_matrix_deg(Vec3::new(0.0, 0.0, 90.0)).transform_vector3(Vec3::X);
        assert!(turned.abs_diff_eq(Vec3::Y, 1e-12), "{turned:?}");
    }

    #[test]
    fn euler_angles_keep_whole_turns() {
        let once = euler_matrix_deg(Vec3::new(0.0, 0.0, 370.0));
        let ten = euler_matrix_deg(Vec3::new(0.0, 0.0, 10.0));
        assert!(once.abs_diff_eq(ten, 1e-12));
        // Halfway through an animation from 0° to 720° the layer has made one turn.
        let halfway = euler_matrix_deg(Vec3::new(0.0, 0.0, 720.0 * 0.25));
        assert!(halfway.abs_diff_eq(euler_matrix_deg(Vec3::new(0.0, 0.0, 180.0)), 1e-12));
    }

    #[test]
    fn quaternion_and_matrix_agree_on_euler_order() {
        let degrees = Vec3::new(25.0, -70.0, 130.0);
        let from_quat = Mat4::from_quat(quat_from_euler_deg(degrees));
        assert!(from_quat.abs_diff_eq(euler_matrix_deg(degrees), 1e-12));
    }

    #[test]
    fn slerp_hits_both_ends() {
        let a = quat_from_euler_deg(Vec3::new(10.0, 20.0, 30.0));
        let b = quat_from_euler_deg(Vec3::new(-40.0, 95.0, 5.0));
        assert!(angle_between(slerp(a, b, 0.0), a) < 1e-9);
        assert!(angle_between(slerp(a, b, 1.0), b) < 1e-9);
    }

    #[test]
    fn slerp_moves_at_constant_speed_through_gimbal_lock() {
        // Pitch is 90° at both ends: the configuration where Euler interpolation locks.
        let a = quat_from_euler_deg(Vec3::new(0.0, 90.0, 0.0));
        let b = quat_from_euler_deg(Vec3::new(80.0, 90.0, 70.0));
        let total = angle_between(a, b);
        assert!(total > 0.1);
        for step in 0..=20 {
            let t = step as f64 / 20.0;
            let q = slerp(a, b, t);
            assert!(close(q.length(), 1.0), "not a unit quaternion at t={t}");
            assert!(
                (angle_between(a, q) - t * total).abs() < 1e-9,
                "speed is not constant at t={t}"
            );
        }
    }

    #[test]
    fn slerp_takes_the_short_way_round() {
        let a = quat_from_euler_deg(Vec3::new(0.0, 0.0, 10.0));
        let b = -quat_from_euler_deg(Vec3::new(0.0, 0.0, 50.0)); // same orientation, other sign
        let mid = slerp(a, b, 0.5);
        let expected = quat_from_euler_deg(Vec3::new(0.0, 0.0, 30.0));
        assert!(angle_between(mid, expected) < 1e-9);
    }

    #[test]
    fn slerp_is_stable_for_identical_and_opposite_inputs() {
        let a = quat_from_euler_deg(Vec3::new(12.0, 34.0, 56.0));
        for t in [0.0, 0.3, 1.0] {
            let same = slerp(a, a, t);
            assert!(same.is_finite() && close(same.length(), 1.0));
            assert!(angle_between(same, a) < 1e-6);
        }
        // A half turn has two shortest arcs; either is fine but it must stay finite.
        let half_turn = quat_from_euler_deg(Vec3::new(0.0, 0.0, 180.0));
        let q = slerp(Quat::IDENTITY, half_turn, 0.5);
        assert!(q.is_finite() && close(q.length(), 1.0));
    }
}
