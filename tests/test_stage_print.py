from xml.etree import ElementTree as ET

import pytest

from twobyteasr.caption_design.stage_print import draw


PALETTE = dict(deep='#0a0e37', metal='#32558c', energy='#119ebd', accent='#ffc968', light='#eefaff')


@pytest.mark.parametrize('kind', ['chapeau', 'drop', 'shell', 'tube', 'cassette', 'bolt'])
def test_independent_print_plates(kind):
    samples = set()
    for n in (1, 83, 999):
        for variant in range(4):
            for density in range(1, 5):
                row = dict(kind=kind, seed=n, density=density, variant=variant)
                layers = draw(row, PALETTE)
                assert layers == draw(row, PALETTE)
                assert set(layers) == {'main', 'accent', 'detail'} and all(layers.values())
                svg = ''.join(layers.values())
                samples.add(svg)
                nodes = ET.fromstring('<g>' + svg + '</g>')
                assert len(svg) <= 5100 and len(list(nodes.iter())) <= 91
                assert all(e.tag in {'path', 'circle', 'g'} for e in nodes.iter())
                assert all(token not in svg for token in ['href', 'id=', 'url(', 'script'])
    assert len(samples) >= 16


def test_invalid_print_inputs():
    with pytest.raises(ValueError):
        draw(dict(kind='unknown'), PALETTE)
    with pytest.raises(ValueError):
        draw(dict(kind='tube'), dict(PALETTE, deep='#222222" onload="foo'))
