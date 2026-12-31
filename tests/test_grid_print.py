import xml.etree.ElementTree as ET

import pytest

from twobyteasr.caption_design.grid_print import draw

COLORS = dict(deep='#081625', metal='#61869B', light='#E9FFFB',
              energy='#33EDAB', accent='#FBE343')


@pytest.mark.parametrize('kind', ['flask','wand','rune','cube','pick','ore','steps','spark'])
def test_grid_layers(kind):
    variants = set()
    for variant in range(4):
        for density in range(1,5):
            row = dict(kind=kind, variant=variant, density=density, seed=999)
            result = draw(row, COLORS)
            assert draw(row, COLORS) == result
            assert set(result) == {'main','detail','accent'} and all(result.values())
            html = ''.join(result.values())
            assert len(html) <= 5100
            tree = ET.fromstring('<svg>'+html+'</svg>')
            assert len(tree) <= 90
            assert all(node.tag=='path' and set(node.attrib)=={'fill','d'} for node in tree)
            variants.add(html)
    assert len(variants) >= 4


def test_bad_inputs():
    for delta in [dict(kind='unknown'),dict(seed=-1),dict(variant=4),dict(density=True)]:
        with pytest.raises(ValueError):
            draw(dict({'kind':'ore'},**delta), COLORS)
    with pytest.raises(ValueError):
        draw(dict(kind='cube'), dict(COLORS,light='url(abc)'))
