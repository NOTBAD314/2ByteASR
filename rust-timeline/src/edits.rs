use super::*;
use std::collections::HashMap;

// Frame or sample number -> timeline tick. Round only the absolute boundary,
// never a frame duration accumulated over multiple clips. Ties go to even.
pub fn boundary(number: i64, num: i64, den: i64, ticks: i64) -> Result<i64> {
    if number < 0 || num <= 0 || den <= 0 || ticks <= 0 {
        return Err(INVALID);
    }
    let x = (i128::from(number) * i128::from(den))
        .checked_mul(i128::from(ticks))
        .ok_or(INVALID)?;
    let d = i128::from(num);
    let q = x / d;
    let r = 2 * (x % d);
    i64::try_from(q + i128::from(r > d || (r == d && q % 2 == 1))).map_err(|_| INVALID)
}

impl Timeline {
    pub fn split(&mut self, id: i64, at: i64, right: i64) -> Result<i64> {
        let row = self.get(id).ok_or(INVALID)?;
        if right <= 0 || self.get(right).is_some() || !(row.start < at && at < row.end) {
            return Err(INVALID);
        }
        let source = row.source.checked_add(at - row.start).ok_or(INVALID)?;
        self.commit(
            Delta {
                op: Edit::Split,
                before: vec![row],
                after: vec![
                    Clip { end: at, ..row },
                    Clip {
                        id: right,
                        start: at,
                        source,
                        ..row
                    },
                ],
                ..Default::default()
            },
            true,
        )
    }

    pub fn shift(&mut self, ids: &[i64], by: i64) -> Result<i64> {
        let mut unique = HashSet::with_capacity(ids.len());
        for &id in ids {
            let row = self.get(id).ok_or(INVALID)?;
            if !unique.insert(id) || by < -row.start || by > i64::MAX - row.end {
                return Err(INVALID);
            }
        }
        if by == 0 {
            return Ok(self.revision);
        }
        self.commit(
            Delta {
                op: Edit::Shift,
                moved: ids.to_vec(),
                offset: by,
                ..Default::default()
            },
            true,
        )
    }

    // Only explicitly eligible lanes. Studio resolves locked/linked policies
    // and supplies fresh IDs for clips with BOTH surviving sides.
    pub fn ripple(&mut self, a: i64, b: i64, tracks: &[i64], pairs: &[[i64; 2]]) -> Result<i64> {
        self.cut(a, b, tracks, pairs, Edit::Ripple)
    }
    pub fn trim(
        &mut self,
        id: i64,
        at: i64,
        before: bool,
        tracks: &[i64],
        pairs: &[[i64; 2]],
    ) -> Result<i64> {
        let row = self.get(id).ok_or(INVALID)?;
        if !tracks.contains(&row.track) || !(row.start < at && at < row.end) {
            return Err(INVALID);
        }
        if before {
            self.cut(row.start, at, tracks, pairs, Edit::TrimStart)
        } else {
            self.cut(at, row.end, tracks, pairs, Edit::TrimEnd)
        }
    }
    fn cut(&mut self, a: i64, b: i64, tracks: &[i64], pairs: &[[i64; 2]], op: Edit) -> Result<i64> {
        if a < 0 || a >= b || tracks.is_empty() {
            return Err(INVALID);
        }
        let mut right = HashMap::new();
        let mut fresh = HashSet::new();
        for &[old, new] in pairs {
            if new <= 0
                || self.get(new).is_some()
                || !fresh.insert(new)
                || right.insert(old, new).is_some()
            {
                return Err(INVALID);
            }
        }
        let mut seen = HashSet::new();
        let mut d = Delta {
            op,
            ..Default::default()
        };
        for &track in tracks {
            if track <= 0 || !seen.insert(track) {
                return Err(INVALID);
            }
            if self.index.has_suffix(track, b) {
                d.shifts.push((track, a, b));
            }
            for row in self.query(track, a, b) {
                d.before.push(row);
                if row.start < a {
                    d.after.push(Clip { end: a, ..row });
                }
                if row.end > b {
                    let id = if row.start < a {
                        right.remove(&row.id).ok_or(INVALID)?
                    } else {
                        row.id
                    };
                    let source = row.source.checked_add(b - row.start).ok_or(INVALID)?;
                    d.after.push(Clip {
                        id,
                        source,
                        start: a,
                        end: row.end - (b - a),
                        ..row
                    });
                }
            }
        }
        if !right.is_empty() {
            return Err(INVALID);
        }
        self.commit(d, true)
    }

    pub fn history_stats(&self) -> [i64; 3] {
        let mut bytes = (self.past.capacity() + self.future.capacity()) * size_of::<Delta>();
        for d in self.past.iter().chain(&self.future) {
            bytes += (d.before.capacity() + d.after.capacity()) * size_of::<Clip>()
                + d.shifts.capacity() * size_of::<(i64, i64, i64)>()
                + d.moved.capacity() * size_of::<i64>();
        }
        [
            self.past.len() as i64,
            self.future.len() as i64,
            bytes as i64,
        ]
    }
}
