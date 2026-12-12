use kurbo::{BezPath, ParamCurve, PathSeg, Point, Shape as _};

use crate::frame::{self, Shape, Source, Star, Trim, TrimMode};
use crate::raster::{premultiplied_rgba_to_straight_bgra, unpremultiply};
use crate::shapes::{self, Contour, KAPPA};
use crate::trim::{self, Ranges};
use crate::{Error, Layout, render};

// ---- helpers ---------------------------------------------------------------------------------

fn contour_of(shape: Shape) -> Contour {
    shapes::source_contour(&Source { shape, reverse: false, part: false }).expect("a drawable shape")
}

fn bez(contours: &[Contour]) -> BezPath {
    let mut path = BezPath::new();
    for contour in contours {
        contour.push_to(&mut path);
    }
    path
}

fn star(points: u32, rotation: f64, polygon: bool) -> Shape {
    Shape::Star(Star {
        cx: 50.0,
        cy: 50.0,
        points,
        outer: 40.0,
        inner: 20.0,
        outer_round: 0.0,
        inner_round: 0.0,
        rotation,
        polygon,
    })
}

fn line(x0: f64, y0: f64, x1: f64, y1: f64) -> String {
    format!(r#"{{"type": "path", "closed": false, "pts": [[{x0}, {y0}, {x0}, {y0}, {x0}, {y0}], [{x1}, {y1}, {x1}, {y1}, {x1}, {y1}]]}}"#)
}

fn open_line(length: f64) -> Contour {
    contour_of(Shape::Path { closed: false, pts: vec![[0.0; 6], [length, 0.0, length, 0.0, length, 0.0]] })
}

fn trim(start: f64, end: f64, offset: f64, mode: TrimMode) -> Trim {
    Trim { start, end, offset, mode }
}

fn frame(size: (f64, f64), items: &[String]) -> String {
    format!(r#"{{"v": 1, "size": [{}, {}], "items": [{}]}}"#, size.0, size.1, items.join(", "))
}

fn rgba(json: &str, width: u32, height: u32) -> Vec<u8> {
    render(json, width, height, Layout::RgbaPremul).expect("renders")
}

fn alpha(pixels: &[u8], width: u32, x: u32, y: u32) -> u8 {
    pixels[((y * width + x) * 4 + 3) as usize]
}

fn count_alpha(pixels: &[u8], keep: impl Fn(u8) -> bool) -> usize {
    pixels.chunks_exact(4).filter(|px| keep(px[3])).count()
}

const RED: &str = r#"{"color": [1, 0, 0, 1]}"#;

// ---- parametric shapes: start point and direction --------------------------------------------

#[test]
fn a_rectangle_starts_at_its_top_right_corner_and_runs_down_the_right_edge_clockwise() {
    let sharp = contour_of(Shape::Rect { cx: 50.0, cy: 40.0, w: 60.0, h: 20.0, r: 0.0 });
    assert_eq!(sharp.segments[0].start(), Point::new(80.0, 30.0));
    assert_eq!(sharp.segments[0].end(), Point::new(80.0, 50.0));
    assert!(sharp.closed && sharp.segments.len() == 4);
    let path = bez(&[sharp]);
    assert!(path.area() > 0.0, "clockwise on screen has positive area in y-down coordinates");
    assert_eq!(path.area(), 60.0 * 20.0);

    let round = contour_of(Shape::Rect { cx: 50.0, cy: 40.0, w: 60.0, h: 20.0, r: 5.0 });
    assert_eq!(round.segments[0].start(), Point::new(80.0, 35.0));
    assert_eq!(round.segments[0].end(), Point::new(80.0, 45.0));
    assert_eq!(round.segments.len(), 8);
    // The corner arcs are cubic quarter circles with Lottie's handle length.
    let PathSeg::Cubic(corner) = round.segments[1] else { panic!("the bottom-right corner is a cubic") };
    assert_eq!(corner.p0, Point::new(80.0, 45.0));
    assert!((corner.p1.y - (45.0 + 5.0 * KAPPA)).abs() < 1e-12 && corner.p1.x == 80.0);
    assert_eq!(corner.p3, Point::new(75.0, 50.0));
    let area = bez(&[round]).area();
    assert!(area > 0.0 && (area - (60.0 * 20.0 - (4.0 - std::f64::consts::PI) * 25.0)).abs() < 0.05, "{area}");

    // A radius past half the short side is clamped: the ends become half circles.
    let capsule = contour_of(Shape::Rect { cx: 50.0, cy: 40.0, w: 60.0, h: 20.0, r: 100.0 });
    assert_eq!(capsule.segments[0].start(), Point::new(80.0, 40.0));
}

#[test]
fn an_ellipse_starts_at_its_top_point_and_runs_right_first() {
    let ellipse = contour_of(Shape::Ellipse { cx: 50.0, cy: 40.0, rx: 30.0, ry: 20.0 });
    assert_eq!(ellipse.segments.len(), 4);
    assert_eq!(ellipse.segments[0].start(), Point::new(50.0, 20.0));
    assert_eq!(ellipse.segments[0].end(), Point::new(80.0, 40.0));
    assert_eq!(ellipse.segments[1].end(), Point::new(50.0, 60.0));
    let area = bez(&[ellipse]).area();
    assert!(area > 0.0 && (area / (std::f64::consts::PI * 600.0) - 1.0).abs() < 1e-3, "{area}");
}

#[test]
fn a_star_starts_at_an_outer_point_pointing_up_and_alternates_clockwise() {
    let five = contour_of(star(5, 0.0, false));
    assert_eq!(five.segments.len(), 10);
    let first = five.segments[0].start();
    assert!((first.x - 50.0).abs() < 1e-9 && (first.y - 10.0).abs() < 1e-9, "{first:?}");
    let second = five.segments[0].end();
    assert!(second.x > 50.0 && (second.distance(Point::new(50.0, 50.0)) - 20.0).abs() < 1e-9, "inner point to the right");
    assert!(bez(&[five]).area() > 0.0);

    let turned = contour_of(star(5, 90.0, false));
    let first = turned.segments[0].start();
    assert!((first.x - 90.0).abs() < 1e-9 && (first.y - 50.0).abs() < 1e-9, "rotation is clockwise: {first:?}");

    let hexagon = contour_of(star(6, 0.0, true));
    assert_eq!(hexagon.segments.len(), 6);
    let first = hexagon.segments[0].start();
    assert!((first.x - 50.0).abs() < 1e-9 && (first.y - 10.0).abs() < 1e-9);
    assert!(hexagon.segments[0].end().x > 50.0 && bez(&[hexagon]).area() > 0.0);
}

#[test]
fn star_roundness_is_a_tangent_handle_of_a_quarter_perimeter_segment() {
    let Shape::Star(mut round) = star(4, 0.0, true) else { unreachable!() };
    round.outer_round = 1.0;
    let outline = shapes::outline(&Shape::Star(round));
    let top = outline.vertices[0];
    let handle = 2.0 * std::f64::consts::PI * 40.0 / 16.0;
    assert!((top.outgoing.x - (50.0 + handle)).abs() < 1e-9 && (top.outgoing.y - 10.0).abs() < 1e-9);
    assert!((top.incoming.x - (50.0 - handle)).abs() < 1e-9);
}

#[test]
fn reversing_keeps_a_closed_start_point_and_flips_the_direction() {
    let shape = Shape::Rect { cx: 50.0, cy: 40.0, w: 60.0, h: 20.0, r: 5.0 };
    let forward = contour_of(shape.clone());
    let backward = shapes::source_contour(&Source { shape, reverse: true, part: false }).unwrap();
    assert_eq!(backward.segments[0].start(), forward.segments[0].start());
    assert_eq!(backward.segments[0].end(), forward.segments.last().unwrap().start());
    assert!((bez(&[backward]).area() + bez(&[forward]).area()).abs() < 1e-9);

    let open = Shape::Path { closed: false, pts: vec![[0.0; 6], [10.0, 0.0, 10.0, 0.0, 10.0, 0.0], [10.0, 10.0, 10.0, 10.0, 10.0, 10.0]] };
    let backward = shapes::source_contour(&Source { shape: open, reverse: true, part: false }).unwrap();
    assert_eq!(backward.segments[0].start(), Point::new(10.0, 10.0));
    assert_eq!(backward.segments[1].end(), Point::ORIGIN);
}

#[test]
fn a_pen_path_uses_its_handles_and_draws_nothing_with_fewer_than_two_points() {
    let curve = contour_of(Shape::Path { closed: true, pts: vec![[0.0, 0.0, -5.0, 5.0, 5.0, -5.0], [20.0, 0.0, 15.0, -5.0, 20.0, 0.0]] });
    assert_eq!(curve.segments.len(), 2);
    let PathSeg::Cubic(first) = curve.segments[0] else { panic!("handles make a cubic") };
    assert_eq!((first.p1, first.p2), (Point::new(5.0, -5.0), Point::new(15.0, -5.0)));
    let PathSeg::Cubic(closing) = curve.segments[1] else { panic!("the closing segment uses the first in-handle") };
    assert_eq!((closing.p1, closing.p2, closing.p3), (Point::new(20.0, 0.0), Point::new(-5.0, 5.0), Point::ORIGIN));
    for pts in [vec![], vec![[3.0; 6]], vec![[3.0; 6], [3.0; 6]]] {
        assert!(shapes::source_contour(&Source { shape: Shape::Path { closed: true, pts }, reverse: false, part: false }).is_none());
    }
}

// ---- trim ------------------------------------------------------------------------------------

#[test]
fn trim_ranges_follow_the_lottie_rules() {
    let simultaneous = |s, e, o| trim::ranges(&trim(s, e, o, TrimMode::Simultaneous));
    assert_eq!(simultaneous(0.3, 0.3, 0.25), Ranges::Nothing);
    assert_eq!(simultaneous(0.0, 1.0, 0.4), Ranges::All);
    assert_eq!(simultaneous(-2.0, 7.0, 0.4), Ranges::All, "start and end are clamped first");
    assert_eq!(simultaneous(0.6, 0.2, 0.0), Ranges::Parts(vec![(0.2, 0.6)]), "swapped when reversed");
    // The offset is in turns; only its fraction matters, negative ones included.
    assert_eq!(simultaneous(0.25, 0.5, -0.25), Ranges::Parts(vec![(0.0, 0.25)]));
    assert_eq!(simultaneous(0.5, 0.75, 2.5), Ranges::Parts(vec![(0.0, 0.25)]));
    assert_eq!(simultaneous(0.5, 0.75, 0.375), Ranges::Parts(vec![(0.875, 1.0), (0.0, 0.125)]));
    assert_eq!(simultaneous(0.5, 0.75, -0.625), Ranges::Parts(vec![(0.875, 1.0), (0.0, 0.125)]));
}

#[test]
fn trim_with_equal_start_and_end_draws_nothing() {
    let contours = vec![contour_of(Shape::Ellipse { cx: 0.0, cy: 0.0, rx: 10.0, ry: 10.0 })];
    assert!(trim::apply(contours, &trim(0.4, 0.4, 0.0, TrimMode::Simultaneous)).is_empty());
    let json = frame((40.0, 40.0), &[format!(
        r#"{{"paths": [{{"type": "rect", "cx": 20, "cy": 20, "w": 30, "h": 30}}], "fill": {RED},
            "stroke": {{"color": [0, 0, 1, 1], "width": 4}}, "trim": {{"start": 0.5, "end": 0.5}}}}"#
    )]);
    assert!(rgba(&json, 40, 40).iter().all(|&byte| byte == 0));
}

#[test]
fn trim_from_zero_to_one_leaves_the_path_closed_and_unchanged() {
    let contours = vec![contour_of(Shape::Rect { cx: 0.0, cy: 0.0, w: 10.0, h: 10.0, r: 2.0 })];
    let kept = trim::apply(contours.clone(), &trim(0.0, 1.0, 0.37, TrimMode::Simultaneous));
    assert_eq!(kept, contours);
    assert!(kept[0].closed);
}

#[test]
fn an_offset_that_wraps_gives_two_pieces_with_the_right_total_length() {
    let contours = vec![open_line(100.0)];
    let kept = trim::apply(contours, &trim(0.2, 0.6, 0.5, TrimMode::Simultaneous));
    assert_eq!(kept.len(), 2, "an open path is not joined across its ends");
    assert!(kept.iter().all(|contour| !contour.closed));
    assert!((trim::length(&kept) - 40.0).abs() < 1e-6, "{}", trim::length(&kept));
    assert_eq!(kept[0].segments[0].start(), Point::new(70.0, 0.0));
    assert_eq!(kept[0].segments.last().unwrap().end(), Point::new(100.0, 0.0));
    assert_eq!(kept[1].segments[0].start(), Point::ORIGIN);
    assert!((kept[1].segments.last().unwrap().end().x - 10.0).abs() < 1e-9);

    // On a closed path the two pieces are one open stroke that turns the corner at the seam.
    let square = vec![contour_of(Shape::Rect { cx: 50.0, cy: 50.0, w: 100.0, h: 100.0, r: 0.0 })];
    let kept = trim::apply(square, &trim(0.0, 0.25, 0.875, TrimMode::Simultaneous));
    assert_eq!(kept.len(), 1);
    assert!(!kept[0].closed);
    assert!((trim::length(&kept) - 100.0).abs() < 1e-6);
    assert_eq!(kept[0].segments[0].start(), Point::new(50.0, 0.0), "starts half way along the top edge");
    assert_eq!(kept[0].segments.last().unwrap().end(), Point::new(100.0, 50.0), "ends half way down the right edge");
}

#[test]
fn individual_mode_runs_one_range_across_the_end_of_one_path_and_the_start_of_the_next() {
    let contours = vec![open_line(100.0), open_line(100.0)];
    let kept = trim::apply(contours.clone(), &trim(0.4, 0.6, 0.0, TrimMode::Individual));
    assert_eq!(kept.len(), 2);
    assert_eq!(kept[0].segments[0].start(), Point::new(80.0, 0.0));
    assert_eq!(kept[0].segments[0].end(), Point::new(100.0, 0.0));
    assert_eq!(kept[1].segments[0].start(), Point::ORIGIN);
    assert!((kept[1].segments[0].end().x - 20.0).abs() < 1e-9);
    assert!((trim::length(&kept) - 40.0).abs() < 1e-6);

    // Simultaneous trims each path on its own length instead.
    let kept = trim::apply(contours.clone(), &trim(0.4, 0.6, 0.0, TrimMode::Simultaneous));
    assert_eq!(kept.len(), 2);
    assert_eq!(kept[0].segments[0].start(), Point::new(40.0, 0.0));
    assert_eq!(kept[1].segments[0].start(), Point::new(40.0, 0.0));

    // A range that ends exactly where the first path ends leaves nothing of the second.
    let kept = trim::apply(contours, &trim(0.25, 0.5, 0.0, TrimMode::Individual));
    assert_eq!(kept.len(), 1);
    assert_eq!(kept[0].segments[0].start(), Point::new(50.0, 0.0));
}

#[test]
fn individual_mode_keeps_a_closed_path_inside_the_range_whole() {
    let contours = vec![open_line(100.0), contour_of(Shape::Rect { cx: 0.0, cy: 0.0, w: 25.0, h: 25.0, r: 0.0 })];
    let kept = trim::apply(contours.clone(), &trim(0.4, 1.0, 0.0, TrimMode::Individual));
    assert_eq!(kept.len(), 2);
    assert_eq!(kept[1], contours[1]);
    assert!(kept[1].closed);
}

#[test]
fn a_trimmed_closed_path_gets_caps_at_its_new_ends() {
    // A 200 x 100 rectangle starting at its top-right corner: the first sixth is the right edge.
    let item = |cap: &str, trimmed: bool| {
        let trim = if trimmed { r#""trim": {"start": 0, "end": 0.16666666666666666}"# } else { r#""trim": null"# };
        format!(
            r#"{{"paths": [{{"type": "rect", "cx": 150, "cy": 100, "w": 200, "h": 100}}],
                "stroke": {{"color": [1, 1, 1, 1], "width": 20, "cap": "{cap}", "join": "miter"}}, {trim}}}"#
        )
    };
    let draw = |cap: &str, trimmed: bool| rgba(&frame((300.0, 200.0), &[item(cap, trimmed)]), 300, 200);
    let (right, top, bottom) = (250, 50, 150);
    let whole = draw("butt", false);
    assert_eq!(alpha(&whole, 300, right + 7, top - 7), 255, "the closed outline has a mitred corner");
    assert_eq!(alpha(&whole, 300, right + 7, bottom + 7), 255);
    let butt = draw("butt", true);
    assert_eq!(alpha(&butt, 300, right, 100), 255, "the right edge is still drawn");
    assert_eq!(alpha(&butt, 300, right + 7, top - 7), 0, "no corner: the trimmed path is open");
    assert_eq!(alpha(&butt, 300, right, bottom + 7), 0, "a butt cap stops at the end");
    assert_eq!(alpha(&butt, 300, right - 50, bottom), 0, "the bottom edge is trimmed away");
    let round = draw("round", true);
    assert_eq!(alpha(&round, 300, right, bottom + 7), 255, "a round cap reaches past the end");
    assert_eq!(alpha(&round, 300, right, top - 7), 255);
    assert_eq!(alpha(&round, 300, right + 8, bottom + 8), 0, "and is round, not square");
    let square = draw("square", true);
    assert_eq!(alpha(&square, 300, right + 8, bottom + 8), 255);
}

// ---- fill ------------------------------------------------------------------------------------

#[test]
fn even_odd_cuts_a_hole_and_nonzero_needs_a_reversed_inner_path_for_one() {
    let draw = |rule: &str, reverse: bool| {
        let item = format!(
            r#"{{"paths": [{{"type": "rect", "cx": 50, "cy": 50, "w": 80, "h": 80}},
                          {{"type": "ellipse", "cx": 50, "cy": 50, "rx": 20, "ry": 20, "reverse": {reverse}}}],
                "fill": {{"color": [0, 1, 0, 1], "rule": "{rule}"}}}}"#
        );
        rgba(&frame((100.0, 100.0), &[item]), 100, 100)
    };
    let even_odd = draw("evenodd", false);
    assert_eq!(alpha(&even_odd, 100, 50, 50), 0);
    assert_eq!(alpha(&even_odd, 100, 15, 50), 255);
    let nonzero = draw("nonzero", false);
    assert_eq!(alpha(&nonzero, 100, 50, 50), 255, "both clockwise: no hole");
    let reversed = draw("nonzero", true);
    assert_eq!(alpha(&reversed, 100, 50, 50), 0, "the reversed inner path winds back to zero");
    assert_eq!(alpha(&reversed, 100, 15, 50), 255);
    assert_eq!(reversed, even_odd);
}

#[test]
fn a_filled_rectangle_on_pixel_edges_covers_exactly_its_pixels() {
    let item = format!(r#"{{"paths": [{{"type": "rect", "cx": 50, "cy": 40, "w": 40, "h": 20}}], "fill": {RED}}}"#);
    let pixels = rgba(&frame((100.0, 80.0), &[item]), 100, 80);
    assert_eq!(count_alpha(&pixels, |a| a == 255), 40 * 20);
    assert_eq!(count_alpha(&pixels, |a| a != 0), 40 * 20, "no partly covered pixels on pixel edges");
    assert_eq!(alpha(&pixels, 100, 30, 30), 255);
    assert_eq!(alpha(&pixels, 100, 69, 49), 255);
    assert_eq!(alpha(&pixels, 100, 29, 30), 0);
    assert_eq!(alpha(&pixels, 100, 70, 49), 0);
    assert_eq!(&pixels[(40 * 100 + 50) * 4..][..4], &[255, 0, 0, 255]);
}

#[test]
fn an_open_path_is_closed_for_filling() {
    let triangle = r#"{"type": "path", "closed": false, "pts": [[10, 10, 10, 10, 10, 10], [90, 10, 90, 10, 90, 10], [90, 90, 90, 90, 90, 90]]}"#;
    let pixels = rgba(&frame((100.0, 100.0), &[format!(r#"{{"paths": [{triangle}], "fill": {RED}}}"#)]), 100, 100);
    assert_eq!(alpha(&pixels, 100, 70, 30), 255);
    assert_eq!(alpha(&pixels, 100, 30, 70), 0);
}

// ---- scale, layout, determinism --------------------------------------------------------------

#[test]
fn the_layer_is_stretched_over_the_output_with_separate_x_and_y_scales() {
    let items = [
        format!(r#"{{"paths": [{{"type": "rect", "cx": 50, "cy": 50, "w": 50, "h": 50}}], "fill": {RED}}}"#),
    ];
    let pixels = rgba(&frame((100.0, 100.0), &items), 200, 100);
    assert_eq!(count_alpha(&pixels, |a| a == 255), 100 * 50);
    assert_eq!(count_alpha(&pixels, |a| a != 0), 100 * 50);
    assert_eq!(alpha(&pixels, 200, 50, 25), 255);
    assert_eq!(alpha(&pixels, 200, 49, 25), 0);
    assert_eq!(alpha(&pixels, 200, 149, 74), 255);
    assert_eq!(alpha(&pixels, 200, 150, 74), 0);

    // A stroke is expanded in layer pixels, so a 10 px vertical line is 20 px wide here.
    let stroke = format!(r#"{{"paths": [{}], "stroke": {{"color": [1, 1, 1, 1], "width": 10}}}}"#, line(50.0, 0.0, 50.0, 100.0));
    let pixels = rgba(&frame((100.0, 100.0), &[stroke]), 200, 100);
    assert_eq!(count_alpha(&pixels, |a| a == 255), 20 * 100);
    assert_eq!(alpha(&pixels, 200, 90, 50), 255);
    assert_eq!(alpha(&pixels, 200, 109, 50), 255);
    assert_eq!(alpha(&pixels, 200, 89, 50), 0);
}

#[test]
fn a_frame_with_nothing_to_draw_is_all_zero() {
    for items in [
        vec![],
        vec![r#"{"paths": []}"#.to_string()],
        vec![format!(r#"{{"paths": [], "fill": {RED}}}"#)],
        vec![r#"{"paths": [{"type": "ellipse", "cx": 5, "cy": 5, "rx": 3, "ry": 3}], "fill": null, "stroke": null}"#.to_string()],
        vec![r#"{"paths": [{"type": "ellipse", "cx": 5, "cy": 5, "rx": 3, "ry": 3}], "fill": {"color": [1, 0, 0, 0]}}"#.to_string()],
        vec![r#"{"paths": [{"type": "ellipse", "cx": 5, "cy": 5, "rx": 3, "ry": 3}], "stroke": {"color": [1, 0, 0, 1], "width": 0}}"#.to_string()],
    ] {
        for layout in [Layout::RgbaPremul, Layout::BgraStraight] {
            let pixels = render(&frame((10.0, 10.0), &items), 16, 9, layout).unwrap();
            assert_eq!(pixels.len(), 16 * 9 * 4);
            assert!(pixels.iter().all(|&byte| byte == 0), "{items:?}");
        }
    }
}

fn busy_frame() -> String {
    let mut items = Vec::new();
    for index in 0..12 {
        let (x, y) = (30.0 + 25.0 * f64::from(index % 4), 30.0 + 30.0 * f64::from(index / 4));
        let source = match index % 4 {
            0 => format!(r#"{{"type": "rect", "cx": {x}, "cy": {y}, "w": 30, "h": 20, "r": 4}}"#),
            1 => format!(r#"{{"type": "ellipse", "cx": {x}, "cy": {y}, "rx": 14, "ry": 9}}"#),
            2 => format!(
                r#"{{"type": "star", "cx": {x}, "cy": {y}, "points": 5, "outer": 15, "inner": 7, "outer_round": 0.3, "inner_round": 0.1, "rotation": 13}}"#
            ),
            _ => format!(
                r#"{{"type": "path", "closed": true, "pts": [[{x}, {y}, {}, {}, {}, {}], [{}, {}, {}, {}, {}, {}], [{}, {}, {}, {}, {}, {}]]}}"#,
                x - 9.0, y + 3.0, x + 9.0, y - 3.0, x + 12.0, y + 10.0, x + 14.0, y + 2.0, x + 10.0, y + 18.0,
                x - 10.0, y + 12.0, x - 4.0, y + 16.0, x - 16.0, y + 8.0
            ),
        };
        let trim = if index % 3 == 0 { r#"{"start": 0.1, "end": 0.8, "offset": 0.3}"# } else { "null" };
        items.push(format!(
            r#"{{"paths": [{source}], "fill": {{"color": [{}, 0.5, 0.25, 0.7], "rule": "evenodd"}},
                "stroke": {{"color": [0.1, 0.2, 0.9, 0.85], "width": 3.5, "cap": "round", "join": "round",
                           "dash": [6, 3, 1], "dash_offset": 2.5}}, "trim": {trim}}}"#,
            f64::from(index) / 12.0
        ));
    }
    frame((140.0, 120.0), &items)
}

#[test]
fn the_same_frame_gives_the_same_bytes() {
    let json = busy_frame();
    for layout in [Layout::RgbaPremul, Layout::BgraStraight] {
        let first = render(&json, 333, 287, layout).unwrap();
        assert!(first.chunks_exact(4).filter(|px| px[3] != 0).count() > 5000);
        for _ in 0..3 {
            assert!(render(&json, 333, 287, layout).unwrap() == first);
        }
    }
}

#[test]
fn straight_bgra_is_the_premultiplied_rgba_divided_by_alpha_and_swapped() {
    let json = busy_frame();
    let premul = render(&json, 280, 240, Layout::RgbaPremul).unwrap();
    let straight = render(&json, 280, 240, Layout::BgraStraight).unwrap();
    let mut partial = 0;
    for (p, s) in premul.chunks_exact(4).zip(straight.chunks_exact(4)) {
        let a = p[3];
        assert_eq!(s[3], a);
        assert_eq!([s[0], s[1], s[2]], [unpremultiply(p[2], a), unpremultiply(p[1], a), unpremultiply(p[0], a)]);
        if a != 0 && a != 255 {
            partial += 1;
            // Multiplying back gives the premultiplied value again, within rounding.
            for (channel, premultiplied) in [(s[2], p[0]), (s[1], p[1]), (s[0], p[2])] {
                let back = (u32::from(channel) * u32::from(a) + 127) / 255;
                assert!(back.abs_diff(u32::from(premultiplied)) <= 1, "{p:?} -> {s:?}");
            }
        }
    }
    assert!(partial > 1000);
}

#[test]
fn unpremultiplying_matches_the_integer_formula_for_every_value() {
    for a in 0..=255u32 {
        for c in 0..=255u32 {
            let expected = if a == 0 { 0 } else { ((c * 255 + a / 2) / a).min(255) };
            assert_eq!(u32::from(unpremultiply(c as u8, a as u8)), expected, "c={c} a={a}");
        }
    }
    let mut pixels = vec![10, 20, 30, 0, 100, 50, 25, 255, 64, 32, 0, 128];
    premultiplied_rgba_to_straight_bgra(&mut pixels);
    assert_eq!(pixels, vec![0, 0, 0, 0, 25, 50, 100, 255, 0, 64, 128, 128]);
}

#[test]
fn half_transparent_red_is_premultiplied_by_tiny_skia_and_straight_again_in_bgra() {
    let item = r#"{"paths": [{"type": "rect", "cx": 8, "cy": 8, "w": 16, "h": 16}], "fill": {"color": [1, 0, 0, 0.5]}}"#;
    let json = frame((16.0, 16.0), &[item.to_string()]);
    let premul = render(&json, 16, 16, Layout::RgbaPremul).unwrap();
    let straight = render(&json, 16, 16, Layout::BgraStraight).unwrap();
    let centre = (8 * 16 + 8) * 4;
    assert_eq!(&premul[centre..centre + 4], &[128, 0, 0, 128]);
    assert_eq!(&straight[centre..centre + 4], &[0, 0, 255, 128]);
}

// ---- strokes and dashes ----------------------------------------------------------------------

#[test]
fn an_empty_or_zero_dash_pattern_is_a_solid_line_and_an_odd_one_repeats() {
    let draw = |dash: &str| {
        let item = format!(r#"{{"paths": [{}], "stroke": {{"color": [1, 1, 1, 1], "width": 4, "dash": {dash}}}}}"#, line(0.0, 10.0, 100.0, 10.0));
        rgba(&frame((100.0, 20.0), &[item]), 100, 20)
    };
    let solid = draw("[]");
    assert_eq!(count_alpha(&solid, |a| a == 255), 100 * 4);
    assert_eq!(draw("[0, 0]"), solid);
    // [10] means 10 on, 10 off.
    let odd = draw("[10]");
    assert_eq!(odd, draw("[10, 10]"));
    assert_eq!(count_alpha(&odd, |a| a == 255), 50 * 4);
    assert_eq!(alpha(&odd, 100, 5, 10), 255);
    assert_eq!(alpha(&odd, 100, 15, 10), 0);
    // [10, 5, 5] repeats as 10 on, 5 off, 5 on, 10 off, 5 on, 5 off.
    let three = draw("[10, 5, 5]");
    assert_eq!(three, draw("[10, 5, 5, 10, 5, 5]"));
    assert_eq!(alpha(&three, 100, 22, 10), 0);
    assert_eq!(alpha(&three, 100, 32, 10), 255);
}

#[test]
fn a_dash_pattern_too_fine_for_the_path_is_refused() {
    let item = format!(r#"{{"paths": [{}], "stroke": {{"color": [1, 1, 1, 1], "width": 1, "dash": [0.001, 0.001]}}}}"#, line(0.0, 0.0, 1000.0, 0.0));
    let error = render(&frame((1000.0, 10.0), &[item]), 100, 10, Layout::RgbaPremul).unwrap_err();
    assert!(matches!(&error, Error::Invalid(message) if message.contains("items[0].stroke.dash")), "{error}");
}

// ---- refusals --------------------------------------------------------------------------------

#[test]
fn bad_input_is_refused_with_where_and_why() {
    let cases: &[(&str, &str)] = &[
        ("not json", "not valid JSON"),
        ("[]", "frame: expected an object"),
        (r#"{"size": [10, 10], "items": []}"#, "missing field \"v\""),
        (r#"{"v": 2, "size": [10, 10], "items": []}"#, "version 2"),
        (r#"{"v": 1, "size": [10], "items": []}"#, "frame.size"),
        (r#"{"v": 1, "size": [0, 10], "items": []}"#, "frame.size"),
        (r#"{"v": 1, "size": [10, 10], "items": [], "extra": 1}"#, "unknown field \"extra\""),
        (r#"{"v": 1, "size": [10, 10], "items": [{"fill": null}]}"#, "items[0]: missing field \"paths\""),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "blob"}]}]}"#, "items[0].paths[0].type"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "rect", "cx": 1, "cy": 1, "w": 1}]}]}"#, "items[0].paths[0]: missing field \"h\""),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "rect", "cx": 1, "cy": 1, "w": -1, "h": 1}]}]}"#, "items[0].paths[0].w"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [], "stroke": {"color": [1, 1, 1, 1], "width": 1, "cap": "flat"}}]}"#, "items[0].stroke.cap"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [], "fill": {"color": [1, 1, 1]}}]}"#, "items[0].fill.color"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [], "fill": {"color": [1, 1, 1, 1], "colour": 1}}]}"#, "unknown field \"colour\""),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [], "trim": {"mode": "both"}}]}"#, "items[0].trim.mode"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [], "stroke": {"color": [1, 1, 1, 1], "width": 1, "dash": [1, -1]}}]}"#, "items[0].stroke.dash[1]"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "star", "cx": 1, "cy": 1, "points": 2, "outer": 3}]}]}"#, "items[0].paths[0].points"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "path", "pts": [[1, 2, 3, 4, 5, 6], [1, 2, 3, 4]]}]}]}"#, "items[0].paths[0].pts[1]: expected 6 numbers"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "path", "pts": [[1, 2, 3, 4, 5, "6"]]}]}]}"#, "items[0].paths[0].pts[0][5]"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "ellipse", "cx": 1e300, "cy": 1, "rx": 1, "ry": 1}]}]}"#, "out of range"),
        (r#"{"v": 1, "size": [10, 10], "items": [{"paths": [{"type": "ellipse", "cx": 1, "cy": 1, "rx": 1, "ry": 1, "reverse": 1}]}]}"#, "reverse"),
    ];
    for (json, expected) in cases {
        let error = render(json, 10, 10, Layout::RgbaPremul).expect_err(json);
        assert!(error.to_string().contains(expected), "{json}\n -> {error}\n does not mention {expected:?}");
    }
}

#[test]
fn sizes_outside_the_limits_are_refused() {
    let json = frame((10.0, 10.0), &[]);
    for (width, height) in [(0, 10), (10, 0), (16_385, 1), (1, 16_385), (16_384, 4097)] {
        let error = render(&json, width, height, Layout::RgbaPremul).unwrap_err();
        assert!(matches!(error, Error::Size(_)), "{width}x{height}: {error}");
    }
    assert!(crate::check_size(16_384, 4096).is_ok());
    assert!(crate::check_size(8192, 8192).is_ok());
    assert_eq!(Layout::from_name("bgra_straight"), Some(Layout::BgraStraight));
    assert_eq!(Layout::from_name("rgba_premul").map(Layout::name), Some("rgba_premul"));
    assert_eq!(Layout::from_name("bgra"), None);
}

#[test]
fn parsing_keeps_every_field() {
    let json = r#"{"v": 1, "size": [640, 360], "items": [{"paths": [
        {"type": "star", "cx": 1, "cy": 2, "points": 5.7, "outer": 3, "inner": 1, "outer_round": 0.5, "inner_round": 0.25, "rotation": 30, "polygon": true, "reverse": true}],
        "stroke": {"color": [0.5, 2, -1, 1], "width": 3, "cap": "square", "join": "bevel", "miter": 2, "dash": [4, 2], "dash_offset": -3},
        "trim": {"start": 0.2, "end": 0.9, "offset": -1.25, "mode": "individual"}}]}"#;
    let parsed = frame::parse(json).unwrap();
    assert_eq!((parsed.width, parsed.height), (640.0, 360.0));
    let item = &parsed.items[0];
    assert!(item.paths[0].reverse);
    let Shape::Star(star) = &item.paths[0].shape else { panic!() };
    assert_eq!((star.points, star.polygon, star.rotation, star.inner_round), (5, true, 30.0, 0.25));
    let stroke = item.stroke.as_ref().unwrap();
    assert!(matches!(stroke.paint, frame::Paint::Solid(color) if color.0 == [0.5, 1.0, 0.0, 1.0]), "colours are clamped to 0..1");
    assert_eq!((stroke.cap, stroke.join, stroke.miter, stroke.dash_offset), (kurbo::Cap::Square, kurbo::Join::Bevel, 2.0, -3.0));
    assert_eq!(stroke.dash, vec![4.0, 2.0]);
    let trim = item.trim.unwrap();
    assert_eq!((trim.start, trim.end, trim.offset, trim.mode), (0.2, 0.9, -1.25, TrimMode::Individual));
    assert!(item.fill.is_none());
}
