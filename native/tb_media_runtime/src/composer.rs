use crate::projection::Projection;
use crate::stamp::*;
use crate::{GpuSession, Role};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tb_caption_fx::{CaptionRenderer, Scene};
use tb_gpu::{GpuContext, Renderer};
use tb_playback::{
    edl::Plan,
    frame_ir::{FrameRenderer, RenderFrame},
    gpu::Presenter,
};

pub(crate) fn us(t: Duration) -> u64 {
    t.as_micros().min(u128::from(u64::MAX)) as u64
}

struct RetainedPlane {
    visible: (u32, u32),
    coded: (u32, u32),
    y: wgpu::TextureView,
    uv: wgpu::TextureView,
}
struct CleanPicture {
    ir: tb_scene::RenderFrameIR,
    planes: Vec<RetainedPlane>,
}
pub struct Composer {
    clean: Option<CleanPicture>,
    ctx: GpuContext,
    pub video: Renderer,
    captions: Option<CaptionRenderer>,
    plan: Option<Projection>,
    pub session: GpuSession,
    pub device_us: u64,
    pub renderer_us: u64,
}
impl Composer {
    pub fn new(role: Role) -> Result<Self, String> {
        let started = Instant::now();
        let session = GpuSession::new(role)?;
        let device_us = us(started.elapsed());
        let renderer_started = Instant::now();
        let ctx = GpuContext::from_shared_device(
            &session.instance,
            &session.adapter,
            &session.device,
            &session.queue,
            session.health.0.clone(),
        )
        .map_err(|e| e.to_string())?;
        let video = Renderer::for_planes(&ctx).map_err(|e| e.to_string())?;
        session.health.check()?;
        Ok(Self {
            ctx,
            video,
            session,
            device_us,
            renderer_us: us(renderer_started.elapsed()),
            captions: None,
            clean: None,
            plan: None,
        })
    }
    pub fn configure(&mut self, plan: &Plan) -> Result<(), String> {
        self.session.health.check()?;
        let fresh = plan
            .runtime_scene
            .as_ref()
            .map(|_| Projection::parse(plan))
            .transpose()?;
        self.session.pool.clear();
        self.clean = None;
        if let (Some(prev), Some(next), Some(renderer)) = (&self.plan, &fresh, &mut self.captions)
            && prev.fonts == next.fonts
            && prev.size == next.size
            && prev.fps == next.fps
            && let Some(wire) = &next.captions
        {
            // The same project may change only the text. Keep its font data,
            // colour atlas and pipelines; never keep a stale layout or time.
            if prev.captions.as_ref() != Some(wire) {
                let scene = Scene::from_json(wire)?;
                if (scene.width, scene.height) != next.size || scene.fps() != next.fps {
                    return Err("captions and video disagree on the project clock or canvas".into());
                }
                renderer.set_scene(scene)?;
            }
            self.plan = fresh;
            return Ok(());
        }
        self.captions = None;
        self.plan = fresh;
        self.ensure_captions()
    }

    fn ensure_captions(&mut self) -> Result<(), String> {
        if self.captions.is_none()
            && let Some(plan) = &self.plan
            && let Some(wire) = &plan.captions
        {
            let scene = Scene::from_json(wire)?;
            if (scene.width, scene.height) != plan.size || scene.fps() != plan.fps {
                return Err("captions and video disagree on the project clock or canvas".into());
            }
            self.captions = Some(CaptionRenderer::from_shared_device(
                scene,
                &plan.fonts,
                &self.session.device,
                &self.session.queue,
            )?);
        }
        Ok(())
    }
    pub fn size(&self) -> Option<(u32, u32)> {
        self.plan.as_ref().map(|p| p.size)
    }

    /// This is the only composition path. The preview caller appends a window
    /// blit, the export caller appends NV12 conversion to this same encoder.
    pub fn record(&mut self, frame: RenderFrame<'_>) -> Result<FrameTrace, String> {
        self.session.health.check()?;
        if frame.device != &self.session.device || self.size() != Some(frame.size) {
            return Err("foreign composition device or size".into());
        }
        self.ensure_captions()?;
        let plan = self.plan.as_ref().ok_or("missing render projection")?;
        let project_time = RationalTime::at(frame.frame, plan.fps)?;
        let t = project_time.micros()?;
        if t.abs_diff(frame.project_us) > 1 {
            return Err("project clock mismatch".into());
        }
        let started = Instant::now();
        let (ir, views, sources) = plan.frame(frame.frame, t, frame.inputs)?;
        let mut stages = StageMicros {
            decode_wait: us(started.duration_since(frame.started)),
            planes: us(started.elapsed()),
            ..Default::default()
        };
        let start = Instant::now();
        let report = self
            .video
            .record_frame(
                &self.ctx,
                &mut self.session.pool,
                &ir,
                &views,
                frame.encoder,
            )
            .map_err(|e| e.to_string())?;
        if !report.missing_textures.is_empty() {
            return Err("incomplete picture".into());
        }
        stages.composite = us(start.elapsed());
        let before = Instant::now();
        let mut captions = vec![];
        let mut glyphs = 0;
        let mut drawn = false;
        if let Some(renderer) = &mut self.captions {
            let time = renderer.scene().frame_time_us(frame.frame as u64)?;
            captions = renderer
                .scene()
                .active_times(time)
                .map(|(id, local_us, cut_phase_us)| CaptionStamp {
                    id: id.to_owned(),
                    local_us,
                    cut_phase_us,
                })
                .collect();
            let view = self
                .video
                .frame_texture()
                .map_err(|e| e.to_string())?
                .create_view(&Default::default());
            let prev = renderer.uploads();
            drawn = renderer.record_overlay(frame.encoder, time, &view)?;
            glyphs = renderer.uploads().saturating_sub(prev);
        }
        self.clean = if drawn && self.session.role == Role::Preview {
            // Keep the source leases only for the visible frame. A "video"
            // screenshot must not contain W12 text, nor cost a copy per tick.
            Some(CleanPicture {
                ir,
                planes: views
                    .iter()
                    .map(|v| RetainedPlane {
                        visible: v.visible,
                        coded: v.coded,
                        y: v.y.clone(),
                        uv: v.uv.clone(),
                    })
                    .collect(),
            })
        } else {
            None
        };
        stages.caption = us(before.elapsed());
        let stamp = FrameStamp {
            project: frame.project_epoch,
            revision: frame.edit_epoch,
            generation: frame.transport_epoch,
            frame: frame.frame,
            project_time,
            sources,
            captions,
        };
        let mut trace = FrameTrace::new(self.session.id, stamp, stages);
        trace.caption_drawn = drawn;
        trace.glyph_uploads = glyphs;
        self.session.health.check()?;
        Ok(trace)
    }

    /// Diagnostic only. Call after submission, never on the streaming path.
    pub fn reference(&mut self) -> Result<Vec<u8>, String> {
        self.video.read(&self.ctx).map_err(|e| e.to_string())
    }
}

#[derive(Default)]
pub struct Preview {
    pub log: Arc<Mutex<TraceLog>>,
    composer: Option<Composer>,
    pending: Option<(Instant, FrameTrace)>,
    origin: Option<Instant>,
}
impl FrameRenderer for Preview {
    fn presenter(&mut self) -> Result<Option<Presenter>, String> {
        let composer = Composer::new(Role::Preview)?;
        let s = &composer.session;
        let gpu = Presenter::from_shared_device(
            &s.instance,
            &s.adapter,
            &s.device,
            &s.queue,
            s.health.0.clone(),
        )?;
        self.composer = Some(composer);
        Ok(Some(gpu))
    }
    fn configure(&mut self, plan: &Plan) -> Result<(), String> {
        self.pending = None;
        self.composer
            .as_mut()
            .ok_or("missing presenter")?
            .configure(plan)
    }
    fn canvas(&self) -> Option<(u32, u32)> {
        self.composer.as_ref().and_then(Composer::size)
    }
    fn render(&mut self, frame: RenderFrame<'_>) -> Result<Option<wgpu::TextureView>, String> {
        if self.canvas().is_none() {
            return Ok(None);
        }
        let c = self.composer.as_mut().ok_or("missing presenter")?;
        let start = frame.started;
        self.pending = Some((start, c.record(frame)?));
        Ok(Some(
            c.video
                .frame_texture()
                .map_err(|e| e.to_string())?
                .create_view(&Default::default()),
        ))
    }
    fn submitted(&mut self, window: bool, elapsed: Duration) {
        if let Some((start, mut trace)) = self.pending.take() {
            let now = Instant::now();
            trace.submitted_at_us =
                us(now.saturating_duration_since(*self.origin.get_or_insert(now)));
            trace.stages_us.submit = us(elapsed);
            trace.stages_us.total = us(start.elapsed());
            trace.presented = window;
            self.log
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .push(trace);
        }
    }
    fn clear(&mut self) {
        if let Some(c) = self.composer.as_mut() {
            c.clean = None;
            c.captions = None;
            c.plan = None;
        }
        self.pending = None;
    }
    fn clean_view(
        &self,
        encoder: &mut wgpu::CommandEncoder,
    ) -> Result<Option<wgpu::TextureView>, String> {
        let Some(c) = self.composer.as_ref() else {
            return Ok(None);
        };
        let Some(pic) = c.clean.as_ref() else {
            return Ok(None);
        };
        let planes: Vec<_> = pic
            .planes
            .iter()
            .zip(&pic.ir.inputs)
            .map(|(p, input)| tb_gpu::yuv::PlaneViews {
                layer_id: &input.layer_id,
                visible: p.visible,
                coded: p.coded,
                y: &p.y,
                uv: &p.uv,
            })
            .collect();
        let mut clean = Renderer::for_planes(&c.ctx).map_err(|e| e.to_string())?;
        clean
            .record_frame(
                &c.ctx,
                &mut tb_gpu::TexturePool::new(0),
                &pic.ir,
                &planes,
                encoder,
            )
            .map_err(|e| e.to_string())?;
        #[cfg(windows)]
        tb_playback::gpu::SharedPlanes::return_to_common(
            encoder,
            pic.planes.iter().map(|p| p.y.texture()),
        );
        Ok(Some(
            clean
                .frame_texture()
                .map_err(|e| e.to_string())?
                .create_view(&Default::default()),
        ))
    }

    fn discarded(&mut self) {
        // Glyph effects are recorded into the unsubmitted command list.
        // Dropping their metadata prevents a later frame sampling an empty tile.
        if self.pending.take().is_some()
            && let Some(c) = self.composer.as_mut()
        {
            c.captions = None;
            c.clean = None;
        }
    }
}
