//! Check both directions independently. A matched offset in two shaders
//! can pass a round trip while shifting colour on real decoder inputs.
use tb_gpu::{
    ContextOptions, GpuContext, GpuError, PixelFormat, Renderer, TexturePool, Upload,
    readback::ReadbackRing,
    yuv::{YuvConverter, YuvLayout},
};
use tb_scene::{CardNode, ChromaLocation, ColorSpec, CompScene, Content, LayerNode, Matrix, Range, Transfer};

const VIDEO: ColorSpec = ColorSpec {
    matrix: Matrix::Bt709,
    range: Range::Limited,
    chroma_location: ChromaLocation::Left,
    transfer: Transfer::Srgb,
};
const LAYOUTS: [YuvLayout; 2] = [YuvLayout::Nv12, YuvLayout::Yuv420p];

struct Device {
    ctx: GpuContext,
    pool: TexturePool,
    renderer: Renderer,
    converter: YuvConverter,
}

fn device() -> Option<Device> {
    let software = ContextOptions { force_software: true, ..Default::default() };
    let ctx = if std::env::var("TWOBYTEASR_COMPOSITOR").as_deref() == Ok("software") {
        GpuContext::new(software)
    } else {
        GpuContext::new(ContextOptions::default()).or_else(|_| GpuContext::new(software))
    };
    let ctx = match ctx {
        Ok(ctx) => ctx,
        Err(error) if std::env::var_os("TB_GPU_TESTS_REQUIRED").is_none() => {
            eprintln!("skipped: {error}");
            return None;
        }
        Err(error) => panic!("adapter required: {error}"),
    };
    static DEVICE: std::sync::Once = std::sync::Once::new();
    DEVICE.call_once(|| eprintln!("checking YUV on {:?}", ctx.summary()));
    let renderer = Renderer::new(&ctx);
    let converter = YuvConverter::new(&ctx).unwrap();
    Some(Device { ctx, pool: TexturePool::new(16 << 20), renderer, converter })
}

impl Device {
    fn render(&mut self, width: u32, height: u32) {
        let mut scene = CompScene::new(width, height);
        scene.layers.push(LayerNode {
            id: "layer".into(),
            parent_id: None,
            is_3d: false,
            visible: true,
            opacity: 1.0,
            blend: Default::default(),
            transform: Default::default(),
            carry: None,
            content: Content::Card(CardNode {
                texture: "src".into(),
                rect: [0.0, 0.0, width as f64, height as f64],
                uv: [0.0, 0.0, 1.0, 1.0],
            }),
        });
        let report = self.renderer.render(&self.ctx, &mut self.pool, &scene, Default::default()).unwrap();
        assert_eq!(report.layers_drawn, 1);
    }

    fn decode(&mut self, width: u32, height: u32, layout: YuvLayout, spec: ColorSpec, data: &[u8]) -> Vec<u8> {
        self.converter.upload(&self.ctx, &mut self.pool, "src", 1, width, height, layout, spec, data).unwrap();
        self.render(width, height);
        self.renderer.read(&self.ctx).unwrap()
    }

    fn rgba(&mut self, width: u32, height: u32, data: &[u8]) {
        self.pool
            .upload(&self.ctx, "src", self.pool.stats().uploads, width, height, PixelFormat::Rgba8Premultiplied, data)
            .unwrap();
        self.render(width, height);
    }
}

fn near(actual: u8, expected: f64) {
    assert!(actual.abs_diff(expected.round() as u8) <= 1, "{actual} vs {expected}");
}

#[test]
fn black_white_red_and_mid_grey_use_declared_matrix_range_and_transfer() {
    let Some(mut d) = device() else { return };
    for (matrix, range, red) in [
        (Matrix::Bt601, Range::Limited, [81, 90, 240]),
        (Matrix::Bt709, Range::Limited, [63, 102, 240]),
        (Matrix::Bt601, Range::Full, [76, 85, 255]),
        (Matrix::Bt709, Range::Full, [54, 99, 255]),
    ] {
        let (black, white, grey) = if range == Range::Limited { (16, 235, 126) } else { (0, 255, 128) };
        for layout in LAYOUTS {
            let spec = ColorSpec { matrix, range, ..VIDEO };
            let pixel = d.decode(1, 1, layout, spec, &red);
            for (actual, expected) in pixel.iter().zip([0., 0., 255., 255.]) {
                near(*actual, expected);
            }
            for (transfer, value) in [(Transfer::Srgb, 128), (Transfer::Linear, 55)] {
                let spec = ColorSpec { transfer, ..spec };
                let input = [black, white, grey, grey, 128, 128];
                let pixels = d.decode(2, 2, layout, spec, &input);
                assert_eq!(&pixels[..8], &[0, 0, 0, 255, 255, 255, 255, 255]);
                assert_eq!(&pixels[8..], &[value, value, value, 255].repeat(2));
                d.rgba(2, 2, &[value, value, value, 255].repeat(4));
                let encoded = d.converter.encode(&d.ctx, &d.renderer, layout, spec).unwrap();
                assert_eq!(encoded, [grey, grey, grey, grey, 128, 128]);
            }
            d.rgba(1, 1, &[255, 0, 0, 255]);
            assert_eq!(d.converter.encode(&d.ctx, &d.renderer, layout, spec).unwrap(), red);
        }
    }
}

#[test]
fn chroma_ramps_land_on_the_declared_luma_centres() {
    let Some(mut d) = device() else { return };
    for layout in LAYOUTS {
        // One independent linear ramp per chroma axis. Three rows and
        // columns of chroma; both ends extend by replication.
        let mut input = vec![128; 36];
        match layout {
            YuvLayout::Nv12 => {
                for v in [96, 128, 160] {
                    input.extend([96, v, 128, v, 160, v]);
                }
            }
            YuvLayout::Yuv420p => {
                input.extend([96, 128, 160].repeat(3));
                input.extend([96, 96, 96, 128, 128, 128, 160, 160, 160]);
            }
        }
        for (chroma_location, dx, dy) in
            [(ChromaLocation::Center, 0.5, 0.5), (ChromaLocation::Left, 0.0, 0.5), (ChromaLocation::TopLeft, 0.0, 0.0)]
        {
            let spec = ColorSpec { chroma_location, range: Range::Full, ..VIDEO };
            let pixels = d.decode(6, 6, layout, spec, &input);
            for (i, bgra) in pixels.chunks_exact(4).enumerate() {
                let cb = 16. * ((i % 6) as f64 - dx).clamp(0., 4.) - 32.;
                let cr = 16. * ((i / 6) as f64 - dy).clamp(0., 4.) - 32.;
                near(bgra[0], 128. + 1.8556 * cb);
                near(bgra[1], 128. - 0.187324 * cb - 0.468124 * cr);
                near(bgra[2], 128. + 1.5748 * cr);
                assert_eq!(bgra[3], 255);
            }
            // Encode a colour ramp of odd extent. At interior chroma positions
            // the filtered value of a linear function is its value at the
            // centre. The expected RGB is independent of the filter taps.
            let mut rgba = Vec::new();
            for y in 0..7 {
                for x in 0..9 {
                    rgba.extend([40 + y * 28, 96, 16 + x * 28, 255]);
                }
            }
            d.rgba(9, 7, &rgba);
            let packed = d.converter.encode(&d.ctx, &d.renderer, layout, spec).unwrap();
            assert_eq!(packed.len(), 63 + 2 * 20);
            for cy in 1..3 {
                for cx in 1..4 {
                    let r = 40. + (2. * cy as f64 + dy) * 28.;
                    let b = 16. + (2. * cx as f64 + dx) * 28.;
                    let index = 5 * cy + cx;
                    let (u, v) = match layout {
                        YuvLayout::Nv12 => (2 * index, 2 * index + 1),
                        YuvLayout::Yuv420p => (index, index + 20),
                    };
                    near(packed[63 + u], 128. - 0.114572 * r - 0.385428 * 96. + 0.5 * b);
                    near(packed[63 + v], 128. + 0.5 * r - 0.454153 * 96. - 0.045847 * b);
                }
            }
        }
    }
}

#[test]
fn aligned_rows_agree_with_the_general_kernel_across_workgroups() {
    let Some(mut d) = device() else { return };
    // One extra replica row selects the odd-size kernel without altering
    // the reference taps on any of the first 18 scanlines.
    let (w, h) = (72, 18);
    let rgba: Vec<u8> = (0..w * (h + 1))
        .flat_map(|i| [(i * 97 % 256) as u8, (i * 37 % 251) as u8, (i * 63 % 253) as u8, 255])
        .collect();
    for layout in LAYOUTS {
        for chroma_location in [ChromaLocation::Left, ChromaLocation::Center] {
            for (matrix, range) in [(Matrix::Bt601, Range::Full), (Matrix::Bt709, Range::Limited)] {
                let spec = ColorSpec { matrix, range, chroma_location, ..VIDEO };
                let n = (w * h) as usize;
                d.rgba(w, h, &rgba[..n * 4]);
                let fast = d.converter.encode(&d.ctx, &d.renderer, layout, spec).unwrap();
                d.rgba(w, h + 1, &rgba);
                let reference = d.converter.encode(&d.ctx, &d.renderer, layout, spec).unwrap();
                let c = (w * (h + 1)) as usize;
                let mut expected = reference[..n].to_vec();
                match layout {
                    YuvLayout::Nv12 => expected.extend_from_slice(&reference[c..c + n / 2]),
                    YuvLayout::Yuv420p => {
                        expected.extend_from_slice(&reference[c..c + n / 4]);
                        let v = c + (w / 2 * (h / 2 + 1)) as usize;
                        expected.extend_from_slice(&reference[v..v + n / 4]);
                    }
                }
                assert_eq!(fast.len(), expected.len());
                for (i, (&actual, &wanted)) in fast.iter().zip(&expected).enumerate() {
                    assert!(actual.abs_diff(wanted) <= 1, "{layout:?} {spec:?} byte {i}: {actual} vs {wanted}");
                }
            }
        }
    }
}

#[test]
fn packed_frames_in_flight_survive_buffer_reuse_resize_and_unaligned_tails() {
    let Some(mut d) = device() else { return };
    let mut ring = ReadbackRing::default();
    // The first dispatch needs more than one workgroup row. The following
    // frames reuse this larger storage, with 1–3 trailing padding bytes.
    for (i, (w, h, value)) in [(701, 281, 0), (1, 2, 255), (1, 1, 0), (2, 2, 255)].into_iter().enumerate() {
        d.rgba(w, h, &[value, value, value, 255].repeat((w * h) as usize));
        d.converter.encode_to_ring(&d.ctx, &d.renderer, LAYOUTS[i % 2], VIDEO, &mut ring, i as u64).unwrap();
        if i % 2 == 1 {
            assert!(matches!(
                d.converter.encode_to_ring(&d.ctx, &d.renderer, LAYOUTS[0], VIDEO, &mut ring, 99),
                Err(GpuError::ReadbackFull)
            ));
            for expected in i - 1..=i {
                let (index, packed) = ring.pop(&d.ctx).unwrap().unwrap();
                assert_eq!(index, expected as u64);
                let (y_len, c_len) = [(701 * 281, 351 * 141), (2, 1), (1, 1), (4, 1)][expected];
                assert_eq!(packed.len(), y_len + c_len * 2);
                let y = if expected % 2 == 0 { 16 } else { 235 };
                assert!(packed[..y_len].iter().all(|&b| b == y));
                assert!(packed[y_len..].iter().all(|&b| b == 128));
            }
        }
    }
    assert!(ring.pop(&d.ctx).unwrap().is_none());
}

#[test]
fn validation_precedes_cache_reuse_and_rgb_and_yuv_do_not_alias() {
    let Some(mut d) = device() else { return };
    let Device { ctx, pool, renderer, converter } = &mut d;
    assert!(matches!(converter.encode(ctx, renderer, LAYOUTS[0], VIDEO), Err(GpuError::NoFrame)));
    let data = [16, 16, 16, 16, 128, 128];
    let mut upload = |pool: &mut TexturePool, layout, spec, data: &[u8]| {
        converter.upload(ctx, pool, "src", 7, 2, 2, layout, spec, data)
    };
    assert_eq!(upload(pool, LAYOUTS[0], VIDEO, &data), Ok(Upload::Sent));
    assert_eq!(upload(pool, LAYOUTS[0], VIDEO, &data), Ok(Upload::Reused));
    assert_eq!(upload(pool, LAYOUTS[0], VIDEO, &data[..5]), Err(GpuError::BadPixels { expected: 6, found: 5 }));
    assert_eq!(upload(pool, LAYOUTS[1], VIDEO, &data), Ok(Upload::Sent));
    assert_eq!(upload(pool, LAYOUTS[1], ColorSpec { matrix: Matrix::Bt601, ..VIDEO }, &data), Ok(Upload::Sent));
    let format = PixelFormat::Rgba8Premultiplied;
    assert!(!pool.reuse("src", 7, 2, 2, format, 16));
    assert_eq!(pool.upload(ctx, "src", 7, 2, 2, format, &[0; 16]), Ok(Upload::Sent));
    assert_eq!(upload(pool, LAYOUTS[0], VIDEO, &data), Ok(Upload::Sent));
    assert_eq!(pool.stats().used_bytes, 16);
    assert_eq!(pool.stats().textures, 1);
    assert!(matches!(
        converter.upload(ctx, pool, "src", 7, 0, 2, LAYOUTS[0], VIDEO, &data),
        Err(GpuError::TooLarge { .. })
    ));
}

#[test]
fn alpha_is_composited_over_black_and_foreign_device_is_rejected() {
    let (Some(mut d), Some(other)) = (device(), device()) else { return };
    d.rgba(1, 1, &[128, 128, 128, 128]);
    let data = [126, 128, 128];
    assert!(matches!(d.converter.encode(&other.ctx, &d.renderer, LAYOUTS[0], VIDEO), Err(GpuError::Device(_))));
    assert!(matches!(d.converter.encode(&d.ctx, &other.renderer, LAYOUTS[0], VIDEO), Err(GpuError::Device(_))));
    assert!(matches!(
        d.converter.upload(&other.ctx, &mut d.pool, "src", 1, 1, 1, LAYOUTS[0], VIDEO, &data),
        Err(GpuError::Device(_))
    ));
    assert_eq!(d.converter.encode(&d.ctx, &d.renderer, LAYOUTS[0], VIDEO).unwrap(), data);
    assert!(d.ctx.take_driver_errors().is_empty());
    assert!(other.ctx.take_driver_errors().is_empty());
}
