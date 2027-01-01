//! Run with --features hardware-test on the target NVIDIA machine.
//! Hardware unavailability is a failure in this mode, never a silent skip.
#![cfg(all(windows, feature = "hardware-test"))]
use tb_hwencode::{Config, HardwareEncoder, NvEncoder};
use wgpu::*;

const CFG: Config = Config {
    width: 640,
    height: 360,
    fps_num: 30000,
    fps_den: 1001,
    bitrate: 4_000_000,
};

fn adapter() -> Adapter {
    let mut opts = InstanceDescriptor::new_without_display_handle();
    opts.backends = Backends::DX12;
    let instance = Instance::new(opts);
    pollster::block_on(instance.request_adapter(&RequestAdapterOptions {
        power_preference: PowerPreference::HighPerformance,
        ..Default::default()
    }))
    .unwrap()
}

fn session(adapter: &Adapter) -> (Device, Queue) {
    pollster::block_on(adapter.request_device(&DeviceDescriptor {
        required_features: Features::TEXTURE_FORMAT_NV12,
        ..Default::default()
    }))
    .unwrap()
}

fn texture(device: &Device, format: TextureFormat) -> Texture {
    device.create_texture(&TextureDescriptor {
        label: Some("NVENC contract test"),
        size: Extent3d {
            width: CFG.width,
            height: CFG.height,
            depth_or_array_layers: 1,
        },
        sample_count: 1,
        mip_level_count: 1,
        format,
        dimension: TextureDimension::D2,
        view_formats: &[],
        texture_binding_view_dimension: None,
        usage: TextureUsages::TEXTURE_BINDING | TextureUsages::RENDER_ATTACHMENT,
    })
}

#[test]
fn other_adapters_fail_before_loading_nvenc() {
    let mut options = InstanceDescriptor::new_without_display_handle();
    options.backends = Backends::DX12;
    let instance = Instance::new(options);
    let adapters = pollster::block_on(instance.enumerate_adapters(Backends::DX12));
    assert!(adapters.iter().any(|a| a.get_info().vendor == 0x10de));
    for adapter in adapters.iter().filter(|a| a.get_info().vendor != 0x10de) {
        let (dev, q) = pollster::block_on(adapter.request_device(&Default::default())).unwrap();
        let error = NvEncoder::new(&dev, &q, CFG)
            .err()
            .expect("accepted a non-NVIDIA device");
        eprintln!("{}: {error}", adapter.get_info().name);
        assert!(error.contains("NVIDIA adapter"));
        assert!(q.submit([]).is_some());
    }
}

#[test]
fn rejects_mixed_sessions_and_bad_inputs_before_submit() {
    let gpu = adapter();
    let (a, qa) = session(&gpu);
    let (b, qb) = session(&gpu);
    assert!(NvEncoder::new(&a, &qb, CFG).is_err());
    let mut enc = NvEncoder::new(&a, &qa, CFG).unwrap();
    let own = texture(&a, TextureFormat::Bgra8Unorm);
    let foreign = texture(&b, TextureFormat::Bgra8Unorm);
    assert!(enc.push(&foreign, 0).is_err());
    assert!(
        enc.push(&texture(&a, TextureFormat::Bgra8UnormSrgb), 0)
            .is_err()
    );
    assert!(
        enc.push_with_encoder(b.create_command_encoder(&Default::default()), &own, 0)
            .is_err()
    );
    assert_eq!(enc.stats().submitted, 0);
    assert!(enc.push(&own, 7).unwrap().is_empty());
    assert!(enc.push(&own, 7).is_err());
    own.destroy();
    assert!(enc.push(&own, 8).is_err());
    let packets = enc.finish().unwrap();
    assert_eq!(packets.len(), 1);
    assert_eq!(packets[0].pts, 7);
    assert!(packets[0].keyframe);
    assert!(packets[0].data.starts_with(&[0, 0, 0, 1]));
    assert_eq!(enc.stats().output_fence, 1);
    assert!(enc.finish().unwrap().is_empty());
    assert!(enc.push(&foreign, 8).is_err());
}

#[test]
fn cancellation_empty_stream_and_ordered_drain() {
    let (dev, queue) = session(&adapter());
    let frame = texture(&dev, TextureFormat::Rgba8Unorm);
    let mut empty = NvEncoder::new(&dev, &queue, CFG).unwrap();
    assert!(empty.finish().unwrap().is_empty());
    drop(empty);
    for _ in 0..2 {
        let mut cancel = NvEncoder::new(&dev, &queue, CFG).unwrap();
        for n in 0..4 {
            assert!(cancel.push(&frame, n).unwrap().is_empty());
        }
        drop(cancel);
    }
    let mut encoder = NvEncoder::new(&dev, &queue, CFG).unwrap();
    let backend: &mut dyn HardwareEncoder = &mut encoder;
    let mut packets = vec![];
    for n in 0..17 {
        packets.extend(backend.push(&frame, n * 2).unwrap());
    }
    assert_eq!(packets.len(), 13);
    packets.extend(backend.finish().unwrap());
    assert_eq!(
        packets.iter().map(|p| p.pts).collect::<Vec<_>>(),
        (0..17).map(|n| n * 2).collect::<Vec<_>>()
    );
    assert_eq!(encoder.stats().peak_pending, 4);
    assert_eq!(encoder.stats().output_fence, 17);
    assert_eq!(
        encoder.stats().compressed_bytes,
        packets.iter().map(|p| p.data.len() as u64).sum::<u64>()
    );
}

#[test]
fn destroyed_export_device_cannot_poison_preview() {
    let gpu = adapter();
    let (export, queue) = session(&gpu);
    let (preview, preview_queue) = session(&gpu);
    let mut encoder = NvEncoder::new(&export, &queue, CFG).unwrap();
    let frame = texture(&export, TextureFormat::Bgra8Unorm);
    encoder.push(&frame, 0).unwrap();
    export.destroy();
    assert!(encoder.push(&frame, 1).is_err());
    drop(encoder);
    assert!(NvEncoder::new(&export, &queue, CFG).is_err());
    let mut survivor = NvEncoder::new(&preview, &preview_queue, CFG).unwrap();
    survivor
        .push(&texture(&preview, TextureFormat::Rgba8Unorm), 0)
        .unwrap();
    assert_eq!(survivor.finish().unwrap().len(), 1);
}
