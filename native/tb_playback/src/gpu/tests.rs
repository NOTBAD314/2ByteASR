use super::*;

#[test]
fn device_loss_and_timeout_latch_the_first_failure() {
    let state = DeviceState::default();
    assert!(state.check().is_ok());
    state.fail("GPU timeout".into());
    state.fail("lost".into());
    assert_eq!(state.check().unwrap_err(), "GPU timeout");
    assert!(state.check().is_err());
}

#[cfg(windows)]
#[test]
fn nv12_limited_full_601_709_and_transparency() {
    let mut gpu = Presenter::new().unwrap();
    let mut pixels = vec![81; 64 * 8];
    for _ in 0..64 * 8 / 4 {
        pixels.extend([90, 240]);
    }
    for (bt709, full, expect) in [
        (false, false, [0, 0, 254]),
        (true, false, [0, 24, 255]),
        (false, true, [14, 14, 238]),
        (true, true, [10, 36, 255]),
    ] {
        let frame = Arc::new(Frame {
            pts_us: 0,
            duration_us: 10,
            keyframe: true,
            width: 64,
            height: 8,
            bt709,
            full_range: full,
            pixels: Pixels::Nv12(pixels.clone()),
        });
        assert!(gpu.show(&[frame], || true).unwrap());
        let out = gpu.grab().unwrap();
        for (byte, expected) in out.bgra[..3].iter().zip(expect) {
            assert!(
                (i32::from(*byte) - expected).abs() <= 2,
                "{:?} {expect:?}",
                &out.bgra[..3]
            );
        }
    }
    gpu.set_overlay(
        2,
        Some(Overlay {
            size: (1, 1),
            rect: [0., 0., 0.5, 1.],
            pixels: vec![0, 128, 0, 128],
        }),
    )
    .unwrap();
    gpu.show(&[], || true).unwrap();
    let out = gpu.grab().unwrap();
    assert_eq!(&out.bgra[..4], &[0, 128, 0, 255]);
    assert_eq!(&out.bgra[220..224], &[0, 0, 0, 255]);
    assert_eq!(&gpu.readback(true).unwrap().bgra[..4], &[0, 0, 0, 255]);
    assert!(!gpu.show(&[], || false).unwrap());
}

#[cfg(windows)]
#[test]
fn read_local_shared_texture_when_supplied() {
    let Ok(file) = std::env::var("TB_PLAYBACK_TEST_MOVIE") else {
        return;
    };
    let mut presenter = Presenter::new().unwrap();
    let mut reader = crate::decoder::open(
        &file,
        "ffmpeg",
        presenter.decode_device(),
        Arc::new(std::sync::atomic::AtomicBool::new(false)),
    )
    .unwrap();
    for n in 0..12 {
        let picture = reader.next_frame().unwrap().unwrap();
        eprintln!(
            "{} {} {}x{} {} {}",
            n,
            reader.backend(),
            picture.width,
            picture.height,
            picture.pts_us,
            reader.fallback_reason()
        );
        assert!(presenter.show(&[Arc::new(picture)], || true).unwrap());
        let grab = presenter.grab().unwrap();
        let mut code = 0;
        for b in 0..12 {
            let p = grab.bgra
                [((grab.height / 16 * grab.width + (2 * b + 1) * grab.width / 24) * 4) as usize];
            if p > 127 {
                code |= 1 << b;
            }
        }
        assert_eq!(code, n);
    }
}

#[cfg(windows)]
#[test]
fn protected_picture_and_pip_are_applied_before_readback() {
    use crate::paint::Style;
    let mut gpu = Presenter::new().unwrap();
    let frame = |y: u8| {
        let mut data = vec![y; 32 * 16];
        data.resize(32 * 24, 128);
        Arc::new(Frame {
            pts_us: 50_000,
            duration_us: 1000,
            keyframe: true,
            width: 32,
            height: 16,
            bt709: true,
            full_range: false,
            pixels: Pixels::Nv12(data),
        })
    };
    let base = Style::default();
    let inset = Style {
        inverse: [2., 0., 0., 2., 0., 0.],
        ..Style::default()
    };
    gpu.show_styled(&[frame(16), frame(235)], &[&base, &inset], || true)
        .unwrap();
    let img = gpu.readback(true).unwrap();
    assert_eq!(&img.bgra[..4], &[255, 255, 255, 255]);
    assert_eq!(&img.bgra[100..104], &[0, 0, 0, 255]);
    let covered: Style = serde_json::from_str(
        r#"{"covers":[{"start_ms":0,"end_ms":100,
        "color":[1,0,0],"keys":[[0,[0,0,0.5,1]]]}]}"#,
    )
    .unwrap();
    gpu.show_styled(&[frame(235)], &[&covered], || true)
        .unwrap();
    let img = gpu.readback(true).unwrap();
    assert_eq!(&img.bgra[..4], &[0, 0, 255, 255]);
    assert_eq!(&img.bgra[100..104], &[255; 4]);
    let hidden = Style {
        protected: true,
        ..Style::default()
    };
    gpu.show_styled(&[frame(235)], &[&hidden], || true).unwrap();
    assert!(
        gpu.grab()
            .unwrap()
            .bgra
            .as_chunks::<4>()
            .0
            .iter()
            .all(|p| p == &[0, 0, 0, 255])
    );
}

#[cfg(windows)]
#[test]
fn external_consumer_gets_both_planes_and_returns_a_same_device_view() {
    use crate::frame_ir::{FrameRenderer, RenderFrame, Stamp};
    struct Witness;
    impl FrameRenderer for Witness {
        fn render(&mut self, frame: RenderFrame<'_>) -> Result<Option<wgpu::TextureView>, String> {
            if frame.edit_epoch == 3 {
                return Err("unsupported look".into());
            }
            assert_eq!((frame.transport_epoch, frame.edit_epoch), (8, 2));
            let input = &frame.inputs[0];
            assert_eq!(
                (input.track_id, input.clip_id, input.source_us, input.pts_us),
                ("V2", "cut", 44333, 40000)
            );
            assert_eq!(input.coded, input.visible);
            let texture = frame.device.create_texture(&image(
                frame.size,
                FORMAT,
                wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::RENDER_ATTACHMENT,
            ));
            let view = texture.create_view(&Default::default());
            // A separate crate would validate and evaluate RenderFrameIR here.
            // Sample each input plane and return Y,U,V in the RGB channels.
            let shader = frame
                .device
                .create_shader_module(wgpu::ShaderModuleDescriptor {
                    label: None,
                    source: wgpu::ShaderSource::Wgsl(
                        r#"
                @group(0) @binding(0) var y:texture_2d_array<f32>;
                @group(0) @binding(1) var uv:texture_2d_array<f32>;
                @vertex fn vs(@builtin(vertex_index) i:u32)->@builtin(position) vec4f {
                    let p=vec2f(f32((i<<1u)&2u),f32(i&2u));
                    return vec4f(p*2.-1.,0.,1.);
                }
                @fragment fn witness(@builtin(position) pos:vec4f)->@location(0) vec4f {
                    let p=vec2i(pos.xy);
                    return vec4f(textureLoad(y,p,0,0).r,textureLoad(uv,p/2,0,0).rg,1.);
                }
                "#
                        .into(),
                    ),
                });
            let draw = pipeline(frame.device, &shader, "witness", None);
            let binding = frame.device.create_bind_group(&wgpu::BindGroupDescriptor {
                label: None,
                layout: &draw.get_bind_group_layout(0),
                entries: &[
                    wgpu::BindGroupEntry {
                        binding: 0,
                        resource: wgpu::BindingResource::TextureView(input.y),
                    },
                    wgpu::BindGroupEntry {
                        binding: 1,
                        resource: wgpu::BindingResource::TextureView(input.uv),
                    },
                ],
            });
            {
                let mut pass = frame
                    .encoder
                    .begin_render_pass(&wgpu::RenderPassDescriptor {
                        color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                            view: &view,
                            depth_slice: None,
                            resolve_target: None,
                            ops: wgpu::Operations {
                                load: wgpu::LoadOp::Clear(wgpu::Color::GREEN),
                                store: wgpu::StoreOp::Store,
                            },
                        })],
                        ..Default::default()
                    });
                pass.set_pipeline(&draw);
                pass.set_bind_group(0, &binding, &[]);
                pass.draw(0..3, 0..1);
            }
            Ok(Some(view))
        }
    }
    let mut gpu = Presenter::new().unwrap();
    gpu.renderer = Some(Box::new(Witness));
    let picture = Arc::new(Frame {
        pts_us: 40000,
        duration_us: 10,
        keyframe: false,
        width: 16,
        height: 8,
        bt709: true,
        full_range: false,
        pixels: Pixels::Nv12([vec![81; 128], [90, 240].repeat(32)].concat()),
    });
    let stamp = |edit| Stamp {
        edit,
        epoch: 8,
        sources: vec![("V2", "cut", 44333, 44373)],
        ..Default::default()
    };
    gpu.render(std::slice::from_ref(&picture), &[], stamp(2), || true)
        .unwrap();
    assert_eq!(&gpu.grab().unwrap().bgra[..4], &[240, 90, 81, 255]);
    gpu.render(&[picture], &[], stamp(3), || true).unwrap();
    assert!(
        gpu.render_warning
            .as_deref()
            .unwrap()
            .contains("unsupported look")
    );
    assert_eq!(&gpu.grab().unwrap().bgra[..4], &[0, 24, 255, 255]); // local limited-range BT.709
}

#[cfg(windows)]
#[test]
fn lease_checks_generation_device_and_last_consumer() {
    let Ok(path) = std::env::var("TB_PLAYBACK_TEST_MOVIE") else {
        return;
    };
    let mut a = Presenter::new().unwrap();
    let b = Presenter::new().unwrap();
    let mut reader = crate::decoder::open_runtime(
        &path,
        "ffmpeg",
        a.decode_device(),
        Arc::new(std::sync::atomic::AtomicBool::new(false)),
    )
    .unwrap();
    let frame = reader.next_frame().unwrap().unwrap();
    let Pixels::Shared(surface) = &frame.pixels else {
        panic!("expected a DXVA surface")
    };
    let weak = Arc::downgrade(surface);
    let lease = FrameLease::acquire(&frame, 7).unwrap();
    assert!(lease.producer_completed.is_some());
    assert!(lease.clone().import(&a.device, 8).is_err());
    let one = lease.clone().import(&a.device, 7).unwrap();
    assert!(lease.clone().import(&b.device, 7).is_err());
    let two = lease.import(&a.device, 7).unwrap();
    drop(frame);
    drop(one);
    assert!(weak.upgrade().is_some());
    let mut cmd = a.device.create_command_encoder(&Default::default());
    SharedPlanes::return_to_common(&mut cmd, std::iter::once(&two.texture));
    a.queue.submit([cmd.finish()]).unwrap();
    drop(two);
    a.clear_scene().unwrap();
    assert!(weak.upgrade().is_none());
}
