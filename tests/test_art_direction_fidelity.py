"""ArtDirection → VisualDesignGraph fidelity: prose must materialize.

用户点名的齿轮、金属感、多层描边必须真实出现在 graph 里；风格名或题材名本身
不指定任何固定家族、图形或颜色。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from twobyteasr.caption_design.art_direction import (
    ART_DIRECTION_TEMPLATES,
    fallback_art_directions,
    validate_graph_for_direction,
    validate_graph_matches_instruction,
)
from twobyteasr.caption_design.visual_design_graph import (
    clean_subtitle_graph,
    comic_burst_graph,
    glitch_graph,
    industrial_brass_hud_graph,
    steam_gauge_graph,
    victorian_mechanical_graph,
)


def _steampunk_triple():
    return fallback_art_directions("蒸汽朋克风格")


def _steampunk_graphs():
    return [
        industrial_brass_hud_graph(),
        victorian_mechanical_graph(),
        steam_gauge_graph(),
    ]


def test_steampunk_instruction_routes_to_steampunk_family_triple():
    directions = fallback_art_directions("蒸汽朋克风格")
    assert tuple(item.primary_family for item in directions) == (
        "INDUSTRIAL_BRASS_HUD",
        "VICTORIAN_MECHANICAL",
        "STEAM_GAUGE_TYPO",
    )


@pytest.mark.parametrize("name", ["蒸汽朋克风格", "赛博朋克", "漫画感", "复古街机", "游戏直播", "手绘水彩绘本"])
def test_a_style_name_asks_for_no_fixed_family(name):
    for graph in (clean_subtitle_graph(), comic_burst_graph(), glitch_graph()):
        validate_graph_matches_instruction(name, None, graph)


def test_steampunk_golden_triple_passes_the_fidelity_gate():
    directions = _steampunk_triple()
    graphs = _steampunk_graphs()
    for direction, graph in zip(directions, graphs):
        validate_graph_for_direction(graph, direction)
        validate_graph_matches_instruction("蒸汽朋克风格", direction, graph)


def test_user_typed_primitive_required_per_graph():
    instruction = "蒸汽朋克风格，一定要有齿轮"
    graphs = _steampunk_graphs()
    directions = _steampunk_triple()
    # Industrial Brass HUD has rivets/gauge/pipes but no gears: the user's
    # explicit word is binding on every variant.
    with pytest.raises(ValueError, match="GEARS"):
        for direction, graph in zip(directions, graphs):
            validate_graph_matches_instruction(instruction, direction, graph)


def test_declared_multilayer_outline_requires_two_strokes():
    graph = industrial_brass_hud_graph()
    direction = _steampunk_triple()[0]
    graph.text_layer.strokes = graph.text_layer.strokes[:1]
    with pytest.raises(ValueError, match="multi-layer outline"):
        validate_graph_matches_instruction(
            "brass multilayer outline steampunk", direction, graph
        )


def test_metallic_request_requires_metallic_evidence():
    graph = industrial_brass_hud_graph()
    graph.text_layer.fill = {"type": "solid", "color": "#FFFFFFFF"}
    graph.text_layer.strokes = []
    direction = _steampunk_triple()[0]
    with pytest.raises(ValueError, match="metallic"):
        validate_graph_matches_instruction("金属感 steampunk", direction, graph)


def test_steampunk_templates_declare_the_new_primitives():
    for family_id in ("INDUSTRIAL_BRASS_HUD", "VICTORIAN_MECHANICAL", "STEAM_GAUGE_TYPO"):
        template = ART_DIRECTION_TEMPLATES[family_id]
        assert "MECHANICAL_PLATE" in template.panel_vocabulary or "LOWER_THIRD" in template.panel_vocabulary
        assert set(template.allowed_layers) & {"GEARS", "RIVETS", "GAUGE", "PIPES", "STEAM"}
