//! Strokes that need more than themselves: brushes that smudge the layer below, and clone stamps.

use serde_json::{Value, json};

use crate::tests::{CHALK, SIZE, draw, frame, painted, stroke, wave};
use crate::{Layout, Painter, PenEvent};

/// Takes colour up quickly and leaves it slowly, a little scattered.
const FINGER: &str = r#"{"version": 3, "settings": {"smudge": {"base_value": 1, "inputs": {}},
    "smudge_length": {"base_value": 0.5, "inputs": {}}, "hardness": {"base_value": 0.6, "inputs": {}},
    "dabs_per_actual_radius": {"base_value": 3, "inputs": {}}, "offset_by_random": {"base_value": 0.2, "inputs": {}}}}"#;
/// Half its own colour, half the layer's, looking further out than it paints.
const WET: &str = r#"{"version": 3, "settings": {"smudge": {"base_value": 0.5, "inputs": {"pressure": [[0, 0.4], [1, 0]]}},
    "smudge_length": {"base_value": 0.8, "inputs": {}}, "smudge_length_log": {"base_value": 2, "inputs": {}},
    "smudge_radius_log": {"base_value": 0.7, "inputs": {}}, "opaque": {"base_value": 0.6, "inputs": {}},
    "change_color_v": {"base_value": 0, "inputs": {"random": [[0, -0.1], [1, 0.1]]}}}}"#;
/// Mixes like pigment, sampling a random few pixels.
const PIGMENT: &str = r#"{"version": 3, "settings": {"smudge": {"base_value": 0.7, "inputs": {}},
    "smudge_length": {"base_value": 0.6, "inputs": {}}, "paint_mode": {"base_value": 0.8, "inputs": {}},
    "opaque": {"base_value": 0.8, "inputs": {}}, "eraser": {"base_value": 0.1, "inputs": {}}}}"#;

const SIDE: (u32, u32) = (260, 170);

/// A picture whose every pixel says where it is: b = x, g = y, with a half transparent band.
fn picture(shift: u32) -> Vec<u8> {
    let (width, height) = SIDE;
    (0..height).flat_map(|y| (0..width).map(move |x| (x, y))).flat_map(|(x, y)| {
        let alpha = if (100..140).contains(&x) { 128 } else { 255 };
        [(x % 256) as u8, y as u8, ((x * 3 + y * 5 + shift) % 256) as u8, alpha]
    }).collect()
}

fn painter(strokes: &[(&str, Value)]) -> Painter {
    let painter = Painter::default();
    for (key, brush) in [("chalk", CHALK), ("finger", FINGER), ("wet", WET), ("pigment", PIGMENT)] {
        painter.register_brush(key, brush).unwrap();
    }
    for (key, shift) in [("a", 0), ("b", 90)] {
        painter.register_picture(key, SIDE.0, SIDE.1, picture(shift)).unwrap();
    }
    for (key, stroke) in strokes {
        painter.register_stroke(key, &stroke.to_string()).unwrap();
    }
    painter
}

fn with(mut base: Value, over: Value) -> Value {
    for (key, field) in over.as_object().unwrap() {
        base[key] = field.clone();
    }
    base
}

fn kinds() -> Vec<(&'static str, Value)> {
    let smudge = |brush: &str, over: Value| stroke(with(json!({"tool": "brush", "brush": brush, "seed": 5, "size": 36.0}), over));
    let clone = |over: Value| stroke(with(json!({"tool": "clone", "offset": [-700, 333], "size": 40.0, "hardness": 0.4}), over));
    vec![
        ("finger", smudge("finger", json!({}))),
        ("finger-faint", smudge("finger", json!({"opacity": 0.5}))),
        ("finger-buildup", smudge("finger", json!({"opacity": 0.5, "buildup": true}))),
        ("finger-locked", smudge("finger", json!({"blend": "lock_alpha"}))),
        ("wet", smudge("wet", json!({}))),
        ("wet-erase", smudge("wet", json!({"blend": "erase", "opacity": 0.7}))),
        ("pigment", smudge("pigment", json!({}))),
        ("pigment-small", smudge("pigment", json!({"size": 3.0}))),
        ("clone", clone(json!({}))),
        ("clone-whole", clone(json!({"offset": [640, -128], "opacity": 0.6}))),
        ("clone-buildup", clone(json!({"buildup": true, "opacity": 0.4}))),
        ("clone-chalk", clone(json!({"brush": "chalk", "seed": 9}))),
        ("clone-locked", clone(json!({"blend": "lock_alpha"}))),
    ]
}

/// The way a frame names it: a clone stamp with its picture.
fn part(name: &str, key: &str, more: Value) -> Value {
    let mut value = with(json!({"key": key}), more);
    if name.starts_with("clone") {
        value["source"] = json!("a");
    }
    value
}

/// Something to smudge: lines across the way of every stroke.
fn ground() -> Vec<(String, Value)> {
    let colors = ["#c02040", "#2060c0", "#f0d020", "#208040"];
    (0..8)
        .map(|index| {
            let x = 30 + index * 32;
            let line: Vec<[i64; 7]> = (0..20).map(|step| [x * 64, (10 + step * 9) * 64, 700, 0, 0, 0, 8]).collect();
            (format!("line{index}"), stroke(json!({"samples": line, "size": 16.0, "color": colors[index as usize % 4], "opacity": if index % 3 == 2 { 0.5 } else { 1.0 }})))
        })
        .collect()
}

fn with_ground(strokes: &[(&str, Value)]) -> Vec<(String, Value)> {
    ground().into_iter().chain(strokes.iter().map(|(key, value)| ((*key).to_owned(), value.clone()))).collect()
}

fn painter_on_ground(strokes: &[(&str, Value)]) -> Painter {
    let all = with_ground(strokes);
    painter(&all.iter().map(|(key, value)| (key.as_str(), value.clone())).collect::<Vec<_>>())
}

fn lines() -> Vec<Value> {
    ground().into_iter().map(|(key, _)| json!(key)).collect()
}

fn on_ground(parts: &[Value]) -> Value {
    json!(lines().into_iter().chain(parts.iter().cloned()).collect::<Vec<_>>())
}

#[test]
fn the_same_bytes_with_and_without_what_was_kept() {
    let kinds = kinds();
    let cached = painter_on_ground(&kinds);
    let uncached = painter_on_ground(&kinds);
    uncached.set_budget(0);
    let parts: Vec<Value> = kinds.iter().map(|(name, _)| part(name, name, json!({}))).collect();
    let mut before = draw(&cached, on_ground(&[]));
    for count in 1..=parts.len() {
        let shown = on_ground(&parts[..count]);
        let first = draw(&cached, shown.clone());
        assert!(first != before, "{} changes nothing", kinds[count - 1].0);
        assert!(first == draw(&cached, shown.clone()), "{count}: drawn again");
        assert!(first == draw(&uncached, shown), "{count}: without the cache");
        before = first;
    }
    // Taking one out of the middle changes all that lies above it.
    for gone in 0..parts.len() {
        let rest: Vec<Value> = parts.iter().enumerate().filter(|(index, _)| *index != gone).map(|(_, part)| part.clone()).collect();
        assert!(draw(&cached, on_ground(&rest)) == draw(&uncached, on_ground(&rest)), "without {}", kinds[gone].0);
    }
    assert_eq!(uncached.stats().tiles, 0);
}

#[test]
fn a_long_pile_of_smudges_agrees_with_and_without_steps() {
    let mut strokes = Vec::new();
    for index in 0..45i64 {
        let samples: Vec<[i64; 7]> = wave(40, 200.0).iter().map(|[x, y, p, a, b, c, d]| [x + index % 7 * 400, y + (index * 13 % 9 - 4) * 600, *p, *a, *b, *c, *d]).collect();
        let over = match index % 4 {
            0 => json!({"size": 10.0}),
            1 => json!({"tool": "clone", "offset": [index * 17, 5]}),
            _ => json!({"tool": "brush", "brush": if index % 2 == 0 { "finger" } else { "wet" }, "seed": index, "opacity": if index % 5 == 0 { 0.6 } else { 1.0 }}),
        };
        strokes.push((format!("{}{index}", if index % 4 == 1 { "clone" } else { "s" }), stroke(with(over, json!({"samples": samples})))));
    }
    let list: Vec<(&str, Value)> = strokes.iter().map(|(key, value)| (key.as_str(), value.clone())).collect();
    let parts: Vec<Value> = list.iter().map(|(key, _)| part(key, key, json!({}))).collect();
    let cached = painter_on_ground(&list);
    let uncached = painter_on_ground(&list);
    uncached.set_budget(0);
    let small = painter_on_ground(&list);
    small.set_budget(3 << 20);
    let mut last = parts.clone();
    last[44]["until"] = json!(100);
    for shown in [&parts[..], &parts[..44], &parts[..20], &[&parts[..33], &parts[34..]].concat()[..], &last[..], &parts[..]] {
        let expected = draw(&uncached, on_ground(shown));
        assert!(draw(&cached, on_ground(shown)) == expected);
        assert!(draw(&small, on_ground(shown)) == expected);
    }
}

#[test]
fn a_prefix_is_what_the_shorter_stroke_does() {
    for (name, whole) in kinds() {
        let samples = wave(100, 240.0);
        for count in [7, 33, 64, 99, 100] {
            let short = with(whole.clone(), json!({"samples": samples[..count]}));
            let painter = painter_on_ground(&[("whole", whole.clone()), ("short", short)]);
            let until = (count as f64 - 1.0) * 8.0;
            let prefix = draw(&painter, on_ground(&[part(name, "whole", json!({"until": until}))]));
            assert!(prefix == draw(&painter, on_ground(&[part(name, "short", json!({}))])), "{name}: {count} samples");
        }
    }
}

#[test]
fn growing_frame_by_frame_is_the_same_as_at_once() {
    for (name, whole) in kinds() {
        let above = ("above", stroke(json!({"size": 12.0})));
        let cached = painter_on_ground(&[("s", whole.clone()), above.clone()]);
        let uncached = painter_on_ground(&[("s", whole), above]);
        uncached.set_budget(0);
        let order = (0..=26).chain([13, 5, 6, 26, 20]);
        for step in order {
            let shown = on_ground(&[part(name, "s", json!({"until": f64::from(step) * 31.3})), json!("above")]);
            assert!(draw(&cached, shown.clone()) == draw(&uncached, shown), "{name}: step {step}");
        }
        for (start, end) in [(0.0, 0.5), (0.2, 0.5), (0.2, 0.7), (0.6, 1.0)] {
            let shown = on_ground(&[part(name, "s", json!({"start": start, "end": end}))]);
            assert!(draw(&cached, shown.clone()) == draw(&uncached, shown), "{name}: {start}..{end}");
        }
        // Another layer below, the same piece of the stroke: nothing of before may show.
        let mut fewer = lines();
        fewer.remove(4);
        fewer.push(part(name, "s", json!({"until": 500})));
        draw(&cached, on_ground(&[part(name, "s", json!({"until": 400}))]));
        assert!(draw(&cached, json!(fewer)) == draw(&uncached, json!(fewer)), "{name}: other ground");
    }
}

#[test]
fn a_stroke_being_drawn_has_the_bytes_of_the_stored_one() {
    for (name, whole) in kinds() {
        for (record, batch) in [(json!({}), 1), (json!({"filter": "one_euro", "min_cutoff": 2.0, "beta": 0.01}), 3), (json!({"pressure": "simulate"}), 7)] {
            let painter = painter_on_ground(&[]);
            let mut style = whole.clone();
            style.as_object_mut().unwrap().remove("samples");
            let source = name.starts_with("clone").then_some("a");
            let mut session = painter.begin(&style.to_string(), &record.to_string(), &frame(on_ground(&[])), source, Layout::BgraStraight).unwrap();
            let mut seen = session.pixels().to_vec();
            let events: Vec<PenEvent> = (0..90)
                .map(|index| {
                    let t = f64::from(index) / 89.0;
                    PenEvent { x: 10.0 + 285.0 * t, y: 100.0 + (t * 9.0).sin() * 95.0, pressure: 0.2 + 0.8 * t, tilt_x: 20.0 * t, tilt_y: 5.0, rotation: 0.0, time_ms: f64::from(index) * 6.7 }
                })
                .collect();
            let mut check = |now: &[u8], rect: Option<crate::Rect>| {
                for (index, (a, b)) in seen.chunks_exact(4).zip(now.chunks_exact(4)).enumerate() {
                    let (x, y) = ((index % SIZE.0 as usize) as i32, (index / SIZE.0 as usize) as i32);
                    let inside = rect.is_some_and(|rect| x >= rect.x0 && x < rect.x1 && y >= rect.y0 && y < rect.y1);
                    assert!(inside || a == b, "{name}: ({x}, {y}) changed outside {rect:?}");
                }
                seen.copy_from_slice(now);
            };
            for events in events.chunks(batch) {
                let rect = session.add(events).unwrap();
                check(session.pixels(), rect);
            }
            let rect = session.finish();
            check(session.pixels(), rect);
            let samples: Value = serde_json::from_str(&session.samples()).unwrap();
            painter.register_stroke("new", &with(whole.clone(), json!({"samples": samples})).to_string()).unwrap();
            assert!(seen == draw(&painter, on_ground(&[part(name, "new", json!({}))])), "{name} {record} {batch}");
        }
    }
}

#[test]
fn smudging_carries_colour_and_makes_none() {
    let painter = painter_on_ground(&[("finger", kinds()[0].1.clone())]);
    assert_eq!(painted(&draw(&painter, json!(["finger"]))), 0, "nothing below, nothing to smudge");
    let (before, after) = (draw(&painter, on_ground(&[])), draw(&painter, on_ground(&[json!("finger")])));
    // Between two lines, where there was no paint, there is now some.
    let most = before.chunks_exact(4).zip(after.chunks_exact(4)).filter(|(before, _)| before[3] == 0).map(|(_, after)| after[3]).max();
    assert!(most > Some(60), "{most:?}");
}

#[test]
fn the_layers_edge_is_not_smudged_in() {
    // A layer full of one colour stays that colour up to its border.
    let full: Vec<[i64; 7]> = (0..30).map(|row| [64 * 64, (row * 10 - 50) * 64, 1024, 0, 0, 0, 8]).collect();
    let edge: Vec<[i64; 7]> = (0..60).map(|index| [(2 + index % 7) * 64, index * 200, 1024, 0, 0, 0, 8]).collect();
    let painter = painter(&[
        ("full", stroke(json!({"size": 200.0, "samples": full, "ink": {"streamline": 0}}))),
        ("edge", stroke(json!({"tool": "brush", "brush": "finger", "size": 40.0, "samples": edge}))),
    ]);
    let (before, after) = (draw(&painter, json!(["full"])), draw(&painter, json!(["full", "edge"])));
    // The left part, where the brush goes over the border; all of it was covered.
    let left = |pixels: &[u8]| (10..150).map(|y| pixels[y * SIZE.0 as usize * 4 + 3]).min();
    assert_eq!(left(&before), Some(255));
    assert!(left(&after) >= Some(254), "{:?}", left(&after));
}

#[test]
fn a_clone_stamp_copies_the_source_pixel_by_pixel() {
    let solid = |offset: [i64; 2]| {
        stroke(json!({"tool": "clone", "hardness": 1.0, "size": 60.0, "offset": offset, "samples": wave(60, 200.0)}))
    };
    let painter = painter(&[("whole", solid([20 * 64, -11 * 64])), ("half", solid([20 * 64 + 32, -11 * 64])), ("out", solid([400 * 64, 0]))]);
    let source = picture(0);
    let at = |pixels: &[u8], x: usize, y: usize, width: usize| <[u8; 4]>::try_from(&pixels[(y * width + x) * 4..][..4]).unwrap();
    let pixels = draw(&painter, json!([{"key": "whole", "source": "a"}]));
    let mut compared = 0;
    for y in 11..160 {
        for x in 0..240 {
            let (found, expected) = (at(&pixels, x, y, 300), at(&source, x + 20, y - 11, SIDE.0 as usize));
            if found[3] >= expected[3] {
                assert!(found.iter().zip(expected).all(|(a, b)| a.abs_diff(b) <= u8::from(expected[3] < 255)), "({x}, {y}) {found:?} {expected:?}");
                compared += 1;
            }
        }
    }
    assert!(compared > 4000, "{compared}");
    let half = draw(&painter, json!([{"key": "half", "source": "a"}]));
    let (found, left, right) = (at(&half, 60, 148, 300), at(&source, 80, 137, SIDE.0 as usize), at(&source, 81, 137, SIDE.0 as usize));
    assert!(found[3] == 255 && (0..3).all(|c| (f64::from(found[c]) - (f64::from(left[c]) + f64::from(right[c])) / 2.0).abs() <= 1.0), "{found:?} {left:?} {right:?}");
    assert_eq!(painted(&draw(&painter, json!([{"key": "out", "source": "a"}]))), 0, "outside the source there is nothing");
    // Another picture under the same stroke.
    assert!(pixels != draw(&painter, json!([{"key": "whole", "source": "b"}])));
    assert!(pixels == draw(&painter, json!([{"key": "whole", "source": "a"}])));
    // The same key with other bytes after forgetting: never the old picture.
    assert_eq!(painter.forget_pictures(Some(&["a".to_owned(), "gone".to_owned()])), 1);
    assert!(painter.render(&frame(json!([{"key": "whole", "source": "a"}])), 10, 10, Layout::BgraStraight).unwrap_err().to_string().contains("picture \"a\""));
    painter.register_picture("a", SIDE.0, SIDE.1, picture(50)).unwrap();
    assert!(pixels != draw(&painter, json!([{"key": "whole", "source": "a"}])));
}

#[test]
fn bad_input_is_refused_with_the_field() {
    let painter = painter(&[("ink", stroke(json!({}))), ("clone", stroke(json!({"tool": "clone", "offset": [0, 0]})))]);
    let why = |over: Value| painter.register_stroke("x", &stroke(over).to_string()).unwrap_err().to_string();
    assert!(why(json!({"tool": "clone"})).contains("stroke.offset"));
    assert!(why(json!({"tool": "clone", "offset": [0.5, 1]})).contains("stroke.offset"));
    assert!(why(json!({"tool": "clone", "offset": [0, 99_000_000]})).contains("stroke.offset"));
    assert!(why(json!({"tool": "clone", "offset": [0, 0], "hardness": 2})).contains("stroke.hardness"));
    assert!(why(json!({"tool": "clone", "offset": [0, 0], "brush": "finger"})).contains("stroke.brush"));
    assert!(why(json!({"tool": "clone", "offset": [0, 0], "blend": "erase"})).contains("stroke.blend"));
    let render = |part: Value| painter.render(&frame(json!([part])), 10, 10, Layout::RgbaPremul).unwrap_err().to_string();
    assert!(render(json!("clone")).contains("needs a source"));
    assert!(render(json!({"key": "clone", "source": "gone"})).contains("picture \"gone\""));
    assert!(render(json!({"key": "ink", "source": "a"})).contains("only a clone"));
    let register = |width: u32, height: u32, bytes: usize| painter.register_picture("new", width, height, vec![0; bytes]).unwrap_err().to_string();
    assert!(register(10, 10, 399).contains("400 bytes"));
    assert!(register(0, 10, 0).contains("size") || !register(0, 10, 0).is_empty());
    assert!(painter.begin(r#"{"v": 1, "tool": "clone", "size": 5, "offset": [0, 0]}"#, "{}", &frame(json!([])), None, Layout::RgbaPremul).is_err());
    let info: Value = serde_json::from_str(&painter.register_brush("finger", FINGER).unwrap()).unwrap();
    assert_eq!(info["smudge"], json!(true));
}

#[test]
fn absurd_smudges_end_instead_of_running_for_minutes() {
    let started = std::time::Instant::now();
    let far: Vec<[i64; 7]> = (0..200).map(|index| [if index % 2 == 0 { -60_000_000 } else { 60_000_000 }, 6000 - index * 30, 1024, 0, 0, 0, 1]).collect();
    let here: Vec<[i64; 7]> = (0..2000).map(|index| [(index * 37 % 300) * 64, (index * 91 % 200) * 64, 1024, 0, 0, 0, 8]).collect();
    let painter = painter(&[
        ("far", stroke(json!({"tool": "brush", "brush": "wet", "samples": far, "size": 2000.0}))),
        ("here", stroke(json!({"tool": "brush", "brush": "pigment", "samples": here, "size": 2.0}))),
    ]);
    draw(&painter, json!(["far", "here"]));
    assert!(started.elapsed().as_secs() < 60, "{:?}", started.elapsed());
}
