use super::*;
use serde_json::json;

fn sources() -> Vec<String> {
    vec![
        std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../assets/fonts")
            .to_string_lossy()
            .into_owned(),
    ]
}

fn sample() -> serde_json::Value {
    let white =
        json!({"kind":"solid","colors":[[255,255,255,255]],"stops":[0.],"angle":0.,"radius":1.});
    let word = "雪山 Rock";
    json!({"version":1,"width":642,"height":360,"fps_num":60,"fps_den":1,"duration_us":2000000,
        "cues":[{"id":"demo","text":word,"start_us":100000,"end_us":900000,"offset_us":0,"duration_us":800000,
            "position":[321,260],"anchor":[0.5,1],"transform":[1,1,0],"line_height":65,"max_width":560,
            "runs":[{"start":0,"end":word.chars().count(),"family":"Source Han Sans SC Medium",
                  "size":52,"spacing":0,"bold":false,"italic":false,"strike":false,"focus":false}],
            "paint":white,
            "layers":[{"kind":"glow","paint":white,"offset":[0,1],"radius":0,"blur":10}],
            "decorations":[],"kit":"","accent":[255,255,0,255],"secondary":[0,220,255,255],"ink":[255,0,0,255],
            "units":[{"start":0,"end":2,"frames":[
                [0,[1,0,0,1,1,0,0,0,0,1,0,0,-9,0,0]],
                [800000,[1,0,0,1,1,0,0,0,1,1,0,0,-9,0,0]]]}],
            "tracks":[]
        }]
    })
}

fn renderer() -> Renderer {
    Renderer::new(Scene::from_json(&sample().to_string()).unwrap(), &sources()).unwrap()
}

#[test]
fn half_open_empty_frame_never_opens_device() {
    let mut r = renderer();
    assert_eq!(r.scene().frame_time_us(1).unwrap(), 16667);
    assert_eq!(r.scene().frame_time_us(48).unwrap(), 800000);
    assert!(
        r.render(99999, Format::Rgba)
            .unwrap()
            .bytes()
            .iter()
            .all(|&v| v == 0)
    );
    assert!(r.preview_texture(900000).unwrap().is_none());
    r.submit(0, Format::Rgba).unwrap();
    r.submit(900000, Format::Nv12Alpha).unwrap();
    assert!(r.submit(0, Format::Rgba).is_err());
    assert!(r.render(0, Format::Rgba).is_err());
    assert_eq!(r.receive().unwrap().time_us, 0);
    let bytes = r.receive().unwrap().bytes();
    assert_eq!(bytes[0], 16);
    assert_eq!(bytes[642 * 360], 128);
    assert_eq!(bytes.last(), Some(&0));
    assert!(r.receive().is_err());
    assert_eq!(r.adapter(), None);
}

#[test]
fn reject_unknown_and_malformed_scene() {
    for (field, value) in [
        ("version", json!(2)),
        ("fps_den", json!(0)),
        ("width", json!(9000)),
        ("js", json!("code")),
    ] {
        let mut data = sample();
        data[field] = value;
        assert!(Scene::from_json(&data.to_string()).is_err());
    }
    let mut data = sample();
    data["cues"][0]["units"][0]["frames"] = json!([]);
    assert!(Scene::from_json(&data.to_string()).is_err());
}

#[test]
fn gpu_texture_async_rgba_nv12_and_loss() {
    let mut r = renderer();
    {
        let t = r.preview_texture(500000).unwrap().unwrap();
        assert_eq!(t.texture.width(), 642);
        assert_eq!(t.texture.format(), wgpu::TextureFormat::Rgba16Float);
    }
    println!("caption adapter {}", r.adapter().unwrap());
    let a = r.render(500000, Format::Rgba).unwrap().bytes();
    let glyphs = r.uploads();
    assert!(glyphs > 0);
    assert!(a.as_chunks::<4>().0.contains(&[255, 0, 0, 255]));
    assert!(a.as_chunks::<4>().0.iter().any(|v| v[3] > 0 && v[3] < 255));
    r.submit(500000, Format::Rgba).unwrap();
    r.submit(500000, Format::Nv12Alpha).unwrap();
    assert_eq!(r.queued(), 2);
    assert!(r.receive().unwrap().bytes() == a);
    let yuv = r.receive().unwrap().bytes();
    assert_eq!(yuv.len(), 642 * 360 * 5 / 2);
    assert!(
        a.as_chunks::<4>()
            .0
            .iter()
            .map(|v| v[3])
            .eq(yuv[642 * 360 * 3 / 2..].iter().copied())
    );
    let b = r.render(100000, Format::Rgba).unwrap().bytes();
    assert!(a != b);
    assert_eq!(glyphs, r.uploads());
    r.gpu.as_ref().unwrap().ctx.state.fail("injected timeout");
    assert_eq!(r.submit(0, Format::Rgba).unwrap_err(), "injected timeout");
    assert_eq!(
        r.submit(500000, Format::Rgba).unwrap_err(),
        "injected timeout"
    );
}

#[test]
fn unsorted_overlaps_and_half_open_ends() {
    let mut data = sample();
    let mut second = data["cues"][0].clone();
    second["start_us"] = json!(0);
    second["end_us"] = json!(200000);
    data["cues"].as_array_mut().unwrap().push(second);
    let scene = Scene::from_json(&data.to_string()).unwrap();
    assert_eq!(scene.active(-1).count(), 0);
    assert_eq!(scene.active(0).count(), 1);
    assert_eq!(scene.active(100000).count(), 2);
    assert_eq!(scene.active(200000).count(), 1);
    assert_eq!(scene.active(900000).count(), 0);
}

#[test]
fn different_atlas_placement_and_double_buffer_reuse_are_pixel_exact() {
    let mut data = sample();
    data["cues"][0]["transform"] = json!([0.97, 1.09, 7.3]);
    data["cues"][0]["layers"]
        .as_array_mut()
        .unwrap()
        .push(json!({"kind":"stroke",
        "paint":{"kind":"solid","colors":[[12,34,56,255]],"stops":[0.],"angle":0.,"radius":1.},
        "offset":[0,0],"radius":3.6,"blur":0}));
    let target = data.to_string();
    let mut r = Renderer::new(Scene::from_json(&target).unwrap(), &sources()).unwrap();
    let a = r.render(371000, Format::Rgba).unwrap().bytes();
    let gpu = r.gpu.as_mut().unwrap();
    gpu.atlas = atlas::Atlas::new(&gpu.ctx, 2048).unwrap();
    data["cues"][0]["text"] = json!("输入 busy");
    data["cues"][0]["layers"] = json!([]);
    r.set_scene(Scene::from_json(&data.to_string()).unwrap())
        .unwrap();
    r.render(120000, Format::Rgba).unwrap();
    r.set_scene(Scene::from_json(&target).unwrap()).unwrap();
    r.submit(150000, Format::Rgba).unwrap();
    r.submit(371000, Format::Rgba).unwrap();
    assert!(r.receive().unwrap().bytes() != a);
    r.submit(0, Format::Rgba).unwrap();
    assert!(r.receive().unwrap().bytes() == a);
    assert!(r.receive().unwrap().bytes().iter().all(|&v| v == 0));
}

#[test]
fn separate_syllables_never_share_a_ligature() {
    let mut data = sample();
    let c = &mut data["cues"][0];
    c["text"] = json!("fi");
    c["runs"][0]["end"] = json!(2);
    c["units"][0]["end"] = json!(1);
    let mut other = c["units"][0].clone();
    other["start"] = json!(1);
    other["end"] = json!(2);
    c["units"].as_array_mut().unwrap().push(other);
    let scene = Scene::from_json(&data.to_string()).unwrap();
    let mut fonts = Fonts::new(&sources()).unwrap();
    let layout = Layout::new(&mut fonts, &scene.cues[0]).unwrap();
    assert_eq!(
        layout.letters.iter().map(|g| g.unit).collect::<Vec<_>>(),
        vec![Some(0), Some(1)]
    );
}

mod shared;

#[test]
fn trace_uses_trimmed_local_time_and_excludes_empty_cues() {
    let mut scene = sample();
    scene["fps_num"] = json!(60000);
    scene["fps_den"] = json!(1001);
    scene["cues"][0]["offset_us"] = json!(3000);
    scene["cues"][0]["end_us"] = json!(897000);
    let mut blank = scene["cues"][0].clone();
    blank["text"] = json!("       ");
    scene["cues"].as_array_mut().unwrap().push(blank);
    let scene = Scene::from_json(&scene.to_string()).unwrap();
    assert_eq!(scene.fps(), [60000, 1001]);
    assert_eq!(scene.active_times(99999).count(), 0);
    assert_eq!(
        scene.active_times(100001).collect::<Vec<_>>(),
        [("demo", 3001, 3000)]
    );
    assert_eq!(scene.active_times(897000).count(), 0);
}

fn two_styles(text: &str, split: usize) -> Scene {
    let mut scene = sample();
    let cue = &mut scene["cues"][0];
    cue["text"] = json!(text);
    cue["runs"][0]["end"] = json!(split);
    let mut second = cue["runs"][0].clone();
    second["start"] = json!(split);
    second["end"] = json!(text.chars().count());
    second["color"] = json!([251, 35, 76, 255]);
    cue["runs"].as_array_mut().unwrap().push(second);
    cue["units"] = json!([]);
    Scene::from_json(&scene.to_string()).unwrap()
}

#[test]
fn bidi_reorders_across_styles_and_tracks_logical_clusters() {
    let mut fonts = Fonts::new(&sources()).unwrap();
    let scene = two_styles("A אב12גד Z", 3);
    let row = Layout::new(&mut fonts, &scene.cues[0]).unwrap();
    assert_eq!(
        row.letters.iter().map(|g| g.rank).collect::<Vec<_>>(),
        [0, 1, 7, 6, 4, 5, 3, 2, 8, 9]
    );
    assert_eq!(row.letters[6].run, 1);
    assert_eq!(row.letters[7].run, 0);
}

#[cfg(windows)]
#[test]
fn joining_crosses_style_boundaries_and_stays_on_one_grapheme() {
    let root = std::path::PathBuf::from(std::env::var_os("WINDIR").unwrap()).join("Fonts");
    let mut files = sources();
    files.insert(0, root.join("arial.ttf").to_string_lossy().into_owned());
    files.push(root.join("seguiemj.ttf").to_string_lossy().into_owned());
    let mut fonts = Fonts::new(&files).unwrap();
    let mut scene = two_styles("ببب", 1);
    for run in &mut scene.cues[0].runs {
        run.family = "Arial".into();
    }
    let row = Layout::new(&mut fonts, &scene.cues[0]).unwrap();
    assert_eq!(
        row.letters.iter().map(|g| g.rank).collect::<Vec<_>>(),
        [2, 1, 0]
    );
    assert_ne!(row.letters[1].mask.id, row.letters[0].mask.id);
    // Joining should match shaping the unbroken word. A font may share
    // outlines for initial and medial forms (e.g. Arial's beh).
    scene.cues[0].runs.truncate(1);
    scene.cues[0].runs[0].end = 3;
    let reference = Layout::new(&mut fonts, &scene.cues[0]).unwrap();
    assert!(
        row.letters
            .iter()
            .map(|g| g.mask.id)
            .eq(reference.letters.iter().map(|g| g.mask.id))
    );
    // A malformed style split in the middle of a ZWJ cannot break the emoji.
    let sequence = two_styles("A👩🏽‍💻B", 2);
    let row = Layout::new(&mut fonts, &sequence.cues[0]).unwrap();
    assert_eq!(row.count, 3);
    assert!(row.letters[1].mask.rgba.is_some());
    assert_eq!(row.letters[1].run, 0);
    assert_eq!(row.letters.last().unwrap().run, 1);
}

#[test]
fn colr_current_color_tracks_the_text_brush_without_reupload() {
    use skrifa::{
        ScalerFont, Tag,
        font::{Blob, TableFunction},
        raw::FontRef,
    };
    use std::sync::Arc;
    // Two real outlines. A requests 0xFFFF (the text paint); I is always
    // palette red. A single cached tile must respond to two different paints.
    let source = FontRef::new(include_bytes!(
        "../../../assets/fonts/JetBrainsMono-Regular.ttf"
    ))
    .unwrap();
    let face = skrifa::Font::new(
        include_bytes!("../../../assets/fonts/JetBrainsMono-Regular.ttf").to_vec(),
        0,
    )
    .unwrap();
    let a = face.charmap().map_unicode('A').unwrap();
    let i = face.charmap().map_unicode('I').unwrap();
    let mut colr = vec![0, 0, 0, 1, 0, 0, 0, 14, 0, 0, 0, 20, 0, 2];
    for n in [
        a.to_u32() as u16,
        0,
        2,
        a.to_u32() as u16,
        0xffff,
        i.to_u32() as u16,
        0,
    ] {
        colr.extend(n.to_be_bytes());
    }
    let tables = TableFunction::new(Arc::new(move |tag| {
        if tag == Tag::new(b"COLR") {
            return Some(Blob::from(colr.clone()));
        }
        if tag == Tag::new(b"CPAL") {
            return Some(Blob::from(vec![
                0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 0, 14, 0, 0, 0, 0, 255, 255,
            ]));
        }
        Some(Blob::from(source.table_data(tag)?.as_bytes().to_vec()))
    }));
    let scaler = ScalerFont::unhinted(skrifa::Font::new(tables, 0).unwrap(), Some(96.));
    let mask = crate::fonts::test_palette_mask(&scaler, a);
    assert!(mask.foreground.as_ref().unwrap().contains(&255));
    let mut r = renderer();
    for color in [[0u8, 255, 0, 255], [0, 0, 255, 255]] {
        let mut data = sample();
        let c = &mut data["cues"][0];
        c["text"] = json!("A");
        c["runs"][0]["end"] = json!(1);
        c["paint"]["colors"] = json!([color]);
        c["layers"] = json!([]);
        c["units"] = json!([]);
        r.set_scene(Scene::from_json(&data.to_string()).unwrap())
            .unwrap();
        r.prepare(300000).unwrap();
        let layout = &mut r.layouts.cache.get_mut(&0).unwrap().layout;
        let g = &mut layout.letters[0];
        g.mask = mask.clone();
        g.rect.w = mask.width as f32;
        g.rect.h = mask.height as f32;
        g.domain = g.rect;
        layout.ink = g.rect;
        let rgba = r.render(300000, Format::Rgba).unwrap().bytes();
        let pixels = rgba.as_chunks::<4>().0;
        assert!(pixels.contains(&color));
        assert!(pixels.contains(&[255, 0, 0, 255]));
        assert!(!pixels.contains(&[255, 255, 255, 255]));
        assert_eq!(r.uploads(), 1);
    }
}
