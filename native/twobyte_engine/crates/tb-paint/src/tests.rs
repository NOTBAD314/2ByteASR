use kurbo::Point;
use serde_json::{Value, json};

use crate::blend::{Blend, ONE, blend_pixel, covered, fixed};
use crate::ink::{self, Raw};
use crate::stroke::InkStyle;
use crate::{Error, Layout, Painter, PenEvent};

pub(crate) const SIZE: (u32, u32) = (300, 200);
/// A brush with random offsets, pressure and speed in it, from the application's own.
pub(crate) const CHALK: &str = include_str!("../../../vendor/hokusai/tests/fixtures/charcoal.myb");

pub(crate) fn wave(count: usize, width: f64) -> Vec<[i64; 7]> {
    (0..count)
        .map(|index| {
            let t = index as f64 / (count - 1) as f64;
            let x = 20.0 + width * t;
            let y = 100.0 + (t * std::f64::consts::TAU).sin() * 50.0;
            let p = (t * std::f64::consts::PI).sin().max(0.05);
            [(x * 64.0) as i64, (y * 64.0) as i64, (p * 1024.0) as i64, 10, -20, 0, if index == 0 { 0 } else { 8 }]
        })
        .collect()
}

pub(crate) fn stroke(over: Value) -> Value {
    let mut value = json!({"v": 1, "tool": "ink", "color": "#c02040", "size": 18.0, "samples": wave(100, 240.0)});
    for (key, field) in over.as_object().unwrap() {
        value[key] = field.clone();
    }
    value
}

pub(crate) fn painter(strokes: &[(&str, Value)]) -> Painter {
    let painter = Painter::default();
    painter.register_brush("chalk", CHALK).unwrap();
    for (key, stroke) in strokes {
        painter.register_stroke(key, &stroke.to_string()).unwrap();
    }
    painter
}

pub(crate) fn frame(strokes: Value) -> String {
    json!({"v": 1, "size": [SIZE.0, SIZE.1], "strokes": strokes}).to_string()
}

pub(crate) fn draw(painter: &Painter, strokes: Value) -> Vec<u8> {
    painter.render(&frame(strokes), SIZE.0, SIZE.1, Layout::BgraStraight).unwrap()
}

pub(crate) fn painted(pixels: &[u8]) -> usize {
    pixels.chunks_exact(4).filter(|pixel| pixel[3] != 0).count()
}

/// Every kind of stroke that goes through code of its own.
fn kinds() -> Vec<(&'static str, Value)> {
    let chalk = |over: Value| {
        let mut value = stroke(json!({"tool": "brush", "brush": "chalk", "seed": 7, "size": 30.0}));
        for (key, field) in over.as_object().unwrap() {
            value[key] = field.clone();
        }
        value
    };
    vec![
        ("ink", stroke(json!({}))),
        ("tapered", stroke(json!({"ink": {"taper_in": 40, "taper_out": 60, "thinning": 0.8}, "opacity": 0.6}))),
        ("chalk", chalk(json!({}))),
        ("faint", chalk(json!({"opacity": 0.5}))),
        ("buildup", chalk(json!({"buildup": true, "opacity": 0.5}))),
        ("eraser", chalk(json!({"blend": "erase", "size": 60.0}))),
        ("ink-eraser", stroke(json!({"blend": "erase", "size": 30.0, "opacity": 0.7}))),
        ("recolour", chalk(json!({"blend": "lock_alpha", "color": "#2060ff", "size": 50.0}))),
        ("eraser-buildup", chalk(json!({"blend": "erase", "buildup": true, "opacity": 0.4}))),
    ]
}

#[test]
fn freehand_outlines_match_the_original() {
    let cases: Vec<Value> = serde_json::from_str(include_str!("../tests/freehand.json")).unwrap();
    assert_eq!(cases.len(), 9);
    for (index, case) in cases.iter().enumerate() {
        let number = |key: &str| case[key].as_f64().unwrap();
        let points: Vec<[f64; 3]> = serde_json::from_value(case["points"].clone()).unwrap();
        let raw: Vec<Raw> = points.iter().map(|[x, y, p]| Raw { at: Point::new(*x, *y), pressure: *p }).collect();
        let style = InkStyle {
            thinning: number("thinning"),
            smoothing: number("smoothing"),
            streamline: number("streamline"),
            taper_in: number("taper_in"),
            taper_out: number("taper_out"),
        };
        let line = ink::line(&raw, style.streamline, number("size"), true);
        let mut actual: Vec<Point> = ink::outline(&line, number("size"), &style).points().collect();
        actual.dedup(); // a pointed end is in there twice, see `outline`
        let mut expected: Vec<Point> =
            serde_json::from_value::<Vec<[f64; 2]>>(case["outline"].clone()).unwrap().into_iter().map(|[x, y]| Point::new(x, y)).collect();
        expected.dedup();
        assert_eq!(actual.len(), expected.len(), "case {index}");
        let worst = actual.iter().zip(&expected).map(|(a, b)| a.distance(*b)).fold(0.0, f64::max);
        assert!(worst < 1e-9, "case {index}: {worst}");
    }
}

#[test]
fn the_same_frame_gives_the_same_bytes_however_it_comes_about() {
    let kinds = kinds();
    let names: Vec<&str> = kinds.iter().map(|(name, _)| *name).collect();
    let cached = painter(&kinds);
    let uncached = painter(&kinds);
    uncached.set_budget(0);
    for count in 1..=names.len() {
        let first = draw(&cached, json!(names[..count]));
        assert_eq!(first, draw(&cached, json!(names[..count])), "{count}: drawn again");
        assert_eq!(first, draw(&uncached, json!(names[..count])), "{count}: without the cache");
        assert!(painted(&first) > 0);
    }
    assert!(cached.stats().hits > 0 && uncached.stats().hits == 0);
}

#[test]
fn many_strokes_over_each_other_agree_with_and_without_steps() {
    let strokes: Vec<(String, Value)> = (0..40)
        .map(|index| (format!("s{index}"), stroke(json!({"tool": if index % 3 == 0 { "ink" } else { "brush" }, "brush": "chalk", "seed": index, "opacity": 0.5}))))
        .collect();
    let list: Vec<(&str, Value)> = strokes.iter().map(|(key, value)| (key.as_str(), value.clone())).collect();
    let names: Vec<&str> = list.iter().map(|(key, _)| *key).collect();
    let cached = painter(&list);
    let uncached = painter(&list);
    uncached.set_budget(0);
    for shown in [&names[..], &names[..39], &names[..20], &[&names[..33], &names[34..]].concat()[..]] {
        assert_eq!(draw(&cached, json!(shown)), draw(&uncached, json!(shown)));
    }
}

#[test]
fn a_prefix_is_what_the_shorter_stroke_draws() {
    for (name, whole) in kinds().into_iter().filter(|(name, _)| !name.contains("eraser") && *name != "recolour") {
        let samples = wave(100, 240.0);
        for count in [2, 7, 33, 64, 99, 100] {
            let mut short = whole.clone();
            short["samples"] = json!(samples[..count]);
            let painter = painter(&[("whole", whole.clone()), ("short", short)]);
            let until = (count as f64 - 1.0) * 8.0;
            let prefix = draw(&painter, json!([{"key": "whole", "until": until}]));
            let dabs = serde_json::from_str::<Value>(&painter.register_stroke("short", "").unwrap()).unwrap()["dabs"].as_u64().unwrap();
            if count == 2 && dabs == 1 {
                continue; // a finished tap gets a dab of its own, one still being drawn does not
            }
            assert_eq!(prefix, draw(&painter, json!(["short"])), "{name}: {count} samples");
        }
    }
}

#[test]
fn growing_frame_by_frame_is_the_same_as_at_once() {
    for (name, whole) in kinds() {
        let below = ("below", stroke(json!({"size": 90.0})));
        let cached = painter(&[below.clone(), ("s", whole.clone())]);
        let uncached = painter(&[below, ("s", whole)]);
        uncached.set_budget(0);
        for step in 0..=26 {
            let shown = json!(["below", {"key": "s", "until": f64::from(step) * 31.3}]);
            assert_eq!(draw(&cached, shown.clone()), draw(&uncached, shown), "{name}: step {step}");
        }
        for (start, end) in [(0.0, 0.5), (0.2, 0.5), (0.2, 0.7), (0.6, 1.0)] {
            let shown = json!(["below", {"key": "s", "start": start, "end": end}]);
            assert_eq!(draw(&cached, shown.clone()), draw(&uncached, shown), "{name}: {start}..{end}");
        }
    }
}

#[test]
fn a_stroke_being_drawn_has_the_bytes_of_the_stored_one() {
    for (name, whole) in kinds() {
        for record in [
            json!({}),
            json!({"filter": "one_euro", "min_cutoff": 2.0, "beta": 0.01}),
            json!({"filter": "string", "length": 12, "pressure": "simulate"}),
        ] {
            for batch in [1, 5] {
                let painter = painter(&[("below", stroke(json!({"size": 90.0})))]);
                let mut style = whole.clone();
                style.as_object_mut().unwrap().remove("samples");
                let mut session =
                    painter.begin(&style.to_string(), &record.to_string(), &frame(json!(["below"])), None, Layout::BgraStraight).unwrap();
                let mut seen = session.pixels().to_vec();
                assert_eq!(seen, draw(&painter, json!(["below"])));
                let check = |before: &mut Vec<u8>, session: &crate::Session, rect: Option<crate::Rect>| {
                    // Only pixels inside the box changed.
                    let now = session.pixels();
                    for (index, (a, b)) in before.chunks_exact(4).zip(now.chunks_exact(4)).enumerate() {
                        let (x, y) = ((index % SIZE.0 as usize) as i32, (index / SIZE.0 as usize) as i32);
                        let inside = rect.is_some_and(|rect| x >= rect.x0 && x < rect.x1 && y >= rect.y0 && y < rect.y1);
                        assert!(inside || a == b, "{name}: ({x}, {y}) changed outside {rect:?}");
                    }
                    before.copy_from_slice(now);
                };
                let events: Vec<PenEvent> = (0..90)
                    .map(|index| {
                        let t = f64::from(index) / 89.0;
                        PenEvent {
                            x: 30.0 + 230.0 * t + (t * 40.0).sin() * 2.0,
                            y: 100.0 + (t * 9.0).sin() * 60.0,
                            pressure: 0.2 + 0.8 * t,
                            tilt_x: 20.0 * t,
                            tilt_y: 5.0,
                            rotation: 370.0 * t,
                            time_ms: 5000.0 + f64::from(index) * 6.7,
                        }
                    })
                    .collect();
                for events in events.chunks(batch) {
                    let rect = session.add(events).unwrap();
                    check(&mut seen, &session, rect);
                }
                let rect = session.finish();
                check(&mut seen, &session, rect);
                let mut stored = whole.clone();
                stored["samples"] = serde_json::from_str(&session.samples()).unwrap();
                painter.register_stroke("new", &stored.to_string()).unwrap();
                let expected = draw(&painter, json!(["below", "new"]));
                assert!(seen == expected, "{name} {record} {batch}");
            }
        }
    }
}

#[test]
fn a_tap_leaves_a_mark() {
    for (name, whole) in kinds().into_iter().filter(|(_, value)| value.get("blend").is_none()) {
        let mut tap = whole.clone();
        tap["samples"] = json!([[6400, 6400, 700, 0, 0, 0, 0]]);
        let painter = painter(&[("tap", tap)]);
        let pixels = draw(&painter, json!(["tap"]));
        assert!(painted(&pixels) > 20, "{name}: {}", painted(&pixels));
        let alpha = |x: usize, y: usize| pixels[(y * SIZE.0 as usize + x) * 4 + 3];
        assert!((85..115).any(|x| (85..115).any(|y| alpha(x, y) > 0)), "{name}: not where the pen was");
    }
}

#[test]
fn ink_follows_the_pressure_and_comes_to_a_point() {
    let line = |pressure: i64, ink: Value| {
        let samples: Vec<[i64; 7]> = (0..50).map(|index| [(30 + index * 5) * 64, 6400, pressure, 0, 0, 0, 8]).collect();
        let painter = painter(&[("s", stroke(json!({"samples": samples, "size": 20.0, "ink": ink})))]);
        draw(&painter, json!(["s"]))
    };
    // Width of the line at a column: covered pixels, partly covered ones by their part.
    let width = |pixels: &[u8], x: usize| {
        (0..SIZE.1 as usize).map(|y| f64::from(pixels[(y * SIZE.0 as usize + x) * 4 + 3]) / 255.0).sum::<f64>()
    };
    let plain = json!({"thinning": 1.0, "streamline": 0});
    for (pressure, expected) in [(256, 10.0), (512, 20.0), (1024, 40.0)] {
        // size * (0.5 - thinning * (0.5 - pressure)) is the radius.
        let found = width(&line(pressure, plain.clone()), 150);
        assert!((found - expected).abs() < 0.15, "pressure {pressure}: {found}");
    }
    let tapered = line(512, json!({"thinning": 1.0, "streamline": 0, "taper_in": 100, "taper_out": 100}));
    let widths: Vec<f64> = (30..276).step_by(10).map(|x| width(&tapered, x)).collect();
    assert!(widths[0] < 1.0 && widths[widths.len() - 1] < 2.5, "{widths:?}");
    assert!(widths[..9].windows(2).all(|pair| pair[0] < pair[1]), "{widths:?}");
    assert!((widths[12] - 20.0).abs() < 0.15, "{widths:?}");
    assert!(widths[16..].windows(2).all(|pair| pair[0] >= pair[1]), "{widths:?}");
}

#[test]
fn wash_stops_at_its_opacity_and_buildup_does_not() {
    let back_and_forth: Vec<[i64; 7]> =
        (0..120).map(|index| [(if index / 20 % 2 == 0 { 60 + index % 20 * 8 } else { 220 - index % 20 * 8 }) * 64, 6400, 1024, 0, 0, 0, 8]).collect();
    let most = |buildup: bool| {
        let value = stroke(json!({"tool": "brush", "brush": "solid", "size": 30.0, "opacity": 0.4, "buildup": buildup, "samples": back_and_forth}));
        let painter = Painter::default();
        painter.register_brush("solid", r#"{"version": 3, "settings": {"radius_logarithmic": {"base_value": 2, "inputs": {}}}}"#).unwrap();
        painter.register_stroke("s", &value.to_string()).unwrap();
        draw(&painter, json!(["s"])).chunks_exact(4).map(|pixel| pixel[3]).max().unwrap()
    };
    assert_eq!(most(false), 102);
    assert!(most(true) > 200, "{}", most(true));
}

#[test]
fn pixels_blend_by_the_formulas() {
    let half = covered([ONE, 0, 0], 128);
    let mut below = [0, ONE as u16, 0, ONE as u16];
    blend_pixel(&mut below, half, fixed(1.0), Blend::Normal);
    assert_eq!(below[3], ONE as u16);
    assert!(below[0].abs_diff(16448) < 2 && below[1].abs_diff(16320) < 2, "{below:?}");
    let mut below = [0, 1000, 0, 2000];
    blend_pixel(&mut below, covered([ONE, 0, 0], 255), fixed(0.5), Blend::Erase);
    assert_eq!(below, [0, 500, 0, 1000]);
    blend_pixel(&mut below, covered([ONE, 0, 0], 255), fixed(1.0), Blend::LockAlpha);
    assert_eq!(below, [1000, 0, 0, 1000]);
}

#[test]
fn another_size_shows_the_same_picture() {
    let painter = painter(&[("s", stroke(json!({"size": 40.0})))]);
    let text = frame(json!(["s"]));
    let full = painter.render(&text, SIZE.0, SIZE.1, Layout::RgbaPremul).unwrap();
    let half = painter.render(&text, SIZE.0 / 2, SIZE.1 / 2, Layout::RgbaPremul).unwrap();
    for (index, pixel) in half.chunks_exact(4).enumerate() {
        let (x, y) = (index % (SIZE.0 as usize / 2) * 2, index / (SIZE.0 as usize / 2) * 2);
        for channel in 0..4 {
            let at = |x: usize, y: usize| u32::from(full[(y * SIZE.0 as usize + x) * 4 + channel]);
            let mean = (at(x, y) + at(x + 1, y) + at(x, y + 1) + at(x + 1, y + 1)) as f64 / 4.0;
            assert!((mean - f64::from(pixel[channel])).abs() <= 1.01, "({x}, {y}) {channel}: {mean} {}", pixel[channel]);
        }
    }
    let sum = |pixels: &[u8]| pixels.iter().map(|value| f64::from(*value)).sum::<f64>();
    for (width, height) in [(600, 400), (450, 310), (111, 77), (1, 1), (299, 201)] {
        let other = painter.render(&text, width, height, Layout::RgbaPremul).unwrap();
        let scale = f64::from(width * height) / f64::from(SIZE.0 * SIZE.1);
        assert!((sum(&other) / scale / sum(&full) - 1.0).abs() < 0.03, "{width}x{height}");
    }
}

#[test]
fn onion_skins_are_faded_and_tinted() {
    let painter = painter(&[("s", stroke(json!({"size": 40.0, "color": "#ffffff"})))]);
    let skins = |opacity: f64, amount: f64| {
        let text = json!({"v": 1, "size": [SIZE.0, SIZE.1], "skins": [{"strokes": ["s"], "opacity": opacity, "tint": [1.0, 0.0, 0.0, amount]}]});
        let pixels = painter.render_onion(&text.to_string(), SIZE.0, SIZE.1, Layout::RgbaPremul).unwrap();
        pixels.chunks_exact(4).max_by_key(|pixel| pixel[3]).unwrap().to_vec()
    };
    assert_eq!(skins(1.0, 0.0), [255, 255, 255, 255]);
    assert_eq!(skins(0.5, 1.0), [128, 0, 0, 128]);
    assert_eq!(skins(1.0, 0.5), [255, 128, 128, 255]);
}

#[test]
fn bad_input_is_refused_with_the_field() {
    let painter = painter(&[("s", stroke(json!({})))]);
    let why = |over: Value| painter.register_stroke("x", &stroke(over).to_string()).unwrap_err().to_string();
    assert!(why(json!({"size": 0})).contains("stroke.size"));
    assert!(why(json!({"size": 5000})).contains("stroke.size"));
    assert!(why(json!({"colour": "#fff"})).contains("unknown field \"colour\""));
    assert!(why(json!({"color": "#fff"})).contains("stroke.color"));
    assert!(why(json!({"tool": "brush"})).contains("stroke.brush"));
    assert!(why(json!({"tool": "brush", "brush": "gone"})).contains("not registered"));
    assert!(why(json!({"tool": "smudge"})).contains("stroke.tool"));
    assert!(why(json!({"samples": []})).contains("at least one"));
    assert!(why(json!({"samples": [[0, 0, 0, 0, 0, 0]]})).contains("samples[0]"));
    assert!(why(json!({"samples": [[0, 0, 5000, 0, 0, 0, 0]]})).contains("[2]"));
    assert!(why(json!({"samples": [[0.5, 0, 0, 0, 0, 0, 0]]})).contains("whole number"));
    assert!(why(json!({"seed": -1})).contains("stroke.seed"));
    assert!(why(json!({"v": 2})).contains("stroke.v"));
    let render = |text: &str| painter.render(text, 10, 10, Layout::RgbaPremul).unwrap_err();
    assert!(matches!(render("{"), Error::Json(_)));
    assert!(render(&frame(json!(["gone"]))).to_string().contains("strokes[0]"));
    assert!(render(&frame(json!([{"key": "s", "until": 1, "end": 1}]))).to_string().contains("either"));
    assert!(render(r#"{"v": 1, "size": [0, 1], "strokes": []}"#).to_string().contains("size"));
    assert!(render(r#"{"v": 1, "size": [1, 1], "strokes": [], "onion": 1}"#).to_string().contains("unknown field"));
    assert!(matches!(painter.render(&frame(json!([])), 0, 10, Layout::RgbaPremul), Err(Error::Size(_))));
    assert!(painter.register_brush("", CHALK).is_err());
    assert_eq!(draw(&painter, json!([])).iter().copied().max(), Some(0));
}

#[test]
fn absurd_strokes_end_instead_of_running_for_minutes() {
    let started = std::time::Instant::now();
    let far: Vec<[i64; 7]> = (0..400).map(|index| [if index % 2 == 0 { -60_000_000 } else { 60_000_000 }, 60_000_000 - index * 300_000, 1024, 0, 0, 0, 1]).collect();
    let painter = painter(&[
        ("ink", stroke(json!({"samples": far, "size": 2000.0}))),
        ("brush", stroke(json!({"tool": "brush", "brush": "chalk", "samples": far, "size": 2000.0}))),
        ("dots", stroke(json!({"tool": "brush", "brush": "chalk", "samples": far, "size": 0.5}))),
    ]);
    draw(&painter, json!(["ink", "dots"]));
    assert!(started.elapsed().as_secs() < 30, "{:?}", started.elapsed());
}
