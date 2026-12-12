//! Splitting the layer stack into runs that are drawn together.
//!
//! Neighbouring 3D layers share one space: they are drawn through the camera
//! and whichever is nearer covers the other, wherever its track is. A 2D layer
//! or an adjustment layer between them ends that: everything below it is
//! finished first, as on the timeline, and the 3D layers above it start a new
//! space of their own. Layers that draw nothing (nulls, cameras, lights,
//! hidden layers) do not interrupt a run.

use crate::ir::{CompScene, Content};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RunKind {
    /// 2D layers, drawn in track order without perspective.
    Flat,
    /// 3D layers sharing one depth-sorted space.
    Space,
}

/// Layers drawn together, as indices into [`CompScene::layers`], bottom first.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RenderRun {
    pub kind: RunKind,
    pub layers: Vec<usize>,
}

impl CompScene {
    /// The runs to draw, bottom first.
    pub fn render_runs(&self) -> Vec<RenderRun> {
        let mut runs: Vec<RenderRun> = Vec::new();
        let mut open = false;
        for (index, layer) in self.layers.iter().enumerate() {
            if !layer.visible {
                continue;
            }
            match &layer.content {
                Content::Adjustment => open = false,
                content if content.draws() => {
                    let kind = if layer.is_3d { RunKind::Space } else { RunKind::Flat };
                    match runs.last_mut() {
                        Some(run) if open && run.kind == kind => run.layers.push(index),
                        _ => runs.push(RenderRun { kind, layers: vec![index] }),
                    }
                    open = true;
                }
                _ => {}
            }
        }
        runs
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir::*;

    fn layer(id: &str, is_3d: bool, content: Content) -> LayerNode {
        LayerNode {
            id: id.into(),
            parent_id: None,
            is_3d,
            visible: true,
            opacity: 1.0,
            blend: BlendMode::Normal,
            transform: TransformNode::default(),
            carry: None,
            content,
        }
    }

    fn card() -> Content {
        Content::Card(CardNode { texture: "t".into(), rect: [0.0, 0.0, 1.0, 1.0], uv: [0.0, 0.0, 1.0, 1.0] })
    }

    fn flat(id: &str) -> LayerNode {
        layer(id, false, card())
    }

    fn deep(id: &str) -> LayerNode {
        layer(id, true, card())
    }

    fn runs(layers: Vec<LayerNode>) -> Vec<(RunKind, Vec<usize>)> {
        CompScene { layers, ..CompScene::new(100, 100) }
            .render_runs()
            .into_iter()
            .map(|run| (run.kind, run.layers))
            .collect()
    }

    #[test]
    fn an_empty_scene_has_no_runs() {
        assert!(runs(vec![]).is_empty());
    }

    #[test]
    fn a_2d_layer_splits_the_3d_layers_around_it() {
        let got = runs(vec![flat("bg"), deep("a"), deep("b"), flat("mid"), deep("c")]);
        assert_eq!(
            got,
            vec![
                (RunKind::Flat, vec![0]),
                (RunKind::Space, vec![1, 2]),
                (RunKind::Flat, vec![3]),
                (RunKind::Space, vec![4]),
            ]
        );
    }

    #[test]
    fn neighbouring_2d_layers_share_a_run() {
        assert_eq!(runs(vec![flat("a"), flat("b"), flat("c")]), vec![(RunKind::Flat, vec![0, 1, 2])]);
    }

    #[test]
    fn layers_that_draw_nothing_do_not_split_a_3d_run() {
        let got = runs(vec![
            deep("a"),
            layer("null", true, Content::Null),
            layer("null2d", false, Content::Null),
            layer("cam", true, Content::Camera(CameraNode::default())),
            layer("light", true, Content::Light(LightNode::default())),
            deep("b"),
        ]);
        assert_eq!(got, vec![(RunKind::Space, vec![0, 5])]);
    }

    #[test]
    fn a_hidden_2d_layer_does_not_split_a_3d_run() {
        let mut hidden = flat("hidden");
        hidden.visible = false;
        assert_eq!(runs(vec![deep("a"), hidden, deep("b")]), vec![(RunKind::Space, vec![0, 2])]);
    }

    #[test]
    fn an_adjustment_layer_splits_a_3d_run_and_a_hidden_one_does_not() {
        let adjustment = layer("adj", false, Content::Adjustment);
        assert_eq!(
            runs(vec![deep("a"), adjustment.clone(), deep("b")]),
            vec![(RunKind::Space, vec![0]), (RunKind::Space, vec![2])]
        );
        let mut hidden = adjustment;
        hidden.visible = false;
        assert_eq!(runs(vec![deep("a"), hidden, deep("b")]), vec![(RunKind::Space, vec![0, 2])]);
    }

    #[test]
    fn an_adjustment_layer_also_splits_2d_layers() {
        // Flat layers are drawn in order either way, but an effect applied by the
        // adjustment layer must see only what is below it.
        let adjustment = layer("adj", false, Content::Adjustment);
        assert_eq!(
            runs(vec![flat("a"), adjustment, flat("b")]),
            vec![(RunKind::Flat, vec![0]), (RunKind::Flat, vec![2])]
        );
    }

    #[test]
    fn content_the_engine_cannot_draw_yet_is_left_out() {
        let got = runs(vec![
            deep("a"),
            layer("model", true, Content::Model3d(Model3DNode::default())),
            layer("text", true, Content::ExtrudedText(ExtrudedTextNode::default())),
            deep("b"),
        ]);
        assert_eq!(got, vec![(RunKind::Space, vec![0, 3])]);
    }
}
