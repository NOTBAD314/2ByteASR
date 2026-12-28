//! Cutting a curved shape with a straight edge puts the corner where the curve really crosses it,
//! wherever on the layer the shape stands.
use kurbo::{CubicBez, ParamCurve, Point};
use serde_json::{json, Value};
use tb_vector::outlines;

/// Where `curve`, which only ever goes right, crosses the vertical line at `x`.
fn crossing(curve: &CubicBez, x: f64) -> f64 {
    let (mut low, mut high) = (0.0, 1.0);
    for _ in 0..60 {
        let middle = (low + high) / 2.0;
        if curve.eval(middle).x < x { low = middle } else { high = middle }
    }
    curve.eval(low).y
}

/// The y of the result's vertices that stand on the vertical line at `x` and not on the floor.
fn corners(result: &str, x: f64, floor: f64) -> Vec<f64> {
    let items: Value = serde_json::from_str(result).unwrap();
    let mut found = Vec::new();
    for contour in items[0][0]["regions"].as_array().unwrap().iter().flat_map(|region| region.as_array().unwrap()) {
        for vertex in contour["pts"].as_array().unwrap() {
            let (vx, vy) = (vertex[0].as_f64().unwrap(), vertex[1].as_f64().unwrap());
            if (vx - x).abs() < 0.01 && (vy - floor).abs() > 1.0 {
                found.push(vy);
            }
        }
    }
    found
}

#[test]
fn a_cut_lands_on_the_curve_anywhere_on_the_layer() {
    // Hills of different shapes over a floor 400 below, one side of them cut away.
    let hills = [
        [(0.0, 0.0), (100.0, -300.0), (300.0, -300.0), (400.0, 0.0)],
        [(0.0, 0.0), (10.0, -500.0), (200.0, 90.0), (400.0, 0.0)],
        [(0.0, 0.0), (200.0, 60.0), (390.0, -400.0), (400.0, 0.0)],
        [(0.0, 0.0), (0.0, -260.0), (400.0, 260.0), (400.0, 0.0)],
    ];
    let mut tried = 0;
    for hill in &hills {
        for (left, top) in [(-200.0, 150.0), (-200.0, 0.0), (-400.0, -100.0), (0.0, 0.0), (300.0, 900.0), (-150.0, 225.0), (1500.0, -40.0)] {
            let at = |(x, y): (f64, f64)| Point::new(x + left, y + top);
            let curve = CubicBez::new(at(hill[0]), at(hill[1]), at(hill[2]), at(hill[3]));
            let floor = top + 400.0;
            let shape = json!({"type": "path", "closed": true, "pts": [
                [curve.p0.x, curve.p0.y, curve.p0.x, curve.p0.y, curve.p1.x, curve.p1.y],
                [curve.p3.x, curve.p3.y, curve.p2.x, curve.p2.y, curve.p3.x, curve.p3.y],
                [curve.p3.x, floor, curve.p3.x, floor, curve.p3.x, floor],
                [curve.p0.x, floor, curve.p0.x, floor, curve.p0.x, floor]]});
            for part in [0.13, 0.31, 0.5, 0.77, 0.92] {
                let x = left + 400.0 * part;
                let cutter = json!({"type": "rect", "cx": x + 1000.0, "cy": top, "w": 2000.0, "h": 4000.0, "r": 0});
                let frame = json!({"v": 1, "size": [1920, 1080], "items": [
                    {"paths": [shape, cutter], "fill": {"color": [1, 1, 1, 1]}, "ops": [{"type": "merge", "mode": "subtract"}]}]});
                let found = corners(&outlines(&frame.to_string()).unwrap(), x, floor);
                let wanted = crossing(&curve, x);
                assert!(found.iter().any(|y| (y - wanted).abs() < 0.03), "{hill:?} at {left},{top} cut at {x}: {found:?}, not {wanted}");
                tried += 1;
            }
        }
    }
    assert_eq!(tried, 140);
}
