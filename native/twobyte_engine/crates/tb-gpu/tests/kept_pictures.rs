//! When may a picture that is already on the graphics card be shown instead of the one asked for?
//! Wrong once, and the viewer shows an earlier frame. Like `render.rs`, these need an adapter
//! (the software one will do) and say so when there is none.

use tb_gpu::{ContextOptions, GpuContext, GpuError, PixelFormat, TexturePool, Upload};

const BGRA: PixelFormat = PixelFormat::Bgra8Premultiplied;
const RGBA: PixelFormat = PixelFormat::Rgba8Premultiplied;

fn context() -> Option<GpuContext> {
    let ctx = GpuContext::new(ContextOptions::default())
        .or_else(|_| GpuContext::new(ContextOptions { force_software: true, ..Default::default() }));
    match ctx {
        Ok(ctx) => Some(ctx),
        Err(error) if std::env::var_os("TB_GPU_TESTS_REQUIRED").is_some() => panic!("a graphics adapter is required: {error}"),
        Err(error) => {
            eprintln!("skipped: {error}");
            None
        }
    }
}

fn send(ctx: &GpuContext, pool: &mut TexturePool, key: &str, hash: u64, size: (u32, u32), format: PixelFormat) -> Upload {
    let pixels = vec![hash as u8; (size.0 * size.1 * 4) as usize];
    pool.upload(ctx, key, hash, size.0, size.1, format, &pixels).unwrap()
}

#[test]
fn only_the_very_same_picture_is_shown_again() {
    let Some(ctx) = context() else { return };
    let mut pool = TexturePool::new(1 << 20);
    send(&ctx, &mut pool, "video", 7, (8, 4), BGRA);
    assert!(pool.reuse("video", 7, 8, 4, BGRA, 8 * 4 * 4));
    for (what, key, hash, width, height, format, bytes) in [
        ("another layer", "caption", 7, 8, 4, BGRA, 128),
        ("the next frame", "video", 8, 8, 4, BGRA, 128),
        ("another width", "video", 7, 4, 4, BGRA, 64),
        ("another width, same bytes", "video", 7, 16, 4, BGRA, 128),
        ("another height", "video", 7, 8, 8, BGRA, 256),
        ("another height, same bytes", "video", 7, 8, 2, BGRA, 128),
        ("turned on its side", "video", 7, 4, 8, BGRA, 128),
        ("red and blue swapped", "video", 7, 8, 4, RGBA, 128),
        ("a buffer cut short", "video", 7, 8, 4, BGRA, 127),
        ("a longer buffer", "video", 7, 8, 4, BGRA, 129),
    ] {
        assert!(!pool.reuse(key, hash, width, height, format, bytes), "{what}");
    }
    assert_eq!((pool.stats().uploads, pool.stats().reuses), (1, 1));
}

#[test]
fn sending_the_same_picture_again_costs_nothing_and_a_changed_one_replaces_it() {
    let Some(ctx) = context() else { return };
    let mut pool = TexturePool::new(1 << 20);
    assert_eq!(send(&ctx, &mut pool, "video", 1, (8, 4), BGRA), Upload::Sent);
    assert_eq!(send(&ctx, &mut pool, "video", 1, (8, 4), BGRA), Upload::Reused);
    for (hash, size, format) in [(2, (8, 4), BGRA), (2, (4, 8), BGRA), (2, (4, 8), RGBA), (2, (4, 4), RGBA)] {
        assert_eq!(send(&ctx, &mut pool, "video", hash, size, format), Upload::Sent, "{hash} {size:?}");
        assert!(pool.reuse("video", hash, size.0, size.1, format, (size.0 * size.1 * 4) as usize));
        assert_eq!(pool.stats().used_bytes, u64::from(size.0 * size.1 * 4), "the replaced picture is not counted any more");
    }
    assert!(!pool.contains("video", 1) && pool.contains("video", 2));
    send(&ctx, &mut pool, "caption", 3, (2, 2), BGRA);
    assert!(pool.remove("video") && !pool.remove("video"));
    assert_eq!((pool.stats().textures, pool.stats().used_bytes), (1, 16), "what was dropped frees its memory");
}

#[test]
fn a_picture_shown_without_sending_it_counts_as_used() {
    let Some(ctx) = context() else { return };
    // Room for two pictures of 64 bytes. "still" is older but shown again; "gone" is not.
    let mut pool = TexturePool::new(128);
    send(&ctx, &mut pool, "still", 1, (4, 4), BGRA);
    send(&ctx, &mut pool, "gone", 2, (4, 4), BGRA);
    let scene = tb_scene::CompScene::new(4, 4);
    let mut renderer = tb_gpu::Renderer::new(&ctx);
    renderer.render(&ctx, &mut pool, &scene, tb_gpu::RenderOptions { scale: 1.0 }).unwrap();
    assert!(pool.reuse("still", 1, 4, 4, BGRA, 64));
    send(&ctx, &mut pool, "new", 3, (4, 4), BGRA);
    assert!(pool.contains("still", 1) && pool.contains("new", 3) && !pool.contains("gone", 2));
    assert_eq!((pool.stats().textures, pool.stats().used_bytes, pool.stats().evictions), (2, 128, 1));
}

#[test]
fn a_picture_may_be_as_large_as_the_device_allows_and_no_larger() {
    let Some(ctx) = context() else { return };
    let mut pool = TexturePool::new(1 << 30);
    let side = ctx.max_texture_side();
    for (width, height) in [(side, 1), (1, side)] {
        assert_eq!(send(&ctx, &mut pool, "edge", 1, (width, height), BGRA), Upload::Sent);
    }
    for (width, height) in [(side + 1, 1), (1, side + 1), (0, 1), (1, 0)] {
        let pixels = vec![0; (width * height * 4) as usize];
        let error = pool.upload(&ctx, "too large", 1, width, height, BGRA, &pixels).unwrap_err();
        assert!(matches!(error, GpuError::TooLarge { .. }), "{width} x {height}: {error}");
        let message = error.to_string();
        assert!(message.contains(&width.to_string()) && message.contains(&side.to_string()), "{message}");
    }
    assert!(!pool.contains("too large", 1));
    assert!(ctx.take_driver_errors().is_empty());
}

#[test]
fn the_adapter_in_use_is_among_those_offered() {
    let Some(ctx) = context() else { return };
    let offered = GpuContext::available_adapters();
    assert!(offered.iter().any(|adapter| adapter.name == ctx.summary().name), "{:?}", ctx.summary());
    let part = ctx.summary().name.chars().take(6).collect::<String>().to_uppercase();
    let wanted = GpuContext::new(ContextOptions { adapter_name: Some(part), ..Default::default() }).unwrap();
    assert_eq!(wanted.summary().name, ctx.summary().name);
}
