//! Compiled on the host from Studio's existing W8 evaluators. Each clip uses
//! one key for a constant pose, additional keys only at changed output frames.
use crate::stamp::{Alpha, ColorDescriptor, SourceStamp, ZeroCopy};
use serde::Deserialize;
use std::collections::HashMap;
use tb_gpu::yuv::PlaneViews;
use tb_playback::{edl::Plan, frame_ir::PlaneInput};
use tb_scene::{ChromaLocation, ColorPipeline, CompScene, FrameInput, LayerNode, RenderFrameIR};

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
struct Key {
    at: i64,
    layer: LayerNode,
    input: FrameInput,
}
#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
struct Clip {
    track_id: String,
    clip_id: String,
    keys: Vec<Key>,
}
#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
struct Wire {
    version: u32,
    width: u32,
    height: u32,
    fps: [u32; 2],
    clips: Vec<Clip>,
    captions: Option<String>,
    #[serde(default)]
    fonts: Vec<String>,
}
pub struct Projection {
    pub size: (u32, u32),
    pub fps: [u32; 2],
    clips: HashMap<String, Vec<Key>>,
    pub captions: Option<String>,
    pub fonts: Vec<String>,
}
impl Projection {
    pub fn parse(plan: &Plan) -> Result<Self, String> {
        let text = plan
            .runtime_scene
            .as_deref()
            .ok_or("missing media projection")?;
        if text.len() > 128 << 20 {
            return Err("media projection is too large".into());
        }
        let wire: Wire =
            serde_json::from_str(text).map_err(|e| format!("media projection: {e}"))?;
        if wire.version != 1
            || wire.fps != plan.fps
            || wire.width == 0
            || wire.height == 0
            || wire.width.max(wire.height) > 8192
            || wire.clips.len() != plan.video.len()
        {
            return Err("incompatible projection dimensions, clock or clip count".into());
        }
        let mut clips = HashMap::new();
        for clip in wire.clips {
            let id =
                serde_json::to_string(&[clip.track_id, clip.clip_id]).map_err(|e| e.to_string())?;
            if clip.keys.is_empty()
                || clip.keys[0].at < 0
                || clip.keys.windows(2).any(|k| k[0].at >= k[1].at)
                || clip.keys.iter().any(|k| {
                    k.layer.id != id
                        || k.input.layer_id != id
                        || !k.input.deferred.is_empty()
                        || k.input.looks.is_some()
                        || !k.input.masks.is_empty()
                        || k.input.kind != tb_scene::PictureKind::Video
                        || k.input.color.transfer != tb_scene::Transfer::Srgb
                })
                || clips.insert(id, clip.keys).is_some()
            {
                return Err("ambiguous or unsupported media layer".into());
            }
        }
        for clip in &plan.video {
            let id =
                serde_json::to_string(&[&clip.track_id, &clip.id]).map_err(|e| e.to_string())?;
            if clip.style.protected
                || !clip.style.covers.is_empty()
                || clips.get(&id).is_none_or(|keys| keys[0].at > clip.first)
            {
                return Err(format!("unmatched or protected clip {id}"));
            }
        }
        Ok(Self {
            size: (wire.width, wire.height),
            fps: wire.fps,
            clips,
            captions: wire.captions,
            fonts: wire.fonts,
        })
    }

    pub fn frame<'a>(
        &'a self,
        index: i64,
        time_us: i64,
        sources: &[PlaneInput<'a>],
    ) -> Result<(RenderFrameIR, Vec<PlaneViews<'a>>, Vec<SourceStamp>), String> {
        let mut scene = CompScene {
            ir_version: tb_scene::IR_VERSION,
            width: self.size.0,
            height: self.size.1,
            time_seconds: time_us as f64 / 1e6,
            background: [0., 0., 0., 1.],
            color: ColorPipeline::Srgb8,
            layers: Vec::with_capacity(sources.len()),
            active_camera: None,
            view: None,
            depth_occlusion: None,
            camera_track: None,
        };
        let mut inputs = Vec::with_capacity(sources.len());
        let mut views = Vec::with_capacity(sources.len());
        let mut stamps = Vec::with_capacity(sources.len());
        for source in sources {
            let id = serde_json::to_string(&[source.track_id, source.clip_id])
                .map_err(|e| e.to_string())?;
            let keys = self
                .clips
                .get(&id)
                .ok_or_else(|| format!("unexpected video layer {id}"))?;
            let key = &keys[keys
                .partition_point(|key| key.at <= index)
                .checked_sub(1)
                .ok_or("before first transform")?];
            let mut input = key.input.clone();
            let color = ColorDescriptor::sdr(
                source.bt709,
                source.full_range,
                input.color.chroma_location,
                Alpha::Opaque,
            );
            input.color = color.spec;
            input.source_us = source.source_us;
            let level = match source.gpu_copy {
                Some(true) => ZeroCopy::Z1,
                Some(false) => ZeroCopy::Z2,
                None => return Err("CPU plane upload rejected by shared compositor".into()),
            };
            stamps.push(SourceStamp {
                track: source.track_id.to_owned(),
                clip: source.clip_id.to_owned(),
                request_us: source.source_us,
                lookup_us: source.lookup_us,
                pts_us: source.pts_us,
                color,
                level,
            });
            views.push(PlaneViews {
                layer_id: &key.input.layer_id,
                visible: source.visible,
                coded: source.coded,
                y: source.y,
                uv: source.uv,
            });
            scene.layers.push(key.layer.clone());
            inputs.push(input);
        }
        let color =
            ColorDescriptor::sdr(true, false, ChromaLocation::Center, Alpha::Premultiplied).spec;
        let ir = RenderFrameIR {
            version: tb_scene::RENDER_FRAME_VERSION,
            scene,
            color,
            inputs,
        };
        Ok((ir, views, stamps))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn projections_are_bound_to_the_plan_clock_and_layers() {
        let mut plan = Plan::parse(r#"{"duration_ms":1200,"fps":[60,1]}"#).unwrap();
        let s = r#"{"version":1,"fps":[60,1],"width":3840,"height":2160,"clips":[]}"#;
        plan.runtime_scene = Some(s.into());
        let scene = Projection::parse(&plan).unwrap();
        let (frame, views, sources) = scene.frame(8, 133333, &[]).unwrap();
        frame.validate().unwrap();
        assert_eq!(frame.scene.background, [0., 0., 0., 1.]);
        assert!(views.is_empty() && sources.is_empty());
        plan.runtime_scene = Some(s.replace("60,1", "30,1"));
        assert!(Projection::parse(&plan).is_err());
        plan.runtime_scene = Some(s.replace("3840", "0"));
        assert!(Projection::parse(&plan).is_err());
    }
}
