//! Paint layers for Python (crate `tb-paint`, 2026-12-11, M3): registering brushes and strokes,
//! drawing a frame, and the stroke being drawn. No graphics card needed.
//!
//! Whatever cannot be drawn is a `ValueError` naming the field; `EngineError` is a bug in here. All
//! calls may come from any thread and share one set of registered strokes and painted tiles.

use std::sync::{LazyLock, Mutex, PoisonError};

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyTuple};
use tb_paint::{Error, Layout, Painter, PenEvent, Rect, Session};

use super::{ShapeFrame, failure, panic_reason};

static PAINTER: LazyLock<Painter> = LazyLock::new(Painter::default);

type Box4 = (i32, i32, i32, i32);

/// Runs `work` without the interpreter lock; a panic becomes an EngineError.
fn run<T: Send>(py: Python<'_>, work: impl FnOnce() -> Result<T, Error> + Send) -> PyResult<T> {
    finished(py.detach(|| std::panic::catch_unwind(std::panic::AssertUnwindSafe(work))))
}

fn finished<T>(outcome: std::thread::Result<Result<T, Error>>) -> PyResult<T> {
    match outcome {
        Ok(Ok(value)) => Ok(value),
        Ok(Err(error)) => Err(PyValueError::new_err(error.to_string())),
        Err(payload) => Err(failure(format!("the paint renderer failed internally: {}", panic_reason(payload)))),
    }
}

fn layout_named(name: &str) -> PyResult<Layout> {
    Layout::from_name(name)
        .ok_or_else(|| PyValueError::new_err(format!("layout must be one of {}, not {name:?}", Layout::NAMES.join(", "))))
}

/// Sizes come as i64 so that a negative one is a ValueError like any other bad size.
fn size(width: i64, height: i64) -> PyResult<(u32, u32)> {
    match (u32::try_from(width), u32::try_from(height)) {
        (Ok(width), Ok(height)) => Ok((width, height)),
        _ => Err(PyValueError::new_err(format!(
            "invalid output size: {width}x{height}: width and height must be from 1 to {}",
            tb_paint::MAX_SIDE
        ))),
    }
}

fn as_box(rect: Option<Rect>) -> Option<Box4> {
    rect.map(|rect| (rect.x0, rect.y0, rect.x1 - rect.x0, rect.y1 - rect.y0))
}

/// Registers a MyPaint brush (the text of a .myb file) under `key`. Returns JSON: "size", the
/// brush's own diameter in pixels, "ignored", the settings it has that are not painted, and "smudge",
/// whether it takes colour up from the layer. A key that is taken keeps its brush.
#[pyfunction]
fn register_brush(py: Python<'_>, key: &str, myb: &str) -> PyResult<String> {
    run(py, || PAINTER.register_brush(key, myb))
}

#[pyfunction]
fn brush_registered(key: &str) -> bool {
    PAINTER.has_brush(key)
}

/// Registers a stroke (JSON, see `tb_paint`) under `key`. Returns JSON: "duration_ms", "length"
/// (pixels), "bounds" [x0, y0, x1, y1] and "dabs". A key that is taken keeps its stroke.
#[pyfunction]
fn register_stroke(py: Python<'_>, key: &str, stroke_json: &str) -> PyResult<String> {
    run(py, || PAINTER.register_stroke(key, stroke_json))
}

#[pyfunction]
fn stroke_registered(key: &str) -> bool {
    PAINTER.has_stroke(key)
}

/// Registers a picture clone stamps copy from under `key`: width * height * 4 bytes, B, G, R, A with
/// straight alpha (anything with the buffer protocol). A key that is taken keeps its picture.
#[pyfunction]
fn register_picture(py: Python<'_>, key: &str, width: i64, height: i64, pixels: &Bound<'_, PyAny>) -> PyResult<()> {
    let (width, height) = size(width, height)?;
    let pixels = PyBuffer::<u8>::get(pixels)?.to_vec(py)?;
    run(py, || PAINTER.register_picture(key, width, height, pixels))
}

#[pyfunction]
fn picture_registered(key: &str) -> bool {
    PAINTER.has_picture(key)
}

/// Forgets registered pictures: those named, or all. Returns how many there were.
#[pyfunction]
#[pyo3(signature = (keys=None))]
fn forget_pictures(keys: Option<Vec<String>>) -> usize {
    PAINTER.forget_pictures(keys.as_deref())
}

/// Draws one moment of a paint layer (a frame naming registered strokes, see `tb_paint`) into a new
/// ShapeFrame. The layer is painted at its own size and then scaled to width x height.
///
/// layout: "bgra_straight", "rgba_premul" or "bgra_premul".
#[pyfunction]
#[pyo3(signature = (frame_json, width, height, layout="bgra_straight"))]
fn render_paint(py: Python<'_>, frame_json: &str, width: i64, height: i64, layout: &str) -> PyResult<ShapeFrame> {
    let (layout, (width, height)) = (layout_named(layout)?, size(width, height)?);
    let data = run(py, || PAINTER.render(frame_json, width, height, layout))?;
    Ok(ShapeFrame { data, width, height, layout: layout.name() })
}

/// Draws neighbouring drawings, each faded and tinted, for the editor's onion skin. Never part of a
/// layer's own picture: `render_paint` refuses a frame with skins in it.
#[pyfunction]
#[pyo3(signature = (onion_json, width, height, layout="bgra_premul"))]
fn render_onion(py: Python<'_>, onion_json: &str, width: i64, height: i64, layout: &str) -> PyResult<ShapeFrame> {
    let (layout, (width, height)) = (layout_named(layout)?, size(width, height)?);
    let data = run(py, || PAINTER.render_onion(onion_json, width, height, layout))?;
    Ok(ShapeFrame { data, width, height, layout: layout.name() })
}

/// Starts drawing a stroke over a layer. stroke_json is a stroke without "samples", record_json says
/// how pen events become samples, base_json is the frame underneath. Returns a PaintSession that
/// holds the layer's whole picture at the layer's own size. A clone stamp needs `source`, the key of
/// the picture it copies from.
#[pyfunction]
#[pyo3(signature = (stroke_json, record_json, base_json, layout="bgra_premul", source=None))]
fn begin_stroke(
    py: Python<'_>,
    stroke_json: &str,
    record_json: &str,
    base_json: &str,
    layout: &str,
    source: Option<&str>,
) -> PyResult<PaintSession> {
    let layout = layout_named(layout)?;
    let session = run(py, || PAINTER.begin(stroke_json, record_json, base_json, source, layout))?;
    Ok(PaintSession {
        address: session.pixels().as_ptr() as usize,
        length: session.pixels().len(),
        width: session.width(),
        height: session.height(),
        layout: layout.name(),
        state: Mutex::new((session, false)),
    })
}

/// Forgets registered strokes: those named, or all. Frames that name one afterwards are refused
/// until it is registered again. Returns how many there were.
#[pyfunction]
#[pyo3(signature = (keys=None))]
fn forget_strokes(keys: Option<Vec<String>>) -> usize {
    PAINTER.forget(keys.as_deref())
}

/// How many bytes painted tiles may take in memory (0 keeps none). Drops those kept so far.
#[pyfunction]
fn set_paint_budget(budget_bytes: usize) {
    PAINTER.set_budget(budget_bytes);
}

/// What is registered and kept: brushes, strokes, tiles, tile_bytes, budget_bytes, plan_bytes, hits,
/// misses, pictures, picture_bytes.
#[pyfunction]
fn paint_stats(py: Python<'_>) -> PyResult<Bound<'_, PyDict>> {
    let stats = PAINTER.stats();
    let dict = PyDict::new(py);
    dict.set_item("brushes", stats.brushes)?;
    dict.set_item("strokes", stats.strokes)?;
    dict.set_item("tiles", stats.tiles)?;
    dict.set_item("tile_bytes", stats.tile_bytes)?;
    dict.set_item("budget_bytes", stats.budget_bytes)?;
    dict.set_item("plan_bytes", stats.plan_bytes)?;
    dict.set_item("hits", stats.hits)?;
    dict.set_item("misses", stats.misses)?;
    dict.set_item("pictures", stats.pictures)?;
    dict.set_item("picture_bytes", stats.picture_bytes)?;
    Ok(dict)
}

/// A stroke being drawn, over the layer's picture: `width * height * 4` bytes, read without a copy
/// through the buffer protocol (`QImage(session, width, height, stride, format)`).
///
/// The address never changes and the bytes do, only during `add` and `finish`. Look at them from the
/// thread that calls those.
#[pyclass(module = "twobyte_gpu", frozen)]
struct PaintSession {
    /// The session and whether the stroke is finished.
    state: Mutex<(Session, bool)>,
    address: usize,
    length: usize,
    #[pyo3(get)]
    width: u32,
    #[pyo3(get)]
    height: u32,
    #[pyo3(get)]
    layout: &'static str,
}

#[pymethods]
impl PaintSession {
    unsafe fn __getbuffer__(slf: Bound<'_, Self>, view: *mut pyo3::ffi::Py_buffer, flags: std::ffi::c_int) -> PyResult<()> {
        if view.is_null() {
            return Err(pyo3::exceptions::PyBufferError::new_err("the buffer view is null"));
        }
        // SAFETY: `view` is the caller's buffer struct. PyBuffer_FillInfo stores a new reference to
        // this object in it, so the session's pixels live as long as the view, and they are never
        // moved or resized after `begin_stroke`. They change only in `add` and `finish`, which hold
        // the interpreter lock throughout, so no Python code reads them meanwhile. The view is
        // read-only; PyBuffer_FillInfo refuses a writable request itself.
        let status = unsafe {
            pyo3::ffi::PyBuffer_FillInfo(
                view,
                slf.as_ptr(),
                slf.get().address as *mut std::ffi::c_void,
                slf.get().length as pyo3::ffi::Py_ssize_t,
                1,
                flags,
            )
        };
        if status != 0 {
            return Err(PyErr::fetch(slf.py()));
        }
        Ok(())
    }

    /// Bytes per row: always width * 4.
    #[getter]
    fn stride(&self) -> u32 {
        self.width * 4
    }

    fn __len__(&self) -> usize {
        self.length
    }

    /// Takes pen events, each (x, y, pressure 0..1, tilt_x, tilt_y, rotation in degrees, time in ms),
    /// positions in layer pixels. Returns the changed box (x, y, width, height), or None when no pixel
    /// can have changed.
    ///
    /// Keeps the interpreter lock: giving it up and waiting for it again would cost a pen more than
    /// the drawing does.
    fn add(&self, samples: Vec<[f64; 7]>) -> PyResult<Option<Box4>> {
        let mut state = self.state.lock().unwrap_or_else(PoisonError::into_inner);
        if state.1 {
            return Err(PyValueError::new_err("the stroke is finished"));
        }
        let events: Vec<PenEvent> = samples
            .into_iter()
            .map(|[x, y, pressure, tilt_x, tilt_y, rotation, time_ms]| PenEvent { x, y, pressure, tilt_x, tilt_y, rotation, time_ms })
            .collect();
        let drawn = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| state.0.add(&events)));
        finished(drawn).map(as_box)
    }

    /// The pen was lifted. Returns (the last changed box or None, the samples as JSON): the samples
    /// go into the stroke that is stored.
    fn finish(&self) -> PyResult<(Option<Box4>, String)> {
        let mut state = self.state.lock().unwrap_or_else(PoisonError::into_inner);
        state.1 = true;
        let drawn = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let rect = state.0.finish();
            Ok((as_box(rect), state.0.samples()))
        }));
        finished(drawn)
    }

    fn __repr__(&self) -> String {
        format!("<PaintSession {}x{} {}>", self.width, self.height, self.layout)
    }
}

/// Adds all of the above to the module. One without PAINT_VERSION cannot draw paint layers, one
/// without PAINT_FEATURES has neither smudging brushes nor clone stamps.
pub(crate) fn add_to(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("PAINT_VERSION", tb_paint::VERSION)?;
    module.add("PAINT_FEATURES", PyTuple::new(module.py(), tb_paint::FEATURES)?)?;
    module.add_class::<PaintSession>()?;
    module.add_function(wrap_pyfunction!(register_brush, module)?)?;
    module.add_function(wrap_pyfunction!(brush_registered, module)?)?;
    module.add_function(wrap_pyfunction!(register_stroke, module)?)?;
    module.add_function(wrap_pyfunction!(stroke_registered, module)?)?;
    module.add_function(wrap_pyfunction!(register_picture, module)?)?;
    module.add_function(wrap_pyfunction!(picture_registered, module)?)?;
    module.add_function(wrap_pyfunction!(forget_pictures, module)?)?;
    module.add_function(wrap_pyfunction!(render_paint, module)?)?;
    module.add_function(wrap_pyfunction!(render_onion, module)?)?;
    module.add_function(wrap_pyfunction!(begin_stroke, module)?)?;
    module.add_function(wrap_pyfunction!(forget_strokes, module)?)?;
    module.add_function(wrap_pyfunction!(set_paint_budget, module)?)?;
    module.add_function(wrap_pyfunction!(paint_stats, module)?)?;
    Ok(())
}
