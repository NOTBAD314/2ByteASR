//! What is asked for by name is what comes back: pixel layouts, brushes and strokes.
use tb_paint::{Layout, Painter};

const STROKE: &str = r##"{"v": 1, "tool": "ink", "color": "#c02040", "size": 18.0,
    "samples": [[640, 640, 900, 0, 0, 0, 0], [2560, 2560, 900, 0, 0, 0, 10], [4480, 1920, 900, 0, 0, 0, 10]]}"##;

#[test]
fn every_layout_is_found_by_its_own_name() {
    let found: Vec<_> = Layout::NAMES.iter().map(|name| Layout::from_name(name)).collect();
    assert_eq!(found, [Some(Layout::BgraStraight), Some(Layout::RgbaPremul), Some(Layout::BgraPremul)]);
    for name in Layout::NAMES {
        assert_eq!(Layout::from_name(name).unwrap().name(), name);
    }
    for name in ["", "bgra", "BGRA_STRAIGHT", "rgba_straight"] {
        assert_eq!(Layout::from_name(name), None, "{name}");
    }
}

#[test]
fn a_brush_and_a_stroke_are_there_once_registered_and_not_before() {
    let painter = Painter::default();
    let brush = r#"{"version": 3, "settings": {"radius_logarithmic": {"base_value": 1.5, "inputs": {}}}}"#;
    assert!(!painter.has_brush("round") && !painter.has_stroke("line"));
    painter.register_brush("round", brush).unwrap();
    assert!(painter.has_brush("round") && !painter.has_brush("line") && !painter.has_stroke("round"));
    painter.register_stroke("line", STROKE).unwrap();
    assert!(painter.has_stroke("line") && !painter.has_stroke("other") && !painter.has_brush("line"));
    // A refused brush or stroke is not there.
    assert!(painter.register_brush("broken", "{").is_err() && !painter.has_brush("broken"));
    assert!(painter.register_stroke("broken", "{}").is_err() && !painter.has_stroke("broken"));
}

#[test]
fn each_layout_puts_the_colours_where_its_name_says() {
    let painter = Painter::default();
    painter.register_stroke("line", STROKE).unwrap();
    let frame = r#"{"v": 1, "size": [80, 50], "strokes": ["line"]}"#;
    let draw = |name: &str| painter.render(frame, 80, 50, Layout::from_name(name).unwrap()).unwrap();
    let (straight, rgba, bgra) = (draw("bgra_straight"), draw("rgba_premul"), draw("bgra_premul"));
    let solid = straight.chunks_exact(4).position(|pixel| pixel[3] == 255).expect("the stroke is opaque somewhere") * 4;
    assert_eq!(straight[solid..solid + 4], [0x40, 0x20, 0xc0, 255]);
    assert_eq!(rgba[solid..solid + 4], [0xc0, 0x20, 0x40, 255]);
    assert_eq!(bgra[solid..solid + 4], [0x40, 0x20, 0xc0, 255]);
    let swapped: Vec<u8> = bgra.chunks_exact(4).flat_map(|p| [p[2], p[1], p[0], p[3]]).collect();
    assert_eq!(rgba, swapped);
}
