//! What a stroke's settings do to the pixels: opacity, recolouring, taps, onion tints and what
//! stays registered.
use serde_json::{json, Value};
use tb_paint::{Layout, Painter, PenEvent};

const SIDE: u32 = 120;
/// A round tip whose size follows how hard the pen is pressed.
const BRUSH: &str = r#"{"version": 3, "settings": {
    "opaque": {"base_value": 1.0, "inputs": {}}, "hardness": {"base_value": 0.9, "inputs": {}},
    "dabs_per_actual_radius": {"base_value": 4.0, "inputs": {}},
    "radius_logarithmic": {"base_value": 2.3, "inputs": {"pressure": [[0.0, -2.5], [1.0, 0.0]]}}}}"#;

fn painter() -> Painter {
    let painter = Painter::default();
    painter.register_brush("round", BRUSH).unwrap();
    painter
}

fn line(y: i64, over: Value) -> Value {
    let samples: Vec<[i64; 7]> = (0..25).map(|step| [(20 + step * 3) * 64, y * 64, 1024, 0, 0, 0, if step == 0 { 0 } else { 8 }]).collect();
    let mut stroke = json!({"v": 1, "tool": "brush", "brush": "round", "color": "#c02040", "size": 16.0, "samples": samples});
    for (key, value) in over.as_object().unwrap() {
        stroke[key] = value.clone();
    }
    stroke
}

/// R, G, B, A with premultiplied alpha.
fn draw(painter: &Painter, strokes: &[(&str, Value)]) -> Vec<[u8; 4]> {
    for (key, stroke) in strokes {
        painter.register_stroke(key, &stroke.to_string()).unwrap();
    }
    let keys: Vec<&str> = strokes.iter().map(|(key, _)| *key).collect();
    let frame = json!({"v": 1, "size": [SIDE, SIDE], "strokes": keys}).to_string();
    pixels(&painter.render(&frame, SIDE, SIDE, Layout::RgbaPremul).unwrap())
}

fn pixels(bytes: &[u8]) -> Vec<[u8; 4]> {
    bytes.chunks_exact(4).map(|pixel| [pixel[0], pixel[1], pixel[2], pixel[3]]).collect()
}

fn at(picture: &[[u8; 4]], x: u32, y: u32) -> [u8; 4] {
    picture[(y * SIDE + x) as usize]
}

#[test]
fn a_brush_stroke_is_as_strong_as_its_opacity() {
    for buildup in [false, true] {
        let strength = |opacity: f64| {
            let picture = draw(&painter(), &[("s", line(60, json!({"opacity": opacity, "buildup": buildup})))]);
            u32::from(picture.iter().map(|pixel| pixel[3]).max().unwrap())
        };
        assert!(strength(1.0) >= 250, "buildup {buildup}");
        assert!(strength(0.1) < strength(0.4) && strength(0.4) <= strength(1.0), "buildup {buildup}");
        assert_eq!(strength(0.0), 0, "buildup {buildup}");
    }
    let picture = draw(&painter(), &[("s", line(60, json!({"opacity": 0.4})))]);
    assert!((at(&picture, 60, 60)[3] as i32 - 102).abs() <= 2, "without build-up the opacity is exact");
}

#[test]
fn recolouring_paints_only_where_something_is_and_keeps_its_shape() {
    let below = line(60, json!({"opacity": 0.6}));
    let recolour = |y| line(y, json!({"blend": "lock_alpha", "color": "#2060ff", "size": 40.0}));
    let plain = draw(&painter(), &[("below", below.clone())]);
    let changed = draw(&painter(), &[("below", below), ("over", recolour(60))]);
    for (before, after) in plain.iter().zip(&changed) {
        assert!((i32::from(before[3]) - i32::from(after[3])).abs() <= 1, "{before:?} became {after:?}");
    }
    let (before, after) = (at(&plain, 60, 60), at(&changed, 60, 60));
    assert!(before[0] > before[2] && after[2] > after[0], "{before:?} became {after:?}");
    assert!(draw(&painter(), &[("alone", recolour(60))]).iter().all(|pixel| pixel[3] == 0));
}

#[test]
fn recolouring_with_build_up_never_paints_outside_either() {
    let below = line(60, json!({"opacity": 0.6}));
    let recolour = line(60, json!({"blend": "lock_alpha", "buildup": true, "opacity": 0.5, "color": "#2060ff", "size": 40.0}));
    let plain = draw(&painter(), &[("below", below.clone())]);
    let changed = draw(&painter(), &[("below", below), ("over", recolour.clone())]);
    for (before, after) in plain.iter().zip(&changed) {
        assert!((i32::from(before[3]) - i32::from(after[3])).abs() <= 1, "{before:?} became {after:?}");
    }
    let (before, after) = (at(&plain, 60, 60), at(&changed, 60, 60));
    assert!(before[0] > before[2] && after[2] > after[0], "{before:?} became {after:?}");
    assert!(draw(&painter(), &[("alone", recolour)]).iter().all(|pixel| pixel[3] == 0));
}

#[test]
fn recolouring_mixes_by_its_opacity_whatever_is_below() {
    for (below, over) in [(1.0, 1.0), (1.0, 0.5), (0.6, 0.5), (0.3, 1.0), (0.5, 0.25)] {
        let under = line(60, json!({"opacity": below, "color": "#804020"}));
        let recolour = line(60, json!({"blend": "lock_alpha", "color": "#2060ff", "size": 40.0, "opacity": over}));
        let before = at(&draw(&painter(), &[("below", under.clone())]), 60, 60);
        let after = at(&draw(&painter(), &[("below", under), ("over", recolour)]), 60, 60);
        for (channel, new) in [0x20, 0x60, 0xff].into_iter().enumerate() {
            let wanted = f64::from(before[channel]) * (1.0 - over) + f64::from(new) * f64::from(before[3]) / 255.0 * over;
            assert!((f64::from(after[channel]) - wanted).abs() <= 1.6, "{before:?} became {after:?} with {over}");
        }
    }
}

#[test]
fn a_tap_is_as_big_as_it_was_pressed_hard() {
    // The pen has already let go when the last sample comes, so that one has no pressure.
    let ink = |hardest: i64| {
        let samples = [[60 * 64, 60 * 64, hardest, 0, 0, 0, 0], [60 * 64, 60 * 64, 0, 0, 0, 0, 4]];
        let picture = draw(&painter(), &[("tap", line(60, json!({"samples": samples})))]);
        picture.iter().map(|pixel| u32::from(pixel[3])).sum::<u32>()
    };
    let (light, hard) = (ink(200), ink(1024));
    assert!(light > 0 && hard > light * 2, "{light} and {hard}");
}

#[test]
fn a_tap_is_where_the_pen_was() {
    for (x, y) in [(60.5, 60.5), (20.0, 90.25), (101.75, 33.0)] {
        let place = |step: i64| json!([(x * 64.0) as i64, (y * 64.0) as i64, 900, 0, 0, 0, step]);
        let picture = draw(&painter(), &[("tap", line(60, json!({"samples": [place(0), place(4)]})))]);
        let (mut all, mut sum_x, mut sum_y) = (0.0, 0.0, 0.0);
        for (index, pixel) in picture.iter().enumerate() {
            let weight = f64::from(pixel[3]);
            all += weight;
            sum_x += weight * (f64::from(index as u32 % SIDE) + 0.5);
            sum_y += weight * (f64::from(index as u32 / SIDE) + 0.5);
        }
        assert!((sum_x / all - x).abs() < 0.2 && (sum_y / all - y).abs() < 0.2, "{} {} is not {x} {y}", sum_x / all, sum_y / all);
    }
}

#[test]
fn what_was_drawn_can_be_stored_however_far_outside_the_pen_went() {
    for (x, y) in [(200.0, 60.0), (1e8, 60.0), (60.0, -1e15)] {
        let painter = painter();
        let mut style = line(60, json!({"size": 90.0}));
        style.as_object_mut().unwrap().remove("samples");
        let empty = json!({"v": 1, "size": [SIDE, SIDE], "strokes": []}).to_string();
        let mut live = painter.begin(&style.to_string(), "{}", &empty, None, Layout::RgbaPremul).unwrap();
        let event = |x, y, time_ms| PenEvent { x, y, pressure: 1.0, tilt_x: 0.0, tilt_y: 0.0, rotation: 0.0, time_ms };
        live.add(&[event(60.0, 60.0, 0.0), event(x, y, 8.0)]).unwrap();
        live.finish();
        style["samples"] = serde_json::from_str(&live.samples()).unwrap();
        let there = style["samples"][1].clone();
        assert!((there[0].as_f64().unwrap() / 64.0 - x.clamp(-1e6, 1e6)).abs() < 1.0, "{there} for {x}");
        assert!((there[1].as_f64().unwrap() / 64.0 - y.clamp(-1e6, 1e6)).abs() < 1.0, "{there} for {y}");
        assert_eq!(draw(&painter, &[("stored", style)]), pixels(live.pixels()), "{x} {y}");
    }
}

#[test]
fn an_onion_skin_is_tinted_evenly_up_to_its_soft_edge() {
    let painter = painter();
    painter.register_stroke("s", &line(60, json!({"color": "#804020"})).to_string()).unwrap();
    let skin = |amount: f64| {
        let text = json!({"v": 1, "size": [SIDE, SIDE], "skins": [{"strokes": ["s"], "opacity": 1.0, "tint": [0.0, 1.0, 0.5, amount]}]});
        pixels(&painter.render_onion(&text.to_string(), SIDE, SIDE, Layout::RgbaPremul).unwrap())
    };
    let (plain, tinted) = (skin(0.0), skin(0.25));
    let mut soft = 0;
    for (before, after) in plain.iter().zip(&tinted) {
        assert_eq!(before[3], after[3]);
        let alpha = f64::from(before[3]);
        soft += u32::from(before[3] > 20 && before[3] < 235);
        for (channel, tint) in [0.0, 1.0, 0.5].iter().enumerate() {
            let wanted = f64::from(before[channel]) * 0.75 + tint * alpha * 0.25;
            assert!((f64::from(after[channel]) - wanted).abs() <= 1.6, "{before:?} became {after:?}");
        }
    }
    assert!(soft > 20, "the edge is soft, {soft} pixels");
}

#[test]
fn pictures_and_strokes_are_there_until_they_are_forgotten() {
    let painter = painter();
    for key in ["a", "b", "c"] {
        painter.register_stroke(key, &line(60, json!({})).to_string()).unwrap();
        assert!(!painter.has_picture(key));
        painter.register_picture(key, 2, 2, vec![255; 16]).unwrap();
        assert!(painter.has_picture(key));
    }
    let named = ["a".to_string(), "nobody".to_string()];
    assert_eq!((painter.forget(Some(&named)), painter.forget_pictures(Some(&named))), (1, 1));
    assert!(!painter.has_stroke("a") && painter.has_stroke("b"));
    assert!(!painter.has_picture("a") && painter.has_picture("b"));
    assert_eq!((painter.forget(None), painter.forget_pictures(None)), (2, 2));
    assert!(!painter.has_stroke("b") && !painter.has_picture("c"));
    assert_eq!((painter.forget(None), painter.forget_pictures(None)), (0, 0));
    let frame = json!({"v": 1, "size": [SIDE, SIDE], "strokes": ["b"]}).to_string();
    assert!(painter.render(&frame, SIDE, SIDE, Layout::RgbaPremul).is_err());
}
