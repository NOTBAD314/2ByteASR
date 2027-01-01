//! Build one ordered instance stream. All geometry is in logical pixels up to
//! the final emit; the cursor is a suffix so scrub frames reuse the base.
use crate::{
    atlas::*,
    gpu::Quad,
    index::{Hit, Query, Span},
    scene::*,
    wave::amplitude,
};
use std::{collections::HashSet, sync::Arc};

#[derive(Clone)]
pub struct View {
    pub start: i64,
    pub duration: i64,
    pub extent: i64,
    pub width: u32,
    pub height: u32,
    pub scale: f32,
    pub ruler: f32,
    pub major: i64,
    pub minor: i64,
    pub rows: Vec<Row>,
    // ground, ruler, grid, hairline, text, selected, wave, head, head ink,
    // marquee border, marquee fill, wave baseline
    pub colors: [u32; 12],
    pub filmstrip: bool,
}

impl View {
    pub fn validate(&self) -> Result<(), &'static str> {
        if !(0.25..=8.).contains(&self.scale)
            || !self.ruler.is_finite()
            || self.width == 0
            || self.height == 0
            || self.width.max(self.height) > 16384
            || self.duration <= 0
            || self.extent < 0
            || self.start.unsigned_abs() > 1 << 52
            || self.duration > 1 << 52
            || self.minor < 1
            || self.major < self.minor
            || self.duration / self.minor > 16384
        {
            return Err("invalid timeline viewport");
        }
        Ok(())
    }

    fn end(&self) -> i64 {
        self.start + self.duration
    }
    fn w(&self) -> f32 {
        self.width as f32 / self.scale
    }
    fn h(&self) -> f32 {
        self.height as f32 / self.scale
    }
    fn x(&self, t: i64) -> f32 {
        ((t as f64 - self.start as f64) * self.w() as f64 / self.duration as f64) as f32
    }
}

pub(super) fn timestamp(time: i64, clock: bool, millis: bool) -> String {
    let t = time.max(0);
    let (h, m, s) = (t / 3600000, (t / 60000) % 60, (t / 1000) % 60);
    match (clock, h > 0, millis) {
        (true, _, _) => format!("{h:02}:{m:02}:{s:02}.{:03}", t % 1000),
        (_, true, true) => format!("{h}:{m:02}:{s:02}.{:03}", t % 1000),
        (_, true, false) => format!("{h}:{m:02}:{s:02}"),
        (_, false, true) => format!("{m:02}:{s:02}.{:03}", t % 1000),
        _ => format!("{m:02}:{s:02}"),
    }
}

struct Tick {
    left: f32,
    right: f32,
    glyphs: std::ops::Range<usize>,
}

#[derive(Default)]
pub struct Frame {
    pub quads: Vec<Quad>,
    pub seams: Vec<(String, i64, i64)>,
    outlines: Vec<Quad>,
    ticks: Vec<Tick>,
    tick_ink: Vec<Quad>,
    pub requests: Vec<Request>,
    pub thumbnails: HashSet<Key>,
    missing: HashSet<Key>,
    scale: f32,
    clip: [f32; 2],
    pub base: usize,
    pub blocks: usize,
    pub peaks: usize,
    pub cells: usize,
}

impl Frame {
    fn rect(&mut self, r: [f32; 4], fill: u32, border: u32, stroke: f32, radius: f32) {
        if r[2] <= 0. || r[3] <= 0. {
            return;
        }
        self.quads.push(Quad {
            rect: r.map(|v| v * self.scale),
            colors: [fill, border],
            params: [radius * self.scale, stroke * self.scale, 0., 0.],
            tile: [0.; 4],
            clip_y: self.clip,
        });
    }

    fn line(&mut self, a: [f32; 2], b: [f32; 2], color: u32, thickness: f32) {
        let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
        let length = dx.hypot(dy);
        if length <= 0. {
            return;
        }
        self.rect(
            [
                (a[0] + b[0] - length) / 2.,
                (a[1] + b[1] - thickness) / 2.,
                length,
                thickness,
            ],
            color,
            0,
            0.,
            thickness / 2.,
        );
        self.quads.last_mut().unwrap().params[2] = dy.atan2(dx);
    }

    fn tile(&mut self, atlas: &mut Atlas, key: Key) -> Option<Tile> {
        if let Some(tile) = atlas.lookup(&key) {
            return Some(tile);
        }
        if self.requests.len() < 1024 && self.missing.insert(key.clone()) {
            self.requests.push(key.request());
        }
        None
    }

    fn sprite(&mut self, rect: [f32; 4], tile: Tile, color: u32, photo: bool) {
        if rect[2] <= 0. || rect[3] <= 0. {
            return;
        }
        self.rect(rect, color, 0, 0., 0.);
        let q = self.quads.last_mut().unwrap();
        q.tile = [tile.x as f32, tile.y as f32, tile.w as f32, tile.h as f32];
        q.params[3] = if photo { 2. } else { 1. };
        if !photo {
            q.tile[2] = q.rect[2].min(q.tile[2]);
        }
    }

    fn title(&mut self, tile: Tile, x: f32, cy: f32, room: f32, ink: u32) {
        let (width, height) = (tile.w as f32, tile.h as f32);
        let s = self.scale;
        self.sprite(
            [
                (x * s).round() / s,
                (cy * s - height / 2.).round() / s,
                (room * s).floor().min(width) / s,
                height / s,
            ],
            tile,
            ink,
            false,
        );
    }

    fn time(&mut self, atlas: &mut Atlas, msg: &str, [x, cy]: [f32; 2], ink: u32, advance: f32) {
        let start = x - msg.len() as f32 * advance / 2.;
        for (pos, ch) in msg.chars().enumerate() {
            let key = Key(DIGIT, "".into(), ch.to_string().into(), 0, 0);
            if let Some(tile) = self.tile(atlas, key) {
                let cx = start + (pos as f32 + 0.5) * advance;
                self.title(tile, cx - tile.w as f32 / self.scale / 2., cy, 20., ink);
            }
        }
    }

    fn grid(&mut self, v: &View, atlas: &mut Atlas) {
        let mut t = v.start.max(0) / v.minor * v.minor;
        let mut last_right = -1000.;
        let hair = 1. / self.scale;
        while t <= v.end().min(v.extent) {
            let x = (v.x(t) * self.scale).round() / self.scale;
            if t % v.major == 0 {
                self.rect(
                    [x, v.ruler - 9., hair, v.h() - v.ruler + 9.],
                    v.colors[2],
                    0,
                    0.,
                    0.,
                );
                let stamp = timestamp(t, false, v.major < 1000);
                let margin = (stamp.len() as f32 * 7.3 / 2. + 3.).ceil();
                let cx = x.max(margin).min(v.w() - margin);
                if x >= 0. && cx >= margin && cx - margin > last_right + 6. {
                    // Keep each label indivisible. Moving the transport must
                    // never leave a misleading half-timestamp beside its badge.
                    let mark = self.quads.len();
                    let start = self.tick_ink.len();
                    self.time(atlas, &stamp, [cx, 13.], v.colors[4], 7.3);
                    self.tick_ink.extend(self.quads.drain(mark..));
                    last_right = cx + margin;
                    self.ticks.push(Tick {
                        left: cx - margin,
                        right: last_right,
                        glyphs: start..self.tick_ink.len(),
                    });
                }
            } else {
                self.rect([x, v.ruler - 5., hair, 5.], v.colors[3], 0, 0., 0.);
            }
            t += v.minor;
        }
    }

    fn film(&mut self, atlas: &mut Atlas, source: &Source, rect: [f32; 4], visible_width: f32) {
        const STEPS: [i64; 13] = [
            125, 250, 500, 1000, 2000, 5000, 10000, 20000, 30000, 60000, 120000, 300000, 600000,
        ];
        let [left, top, width, h] = rect;
        if h < 8. || width <= 2. || source.asset.is_empty() {
            return;
        }
        let factor = (source.end - source.start) / width as f64;
        let target = h as f64 * 16. / 9. * factor;
        let step = STEPS
            .into_iter()
            .min_by(|a, b| {
                let score = |n: i64| (n as f64 / target).ln().abs();
                score(*a).total_cmp(&score(*b))
            })
            .unwrap();
        // Match Studio's thumbnail_cells, including first and final LOD
        // anchors and a one-pixel overlap. Crop frames about their centres.
        let cell = h as f64 * 16. / 9.;
        let count = if width as f64 > cell * 1.2 {
            (((width as f64 - cell) / cell - 1e-6).ceil() as usize + 1).max(2)
        } else {
            1
        };
        let spacing = if count > 1 {
            (width as f64 - cell) / (count - 1) as f64
        } else {
            0.
        };
        let first_ms = ((source.start as i64 + step - 1) / step * step).min(source.end as i64 - 1);
        let last_ms = ((source.end as i64 - 1) / step * step).max(first_ms);
        let start = if count == 1 {
            0
        } else {
            ((-left as f64 - cell) / spacing).floor() as usize
        };
        for i in start..count {
            let x = (left as f64 + i as f64 * spacing) as f32;
            if x >= visible_width {
                break;
            }
            if x + (cell as f32) <= 0. {
                continue;
            }
            let part = i as f64 / (count - 1).max(1) as f64;
            let time = first_ms as f64 + part * (last_ms - first_ms) as f64;
            let at =
                ((time / step as f64).round_ties_even() as i64 * step).clamp(first_ms, last_ms);
            let key = Key(THUMB, "".into(), source.asset.clone(), at, step);
            self.thumbnails.insert(key.clone());
            if let Some(tile) = self.tile(atlas, key) {
                let w = if i + 1 == count {
                    cell
                } else {
                    cell.min(spacing + 1.)
                }
                .min(width as f64) as f32;
                self.sprite([x, top, w, h], tile, 0, true);
                let image = &mut self.quads.last_mut().unwrap().tile;
                let fraction = w / cell as f32;
                image[0] += image[2] * (1. - fraction) * 0.5;
                image[2] *= fraction;
                self.cells += 1;
            }
        }
    }

    fn waveform(&mut self, scene: &Scene, v: &View, source: &Source, row: &Row, r: [f32; 4]) {
        let [x, y, w, h] = r;
        let Some(wave) = scene.waves.get(source.asset.as_ref()) else {
            return;
        };
        let first = (x * self.scale).floor().max(0.) as u32;
        let last = (((x + w) * self.scale).ceil() as u32).min(v.width);
        let per_pixel = (source.end - source.start) / (w * self.scale) as f64;
        let level = wave.level_for(per_pixel);
        let center = y + h / 2.;
        let gain = source.gain + row.gain;
        for px in first..last {
            let left = source.start + (px as f64 - (x * self.scale) as f64) * per_pixel;
            let [lo, hi] = wave.sample(
                left.max(source.start),
                (left + per_pixel).min(source.end),
                level,
            );
            let up = amplitude(hi, gain) * h * 0.4;
            let down = amplitude(lo, gain) * h * 0.4;
            if up + down > 0. {
                self.rect(
                    [
                        px as f32 / self.scale,
                        center - up,
                        1. / self.scale,
                        up + down,
                    ],
                    v.colors[6],
                    0,
                    0.,
                    0.,
                );
                self.peaks += 1;
            }
        }
    }

    fn curve(&mut self, v: &View, lane: &Lane, row: &Row) {
        let keys = &lane.curve;
        let start = keys
            .partition_point(|(t, _)| *t < v.start)
            .saturating_sub(1);
        let end = (keys.partition_point(|(t, _)| *t <= v.end()) + 1).min(keys.len());
        let mut prev = None;
        for (t, h) in &keys[start..end] {
            let p = [v.x(*t), row.top + 5. + (row.height - 10.) * (1. - h)];
            if let Some(a) = prev {
                self.line(a, p, v.colors[5], 1.5);
            }
            if *t >= v.start && *t <= v.end() {
                self.rect(
                    [p[0] - 3., p[1] - 3., 6., 6.],
                    row.colors[3],
                    v.colors[5],
                    1.,
                    3.,
                );
            }
            prev = Some(p);
        }
    }

    fn block(
        &mut self,
        scene: &Scene,
        v: &View,
        atlas: &mut Atlas,
        row: &Row,
        lane: &Lane,
        span: &Span,
    ) {
        let left = v.x(span.start);
        let right = v.x(span.end);
        let room = right.min(v.w()) - left.max(0.);
        if room <= 0. {
            return;
        }
        let [_, fill, border, ink] = row.colors;
        let selected = scene.selection.ids[row.kind as usize].contains(span.id.as_ref())
            || (row.kind == ORIGINAL && scene.selection.all_captions);
        let pad = match row.kind {
            ORIGINAL => 7.,
            TRANSLATION => 6.,
            _ => 2.,
        };
        let (top, h) = (row.top + pad, row.height - 2. * pad);
        let width = (right - left).max(1. / v.scale);
        // Bound coordinates outside the surface for long overlaps at high zoom.
        let x = left.max(-12.);
        let r = [x, top, right.min(v.w() + 12.).max(x + 1. / v.scale) - x, h];
        let detail = room >= 5.;
        let radius = if detail { 4. } else { 0. };
        let stroke = if detail { 1. } else { 0. };
        self.rect(r, fill, border, stroke, radius);
        self.blocks += 1;
        if matches!(row.kind, AUDIO | VIDEO)
            && let Some(src) = lane.sources.get(&span.id)
        {
            if row.kind == AUDIO {
                self.rect(
                    [x, top + h / 2., r[2], 1. / self.scale],
                    v.colors[11],
                    0,
                    0.,
                    0.,
                );
                self.waveform(scene, v, src, row, [left, top, width, h]);
            } else if v.filmstrip {
                self.film(atlas, src, [left, top, width, h - 3.], v.w());
            }
        }
        if (room >= 24. || (row.kind == TRANSLATION && !span.translated)) && row.kind != AUDIO {
            let key = Key(row.kind, row.key.clone(), span.id.clone(), 0, 0);
            if let Some(tile) = self.tile(atlas, key.clone()) {
                let video = row.kind == VIDEO;
                let cy = if video { top + 11. } else { top + h / 2. };
                let title_x = left.max(0.) + 5.;
                if video {
                    self.rect(
                        [
                            title_x - 3.,
                            top + 2.,
                            (tile.w as f32 / v.scale + 6.).min(room - 4.),
                            18.,
                        ],
                        0xb0161a22,
                        0,
                        0.,
                        3.,
                    );
                }
                let space = (room - 10.) * v.scale;
                if space >= tile.w as f32 {
                    self.title(tile, title_x, cy, room - 10., ink);
                } else if let Some(tail) = atlas.lookup(&Key(DIGIT, "".into(), "…".into(), 0, 0))
                    && space >= tail.w as f32
                {
                    let cut = atlas.cutoff(&key, space - tail.w as f32) / v.scale;
                    if cut > 0. {
                        self.title(tile, title_x, cy, cut, ink);
                    }
                    self.title(tail, title_x + cut, cy, room - 10. - cut, ink);
                }
            }
        }
        if selected {
            self.selection_outline(v, r, radius);
        }
    }

    fn selection_outline(&mut self, v: &View, r: [f32; 4], radius: f32) {
        if r[3] <= 0. {
            return;
        }
        let w = r[2].max(3.);
        self.rect(
            [r[0] - 1., r[1] - 1., w + 2., r[3] + 2.],
            0,
            v.colors[5],
            2.5,
            radius + 1.,
        );
        self.outlines
            .push(self.quads.pop().expect("non-empty selection"));
    }

    fn lane(&mut self, scene: &Scene, v: &View, atlas: &mut Atlas, row: &Row, lane: &Lane) {
        let translation = row.kind == TRANSLATION;
        let pixel_ms = if row.kind <= TRANSLATION && lane.index.len() > v.width as usize * 2 {
            v.duration / v.width as i64
        } else {
            0
        };
        let query = Query {
            start: v.start,
            end: v.end(),
            translation,
            pixel_ms,
        };
        let pad = if translation { 6. } else { 7. };
        let mut dense: Option<[f32; 2]> = None;
        let flush = |f: &mut Frame, range: [f32; 2]| {
            let [left, right] = range;
            let r = [left, row.top + pad, right - left, row.height - 2. * pad];
            f.rect(r, row.colors[1], row.colors[2], 1. / v.scale, 0.);
            if row.kind == ORIGINAL && scene.selection.all_captions {
                f.selection_outline(v, r, 0.);
            }
            f.blocks += 1;
        };
        lane.index.visit(query, |hit| {
            let (a, b) = match hit {
                Hit::Block(s) if pixel_ms == 0 || s.end - s.start > pixel_ms => {
                    if let Some(range) = dense.take() {
                        flush(self, range);
                    }
                    self.block(scene, v, atlas, row, lane, s);
                    return;
                }
                Hit::Block(s) => (s.start, s.end),
                Hit::Pixel(a, b) => (a, b),
            };
            let l = (v.x(a) * v.scale).floor() / v.scale;
            let r = (v.x(b) * v.scale).ceil() / v.scale;
            if let Some(prev) = dense.as_mut() {
                if l <= prev[1] {
                    prev[1] = prev[1].max(r);
                    return;
                }
                flush(self, *prev);
            }
            dense = Some([l, r.max(l + 1. / v.scale)]);
        });
        if let Some(range) = dense {
            flush(self, range);
        }
        if translation
            && let Some(s) = lane.index.get(&scene.selection.active)
            && !s.translated
            && s.end > v.start
            && s.start < v.end()
        {
            self.block(scene, v, atlas, row, lane, s);
        }
        if pixel_ms > 0 {
            let ids = &scene.selection.ids[row.kind as usize];
            let mut run: Option<[f32; 2]> = None;
            let mut highlight = |x: f32, end: f32| {
                self.selection_outline(
                    v,
                    [x, row.top + pad, (end - x).max(3.), row.height - 2. * pad],
                    1.,
                );
            };
            if ids.len() > 128 {
                let sorted = &lane.selected[translation as usize];
                let first = sorted.partition_point(|(a, _)| *a < v.start - pixel_ms);
                for &(a, b) in &sorted[first..] {
                    if a >= v.end() {
                        break;
                    }
                    if b <= v.start || b - a > pixel_ms {
                        continue;
                    }
                    let x = v.x(a);
                    if let Some(prev) = run.as_mut() {
                        if x <= prev[1] + 1. {
                            prev[1] = prev[1].max(v.x(b));
                            continue;
                        }
                        highlight(prev[0], prev[1]);
                    }
                    run = Some([x, v.x(b)]);
                }
                if let Some([x, end]) = run {
                    highlight(x, end);
                }
            } else {
                for id in ids {
                    if let Some(s) = lane.index.get(id)
                        && s.end - s.start <= pixel_ms
                        && s.end > v.start
                        && s.start < v.end()
                        && (!translation || s.translated)
                    {
                        highlight(v.x(s.start), v.x(s.end));
                    }
                }
            }
        }
        if !translation {
            self.curve(v, lane, row);
        }
    }

    pub fn compose(&mut self, scene: &Scene, v: &View, atlas: &mut Atlas) {
        self.quads.clear();
        self.outlines.clear();
        self.ticks.clear();
        self.tick_ink.clear();
        self.requests.clear();
        self.thumbnails.clear();
        self.missing.clear();
        self.scale = v.scale;
        self.blocks = 0;
        self.peaks = 0;
        self.cells = 0;
        self.clip = [0., v.height as f32];
        self.rect([0., 0., v.w(), v.h()], v.colors[0], 0, 0., 0.);
        self.rect([0., 0., v.w(), v.ruler], v.colors[1], 0, 0., 0.);
        for row in &v.rows {
            let top = row.top.max(row.clip[0]);
            let bottom = (row.top + row.height).min(row.clip[1]);
            if top >= bottom {
                continue;
            }
            self.rect([0., top, v.w(), bottom - top], row.colors[0], 0, 0., 0.);
            self.rect(
                [0., bottom - 1. / v.scale, v.w(), 1. / v.scale],
                v.colors[3],
                0,
                0.,
                0.,
            );
        }
        self.grid(v, atlas);
        for row in &v.rows {
            if row.top >= row.clip[1] || row.top + row.height <= row.clip[0] {
                continue;
            }
            self.clip = row.clip.map(|n| n * self.scale);
            if let Some(lane) = scene.lanes.get(&row.key) {
                self.lane(scene, v, atlas, row, lane);
            }
        }
        self.clip = [0., v.height as f32];
        let empty: Arc<str> = "".into();
        let mut title_end = -1.;
        for ((time, id), &color) in scene
            .markers
            .range((v.start, empty.clone())..(v.end(), empty.clone()))
        {
            let x = (v.x(*time) * v.scale).round() / v.scale;
            self.rect(
                [x, v.ruler - 9., 1. / v.scale, v.h() - v.ruler + 9.],
                color,
                0,
                0.,
                0.,
            );
            self.rect([x - 3., v.ruler - 8., 7., 7.], color, 0, 0., 1.);
            self.quads.last_mut().unwrap().params[2] = std::f32::consts::FRAC_PI_4;
            if x > title_end
                && let Some(tile) = self.tile(atlas, Key(MARKER, empty.clone(), id.clone(), 0, 0))
            {
                let w = (tile.w as f32 / v.scale).min(146.);
                self.rect(
                    [x + 4., v.ruler + 1., w + 6., 17.],
                    v.colors[1],
                    color,
                    1.,
                    3.,
                );
                self.title(tile, x + 7., v.ruler + 9., w, v.colors[4]);
                title_end = x + w + 10.;
            }
        }
        self.quads.append(&mut self.outlines);
        self.base = self.quads.len();
    }

    pub fn overlay(
        &mut self,
        scene: &Scene,
        v: &View,
        atlas: &mut Atlas,
        head: i64,
        snap: Option<i64>,
        marquee: Option<[f32; 4]>,
    ) {
        self.quads.truncate(self.base);
        // Paint the overlap of both clips on its actual track. The playhead
        // and badge are drawn last, so this never hides the presented time.
        let seams = std::mem::take(&mut self.seams);
        for (key, a, b) in &seams {
            if *b <= v.start || *a >= v.end() {
                continue;
            }
            if let Some(row) = v
                .rows
                .iter()
                .find(|r| r.key.as_ref() == key && r.kind == VIDEO)
            {
                self.clip = row.clip.map(|n| n * self.scale);
                let (left, right) = (v.x(*a).max(0.), v.x(*b).min(v.w()));
                let (top, bottom) = (row.top + 5., row.top + row.height - 5.);
                if right > left && bottom > top {
                    let edge = v.colors[5];
                    self.rect(
                        [left, top, right - left, bottom - top],
                        (edge & 0x00ffffff) | 0x40000000,
                        edge,
                        1.,
                        2.,
                    );
                    self.line([left, top], [right, bottom], edge, 1.);
                    self.line([left, bottom], [right, top], edge, 1.);
                }
            }
        }
        self.seams = seams;
        self.clip = [0., v.height as f32];
        let x = v.x(head);
        let stamp = timestamp(head, true, true);
        let w = if v.w() >= stamp.len() as f32 * 7.7 + 4. {
            v.w().min(112.)
        } else {
            0.
        };
        let left = (x - w / 2.).max(0.).min(v.w() - w);
        let guide = snap.map(|t| v.x(t));
        // Reuse cached glyph quads. Only this small suffix is uploaded on a
        // scrub, with no shaping, texture lookup or geometry rebuild for ticks.
        for tick in &self.ticks {
            if (tick.right < left - 2. || tick.left > left + w + 2.)
                && !guide.is_some_and(|g| g >= tick.left && g <= tick.right)
            {
                self.quads
                    .extend_from_slice(&self.tick_ink[tick.glyphs.clone()]);
            }
        }
        // A playing cue is underlined. It need not be part of the edit selection.
        for row in &v.rows {
            if row.kind != ORIGINAL {
                continue;
            }
            let Some(lane) = scene.lanes.get(&row.key) else {
                continue;
            };
            self.clip = row.clip.map(|n| n * self.scale);
            for id in &scene.playing {
                if let Some(s) = lane.index.get(id)
                    && s.end > v.start
                    && s.start < v.end()
                {
                    let x = v.x(s.start).max(0.);
                    self.rect(
                        [
                            x,
                            row.top + row.height - 8.5,
                            (v.x(s.end).min(v.w()) - x).max(3.),
                            3.,
                        ],
                        v.colors[7],
                        0,
                        0.,
                        0.,
                    );
                }
            }
            for (id, end) in &scene.grips {
                if let Some(s) = lane.index.get(id) {
                    let x = v.x(if *end { s.end } else { s.start });
                    self.rect(
                        [x - 1.5, row.top + 7., 3., row.height - 14.],
                        v.colors[5],
                        0,
                        0.,
                        0.,
                    );
                }
            }
        }
        self.clip = [0., v.height as f32];
        if let Some(r) = marquee {
            self.rect(r, v.colors[10], v.colors[9], 1., 2.);
        }
        if let Some(t) = snap {
            self.rect([v.x(t), 0., 1.5, v.h()], v.colors[9], 0, 0., 0.);
        }
        if x >= 0. && x <= v.w() {
            self.rect([x - 0.75, 0., 1.5, v.h()], v.colors[7], 0, 0., 0.);
        }
        if w > 0. {
            self.rect([left, 4., w, 23.], v.colors[7], 0, 0., 4.);
            self.time(atlas, &stamp, [left + w / 2., 15.5], v.colors[8], 7.7);
        }
    }
}
