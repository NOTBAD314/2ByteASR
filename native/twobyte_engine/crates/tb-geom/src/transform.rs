//! A layer's own transform and the matrix it stands for.

use crate::rotation::euler_matrix_deg;
use crate::{Mat4, Quat, Vec3};

/// Anchor, position, scale, orientation and rotation of one layer, in its
/// parent's space.
///
/// The matrix is `T(position) · R(orientation) · Rx · Ry · Rz · S(scale) · T(-anchor)`:
/// a point is first moved so the anchor sits at the origin, then scaled, then
/// turned by the Euler rotation, then by the orientation, then moved to the
/// position.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Transform3D {
    pub anchor: Vec3,
    pub position: Vec3,
    pub scale: Vec3,
    /// Interpolated with [`crate::rotation::slerp`].
    pub orientation: Quat,
    /// Degrees about X, Y and Z. Not wrapped: 720 means two turns.
    pub rotation_deg: Vec3,
}

impl Default for Transform3D {
    fn default() -> Self {
        Self {
            anchor: Vec3::ZERO,
            position: Vec3::ZERO,
            scale: Vec3::ONE,
            orientation: Quat::IDENTITY,
            rotation_deg: Vec3::ZERO,
        }
    }
}

impl Transform3D {
    /// Orientation followed by the Euler rotation, without scale or translation.
    pub fn rotation_matrix(&self) -> Mat4 {
        Mat4::from_quat(self.orientation.normalize()) * euler_matrix_deg(self.rotation_deg)
    }

    /// The matrix from this layer's space to its parent's space.
    pub fn local_matrix(&self) -> Mat4 {
        Mat4::from_translation(self.position)
            * self.rotation_matrix()
            * Mat4::from_scale(self.scale)
            * Mat4::from_translation(-self.anchor)
    }

    /// The transform whose matrix is `matrix`, keeping the given anchor.
    ///
    /// All the rotation ends up in `orientation` and `rotation_deg` is zero.
    /// Returns `None` when the matrix cannot be a layer transform: it is not
    /// finite, it collapses an axis, or it shears.
    pub fn from_matrix(matrix: Mat4, anchor: Vec3) -> Option<Self> {
        if !matrix.is_finite() {
            return None;
        }
        let unanchored = matrix * Mat4::from_translation(anchor);
        if unanchored.determinant().abs() < 1e-12 {
            return None;
        }
        let (scale, orientation, position) = unanchored.to_scale_rotation_translation();
        let candidate = Self {
            anchor,
            position,
            scale,
            orientation: orientation.normalize(),
            rotation_deg: Vec3::ZERO,
        };
        let size = matrix.to_cols_array().iter().fold(1.0_f64, |m, v| m.max(v.abs()));
        candidate.local_matrix().abs_diff_eq(matrix, 1e-9 * size).then_some(candidate)
    }
}

/// The local transform that keeps a layer where it is when its parent changes.
///
/// `world` is the layer's current matrix to composition space and
/// `new_parent_world` is the new parent's (identity for no parent). Returns
/// `None` when the new parent's matrix cannot be inverted or the result would
/// need shear, which a layer transform cannot express.
pub fn reparent_keeping_world(
    world: Mat4,
    new_parent_world: Mat4,
    anchor: Vec3,
) -> Option<Transform3D> {
    if new_parent_world.determinant().abs() < 1e-12 {
        return None;
    }
    Transform3D::from_matrix(new_parent_world.inverse() * world, anchor)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::rotation::quat_from_euler_deg;

    fn sample() -> Transform3D {
        Transform3D {
            anchor: Vec3::new(960.0, 540.0, 0.0),
            position: Vec3::new(400.0, 300.0, -250.0),
            scale: Vec3::new(1.5, 0.75, 2.0),
            orientation: quat_from_euler_deg(Vec3::new(15.0, -30.0, 45.0)),
            rotation_deg: Vec3::new(10.0, 400.0, -20.0),
        }
    }

    #[test]
    fn identity_transform_is_the_identity_matrix() {
        assert_eq!(Transform3D::default().local_matrix(), Mat4::IDENTITY);
    }

    #[test]
    fn the_anchor_lands_on_the_position() {
        let t = sample();
        let landed = t.local_matrix().transform_point3(t.anchor);
        assert!(landed.abs_diff_eq(t.position, 1e-9), "{landed:?}");
    }

    #[test]
    fn scale_applies_before_rotation() {
        let t = Transform3D {
            scale: Vec3::new(2.0, 1.0, 1.0),
            rotation_deg: Vec3::new(0.0, 0.0, 90.0),
            ..Default::default()
        };
        // (1, 0) is stretched to (2, 0) and then turned clockwise to (0, 2).
        let p = t.local_matrix().transform_point3(Vec3::X);
        assert!(p.abs_diff_eq(Vec3::new(0.0, 2.0, 0.0), 1e-12), "{p:?}");
    }

    #[test]
    fn orientation_is_applied_outside_the_euler_rotation() {
        let t = Transform3D {
            orientation: quat_from_euler_deg(Vec3::new(0.0, 90.0, 0.0)),
            rotation_deg: Vec3::new(0.0, 0.0, 90.0),
            ..Default::default()
        };
        // X → (rotate Z 90°) → Y → (orientation about Y) → still Y.
        let p = t.local_matrix().transform_vector3(Vec3::X);
        assert!(p.abs_diff_eq(Vec3::Y, 1e-12), "{p:?}");
    }

    #[test]
    fn a_matrix_round_trips_through_from_matrix() {
        let t = sample();
        let m = t.local_matrix();
        let back = Transform3D::from_matrix(m, t.anchor).expect("decomposable");
        assert!(back.local_matrix().abs_diff_eq(m, 1e-6));
        assert_eq!(back.rotation_deg, Vec3::ZERO);
        assert!(back.position.abs_diff_eq(t.position, 1e-6));
    }

    #[test]
    fn reparenting_does_not_move_the_layer() {
        let child = sample();
        let old_parent = Transform3D {
            position: Vec3::new(100.0, -50.0, 300.0),
            rotation_deg: Vec3::new(0.0, 35.0, 0.0),
            ..Default::default()
        }
        .local_matrix();
        let new_parent = Transform3D {
            position: Vec3::new(-700.0, 20.0, 90.0),
            scale: Vec3::splat(0.5),
            orientation: quat_from_euler_deg(Vec3::new(60.0, 10.0, -80.0)),
            ..Default::default()
        }
        .local_matrix();
        let world = old_parent * child.local_matrix();

        let moved = reparent_keeping_world(world, new_parent, child.anchor).expect("solvable");
        assert!((new_parent * moved.local_matrix()).abs_diff_eq(world, 1e-6));

        let freed = reparent_keeping_world(world, Mat4::IDENTITY, child.anchor).expect("solvable");
        assert!(freed.local_matrix().abs_diff_eq(world, 1e-6));
    }

    #[test]
    fn reparenting_refuses_what_a_layer_cannot_express() {
        let flat = Mat4::from_scale(Vec3::new(1.0, 0.0, 1.0));
        assert!(reparent_keeping_world(Mat4::IDENTITY, flat, Vec3::ZERO).is_none());

        // A rotated child under a non-uniformly scaled parent is sheared in world
        // space; pulling it out to the root would need shear.
        let parent = Mat4::from_scale(Vec3::new(3.0, 1.0, 1.0));
        let child = Mat4::from_rotation_z(0.6);
        assert!(reparent_keeping_world(parent * child, Mat4::IDENTITY, Vec3::ZERO).is_none());

        assert!(Transform3D::from_matrix(Mat4::NAN, Vec3::ZERO).is_none());
    }
}
