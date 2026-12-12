//! The feather: what it should be is worked out here by trying every point of the outline.

use crate::feather::{Field, Widths};
use crate::frame::parse;
use crate::raster::regions;
use crate::{Error, Layout, MAX_FEATHER, render};

fn frame(size: (f64, f64), items: &[String]) -> String {
    format!(r#"{{"v": 1, "size": [{}, {}], "items": [{}]}}"#, size.0, size.1, items.join(", "))
}

fn alpha(json: &str, width: u32, height: u32) -> Vec<u8> {
    let pixels = render(json, width, height, Layout::RgbaPremul).expect("renders");
    pixels.chunks_exact(4).map(|px| px[3]).collect()
}

fn corners(points: &[(f64, f64)]) -> String {
    let rows: Vec<String> = points.iter().map(|(x, y)| format!("[{x}, {y}, {x}, {y}, {x}, {y}]")).collect();
    format!("[{}]", rows.join(", "))
}

const WHITE: &str = r#"{"color": [1, 1, 1, 1]}"#;
const SQUARE: [(f64, f64); 4] = [(60.0, 60.0), (140.0, 60.0), (140.0, 140.0), (60.0, 140.0)];

fn fade(x: f64) -> f64 {
    let left = 1.0 - x.clamp(0.0, 1.0);
    left * left * (3.0 - 2.0 * left)
}

#[test]
fn one_width_fades_with_the_distance_to_the_edge() {
    let item = format!(r#"{{"paths": [{{"type": "rect", "cx": 100, "cy": 100, "w": 80, "h": 80}}], "fill": {WHITE}, "feather": 30}}"#);
    let found = alpha(&frame((200.0, 200.0), &[item]), 200, 200);
    for y in 0..200 {
        for x in 0..200 {
            let outside = |at: usize| (f64::from(at as u32) + 0.5 - 100.0).abs() - 40.0;
            let far = outside(x).max(0.0).hypot(outside(y).max(0.0));
            let wanted = if outside(x) < 0.0 && outside(y) < 0.0 { 255.0 } else { 255.0 * fade(far / 30.0) };
            assert!((f64::from(found[y * 200 + x]) - wanted).abs() <= 1.0, "{x}, {y}: {} is not {wanted}", found[y * 200 + x]);
        }
    }
}

#[test]
fn widths_at_the_vertices_blend_along_the_edge() {
    let factors = [1.0, 0.2, 0.0, 0.6];
    let item = format!(
        r#"{{"paths": [{{"type": "path", "closed": true, "pts": {}, "feather": [1, 0.2, 0, 0.6]}}], "fill": {WHITE}, "feather": 50}}"#,
        corners(&SQUARE)
    );
    let found = alpha(&frame((200.0, 200.0), &[item]), 200, 200);
    let mut outline = Vec::new();
    for side in 0..4 {
        let ((x0, y0), (x1, y1)) = (SQUARE[side], SQUARE[(side + 1) % 4]);
        for step in 0..800 {
            let t = f64::from(step) / 800.0;
            let width = 50.0 * (factors[side] + (factors[(side + 1) % 4] - factors[side]) * t * t * (3.0 - 2.0 * t));
            outline.push((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, width));
        }
    }
    let mut worst = (0.0f64, 0, 0, 0.0);
    for y in 0..200 {
        for x in 0..200 {
            let (px, py) = (f64::from(x) + 0.5, f64::from(y) + 0.5);
            let inside = (60.0..140.0).contains(&px) && (60.0..140.0).contains(&py);
            let best = outline.iter().map(|(ox, oy, width)| (px - ox).hypot(py - oy) / width.max(1e-9)).fold(f64::INFINITY, f64::min);
            let wanted = if inside { 255.0 } else { 255.0 * fade(best) };
            let off = (f64::from(found[(y * 200 + x) as usize]) - wanted).abs();
            // In the pixel at the edge a width of a fraction of a pixel tells: straight pieces come close, not equal.
            let close = (px - px.clamp(60.0, 140.0)).hypot(py - py.clamp(60.0, 140.0)) < 1.0;
            if off > worst.0 && !close {
                worst = (off, x, y, wanted);
            }
        }
    }
    assert!(worst.0 <= 6.0, "differs by up to {worst:?}");
}

#[test]
fn a_feather_of_next_to_nothing_is_the_plain_edge() {
    let item = |feather: &str| {
        format!(r#"{{"paths": [{{"type": "ellipse", "cx": 50, "cy": 50, "rx": 30.3, "ry": 22.7}}], "fill": {WHITE}, "stroke": null{feather}}}"#)
    };
    let draw = |feather: &str| alpha(&frame((100.0, 100.0), &[item(feather)]), 100, 100);
    let plain = draw("");
    assert_eq!(plain, draw(r#", "feather": 0"#));
    let thin = draw(r#", "feather": 0.001"#);
    assert!(plain.iter().zip(&thin).all(|(a, b)| a.abs_diff(*b) <= 1));
}

#[test]
fn the_bytes_of_an_item_without_a_feather_do_not_depend_on_its_neighbour() {
    let sharp = format!(r#"{{"paths": [{{"type": "star", "cx": 60, "cy": 60, "points": 5, "outer": 40, "inner": 18}}], "fill": {WHITE}}}"#);
    let soft = format!(r#"{{"paths": [{{"type": "ellipse", "cx": 160, "cy": 160, "rx": 10, "ry": 10}}], "fill": {WHITE}, "feather": 12}}"#);
    let alone = alpha(&frame((200.0, 200.0), &[sharp.clone()]), 200, 200);
    let both = alpha(&frame((200.0, 200.0), &[soft, sharp]), 200, 200);
    for y in 0..110 {
        assert_eq!(alone[y * 200..y * 200 + 110], both[y * 200..y * 200 + 110]);
    }
}

#[test]
fn the_hole_of_a_ring_gets_a_soft_edge_too_and_a_trim_keeps_the_widths() {
    let ring = format!(
        r#"{{"paths": [{{"type": "ellipse", "cx": 100, "cy": 100, "rx": 80, "ry": 80}}, {{"type": "ellipse", "cx": 100, "cy": 100, "rx": 40, "ry": 40, "reverse": true}}], "fill": {WHITE}, "feather": 20}}"#
    );
    let found = alpha(&frame((200.0, 200.0), &[ring]), 200, 200);
    assert_eq!((found[100 * 200 + 40], found[100 * 200 + 100]), (255, 0));
    assert!((20..235).contains(&found[100 * 200 + 70]), "{}", found[100 * 200 + 70]);

    // Wide at the left end, nothing at the right end; half the line is drawn.
    let line = format!(
        r#"{{"paths": [{{"type": "path", "closed": false, "pts": {}, "feather": [1, 0]}}], "stroke": {{"color": [1, 1, 1, 1], "width": 4}}, "trim": {{"start": 0.5, "end": 1}}, "feather": 40}}"#,
        corners(&[(20.0, 100.0), (180.0, 100.0)])
    );
    let found = alpha(&frame((200.0, 200.0), &[line]), 200, 200);
    let reach = |x: usize| (0..100).filter(|y| found[y * 200 + x] > 2).count();
    assert!(reach(104) > 15 && reach(104) < 25, "half the width is left in the middle: {}", reach(104));
    assert!(reach(175) < 5, "{}", reach(175));
    assert!(reach(40) < 2, "the first half is trimmed away: {}", reach(40));
}

#[test]
fn the_same_look_at_every_output_size_and_twice_the_same_bytes() {
    let item = format!(
        r#"{{"paths": [{{"type": "path", "closed": true, "pts": {}, "feather": [1, 0.1, 0.8, 0.3]}}], "fill": {WHITE}, "feather": 40}}"#,
        corners(&SQUARE)
    );
    let json = frame((200.0, 200.0), &[item]);
    let (small, large) = (alpha(&json, 200, 200), alpha(&json, 800, 800));
    for y in 0..200usize {
        for x in 0..200usize {
            let mean: u32 = (0..16).map(|k| u32::from(large[(y * 4 + k / 4) * 800 + x * 4 + k % 4])).sum::<u32>() / 16;
            assert!(u32::from(small[y * 200 + x]).abs_diff(mean) <= 8, "{x}, {y}: {} and {mean}", small[y * 200 + x]);
        }
    }
    assert_eq!(large, alpha(&json, 800, 800));
}

#[test]
fn the_bytes_do_not_depend_on_how_many_threads_share_the_rows() {
    let star: Vec<(f64, f64)> = (0..14)
        .map(|i| {
            let (far, turn) = (if i % 2 == 0 { 170.0 } else { 80.0 }, f64::from(i) * std::f64::consts::PI / 7.0);
            (233.0 + far * turn.cos(), 201.0 + far * turn.sin())
        })
        .collect();
    for factors in ["", r#", "feather": [1, 0.2, 0.7, 0, 0.5, 1, 1, 0.1, 0.9, 0.4, 0, 0, 1, 0.6]"#] {
        let item = format!(
            r#"{{"paths": [{{"type": "path", "closed": true, "pts": {}{factors}}}], "fill": {WHITE}, "feather": 90}}"#,
            corners(&star)
        );
        let item = parse(&frame((470.0, 410.0), &[item])).expect("a document").items.remove(0);
        let mut outline = kurbo::BezPath::new();
        for contour in regions(&item).iter().flatten() {
            contour.push_to(&mut outline);
        }
        let widths = Widths::new(item.feather, &item.paths, &item.factors, true, 0.1);
        let field = Field::new(&outline, &widths, kurbo::Affine::IDENTITY, 0.1, 1.0);
        let area = field.area(1.0, 1.0, 470, 410);
        let painted = |threads: usize| {
            let mut mask = vec![0u8; 470 * 410];
            field.paint_on(threads, &mut mask, 470, area, 1.0, 1.0);
            mask
        };
        let alone = painted(1);
        assert!(alone.iter().any(|&value| value > 200) && alone.iter().any(|&value| value > 0 && value < 50));
        for threads in [2, 3, 8, 50] {
            assert!(alone == painted(threads), "{threads} threads");
        }
    }
}

#[test]
fn a_copy_is_the_first_one_moved() {
    let item = |ops: &str, cx: f64| {
        format!(
            r#"{{"paths": [{{"type": "path", "closed": true, "pts": {}, "feather": [1, 0, 0.5, 0.2]}}], {ops} "fill": {WHITE}, "stroke": {{"color": [1, 1, 1, 1], "width": 3}}, "feather": 16}}"#,
            corners(&[(cx, 40.0), (cx + 30.0, 40.0), (cx + 30.0, 70.0), (cx, 70.0)])
        )
    };
    let repeated = item(r#""ops": [{"type": "repeater", "copies": 2, "position": [100, 0]}],"#, 30.0);
    let two = alpha(&frame((200.0, 120.0), &[repeated]), 200, 120);
    let apart = alpha(&frame((200.0, 120.0), &[item("", 30.0), item("", 130.0)]), 200, 120);
    assert!(two.iter().zip(&apart).all(|(a, b)| a.abs_diff(*b) <= 1));
}

#[test]
fn odd_documents_are_refused_or_drawn_but_never_panic() {
    let item = |path: &str, feather: &str| format!(r#"{{"paths": [{path}], "fill": {WHITE}, "stroke": {{"color": [1, 1, 1, 1], "width": 2}}, "feather": {feather}}}"#);
    let refused = |item: String, wanted: &str| match render(&frame((50.0, 50.0), &[item]), 50, 50, Layout::RgbaPremul) {
        Err(Error::Invalid(message)) => assert!(message.contains(wanted), "{message}"),
        other => panic!("{other:?}"),
    };
    let square = corners(&[(10.0, 10.0), (40.0, 10.0), (40.0, 40.0)]);
    let path = |feather: &str| format!(r#"{{"type": "path", "closed": true, "pts": {square}, "feather": {feather}}}"#);
    refused(item(&path("[1, 1]"), "5"), "items[0].paths[0].feather: expected one number per vertex (3)");
    refused(item(&path("[1, -1, 1]"), "5"), "items[0].paths[0].feather[1]: must not be negative");
    refused(item(&path("[1, 1, 1]"), "-5"), "items[0].feather: must not be negative");
    refused(item(&path("[1, 1, 1]"), &format!("{}", MAX_FEATHER + 1.0)), "items[0].feather: must be at most");
    refused(item(r#"{"type": "rect", "cx": 1, "cy": 1, "w": 1, "h": 1, "feather": [1]}"#, "5"), "unknown field \"feather\"");
    let drawn = |item: String| render(&frame((50.0, 50.0), &[item]), 50, 50, Layout::RgbaPremul).expect("draws");
    for path in [
        r#"{"type": "path", "closed": true, "pts": [], "feather": []}"#.to_owned(),
        r#"{"type": "path", "closed": false, "pts": [[5, 5, 5, 5, 5, 5]], "feather": [3]}"#.to_owned(),
        r#"{"type": "path", "closed": true, "pts": [[5, 5, 5, 5, 5, 5], [5, 5, 5, 5, 5, 5]], "feather": [3, 1]}"#.to_owned(),
        r#"{"type": "rect", "cx": 1e6, "cy": -1e6, "w": 9e6, "h": 2e6}"#.to_owned(),
        path("[0, 0, 0]"),
        path("[1000, 0, 1e7]"),
    ] {
        drawn(item(&path, "2000"));
    }
}
