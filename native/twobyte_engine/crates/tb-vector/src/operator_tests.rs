use kurbo::{Affine, BezPath, Circle, ParamCurve, PathSeg, Point, Rect, Shape as _};

use crate::boolean::{self, Mode, Region, contours_of};
use crate::frame::Rule;
use crate::shapes::Contour;
use crate::{Layout, operators, outlines, render};

// ---- helpers ---------------------------------------------------------------------------------

fn circle(x: f64, y: f64, r: f64) -> Vec<Contour> {
    contours_of(&Circle::new((x, y), r).to_path(1e-3))
}

fn rect(x0: f64, y0: f64, x1: f64, y1: f64) -> Vec<Contour> {
    contours_of(&Rect::new(x0, y0, x1, y1).to_path(1e-3))
}

fn svg(text: &str) -> Vec<Contour> {
    contours_of(&BezPath::from_svg(text).unwrap())
}

fn bez(contours: &[Contour]) -> BezPath {
    let mut path = BezPath::new();
    contours.iter().for_each(|contour| contour.push_to(&mut path));
    path
}

/// Finely flattened outlines: kurbo's own winding number slips beside a cusp, so it is counted on
/// these instead.
struct Lines(Vec<(Point, Point)>);

impl Lines {
    fn new(contours: &[Contour]) -> Self {
        let mut lines = Vec::new();
        for contour in contours {
            for segment in &contour.segments {
                let steps = if matches!(segment, PathSeg::Line(_)) { 1 } else { 400 };
                let at = |k: usize| if k == steps { segment.end() } else { segment.eval(k as f64 / steps as f64) };
                lines.extend((0..steps).map(|k| (at(k), at(k + 1))));
            }
            lines.push((contour.segments[contour.segments.len() - 1].end(), contour.segments[0].start()));
        }
        Self(lines)
    }

    fn winding(&self, p: Point) -> i32 {
        let side = |a: Point, b: Point| (b - a).cross(p - a);
        self.0
            .iter()
            .map(|&(a, b)| match (a.y <= p.y, b.y <= p.y) {
                (true, false) if side(a, b) > 0.0 => 1,
                (false, true) if side(a, b) < 0.0 => -1,
                _ => 0,
            })
            .sum()
    }

    fn holds(&self, rule: Rule, p: Point) -> bool {
        let turns = self.winding(p);
        if rule == Rule::EvenOdd { turns % 2 != 0 } else { turns != 0 }
    }
}

fn wanted(mode: Mode, inside: &[bool]) -> bool {
    match mode {
        Mode::Add => inside.iter().any(|&b| b),
        Mode::Subtract => inside[0] && !inside[1..].iter().any(|&b| b),
        Mode::Intersect => inside.iter().all(|&b| b),
        Mode::Exclude => inside.iter().filter(|&&b| b).count() % 2 == 1,
    }
}

const MODES: [Mode; 4] = [Mode::Add, Mode::Subtract, Mode::Intersect, Mode::Exclude];

/// Checks a result against the winding numbers of the inputs on a grid, away from every outline.
fn check(name: &str, inputs: &[(Vec<Contour>, Rule)], mode: Mode, side: usize) -> Vec<Contour> {
    let regions: Vec<Region> = inputs.iter().map(|(contours, rule)| Region { contours, rule: *rule }).collect();
    let out = boolean::combine(&regions, mode).expect(name);
    let mut bounds = Rect::new(f64::MAX, f64::MAX, f64::MIN, f64::MIN);
    for (contours, _) in inputs {
        if !contours.is_empty() {
            bounds = bounds.union(bez(contours).bounding_box());
        }
    }
    let paths: Vec<BezPath> = inputs.iter().map(|(contours, _)| bez(contours)).collect();
    let lines: Vec<Lines> = inputs.iter().map(|(contours, _)| Lines::new(contours)).collect();
    let result = Lines::new(&out);
    for i in 0..side {
        for j in 0..side {
            let p = Point::new(
                bounds.x0 + bounds.width() * (i as f64 + 0.387) / side as f64,
                bounds.y0 + bounds.height() * (j as f64 + 0.613) / side as f64,
            );
            let inside: Vec<bool> = lines.iter().zip(inputs).map(|(lines, (_, rule))| lines.holds(*rule, p)).collect();
            let want = wanted(mode, &inside);
            let turns = result.winding(p);
            let right = (turns != 0) == want && (turns % 2 != 0) == want;
            let edge = || {
                use kurbo::ParamCurveNearest;
                paths.iter().flat_map(BezPath::segments).map(|s| s.nearest(p, 1e-6).distance_sq.sqrt()).fold(f64::MAX, f64::min)
            };
            assert!(right || edge() < 0.02, "{name}, {mode:?}: wrong at {p:?} (wanted {want}, winds {turns})");
        }
    }
    for contour in &out {
        assert!(contour.closed);
        for (index, segment) in contour.segments.iter().enumerate() {
            let next = &contour.segments[(index + 1) % contour.segments.len()];
            assert_eq!(segment.end(), next.start(), "{name}, {mode:?}: the contour is in one piece");
        }
    }
    out
}

fn curves(contours: &[Contour]) -> usize {
    contours.iter().flat_map(|c| &c.segments).filter(|s| matches!(s, PathSeg::Cubic(_))).count()
}

fn segments(contours: &[Contour]) -> usize {
    contours.iter().map(|c| c.segments.len()).sum()
}

fn area(contours: &[Contour]) -> f64 {
    bez(contours).area()
}

// ---- boolean operations ----------------------------------------------------------------------

#[test]
fn boolean_operations_are_right_on_hard_outlines() {
    let eight = "M0 0C100 0 100 100 200 100C300 100 300 0 200 0C100 0 100 100 0 100C-100 100 -100 0 0 0Z";
    let star = "M50 0L79 90L2 35L98 35L21 90Z";
    let n = Rule::NonZero;
    let e = Rule::EvenOdd;
    let mut far = circle(0.0, 0.0, 100.0);
    let mut far_square = rect(-40.0, -40.0, 130.0, 60.0);
    for contour in far.iter_mut().chain(&mut far_square) {
        contour.segments.iter_mut().for_each(|segment| *segment = Affine::translate((1e6, 1e6)) * *segment);
    }
    let mut reversed = circle(0.0, 0.0, 100.0);
    reversed = contours_of(&bez(&reversed).reverse_subpaths());
    let ring = [circle(0.0, 0.0, 100.0), circle(0.0, 0.0, 60.0)].concat();
    let cases: Vec<(&str, Vec<(Vec<Contour>, Rule)>)> = vec![
        ("identical circles", vec![(circle(0.0, 0.0, 100.0), n), (circle(0.0, 0.0, 100.0), n)]),
        ("identical, one the other way round", vec![(circle(0.0, 0.0, 100.0), n), (reversed, n)]),
        ("circles touching outside", vec![(circle(0.0, 0.0, 100.0), n), (circle(200.0, 0.0, 100.0), n)]),
        ("a circle touching inside", vec![(circle(0.0, 0.0, 100.0), n), (circle(50.0, 0.0, 50.0), n)]),
        ("rectangles sharing part of an edge", vec![(rect(0.0, 0.0, 100.0, 100.0), n), (rect(100.0, 20.0, 160.0, 100.0), n)]),
        ("a rectangle flush inside", vec![(rect(0.0, 0.0, 100.0, 100.0), n), (rect(0.0, 20.0, 30.0, 100.0), n)]),
        ("corner to corner", vec![(rect(0.0, 0.0, 100.0, 100.0), n), (rect(100.0, 100.0, 200.0, 200.0), n)]),
        ("a figure eight and a rectangle", vec![(svg(eight), n), (rect(-20.0, 30.0, 220.0, 70.0), n)]),
        ("a pentagram by even-odd and a circle", vec![(svg(star), e), (circle(50.0, 50.0, 30.0), n)]),
        ("a pentagram by nonzero and a circle", vec![(svg(star), n), (circle(50.0, 50.0, 30.0), n)]),
        ("a cubic with a loop and a circle", vec![(svg("M0 0C300 200 -200 200 100 0Z"), n), (circle(50.0, 100.0, 60.0), n)]),
        ("a cusp and a rectangle", vec![(svg("M0 0C100 100 0 100 100 0Z"), n), (rect(20.0, 20.0, 80.0, 90.0), n)]),
        ("almost the same circle", vec![(circle(0.0, 0.0, 100.0), n), (circle(1e-3, 0.0, 100.0), n)]),
        ("a ring with a hole and a circle", vec![(ring, e), (circle(80.0, 0.0, 70.0), n)]),
        ("three circles", vec![(circle(0.0, 0.0, 80.0), n), (circle(80.0, 0.0, 80.0), n), (circle(40.0, 70.0, 80.0), n)]),
        ("a line with no area", vec![(circle(0.0, 0.0, 100.0), n), (svg("M-50 0L50 0L-50 0Z"), n)]),
        ("far from the origin", vec![(far, n), (far_square, n)]),
        ("a path over itself", vec![(svg("M0 0L120 0L120 120L0 120ZM40 40L160 40L160 160L40 160Z"), n), (rect(60.0, 60.0, 100.0, 200.0), n)]),
        ("mixed rules, three inputs", vec![(svg(star), e), (svg(eight), n), (rect(10.0, 10.0, 90.0, 60.0), n)]),
        ("nothing first", vec![(Vec::new(), n), (circle(0.0, 0.0, 50.0), n)]),
    ];
    assert!(cases.len() >= 12);
    for (name, inputs) in &cases {
        for mode in MODES {
            check(name, inputs, mode, 60);
        }
    }
}

#[test]
fn boolean_operations_keep_curves_as_curves() {
    let square = rect(-40.0, -40.0, 40.0, 40.0);
    let disc = circle(0.0, 0.0, 50.0);
    let n = Rule::NonZero;
    let both = |mode| check("a disc and a square", &[(disc.clone(), n), (square.clone(), n)], mode, 40);
    for mode in MODES {
        let out = both(mode);
        assert!(curves(&out) >= 4, "{mode:?} keeps the arcs");
        assert!(segments(&out) <= 40, "{mode:?}: {} segments, not a polygon", segments(&out));
    }
    let disc_area = area(&disc).abs();
    let (union, common) = (area(&both(Mode::Add)), area(&both(Mode::Intersect)));
    assert!((union + common - disc_area - 6400.0).abs() < 0.01, "{union} + {common} is the two areas");
    assert!((area(&both(Mode::Subtract)) - (disc_area - common)).abs() < 0.01);

    // Untouched outlines come back as they went in, at the same start.
    let apart = check("apart", &[(disc.clone(), n), (circle(300.0, 0.0, 20.0), n)], Mode::Add, 40);
    assert_eq!(apart.len(), 2);
    assert_eq!(apart[0].segments.len(), disc[0].segments.len());
    assert!(apart[0].segments[0].start().distance(disc[0].segments[0].start()) < 1e-9);
}

#[test]
fn boolean_operations_are_right_on_random_curves() {
    let mut seed = 1u64;
    let mut random = move || {
        seed = seed.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1_442_695_040_888_963_407);
        (seed >> 33) as f64 / (1u64 << 31) as f64
    };
    for round in 0..300 {
        let mut blob = || {
            let mut path = BezPath::new();
            let mut p = || Point::new((random() * 40.0).round() * 10.0, (random() * 40.0).round() * 10.0);
            path.move_to(p());
            for side in 0..4 + round % 4 {
                if (side + round) % 3 == 0 { path.line_to(p()) } else { path.curve_to(p(), p(), p()) }
            }
            path.close_path();
            contours_of(&path)
        };
        let (a, b) = (blob(), blob());
        let rules = if round % 5 == 0 { (Rule::EvenOdd, Rule::NonZero) } else { (Rule::NonZero, Rule::NonZero) };
        check(&format!("random {round}"), &[(a, rules.0), (b, rules.1)], MODES[round % 4], 24);
    }
}

// ---- offset ----------------------------------------------------------------------------------

#[test]
fn an_offset_grows_and_shrinks_by_its_amount() {
    let n = Rule::NonZero;
    let square = rect(0.0, 0.0, 100.0, 60.0);
    let grown = boolean::offset(&square, n, 10.0, kurbo::Join::Miter, 4.0);
    assert!((area(&grown) - 120.0 * 80.0).abs() < 1e-6, "{}", area(&grown));
    assert_eq!(segments(&grown), 4, "still a rectangle");
    let round = boolean::offset(&square, n, 10.0, kurbo::Join::Round, 4.0);
    assert!((area(&round) - (120.0 * 80.0 - 400.0 + std::f64::consts::PI * 100.0)).abs() < 0.5, "{}", area(&round));
    let bevel = boolean::offset(&square, n, 10.0, kurbo::Join::Bevel, 4.0);
    assert!((area(&bevel) - (120.0 * 80.0 - 200.0)).abs() < 1e-6, "{}", area(&bevel));
    let shrunk = boolean::offset(&square, n, -10.0, kurbo::Join::Miter, 4.0);
    assert!((area(&shrunk) - 80.0 * 40.0).abs() < 1e-6, "{}", area(&shrunk));
    assert!(boolean::offset(&square, n, -31.0, kurbo::Join::Miter, 4.0).is_empty(), "gone once it is past the middle");

    let disc = boolean::offset(&circle(0.0, 0.0, 50.0), n, 10.0, kurbo::Join::Miter, 4.0);
    assert!((area(&disc) - std::f64::consts::PI * 3600.0).abs() < 3.0, "{}", area(&disc));
    // A hole closes as the shape grows.
    let ring = [circle(0.0, 0.0, 50.0), circle(0.0, 0.0, 20.0)].concat();
    let thick = boolean::offset(&ring, Rule::EvenOdd, 10.0, kurbo::Join::Miter, 4.0);
    assert!((area(&thick) - std::f64::consts::PI * (3600.0 - 100.0)).abs() < 4.0, "{}", area(&thick));
    let solid = boolean::offset(&ring, Rule::EvenOdd, 21.0, kurbo::Join::Miter, 4.0);
    assert_eq!(solid.len(), 1, "no speck where the hole was");
}

#[test]
fn an_offset_larger_than_a_curves_radius_leaves_nothing_behind() {
    let blob = svg("M0 0C60 0 60 8 30 8C20 8 20 90 60 90L0 90Z");
    for amount in [3.0, 8.0, 20.0, 45.0] {
        let grown = boolean::offset(&blob, Rule::NonZero, amount, kurbo::Join::Round, 4.0);
        let holes = grown.iter().filter(|contour| area(std::slice::from_ref(contour)) < 0.0).count();
        assert_eq!(holes, 0, "growing by {amount}");
        for p in [Point::new(5.0, 45.0), Point::new(0.0 - amount * 0.9, 45.0)] {
            assert!(Lines::new(&grown).holds(Rule::NonZero, p), "{amount}: {p:?} is covered");
        }
    }
}

// ---- operators in a frame --------------------------------------------------------------------

const SQUARE: &str = r#"{"type": "rect", "cx": 50, "cy": 50, "w": 40, "h": 40}"#;

fn item(paths: &str, ops: &str) -> String {
    format!(r#"{{"v": 1, "size": [200, 200], "items": [{{"paths": [{paths}], "ops": [{ops}], "fill": {{"color": [1, 0, 0, 1]}}}}]}}"#)
}

fn shown(paths: &str, ops: &str) -> serde_json::Value {
    serde_json::from_str(&outlines(&item(paths, ops)).expect("outlines")).unwrap()
}

fn copies(value: &serde_json::Value) -> usize {
    value[0].as_array().unwrap().len()
}

#[test]
fn an_empty_operator_list_draws_the_same_bytes() {
    let plain = item(SQUARE, "").replace(r#""ops": [], "#, "");
    let with = item(SQUARE, "");
    assert_ne!(plain, with);
    assert_eq!(render(&plain, 200, 200, Layout::RgbaPremul).unwrap(), render(&with, 200, 200, Layout::RgbaPremul).unwrap());
}

#[test]
fn a_repeater_stacks_its_copies_and_fades_them() {
    let repeater = |more: &str| format!(r#"{{"type": "repeater", "copies": 3, "position": [50, 0]{more}}}"#);
    let below = shown(SQUARE, &repeater(r#", "end_opacity": 0.4"#));
    let opacity: Vec<f64> = below[0].as_array().unwrap().iter().map(|copy| copy["opacity"].as_f64().unwrap()).collect();
    let expected = [0.6, 0.8, 1.0];
    assert!(opacity.iter().zip(expected).all(|(a, b)| (a - b).abs() < 1e-12), "{opacity:?}: the original is painted last");
    let above = shown(SQUARE, &repeater(r#", "above": true"#));
    assert_eq!(above[0][2]["regions"][0][0]["pts"][0][0], 170.0, "the last copy is painted last");
    let partial = shown(SQUARE, r#"{"type": "repeater", "copies": 2.25}"#);
    assert_eq!((copies(&partial), partial[0][0]["opacity"].as_f64()), (3, Some(0.25)));
    assert_eq!(copies(&shown(SQUARE, r#"{"type": "repeater", "copies": 0}"#)), 0);
}

#[test]
fn a_copy_that_only_moved_takes_over_the_first_ones_stroke() {
    // A scale this near 1 moves nothing anyone could see, but every stroke is expanded anew.
    let picture = |scale: f64| {
        let path = r#"{"type":"path","closed":true,"pts":[[14,44,20,30,30,14],[48,28,60,20,82,14],[62,66,44,70,28,76]]}"#;
        let op = format!(r#"{{"type":"repeater","copies":7,"position":[31,12],"rotation":23,"anchor":[40,40],"scale":[{scale},{scale}]}}"#);
        let frame = format!(
            r##"{{"v":1,"size":[300,200],"items":[{{"paths":[{path}],"ops":[{op}],
                "stroke":{{"color":[1,0.5,0.2,0.6],"width":7,"cap":"round","join":"round","miter":4,"dash":[14,9],"dash_offset":3}}}}]}}"##
        );
        render(&frame, 600, 300, Layout::RgbaPremul).unwrap()
    };
    let (reused, anew) = (picture(1.0), picture(1.000_000_1));
    assert!(reused.iter().any(|&value| value > 0));
    let worst = reused.iter().zip(&anew).map(|(a, b)| a.abs_diff(*b)).max().unwrap();
    assert!(worst <= 16, "differs by {worst}");
}

#[test]
fn copies_and_detail_are_limited() {
    assert_eq!(copies(&shown(SQUARE, r#"{"type": "repeater", "copies": 5000}"#)), operators::MAX_COPIES);
    let twice = r#"{"type": "repeater", "copies": 60}, {"type": "repeater", "copies": 60}"#;
    assert_eq!(copies(&shown(SQUARE, twice)), 960, "the second one makes as many as fit");
    let fine = r#"{"type": "zigzag", "size": 2, "ridges": 1000}, "#.repeat(6) + r#"{"type": "wiggle", "size": 2, "detail": 1000}"#;
    let many = shown(SQUARE, &fine);
    let points = many[0][0]["regions"][0][0]["pts"].as_array().unwrap().len();
    assert!(points <= operators::MAX_SEGMENTS, "{points}");
    let copies_of_copies = r#"{"type": "offset", "amount": 1, "copies": 900}, {"type": "repeater", "copies": 900, "position": [1, 1]}"#;
    assert!(copies(&shown(SQUARE, copies_of_copies)) > 1);
}

#[test]
fn extreme_numbers_neither_panic_nor_hang() {
    let extreme = [
        r#"{"type": "repeater", "copies": 1000, "scale": [-2, 3], "rotation": 1e7, "position": [1e7, -1e7], "offset": -1e7}"#,
        r#"{"type": "repeater", "copies": 5, "scale": [0, 0], "offset": -2}"#,
        r#"{"type": "offset", "amount": 1e7, "copies": 1000}"#,
        r#"{"type": "offset", "amount": -1e7, "miter": 1e7}"#,
        r#"{"type": "round", "radius": 1e7}"#,
        r#"{"type": "zigzag", "size": 1e7, "ridges": 1e7, "smooth": true}"#,
        r#"{"type": "pucker", "amount": -1e7}"#,
        r#"{"type": "twist", "angle": 1e7, "center": [1e7, 1e7]}"#,
        r#"{"type": "wiggle", "size": 1e7, "detail": 3, "speed": 1e7, "time": 1e7, "seed": -1e7}"#,
        r#"{"type": "merge", "mode": "exclude"}"#,
    ];
    let paths = format!(
        r#"{SQUARE}, {{"type": "ellipse", "cx": 60, "cy": 50, "rx": 0, "ry": 30}}, {{"type": "path", "closed": false, "pts": [[1, 2, 1, 2, 1, 2], [9, 9, 9, 9, 9, 9]]}}"#
    );
    for first in extreme {
        for second in extreme {
            render(&item(&paths, &format!("{first}, {second}")), 100, 100, Layout::RgbaPremul).expect("draws");
        }
    }
}

#[test]
fn a_merge_takes_a_part_together_with_its_path() {
    let letter = format!(r#"{SQUARE}, {{"type": "rect", "cx": 50, "cy": 50, "w": 20, "h": 20, "reverse": true, "part": true}}"#);
    let bar = r#"{"type": "rect", "cx": 50, "cy": 50, "w": 200, "h": 4}"#;
    let cut = shown(&format!("{letter}, {bar}"), r#"{"type": "merge", "mode": "subtract"}"#);
    assert_eq!(cut[0][0]["regions"][0].as_array().unwrap().len(), 2, "the ring falls into an upper and a lower half");
    let common = shown(&format!("{letter}, {bar}"), r#"{"type": "merge", "mode": "intersect"}"#);
    assert_eq!(common[0][0]["regions"][0].as_array().unwrap().len(), 2, "and leaves two bits of bar beside the hole");
}

#[test]
fn a_wiggle_is_the_same_for_the_same_time_and_seed() {
    let at = |time: f64, seed: u32| {
        let op = format!(r#"{{"type": "wiggle", "size": 8, "detail": 6, "speed": 2, "time": {time}, "seed": {seed}}}"#);
        render(&item(SQUARE, &op), 120, 120, Layout::BgraStraight).unwrap()
    };
    assert_eq!(at(1.25, 3), at(1.25, 3));
    assert_ne!(at(1.25, 3), at(1.5, 3));
    assert_ne!(at(1.25, 3), at(1.25, 4));
}

#[test]
fn a_trim_one_after_another_runs_through_the_copies() {
    let line = r#"{"type": "path", "closed": false, "pts": [[10, 50, 10, 50, 10, 50], [50, 50, 50, 50, 50, 50]]}"#;
    let frame = format!(
        r#"{{"v": 1, "size": [100, 200], "items": [{{"paths": [{line}], "ops": [{{"type": "repeater", "copies": 2, "position": [0, 50]}}],
            "stroke": {{"color": [1, 1, 1, 1], "width": 10}}, "trim": {{"start": 0, "end": 0.5, "mode": "individual"}}}}]}}"#
    );
    let pixels = render(&frame, 100, 200, Layout::RgbaPremul).unwrap();
    let alpha = |x: usize, y: usize| pixels[(y * 100 + x) * 4 + 3];
    assert_eq!((alpha(30, 50), alpha(30, 100)), (255, 0), "the first copy is drawn whole before the second starts");
}

// ---- gradients -------------------------------------------------------------------------------

fn gradient_at(gradient: &str, ops: &str, x: usize, y: usize) -> [u8; 4] {
    let frame = format!(
        r#"{{"v": 1, "size": [200, 100], "items": [{{"paths": [{{"type": "rect", "cx": 50, "cy": 50, "w": 100, "h": 100}}], "ops": [{ops}],
            "fill": {{"gradient": {gradient}}}}}]}}"#
    );
    let pixels = render(&frame, 200, 100, Layout::RgbaPremul).unwrap();
    pixels[(y * 200 + x) * 4..][..4].try_into().unwrap()
}

#[test]
fn a_gradient_runs_over_the_paths_and_goes_along_with_a_copy() {
    let linear = r#"{"stops": [[0, [0, 0, 0, 1]], [1, [1, 1, 1, 1]]], "angle": 90}"#;
    let near = |a: u8, b: f64| (f64::from(a) - b).abs() <= 2.0;
    assert!(near(gradient_at(linear, "", 25, 50)[0], 255.0 * 0.255));
    assert!(near(gradient_at(linear, "", 75, 10)[0], 255.0 * 0.755));
    let down = r#"{"stops": [[0, [0, 0, 0, 1]], [1, [1, 1, 1, 1]]], "angle": 180}"#;
    assert!(near(gradient_at(down, "", 10, 75)[0], 255.0 * 0.755));
    let boxed = r#"{"stops": [[0, [0, 0, 0, 1]], [1, [1, 1, 1, 1]]], "box": [0, 0, 50, 100]}"#;
    assert_eq!(gradient_at(boxed, "", 80, 50)[0], 255);
    let radial = r#"{"type": "radial", "stops": [[0, [1, 1, 1, 1]], [1, [0, 0, 0, 1]]]}"#;
    assert!(gradient_at(radial, "", 50, 50)[0] >= 250);
    assert!(near(gradient_at(radial, "", 75, 50)[0], 255.0 * 0.49));
    let copy = r#"{"type": "repeater", "copies": 2, "position": [100, 0]}"#;
    assert_eq!(gradient_at(linear, copy, 25, 50), gradient_at(linear, copy, 125, 50));
    let faded = r#"{"type": "repeater", "copies": 2, "position": [100, 0], "end_opacity": 0}"#;
    assert_eq!(gradient_at(linear, faded, 150, 50)[3], 128);
}

#[test]
fn mistakes_in_operators_and_gradients_are_named() {
    let refused = |ops: &str| outlines(&item(SQUARE, ops)).unwrap_err().to_string();
    for (ops, part) in [
        (r#"{"type": "spin"}"#, "items[0].ops[0].type"),
        (r#"{"type": "round"}"#, "missing field \"radius\""),
        (r#"{"type": "round", "radius": 3, "size": 1}"#, "unknown field \"size\""),
        (r#"{"type": "round", "radius": 3}, {"type": "twist", "angle": "a"}"#, "items[0].ops[1].angle"),
        (r#"{"type": "repeater", "copies": -1}"#, "must not be negative"),
        (r#"{"type": "repeater", "copies": 1, "scale": [1]}"#, "expected 2 numbers"),
        (r#"{"type": "merge", "mode": "minus"}"#, "is not one of merge, add"),
        ("3", "expected an object with a \"type\""),
    ] {
        assert!(refused(ops).contains(part), "{ops}: {}", refused(ops));
    }
    let gradient = |text: &str| {
        render(&item(SQUARE, "").replace(r#""color": [1, 0, 0, 1]"#, text), 10, 10, Layout::RgbaPremul).unwrap_err().to_string()
    };
    assert!(gradient(r#""gradient": {"stops": [[0, [0, 0, 0, 1]]]}"#).contains("fill.gradient.stops: expected 2 to 64"));
    assert!(gradient(r#""gradient": {"stops": [[1, [0, 0, 0, 1]], [0, [0, 0, 0, 1]]]}"#).contains("must not go back"));
    assert!(gradient(r#""color": [0, 0, 0, 1], "gradient": {"stops": []}"#).contains("both"));
}
