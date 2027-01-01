//! GPU-only colour bars + moving binary frame counter. Decode and check with
//! bench/check.py in a separate process after the encoder exits.
use std::{io::Write, time::Instant};
use tb_hwencode::{Config, NvEncoder, RateControl};
use wgpu::*;

fn main() -> Result<(), String> {
    let mut args = std::env::args().skip(1);
    let path = args
        .next()
        .ok_or("probe <file.h264> [frame_count] [width] [height]")?;
    let mut number = |default| {
        args.next()
            .map(|text| text.parse::<u32>().expect("unsigned integer"))
            .unwrap_or(default)
    };
    let frames = number(120);
    let width = number(3840);
    let height = number(2160);
    let extra: Vec<_> = args.collect();
    let parse = |n: &str| n.parse::<u32>().map_err(|e| e.to_string());
    let (bitrate, rate) = match extra.as_slice() {
        [] => (60_000_000, None),
        [mode, bps] if mode == "cbr" => (parse(bps)?, Some(RateControl::Constant)),
        [mode, bps, cap] if mode == "vbr" => (
            parse(bps)?,
            Some(RateControl::Variable {
                max_bitrate: parse(cap)?,
            }),
        ),
        [mode, cq] if mode == "cq" => (
            0,
            Some(RateControl::Quality(
                cq.parse::<u8>().map_err(|e| e.to_string())?,
            )),
        ),
        _ => return Err("expected cbr BPS, vbr BPS MAX_BPS, or cq 1..51".into()),
    };
    let cfg = Config {
        width,
        height,
        fps_num: 60,
        fps_den: 1,
        bitrate,
    };
    let mut opts = InstanceDescriptor::new_without_display_handle();
    opts.backends = Backends::DX12;
    let instance = Instance::new(opts);
    let adapter = pollster::block_on(instance.request_adapter(&RequestAdapterOptions {
        power_preference: PowerPreference::HighPerformance,
        ..Default::default()
    }))
    .map_err(|e| e.to_string())?;
    println!("adapter {:?}", adapter.get_info());
    let (dev, queue) = pollster::block_on(adapter.request_device(&DeviceDescriptor {
        required_features: Features::TEXTURE_FORMAT_NV12,
        ..Default::default()
    }))
    .map_err(|e| e.to_string())?;
    let format = if std::env::var_os("TB_PROBE_RGBA").is_some() {
        TextureFormat::Rgba8Unorm
    } else {
        TextureFormat::Bgra8Unorm
    };
    let rgba = dev.create_texture(&TextureDescriptor {
        label: Some("probe SDR"),
        size: Extent3d {
            width,
            height,
            depth_or_array_layers: 1,
        },
        sample_count: 1,
        mip_level_count: 1,
        format,
        dimension: TextureDimension::D2,
        view_formats: &[],
        texture_binding_view_dimension: None,
        usage: TextureUsages::RENDER_ATTACHMENT | TextureUsages::TEXTURE_BINDING,
    });
    let view = rgba.create_view(&Default::default());
    let shader = dev.create_shader_module(ShaderModuleDescriptor {
        label: Some("GPU frame counter"),
        source: ShaderSource::Wgsl(
            r#"
        struct Out {
            @builtin(position) p: vec4f, @location(0) uv: vec2f,
            @location(1) @interpolate(flat) frame: u32,
        }
        @vertex fn vs(@builtin(vertex_index) i:u32, @builtin(instance_index) frame:u32) -> Out {
            let p = array(vec2f(-1.,-1.), vec2f(3.,-1.), vec2f(-1.,3.))[i];
            return Out(vec4f(p,0.,1.), p*vec2f(0.5,-0.5)+vec2f(0.5), frame);
        }
        fn bars(v: Out) -> vec4f {
            let i = min(u32(v.uv.x*8.),7u);
            if v.uv.y<0.5 {
                return vec4f(vec3f(f32((v.frame >> i) & 1u)),1.);
            }
            return vec4f(f32(i&1u),f32((i>>1u)&1u),f32(i>>2u),1.);
        }
        @fragment fn fs(v: Out) -> @location(0) vec4f { return bars(v); }
        @fragment fn motion(v: Out) -> @location(0) vec4f {
            if abs(fract(2. * v.uv.y) - 0.5) < 0.08 { return bars(v); }
            let time = f32(v.frame) / 60.;
            let pos = v.p.xy / vec2f(8., 12.) + vec2f(time * 7., time * 4.);
            let curve = sin(pos.x * 0.05 + time) * 8. + cos(pos.y * 0.03 - time) * 12.;
            let rgb = vec3f(pos.x, pos.y, pos.x + pos.y) + vec3f(curve);
            return vec4f(0.5 + 0.5 * sin(rgb * vec3f(0.29,0.43,0.67)), 1.);
        }"#
            .into(),
        ),
    });
    let motion = std::env::var_os("TB_PROBE_MOTION").is_some();
    let pipe = dev.create_render_pipeline(&RenderPipelineDescriptor {
        label: Some("test generator"),
        layout: None,
        vertex: VertexState {
            module: &shader,
            entry_point: Some("vs"),
            buffers: &[],
            compilation_options: Default::default(),
        },
        primitive: Default::default(),
        depth_stencil: None,
        multisample: Default::default(),
        fragment: Some(FragmentState {
            module: &shader,
            entry_point: Some(if motion { "motion" } else { "fs" }),
            compilation_options: Default::default(),
            targets: &[Some(format.into())],
        }),
        multiview_mask: None,
        cache: None,
    });
    let start = Instant::now();
    let mut nv = match rate {
        Some(mode) => NvEncoder::with_rate_control(&dev, &queue, cfg, mode)?,
        None => NvEncoder::new(&dev, &queue, cfg)?,
    };
    println!("rate_control={rate:?}");
    let setup = start.elapsed();
    let mut file = std::fs::File::create_new(path).map_err(|e| e.to_string())?;
    let mut expected = 0_u64;
    let mut collect = |packet: tb_hwencode::Packet| -> Result<(), String> {
        if expected != packet.pts || expected == 0 && !packet.keyframe {
            return Err(format!("bad pts or missing IDR at {expected}"));
        }
        if !packet.data.starts_with(&[0, 0, 0, 1]) && !packet.data.starts_with(&[0, 0, 1]) {
            return Err(format!("non Annex B at {expected}"));
        }
        file.write_all(&packet.data).map_err(|e| e.to_string())?;
        expected += 1;
        Ok(())
    };
    let encode = Instant::now();
    let mut cpu = Vec::new();
    for f in 0..frames {
        let t = Instant::now();
        let mut commands = dev.create_command_encoder(&Default::default());
        {
            let mut pass = commands.begin_render_pass(&RenderPassDescriptor {
                label: Some("frame counter"),
                color_attachments: &[Some(RenderPassColorAttachment {
                    view: &view,
                    resolve_target: None,
                    depth_slice: None,
                    ops: Operations {
                        load: LoadOp::Clear(Color::BLACK),
                        store: StoreOp::Store,
                    },
                })],
                ..Default::default()
            });
            pass.set_pipeline(&pipe);
            pass.draw(0..3, f..f + 1);
        }
        let packets = if f % 2 == 0 {
            nv.push_with_encoder(commands, &rgba, u64::from(f))?
        } else {
            queue.submit([commands.finish()]).ok_or("submit failed")?;
            nv.push(&rgba, u64::from(f))?
        };
        for packet in packets {
            collect(packet)?;
        }
        cpu.push(t.elapsed().as_micros());
    }
    let tail = nv.finish()?;
    let drained = tail.len();
    for packet in tail {
        collect(packet)?;
    }
    let elapsed = encode.elapsed();
    assert_eq!(expected, u64::from(frames));
    assert!(nv.finish()?.is_empty());
    assert!(nv.push(&rgba, expected).is_err());
    let stats = nv.stats();
    assert_eq!(stats.submitted, expected);
    assert_eq!(stats.output_fence, expected);
    assert_eq!(stats.packets, expected);
    println!("submit_us={cpu:?}");
    cpu.sort_unstable();
    println!(
        "format={format:?} motion={motion} config={cfg:?} setup={setup:?} elapsed={elapsed:?} fps={:.3} tail={drained} stats={stats:?}",
        frames as f64 / elapsed.as_secs_f64()
    );
    if !cpu.is_empty() {
        for p in [50, 95, 99, 100] {
            println!("P{p}={}us", cpu[(cpu.len() * p).div_ceil(100) - 1]);
        }
    }
    Ok(())
}
