use crate::{GpuSession, Role};
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;

/// Open both hardware sessions and check that an export fault is local.
#[pyfunction]
fn probe(py: Python<'_>) -> PyResult<(String, String, u64, u64, bool)> {
    py.detach(|| -> Result<_, String> {
        let p = GpuSession::new(Role::Preview)?;
        let e = GpuSession::new(Role::Export)?;
        let info = p.adapter.get_info();
        let separate = p.device != e.device
            && p.decoder_device().is_some()
            && e.decoder_device().is_some()
            && p.queue != e.queue;
        e.drain()?;
        e.health.fail("probe: simulated export failure");
        p.drain()?;
        Ok((
            info.name,
            format!("{:?}", info.backend),
            p.id,
            e.id,
            separate && e.health.check().is_err(),
        ))
    })
    .map_err(PyRuntimeError::new_err)
}

#[pyclass(module = "tb_media_runtime")]
struct TraceReader(std::sync::Arc<std::sync::Mutex<crate::stamp::TraceLog>>);
#[pymethods]
impl TraceReader {
    fn drain(&self, py: Python<'_>) -> PyResult<String> {
        let batch = self.0.lock().unwrap_or_else(|e| e.into_inner()).take();
        py.detach(|| serde_json::to_string(&batch))
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }
}

#[pyfunction]
fn open_playback(ffmpeg: String) -> PyResult<(tb_playback::python::Session, TraceReader)> {
    let preview = crate::composer::Preview::default();
    let trace = TraceReader(preview.log.clone());
    let engine = tb_playback::runtime::Engine::with_renderer(ffmpeg, Some(Box::new(preview)))
        .map_err(PyRuntimeError::new_err)?;
    Ok((tb_playback::python::Session(engine), trace))
}

#[pyfunction]
fn open_compat(ffmpeg: String) -> PyResult<tb_playback::python::Session> {
    tb_playback::runtime::Engine::new(ffmpeg)
        .map(tb_playback::python::Session)
        .map_err(PyRuntimeError::new_err)
}

#[pymodule]
fn tb_media_runtime(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("API_VERSION", crate::API_VERSION)?;
    m.add_function(wrap_pyfunction!(probe, m)?)?;
    m.add_function(wrap_pyfunction!(open_playback, m)?)?;
    m.add_function(wrap_pyfunction!(open_compat, m)?)?;
    Ok(())
}
