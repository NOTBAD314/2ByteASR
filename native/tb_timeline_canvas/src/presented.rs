//! Consume only a live window queue's submitted frame. Neither a pending
//! transport demand nor a decoded source PTS may advance the painted head.
#[derive(Clone, Copy, Debug, Default)]
pub struct PresentedFrame {
    // session, project, edit revision, transport generation, presentation serial
    pub stamp: [u64; 5],
    pub requested_frame: i64,
    pub decoded_pts_us: Option<i64>,
    pub presented_frame: i64,
    pub project_ms: i64,
    pub follow: bool,
}
impl PresentedFrame {
    pub fn receive(
        &mut self,
        stamp: [u64; 5],
        request: i64,
        pts: Option<i64>,
        frame: i64,
        fps: [u32; 2],
        follow: bool,
    ) -> bool {
        if stamp[0] == 0
            || stamp[4] == 0
            || frame < 0
            || request < 0
            || fps.contains(&0)
            || stamp < self.stamp
            || (stamp[0] == self.stamp[0] && stamp[4] < self.stamp[4])
        {
            return false;
        }
        let [n, d] = fps.map(i128::from);
        let Ok(ms) = i64::try_from((i128::from(frame) * d * 1000 + n / 2) / n) else {
            return false;
        };
        // A repeated poll may release follow mode during a drag. It cannot
        // amend a frame or decoder PTS that has already been presented.
        if stamp == self.stamp
            && (frame != self.presented_frame
                || pts != self.decoded_pts_us
                || ms != self.project_ms)
        {
            return false;
        }
        *self = Self {
            stamp,
            requested_frame: request,
            decoded_pts_us: pts,
            presented_frame: frame,
            project_ms: ms,
            follow,
        };
        true
    }

    pub fn cursor(&self, requested: i64) -> i64 {
        if self.follow {
            self.project_ms
        } else {
            requested
        }
    }
}

#[test]
fn never_substitute_request_or_source_pts_for_visible_frame() {
    let mut e = PresentedFrame::default();
    let stamp = [1, 2, 3, 4, 5];
    assert_eq!(e.cursor(900), 900);
    assert!(e.receive(stamp, 54, Some(7_123_000), 20, [60, 1], true));
    assert_eq!(e.cursor(900), 333);
    assert!(!e.receive([1, 2, 3, 3, 99], 55, None, 22, [60, 1], true));
    assert!(!e.receive(stamp, 54, None, 28, [60, 1], true));
    assert!(e.receive([1, 2, 3, 4, 6], 54, None, 18, [60, 1], true));
    assert_eq!(e.cursor(900), 300); // reverse playback into a gap
    assert!(!e.receive([1, 2, 3, 5, 7], 0, None, 0, [0, 0], false));
    assert!(e.receive([2, 1, 0, 1, 1], 0, None, 0, [60, 1], false));
    assert_eq!(e.cursor(750), 750);
    assert!(!e.receive([1, 4, 7, 8, 99], 0, None, 0, [60, 1], true));
}
