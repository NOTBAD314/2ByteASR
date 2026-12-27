//! One stretch of source material placed on the timeline.

use tl_contract::Ms;

/// Source milliseconds within which rounding may tip a decision at another
/// speed than 1x.
pub const NEAR: Ms = 4;

/// `source(t) = (base + (t - t0) * num) / den`, exactly. Rounding happens only
/// when a whole millisecond is asked for, so cutting a clip a hundred times
/// can not move its frames.
#[derive(Clone, Copy, Debug)]
pub struct Line {
    pub t0: Ms,
    pub base: i128,
    pub num: i128,
    pub den: i128,
}

/// The same line may be written from another point or with another denominator.
impl PartialEq for Line {
    fn eq(&self, o: &Line) -> bool {
        self.num * o.den == o.num * self.den && (self.base + (o.t0 - self.t0) as i128 * self.num) * o.den == o.base * self.den
    }
}

impl Eq for Line {}

/// Nearest integer to n/d; a tie goes to the even neighbour.
pub fn round_div(n: i128, d: i128) -> i128 {
    assert!(d > 0);
    let (q, r) = (n.div_euclid(d), n.rem_euclid(d));
    match (2 * r).cmp(&d) {
        std::cmp::Ordering::Less => q,
        std::cmp::Ordering::Greater => q + 1,
        std::cmp::Ordering::Equal => q + (q & 1),
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Piece {
    pub asset: String,
    pub start: Ms,
    pub end: Ms,
    pub src_in: Ms,
    pub src_out: Ms,
    pub rate_milli: i64,
    pub line: Line,
    /// Another speed than 1x and at least one source edge came from rounding.
    /// A core may keep a rounded edge where the model keeps the exact line, so
    /// source times of such a piece are compared with a tolerance, and rules
    /// that depend on the last source millisecond are not predicted.
    pub rounded: bool,
}

/// What is left of a piece after the time `[a, b)` is taken out and closed up.
pub struct Remains {
    pub before: Option<Piece>,
    pub after: Option<Piece>,
}

impl Piece {
    pub fn new(asset: String, start: Ms, end: Ms, src_in: Ms, src_out: Ms, rate_milli: i64) -> Piece {
        let den = (end - start) as i128;
        let line = Line { t0: start, base: src_in as i128 * den, num: (src_out - src_in) as i128, den };
        Piece { asset, start, end, src_in, src_out, rate_milli, line, rounded: false }
    }

    pub fn source_at(&self, t: Ms) -> Ms {
        let l = self.line;
        round_div(l.base + (t - l.t0) as i128 * l.num, l.den) as Ms
    }

    pub fn moved(&self, by: Ms) -> Piece {
        let mut p = self.clone();
        p.start += by;
        p.end += by;
        p.line.t0 += by;
        p
    }

    /// The part shown during `[from, to)`. `None` when less than one source
    /// millisecond would be left.
    pub fn part(&self, from: Ms, to: Ms) -> Option<Piece> {
        let mut p = self.clone();
        if from > self.start {
            p.start = from;
            p.src_in = self.source_at(from);
            p.rounded = self.rate_milli != 1000;
        }
        if to < self.end {
            p.end = to;
            p.src_out = self.source_at(to);
            p.rounded = self.rate_milli != 1000;
        }
        (p.start < p.end && p.src_in < p.src_out).then_some(p)
    }

    /// Is a source edge so near that one rounding step decides the answer?
    pub fn edge_is_uncertain(&self, t: Ms) -> bool {
        let at = self.source_at(t);
        self.rate_milli != 1000 && (at - self.src_in).min(self.src_out - at) <= NEAR
    }

    /// Is what `[a, b)` takes out of the source so short that rounding decides
    /// whether anything is left between the two cuts?
    pub fn middle_is_uncertain(&self, a: Ms, b: Ms) -> bool {
        let (a, b) = (a.max(self.start), b.min(self.end));
        self.rate_milli != 1000 && a < b && self.source_at(b) - self.source_at(a) <= NEAR
    }

    pub fn holds(&self, t: Ms) -> bool {
        self.start < t && t < self.end
    }

    pub fn meets(&self, a: Ms, b: Ms) -> bool {
        self.start < b && a < self.end
    }

    pub fn without(&self, a: Ms, b: Ms) -> Remains {
        Remains {
            before: if self.start < a { self.part(self.start, a.min(self.end)) } else { None },
            after: if self.end > b { self.part(b.max(self.start), self.end).map(|p| p.moved(a - b)) } else { None },
        }
    }

    /// The line through the picture shown at `fixed`, at exactly the clip's
    /// speed. A clip that came with whole milliseconds at both ends is off
    /// that speed by a fraction of one.
    fn own_speed(&self, fixed: Ms) -> Line {
        let (l, r) = (self.line, self.rate_milli as i128);
        if l.num * 1000 == l.den * r {
            return l;
        }
        Line { t0: fixed, base: (l.base + (fixed - l.t0) as i128 * l.num) * 1000, num: r * l.den, den: l.den * 1000 }
    }

    /// New edges for a clip whose source file is `limit` ms long.
    /// Inside the old edges the picture keeps its place; outside them the
    /// clip plays on at its own speed.
    pub fn trimmed(&self, start: Ms, end: Ms, limit: Ms) -> Option<Piece> {
        if (start, end) == (self.start, self.end) {
            return Some(self.clone());
        }
        let r = self.rate_milli as i128;
        let room_before = (self.src_in as i128 * 1000 / r) as Ms;
        let room_after = ((limit - self.src_out).max(0) as i128 * 1000 / r) as Ms;
        if start < (self.start - room_before).max(0) || end > self.end + room_after || end <= start {
            return None;
        }
        // Outside the old edges the line goes on at the clip's own speed. The
        // new line is anchored where the old one was, not at a rounded edge,
        // so pulling an edge ten times lands where one pull would.
        let line = if start < self.start || end > self.end { self.own_speed(if end > self.end { self.start } else { self.end }) } else { self.line };
        let mut p = Piece { start, end, line, rounded: self.rate_milli != 1000, ..self.clone() };
        (p.src_in, p.src_out) = (p.source_at(start), p.source_at(end));
        if start == self.start { p.src_in = self.src_in }
        if end == self.end { p.src_out = self.src_out }
        (p.src_in >= 0 && p.src_in < p.src_out && p.src_out <= limit).then_some(p)
    }

    /// Would one rounded source millisecond decide whether this trim fits?
    pub fn trim_is_uncertain(&self, start: Ms, end: Ms, limit: Ms) -> bool {
        if self.rate_milli == 1000 {
            return false;
        }
        let source = |t: Ms| self.src_in + round_div((t - self.start) as i128 * self.rate_milli as i128, 1000) as Ms;
        let near = |x: Ms| x.abs() <= NEAR;
        (start < self.start && near(source(start))) || (end > self.end && near(source(end) - limit)) || source(end) - source(start) <= NEAR
    }

    /// Same start and same source material at another speed.
    pub fn at_rate(&self, rate_milli: i64) -> Piece {
        let span = (self.src_out - self.src_in) as i128;
        let length = (round_div(span * 1000, rate_milli as i128) as Ms).max(1);
        Piece::new(self.asset.clone(), self.start, self.start + length, self.src_in, self.src_out, rate_milli)
    }

    /// The same clip after its file was replaced by one of `limit` ms.
    /// `at_end`: the clip used the old file to its last frame and is the last
    /// one on its lane, so it follows the end of the file.
    pub fn refitted(&self, limit: Ms, at_end: bool) -> Option<Piece> {
        if self.src_in >= limit {
            return None;
        }
        let src_out = if at_end { limit } else { self.src_out.min(limit) };
        if src_out == self.src_out {
            return Some(self.clone());
        }
        let length = (round_div((src_out - self.src_in) as i128 * 1000, self.rate_milli as i128) as Ms).max(1);
        Some(Piece::new(self.asset.clone(), self.start, self.start + length, self.src_in, src_out, self.rate_milli))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rounding_goes_to_even() {
        let r: Vec<i128> = [-5, -3, -1, 1, 3, 5].iter().map(|n| round_div(*n, 2)).collect();
        assert_eq!(r, [-2, -2, 0, 0, 2, 2]);
        assert_eq!(round_div(7, 3), 2);
        assert_eq!(round_div(-7, 3), -2);
    }

    #[test]
    fn a_line_is_the_same_from_any_point_and_with_any_denominator() {
        let line = Line { t0: 10, base: 300, num: 3, den: 2 };
        assert_eq!(line, Line { t0: 14, base: 624, num: 6, den: 4 });
        assert_ne!(line, Line { t0: 14, base: 625, num: 6, den: 4 });
        assert_ne!(line, Line { t0: 10, base: 300, num: 4, den: 2 });
    }

    #[test]
    fn a_hundred_cuts_do_not_drift() {
        let whole = Piece::new("a".into(), 1000, 1000 + 7003, 500, 500 + 9104, 1300);
        let mut rest = whole.clone();
        for k in 1..100 {
            let t = 1000 + k * 70;
            let left = rest.part(rest.start, t).unwrap();
            let right = rest.part(t, rest.end).unwrap();
            assert_eq!(left.src_out, right.src_in);
            assert_eq!(right.src_in, whole.source_at(t));
            rest = right;
        }
        assert_eq!(rest.src_out, whole.src_out);
    }

    /// Found by the independent audit: each pull used to round on its own.
    #[test]
    fn ten_small_pulls_land_where_one_does() {
        for (rate, length) in [(500, 5000), (1500, 15_000), (333, 3330), (1250, 12_500), (8000, 80_000)] {
            let p = Piece::new("a".into(), 5000, 15_000, 100_000, 100_000 + length, rate);
            let (mut end, mut start) = (p.clone(), p.clone());
            for k in 1..=10 {
                end = end.trimmed(5000, 15_000 + k, 7_200_000).unwrap();
                start = start.trimmed(5000 - k, 15_000, 7_200_000).unwrap();
            }
            assert_eq!(end.src_out, p.trimmed(5000, 15_010, 7_200_000).unwrap().src_out);
            assert_eq!(start.src_in, p.trimmed(4990, 15_000, 7_200_000).unwrap().src_in);
            assert_eq!(end.src_out, 100_000 + round_div(10_010 * rate as i128, 1000) as Ms);
        }
    }

    #[test]
    fn removing_time_closes_the_hole() {
        let p = Piece::new("a".into(), 0, 1000, 0, 1000, 1000);
        let r = p.without(300, 500);
        let (x, y) = (r.before.unwrap(), r.after.unwrap());
        assert_eq!((x.start, x.end, x.src_in, x.src_out), (0, 300, 0, 300));
        assert_eq!((y.start, y.end, y.src_in, y.src_out), (300, 800, 500, 1000));
        assert!(p.without(0, 1000).before.is_none() && p.without(0, 1000).after.is_none());
    }
}
