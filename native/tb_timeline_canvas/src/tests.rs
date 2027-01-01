use super::*;
use atlas::{AUDIO, ORIGINAL, THUMB, TRANSLATION, VIDEO};
use std::time::Instant;

fn row(name: &str, kind: u8, top: f32) -> Row {
    Row::parse((
        name.to_owned(),
        kind,
        top,
        40.,
        34.,
        300.,
        0.,
        [0xff141718, 0xff2c9479, 0xff349690, 0xffeeffee],
    ))
    .unwrap()
}

fn view(width: u32, start: i64, duration: i64) -> View {
    View {
        start,
        duration,
        extent: 21_600_000,
        width,
        height: 230,
        scale: 1.,
        ruler: 34.,
        major: 10_000,
        minor: 5000,
        rows: vec![
            row("S", ORIGINAL, 34.),
            row("S", TRANSLATION, 74.),
            row("V", VIDEO, 114.),
            row("A", AUDIO, 154.),
        ],
        colors: [
            0xff202428, 0xff393a40, 0xff686970, 0xff383942, 0xfffafafa, 0xffffff00, 0xff7fddfa,
            0xffe64338, 0xffffffff, 0xff80c0ff, 0x604099f0, 0xff72a9ba,
        ],
        filmstrip: true,
    }
}

#[test]
fn six_hour_bilingual_project_geometry_picking_and_single_edit() {
    let mut s = Scene::default();
    let mut atlas = Atlas::default();
    let now = Instant::now();
    s.update(
        "S".into(),
        (0..100000)
            .map(|i| (format!("c{i}"), i * 216, i * 216 + 202, true))
            .collect(),
        vec![],
        vec![],
        true,
        &mut atlas,
    )
    .unwrap();
    for lane in ["A", "V"] {
        s.update(
            lane.into(),
            (0..2500)
                .map(|i| (format!("{lane}{i}"), i * 8640, (i + 1) * 8640, false))
                .collect(),
            vec![],
            vec![],
            true,
            &mut atlas,
        )
        .unwrap();
    }
    assert_eq!(s.count(), 105000);
    eprintln!("105000 blocks, index build {:?} ", now.elapsed());
    let captions = &s.lanes["S"].index;
    for offset in [0, 50_000, 99_900] {
        let (a, b) = (offset * 216, (offset + 100) * 216);
        let mut ids = vec![];
        captions.window(a, b, |s| ids.push(s.id.as_ref()));
        assert_eq!(ids.len(), 100);
        assert_eq!(ids[0], format!("c{offset}"));
        assert_eq!(ids[99], format!("c{}", offset + 99));
        assert_eq!(captions.edges(a, b - 1).count(), 200);
        assert_eq!(
            captions.pick(a as f64 + 202., 3., "", (a, b)),
            Some((ids[0], "right"))
        );
        assert_eq!(captions.pick(a as f64 + 208., 3., "", (a, b)), None);
        let mut f = Frame::default();
        f.compose(&s, &view(1280, a, b - a), &mut atlas);
        let visible_clips = (b - 1) / 8640 - a / 8640 + 1;
        assert_eq!(f.blocks, 200 + 2 * visible_clips as usize);
    }
    let mut samples = vec![];
    for i in 0..10000 {
        let n = (i * 7919) % 100000;
        let t = n * 216 + 50;
        let begin = Instant::now();
        let hit = captions.pick(t as f64, 8., "", (0, 21600000)).unwrap();
        samples.push(begin.elapsed().as_nanos());
        assert_eq!(hit.0, format!("c{n}"));
    }
    samples.sort_unstable();
    eprintln!(
        "10000 hit tests ns p50={} p95={} max={}",
        samples[4999], samples[9499], samples[9999]
    );
    let mut f = Frame::default();
    f.compose(&s, &view(1600, 0, 21600000), &mut atlas);
    assert!(
        f.blocks < 9000,
        "subpixel caption rows not reduced: {}",
        f.blocks
    );
    s.update(
        "S".into(),
        vec![("c50000".into(), 5, 65, false)],
        vec![],
        vec![],
        false,
        &mut atlas,
    )
    .unwrap();
    assert_eq!(s.updated, 105001);
    assert_eq!(s.count(), 105000);
    assert!(
        s.lanes["S"]
            .index
            .pick(10800001., 0., "", (0, 21600000))
            .is_none()
    );
    assert_eq!(
        s.lanes["S"].index.pick(50., 2., "c50000", (0, 1000)),
        Some(("c50000", "move"))
    );
}

#[test]
fn overlays_replace_only_the_suffix_and_clipping_is_physical() {
    let mut s = Scene::default();
    let mut atlas = Atlas::default();
    let mut f = Frame::default();
    s.update(
        "S".into(),
        vec![("line".into(), 0, 200, true)],
        vec![],
        vec![],
        true,
        &mut atlas,
    )
    .unwrap();
    let mut v = view(1200, 0, 1000);
    v.scale = 1.75;
    v.height = 400;
    v.validate().unwrap();
    f.compose(&s, &v, &mut atlas);
    assert_eq!(f.blocks, 2);
    let static_bytes = bytemuck::cast_slice::<_, u8>(&f.quads).to_vec();
    f.overlay(
        &s,
        &v,
        &mut atlas,
        100,
        Some(99),
        Some([20., 30., 40., 50.]),
    );
    assert_eq!(f.quads.len(), f.base + 4);
    assert_eq!(f.quads[f.base].rect, [35., 52.5, 70., 87.5]);
    f.overlay(&s, &v, &mut atlas, 180, None, None);
    assert_eq!(f.quads.len(), f.base + 2);
    s.playing.push("line".to_owned());
    f.overlay(&s, &v, &mut atlas, 180, None, None);
    assert_eq!(f.quads.len(), f.base + 3);
    assert_eq!(f.quads[f.base].colors[0], v.colors[7]);
    assert_eq!(
        bytemuck::cast_slice::<_, u8>(&f.quads[..f.base]),
        static_bytes
    );
    v.duration = 0;
    assert!(v.validate().is_err());
}

#[test]
fn read_back_the_real_pipeline_when_an_adapter_is_available() {
    let mut gpu = match Gpu::new(None) {
        Ok(gpu) => gpu,
        Err(e) if e.contains("adapter") && std::env::var_os("W9_REQUIRE_GPU").is_none() => {
            eprintln!("no suitable test adapter: {e}");
            return;
        }
        Err(e) => panic!("{e}"),
    };
    eprintln!("readback {}", gpu.adapter);
    let mut s = Scene::default();
    let mut a = Atlas::default();
    let mut f = Frame::default();
    let mut v = view(513, 0, 1000);
    v.minor = 100;
    v.major = 500;
    s.update(
        "S".into(),
        vec![("a".into(), 0, 500, true)],
        vec![],
        vec![],
        true,
        &mut a,
    )
    .unwrap();
    for name in ["V", "A"] {
        s.update(
            name.into(),
            vec![("clip".into(), 0, 1000, false)],
            vec![],
            vec![("clip".into(), "asset".into(), 0., 1000., 0.)],
            true,
            &mut a,
        )
        .unwrap();
    }
    s.waves.insert(
        "asset".into(),
        Wave::new(0., 1., vec![[-1., 1.]; 1000]).unwrap(),
    );
    s.curve("V".into(), vec![(0, 0.1), (500, 0.9), (1000, 0.3)])
        .unwrap();
    s.mark(vec![(700, "chapter".into(), 0xff0099ff)], &mut a);
    f.compose(&s, &v, &mut a);
    let mut n = 0;
    for key in &f.requests {
        if key.0 != THUMB {
            continue;
        }
        let tile = a.allocate(key.clone().into(), 2, 2, 16).unwrap();
        gpu.upload(tile, &[230, 120, 40, 255].repeat(4)).unwrap();
        n += 1;
    }
    f.compose(&s, &v, &mut a);
    assert!(n > 1 && f.cells >= n && f.peaks == 513);
    f.overlay(&s, &v, &mut a, 800, None, None);
    let rgba = gpu.snapshot(v.width, v.height, &f.quads).unwrap();
    let pixel = |x: usize, y: usize| &rgba[(513 * y + x) * 4..(513 * y + x + 1) * 4];
    assert_eq!(rgba.len(), 513 * 230 * 4);
    assert_eq!(pixel(44, 55), [44, 148, 121, 255]);
    assert_eq!(pixel(75, 85), [44, 148, 121, 255]);
    assert_eq!(pixel(220, 140), [230, 120, 40, 255]);
    assert_eq!(pixel(33, 171), [127, 221, 250, 255]);
    assert_eq!(pixel(410, 200), [230, 67, 56, 255]);
    assert_eq!(pixel(359, 222), [0, 153, 255, 255]);
    assert_eq!(pixel(360, 222), [32, 36, 40, 255]);
}

#[test]
fn marquee_respects_hidden_rows_time_edges_minimum_width_and_batch_count() {
    let mut canvas = Canvas::new();
    let mut v = view(100, 100, 100);
    v.rows = vec![
        row("S", ORIGINAL, 34.),
        row("hidden", ORIGINAL, -26.),
        row("S", TRANSLATION, 74.),
    ];
    canvas.view = Some(v);
    for key in ["S", "hidden"] {
        canvas
            .scene
            .update(
                key.into(),
                vec![
                    ("before".into(), 0, 100, true),
                    ("line".into(), 110, 140, true),
                    ("after".into(), 200, 250, true),
                ],
                vec![],
                vec![],
                true,
                &mut canvas.atlas,
            )
            .unwrap();
    }
    let rect = [-120., -40., 310., 220.];
    assert_eq!(canvas.marquee(rect), [("S".to_owned(), "line".to_owned())]);
    assert_eq!(canvas.marquee_counts(rect), [("S".to_owned(), 1)]);
    assert!(canvas.marquee([40., 36., 50., 100.]).is_empty());
    assert!(canvas.marquee([8., 74., 35., 30.]).is_empty());
    let v = canvas.view.as_mut().unwrap();
    v.duration = 100000;
    assert_eq!(canvas.marquee([0.5, 40., 0.1, 10.]).len(), 2);
    for x in 0..200 {
        let rect = [x as f32 / 10. - 1., 34., 0.51, 30.];
        let count = canvas
            .marquee_counts(rect)
            .iter()
            .map(|(_, n)| n)
            .sum::<usize>();
        assert_eq!(count, canvas.marquee(rect).len());
    }
}

#[test]
fn snap_keeps_shared_edges_and_excludes_moving_set() {
    let mut s = Scene::default();
    let mut a = Atlas::default();
    s.update(
        "S".into(),
        vec![
            ("a".into(), 0, 100, true),
            ("b".into(), 100, 120, true),
            ("c".into(), 121, 160, false),
            ("d".into(), 180, 205, false),
        ],
        vec![],
        vec![],
        true,
        &mut a,
    )
    .unwrap();
    let ix = &s.lanes["S"].index;
    assert_eq!(ix.nearest(102, 5, &[]), ["a", "b"]);
    assert_eq!(ix.nearest(130, 55, &["c".into()]), ["b", "d"]);
    assert!(ix.nearest(170, 9, &[]).is_empty());
}

#[test]
fn placeholder_source_change_and_filmstrip_grid() {
    let mut s = Scene::default();
    let mut a = Atlas::default();
    let mut f = Frame::default();
    let mut v = view(200, 0, 4000);
    v.rows[2].height = 57.;
    s.update(
        "V".into(),
        vec![("clip".into(), 0, 4000, false)],
        vec![],
        vec![("clip".into(), "film".into(), 340., 4340., 0.)],
        true,
        &mut a,
    )
    .unwrap();
    s.update(
        "S".into(),
        vec![("line".into(), 0, 4000, false)],
        vec![],
        vec![],
        true,
        &mut a,
    )
    .unwrap();
    s.selection.active = "line".into();
    f.compose(&s, &v, &mut a);
    assert!(
        f.requests
            .iter()
            .any(|key| key.0 == TRANSLATION && key.2 == "line")
    );
    let times = f
        .requests
        .iter()
        .filter(|key| key.0 == THUMB)
        .map(|key| (key.3, key.4))
        .collect::<Vec<_>>();
    assert_eq!(times, [(2000, 2000), (4000, 2000)]);
    let title = Key(VIDEO, "V".into(), "clip".into(), 0, 0);
    a.allocate(title.clone(), 1, 1, 4).unwrap();
    s.update(
        "V".into(),
        vec![],
        vec![],
        vec![("clip".into(), "other".into(), 0., 4000., 0.)],
        false,
        &mut a,
    )
    .unwrap();
    assert!(a.lookup(&title).is_none());
}

#[test]
fn hour_crossing_and_subsecond_ticks_keep_their_precision() {
    use crate::paint::timestamp;
    assert_eq!(timestamp(3_599_900, false, true), "59:59.900");
    assert_eq!(timestamp(3_600_000, false, true), "1:00:00.000");
    assert_eq!(timestamp(10_800_100, false, true), "3:00:00.100");
    assert_eq!(timestamp(10_800_200, false, true), "3:00:00.200");
    assert_eq!(timestamp(10_800_200, false, false), "3:00:00");
    assert_eq!(timestamp(10_800_200, true, true), "03:00:00.200");
}

#[test]
fn moving_badge_and_snap_hide_only_whole_tick_labels() {
    let scene = Scene::default();
    let mut a = Atlas::default();
    for ch in "0123456789:.".chars() {
        let key = atlas::Key(atlas::DIGIT, "".into(), ch.to_string().into(), 0, 0);
        a.allocate(key, 10, 14, 10 * 14 * 4).unwrap();
    }
    let mut f = Frame::default();
    let mut v = view(2200, 10_800_000, 1200);
    v.scale = 1.75;
    v.minor = 50;
    v.major = 100;
    f.compose(&scene, &v, &mut a);
    let before = bytemuck::cast_slice::<_, u8>(&f.quads).to_vec();
    let middle = v.width as f32 * 500. / 1200.;
    let visible_digits = |frame: &Frame| {
        let glyphs: Vec<_> = frame
            .quads
            .iter()
            .filter(|q| q.colors[0] == v.colors[4] && q.tile[2] > 0.)
            .collect();
        assert!(!glyphs.is_empty());
        assert_eq!(glyphs.len() % "3:00:00.000".len(), 0);
        glyphs
            .iter()
            .filter(|q| (q.rect[0] + q.rect[2] / 2. - middle).abs() <= 74.)
            .count()
    };
    for (ms, snap, expected) in [
        (440, None, 0),
        (900, None, 11),
        (900, Some(v.start + 500), 0),
        (900, None, 11),
    ] {
        f.overlay(&scene, &v, &mut a, v.start + ms, snap, None);
        assert_eq!(visible_digits(&f), expected);
        assert_eq!(bytemuck::cast_slice::<_, u8>(&f.quads[..f.base]), before);
    }
}

#[test]
fn narrow_view_keeps_cursor_without_a_truncated_or_empty_badge() {
    let scene = Scene::default();
    let mut atlas = Atlas::default();
    let mut frame = Frame::default();
    let v = view(75, 0, 1000);
    frame.compose(&scene, &v, &mut atlas);
    frame.overlay(&scene, &v, &mut atlas, 300, None, None);
    assert_eq!(frame.quads.len(), frame.base + 1);
    assert_eq!(frame.quads[frame.base].rect[3], v.height as f32);
}
