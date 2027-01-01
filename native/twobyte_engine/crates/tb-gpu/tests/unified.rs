use tb_gpu::{ContextOptions, GpuContext, GpuError, PixelFormat, Renderer, TexturePool, readback::ReadbackRing};
use tb_scene::{Crop, RenderFrameIR};

fn frame() -> RenderFrameIR {
    RenderFrameIR::from_json(
        r#"{
        "version":1,
        "color":{"matrix":"bt709","range":"limited","chroma_location":"left","transfer":"srgb"},
        "scene":{"ir_version":1, "width":16,"height":8,"layers":[
            {"id":"a","content":{"kind":"card","texture":"a","rect":[0,0,16,8]}}
        ]},
        "inputs":[{"layer_id":"a","kind":"video","source_us":1000,"grade":{},"masks":[],"deferred":[],
            "color":{"matrix":"bt709","range":"limited","chroma_location":"left","transfer":"srgb"},
            "transition":{"opacity":1,"scale":[1,1],"offset":[0,0],"blur":[0,0],"zoom_blur":0}
        }]
    }"#,
    )
    .unwrap()
}

fn device() -> Option<GpuContext> {
    let software = std::env::var("TWOBYTEASR_COMPOSITOR").as_deref() == Ok("software");
    match GpuContext::new(ContextOptions {
        force_software: software,
        ..Default::default()
    }) {
        Ok(ctx) => Some(ctx),
        Err(error) if std::env::var_os("TB_GPU_TESTS_REQUIRED").is_none() => {
            eprintln!("skipped: {error}");
            None
        }
        Err(error) => panic!("adapter required: {error}"),
    }
}

fn upload(ctx: &GpuContext, pool: &mut TexturePool, key: &str, rgba: [u8; 4]) {
    pool.upload(
        ctx,
        key,
        1,
        16,
        8,
        PixelFormat::Rgba8Premultiplied,
        &rgba.repeat(16 * 8),
    )
    .unwrap();
}

#[test]
fn crop_before_sampling_grade_and_premultiplied_caption() {
    let Some(ctx) = device() else { return };
    let mut pool = TexturePool::new(1 << 20);
    let mut renderer = Renderer::new(&ctx);
    let mut frame = frame();
    frame.inputs[0].crop = Some(Crop {
        bounds: [0.25, 0., 1., 1.],
        feather: 0.5,
    });
    frame.inputs[0].grade.exposure = 1.;
    assert_eq!(renderer.render_frame(&ctx, &mut pool, &frame), Err(GpuError::NoFrame));
    upload(&ctx, &mut pool, "a", [60, 40, 20, 255]);
    renderer.render_frame(&ctx, &mut pool, &frame).unwrap();
    let first = renderer.read(&ctx).unwrap();
    assert_eq!(&first[..16], &[0; 16]);
    assert_eq!(&first[24..28], &[40, 80, 120, 255]);
    // Width of the feather is 2 px. smoothstep(.25) and smoothstep(.75).
    assert_eq!((first[19], first[23]), (40, 215));

    let mut card = frame.scene.layers[0].clone();
    card.id = "text".into();
    let tb_scene::Content::Card(content) = &mut card.content else {
        unreachable!()
    };
    content.texture = "text".into();
    let mut text = frame.inputs[0].clone();
    text.layer_id = card.id.clone();
    text.kind = tb_scene::PictureKind::Caption;
    text.grade = Default::default();
    text.crop = None;
    frame.scene.layers.push(card);
    frame.inputs.push(text);
    upload(&ctx, &mut pool, "text", [100, 0, 0, 128]);
    renderer.render_frame(&ctx, &mut pool, &frame).unwrap();
    let second = renderer.read(&ctx).unwrap();
    assert_eq!(&second[..4], &[0, 0, 100, 128]);
    assert_eq!(&second[24..28], &[20, 40, 160, 255]);
    frame.inputs[0].deferred.push("unknown".into());
    assert!(renderer.render_frame(&ctx, &mut pool, &frame).is_err());
}

#[test]
fn moving_edges_blur_and_stream_in_submission_order() {
    let Some(ctx) = device() else { return };
    let mut pool = TexturePool::new(1 << 20);
    let mut renderer = Renderer::new(&ctx);
    let mut frame = frame();
    let mut ring = ReadbackRing::default();
    upload(&ctx, &mut pool, "a", [10, 100, 240, 255]);
    frame.scene.layers[0].transform.position[0] = 4.;
    frame.inputs[0].transition.blur = [0.5, 0.];
    renderer.render_frame(&ctx, &mut pool, &frame).unwrap();
    ring.enqueue(&ctx, &renderer, 12).unwrap();
    frame.inputs[0].transition.blur = [0., 0.];
    frame.inputs[0].transition.zoom_blur = 0.5;
    renderer.render_frame(&ctx, &mut pool, &frame).unwrap();
    ring.enqueue(&ctx, &renderer, 13).unwrap();
    let (id, push) = ring.pop(&ctx).unwrap().unwrap();
    assert_eq!(id, 12);
    let (id, zoom) = ring.pop(&ctx).unwrap().unwrap();
    assert_eq!(id, 13);
    assert!(push[3] > 0 && push[3] < push[19] && push[19] < 255);
    assert!(zoom[3] < zoom[11] && zoom[11] < zoom[19]);
    assert_eq!(&zoom[40..44], &[240, 100, 10, 255]);
    assert!(ring.is_empty());
}

#[test]
fn leased_array_slice_matches_nv12_crop_and_grade() {
    use tb_gpu::yuv::{PlaneViews, YuvConverter, YuvLayout};
    use tb_scene::{ChromaLocation, Matrix, Range};
    let mut options = wgpu::InstanceDescriptor::new_without_display_handle();
    if cfg!(windows) {
        options.backends = wgpu::Backends::DX12;
    }
    let instance = wgpu::Instance::new(options);
    let Ok(adapter) = pollster::block_on(instance.request_adapter(&Default::default())) else {
        assert!(std::env::var_os("TB_GPU_TESTS_REQUIRED").is_none());
        return;
    };
    let (device, queue) = pollster::block_on(adapter.request_device(&Default::default())).unwrap();
    let fault = std::sync::Arc::new(std::sync::OnceLock::new());
    let ctx = GpuContext::from_shared_device(&instance, &adapter, &device, &queue, fault.clone()).unwrap();
    let mut pool = TexturePool::new(1 << 20);
    let mut r = Renderer::new(&ctx);
    let mut yuv = YuvConverter::new(&ctx).unwrap();
    let mut f = frame();
    f.inputs[0].crop = Some(Crop {
        bounds: [0.125, 0., 0.875, 1.],
        feather: 0.5,
    });
    f.inputs[0].grade.contrast = 0.12;
    let plane = |fmt, w, h, src: &[u8]| {
        let size = wgpu::Extent3d {
            width: w,
            height: h,
            depth_or_array_layers: 2,
        };
        let texture = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("padded, two-layer fixture"),
            size,
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: fmt,
            usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        let mut dst = texture.as_image_copy();
        dst.origin.z = 1;
        queue.write_texture(
            dst,
            src,
            wgpu::TexelCopyBufferLayout {
                offset: 0,
                bytes_per_row: Some(16),
                rows_per_image: Some(h / 2),
            },
            wgpu::Extent3d {
                width: w / 2,
                height: h / 2,
                depth_or_array_layers: 1,
            },
        );
        texture.create_view(&wgpu::TextureViewDescriptor {
            dimension: Some(wgpu::TextureViewDimension::D2Array),
            base_array_layer: 1,
            array_layer_count: Some(1),
            ..Default::default()
        })
    };
    let luma: Vec<u8> = (0..128).map(|i| 32 + i).collect();
    let chroma: Vec<u8> = (0..64).map(|i| 64 + 2 * i).collect();
    let y = plane(wgpu::TextureFormat::R8Unorm, 32, 16, &luma);
    let uv = plane(wgpu::TextureFormat::Rg8Unorm, 16, 8, &chroma);
    let packed = [luma, chroma].concat();
    let mut worst_global = 0;
    for contrast in [0.0, 0.12] {
        f.inputs[0].grade.contrast = contrast;
        for matrix in [Matrix::Bt601, Matrix::Bt709] {
            for range in [Range::Full, Range::Limited] {
                for loc in [ChromaLocation::Left, ChromaLocation::Center, ChromaLocation::TopLeft] {
                    let spec = tb_scene::ColorSpec {
                        matrix,
                        range,
                        chroma_location: loc,
                        ..f.color
                    };
                    f.inputs[0].color = spec;
                    yuv.upload(&ctx, &mut pool, "a", 7, 16, 8, YuvLayout::Nv12, spec, &packed)
                        .unwrap();
                    r.render_frame(&ctx, &mut pool, &f).unwrap();
                    let expected = r.read(&ctx).unwrap();
                    let mut cmd = device.create_command_encoder(&Default::default());
                    let views = PlaneViews {
                        layer_id: "a",
                        visible: (16, 8),
                        coded: (32, 16),
                        y: &y,
                        uv: &uv,
                    };
                    r.record_frame(&ctx, &mut pool, &f, &[views], &mut cmd).unwrap();
                    queue.submit([cmd.finish()]).unwrap();
                    let actual = r.read(&ctx).unwrap();
                    let worst = actual.iter().zip(&expected).map(|(a, b)| a.abs_diff(*b)).max().unwrap();
                    eprintln!(
                        "{spec:?} max={worst} examples={:?}",
                        actual
                            .iter()
                            .zip(&expected)
                            .enumerate()
                            .filter(|(_, (a, b))| a.abs_diff(**b) > 1)
                            .take(6)
                            .collect::<Vec<_>>()
                    );
                    worst_global = worst_global.max(worst);
                }
            }
        }
    }
    assert!(worst_global <= 1, "max error {worst_global}");
    // A three-code neutral lifted six stops must be evaluated on the
    // original W8 code grid: round(3 * 255 / 219) * 64, not 224.
    let y = plane(wgpu::TextureFormat::R8Unorm, 32, 16, &[19; 128]);
    let uv = plane(wgpu::TextureFormat::Rg8Unorm, 16, 8, &[128; 64]);
    f.inputs[0].grade = tb_scene::BasicGrade {
        exposure: 6.0,
        ..Default::default()
    };
    f.inputs[0].crop = None;
    f.inputs[0].color = f.color;
    let views = PlaneViews {
        layer_id: "a",
        visible: (16, 8),
        coded: (32, 16),
        y: &y,
        uv: &uv,
    };
    let mut cmd = device.create_command_encoder(&Default::default());
    r.record_frame(&ctx, &mut pool, &f, &[views], &mut cmd).unwrap();
    queue.submit([cmd.finish()]).unwrap();
    let bright = r.read(&ctx).unwrap();
    assert_eq!(&bright[..4], &[192, 192, 192, 255]);
    let mut converter = YuvConverter::new(&ctx).unwrap();
    converter
        .upload(
            &ctx,
            &mut pool,
            "a",
            8,
            16,
            8,
            YuvLayout::Nv12,
            f.color,
            &[[19; 128].as_slice(), [128; 64].as_slice()].concat(),
        )
        .unwrap();
    r.render_frame(&ctx, &mut pool, &f).unwrap();
    assert_eq!(bright, r.read(&ctx).unwrap());
    // Exercise the lazily-created backdrop and motion variants on real
    // arrays too. The input is already 192 grey on both paths.
    for (mode, blur) in [
        (tb_scene::BlendMode::Multiply, 0.),
        (tb_scene::BlendMode::Normal, 0.5),
        (tb_scene::BlendMode::Overlay, 0.5),
    ] {
        f.scene.layers[0].blend = mode;
        f.scene.background = [0.25, 0.5, 0.75, 1.];
        f.inputs[0].transition.blur = [blur, 0.];
        r.render_frame(&ctx, &mut pool, &f).unwrap();
        let rgb = r.read(&ctx).unwrap();
        let views = PlaneViews {
            layer_id: "a",
            visible: (16, 8),
            coded: (32, 16),
            y: &y,
            uv: &uv,
        };
        let mut cmd = device.create_command_encoder(&Default::default());
        r.record_frame(&ctx, &mut pool, &f, &[views], &mut cmd).unwrap();
        queue.submit([cmd.finish()]).unwrap();
        let direct = r.read(&ctx).unwrap();
        assert!(
            direct.iter().zip(rgb).all(|(a, b)| a.abs_diff(b) <= 1),
            "{mode:?} {blur}"
        );
    }
    fault.set("external device lost".into()).unwrap();
    assert!(r.render_frame(&ctx, &mut pool, &f).is_err());
}

#[test]
fn only_copy_blended_coverage_and_clip_outside_the_canvas() {
    let Some(ctx) = device() else {
        return;
    };
    let mut pool = TexturePool::new(4096);
    let mut r = Renderer::new(&ctx);
    let mut f = frame();
    upload(&ctx, &mut pool, "a", [128, 255, 128, 255]);
    f.scene.width = 256;
    f.scene.height = 144;
    f.scene.background = [128. / 255., 128. / 255., 128. / 255., 1.];
    f.scene.layers[0].blend = tb_scene::BlendMode::Multiply;
    f.scene.layers[0].transform.position = [100., 80., 0.];
    let report = r.render_frame(&ctx, &mut pool, &f).unwrap();
    assert!((128..=220).contains(&report.backdrop_pixels));
    let data = r.read(&ctx).unwrap();
    let i = 4 * (82 * 256 + 104);
    assert_eq!(&data[i..i + 4], &[64, 128, 64, 255]);
    assert_eq!(&data[..4], &[128, 128, 128, 255]);
    f.scene.layers[0].transform.position[0] = -100.;
    assert_eq!(r.render_frame(&ctx, &mut pool, &f).unwrap().backdrop_pixels, 0);
    f.scene.layers[0].transform.position[0] = 0.;
    f.scene.layers[0].blend = tb_scene::BlendMode::Screen;
    assert_eq!(r.render_frame(&ctx, &mut pool, &f).unwrap().backdrop_pixels, 0);
}

#[test]
fn filtered_static_picture_reuse_is_bound_to_pixels_and_parameters() {
    let Some(ctx) = device() else { return };
    let mut pool = TexturePool::new(1 << 20);
    let mut r = Renderer::new(&ctx);
    let mut f = frame();
    let mut draw = |f: &RenderFrameIR, pool: &mut TexturePool| {
        let report = r.render_frame(&ctx, pool, f).unwrap();
        (r.read(&ctx).unwrap(), report.reused_filter_layers)
    };
    f.inputs[0].grade.exposure = 1.;
    upload(&ctx, &mut pool, "a", [25, 45, 64, 255]);
    let (first, hits) = draw(&f, &mut pool);
    assert_eq!(hits, 0);
    assert_eq!(draw(&f, &mut pool), (first.clone(), 1));
    f.inputs[0].grade.exposure = 0.5;
    let (second, hits) = draw(&f, &mut pool);
    assert_eq!(hits, 0);
    assert_ne!(first, second);
    assert_eq!(draw(&f, &mut pool), (second.clone(), 1));
    pool.upload(
        &ctx,
        "a",
        2,
        16,
        8,
        PixelFormat::Rgba8Premultiplied,
        &[60, 70, 80, 255].repeat(128),
    )
    .unwrap();
    let (third, hits) = draw(&f, &mut pool);
    assert_eq!(hits, 0);
    assert_ne!(second, third);
    pool.clear();
    upload(&ctx, &mut pool, "a", [25, 45, 64, 255]);
    assert_eq!(draw(&f, &mut pool), (second, 0));
}
