use super::*;
use std::time::Duration;
fn await_state(engine: &Engine, f: impl Fn(&Value) -> bool) -> Value {
    let stop = Instant::now() + Duration::from_secs(6);
    loop {
        let state = engine.poll_state();
        if f(&state) {
            return state;
        }
        assert!(Instant::now() < stop, "{state}");
        thread::sleep(Duration::from_millis(3));
    }
}

#[test]
fn recover_from_offline_segment_reject_stale_plan_and_release() {
    let e = Engine::new("ffmpeg".into()).unwrap();
    let json = r#"{"duration_ms":2000,"video":[{"path":"missing-w10-clip.mp4","timeline_in_ms":0,"timeline_out_ms":700}]}"#;
    e.load_plan(json).unwrap();
    await_state(&e, |s| s["error"] != "");
    let epoch = e.seek_ms(999., false).unwrap();
    let s = await_state(&e, |s| s["ready"] == true && s["presented_epoch"] == epoch);
    assert_eq!(s["error"], "");
    assert!(s["pts_us"].is_null());
    let commit = e.hot_swap_plan(json, 17).unwrap();
    assert!(e.hot_swap_plan(json, 17).is_err());
    assert!(e.hot_swap_plan(json, 4).is_err());
    assert!(e.hot_swap_plan("not json", 19).is_err());
    assert!(e.set_rate(0.).is_err());
    assert!(e.seek_ms(f64::NAN, false).is_err());
    assert_eq!(e.poll_state()["epoch"], commit);
    e.play().unwrap();
    await_state(&e, |s| s["position_ms"].as_f64().unwrap() > 1020.);
    e.close();
    let after = e.poll_state();
    assert_eq!(after["ready"], false);
    assert_eq!(after["playing"], false);
    assert!(e.play().is_err());
    assert!(e.grab_frame().is_err());
    e.close();
    assert_eq!(after["position_ms"], e.poll_state()["position_ms"]);
}

#[test]
fn seek_burst_retires_old_frames_and_new_project_drops_overlays() {
    let e = Engine::new("ffmpeg".into()).unwrap();
    let json = r#"{"duration_ms":10000,"fps":[60,1]}"#;
    e.load_plan(json).unwrap();
    await_state(&e, |s| s["ready"] == true);
    let s = e.poll_state()["presented"].as_u64().unwrap();
    e.overlay(
        0,
        Some(Overlay {
            size: (1, 1),
            pixels: vec![16, 32, 64, 255],
            rect: [0., 0., 1., 1.],
        }),
    )
    .unwrap();
    await_state(&e, |v| v["presented"].as_u64().unwrap() > s);
    assert_eq!(e.grab_frame().unwrap().bgra, [16, 32, 64, 255]);
    for n in 1..=20 {
        e.seek_ms(n as f64 * 400., false).unwrap();
    }
    let s = await_state(&e, |s| s["ready"] == true);
    assert_eq!(s["presented_frame"], 480);
    e.load_plan(json).unwrap();
    await_state(&e, |s| s["ready"] == true);
    assert_eq!(e.grab_frame().unwrap().bgra, [0, 0, 0, 255]);
    e.close();
}

#[test]
fn malformed_held_edit_stops_instead_of_reviving_a_deleted_source() {
    let e = Engine::new("ffmpeg".into()).unwrap();
    e.load_plan(r#"{"duration_ms":60000}"#).unwrap();
    e.play().unwrap();
    let at = e.begin_edit().unwrap();
    assert!(e.hot_swap_plan("not a plan", 1).is_err());
    let state = e.poll_state();
    assert_eq!(state["playing"], false);
    assert_eq!(state["editing"], false);
    assert_eq!(state["position_ms"], at);
    assert!(state["error"].as_str().unwrap().contains("EDL"));
    let next = e.hot_swap_plan(r#"{"duration_ms":50000}"#, 2).unwrap();
    let new = await_state(&e, |s| s["presented_epoch"] == next);
    assert_eq!(new["error"], "");
}
