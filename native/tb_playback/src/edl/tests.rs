use super::*;
use serde_json::json;

fn clip(path: &str, start: i64, end: i64, src: i64) -> serde_json::Value {
    json!({"path":path,"timeline_in_ms":start,"timeline_out_ms":end,
        "source_in_ms":src, "source_fps":[30,1]})
}

#[test]
fn closed_sliver_but_full_frame_and_real_gap_are_black() {
    let plan = Plan::parse(
        &json!({"duration_ms":2000,"video":[clip("x",5,200,0),
        clip("x",234,400,700),clip("y",1000,2000,0)]})
        .to_string(),
    )
    .unwrap();
    assert_eq!(plan.layers(0)[0].source_us(0.), 0);
    assert!(plan.layers(6).is_empty());
    assert!(plan.layers(7).is_empty());
    assert_eq!(plan.layers(8).len(), 1);
    assert!((12..30).all(|i| plan.layers(i).is_empty()));
    assert_eq!(plan.layers(30)[0].path, "y");
}

#[test]
fn exact_grid_ntsc_long_and_fractional() {
    for fps in [[30, 1], [60000, 1001], [24000, 1001], [25, 1], [60, 1]] {
        for n in [0, 1, 2, 19, 500, 99999, 970797] {
            let stored = grid_ms(n, fps).round() as i64;
            assert_eq!(frame_index(stored, fps), n);
        }
    }
    assert_eq!(frame_index(34, [30, 1]), 2);
    assert_eq!(frame_index(33, [30, 1]), 1);
    assert_eq!(frame_index(67, [30, 1]), 2);
}

#[test]
fn origin_rate_razor_and_guard() {
    let p = Plan::parse(
        &json!({"duration_ms":3000,"video":[clip("x.mp4",0,67,33),
        clip("x.mp4",67,333,100),clip("y.flv",333,2000,67)]})
        .to_string(),
    )
    .unwrap();
    assert_eq!(p.frame_at(67.), 2);
    assert_eq!(p.video[1].take, Some([0, 33]));
    assert_eq!(p.layers(2)[0].source_us(p.ms_at(2)), 100000);
    assert_eq!(p.video[1].ahead_us, 40);
    assert_eq!(p.video[2].ahead_us, 540);
    assert_eq!(p.video[2].source_us(p.ms_at(10)), 66667);
}

#[test]
fn overlapping_tracks_and_automation() {
    let mut top = clip("upper", 500, 700, 0);
    top["track_id"] = json!("V2");
    top["z_index"] = json!(1);
    let p=Plan::parse(&json!({"duration_ms":1000,"video":[top,clip("base",0,1000,0)],
        "audio":[{"path":"a","timeline_out_ms":1000,"gain_db":-6.0,"fade_in_ms":100,
        "audio_envelopes":[{"role":"track_gain","points":[[0,0,"smooth"],[500,6,"hold"],[900,-3,"linear"]]},
                           {"role":"out","curve":"equal_power","start_ms":500,"end_ms":1000}]}]}).to_string()).unwrap();
    assert_eq!(p.layers(15)[1].path, "upper");
    assert_eq!(p.layers(22)[0].path, "base");
    let a = &p.audio[0];
    assert_eq!(a.gain(0.), 0.);
    assert!((a.gain(500.) - 1.).abs() < 1e-6);
    assert!((a.gain(750.) - 0.70710677).abs() < 1e-6);
    assert_eq!(a.gain(1000.), 0.);
}

#[test]
fn continuous_warp_is_shared() {
    let mut v = clip("y", 0, 2000, 0);
    v["speed_curve"] = json!([[0, 1], [1000, 3], [1500, 1]]);
    let p = Plan::parse(&json!({"duration_ms":2000,"video":[v],"audio":[v]}).to_string()).unwrap();
    for (t, s) in [
        (0., 0.),
        (500., 750.),
        (1000., 2000.),
        (1500., 3000.),
        (1750., 3250.),
    ] {
        assert_eq!(p.video[0].source_us(t), (s * 1000.) as i64);
        assert_eq!(p.audio[0].source_ms(t), s);
    }
}

#[test]
fn invalid_edl_is_rejected_before_publication() {
    for bad in [
        json!({"fps":[30,0]}),
        json!({"video":[clip("z",1,1,2)]}),
        json!({"audio":[{"path":"a","timeline_out_ms":10,"speed_curve":[[100,3],[60,1]]}]}),
    ] {
        assert!(Plan::parse(&bad.to_string()).is_err());
    }
}

#[test]
fn continuous_sample_never_goes_back_after_a_rounded_frame_edge() {
    let p = Plan::parse(r#"{"duration_ms":2000,"fps":[30,1]}"#).unwrap();
    let mut last = 0;
    for i in 0..20000 {
        let next = p.frame_at(i as f64 / 10.);
        assert!(next >= last);
        last = next;
    }
    assert_eq!(p.frame_at(33.1), 1);
}
