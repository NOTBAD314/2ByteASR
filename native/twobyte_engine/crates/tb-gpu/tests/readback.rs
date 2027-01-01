//! Exercises real asynchronous copies, including non-aligned rows and
//! frame replacement while older maps are outstanding.

use tb_gpu::readback::ReadbackRing;
use tb_gpu::{ContextOptions, GpuContext, GpuError, Renderer, TexturePool};
use tb_scene::CompScene;

fn context() -> Option<GpuContext> {
    match GpuContext::new(ContextOptions::default()) {
        Ok(ctx) => Some(ctx),
        Err(error) if std::env::var_os("TB_GPU_TESTS_REQUIRED").is_none() => {
            eprintln!("skipped: {error}");
            None
        }
        Err(error) => panic!("a graphics adapter is required: {error}"),
    }
}

fn draw(ctx: &GpuContext, renderer: &mut Renderer, width: u32, height: u32, bgra: [u8; 4]) {
    let mut scene = CompScene::new(width, height);
    let [b, g, r, a] = bgra;
    scene.background = [r, g, b, a].map(|v| f32::from(v) / 255.0);
    renderer.render(ctx, &mut TexturePool::new(0), &scene, Default::default()).unwrap();
}

#[test]
fn full_ring_preserves_both_copies_and_drains_across_resize() {
    let Some(ctx) = context() else { return };
    eprintln!("readback on {:?}", ctx.summary());
    let mut renderer = Renderer::new(&ctx);
    let mut ring = ReadbackRing::default();
    assert_eq!(ring.enqueue(&ctx, &renderer, 0), Err(GpuError::NoFrame));
    assert_eq!(ring.pop(&ctx).unwrap(), None);

    let red = [0, 0, 255, 255];
    let green = [0, 127, 0, 127];
    let blue = [255, 0, 0, 255];
    draw(&ctx, &mut renderer, 65, 3, red);
    ring.enqueue(&ctx, &renderer, 100).unwrap();
    draw(&ctx, &mut renderer, 65, 3, green);
    ring.enqueue(&ctx, &renderer, 18).unwrap();
    draw(&ctx, &mut renderer, 128, 4, blue);
    assert_eq!(ring.enqueue(&ctx, &renderer, 29), Err(GpuError::ReadbackFull));
    assert_eq!(ring.len(), 2);
    assert_eq!(ring.pop(&ctx).unwrap(), Some((100, red.repeat(65 * 3))));
    ring.enqueue(&ctx, &renderer, 29).unwrap();
    let mut out = Vec::with_capacity(128 * 4 * 4);
    let allocation = out.as_ptr();
    assert_eq!(ring.pop_into(&ctx, &mut out).unwrap(), Some(18));
    assert_eq!(out, green.repeat(65 * 3));
    assert_eq!(ring.pop_into(&ctx, &mut out).unwrap(), Some(29));
    assert_eq!(out, blue.repeat(128 * 4));
    assert_eq!(out.as_ptr(), allocation);
    assert_eq!(ring.pop_into(&ctx, &mut out).unwrap(), None);
    assert!(ring.is_empty());
    assert!(ctx.take_driver_errors().is_empty());
}

#[test]
fn rolling_copies_do_not_leak_pixels_or_wait_on_drop() {
    let Some(ctx) = context() else { return };
    let mut renderer = Renderer::new(&ctx);
    let mut ring = ReadbackRing::default();
    let color = |i: u8| [i, 57, 255 - i, 255];
    for i in 0..12_u8 {
        draw(&ctx, &mut renderer, 17, 7, color(i));
        ring.enqueue(&ctx, &renderer, i as u64).unwrap();
        if i > 0 {
            assert_eq!(ring.pop(&ctx).unwrap(), Some((u64::from(i - 1), color(i - 1).repeat(17 * 7))));
        }
    }
    drop(ring);
    draw(&ctx, &mut renderer, 17, 7, color(12));
    assert_eq!(renderer.read(&ctx).unwrap(), color(12).repeat(17 * 7));
    assert!(ctx.take_driver_errors().is_empty());
}

#[test]
fn foreign_context_never_submits_or_consumes_work() {
    let (Some(ctx), Some(other)) = (context(), context()) else { return };
    let mut renderer = Renderer::new(&ctx);
    let mut ring = ReadbackRing::default();
    let color = [1, 2, 3, 255];
    draw(&ctx, &mut renderer, 1, 1, color);
    assert!(matches!(ring.enqueue(&other, &renderer, 5), Err(GpuError::Device(_))));
    assert!(ring.is_empty());
    ring.enqueue(&ctx, &renderer, 6).unwrap();
    assert!(matches!(ring.pop(&other), Err(GpuError::Device(_))));
    assert_eq!(ring.pop(&ctx).unwrap(), Some((6, color.to_vec())));
    assert!(ctx.take_driver_errors().is_empty());
    assert!(other.take_driver_errors().is_empty());
}
