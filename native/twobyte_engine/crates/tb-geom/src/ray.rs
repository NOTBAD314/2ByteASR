//! Rays from the picture into the scene, and what they hit.

use crate::{Mat4, Vec2, Vec3};

/// A half line: every point `origin + direction * t` with `t >= 0`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Ray {
    pub origin: Vec3,
    /// Unit length.
    pub direction: Vec3,
}

impl Ray {
    pub fn new(origin: Vec3, direction: Vec3) -> Option<Self> {
        direction.try_normalize().map(|direction| Self { origin, direction })
    }

    pub fn at(&self, t: f64) -> Vec3 {
        self.origin + self.direction * t
    }
}

/// The ray through a picture pixel, given the inverse of the view-projection
/// matrix the picture was drawn with.
pub fn screen_ray(pixel: Vec2, width: f64, height: f64, inverse_view_projection: Mat4) -> Option<Ray> {
    let ndc_x = pixel.x / width * 2.0 - 1.0;
    let ndc_y = 1.0 - pixel.y / height * 2.0;
    let near = inverse_view_projection.project_point3(Vec3::new(ndc_x, ndc_y, 0.0));
    let far = inverse_view_projection.project_point3(Vec3::new(ndc_x, ndc_y, 1.0));
    if !near.is_finite() || !far.is_finite() {
        return None;
    }
    Ray::new(near, far - near)
}

/// Distance along the ray to the plane through `point` with the given normal.
/// `None` when the ray runs parallel to the plane or the plane is behind it.
pub fn intersect_plane(ray: &Ray, point: Vec3, normal: Vec3) -> Option<f64> {
    let normal = normal.try_normalize()?;
    let facing = ray.direction.dot(normal);
    if facing.abs() < 1e-12 {
        return None;
    }
    let t = (point - ray.origin).dot(normal) / facing;
    (t >= 0.0).then_some(t)
}

/// Where a ray meets a flat layer.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CardHit {
    /// Distance along the ray.
    pub distance: f64,
    /// The point in composition space.
    pub world: Vec3,
    /// The point in the layer's own space (z is 0).
    pub local: Vec2,
}

/// Intersects a ray with a layer whose picture covers `rect`
/// (`[x, y, width, height]`, in the layer's own space at z = 0).
///
/// `world` is the layer's matrix to composition space. Both faces can be hit.
pub fn intersect_card(ray: &Ray, world: Mat4, rect: [f64; 4]) -> Option<CardHit> {
    if world.determinant().abs() < 1e-12 {
        return None;
    }
    let origin = world.transform_point3(Vec3::ZERO);
    let normal = world.inverse().transpose().transform_vector3(Vec3::Z);
    let distance = intersect_plane(ray, origin, normal)?;
    let hit = ray.at(distance);
    let local = world.inverse().transform_point3(hit);
    let [x, y, width, height] = rect;
    let inside = local.x >= x.min(x + width)
        && local.x <= x.max(x + width)
        && local.y >= y.min(y + height)
        && local.y <= y.max(y + height);
    inside.then_some(CardHit { distance, world: hit, local: Vec2::new(local.x, local.y) })
}

/// How far along an axis the point nearest to the ray lies.
///
/// Used when dragging a handle that may only move along one axis: the pointer
/// ray rarely meets the axis, so the handle follows the closest point on it.
/// `None` when the ray and the axis are parallel.
pub fn closest_on_axis(ray: &Ray, axis_origin: Vec3, axis_direction: Vec3) -> Option<f64> {
    let axis = axis_direction.try_normalize()?;
    let between = ray.origin - axis_origin;
    let b = axis.dot(ray.direction);
    let denominator = 1.0 - b * b;
    if denominator < 1e-12 {
        return None;
    }
    let d = axis.dot(between);
    let e = ray.direction.dot(between);
    Some((d - b * e) / denominator)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::camera::{
        default_camera_world, default_clip_planes, horizontal_fov, perspective, project_to_pixels,
        view_from_world,
    };
    use crate::Transform3D;

    const W: f64 = 1920.0;
    const H: f64 = 1080.0;

    fn view_projection() -> Mat4 {
        let fov = horizontal_fov(50.0, 36.0);
        let (near, far) = default_clip_planes(W, fov);
        perspective(fov, W / H, near, far) * view_from_world(default_camera_world(W, H, fov))
    }

    fn ray_through(pixel: Vec2) -> Ray {
        screen_ray(pixel, W, H, view_projection().inverse()).expect("a ray")
    }

    #[test]
    fn a_screen_ray_passes_through_what_projects_to_that_pixel() {
        let world = Vec3::new(1234.0, 321.0, 850.0);
        let pixel = project_to_pixels(view_projection(), world, W, H).unwrap();
        let ray = ray_through(Vec2::new(pixel.x, pixel.y));
        let along = (world - ray.origin).dot(ray.direction);
        assert!(ray.at(along).abs_diff_eq(world, 1e-6));
    }

    #[test]
    fn the_centre_ray_runs_straight_into_the_screen() {
        let ray = ray_through(Vec2::new(W / 2.0, H / 2.0));
        assert!(ray.direction.abs_diff_eq(Vec3::Z, 1e-9), "{:?}", ray.direction);
    }

    #[test]
    fn a_ray_meets_a_plane_in_front_and_misses_one_behind_or_alongside() {
        let ray = Ray::new(Vec3::ZERO, Vec3::Z).unwrap();
        assert_eq!(intersect_plane(&ray, Vec3::new(0.0, 0.0, 40.0), Vec3::Z), Some(40.0));
        assert_eq!(intersect_plane(&ray, Vec3::new(0.0, 0.0, 40.0), -Vec3::Z), Some(40.0));
        assert_eq!(intersect_plane(&ray, Vec3::new(0.0, 0.0, -40.0), Vec3::Z), None);
        assert_eq!(intersect_plane(&ray, Vec3::new(0.0, 5.0, 0.0), Vec3::Y), None);
        assert_eq!(intersect_plane(&ray, Vec3::ZERO, Vec3::ZERO), None);
    }

    #[test]
    fn clicking_a_flat_layer_gives_its_own_pixel() {
        // An untransformed layer at z = 0 is drawn 1:1, so the pixel clicked is
        // the layer pixel hit.
        let rect = [0.0, 0.0, W, H];
        let hit = intersect_card(&ray_through(Vec2::new(300.0, 700.0)), Mat4::IDENTITY, rect).unwrap();
        assert!(hit.local.abs_diff_eq(Vec2::new(300.0, 700.0), 1e-6), "{:?}", hit.local);
        assert!(hit.world.z.abs() < 1e-6);
    }

    #[test]
    fn a_tilted_layer_is_hit_where_it_is_drawn() {
        let layer = Transform3D {
            anchor: Vec3::new(200.0, 100.0, 0.0),
            position: Vec3::new(1100.0, 500.0, 600.0),
            rotation_deg: Vec3::new(20.0, -40.0, 10.0),
            ..Default::default()
        }
        .local_matrix();
        let rect = [0.0, 0.0, 400.0, 200.0];
        let on_layer = Vec3::new(310.0, 40.0, 0.0);
        let pixel = project_to_pixels(view_projection(), layer.transform_point3(on_layer), W, H).unwrap();
        let hit = intersect_card(&ray_through(Vec2::new(pixel.x, pixel.y)), layer, rect).unwrap();
        assert!(hit.local.abs_diff_eq(Vec2::new(310.0, 40.0), 1e-6), "{:?}", hit.local);

        // Just outside the picture is a miss.
        let outside = layer.transform_point3(Vec3::new(401.0, 40.0, 0.0));
        let pixel = project_to_pixels(view_projection(), outside, W, H).unwrap();
        assert!(intersect_card(&ray_through(Vec2::new(pixel.x, pixel.y)), layer, rect).is_none());
    }

    #[test]
    fn an_edge_on_layer_and_a_collapsed_layer_are_not_hit() {
        let ray = ray_through(Vec2::new(W / 2.0, H / 2.0));
        let edge_on = Transform3D {
            position: Vec3::new(W / 2.0, H / 2.0, 0.0),
            rotation_deg: Vec3::new(0.0, 90.0, 0.0),
            ..Default::default()
        }
        .local_matrix();
        assert!(intersect_card(&ray, edge_on, [-100.0, -100.0, 200.0, 200.0]).is_none());
        let collapsed = Mat4::from_scale(Vec3::new(1.0, 0.0, 1.0));
        assert!(intersect_card(&ray, collapsed, [0.0, 0.0, W, H]).is_none());
    }

    #[test]
    fn dragging_along_an_axis_follows_the_pointer() {
        let origin = Vec3::new(960.0, 540.0, 0.0);
        // The pointer is over the point 250 px along the X axis.
        let target = origin + Vec3::X * 250.0;
        let pixel = project_to_pixels(view_projection(), target, W, H).unwrap();
        let t = closest_on_axis(&ray_through(Vec2::new(pixel.x, pixel.y)), origin, Vec3::X).unwrap();
        assert!((t - 250.0).abs() < 1e-6, "{t}");
        // Off the axis it follows the nearest point, which under perspective is
        // close to, but not exactly, the point straight above or below the pointer.
        let t = closest_on_axis(&ray_through(Vec2::new(pixel.x, pixel.y + 90.0)), origin, Vec3::X).unwrap();
        assert!((t - 250.0).abs() < 1.0, "{t}");
        // Looking straight down the Z axis there is nothing to follow.
        let centre = ray_through(Vec2::new(W / 2.0, H / 2.0));
        assert!(closest_on_axis(&centre, origin, Vec3::Z).is_none());
    }
}
