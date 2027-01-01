//! Generate a single, ordered instanced draw. Retain the unclipped ink
//! coordinates for gradients and syllable sweeps, even when a glyph moves.
use crate::atlas::{Atlas, Profile};
use crate::layout::{Layout, Rect};
use crate::motion::{Pose, track_pose, unit_pose};
use crate::scene::{Colour, Cue, Paint, Pair, Pixels};

#[derive(Clone, Copy)]
struct Affine {
    x: Pair,
    y: Pair,
    t: Pair,
}

impl Affine {
    fn point(&self, x: f32, y: f32) -> Pair {
        [
            self.t[0] + self.x[0] * x + self.y[0] * y,
            self.t[1] + self.x[1] * x + self.y[1] * y,
        ]
    }
    // Apply child in local coordinates before the parent.
    fn then(self, b: Self) -> Self {
        let v = |[x, y]: Pair| [self.x[0] * x + self.y[0] * y, self.x[1] * x + self.y[1] * y];
        Self {
            x: v(b.x),
            y: v(b.y),
            t: self.point(b.t[0], b.t[1]),
        }
    }
    fn around(p: Pose, pivot: Pair) -> Self {
        let (s, c) = p.rotation.to_radians().sin_cos();
        let k = p.skew.to_radians().tan();
        let x = [c * p.sx, s * p.sx];
        let y = [(k * c - s) * p.sy, (k * s + c) * p.sy];
        let [a, b] = pivot;
        Self {
            x,
            y,
            t: [a + p.x - a * x[0] - b * y[0], b + p.y - a * x[1] - b * y[1]],
        }
    }
}

#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable, Default)]
#[repr(C)]
pub(crate) struct Brush {
    colors: [[f32; 4]; 8],
    stops: [[f32; 4]; 2],
    data: [f32; 4],
}
fn rgba(c: Colour) -> [f32; 4] {
    c.map(|v| v as f32 / 255.)
}

#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable, Default)]
#[repr(C)]
pub(crate) struct Quad {
    origin: [f32; 4], // translation, x-axis
    basis: [f32; 4],  // y-axis, width, height
    atlas: [f32; 4],  // tile origin, soft channel (-1 mask, -2 color, -3 mixed), spread
    params: [f32; 4], // alpha, radius, border, clip
    unit: [f32; 4],   // local position relative to word / extents
    ink: [f32; 4],    // local position relative to text / extents
    effect: [f32; 4], // reveal, cut, karaoke, shine
    light: [f32; 4],  // flash, blur, blur channel, time
    aux: [f32; 4],    // border / secondary ink
    extra: [f32; 4],  // particles or pixel parameters
    ids: [u32; 4],    // brush, kind, variant, seed
}

impl Quad {
    fn new(tf: Affine, r: Rect, brush: u32, kind: u32, alpha: f32) -> Self {
        let p = tf.point(r.x, r.y);
        Self {
            origin: [p[0], p[1], tf.x[0], tf.x[1]],
            basis: [tf.y[0], tf.y[1], r.w, r.h],
            params: [alpha.clamp(0., 1.), 0., 0., 1.],
            ids: [brush, kind, 0, 0],
            effect: [1., 0., 0., -9.],
            ink: [0., 0., r.w, r.h],
            unit: [0., 0., r.w, r.h],
            atlas: [0., 0., -1., 0.],
            ..Self::default()
        }
    }
    fn bounds(&self) -> Rect {
        let [x, y, a, b] = self.origin;
        let [c, d, w, h] = self.basis;
        let (u, v, s, t) = (a * w, b * w, c * h, d * h);
        Rect::new(
            x + u.min(0.) + s.min(0.),
            y + v.min(0.) + t.min(0.),
            u.abs() + s.abs(),
            v.abs() + t.abs(),
        )
    }
    fn segment(mut self, x: f32, y: f32, w: f32, h: f32) -> Self {
        self.origin[0] += x * self.origin[2] + y * self.basis[0];
        self.origin[1] += x * self.origin[3] + y * self.basis[1];
        self.basis[2] = w;
        self.basis[3] = h;
        for field in [&mut self.atlas, &mut self.ink, &mut self.unit] {
            field[0] += x;
            field[1] += y;
        }
        self
    }
}

#[derive(Default)]
pub(crate) struct Draw {
    pub bounds: Rect,
    pub quads: Vec<Quad>,
    pub brushes: Vec<Brush>,
}

impl Draw {
    fn brush(&mut self, paint: &Paint) -> u32 {
        let mut b = Brush::default();
        let (sin, cos) = paint.angle.to_radians().sin_cos();
        b.data = [
            paint.colors.len() as f32,
            if paint.kind == "radial" {
                paint.radius
            } else {
                0.
            },
            cos,
            -sin,
        ];
        for (i, &c) in paint.colors.iter().enumerate() {
            b.colors[i] = rgba(c);
            b.stops[i / 4][i % 4] = paint.stops[i];
        }
        self.brushes.push(b);
        (self.brushes.len() - 1) as u32
    }

    fn solid(&mut self, colour: Colour) -> u32 {
        let mut b = Brush::default();
        b.colors[0] = rgba(colour);
        b.data[0] = 1.;
        self.brushes.push(b);
        (self.brushes.len() - 1) as u32
    }

    fn push(&mut self, q: Quad) {
        if q.params[0] <= 0. || q.basis[2] <= 0. || q.basis[3] <= 0. {
            return;
        }
        self.bounds.include(q.bounds().grow(1.));
        self.quads.push(q);
    }

    fn glyph(&mut self, q: Quad, pixels: Option<&Pixels>, progress: f32) -> Result<(), String> {
        let Some(p) = pixels.filter(|_| progress < 1.) else {
            self.push(q);
            return Ok(());
        };
        if progress <= 0. {
            return Ok(());
        }
        // Split at fixed scene cells, not at per-glyph boundaries. The vertex
        // shader moves every layer of a block by the same seeded vector.
        let size = p.block.max(1.);
        let mut y = 0.;
        while y < q.basis[3] {
            let h = (size - (y + q.ink[1]).rem_euclid(size))
                .max(0.01)
                .min(q.basis[3] - y);
            let mut x = 0.;
            while x < q.basis[2] {
                let w = (size - (x + q.ink[0]).rem_euclid(size))
                    .max(0.01)
                    .min(q.basis[2] - x);
                if self.quads.len() >= 65536 {
                    return Err("pixel tile budget exceeded".into());
                }
                let mut tile = q.segment(x, y, w, h);
                tile.ids[2] = match p.mode.as_str() {
                    "alchemy" => 1,
                    "mineral" => 2,
                    _ => 3,
                };
                tile.ids[3] = p.seed;
                tile.extra = [progress, size, p.intensity, p.direction as f32];
                self.quads.push(tile);
                x += w;
            }
            y += h;
        }
        self.bounds
            .include(q.bounds().grow(1. + size * 10. * p.intensity));
        Ok(())
    }

    fn particles(&mut self, cue: &Cue, layout: &Layout, tf: Affine, us: i64, opacity: f32) {
        let Some(p) = &cue.particles else {
            return;
        };
        let bounds = layout.panel.grow(cue.line_height * 0.65);
        let first = self.solid(p.color);
        let second = self.solid(p.accent);
        let mode = match p.mode.as_str() {
            "snow" => 1,
            "embers" => 2,
            "signal" => 3,
            "pixel" => 4,
            "pop" => 5,
            "ink" => 6,
            "voxel" => 7,
            "tide" => 8,
            _ => 0,
        };
        for i in 0..p.count {
            let mut q = Quad::new(
                tf,
                bounds,
                if i % 3 == 0 { second } else { first },
                8,
                opacity,
            );
            q.ids[2] = mode;
            q.ids[3] = p.seed.wrapping_add(i.wrapping_mul(7919));
            q.extra = [us as f32 / 1_000_000., p.wind, cue.line_height, 0.];
            self.push(q);
        }
    }

    fn decorations(
        &mut self,
        cue: &Cue,
        layout: &Layout,
        tf: Affine,
        us: i64,
        alpha: f32,
        front: bool,
    ) {
        let bg = layout.panel;
        let em = cue.runs[0].size;
        for k in &cue.decorations {
            if matches!(k.as_str(), "tiles" | "scan") == front {
                continue;
            }
            let mut p = track_pose(&cue.tracks, k, us, 0, 1);
            // Background-position moves the pattern inside the clipped panel.
            let phase = if k == "scan" {
                std::mem::take(&mut p.x) / bg.w.max(1.)
            } else {
                0.
            };
            let tf = tf.then(Affine::around(p, bg.center()));
            let a = alpha * p.opacity;
            let ink = self.solid(cue.accent);
            let alt = self.solid(cue.secondary);
            let mut rect = |r: Rect, color, alpha, angle: f32, kind: u32| {
                let m = tf.then(Affine::around(
                    Pose {
                        rotation: angle,
                        ..Default::default()
                    },
                    r.center(),
                ));
                let mut q = Quad::new(m, r, color, kind, alpha);
                q.light[3] = us as f32 / 1_000_000. + phase;
                q.params[1] = em;
                if matches!(kind, 5 | 6)
                    && let Some(panel) = &cue.panel
                {
                    q.params[2] = panel.radius;
                    q.ids[2] = if matches!(panel.kind.as_str(), "cut" | "pixel" | "hud") {
                        3
                    } else {
                        2
                    };
                    q.params[3] = track_pose(&cue.tracks, "panel", us, 0, 1).clip_y;
                }
                q.aux = rgba(cue.secondary);
                self.push(q);
            };
            let (x, y, w, h) = (bg.x, bg.y, bg.w, bg.h);
            let line = (0.045 * em).max(1.);
            match k.as_str() {
                "scan" => rect(bg, ink, a * 0.38, 0., 5),
                "tiles" => rect(bg, alt, a * 0.19, 0., 6),
                "edge" => rect(
                    Rect::new(x, y + 0.18 * h, line * 1.5, h * 0.64),
                    ink,
                    a,
                    0.,
                    1,
                ),
                "underline" => rect(Rect::new(x, y + h + line, w, line), ink, a, 0., 1),
                "chip" => rect(
                    Rect::new(x + w - 1.4 * em, y + h - line, 0.9 * em, 2. * line),
                    alt,
                    a,
                    0.,
                    1,
                ),
                "cursor" => rect(
                    Rect::new(x + w - 0.48 * em, y + 0.55 * h, 0.24 * em, 0.25 * em),
                    ink,
                    a,
                    0.,
                    1,
                ),
                "ticks" => {
                    for i in 0..7 {
                        rect(
                            Rect::new(
                                x + (i as f32 * 0.21 + 0.4) * em,
                                y - 0.16 * em,
                                0.14 * em,
                                0.07 * em,
                            ),
                            ink,
                            a,
                            0.,
                            1,
                        );
                    }
                }
                "tape" | "tape_l" | "tape_r" => {
                    for left in [true, false] {
                        if (k == "tape_l" && !left) || (k == "tape_r" && left) {
                            continue;
                        }
                        let (cx, cy) = if left {
                            (x, y + 0.1 * em)
                        } else {
                            (x + w, y + h - 0.1 * em)
                        };
                        rect(
                            Rect::new(cx - 0.75 * em, cy - 0.19 * em, 1.5 * em, 0.38 * em),
                            alt,
                            a * 0.93,
                            -32.,
                            7,
                        );
                    }
                }
                "tick_l" | "tick_r" => {
                    let (cx, cy) = if k == "tick_l" {
                        (x, y)
                    } else {
                        (x + w, y + h)
                    };
                    for (dx, dy, ang) in [(-0.48, 0., 40.), (0., -0.45, -22.), (0.32, -0.32, 30.)] {
                        let d = if k == "tick_l" { 1. } else { -1. };
                        rect(
                            Rect::new(cx + d * dx * em, cy + d * dy * em, line * 2., em * 0.3),
                            ink,
                            a,
                            ang,
                            1,
                        );
                    }
                }
                "corners" | "left" | "right" => {
                    for left in [true, false] {
                        if (k == "left" && !left) || (k == "right" && left) {
                            continue;
                        }
                        let width = (em * 1.15).min(w * 0.42);
                        let ht = h * 0.53;
                        let (cx, cy) = if left {
                            (x, y)
                        } else {
                            (x + w - line, y + h - line)
                        };
                        let color = if cue.kit == "neon" { alt } else { ink };
                        rect(
                            Rect::new(cx, if left { cy } else { cy - ht + line }, line, ht),
                            color,
                            a,
                            0.,
                            1,
                        );
                        rect(
                            Rect::new(if left { cx } else { cx - width + line }, cy, width, line),
                            color,
                            a,
                            0.,
                            1,
                        );
                    }
                }
                _ => (),
            }
        }
    }

    pub fn cue(
        &mut self,
        cue: &Cue,
        layout: &Layout,
        profile: &Profile,
        atlas: &Atlas,
        us: i64,
    ) -> Result<(), String> {
        let ink = layout.ink;
        if ink.w <= 0. || ink.h <= 0. {
            return Ok(());
        }
        let anchor = if cue.kit.is_empty() {
            ink
        } else {
            layout.panel
        };
        let pivot = [
            anchor.x + anchor.w * cue.anchor[0],
            anchor.y + anchor.h * cue.anchor[1],
        ];
        let [sx, sy, rotation] = cue.transform;
        let base = Affine::around(
            Pose {
                sx: sx * layout.fit,
                sy: sy * layout.fit,
                rotation,
                x: cue.position[0] - pivot[0],
                y: cue.position[1] - pivot[1],
                ..Default::default()
            },
            pivot,
        );
        let group = track_pose(&cue.tracks, "group", us, 0, 1);
        let text = track_pose(&cue.tracks, "text", us, 0, 1);
        let tf = base.then(Affine::around(group, ink.center()));
        self.particles(cue, layout, tf, us, group.opacity);
        if let Some(panel) = &cue.panel {
            let p = track_pose(&cue.tracks, "panel", us, 0, 1);
            let m = tf.then(Affine::around(p, layout.panel.center()));
            let brush = self.brush(&panel.paint);
            let kind = match panel.kind.as_str() {
                "cut" | "pixel" | "hud" => 3,
                "neon" => 4,
                "paper" => 9,
                _ => 2,
            };
            let mut q = Quad::new(m, layout.panel, brush, kind, group.opacity * p.opacity);
            q.params[1] = panel.radius;
            q.params[2] = panel.border_width;
            q.params[3] = p.clip_y;
            q.aux = rgba(panel.border);
            self.push(q);
        }
        self.decorations(cue, layout, tf, us, group.opacity, false);
        let text_tf = tf.then(Affine::around(text, ink.center()));
        let poses: Vec<_> = cue
            .units
            .iter()
            .enumerate()
            .map(|(i, u)| unit_pose(u, us, i))
            .collect();
        let focus = track_pose(&cue.tracks, "focus", us, 0, 1);
        let fg = self.brush(&cue.paint);
        let run_brushes: Vec<_> = cue
            .runs
            .iter()
            .map(|r| r.color.map_or(fg, |c| self.solid(c)))
            .collect();
        let layer_brushes: Vec<_> = cue.layers.iter().map(|l| self.brush(&l.paint)).collect();
        let halo = self.solid(cue.secondary);
        let red = self.solid([255, 77, 109, 255]);
        let mut under = Vec::new();
        let mut faces = Vec::new();
        let mut over = Vec::new();
        for letter in &layout.letters {
            let run = &cue.runs[letter.run];
            let unit = letter.unit.map_or_else(Pose::default, |i| poses[i]);
            let word = track_pose(&cue.tracks, "words", us, letter.rank, layout.count);
            let highlight = if run.focus { focus } else { Pose::default() };
            let alpha =
                group.opacity * text.opacity * unit.opacity * word.opacity * highlight.opacity;
            if alpha <= 0. || unit.reveal <= unit.cut {
                continue;
            }
            let em = run.size;
            let mapped = Pose {
                x: unit.x * em + word.x + highlight.x,
                y: unit.y * em + word.y + highlight.y,
                sx: unit.sx * word.sx * highlight.sx,
                sy: unit.sy * word.sy * highlight.sy,
                rotation: unit.rotation + word.rotation + highlight.rotation,
                skew: unit.skew + word.skew + if run.italic { -12. } else { 0. },
                ..Default::default()
            };
            let m = text_tf.then(Affine::around(mapped, letter.domain.center()));
            let pen = letter.pen;
            let width = letter.advance.max(0.);
            let line = letter.baseline;
            if run.strike && width > 0. {
                let bar = Rect::new(pen, line - em * 0.42, width, (em / 8.).max(1.5));
                over.push(Quad::new(m, bar, red, 1, alpha));
            }
            if unit.caret > 0. {
                let bar = Rect::new(pen + width, line - em * 0.83, em * 0.065, em * 0.96);
                over.push(Quad::new(
                    m,
                    bar,
                    run_brushes[letter.run],
                    1,
                    alpha * unit.caret,
                ));
            }
            if run.focus && matches!(cue.kit.as_str(), "sticker" | "hud" | "variety") {
                let marker = if cue.kit == "sticker" {
                    Rect::new(
                        pen - 0.03 * em,
                        line - em * 0.38,
                        width + 0.06 * em,
                        em * 0.45,
                    )
                } else {
                    Rect::new(
                        pen - 0.04 * em,
                        line - em * 0.93,
                        width + 0.08 * em,
                        em * 1.08,
                    )
                };
                let shade = if cue.kit == "variety" {
                    cue.secondary
                } else {
                    cue.accent
                };
                let b = self.solid(shade);
                under.push(Quad::new(m, marker, b, 1, alpha));
            }
            if letter.mask.alpha.as_slice() == [0] {
                continue;
            }
            let tile = atlas.tile(letter.mask.id, profile);
            let r = letter.rect.grow(tile.pad as f32);
            let mut q = Quad::new(m, r, run_brushes[letter.run], 0, alpha);
            q.unit = [
                r.x - letter.domain.x,
                r.y - letter.domain.y,
                letter.domain.w,
                letter.domain.h,
            ];
            q.ink = [r.x - ink.x, r.y - ink.y, ink.w, ink.h];
            let channel = if letter.mask.foreground.is_some() {
                -3.
            } else if letter.mask.rgba.is_some() {
                -2.
            } else {
                -1.
            };
            q.atlas = [tile.x as f32, tile.y as f32, channel, 0.];
            // Preserve full tile bounds when pixel blocks split this quad.
            q.params[1] = tile.x as f32;
            q.params[2] = tile.y as f32;
            q.params[3] = (tile.x + tile.w) as f32;
            q.light[3] = (tile.y + tile.h) as f32;
            q.effect = [unit.reveal, unit.cut, unit.ink, unit.shine];
            // Whole-line properties operate on the line rather than restarting
            // their sweep on the first pixel of every character.
            let mut line_fx = Pose::default();
            for p in [group, text] {
                line_fx.reveal = line_fx.reveal.min(p.reveal);
                line_fx.ink = line_fx.ink.max(p.ink);
                line_fx.shine = line_fx.shine.max(p.shine);
            }
            if line_fx.reveal < 1. || line_fx.ink > 0. || line_fx.shine > -9. {
                q.unit = q.ink;
                q.effect = [
                    line_fx.reveal.min(unit.reveal),
                    unit.cut,
                    line_fx.ink.max(unit.ink),
                    line_fx.shine.max(unit.shine),
                ];
            }
            q.aux = rgba(cue.ink);
            q.light[0] = unit.flash;
            if let Some(channel) = profile.motion {
                q.light[1] =
                    ((unit.blur * em + group.blur + text.blur) / profile.soft_radius).clamp(0., 1.);
                q.light[2] = channel as f32;
            }
            let glow = unit.halo.max(text.halo).max(group.halo).max(word.halo);
            let progress = group.pixel.min(text.pixel).min(word.pixel);
            faces.push((q, m, glow, progress));
        }
        for q in under {
            self.push(q);
        }
        // Paint each layer across the entire sentence before laying down the
        // next one. Descenders/adjacent glyphs cannot obscure earlier fills.
        let transparent = cue.paint.colors.iter().any(|c| c[3] < 255)
            || cue.runs.iter().any(|r| r.color.is_some_and(|c| c[3] < 255));
        for (index, layer) in cue.layers.iter().enumerate() {
            for &(mut q, m, _, progress) in &faces {
                q.ids[0] = layer_brushes[index];
                q.atlas[2] = profile.channels[index].map_or(-1., |c| c as f32);
                q.atlas[3] = if transparent && layer.kind == "stroke" {
                    -layer.radius
                } else {
                    layer.radius
                };
                q.effect[2] = 0.;
                q.effect[3] = -9.;
                q.light[0] = 0.;
                q.origin[0] += m.x[0] * layer.offset[0] + m.y[0] * layer.offset[1];
                q.origin[1] += m.x[1] * layer.offset[0] + m.y[1] * layer.offset[1];
                self.glyph(q, cue.pixels.as_ref(), progress)?;
            }
        }
        if let Some(c) = profile.motion {
            for &(mut q, _, intensity, progress) in &faces {
                if intensity <= 0. {
                    continue;
                }
                q.ids[0] = halo;
                q.params[0] *= intensity;
                q.atlas[2] = c as f32;
                q.effect[2] = 0.;
                q.effect[3] = -9.;
                self.glyph(q, cue.pixels.as_ref(), progress)?;
            }
        }
        for (q, _, _, progress) in faces {
            self.glyph(q, cue.pixels.as_ref(), progress)?;
        }
        for q in over {
            self.push(q);
        }
        self.decorations(cue, layout, tf, us, group.opacity, true);
        if self.quads.len() > 65536 || self.brushes.len() > 32768 {
            return Err("caption draw budget exceeded".into());
        }
        Ok(())
    }
}
