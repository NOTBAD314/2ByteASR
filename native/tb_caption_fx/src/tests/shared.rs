//! Diagnostic readback belongs to these tests only. The runtime records the
//! background and captions in one encoder and is sole owner of submission.
use super::*;
use wgpu::{TextureFormat as F, TextureUsages as U};

fn device() -> Context {
    let mut descriptor = wgpu::InstanceDescriptor::new_without_display_handle();
    descriptor.backends = if cfg!(windows) {
        wgpu::Backends::DX12
    } else {
        wgpu::Backends::PRIMARY
    };
    let adapter = pollster::block_on(wgpu::Instance::new(descriptor).request_adapter(
        &wgpu::RequestAdapterOptions {
            power_preference: wgpu::PowerPreference::HighPerformance,
            ..Default::default()
        },
    ))
    .unwrap();
    println!("shared overlay adapter {:?}", adapter.get_info());
    let (device, queue) = pollster::block_on(adapter.request_device(&Default::default())).unwrap();
    Context::shared(&device, &queue)
}

fn frame(
    ctx: &Context,
    r: &mut Renderer,
    target: &wgpu::Texture,
    us: i64,
    visible: bool,
) -> Vec<u8> {
    let view = target.create_view(&Default::default());
    let mut encoder = ctx.device.create_command_encoder(&Default::default());
    let background = if target.width() == 3840 {
        wgpu::Color {
            r: 0.055,
            g: 0.085,
            b: 0.145,
            a: 1.,
        }
    } else {
        wgpu::Color::BLUE
    };
    drop(encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
        color_attachments: &[Some(wgpu::RenderPassColorAttachment {
            view: &view,
            depth_slice: None,
            resolve_target: None,
            ops: wgpu::Operations {
                load: wgpu::LoadOp::Clear(background),
                store: wgpu::StoreOp::Store,
            },
        })],
        ..Default::default()
    }));
    assert_eq!(r.record_overlay(&mut encoder, us, &view).unwrap(), visible);
    assert!(r.gpu.as_ref().unwrap().output.is_none());
    assert_eq!(r.queued(), 0);
    let row = target.width() * 4;
    let pitch = row.next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
    let buffer = ctx.device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("test-only overlay diagnostic"),
        size: u64::from(pitch) * u64::from(target.height()),
        usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
        mapped_at_creation: false,
    });
    encoder.copy_texture_to_buffer(
        target.as_image_copy(),
        wgpu::TexelCopyBufferInfo {
            buffer: &buffer,
            layout: wgpu::TexelCopyBufferLayout {
                offset: 0,
                bytes_per_row: Some(pitch),
                rows_per_image: None,
            },
        },
        target.size(),
    );
    let index = ctx.queue.submit([encoder.finish()]).unwrap();
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    buffer
        .slice(..)
        .map_async(wgpu::MapMode::Read, move |r| tx.send(r).unwrap());
    ctx.wait(index).unwrap();
    rx.recv_timeout(POLL_LIMIT).unwrap().unwrap();
    let mapped = buffer.slice(..).get_mapped_range().unwrap();
    let mut pixels = Vec::with_capacity((row * target.height()) as usize);
    for line in mapped.chunks_exact(pitch as usize) {
        pixels.extend_from_slice(&line[..row as usize]);
    }
    drop(mapped);
    buffer.unmap();
    pixels
}

#[test]
fn overlay_loads_video_and_leaves_gaps_clear_in_both_orders() {
    let ctx = device();
    let mut r = CaptionRenderer::from_shared_device(
        Scene::from_json(&sample().to_string()).unwrap(),
        &sources(),
        &ctx.device,
        &ctx.queue,
    )
    .unwrap();
    let mut encoder = ctx.device.create_command_encoder(&Default::default());
    let wrong = ctx.texture("wrong size", 2, 2, F::Rgba8Unorm, U::RENDER_ATTACHMENT);
    assert!(
        r.record_overlay(
            &mut encoder,
            500000,
            &wrong.create_view(&Default::default())
        )
        .is_err()
    );
    assert_eq!(r.uploads(), 0);
    let mut first = None;
    for format in [F::Bgra8Unorm, F::Rgba8Unorm] {
        let target = ctx.texture(
            "compositor",
            642,
            360,
            format,
            U::RENDER_ATTACHMENT | U::COPY_SRC,
        );
        let blue = [0, 0, 255, 255];
        let mut visible = frame(&ctx, &mut r, &target, 500000, true);
        if format == F::Bgra8Unorm {
            for pixel in visible.as_chunks_mut::<4>().0 {
                pixel.swap(0, 2);
            }
        }
        assert_eq!(visible[..4], blue);
        assert!(visible.as_chunks::<4>().0.contains(&[255, 0, 0, 255]));
        assert!(visible.as_chunks::<4>().0.iter().all(|p| p[3] == 255));
        if let Some(prior) = first.as_ref() {
            assert!(prior == &visible);
        }
        first = Some(visible);
        let uploads = r.uploads();
        for us in [900000, 99999] {
            assert!(
                frame(&ctx, &mut r, &target, us, false)
                    .as_chunks::<4>()
                    .0
                    .iter()
                    .all(|p| *p
                        == if format == F::Bgra8Unorm {
                            [255, 0, 0, 255]
                        } else {
                            blue
                        })
            );
        }
        assert_eq!(uploads, r.uploads());
    }
}

#[cfg(windows)]
#[test]
fn mixed_color_4k_preview_and_export_use_identical_dx12_composition() {
    let mut input = sample();
    input["width"] = json!(3840);
    input["height"] = json!(2160);
    let c = &mut input["cues"][0];
    let text = "雪山 繁體与简体 日本語 한글 😀👩🏽‍💻🇨🇳❤️👍🏽\nABC אב12גד مرحبا 👨‍👩‍👧‍👦 🏳️‍🌈";
    c["text"] = json!(text);
    c["position"] = json!([1920, 1400]);
    c["runs"][0]["end"] = json!(text.chars().count());
    c["runs"][0]["size"] = json!(118);
    c["line_height"] = json!(190);
    c["max_width"] = json!(3400);
    c["layers"][0]["paint"]["colors"] = json!([[120, 60, 225, 185]]);
    c["layers"][0]["blur"] = json!(28.);
    let mut shadow = c["layers"][0].clone();
    shadow["kind"] = json!("shadow");
    shadow["paint"]["colors"] = json!([[0, 0, 0, 190]]);
    shadow["blur"] = json!(8.);
    shadow["offset"] = json!([7., 9.]);
    c["layers"].as_array_mut().unwrap().push(shadow);
    let mut files = sources();
    let dir = std::path::PathBuf::from(std::env::var_os("WINDIR").unwrap()).join("Fonts");
    if !dir.join("seguiemj.ttf").exists() {
        return;
    }
    files.push(dir.join("seguiemj.ttf").to_string_lossy().into_owned());
    files.push(dir.join("arial.ttf").to_string_lossy().into_owned());
    let new_session = || {
        let ctx = device();
        let r = Renderer::from_shared_device(
            Scene::from_json(&input.to_string()).unwrap(),
            &files,
            &ctx.device,
            &ctx.queue,
        )
        .unwrap();
        let dst = ctx.texture(
            "W8 frame",
            3840,
            2160,
            F::Bgra8Unorm,
            U::RENDER_ATTACHMENT | U::COPY_SRC,
        );
        (ctx, r, dst)
    };
    let (p, mut preview, pt) = new_session();
    let (e, mut export, et) = new_session();
    assert_ne!(p.device, e.device);
    let evidence = std::env::var_os("TB_CAPTION_TEST_OUTPUT").map(std::path::PathBuf::from);
    let mut bytes = 0u64;
    let mut first = None;
    let mut n = 0;
    for i in 0..48 {
        if evidence.is_none() && i != 0 && i != 24 && i != 47 {
            continue;
        }
        let time = 100000 + preview.scene().frame_time_us(i).unwrap();
        let a = frame(&p, &mut preview, &pt, time, true);
        let b = frame(&e, &mut export, &et, time, true);
        assert!(
            a == b,
            "frame {i}, differing bytes: {}",
            a.iter().zip(&b).filter(|(x, y)| x != y).count()
        );
        bytes += a.len() as u64;
        n += 1;
        if i == 24 {
            // Dark background, white text and violet shadows cannot create
            // saturated yellow. Require actual colored emoji pixels.
            let yellow = a
                .as_chunks::<4>()
                .0
                .iter()
                .filter(|&&[b, g, r, _]| r > 220 && g > 150 && b < 95)
                .count();
            assert!(yellow > 1000, "missing color pixels: {yellow}");
            println!("saturated yellow pixels {yellow}");
            if let Some(dir) = &evidence {
                let mut pixels = a.clone();
                for p in pixels.as_chunks_mut::<4>().0 {
                    p.swap(0, 2);
                }
                let pixmap = tiny_skia::Pixmap::from_vec(
                    pixels,
                    tiny_skia::IntSize::from_wh(3840, 2160).unwrap(),
                )
                .unwrap();
                pixmap.save_png(dir.join("mixed-dx12.png")).unwrap();
                std::fs::write(dir.join("mixed-scene.json"), input.to_string()).unwrap();
            }
        }
        if i == 0 {
            first = Some(a);
        } else if i == 47 {
            assert!(first.as_ref().unwrap() != &a);
        }
    }
    assert!(preview.gpu.as_ref().unwrap().atlas.colors.is_some());
    println!(
        "4K60 independent DX12 sessions: {n} frames, {bytes} bytes, zero differing bytes, {} glyph admissions",
        preview.uploads()
    );
}

#[cfg(windows)]
#[test]
fn shared_overlay_rejects_another_session_before_writing_its_atlas() {
    let a = device();
    let b = device();
    let scene = || Scene::from_json(&sample().to_string()).unwrap();
    assert!(CaptionRenderer::from_shared_device(scene(), &sources(), &a.device, &b.queue).is_err());
    let mut r =
        CaptionRenderer::from_shared_device(scene(), &sources(), &a.device, &a.queue).unwrap();
    let target =
        |ctx: &Context| ctx.texture("same size", 642, 360, F::Bgra8Unorm, U::RENDER_ATTACHMENT);
    let mut cmd = a.device.create_command_encoder(&Default::default());
    assert!(
        r.record_overlay(
            &mut cmd,
            500000,
            &target(&b).create_view(&Default::default())
        )
        .is_err()
    );
    let mut cmd = b.device.create_command_encoder(&Default::default());
    assert!(
        r.record_overlay(
            &mut cmd,
            500000,
            &target(&a).create_view(&Default::default())
        )
        .is_err()
    );
    assert_eq!(r.uploads(), 0);
}
