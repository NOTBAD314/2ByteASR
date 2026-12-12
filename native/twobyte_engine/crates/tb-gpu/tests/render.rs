//! Draws scenes with the real graphics device and checks the pixels.
//!
//! The expected pictures are computed here on the CPU rather than stored as
//! files. On a machine with no graphics adapter at all (not even the software
//! one) the tests say so and pass; set `TB_GPU_TESTS_REQUIRED=1` to make that
//! a failure instead.

use tb_gpu::{
    ContextOptions, GpuContext, GpuError, PixelFormat, RenderOptions, Renderer, TexturePool, Upload, reference,
};
use tb_scene::{
    BlendMode, CameraNode, CardNode, CompScene, Content, LayerNode, SceneError, TransformNode,
};

struct Engine {
    ctx: GpuContext,
    pool: TexturePool,
    renderer: Renderer,
}

fn engine() -> Option<Engine> {
    let ctx = GpuContext::new(ContextOptions::default())
        .or_else(|_| GpuContext::new(ContextOptions { force_software: true, ..Default::default() }));
    if let Ok(ctx) = &ctx {
        static ONCE: std::sync::Once = std::sync::Once::new();
        ONCE.call_once(|| eprintln!("rendering on {:?}", ctx.summary()));
    }
    match ctx {
        Ok(ctx) => {
            let renderer = Renderer::new(&ctx);
            Some(Engine { ctx, pool: TexturePool::new(64 << 20), renderer })
        }
        Err(error) => {
            if std::env::var_os("TB_GPU_TESTS_REQUIRED").is_some() {
                panic!("a graphics adapter is required for this test run: {error}");
            }
            eprintln!("skipped: {error}");
            None
        }
    }
}

impl Engine {
    fn upload(&mut self, key: &str, picture: &Picture) -> Upload {
        self.pool
            .upload(&self.ctx, key, picture.hash(), picture.width, picture.height, PixelFormat::Bgra8Premultiplied, &picture.pixels)
            .expect("upload")
    }

    fn draw(&mut self, scene: &CompScene) -> Picture {
        self.draw_at(scene, 1.0)
    }

    fn draw_at(&mut self, scene: &CompScene, scale: f64) -> Picture {
        let report = self.renderer.render(&self.ctx, &mut self.pool, scene, RenderOptions { scale }).expect("render");
        let pixels = self.renderer.read(&self.ctx).expect("read");
        Picture { width: report.width, height: report.height, pixels }
    }
}

/// Premultiplied BGRA pixels, rows top to bottom.
#[derive(Clone, PartialEq)]
struct Picture {
    width: u32,
    height: u32,
    pixels: Vec<u8>,
}

impl Picture {
    fn solid(width: u32, height: u32, bgra: [u8; 4]) -> Self {
        Self { width, height, pixels: bgra.repeat((width * height) as usize) }
    }

    /// Varied colours and every kind of alpha: clear, opaque and in between.
    fn noise(width: u32, height: u32, seed: u32) -> Self {
        let mut state = seed.wrapping_mul(2_654_435_761).wrapping_add(12345);
        let mut next = || {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            (state >> 24) as u8
        };
        let mut pixels = Vec::with_capacity((width * height * 4) as usize);
        for y in 0..height {
            for x in 0..width {
                let alpha = match (x * 4 / width, y * 2 / height) {
                    (0, _) => 0,
                    (1, _) => 255,
                    _ => next(),
                };
                for _ in 0..3 {
                    pixels.push((next() as u32 * alpha as u32 / 255) as u8);
                }
                pixels.push(alpha);
            }
        }
        Self { width, height, pixels }
    }

    fn hash(&self) -> u64 {
        // FNV-1a: enough to tell the test pictures apart.
        self.pixels.iter().fold(0xcbf2_9ce4_8422_2325, |hash, &byte| (hash ^ byte as u64).wrapping_mul(0x100_0000_01b3))
    }

    fn at(&self, x: u32, y: u32) -> [u8; 4] {
        let index = ((y * self.width + x) * 4) as usize;
        self.pixels[index..index + 4].try_into().unwrap()
    }

    fn covered(&self) -> usize {
        self.pixels.chunks_exact(4).filter(|pixel| pixel[3] > 127).count()
    }

    fn worst_difference(&self, other: &Picture) -> u8 {
        assert_eq!((self.width, self.height), (other.width, other.height));
        self.pixels.iter().zip(&other.pixels).map(|(a, b)| a.abs_diff(*b)).max().unwrap_or(0)
    }
}

const BLUE: [u8; 4] = [255, 0, 0, 255];
const GREEN: [u8; 4] = [0, 255, 0, 255];
const RED: [u8; 4] = [0, 0, 255, 255];
const CLEAR: [u8; 4] = [0, 0, 0, 0];

fn card(id: &str, texture: &str, rect: [f64; 4]) -> LayerNode {
    LayerNode {
        id: id.into(),
        parent_id: None,
        is_3d: false,
        visible: true,
        opacity: 1.0,
        blend: BlendMode::Normal,
        transform: TransformNode::default(),
        carry: None,
        content: Content::Card(CardNode { texture: texture.into(), rect, uv: [0.0, 0.0, 1.0, 1.0] }),
    }
}

fn scene(width: u32, height: u32, layers: Vec<LayerNode>) -> CompScene {
    CompScene { layers, ..CompScene::new(width, height) }
}

#[test]
fn every_blend_mode_matches_the_cpu_formulas() {
    let Some(mut engine) = engine() else { return };
    let (width, height) = (64, 48);
    let under = Picture::noise(width, height, 1);
    let over = Picture::noise(width, height, 2);
    engine.upload("under", &under);
    engine.upload("over", &over);
    let full = [0.0, 0.0, width as f64, height as f64];

    for mode in BlendMode::ALL {
        for amount in [1.0_f32, 0.37] {
            let mut top = card("over", "over", full);
            top.blend = mode;
            top.opacity = amount as f64;
            let drawn_amount = reference::quantised_opacity(amount as f64);
            let got = engine.draw(&scene(width, height, vec![card("under", "under", full), top]));

            let mut worst = 0;
            for y in 0..height {
                for x in 0..width {
                    let expected = reference::blend_u8(mode, over.at(x, y), under.at(x, y), drawn_amount);
                    let found = got.at(x, y);
                    for channel in 0..4 {
                        worst = worst.max(expected[channel].abs_diff(found[channel]));
                    }
                }
            }
            assert!(worst <= 1, "{mode:?} at opacity {amount}: off by {worst}");
        }
    }
}

#[test]
fn a_layer_lands_exactly_on_the_pixels_its_rectangle_names() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(4, 2, RED));
    let got = engine.draw(&scene(16, 12, vec![card("a", "red", [3.0, 5.0, 4.0, 2.0])]));
    for y in 0..12 {
        for x in 0..16 {
            let inside = (3..7).contains(&x) && (5..7).contains(&y);
            assert_eq!(got.at(x, y), if inside { RED } else { CLEAR }, "pixel ({x}, {y})");
        }
    }
}

#[test]
fn both_byte_orders_put_colours_in_the_right_channels() {
    let Some(mut engine) = engine() else { return };
    engine.upload("bgra-red", &Picture::solid(2, 2, RED));
    engine
        .pool
        .upload(&engine.ctx, "rgba-red", 7, 2, 2, PixelFormat::Rgba8Premultiplied, &[255, 0, 0, 255].repeat(4))
        .unwrap();
    let got = engine.draw(&scene(
        4,
        2,
        vec![card("a", "bgra-red", [0.0, 0.0, 2.0, 2.0]), card("b", "rgba-red", [2.0, 0.0, 2.0, 2.0])],
    ));
    assert_eq!(got.at(0, 0), RED);
    assert_eq!(got.at(3, 1), RED);
}

#[test]
fn a_quarter_turn_is_clockwise_like_the_2d_layers() {
    let Some(mut engine) = engine() else { return };
    // Left half blue, right half green, 4 wide and 2 high, turned about its centre.
    let mut picture = Picture::solid(4, 2, BLUE);
    for y in 0..2 {
        for x in 2..4 {
            let index = (y * 4 + x) * 4;
            picture.pixels[index..index + 4].copy_from_slice(&GREEN);
        }
    }
    engine.upload("halves", &picture);
    let mut layer = card("a", "halves", [-2.0, -1.0, 4.0, 2.0]);
    layer.transform = TransformNode { position: [8.0, 8.0, 0.0], rotation: [0.0, 0.0, 90.0], ..Default::default() };
    let got = engine.draw(&scene(16, 16, vec![layer]));
    // Clockwise: what was on the left is now on top.
    assert_eq!(got.at(7, 6), BLUE);
    assert_eq!(got.at(8, 7), BLUE);
    assert_eq!(got.at(7, 8), GREEN);
    assert_eq!(got.at(8, 9), GREEN);
    assert_eq!(got.at(5, 8), CLEAR);
    assert_eq!(got.at(10, 8), CLEAR);
    assert_eq!(got.covered(), 8);
}

#[test]
fn opacity_and_background_combine_as_premultiplied_colour() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(2, 2, RED));
    let mut layer = card("a", "red", [0.0, 0.0, 2.0, 2.0]);
    layer.opacity = 0.5;
    let mut s = scene(4, 2, vec![layer]);
    s.background = [0.0, 0.0, 1.0, 1.0]; // opaque blue
    let got = engine.draw(&s);
    let mixed = got.at(0, 0);
    assert!(mixed[0].abs_diff(128) <= 1 && mixed[1] == 0 && mixed[2].abs_diff(128) <= 1 && mixed[3] == 255, "{mixed:?}");
    assert_eq!(got.at(3, 0), BLUE);

    // Opacity outside 0..1 is clamped; zero draws nothing.
    let mut s = scene(4, 2, vec![card("a", "red", [0.0, 0.0, 2.0, 2.0]), card("b", "red", [2.0, 0.0, 2.0, 2.0])]);
    s.layers[0].opacity = 7.0;
    s.layers[1].opacity = -3.0;
    let got = engine.draw(&s);
    assert_eq!(got.at(0, 0), RED);
    assert_eq!(got.at(3, 0), CLEAR);
}

#[test]
fn turning_3d_on_without_moving_the_layer_changes_nothing() {
    let Some(mut engine) = engine() else { return };
    let (width, height) = (160, 90);
    let picture = Picture::noise(60, 40, 3);
    engine.upload("p", &picture);
    let mut layer = card("a", "p", [-30.0, -20.0, 60.0, 40.0]);
    layer.transform = TransformNode { position: [70.0, 45.0, 0.0], ..Default::default() };
    let flat = engine.draw(&scene(width, height, vec![layer.clone()]));
    layer.is_3d = true;
    let deep = engine.draw(&scene(width, height, vec![layer]));
    assert!(flat.covered() > 0);
    assert!(flat.worst_difference(&deep) <= 1, "off by {}", flat.worst_difference(&deep));
}

#[test]
fn a_3d_layer_farther_away_looks_smaller() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(8, 8, RED));
    let at = |engine: &mut Engine, z: f64| {
        let mut layer = card("a", "red", [-40.0, -40.0, 80.0, 80.0]);
        layer.is_3d = true;
        layer.transform = TransformNode { position: [160.0, 90.0, z], ..Default::default() };
        engine.draw(&scene(320, 180, vec![layer])).covered()
    };
    let (near, zero, far) = (at(&mut engine, -150.0), at(&mut engine, 0.0), at(&mut engine, 444.0));
    assert_eq!(zero, 80 * 80);
    assert!(near > zero && zero > far, "{near} {zero} {far}");
    // 444 px is one camera distance for a 320 px wide composition at 50 mm:
    // twice as far, so half the size and a quarter of the area.
    assert!((far as i64 - 40 * 40).abs() <= 40, "{far}");
}

#[test]
fn nearer_3d_layers_cover_farther_ones_whatever_their_track_order() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(4, 4, RED));
    engine.upload("green", &Picture::solid(4, 4, GREEN));
    let deep = |id: &str, texture: &str, z: f64| {
        let mut layer = card(id, texture, [-20.0, -20.0, 40.0, 40.0]);
        layer.is_3d = true;
        layer.transform = TransformNode { position: [32.0, 32.0, z], ..Default::default() };
        layer
    };
    // Red is on the lower track but nearer the camera.
    let got = engine.draw(&scene(64, 64, vec![deep("red", "red", -50.0), deep("green", "green", 50.0)]));
    assert_eq!(got.at(32, 32), RED);
    // Swapping the tracks changes nothing: depth decides.
    let got = engine.draw(&scene(64, 64, vec![deep("green", "green", 50.0), deep("red", "red", -50.0)]));
    assert_eq!(got.at(32, 32), RED);
    // At the same depth the upper track wins, as with 2D layers.
    let got = engine.draw(&scene(64, 64, vec![deep("red", "red", 0.0), deep("green", "green", 0.0)]));
    assert_eq!(got.at(32, 32), GREEN);
}

#[test]
fn a_2d_layer_between_3d_layers_keeps_its_place_in_the_stack() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(4, 4, RED));
    engine.upload("green", &Picture::solid(4, 4, GREEN));
    engine.upload("blue", &Picture::solid(4, 4, BLUE));
    let deep = |id: &str, texture: &str, z: f64| {
        let mut layer = card(id, texture, [-20.0, -20.0, 40.0, 40.0]);
        layer.is_3d = true;
        layer.transform = TransformNode { position: [32.0, 32.0, z], ..Default::default() };
        layer
    };
    // Bottom to top: near red (3D), blue (2D), far green (3D).
    let layers = vec![deep("red", "red", -50.0), card("blue", "blue", [28.0, 28.0, 8.0, 8.0]), deep("green", "green", 50.0)];
    let got = engine.draw(&scene(64, 64, layers));
    // Green is farther than red but sits above the 2D layer, so it is drawn
    // last; where it does not reach, blue shows over red.
    assert_eq!(got.at(32, 32), GREEN);
    assert_eq!(got.at(13, 32), RED);
    let report = engine
        .renderer
        .render(&engine.ctx, &mut engine.pool, &scene(64, 64, vec![deep("a", "red", 0.0)]), RenderOptions::default())
        .unwrap();
    assert_eq!(report.runs, 1);
    assert!(report.default_camera);
}

#[test]
fn a_camera_layer_changes_the_view() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(4, 4, RED));
    let mut layer = card("a", "red", [-20.0, -20.0, 40.0, 40.0]);
    layer.is_3d = true;
    layer.transform = TransformNode { position: [160.0, 90.0, 0.0], ..Default::default() };
    let plain = engine.draw(&scene(320, 180, vec![layer.clone()]));

    // A camera pulled back to twice the standard distance: the layer shrinks.
    let mut camera = card("cam", "", [0.0; 4]);
    camera.content = Content::Camera(CameraNode::default());
    camera.transform = TransformNode { position: [160.0, 90.0, -888.9], ..Default::default() };
    let report_scene = scene(320, 180, vec![layer, camera]);
    let pulled_back = engine.draw(&report_scene);
    assert!((pulled_back.covered() as i64 - 20 * 20).abs() <= 40, "{}", pulled_back.covered());
    assert_eq!(plain.covered(), 40 * 40);
}

#[test]
fn half_scale_gives_a_frame_half_the_size_showing_the_same_picture() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(4, 4, RED));
    let s = scene(64, 40, vec![card("a", "red", [16.0, 8.0, 32.0, 16.0])]);
    let half = engine.draw_at(&s, 0.5);
    assert_eq!((half.width, half.height), (32, 20));
    assert_eq!(half.at(8, 4), RED);
    assert_eq!(half.at(23, 11), RED);
    assert_eq!(half.at(7, 4), CLEAR);
    assert_eq!(half.at(24, 11), CLEAR);
    let quarter = engine.draw_at(&s, 0.25);
    assert_eq!((quarter.width, quarter.height), (16, 10));
    // Nonsense scales fall back to something drawable instead of failing.
    assert_eq!(engine.draw_at(&s, f64::NAN).width, 64);
    assert_eq!(engine.draw_at(&s, 9.0).width, 64);
    assert_eq!(engine.draw_at(&s, 0.0).width, 1);
}

#[test]
fn a_frame_whose_width_is_not_a_round_number_reads_back_without_padding() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(1, 1, RED));
    let got = engine.draw(&scene(101, 37, vec![card("a", "red", [100.0, 36.0, 1.0, 1.0])]));
    assert_eq!(got.pixels.len(), 101 * 37 * 4);
    assert_eq!(got.at(100, 36), RED);
    assert_eq!(got.at(99, 36), CLEAR);
    assert_eq!(got.at(0, 36), CLEAR);
    assert_eq!(got.covered(), 1);
}

#[test]
fn a_layer_whose_picture_was_never_uploaded_is_left_out_and_reported() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(2, 2, RED));
    let s = scene(
        8,
        2,
        vec![card("a", "red", [0.0, 0.0, 2.0, 2.0]), card("b", "gone", [2.0, 0.0, 2.0, 2.0]), card("c", "gone", [4.0, 0.0, 2.0, 2.0])],
    );
    let report = engine.renderer.render(&engine.ctx, &mut engine.pool, &s, RenderOptions::default()).unwrap();
    assert_eq!(report.layers_drawn, 1);
    assert_eq!(report.missing_textures, ["gone"]);
    let got = Picture { width: 8, height: 2, pixels: engine.renderer.read(&engine.ctx).unwrap() };
    assert_eq!(got.at(0, 0), RED);
    assert_eq!(got.at(3, 0), CLEAR);
}

#[test]
fn an_empty_scene_is_a_clear_frame() {
    let Some(mut engine) = engine() else { return };
    let got = engine.draw(&scene(5, 3, vec![]));
    assert_eq!(got.pixels, vec![0; 5 * 3 * 4]);
}

#[test]
fn an_unchanged_picture_is_not_sent_twice() {
    let Some(mut engine) = engine() else { return };
    let picture = Picture::noise(32, 32, 9);
    assert_eq!(engine.upload("a", &picture), Upload::Sent);
    assert_eq!(engine.upload("a", &picture), Upload::Reused);
    assert!(engine.pool.contains("a", picture.hash()));
    assert!(!engine.pool.contains("a", picture.hash() ^ 1));
    assert!(!engine.pool.contains("b", picture.hash()));

    let changed = Picture::noise(32, 32, 10);
    assert_eq!(engine.upload("a", &changed), Upload::Sent);
    let resized = Picture::noise(16, 8, 10);
    assert_eq!(engine.upload("a", &resized), Upload::Sent);

    let stats = engine.pool.stats();
    assert_eq!((stats.textures, stats.uploads, stats.reuses), (1, 3, 1));
    assert_eq!(stats.used_bytes, 16 * 8 * 4);

    // The new pixels are what gets drawn.
    let got = engine.draw(&scene(16, 8, vec![card("l", "a", [0.0, 0.0, 16.0, 8.0])]));
    assert!(got.worst_difference(&resized) == 0);
}

#[test]
fn pictures_used_longest_ago_are_dropped_first_when_memory_runs_out() {
    let Some(mut engine) = engine() else { return };
    let one = 64 * 64 * 4; // bytes per picture
    engine.pool.set_budget(3 * one);
    let show = |engine: &mut Engine, keys: &[&str]| {
        let layers = keys.iter().map(|key| card(key, key, [0.0, 0.0, 64.0, 64.0])).collect();
        engine.draw(&scene(64, 64, layers));
    };
    for (index, key) in ["a", "b", "c"].into_iter().enumerate() {
        engine.upload(key, &Picture::noise(64, 64, index as u32));
    }
    show(&mut engine, &["a", "b", "c"]);
    // "a" is drawn again, so "b" becomes the one used longest ago.
    show(&mut engine, &["a"]);

    engine.upload("d", &Picture::noise(64, 64, 4));
    let stats = engine.pool.stats();
    assert_eq!((stats.textures, stats.evictions, stats.used_bytes), (3, 1, 3 * one));
    let report = engine
        .renderer
        .render(
            &engine.ctx,
            &mut engine.pool,
            &scene(64, 64, ["a", "b", "c", "d"].map(|key| card(key, key, [0.0, 0.0, 64.0, 64.0])).to_vec()),
            RenderOptions::default(),
        )
        .unwrap();
    assert_eq!(report.missing_textures, ["b"]);
}

#[test]
fn pictures_for_the_frame_being_prepared_are_never_dropped() {
    let Some(mut engine) = engine() else { return };
    let one = 64 * 64 * 4;
    engine.pool.set_budget(2 * one);
    // Three pictures for one frame, with room for two: all three must survive
    // until that frame has been drawn.
    for (index, key) in ["a", "b", "c"].into_iter().enumerate() {
        engine.upload(key, &Picture::noise(64, 64, index as u32));
    }
    assert_eq!(engine.pool.stats().textures, 3);
    let layers = ["a", "b", "c"].map(|key| card(key, key, [0.0, 0.0, 64.0, 64.0])).to_vec();
    let report = engine.renderer.render(&engine.ctx, &mut engine.pool, &scene(64, 64, layers), RenderOptions::default()).unwrap();
    assert!(report.missing_textures.is_empty());
    // Once the frame is done, the next upload brings the pool back under budget.
    engine.upload("d", &Picture::noise(64, 64, 4));
    let stats = engine.pool.stats();
    assert_eq!(stats.textures, 2);
    assert!(stats.used_bytes <= stats.budget_bytes);
    assert!(engine.pool.contains("d", Picture::noise(64, 64, 4).hash()));

    assert!(engine.pool.remove("d"));
    assert!(!engine.pool.remove("d"));
    engine.pool.clear();
    assert_eq!(engine.pool.stats().used_bytes, 0);
}

#[test]
fn bad_input_comes_back_as_an_error_not_a_crash() {
    let Some(mut engine) = engine() else { return };
    assert_eq!(engine.renderer.read(&engine.ctx), Err(GpuError::NoFrame));

    let short = engine.pool.upload(&engine.ctx, "a", 1, 4, 4, PixelFormat::Bgra8Premultiplied, &[0; 10]);
    assert_eq!(short, Err(GpuError::BadPixels { expected: 64, found: 10 }));
    let empty = engine.pool.upload(&engine.ctx, "a", 1, 0, 4, PixelFormat::Bgra8Premultiplied, &[]);
    assert!(matches!(empty, Err(GpuError::TooLarge { .. })));
    let huge = engine.pool.upload(&engine.ctx, "a", 1, 1 << 20, 1, PixelFormat::Bgra8Premultiplied, &[]);
    assert!(matches!(huge, Err(GpuError::TooLarge { .. })));

    let mut looped = scene(4, 4, vec![card("a", "x", [0.0; 4])]);
    looped.layers[0].parent_id = Some("a".into());
    let result = engine.renderer.render(&engine.ctx, &mut engine.pool, &looped, RenderOptions::default());
    assert_eq!(result, Err(GpuError::Scene(SceneError::ParentCycle { layer: "a".into() })));

    engine.draw(&scene(4, 4, vec![]));
    let mut wrong_size = vec![0; 7];
    assert_eq!(
        engine.renderer.read_into(&engine.ctx, &mut wrong_size),
        Err(GpuError::BadPixels { expected: 64, found: 7 })
    );
    assert!(engine.ctx.take_driver_errors().is_empty());
}

#[test]
fn a_degenerate_layer_draws_nothing_and_breaks_nothing() {
    let Some(mut engine) = engine() else { return };
    engine.upload("red", &Picture::solid(2, 2, RED));
    let mut flat = card("zero-size", "red", [4.0, 4.0, 0.0, 0.0]);
    flat.is_3d = true;
    let mut collapsed = card("collapsed", "red", [0.0, 0.0, 8.0, 8.0]);
    collapsed.transform = TransformNode { scale: [0.0, 0.0, 0.0], ..Default::default() };
    let mut edge_on = card("edge-on", "red", [-4.0, -4.0, 8.0, 8.0]);
    edge_on.is_3d = true;
    edge_on.transform = TransformNode { position: [4.0, 4.0, 0.0], rotation: [0.0, 90.0, 0.0], ..Default::default() };
    let mut behind = card("behind", "red", [0.0, 0.0, 8.0, 8.0]);
    behind.is_3d = true;
    behind.transform = TransformNode { position: [0.0, 0.0, -1.0e7], ..Default::default() };
    let got = engine.draw(&scene(8, 8, vec![flat, collapsed, edge_on, behind]));
    assert_eq!(got.covered(), 0);
    assert!(engine.ctx.take_driver_errors().is_empty());
}
