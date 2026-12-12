//! Conversions between the project's pixel space and the spaces other tools use.
//!
//! | space   | +X    | +Y     | +Z          | handedness | unit   |
//! |---------|-------|--------|-------------|------------|--------|
//! | Pixel   | right | down   | into screen | right      | pixel  |
//! | glTF    | right | up     | toward viewer | right    | metre  |
//! | USD     | same as glTF (Y up)                                 |
//! | Blender | right | into screen | up     | right      | metre  |
//!
//! All three are right-handed, so going between them is a rotation, a uniform
//! scale and a shift of the origin; nothing is mirrored and rotations keep
//! their sense.

use crate::{Mat3, Mat4, Quat, Vec3};

/// A coordinate space a point, matrix or orientation can be expressed in.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Space {
    /// The project's own space.
    Pixel,
    /// glTF 2.0, and USD with its default Y-up stage.
    Gltf,
    /// Blender's world space.
    Blender,
}

impl Space {
    /// The rotation taking pixel-space axes to this space's axes.
    pub fn basis_from_pixel(self) -> Mat3 {
        match self {
            Space::Pixel => Mat3::IDENTITY,
            // (x, y, z) → (x, -y, -z): half a turn about X.
            Space::Gltf => Mat3::from_diagonal(Vec3::new(1.0, -1.0, -1.0)),
            // glTF (x, y, z) → Blender (x, -z, y), so pixel (x, y, z) → (x, z, -y).
            Space::Blender => Mat3::from_cols(Vec3::X, Vec3::new(0.0, 0.0, -1.0), Vec3::Y),
        }
    }
}

/// Where the other space's origin sits in the composition and how many pixels
/// make one of its units.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct PixelFrame {
    /// The pixel-space point that becomes the origin of the other space.
    pub origin: Vec3,
    /// Pixels per unit of the other space (per metre for glTF and Blender).
    pub pixels_per_unit: f64,
}

impl PixelFrame {
    /// Origin at the centre of a composition of the given size.
    pub fn centered(width: f64, height: f64, pixels_per_unit: f64) -> Self {
        Self { origin: Vec3::new(width / 2.0, height / 2.0, 0.0), pixels_per_unit }
    }

    /// The matrix taking pixel-space points to `space`.
    pub fn to_space(&self, space: Space) -> Mat4 {
        if space == Space::Pixel {
            return Mat4::IDENTITY;
        }
        Mat4::from_scale(Vec3::splat(1.0 / self.pixels_per_unit))
            * Mat4::from_mat3(space.basis_from_pixel())
            * Mat4::from_translation(-self.origin)
    }

    /// The matrix taking points in `space` back to pixel space.
    pub fn from_space(&self, space: Space) -> Mat4 {
        self.to_space(space).inverse()
    }

    pub fn point_to(&self, space: Space, pixel: Vec3) -> Vec3 {
        self.to_space(space).transform_point3(pixel)
    }

    pub fn point_from(&self, space: Space, other: Vec3) -> Vec3 {
        self.from_space(space).transform_point3(other)
    }

    /// An object's matrix (its own space to the world) re-expressed in `space`.
    ///
    /// The object's own axes are converted too, so a card that faces the
    /// viewer here still faces the viewer there.
    pub fn matrix_to(&self, space: Space, pixel_world: Mat4) -> Mat4 {
        let basis = Mat4::from_mat3(space.basis_from_pixel());
        self.to_space(space) * pixel_world * basis.transpose()
    }

    /// The inverse of [`PixelFrame::matrix_to`].
    pub fn matrix_from(&self, space: Space, other_world: Mat4) -> Mat4 {
        let basis = Mat4::from_mat3(space.basis_from_pixel());
        self.from_space(space) * other_world * basis
    }

    /// A camera's matrix re-expressed in `space`.
    ///
    /// Cameras here look along their own +Z with +Y down. glTF and Blender
    /// cameras both look along their own -Z with +Y up, whatever the world's
    /// up axis is, so the camera's own axes always get the glTF conversion.
    /// The camera's own space is measured in the other space's units, so an
    /// unscaled camera here is an unscaled camera there.
    pub fn camera_matrix_to(&self, space: Space, pixel_world: Mat4) -> Mat4 {
        if space == Space::Pixel {
            return pixel_world;
        }
        let own_axes = Mat4::from_mat3(Space::Gltf.basis_from_pixel());
        self.to_space(space)
            * pixel_world
            * own_axes.transpose()
            * Mat4::from_scale(Vec3::splat(self.pixels_per_unit))
    }

    /// The inverse of [`PixelFrame::camera_matrix_to`].
    pub fn camera_matrix_from(&self, space: Space, other_world: Mat4) -> Mat4 {
        if space == Space::Pixel {
            return other_world;
        }
        let own_axes = Mat4::from_mat3(Space::Gltf.basis_from_pixel());
        self.from_space(space)
            * other_world
            * Mat4::from_scale(Vec3::splat(1.0 / self.pixels_per_unit))
            * own_axes
    }
}

/// An orientation re-expressed in `space`.
pub fn quat_to(space: Space, pixel: Quat) -> Quat {
    let basis = Quat::from_mat3(&space.basis_from_pixel());
    (basis * pixel * basis.conjugate()).normalize()
}

/// The inverse of [`quat_to`].
pub fn quat_from(space: Space, other: Quat) -> Quat {
    let basis = Quat::from_mat3(&space.basis_from_pixel());
    (basis.conjugate() * other * basis).normalize()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::rotation::{angle_between, quat_from_euler_deg};
    use crate::Transform3D;

    const SPACES: [Space; 3] = [Space::Pixel, Space::Gltf, Space::Blender];

    fn frame() -> PixelFrame {
        PixelFrame::centered(1920.0, 1080.0, 100.0)
    }

    #[test]
    fn every_basis_is_a_proper_rotation() {
        for space in SPACES {
            let basis = space.basis_from_pixel();
            assert!((basis.determinant() - 1.0).abs() < 1e-12, "{space:?} mirrors");
            assert!((basis * basis.transpose()).abs_diff_eq(Mat3::IDENTITY, 1e-12));
        }
    }

    #[test]
    fn axes_point_where_each_tool_expects() {
        let f = frame();
        let centre = Vec3::new(960.0, 540.0, 0.0);
        // One metre to the right, up and toward the viewer, measured in pixels.
        let right = centre + Vec3::new(100.0, 0.0, 0.0);
        let up = centre + Vec3::new(0.0, -100.0, 0.0);
        let near = centre + Vec3::new(0.0, 0.0, -100.0);

        assert!(f.point_to(Space::Gltf, centre).abs_diff_eq(Vec3::ZERO, 1e-12));
        assert!(f.point_to(Space::Gltf, right).abs_diff_eq(Vec3::X, 1e-12));
        assert!(f.point_to(Space::Gltf, up).abs_diff_eq(Vec3::Y, 1e-12));
        assert!(f.point_to(Space::Gltf, near).abs_diff_eq(Vec3::Z, 1e-12));

        assert!(f.point_to(Space::Blender, right).abs_diff_eq(Vec3::X, 1e-12));
        assert!(f.point_to(Space::Blender, up).abs_diff_eq(Vec3::Z, 1e-12));
        assert!(f.point_to(Space::Blender, near).abs_diff_eq(-Vec3::Y, 1e-12));
    }

    #[test]
    fn points_round_trip() {
        let f = frame();
        let p = Vec3::new(123.25, -987.5, 4321.125);
        for space in SPACES {
            let back = f.point_from(space, f.point_to(space, p));
            assert!(back.abs_diff_eq(p, 1e-9), "{space:?}: {back:?}");
        }
    }

    #[test]
    fn matrices_round_trip_and_agree_with_points() {
        let f = frame();
        let world = Transform3D {
            anchor: Vec3::new(50.0, 20.0, 0.0),
            position: Vec3::new(700.0, 200.0, -340.0),
            scale: Vec3::new(1.25, 0.8, 1.0),
            orientation: quat_from_euler_deg(Vec3::new(20.0, 50.0, -15.0)),
            rotation_deg: Vec3::new(0.0, 0.0, 200.0),
        }
        .local_matrix();
        let local = Vec3::new(10.0, -4.0, 7.0);
        for space in SPACES {
            let there = f.matrix_to(space, world);
            assert!(f.matrix_from(space, there).abs_diff_eq(world, 1e-9), "{space:?}");
            // Converting the object's own point and then applying the converted
            // matrix must land on the converted world point.
            let own = space.basis_from_pixel() * local;
            let via_matrix = there.transform_point3(own);
            let direct = f.point_to(space, world.transform_point3(local));
            assert!(via_matrix.abs_diff_eq(direct, 1e-9), "{space:?}");
        }
    }

    #[test]
    fn orientations_round_trip_and_keep_their_sense() {
        let q = quat_from_euler_deg(Vec3::new(33.0, -71.0, 128.0));
        for space in SPACES {
            assert!(angle_between(quat_from(space, quat_to(space, q)), q) < 1e-9);
            assert!((angle_between(Quat::IDENTITY, quat_to(space, q))
                - angle_between(Quat::IDENTITY, q))
            .abs()
                < 1e-9);
        }
        // Clockwise on screen is a negative turn about glTF's +Z (toward the viewer).
        let clockwise = quat_from_euler_deg(Vec3::new(0.0, 0.0, 90.0));
        let in_gltf = quat_to(Space::Gltf, clockwise);
        let expected = Quat::from_rotation_z((-90.0_f64).to_radians());
        assert!(angle_between(in_gltf, expected) < 1e-9);
    }

    #[test]
    fn a_camera_looks_down_its_own_minus_z_elsewhere() {
        let f = frame();
        // 1500 px (15 m at 100 px per metre) in front of the composition, looking at it.
        let camera = Mat4::from_translation(Vec3::new(960.0, 540.0, -1500.0));

        let gltf = f.camera_matrix_to(Space::Gltf, camera);
        assert!(gltf.transform_point3(Vec3::ZERO).abs_diff_eq(Vec3::new(0.0, 0.0, 15.0), 1e-9));
        assert!(gltf.transform_vector3(-Vec3::Z).abs_diff_eq(-Vec3::Z, 1e-12));
        assert!(gltf.transform_vector3(Vec3::Y).abs_diff_eq(Vec3::Y, 1e-12));

        let blender = f.camera_matrix_to(Space::Blender, camera);
        assert!(blender.transform_point3(Vec3::ZERO).abs_diff_eq(Vec3::new(0.0, -15.0, 0.0), 1e-9));
        assert!(blender.transform_vector3(-Vec3::Z).abs_diff_eq(Vec3::Y, 1e-12), "looks along +Y");
        assert!(blender.transform_vector3(Vec3::Y).abs_diff_eq(Vec3::Z, 1e-12), "up is +Z");

        for space in SPACES {
            let back = f.camera_matrix_from(space, f.camera_matrix_to(space, camera));
            assert!(back.abs_diff_eq(camera, 1e-9), "{space:?}");
        }
    }
}
