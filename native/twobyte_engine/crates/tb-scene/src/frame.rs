//! Versioned frame envelope. CompScene stays compatible with the old viewport.
//! No project file, decoder state or clock is interpreted by the renderer.
use crate::{CompScene, Content, SceneError};
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const RENDER_FRAME_VERSION: u32 = 1;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Matrix {
    Bt601,
    Bt709,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Range {
    Limited,
    Full,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ChromaLocation {
    Left,
    Center,
    TopLeft,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Transfer {
    Srgb,
    Linear,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ColorSpec {
    pub matrix: Matrix,
    pub range: Range,
    pub chroma_location: ChromaLocation,
    pub transfer: Transfer,
}

impl ColorSpec {
    pub fn from_json(text: &str) -> Result<Self, SceneError> {
        serde_json::from_str(text).map_err(|error| SceneError::Json(error.to_string()))
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum PictureKind {
    Video,
    Caption,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct BasicGrade {
    pub temperature: f32,
    pub tint: f32,
    pub exposure: f32,
    pub contrast: f32,
    pub highlights: f32,
    pub shadows: f32,
    pub whites: f32,
    pub blacks: f32,
    pub vibrance: f32,
    pub saturation: f32,
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Crop {
    /// Fractional left, top, right and bottom positions, before resampling.
    pub bounds: [f32; 4],
    pub feather: f32,
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Transition {
    /// Offset, scale and opacity have already been folded into the scene.
    pub offset: [f32; 2],
    pub scale: [f32; 2],
    pub opacity: f32,
    pub blur: [f32; 2],
    pub zoom_blur: f32,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FrameInput {
    pub layer_id: String,
    pub kind: PictureKind,
    pub source_us: i64,
    pub color: ColorSpec,
    pub crop: Option<Crop>,
    pub grade: BasicGrade,
    pub transition: Transition,
    /// Original records are preserved for capability matching. A renderer
    /// that cannot evaluate one of them must decline the whole frame.
    pub masks: Vec<Value>,
    pub looks: Option<Value>,
    pub deferred: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RenderFrameIR {
    pub version: u32,
    pub scene: CompScene,
    pub color: ColorSpec,
    /// One entry per card in paint order. Texture bytes travel separately.
    pub inputs: Vec<FrameInput>,
}

fn invalid(message: &str) -> SceneError {
    SceneError::Json(format!("render frame: {message}"))
}

impl RenderFrameIR {
    pub fn from_json(text: &str) -> Result<Self, SceneError> {
        let frame: Self = serde_json::from_str(text).map_err(|e| SceneError::Json(e.to_string()))?;
        frame.validate()?;
        Ok(frame)
    }

    pub fn validate(&self) -> Result<(), SceneError> {
        if self.version != RENDER_FRAME_VERSION {
            return Err(SceneError::UnsupportedVersion { found: self.version, supported: RENDER_FRAME_VERSION });
        }
        self.scene.validate()?;
        if !self.scene.background.iter().all(|x| (0.0..=1.0).contains(x)) {
            return Err(invalid("invalid background"));
        }
        let mut inputs = self.inputs.iter();
        for layer in &self.scene.layers {
            let Content::Card(card) = &layer.content else {
                return Err(invalid("unexpected non-picture layer"));
            };
            let input = inputs.next().ok_or_else(|| invalid("missing input"))?;
            if input.layer_id != layer.id || card.texture != layer.id || input.source_us < 0 {
                return Err(invalid("invalid input binding or sample time"));
            }
            if let Some(crop) = input.crop {
                let [l, t, r, b] = crop.bounds;
                if !(0.0..=1.0).contains(&crop.feather)
                    || !crop.bounds.iter().all(|x| (0.0..=1.0).contains(x))
                    || l > r
                    || t > b
                {
                    return Err(invalid("invalid crop"));
                }
            }
            let fx = input.transition;
            if !(0.0..=1.0).contains(&fx.opacity)
                || fx.scale.iter().any(|x| !x.is_finite() || *x <= 0.0)
                || fx.offset.iter().any(|x| !x.is_finite())
                || fx.blur.iter().chain([&fx.zoom_blur]).any(|x| !x.is_finite() || *x < 0.0)
            {
                return Err(invalid("invalid transition"));
            }
            let g = input.grade;
            if !(-6.0..=6.0).contains(&g.exposure)
                || ![
                    g.temperature,
                    g.tint,
                    g.contrast,
                    g.highlights,
                    g.shadows,
                    g.whites,
                    g.blacks,
                    g.vibrance,
                    g.saturation,
                ]
                .iter()
                .all(|v| (-1.0..=1.0).contains(v))
            {
                return Err(invalid("invalid basic grade"));
            }
        }
        if inputs.next().is_some() {
            return Err(invalid("unbound input"));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn frame() -> Value {
        let colors = json!({"matrix":"bt709", "range":"limited", "chroma_location":"left", "transfer":"srgb"});
        json!({
            "version":1, "color":colors,
            "scene":{"ir_version":1, "width":16, "height":9, "layers":[
                {"id":"v1", "content":{"kind":"card","texture":"v1","rect":[0,0,16,9]}}
            ]},
            "inputs":[{"layer_id":"v1","kind":"video","source_us":500, "color":colors,
                "crop":{"bounds":[0.1,0.,1.,1.],"feather":0.2}, "grade":{"exposure":1.5},
                "transition":{"offset":[0.,0.],"scale":[1.,1.],"blur":[0.,0.],"opacity":1.,"zoom_blur":0.},
                "masks":[],"deferred":[]}]
        })
    }

    #[test]
    fn checks_each_binding_and_rejects_future_operators() {
        let good = RenderFrameIR::from_json(&frame().to_string()).unwrap();
        assert_eq!(good.inputs[0].grade.exposure, 1.5);
        assert_eq!(good.color.matrix, Matrix::Bt709);
        for (pointer, replacement) in [
            ("/version", json!(2)),
            ("/inputs", json!([])),
            ("/inputs/0/layer_id", json!("other")),
            ("/scene/layers/0/content/texture", json!("stale")),
            ("/inputs/0/grade", json!({"future":1})),
            ("/inputs/0/crop/feather", json!(1.1)),
            ("/inputs/0/transition/scale", json!([0, 1])),
            ("/color/range", json!("unknown")),
        ] {
            let mut broken = frame();
            *broken.pointer_mut(pointer).unwrap() = replacement;
            assert!(RenderFrameIR::from_json(&broken.to_string()).is_err(), "{pointer}");
        }
    }
}
