//! Optional Windows timeline. The document and undo stack remain with Studio.
//! API 2: milliseconds, logical row coordinates, physical surface dimensions,
//! Qt ARGB colours and unpremultiplied RGBA8 atlas tiles.
mod atlas;
mod gpu;
mod index;
mod paint;
mod presented;
mod scene;
#[cfg(test)]
mod tests;
mod wave;

use atlas::{Atlas, DIGIT, Key, Request};
use gpu::Gpu;
use paint::{Frame, View};
use pyo3::{
    exceptions::{PyRuntimeError, PyValueError},
    prelude::*,
    types::PyBytes,
};
use scene::{BlockUpdate, Row, RowInput, Scene, Selection, SourceUpdate};
use std::{
    panic::{AssertUnwindSafe, catch_unwind},
    sync::Arc,
};
use wave::Wave;

#[pyclass(unsendable, module = "tb_timeline_canvas")]
#[derive(Default)]
struct Canvas {
    gpu: Option<Gpu>,
    failed: Option<String>,
    scene: Scene,
    view: Option<View>,
    atlas: Atlas,
    frame: Frame,
    rebuild: bool,
    upload_base: bool,
    frames: u64,
    uploads: u64,
    presented: presented::PresentedFrame,
}

fn samples(raw: &[u8]) -> PyResult<Vec<[f32; 2]>> {
    if !raw.len().is_multiple_of(8) {
        return Err(PyValueError::new_err(
            "expected packed float32 min/max pairs",
        ));
    }
    Ok(bytemuck::pod_collect_to_vec(raw))
}

fn guarded<T>(
    failed: &mut Option<String>,
    work: impl FnOnce() -> Result<T, String>,
) -> PyResult<T> {
    if let Some(reason) = failed.as_ref() {
        return Err(PyRuntimeError::new_err(reason.clone()));
    }
    match catch_unwind(AssertUnwindSafe(work)) {
        Ok(Ok(output)) => Ok(output),
        result => {
            let reason = match result {
                Ok(Err(reason)) => reason,
                Err(payload) => payload
                    .downcast_ref::<String>()
                    .cloned()
                    .or_else(|| payload.downcast_ref::<&str>().map(|s| s.to_string()))
                    .unwrap_or_else(|| "timeline GPU panic".to_owned()),
                _ => unreachable!(),
            };
            *failed = Some(reason.clone());
            Err(PyRuntimeError::new_err(reason))
        }
    }
}

impl Canvas {
    fn visit_box(
        &self,
        [x, y, w, h]: [f32; 4],
        mut visit: impl FnMut(&Row, &scene::Lane, &index::BoxBounds),
    ) {
        let Some(v) = &self.view else {
            return;
        };
        let left = x.max(0.);
        let right = (x + w).min(v.width as f32 / v.scale);
        if w <= 0. || h <= 0. || left >= right {
            return;
        }
        let ms = v.duration as f64 * v.scale as f64 / v.width as f64;
        let bounds = index::BoxBounds {
            viewport: v.start,
            left: (v.start as f64 + left as f64 * ms).floor() as i64,
            right: ((v.start as f64 + right as f64 * ms).ceil() as i64).min(v.start + v.duration),
            one_pixel: (v.start as f64 + (left as f64 - 1.) * ms).floor() as i64,
        };
        for row in &v.rows {
            let pad = if row.kind == atlas::ORIGINAL { 5. } else { 2. };
            let top = (row.top + pad).max(row.clip[0]).max(v.ruler);
            let bottom = (row.top + row.height - pad)
                .min(row.clip[1])
                .min(v.height as f32 / v.scale);
            if row.kind != atlas::TRANSLATION
                && top < bottom
                && top < y + h
                && bottom > y
                && let Some(lane) = self.scene.lanes.get(&row.key)
            {
                visit(row, lane, &bounds);
            }
        }
    }

    fn layout(&mut self) {
        if let Some(v) = self.view.as_ref() {
            self.frame.compose(&self.scene, v, &mut self.atlas);
            self.rebuild = false;
            self.upload_base = true;
        }
    }

    fn compose(
        &mut self,
        head: i64,
        snap: Option<i64>,
        marquee: Option<[f32; 4]>,
    ) -> PyResult<(u32, u32)> {
        if self.rebuild {
            self.layout();
        }
        let v = self
            .view
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("no prepared timeline view"))?;
        self.frame
            .overlay(&self.scene, v, &mut self.atlas, head, snap, marquee);
        Ok((v.width, v.height))
    }
}

#[pymethods]
impl Canvas {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    /// Attach on the Qt GUI thread only. Call detach before destroying the HWND.
    /// Passing None requests an explicit GPU probe without any window.
    fn attach(&mut self, py: Python<'_>, hwnd: Option<isize>) -> PyResult<String> {
        if self.gpu.is_some() {
            return Err(PyRuntimeError::new_err("already attached"));
        }
        let gpu = py.detach(|| guarded(&mut self.failed, || Gpu::new(hwnd)))?;
        let name = gpu.adapter.clone();
        self.gpu = Some(gpu);
        self.atlas = Atlas::default();
        self.rebuild = true;
        Ok(name)
    }

    fn detach(&mut self) {
        // Always release the swapchain, even after an earlier driver error.
        self.presented = Default::default();
        let old = self.gpu.take();
        let _ = catch_unwind(AssertUnwindSafe(|| drop(old)));
        self.atlas = Atlas::default();
        self.rebuild = true;
    }

    fn clear(&mut self) {
        self.presented = Default::default();
        self.scene = Scene::default();
        self.atlas = Atlas::default();
        self.view = None;
        self.frame = Frame::default();
        self.rebuild = true;
    }

    fn lane(
        &mut self,
        name: String,
        changes: Vec<BlockUpdate>,
        deletes: Vec<String>,
        sources: Vec<SourceUpdate>,
        replace: bool,
    ) -> PyResult<()> {
        self.scene
            .update(name, changes, deletes, sources, replace, &mut self.atlas)
            .map_err(PyValueError::new_err)?;
        self.rebuild = true;
        Ok(())
    }

    fn drop_lane(&mut self, name: &str) {
        self.scene.drop_lane(name, &mut self.atlas);
        self.rebuild = true;
    }

    fn markers(&mut self, marks: Vec<(i64, String, u32)>) {
        self.scene.mark(marks, &mut self.atlas);
        self.rebuild = true;
    }

    fn curve(&mut self, name: String, keys: Vec<(i64, f32)>) -> PyResult<()> {
        self.scene
            .curve(name, keys)
            .map_err(PyValueError::new_err)?;
        self.rebuild = true;
        Ok(())
    }

    fn wave(&mut self, asset: String, origin: f64, step: f64, raw: &[u8]) -> PyResult<()> {
        let wave = Wave::new(origin, step, samples(raw)?).map_err(PyValueError::new_err)?;
        self.scene.waves.insert(asset, wave);
        self.rebuild = true;
        Ok(())
    }

    fn append_wave(&mut self, asset: &str, offset: usize, raw: &[u8]) -> PyResult<()> {
        self.scene
            .waves
            .get_mut(asset)
            .ok_or_else(|| PyValueError::new_err("waveform not bound"))?
            .append(offset, &samples(raw)?)
            .map_err(PyValueError::new_err)?;
        self.rebuild = true;
        Ok(())
    }

    fn patch_wave(&mut self, asset: &str, offset: usize, raw: &[u8]) -> PyResult<()> {
        self.scene
            .waves
            .get_mut(asset)
            .ok_or_else(|| PyValueError::new_err("waveform not bound"))?
            .patch(offset, &samples(raw)?)
            .map_err(PyValueError::new_err)?;
        self.rebuild = true;
        Ok(())
    }

    fn drop_wave(&mut self, asset: &str) {
        self.scene.waves.remove(asset);
        self.rebuild = true;
    }

    #[pyo3(signature = (all, ids, active=None))]
    fn selection(&mut self, all: bool, ids: [Vec<String>; 4], active: Option<String>) {
        let [a, b, c, d] = ids.map(|v| v.into_iter().collect::<std::collections::HashSet<_>>());
        self.scene.selection = Selection {
            active: active.unwrap_or_else(|| {
                if a.len() == 1 {
                    a.iter().next().unwrap().clone()
                } else {
                    String::new()
                }
            }),
            all_captions: all,
            ids: [Default::default(), a, b, c, d],
        };
        for lane in self.scene.lanes.values_mut() {
            lane.index_selection(&self.scene.selection);
        }
        self.rebuild = true;
    }

    fn feedback(&mut self, playing: Vec<String>, grips: Vec<(String, bool)>) {
        self.scene.playing = playing;
        self.scene.grips = grips;
    }

    fn invalidate(&mut self, kind: u8) {
        self.atlas.invalidate(kind);
        self.rebuild = true;
    }

    fn forget(&mut self, request: Request) {
        self.atlas.remove(&request.into());
        self.rebuild = true;
    }

    fn visible_thumbnails(&self) -> Vec<Request> {
        self.frame.thumbnails.iter().map(Key::request).collect()
    }

    fn invalidate_titles(&mut self, lane: String, ids: Vec<String>) {
        let lane = Arc::from(lane);
        for id in ids {
            scene::invalidate_title(&mut self.atlas, &lane, &id.into());
        }
        self.rebuild = true;
    }

    fn upload(&mut self, request: Request, w: u32, h: u32, rgba: &[u8]) -> PyResult<()> {
        let gpu = self
            .gpu
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("no device"))?;
        let key: Key = request.into();
        let tile = self
            .atlas
            .allocate(key.clone(), w, h, rgba.len())
            .map_err(PyValueError::new_err)?;
        self.atlas.measure(&key, rgba);
        guarded(&mut self.failed, || gpu.upload(tile, rgba))?;
        self.uploads += 1;
        self.rebuild = true;
        Ok(())
    }

    /// Return only missing atlas tiles. Digits are preloaded so a cursor-only
    /// frame does not need to cross back into Python to lay out a timestamp.
    #[allow(clippy::too_many_arguments)]
    fn prepare(
        &mut self,
        size: (u32, u32, f32),
        time: (i64, i64, i64),
        ticks: (f32, i64, i64),
        rows: Vec<RowInput>,
        colors: [u32; 12],
        filmstrip: bool,
    ) -> PyResult<Vec<Request>> {
        let (width, height, scale) = size;
        let (start, duration, extent) = time;
        let (ruler, major, minor) = ticks;
        let rows = rows
            .into_iter()
            .map(Row::parse)
            .collect::<Result<_, _>>()
            .map_err(PyValueError::new_err)?;
        let v = View {
            width,
            height,
            scale,
            start,
            duration,
            extent,
            ruler,
            major,
            minor,
            rows,
            colors,
            filmstrip,
        };
        v.validate().map_err(PyValueError::new_err)?;
        self.view = Some(v);
        self.atlas.advance();
        self.layout();
        let mut requests = std::mem::take(&mut self.frame.requests);
        requests.retain(|r| r.0 != DIGIT);
        for ch in "0123456789:.…".chars() {
            let key = Key(DIGIT, "".into(), ch.to_string().into(), 0, 0);
            if self.atlas.lookup(&key).is_none() {
                requests.push(key.request());
            }
        }
        Ok(requests)
    }

    /// GUI thread subscription. Older extensions keep working via the
    /// existing head parameter when this additional API is absent.
    #[pyo3(signature=(stamp, requested_frame, decoded_pts_us, presented_frame, fps, follow))]
    fn on_presented_frame(
        &mut self,
        stamp: [u64; 5],
        requested_frame: i64,
        decoded_pts_us: Option<i64>,
        presented_frame: i64,
        fps: [u32; 2],
        follow: bool,
    ) -> bool {
        self.presented.receive(
            stamp,
            requested_frame,
            decoded_pts_us,
            presented_frame,
            fps,
            follow,
        )
    }

    fn presentation_state(&self) -> ([u64; 5], i64, Option<i64>, i64, i64, bool) {
        let e = self.presented;
        (
            e.stamp,
            e.requested_frame,
            e.decoded_pts_us,
            e.presented_frame,
            e.project_ms,
            e.follow,
        )
    }

    /// Only active playback consumes W15 seam ranges. Editing, hit testing
    /// and any non-dissolve transition stay with Studio's original painter.
    fn presented_seams(&mut self, seams: Vec<(String, i64, i64)>) -> bool {
        if !self.presented.follow
            || seams
                .iter()
                .any(|(id, a, b)| id.is_empty() || *a < 0 || b <= a)
        {
            self.frame.seams.clear();
            return false;
        }
        self.frame.seams = seams;
        true
    }

    fn release_playhead(&mut self) {
        self.presented.follow = false;
        self.frame.seams.clear();
    }

    fn present(
        &mut self,
        py: Python<'_>,
        head: i64,
        snap: Option<i64>,
        marquee: Option<[f32; 4]>,
    ) -> PyResult<bool> {
        let (w, h) = self.compose(self.presented.cursor(head), snap, marquee)?;
        let gpu = self
            .gpu
            .as_mut()
            .ok_or_else(|| PyRuntimeError::new_err("no device"))?;
        let from = if self.upload_base { 0 } else { self.frame.base };
        let shown = py.detach(|| {
            guarded(&mut self.failed, || {
                gpu.present(w, h, &self.frame.quads, from)
            })
        })?;
        if shown {
            self.frames += 1;
            self.upload_base = false;
        }
        Ok(shown)
    }

    fn wait(&mut self, py: Python<'_>) -> PyResult<()> {
        let gpu = self
            .gpu
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("no device"))?;
        py.detach(|| guarded(&mut self.failed, || gpu.wait()))
    }

    fn snapshot<'py>(&mut self, py: Python<'py>) -> PyResult<Bound<'py, PyBytes>> {
        let v = self
            .view
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("no prepared frame"))?;
        let gpu = self
            .gpu
            .as_mut()
            .ok_or_else(|| PyRuntimeError::new_err("no device"))?;
        let rgba = py.detach(|| {
            guarded(&mut self.failed, || {
                gpu.snapshot(v.width, v.height, &self.frame.quads)
            })
        })?;
        Ok(PyBytes::new(py, &rgba))
    }

    fn counters(&self) -> (usize, usize, u64, u64, usize, usize, usize, usize) {
        (
            self.scene.count(),
            self.scene.updated,
            self.frames,
            self.uploads,
            self.frame.quads.len(),
            self.frame.blocks,
            self.frame.peaks,
            self.frame.cells,
        )
    }

    fn window(&self, name: &str, start: i64, end: i64) -> Vec<String> {
        let mut hits = Vec::new();
        if let Some(lane) = self.scene.lanes.get(name) {
            lane.index
                .window(start, end, |s| hits.push(s.id.to_string()));
        }
        hits
    }

    fn pick(
        &self,
        name: &str,
        pos: f64,
        radius: f64,
        active: &str,
        start: i64,
        end: i64,
    ) -> Option<(String, &'static str)> {
        self.scene
            .lanes
            .get(name)?
            .index
            .pick(pos, radius, active, (start, end))
            .map(|(id, zone)| (id.to_owned(), zone))
    }

    fn edges(&self, name: &str, start: i64, end: i64) -> Vec<(i64, String, bool)> {
        let Some(lane) = self.scene.lanes.get(name) else {
            return Vec::new();
        };
        lane.index
            .edges(start, end)
            .map(|(t, id, right)| (*t, id.to_string(), *right))
            .collect()
    }

    fn nearest(&self, name: &str, value: i64, radius: i64, skip: Vec<String>) -> Vec<String> {
        self.scene
            .lanes
            .get(name)
            .map_or_else(Vec::new, |l| l.index.nearest(value, radius, &skip))
    }

    fn marquee_counts(&self, rect: [f32; 4]) -> Vec<(String, usize)> {
        let mut result = Vec::new();
        self.visit_box(rect, |row, lane, bounds| {
            let count = lane.index.count_box(bounds);
            if count > 0 {
                result.push((row.key.to_string(), count));
            }
        });
        result
    }

    fn marquee(&self, rect: [f32; 4]) -> Vec<(String, String)> {
        let mut result = Vec::new();
        self.visit_box(rect, |row, lane, bounds| {
            lane.index
                .window(bounds.one_pixel.max(bounds.viewport), bounds.right, |s| {
                    if bounds.contains(s) {
                        result.push((row.key.to_string(), s.id.to_string()));
                    }
                });
        });
        result
    }

    #[staticmethod]
    fn zoom(start: i64, duration: i64, ratio: f64, factor: f64, maximum: i64) -> (i64, i64) {
        scene::zoom(start, duration, ratio, factor, maximum)
    }

    #[staticmethod]
    fn coast(velocity: f64, seconds: f64) -> (f64, f64) {
        scene::coast(velocity, seconds)
    }
}

#[pymodule]
fn tb_timeline_canvas(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("API_VERSION", 2)?;
    module.add_class::<Canvas>()
}
