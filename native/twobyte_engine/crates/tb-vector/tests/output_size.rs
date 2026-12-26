//! Which output sizes are drawn and which are refused, right at the edges.
use tb_vector::{check_size, render, Layout, MAX_PIXELS, MAX_SIDE};

const EMPTY: &str = r#"{"v":1,"size":[10,10],"items":[]}"#;

#[test]
fn a_picture_needs_both_a_width_and_a_height() {
    for (width, height) in [(0, 8), (8, 0), (0, 0)] {
        assert!(check_size(width, height).is_err(), "{width}x{height}");
        assert!(render(EMPTY, width, height, Layout::BgraStraight).is_err(), "{width}x{height}");
    }
    assert!(check_size(1, 1).is_ok());
    assert_eq!(render(EMPTY, 8, 4, Layout::BgraStraight).unwrap().len(), 8 * 4 * 4);
}

#[test]
fn the_longest_side_is_allowed_and_one_more_is_not() {
    assert!(check_size(MAX_SIDE, 1).is_ok());
    assert!(check_size(1, MAX_SIDE).is_ok());
    assert!(check_size(MAX_SIDE + 1, 1).is_err());
    assert!(check_size(1, MAX_SIDE + 1).is_err());
}

#[test]
fn the_pixel_limit_counts_the_whole_picture() {
    let height = u32::try_from(MAX_PIXELS / u64::from(MAX_SIDE)).unwrap();
    assert!(check_size(MAX_SIDE, height).is_ok());
    assert!(check_size(MAX_SIDE, height + 1).is_err());
}
