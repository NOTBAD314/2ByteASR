//! Same-device handoff for the RenderFrameIR v1 integration. The W8 renderer
//! stays an optional consumer, never a Cargo dependency of the player.

/// Source identity is a pair. The W8 producer serializes this pair as its
/// layer_id and must validate the layer order, timestamp and all effects.
pub struct PlaneInput<'a> {
    pub track_id: &'a str,
    pub clip_id: &'a str,
    pub source_us: i64,
    pub lookup_us: i64,
    pub pts_us: i64,
    /// None: host upload. Some(true): GPU copy. Some(false): borrowed slice.
    pub gpu_copy: Option<bool>,
    pub visible: (u32, u32),
    pub coded: (u32, u32),
    pub bt709: bool,
    pub full_range: bool,
    /// Single-layer D2Array views, already narrowed to the correct DXVA slice.
    pub y: &'a wgpu::TextureView,
    pub uv: &'a wgpu::TextureView,
}

pub struct RenderFrame<'a> {
    pub started: std::time::Instant,
    pub device: &'a wgpu::Device,
    pub encoder: &'a mut wgpu::CommandEncoder,
    pub project_epoch: u64,
    pub edit_epoch: u64,
    pub transport_epoch: u64,
    pub frame: i64,
    pub project_us: i64,
    pub size: (u32, u32),
    pub inputs: &'a [PlaneInput<'a>],
}

/// Called on the presentation thread. Encode into the supplied command list.
/// No retained source leases, separate submission, CPU upload or mapping.
/// Return a complete display-referred premultiplied BGRA8/RGBA8 D2 view,
/// or None before encoding if this whole frame must use the local renderer.
/// Captions and selection handles are added by the player after this pass.
pub trait FrameRenderer: Send {
    /// Called on the presentation thread before the first decoder opens.
    fn presenter(&mut self) -> Result<Option<crate::gpu::Presenter>, String> {
        Ok(None)
    }
    fn configure(&mut self, _plan: &crate::edl::Plan) -> Result<(), String> {
        Ok(())
    }
    /// Some means this renderer owns all layers, including black gaps.
    fn canvas(&self) -> Option<(u32, u32)> {
        None
    }
    /// Notify after submission and, for a visible surface, after queue.present.
    fn submitted(&mut self, _window: bool, _elapsed: std::time::Duration) {}
    fn discarded(&mut self) {}
    fn clear(&mut self) {}
    /// Explicit screenshot command only. Recompose the latest clean picture
    /// from GPU-backed inputs; never cache a second full-resolution output.
    fn clean_view(
        &self,
        _encoder: &mut wgpu::CommandEncoder,
    ) -> Result<Option<wgpu::TextureView>, String> {
        Ok(None)
    }
    fn render(&mut self, frame: RenderFrame<'_>) -> Result<Option<wgpu::TextureView>, String>;
}

#[derive(Default)]
pub(crate) struct Stamp<'a> {
    pub started: Option<std::time::Instant>,
    pub generation: Option<&'a std::sync::atomic::AtomicU64>,
    pub project: u64,
    pub edit: u64,
    pub epoch: u64,
    pub frame: i64,
    pub project_us: i64,
    pub sources: Vec<(&'a str, &'a str, i64, i64)>,
}
