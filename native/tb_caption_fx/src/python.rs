//! Python owns every returned bytes object. No borrowed memory crosses an
//! async map callback and the GIL is never held while polling the driver.
use crate::{Format, Frame, Renderer, Scene};
use pyo3::{
    exceptions::{PyRuntimeError, PyValueError},
    prelude::*,
    types::PyBytes,
};

#[pyclass(name = "Renderer", module = "tb_caption_fx")]
struct PyRenderer {
    inner: Renderer,
}

fn parse(name: &str) -> PyResult<Format> {
    match name {
        "rgba" => Ok(Format::Rgba),
        "nv12a" => Ok(Format::Nv12Alpha),
        _ => Err(PyValueError::new_err("expected rgba or nv12a")),
    }
}

fn output(py: Python<'_>, frame: Frame) -> PyResult<Bound<'_, PyBytes>> {
    if frame.data.len() == frame.byte_len() {
        return Ok(PyBytes::new(py, &frame.data));
    }
    PyBytes::new_with(py, frame.byte_len(), |out| {
        frame.write_zeroed(out);
        Ok(())
    })
}

#[pymethods]
impl PyRenderer {
    #[new]
    fn new(py: Python<'_>, scene: String, font_sources: Vec<String>) -> PyResult<Self> {
        py.detach(move || Renderer::new(Scene::from_json(&scene)?, &font_sources))
            .map(|inner| Self { inner })
            .map_err(PyValueError::new_err)
    }

    fn set_scene(&mut self, py: Python<'_>, scene: String) -> PyResult<()> {
        py.detach(|| self.inner.set_scene(Scene::from_json(&scene)?))
            .map_err(PyRuntimeError::new_err)
    }

    #[getter]
    fn adapter(&self) -> Option<&str> {
        self.inner.adapter()
    }

    #[getter]
    fn uploads(&self) -> u64 {
        self.inner.uploads()
    }

    #[getter]
    fn queued(&self) -> usize {
        self.inner.queued()
    }

    #[pyo3(signature=(time_us,format="rgba"))]
    fn preview<'py>(
        &mut self,
        py: Python<'py>,
        time_us: i64,
        format: &str,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let format = parse(format)?;
        let frame = py
            .detach(|| self.inner.render(time_us, format))
            .map_err(PyRuntimeError::new_err)?;
        output(py, frame)
    }

    /// Only explicit glyph bounds cross the Qt boundary. The rest is clear.
    fn preview_region<'py>(
        &mut self,
        py: Python<'py>,
        time_us: i64,
    ) -> PyResult<([u32; 4], Bound<'py, PyBytes>)> {
        let frame = py
            .detach(|| self.inner.render(time_us, Format::Rgba))
            .map_err(PyRuntimeError::new_err)?;
        Ok((frame.region, PyBytes::new(py, &frame.data)))
    }

    #[pyo3(signature=(time_us,format="rgba"))]
    fn submit(&mut self, py: Python<'_>, time_us: i64, format: &str) -> PyResult<()> {
        let format = parse(format)?;
        py.detach(|| self.inner.submit(time_us, format))
            .map_err(PyRuntimeError::new_err)
    }

    fn receive<'py>(&mut self, py: Python<'py>) -> PyResult<Bound<'py, PyBytes>> {
        let frame = py
            .detach(|| self.inner.receive())
            .map_err(PyRuntimeError::new_err)?;
        output(py, frame)
    }
}

#[pymodule]
fn tb_caption_fx(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("SCENE_VERSION", 1)?;
    module.add_class::<PyRenderer>()
}
