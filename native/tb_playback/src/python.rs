//! Narrow Python surface. No GUI, Python callback or GIL on a media worker.
use crate::gpu::Overlay;
use crate::runtime::Engine;
use pyo3::IntoPyObjectExt;
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList};
use serde_json::Value;

fn value(py: Python<'_>, v: &Value) -> PyResult<Py<PyAny>> {
    match v {
        Value::Null => Ok(py.None()),
        Value::Bool(b) => b.into_py_any(py),
        Value::Number(n) => {
            if let Some(i) = n.as_u64() {
                i.into_py_any(py)
            } else if let Some(i) = n.as_i64() {
                i.into_py_any(py)
            } else {
                n.as_f64().into_py_any(py)
            }
        }
        Value::String(s) => s.into_py_any(py),
        Value::Object(map) => {
            let result = PyDict::new(py);
            for (k, v) in map {
                result.set_item(k, value(py, v)?)?;
            }
            Ok(result.into_any().unbind())
        }
        Value::Array(arr) => {
            let result = PyList::empty(py);
            for v in arr {
                result.append(value(py, v)?)?;
            }
            Ok(result.into_any().unbind())
        }
    }
}

#[pyclass(module = "tb_playback", name = "PlaybackEngine")]
pub struct Session(pub Engine);

#[pymethods]
impl Session {
    #[new]
    #[pyo3(signature=(ffmpeg="ffmpeg"))]
    fn new(ffmpeg: &str) -> PyResult<Self> {
        Engine::new(ffmpeg.into())
            .map(Self)
            .map_err(PyRuntimeError::new_err)
    }
    fn load_plan(&self, py: Python<'_>, edl_json: &str) -> PyResult<u64> {
        py.detach(|| self.0.load_plan(edl_json))
            .map_err(PyValueError::new_err)
    }
    fn hot_swap_plan(&self, py: Python<'_>, edl_json: &str, epoch: u64) -> PyResult<u64> {
        py.detach(|| self.0.hot_swap_plan(edl_json, epoch))
            .map_err(PyValueError::new_err)
    }
    fn play(&self) -> PyResult<u64> {
        self.0.play().map_err(PyRuntimeError::new_err)
    }
    fn begin_edit(&self, py: Python<'_>) -> PyResult<f64> {
        py.detach(|| self.0.begin_edit())
            .map_err(PyRuntimeError::new_err)
    }
    fn cancel_edit(&self) -> PyResult<u64> {
        self.0.cancel_edit().map_err(PyRuntimeError::new_err)
    }
    fn pause(&self) -> PyResult<u64> {
        self.0.pause().map_err(PyRuntimeError::new_err)
    }
    fn set_rate(&self, rate: f64) -> PyResult<u64> {
        self.0.set_rate(rate).map_err(PyValueError::new_err)
    }
    #[pyo3(signature=(ms,scrub_audio=false))]
    fn seek_ms(&self, ms: f64, scrub_audio: bool) -> PyResult<u64> {
        self.0
            .seek_ms(ms, scrub_audio)
            .map_err(PyValueError::new_err)
    }
    fn set_volume(&self, factor: f32) -> PyResult<()> {
        self.0.set_volume(factor).map_err(PyValueError::new_err)
    }
    fn poll_state(&self, py: Python<'_>) -> PyResult<Py<PyAny>> {
        value(py, &self.0.poll_state())
    }
    fn attach_window(&self, hwnd: isize, width: u32, height: u32) -> PyResult<()> {
        // The native widget uses a window-surface destruction event and joins
        // the presenter before returning the HWND to Qt.
        unsafe { self.0.attach(hwnd, width, height) }.map_err(PyRuntimeError::new_err)
    }
    fn resize(&self, width: u32, height: u32) -> PyResult<()> {
        self.0
            .resize(width, height)
            .map_err(PyRuntimeError::new_err)
    }
    #[pyo3(signature=(slot,width,height,bgra,rect=(0.,0.,1.,1.)))]
    fn set_overlay(
        &self,
        slot: i32,
        width: u32,
        height: u32,
        bgra: &[u8],
        rect: (f32, f32, f32, f32),
    ) -> PyResult<()> {
        let valid = width > 0
            && height > 0
            && width.max(height) <= 8192
            && bgra.len() == width as usize * height as usize * 4;
        let (x, y, w, h) = rect;
        if !valid || !(x >= 0. && y >= 0. && w > 0. && h > 0. && x + w <= 1. && y + h <= 1.) {
            return Err(PyValueError::new_err("invalid premultiplied BGRA overlay"));
        }
        self.0
            .overlay(
                slot,
                Some(Overlay {
                    size: (width, height),
                    rect: [x, y, w, h],
                    pixels: bgra.to_vec(),
                }),
            )
            .map_err(PyRuntimeError::new_err)
    }
    fn remove_overlay(&self, slot: i32) -> PyResult<()> {
        self.0.overlay(slot, None).map_err(PyRuntimeError::new_err)
    }
    /// (width, height, tightly packed BGRA bytes), using the presented textures.
    #[pyo3(signature=(video_only=false))]
    fn grab_frame<'a>(
        &self,
        py: Python<'a>,
        video_only: bool,
    ) -> PyResult<(u32, u32, Bound<'a, PyBytes>)> {
        let grab = py
            .detach(|| self.0.grab(video_only))
            .map_err(PyRuntimeError::new_err)?;
        Ok((grab.width, grab.height, PyBytes::new(py, &grab.bgra)))
    }
    fn close(&self, py: Python<'_>) {
        py.detach(|| self.0.close());
    }
}

#[cfg(feature = "python")]
#[pymodule]
fn tb_playback(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Session>()?;
    m.add("API_VERSION", 1)?;
    Ok(())
}
