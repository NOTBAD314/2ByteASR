//! What can be checked without Python: the pieces whose result follows from a formula, the fonts
//! that ship with the application, and whole pictures where a property holds for every pixel.
//! The contract as the application sees it is tested in `tests/test_tb_text_engine.py`.

use std::path::PathBuf;

use kurbo::{Affine, BezPath, Circle, Join, Shape};
use serde_json::{json, Value};

use crate::fonts::{GlyphSource, RING_WINDING};
use crate::{font_registered, font_to_sfnt, layout, layout_json, outline_json, place, register_font, render, select, Error};
use crate::{frame, PixelLayout};

const CJK: &str = "SourceHanSansSC-Medium.otf";
const MONO: &str = "JetBrainsMono-Regular.ttf";

fn font_bytes(name: &str) -> Vec<u8> {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../../assets/fonts").join(name);
    std::fs::read(&path).unwrap_or_else(|error| panic!("{}: {error}", path.display()))
}

/// Registers a bundled font under its file name.
fn font(name: &str) -> &str {
    if !font_registered(name) {
        register_font(name, &font_bytes(name), 0).unwrap();
    }
    name
}

/// White text in the middle of a 400 x 200 layer, with `changes` laid over the frame's fields.
fn text_frame(text: &str, font_name: &str, changes: Value) -> String {
    let mut frame = json!({
        "v": 1, "size": [400, 200], "text": text,
        "style": {"font": font(font_name), "size": 60},
        "frame": {"x": 200, "y": 100, "valign": "middle"},
        "para": {"align": "center"},
        "paint": {"fill": {"color": [1, 1, 1, 1]}},
    });
    for (key, value) in changes.as_object().unwrap() {
        frame[key] = value.clone();
    }
    frame.to_string()
}

fn draw(frame: &str) -> Vec<u8> {
    render(frame, 400, 200, PixelLayout::RgbaPremul).unwrap()
}

fn alpha(pixels: &[u8]) -> Vec<u8> {
    pixels.chunks_exact(4).map(|pixel| pixel[3]).collect()
}

fn layout_of(frame: &str) -> Value {
    serde_json::from_str(&layout_json(frame).unwrap()).unwrap()
}

fn refusal(frame: &str) -> String {
    render(frame, 400, 200, PixelLayout::BgraStraight).unwrap_err().to_string()
}

// ---- Fonts -----------------------------------------------------------------------------------

#[test]
fn woff2_unpacks_to_the_same_glyphs() {
    let unpacked = font_to_sfnt(&font_bytes("SmileySans-Oblique.woff2")).unwrap().expect("it is packed");
    assert_eq!(&unpacked[..4], b"\0\x01\0\0", "Smiley Sans has TrueType outlines, which WOFF2 re-encodes");
    let face = skrifa::FontRef::new(&unpacked).unwrap();
    use skrifa::MetadataProvider;
    let metrics = face.glyph_metrics(skrifa::instance::Size::unscaled(), skrifa::instance::LocationRef::default());
    let mut drawn = 0;
    for (id, outline) in face.outline_glyphs().iter() {
        /// The left edge of the points on the curve, and of all points.
        struct Extent(f32, f32);
        impl Extent {
            fn point(&mut self, x: f32) {
                (self.0, self.1) = (self.0.min(x), self.1.min(x));
            }
        }
        impl skrifa::outline::OutlinePen for Extent {
            fn move_to(&mut self, x: f32, _: f32) {
                self.point(x);
            }
            fn line_to(&mut self, x: f32, _: f32) {
                self.point(x);
            }
            fn quad_to(&mut self, control: f32, _: f32, x: f32, _: f32) {
                self.1 = self.1.min(control);
                self.point(x);
            }
            fn curve_to(&mut self, a: f32, _: f32, b: f32, _: f32, x: f32, _: f32) {
                self.1 = self.1.min(a).min(b);
                self.point(x);
            }
            fn close(&mut self) {}
        }
        let mut extent = Extent(f32::MAX, f32::MAX);
        let settings = skrifa::outline::DrawSettings::unhinted(
            skrifa::instance::Size::unscaled(),
            skrifa::instance::LocationRef::default(),
        );
        outline.draw(settings, &mut extent).unwrap();
        if extent.0 < f32::MAX {
            drawn += 1;
            // The bearing was left out of the file and worked out again from the outline. A curve
            // may bulge past its points, but not past its handles.
            let bearing = metrics.left_side_bearing(id).unwrap();
            assert!(bearing >= extent.1 - 1.0 && bearing <= extent.0 + 1.0, "glyph {id}: {bearing} for {}..{}", extent.1, extent.0);
        }
    }
    assert!(drawn > 5000, "only {drawn} glyphs have an outline");
}

#[test]
fn a_packed_and_a_plain_font_draw_alike() {
    let plain = draw(&text_frame("永字八法", CJK, json!({})));
    let packed = draw(&text_frame("永字八法", "SourceHanSansSC-Medium.woff2", json!({})));
    assert_eq!(plain, packed);
}

#[test]
fn every_cut_of_a_packed_font_is_refused_without_a_panic() {
    let bytes = font_bytes("SmileySans-Oblique.woff2");
    for length in (0..bytes.len()).step_by(bytes.len() / 60) {
        assert!(font_to_sfnt(&bytes[..length]).is_err(), "cut to {length} bytes");
    }
    // Damage inside the Brotli stream either fails to unpack or unpacks to something registering
    // refuses or accepts; all that matters is that it returns.
    for at in (48..bytes.len()).step_by(bytes.len() / 60) {
        let mut damaged = bytes.clone();
        damaged[at] ^= 0x55;
        if let Ok(Some(font)) = font_to_sfnt(&damaged) {
            let _ = register_font(&format!("damaged {at}"), &font, 0);
        }
    }
}

#[test]
fn bytes_that_are_no_font_say_so() {
    for (bytes, expected) in [
        (&b""[..], "not a TrueType"),
        (&b"hello, I am not a font"[..], "not a TrueType"),
        (&b"\0\x01\0\0\0\x05"[..], "cannot be read"),
        (&b"wOF2\0\x01\0\0"[..], "broken WOFF2 font"),
        (&b"wOFF\0\x01\0\0"[..], "broken WOFF font"),
    ] {
        let error = register_font("broken", bytes, 0).unwrap_err();
        assert!(matches!(&error, Error::Font(_)) && error.to_string().contains(expected), "{error}");
    }
    let error = register_font("second face", &font_bytes(MONO), 1).unwrap_err().to_string();
    assert!(error.contains("index: the file has 1 font(s)"), "{error}");
    assert!(!font_registered("broken") && !font_registered("second face"));
}

// ---- Outlines --------------------------------------------------------------------------------

#[test]
fn glyphs_and_rings_wind_the_same_way() {
    for name in [CJK, MONO] {
        font(name);
        let frame = text_frame("永", name, json!({"fallback": [font(CJK)]}));
        let laid_out = layout::of(&frame::parse(&frame).unwrap()).unwrap();
        for placed in &laid_out.glyphs {
            assert!(placed.glyph.path.area() * f64::from(RING_WINDING) > 0.0, "{name}");
            let ring = placed.glyph.ring((100.0, 100.0), 6.0, Join::Round, 0.05);
            let outline = Affine::scale(100.0) * &placed.glyph.path;
            // On the outline itself the ring must cover, with the sign glyphs have inside.
            for segment in outline.segments().step_by(7) {
                let at = kurbo::ParamCurve::eval(&segment, 0.5);
                assert!(ring.winding(at) * RING_WINDING > 0, "{name}: {at:?} winds {}", ring.winding(at));
            }
        }
    }
}

#[test]
fn a_ring_reaches_as_far_as_it_is_wide() {
    let source = font_bytes(MONO);
    let data = linebender_resource_handle::FontData::new(linebender_resource_handle::Blob::from(source), 0);
    let glyph = GlyphSource::new(&data, Vec::new()).glyph(5);
    let ink = glyph.ink.unwrap();
    let ring = glyph.ring((50.0, 100.0), 8.0, Join::Round, 0.01).bounding_box();
    for (grown, plain) in
        [(ink.x0 * 50.0 - ring.x0, 4.0), (ink.y0 * 100.0 - ring.y0, 4.0), (ring.x1 - ink.x1 * 50.0, 4.0), (ring.y1 - ink.y1 * 100.0, 4.0)]
    {
        assert!((grown - plain).abs() < 0.05, "grew by {grown}");
    }
}

#[test]
fn outlines_keep_their_shape_as_vertices() {
    let frame = text_frame("永g", CJK, json!({}));
    let outlines: Value = serde_json::from_str(&outline_json(&frame).unwrap()).unwrap();
    let clusters = outlines["clusters"].as_array().unwrap();
    assert_eq!(clusters.len(), 2);
    let mut path = BezPath::new();
    for contour in clusters.iter().flat_map(|cluster| cluster["paths"].as_array().unwrap()) {
        let pts: Vec<[f64; 6]> = serde_json::from_value(contour["pts"].clone()).unwrap();
        assert!(pts.len() > 2 && contour["closed"] == json!(true));
        path.move_to((pts[0][0], pts[0][1]));
        for index in 0..pts.len() {
            let (from, to) = (pts[index], pts[(index + 1) % pts.len()]);
            path.curve_to((from[4], from[5]), (to[2], to[3]), (to[0], to[1]));
        }
        path.close_path();
    }
    let ink = layout_of(&frame)["ink"].clone();
    let bounds = path.bounding_box();
    for (value, expected) in [bounds.x0, bounds.y0, bounds.x1, bounds.y1].iter().zip(ink.as_array().unwrap()) {
        assert!((value - expected.as_f64().unwrap()).abs() < 1e-3);
    }
}

// ---- Layout ----------------------------------------------------------------------------------

#[test]
fn boxes_of_a_line_touch_and_fill_it() {
    let texts = ["你好，「世界」！AV fi", "abc אבג def", "مرحبا 123 world", "a b  "];
    for text in texts {
        for justify in [false, true] {
            let frame = text_frame(
                text,
                CJK,
                json!({"frame": {"x": 10, "y": 0, "w": 210, "h": 200}, "para": {"align": if justify { "justify" } else { "start" }},
                       "style": {"font": CJK, "size": 40, "tracking": 80}}),
            );
            let laid_out = layout::of(&frame::parse(&frame).unwrap()).unwrap();
            for line in &laid_out.lines {
                let mut x = None;
                for &index in &line.visual {
                    let cluster = &laid_out.clusters[index];
                    if let Some(x) = x {
                        assert!((cluster.x - x as f64).abs() < 1e-9, "{text}: a gap before {}", cluster.start);
                    }
                    assert!(cluster.origin >= cluster.x - 1e-9);
                    x = Some(cluster.x + cluster.w);
                }
                let shown: Vec<_> = line.visual.iter().map(|&index| &laid_out.clusters[index]).filter(|one| !one.hangs).collect();
                let (first, last) = (shown[0], shown[shown.len() - 1]);
                assert!(first.x.abs() < 1e-9 && (last.x + last.w - line.width).abs() < 1e-9, "{text}");
            }
        }
    }
}

#[test]
fn a_shaped_line_does_not_depend_on_what_was_laid_out_before() {
    let frames: Vec<String> = ["第一行与第二行 wrapped words", "标题", "AVATAR fi"]
        .iter()
        .map(|text| text_frame(text, CJK, json!({"frame": {"x": 0, "y": 0, "w": 250}, "para": {"align": "justify"}})))
        .collect();
    let forwards: Vec<String> = frames.iter().map(|frame| layout_json(frame).unwrap()).collect();
    // Push everything out of the cache, then go backwards.
    for number in 0..60 {
        layout_json(&text_frame(&format!("填充 {number}"), CJK, json!({}))).unwrap();
    }
    let backwards: Vec<String> = frames.iter().rev().map(|frame| layout_json(frame).unwrap()).collect();
    assert!(forwards.iter().eq(backwards.iter().rev()));
}

// ---- Animators -------------------------------------------------------------------------------

#[test]
fn a_shuffle_moves_every_unit_to_a_place_of_its_own() {
    for count in [0, 1, 2, 17, 400] {
        let order = select::shuffled(count, 7);
        let mut sorted = order.clone();
        sorted.sort_unstable();
        assert!(sorted.iter().copied().eq(0..count));
        assert_eq!(order, select::shuffled(count, 7));
    }
    assert_ne!(select::shuffled(17, 1), select::shuffled(17, 2));
}

#[test]
fn no_coverage_leaves_every_matrix_as_it_is() {
    let animators = json!([{
        "range": {"start": 100, "end": 100},
        "pivot": "word",
        "props": {"x": 50, "y": 40, "scale_x": 3, "rotation": 45, "opacity": 0, "tracking": 200, "color": [1, 0, 0, 1]},
    }]);
    let still = text_frame("AVATAR 逐字 fi", CJK, json!({}));
    let moved = text_frame("AVATAR 逐字 fi", CJK, json!({ "animators": animators }));
    let (still_frame, moved_frame) = (frame::parse(&still).unwrap(), frame::parse(&moved).unwrap());
    let laid_out = layout::of(&still_frame).unwrap();
    let (resting, animated) = (place::resting(&still_frame, &laid_out), place::animated(&moved_frame, &laid_out));
    for (a, b) in resting.clusters.iter().zip(&animated.clusters) {
        assert_eq!(a.matrix.unwrap().as_coeffs(), b.matrix.unwrap().as_coeffs());
        assert_eq!(b.opacity, 1.0);
    }
    assert_eq!(draw(&still), draw(&moved));
}

// ---- Pictures --------------------------------------------------------------------------------

#[test]
fn a_hollow_stroke_and_the_fill_share_every_pixel() {
    let stroke = json!([{"width": 7, "paint": {"color": [1, 1, 1, 1]}}]);
    // Squeezed together, so that glyphs overlap.
    let style = json!({"font": CJK, "size": 80, "tracking": -250});
    let picture = |paint: Value| alpha(&draw(&text_frame("重叠字", CJK, json!({"style": style, "paint": paint}))));
    let fill = picture(json!({"fill": {"color": [1, 1, 1, 1]}}));
    let hollow = picture(json!({"strokes": stroke}));
    let both = picture(json!({"fill": {"color": [1, 1, 1, 1]}, "strokes": stroke}));
    let inside = fill.iter().zip(&hollow).filter(|(fill, _)| **fill == 255);
    assert!(inside.clone().count() > 1000 && inside.clone().all(|(_, hollow)| *hollow == 0));
    for ((fill, hollow), both) in fill.iter().zip(&hollow).zip(&both) {
        assert!((i32::from(*fill) + i32::from(*hollow) - i32::from(*both)).abs() <= 1);
    }
}

#[test]
fn a_blur_keeps_the_ink_and_has_the_deviation_asked_for() {
    // The text stands far to the left of its shadow, so that all of the shadow shows.
    let shadow = |blur: f64| {
        let paint = json!({"fill": {"color": [0, 0, 0, 1]}, "shadow": {"color": [1, 1, 1, 1], "dx": 1000, "blur": blur}});
        let changes = json!({"style": {"font": CJK, "size": 40}, "frame": {"x": -800, "y": 100, "valign": "middle"}, "paint": paint});
        let pixels = alpha(&draw(&text_frame("■", CJK, changes)));
        let (mut ink, mut sum, mut squares) = ([0.0; 2], [0.0; 2], [0.0; 2]);
        for (index, &alpha) in pixels.iter().enumerate() {
            for (axis, at) in [index % 400, index / 400].into_iter().enumerate() {
                let (alpha, at) = (f64::from(alpha), at as f64);
                ink[axis] += alpha;
                sum[axis] += alpha * at;
                squares[axis] += alpha * at * at;
            }
        }
        [0, 1].map(|axis| (ink[axis], sum[axis] / ink[axis], squares[axis] / ink[axis] - (sum[axis] / ink[axis]).powi(2)))
    };
    let sharp = shadow(0.0);
    // Below and above the widths at which the blur changes to coarser cells.
    for blur in [1.0, 3.0, 8.0, 11.9, 12.1, 23.9, 24.1, 40.0] {
        for (blurred, sharp) in shadow(blur).into_iter().zip(sharp) {
            assert!((blurred.0 / sharp.0 - 1.0).abs() < 0.01, "blur {blur}: ink {} of {}", blurred.0, sharp.0);
            assert!((blurred.1 - sharp.1).abs() < 0.05, "blur {blur}: moved from {} to {}", sharp.1, blurred.1);
            let deviation = (blurred.2 - sharp.2).sqrt();
            assert!((deviation - blur / 2.0).abs() < 0.03 * blur / 2.0 + 0.02, "blur {blur}: deviation {deviation}");
        }
    }
}

#[test]
fn a_shadow_thrown_far_off_is_the_same_shadow() {
    // The text as far to the left as its shadow is to the right, so that the shadow stays put.
    let picture = |away: f64| {
        let paint = json!({"fill": {"color": [0, 0, 0, 1]}, "strokes": [{"width": 4, "paint": {"color": [0, 0, 0, 1]}}],
                           "shadow": {"color": [1, 1, 1, 1], "dx": away, "dy": -away, "blur": 9}});
        let animators = json!([{"range": {"shape": "ramp_up"}, "props": {"scale_x": 30, "scale_y": 30}}]);
        let place = json!({"x": 200.0 - away, "y": 100.0 + away, "valign": "middle"});
        draw(&text_frame("远影", CJK, json!({"frame": place, "paint": paint, "animators": animators})))
    };
    let (near, far) = (picture(3000.0), picture(1e6));
    assert!(near.iter().any(|&byte| byte > 200));
    for (near, far) in near.iter().zip(&far) {
        assert!(near.abs_diff(*far) <= 1);
    }
}

#[test]
fn a_wide_blur_of_huge_text_looks_the_same_from_a_coarse_drawing() {
    // Eight times the size takes the text past what is drawn pixel by pixel for a blur.
    for effect in [json!({"shadow": {"color": [1, 1, 1, 1], "dx": 30, "dy": -20, "blur": 150}}),
                   json!({"glow": {"color": [1, 1, 1, 1], "spread": 12, "blur": 150}})] {
        let mut paint = json!({"fill": {"color": [0, 0, 0, 1]}, "strokes": [{"width": 5, "paint": {"color": [0, 0, 0, 1]}}]});
        paint.as_object_mut().unwrap().extend(effect.as_object().unwrap().clone());
        let frame = text_frame("光影", CJK, json!({"style": {"font": CJK, "size": 420}, "paint": paint}));
        let small = draw(&frame);
        let large = render(&frame, 3200, 1600, PixelLayout::RgbaPremul).unwrap();
        let (mut seen, mut worst) = (0, 0.0f64);
        for (index, pixel) in small.chunks_exact(4).enumerate() {
            let (x, y) = (index % 400, index / 400);
            let mut sums = [0.0; 4];
            for row in 0..8 {
                let start = ((y * 8 + row) * 3200 + x * 8) * 4;
                for part in large[start..start + 32].chunks_exact(4) {
                    (0..4).for_each(|channel| sums[channel] += f64::from(part[channel]) / 64.0);
                }
            }
            // Where no text hides it.
            if sums[3] - sums[0] < 0.01 && pixel[3] == pixel[0] {
                seen += 1;
                worst = worst.max((sums[0] - f64::from(pixel[0])).abs());
            }
        }
        assert!(seen > 10_000 && worst <= 2.0, "{effect}: {seen} pixels, {worst} apart");
    }
}

#[test]
fn a_gradient_runs_across_its_box() {
    let gradient = json!({"gradient": {"stops": [[0, [0, 0, 0, 1]], [1, [1, 1, 1, 1]]], "angle": 0}});
    let frame = text_frame("■■■", CJK, json!({"paint": {"fill": gradient}}));
    let pixels = draw(&frame);
    let block = layout_of(&frame)["block"].clone();
    let (left, width) = (block[0].as_f64().unwrap(), block[2].as_f64().unwrap());
    let mut seen = 0;
    for x in 0..400 {
        let pixel = &pixels[(100 * 400 + x) * 4..][..4];
        if pixel[3] == 255 {
            let expected = (x as f64 + 0.5 - left) / width * 255.0;
            assert!((f64::from(pixel[0]) - expected).abs() <= 1.5, "{x}: {} for {expected}", pixel[0]);
            seen += 1;
        }
    }
    assert!(seen > 100);
}

#[test]
fn open_path_extends_in_both_directions_even_with_collapsed_handles() {
    for reverse in [false, true] {
        for offset in [-60.0, 140.0] {
            let path = json!({"source": {"type": "path", "closed": false,
                "pts": [[100, 100, 100, 100, 100, 100], [180, 160, 180, 160, 180, 160]]},
                "reverse": reverse, "offset": offset});
            let text = text_frame("字", CJK, json!({"path": path, "para": {"align": "start"}}));
            let frame = frame::parse(&text).unwrap();
            let layout = layout::of(&frame).unwrap();
            let scene = place::resting(&frame, &layout);
            let at = scene.clusters[0].matrix.unwrap() * kurbo::Point::ORIGIN;
            let distance = if reverse { 100.0 - offset } else { offset };
            let expected = kurbo::Point::new(100.0 + 0.8 * distance, 100.0 + 0.6 * distance);
            assert!(at.distance(expected) < 0.01, "{at:?} for {expected:?}");
        }
    }
}

#[test]
fn indent_reduces_only_the_first_line_of_each_paragraph() {
    let text = text_frame("白白白白\n白白", CJK, json!({"style": {"font": CJK, "size": 20},
        "frame": {"w": 61}, "para": {"indent": 24, "align": "start"}}));
    let parsed = frame::parse(&text).unwrap();
    let layout = layout::of(&parsed).unwrap();
    let starts: Vec<_> = layout.lines.iter().map(|line| layout.clusters[line.clusters.start].origin).collect();
    assert_eq!(starts, [24.0, 0.0, 24.0, 0.0]);
}

#[test]
fn text_stands_on_a_circle() {
    let circle = json!({"source": {"type": "ellipse", "cx": 200, "cy": 100, "rx": 60, "ry": 60}});
    let frame = text_frame("圆圆圆圆", CJK, json!({"path": circle, "style": {"font": CJK, "size": 30}, "para": {"align": "start"}}));
    let parsed = frame::parse(&frame).unwrap();
    let laid_out = layout::of(&parsed).unwrap();
    let scene = place::resting(&parsed, &laid_out);
    let circle = Circle::new((200.0, 100.0), 60.0);
    for (index, (cluster, placed)) in laid_out.clusters.iter().zip(&scene.clusters).enumerate() {
        let at = placed.matrix.unwrap() * kurbo::Point::new(cluster.advance / 2.0, 0.0);
        assert!((at.distance(circle.center) - 60.0).abs() < 0.02);
        // Clockwise from the top, by the advance along the arc.
        let angle = (cluster.origin + cluster.advance / 2.0) / 60.0;
        let expected = kurbo::Point::new(200.0 + 60.0 * angle.sin(), 100.0 - 60.0 * angle.cos());
        assert!(at.distance(expected) < 0.05, "cluster {index}: {at:?} for {expected:?}");
    }
}

#[test]
fn a_mirrored_character_is_whole_among_the_others() {
    let mirror = json!([{"range": {"units": "index", "start": 1, "end": 2}, "props": {"scale_x": -1}}]);
    let paint = json!({"fill": {"color": [1, 1, 1, 1]}, "strokes": [{"width": 10, "paint": {"color": [1, 1, 1, 1]}}]});
    let covered = |animators: Value| {
        let pixels = draw(&text_frame("田田田", CJK, json!({"paint": paint, "animators": animators})));
        alpha(&pixels).iter().map(|&alpha| f64::from(alpha)).sum::<f64>()
    };
    let (still, mirrored) = (covered(json!([])), covered(mirror));
    // The character is nearly symmetric: only holes from opposite windings would lose ink.
    assert!((still - mirrored).abs() < 0.02 * still, "{still} and {mirrored}");
}

// ---- Refusals --------------------------------------------------------------------------------

#[test]
fn refusals_name_the_field() {
    let with = |changes: Value| refusal(&text_frame("ab", CJK, changes));
    for (changes, expected) in [
        (json!({"v": 2}), "v: version 2 is not supported"),
        (json!({"colour": 1}), "unknown field \"colour\""),
        (json!({"style": {"font": CJK}}), "style: missing field \"size\""),
        (json!({"style": {"font": "nobody", "size": 10}}), "style.font: no font is registered under \"nobody\""),
        (json!({"fallback": [CJK, "nobody"]}), "fallback[1]: no font is registered under \"nobody\""),
        (json!({"spans": [{"start": 0, "end": 1, "font": "nobody"}]}), "spans[0].font: no font is registered"),
        (json!({"spans": [{"start": 1, "end": 3}]}), "spans[0]: covers 1..3, but the text has 2 characters"),
        (json!({"spans": [{"start": 1, "end": 2}, {"start": 0, "end": 1}]}), "spans[1]: starts at 0"),
        (json!({"spans": [{"start": 0.5, "end": 2}]}), "spans[0].start: expected a position"),
        (json!({"style": {"font": CJK, "size": 10, "axes": {"weight": 1}}}), "style.axes: \"weight\" is not an OpenType tag"),
        (json!({"style": {"font": CJK, "size": 10, "features": {"liga": -1}}}), "style.features.liga: expected a whole number"),
        (json!({"para": {"kinsoku": "hard"}}), "para.kinsoku: \"hard\" is not one of"),
        (json!({"paint": {"fill": {}}}), "paint.fill: expected either \"color\" or \"gradient\""),
        (json!({"paint": {"strokes": [{"width": -1, "paint": {"color": [0, 0, 0, 1]}}]}}), "paint.strokes[0].width: must not be negative"),
        (json!({"paint": {"fill": {"gradient": {"stops": []}}}}), "paint.fill.gradient.stops: expected at least one stop"),
        (json!({"paint": {"shadow": {"blur": 4}}}), "paint.shadow: missing field \"color\""),
        (json!({"path": {"source": {"type": "spiral"}}}), "path.source.type: \"spiral\""),
        (json!({"animators": [{"range": {"shape": "wave"}}]}), "animators[0].range.shape: \"wave\""),
        (json!({"animators": [{"range": {"seed": 1.5}}]}), "animators[0].range.seed: expected a whole number"),
        (json!({"animators": [{}, {"props": {"z": 1}}]}), "animators[1].props: unknown field \"z\""),
    ] {
        let message = with(changes.clone());
        assert!(message.starts_with("invalid text frame: ") && message.contains(expected), "{changes}: {message}");
    }
    assert!(refusal("{").starts_with("the text frame is not valid JSON"));
    let frame = text_frame("ab", CJK, json!({}));
    assert!(render(&frame, 0, 10, PixelLayout::RgbaPremul).unwrap_err().to_string().starts_with("invalid output size"));
}

#[test]
fn odd_frames_are_drawn_without_a_panic() {
    let stroke = json!({"fill": {"color": [1, 1, 1, 1]}, "strokes": [{"width": 300, "paint": {"color": [1, 0, 0, 0.5]}}],
                        "shadow": {"color": [0, 0, 0, 1], "dx": 1e6, "dy": -1e6, "blur": 4096}, "glow": {"color": [1, 1, 0, 1], "blur": 4096, "spread": 50},
                        "plate": {"color": [0, 0, 1, 1], "r": 1e7}});
    for changes in [
        json!({"text": ""}),
        json!({"text": "\n\n"}),
        json!({"text": " \t \u{3000}"}),
        json!({"text": "\u{0}\u{7}\u{200D}\u{FE0F}\u{301}"}),
        json!({"text": "\r\n\r", "path": {"source": {"type": "ellipse", "cx": 0, "cy": 0, "rx": 0, "ry": 0}}}),
        json!({"text": "ab", "frame": {"x": 0, "y": 0, "w": 0, "h": 0}}),
        json!({"text": "ab", "frame": {"x": 1e7, "y": -1e7}}),
        json!({"text": "ab", "style": {"font": CJK, "size": 0}}),
        json!({"text": "ab", "style": {"font": CJK, "size": 1e5, "scale_x": 1000, "scale_y": 0}}),
        json!({"text": "ab", "style": {"font": CJK, "size": 1e5}}),
        json!({"text": "a\nb", "para": {"leading": 0}}),
        json!({"text": "ab", "paint": stroke}),
        json!({"text": "ab", "paint": stroke, "animators": [{"props": {"scale_x": 1000, "scale_y": -1000, "rotation": 1e7, "x": 1e7}}]}),
        json!({"text": "ab", "animators": [{"props": {"scale_x": 0}}, {"range": {"based_on": "words", "random": true}, "props": {"y": 5},
              "wiggle": {"time": 1e7, "rate": 1e7, "seed": -5}}]}),
        json!({"text": "ab", "path": {"source": {"type": "path", "pts": []}}}),
        json!({"text": "ab", "path": {"source": {"type": "path", "pts": [[5, 5, 5, 5, 5, 5]], "closed": true}}}),
        json!({"text": "ab", "path": {"source": {"type": "rect", "cx": 0, "cy": 0, "w": 100, "h": 100}, "first": 1e7, "last": 1e7, "force": true}}),
    ] {
        let mut frame: Value = serde_json::from_str(&text_frame("", CJK, json!({}))).unwrap();
        for (key, value) in changes.as_object().unwrap() {
            frame[key] = value.clone();
        }
        let frame = frame.to_string();
        render(&frame, 400, 200, PixelLayout::BgraStraight).unwrap_or_else(|error| panic!("{changes}: {error}"));
        layout_of(&frame);
        outline_json(&frame).unwrap();
    }
}

// ---- Columns ---------------------------------------------------------------------------------

/// A column of 100 px characters from the top of the layer, whose centre line is at x = 325.
fn column(text: &str, font_name: &str, changes: Value) -> Value {
    let mut frame: Value = serde_json::from_str(&text_frame(text, font_name, json!({}))).unwrap();
    frame["style"]["size"] = json!(100);
    frame["frame"] = json!({"x": 400, "y": 0});
    frame["para"] = json!({"dir": "vertical", "leading": 1.5});
    for (key, value) in changes.as_object().unwrap() {
        for (inner, value) in value.as_object().unwrap() {
            frame[key][inner] = value.clone();
        }
    }
    layout_of(&frame.to_string())
}

/// Every cluster as (how it stands, upper end, height).
fn cells(layout: &Value) -> Vec<(String, f64, f64)> {
    let clusters = layout["clusters"].as_array().unwrap();
    let number = |value: &Value| (value.as_f64().unwrap() * 10.0).round() / 10.0;
    clusters.iter().map(|cell| (cell["sits"].as_str().unwrap().into(), number(&cell["y"]), number(&cell["h"]))).collect()
}

#[test]
fn a_column_stands_turns_and_combines() {
    let layout = column("国12月Ag——“好”", CJK, json!({}));
    assert_eq!(layout["dir"], "vertical");
    let of = |kind: &str, y: f64, h: f64| (kind.to_owned(), y, h);
    assert_eq!(
        cells(&layout),
        [
            of("upright", 0.0, 100.0),
            of("combined", 100.0, 100.0),
            of("upright", 200.0, 100.0),
            of("turned", 300.0, 62.2),
            of("turned", 362.2, 57.8),
            of("turned", 420.0, 200.0),
            of("upright", 620.0, 100.0),
            of("upright", 720.0, 100.0),
            of("upright", 820.0, 100.0),
        ]
    );
    let stops = layout["clusters"][1]["stops"].as_array().unwrap();
    assert_eq!(stops.len(), 3);
    assert_eq!(stops[1], 325.0, "two digits meet on the centre line");
}

#[test]
fn numbers_share_a_cell_only_when_they_stand_alone() {
    let combined = |text: &str, para: Value| cells(&column(text, CJK, json!({"para": para}))).iter().filter(|cell| cell.0 == "combined").count();
    for (text, count) in [("7月", 1), ("12月", 1), ("2026年", 0), ("3.14", 0), ("12%", 0), ("12:30", 0), ("A12", 0), ("第12、13集", 2), ("12.", 1)] {
        assert_eq!(combined(text, json!({})), count, "{text}");
    }
    assert_eq!(combined("12月", json!({"tcy": 0})), 0);
    assert_eq!(combined("2026年", json!({"tcy": 4})), 1);
}

#[test]
fn stops_find_their_corner_without_the_fonts_help() {
    // A font with vertical forms, and one that has neither those nor vertical metrics.
    for name in [CJK, "ZCOOLQingKeHuangYou-Regular.ttf"] {
        let ink = column("，", name, json!({}))["ink"].clone();
        let side = |index: usize| ink[index].as_f64().unwrap();
        assert!((side(2) - 361.0).abs() < 1.5 && side(0) > 335.0, "{name}: {ink}");
        assert!(side(1) < 5.0 && side(3) < 40.0, "{name}: {ink}");
        // An opening bracket lies across the lower half of its cell.
        let ink = column("「", name, json!({}))["ink"].clone();
        let side = |index: usize| ink[index].as_f64().unwrap();
        assert!(side(1) > 50.0 && side(2) - side(0) > side(3) - side(1), "{name}: {ink}");
    }
}

#[test]
fn columns_go_from_right_to_left() {
    let layout = column("一二三四五", CJK, json!({"frame": {"h": 200}}));
    let lines = layout["lines"].as_array().unwrap();
    assert_eq!(lines.iter().map(|line| line["x"].as_f64().unwrap()).collect::<Vec<_>>(), [250.0, 100.0, -50.0]);
    assert_eq!(lines[0]["baseline"], 325.0);
    assert_eq!(layout["block"], json!([-50.0, 0.0, 450.0, 200.0]));
}

#[test]
fn a_path_and_a_line_take_no_notice_of_columns() {
    for changes in [json!({}), json!({"path": {"source": {"type": "ellipse", "cx": 200, "cy": 100, "rx": 80, "ry": 80}}})] {
        let mut frame: Value = serde_json::from_str(&text_frame("第12月AB", CJK, changes.clone())).unwrap();
        let before = draw(&frame.to_string());
        frame["para"]["tcy"] = json!(4);
        frame["spans"] = json!([{"start": 1, "end": 2, "tcy": true}]);
        if changes.get("path").is_some() {
            frame["para"]["dir"] = json!("vertical");
        }
        assert!(before == draw(&frame.to_string()), "{changes}");
    }
}

#[test]
fn odd_columns_are_drawn_without_a_panic() {
    for (text, style) in [
        ("", json!({})),
        ("\n\n", json!({})),
        (" \t\u{3000}", json!({"tcy": true})),
        ("\u{0}\u{200D}\u{FE0F}\u{301}", json!({"tcy": true})),
        ("12\u{301}3", json!({})),
        ("，。\r\n“”", json!({"size": 0})),
        ("12国A", json!({"size": 1e5, "scale_x": 1000, "scale_y": 0})),
        ("12国A", json!({"size": 1e5, "scale_x": 0, "scale_y": 1000})),
        ("一二三四五六七八九", json!({"tcy": true})),
        ("اب12ג", json!({"font": MONO})),
    ] {
        let mut frame: Value = serde_json::from_str(&text_frame(text, CJK, json!({}))).unwrap();
        frame["para"] = json!({"dir": "vertical", "align": "justify"});
        frame["frame"] = json!({"x": 0, "y": 0, "w": 10, "h": 0});
        for (key, value) in style.as_object().unwrap() {
            frame["style"][key] = value.clone();
        }
        font(MONO);
        let frame = frame.to_string();
        render(&frame, 400, 200, PixelLayout::BgraStraight).unwrap_or_else(|error| panic!("{text:?} {style}: {error}"));
        layout_of(&frame);
        outline_json(&frame).unwrap();
    }
}

#[test]
fn outlines_tell_what_a_gradient_runs_across() {
    let outlines = |changes: Value| -> Value {
        serde_json::from_str(&outline_json(&text_frame("国国", CJK, changes)).unwrap()).unwrap()
    };
    let flat = outlines(json!({}));
    assert_eq!(flat["block"], json!([140.0, 70.0, 120.0, 60.0]));
    assert_eq!(flat["lines"], json!([[140.0, 70.0, 120.0, 60.0]]));
    assert_eq!((&flat["clusters"][1]["box"], &flat["clusters"][1]["turn"]), (&json!([200.0, 70.0, 60.0, 60.0]), &json!(0.0)));
    let column = outlines(json!({"para": {"dir": "vertical"}, "frame": {"x": 200, "y": 40}}));
    assert_eq!(column["clusters"][1]["box"].as_array().unwrap()[2..], [json!(60.0), json!(60.0)]);
    assert_eq!(column["block"].as_array().unwrap()[2..], [json!(60.0), json!(120.0)]);
    // On a line that runs straight down, characters lie on their backs.
    let down = outlines(json!({"para": {}, "path": {"source": {"type": "path", "pts": [[200, 20, 200, 20, 200, 20], [200, 180, 200, 180, 200, 180]]}}}));
    assert_eq!(down["clusters"][0]["turn"], 90.0);
    assert_eq!(down["clusters"][0]["box"], json!([192.8, 20.0, 60.0, 60.0]));
}
