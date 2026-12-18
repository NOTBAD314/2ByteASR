import re
import math
from xml.etree import ElementTree as ET
from twobyteasr.caption_design.voxel_finish import svg


def test_indexed_projection():
    for variant in range(4):
        scene = ET.fromstring(svg(dict(width=1,spread=1,variant=variant,side=1),{}))
        for name in ('actor','companion'):
            node = scene.find(f".//g[@class='ax-{name}']")
            colors={p.get('fill') for p in node.iter('path')}
            assert 3<=len(colors)<=5
            assert all(re.fullmatch('#[0-9A-F]{6}', c) for c in colors)
            assert all('opacity' not in n.attrib for n in node.iter())

        points=list(map(int,re.findall(r'-?\d+',scene.find(".//g[@class='ax-main']/path").get('d'))))
        vertices=list(zip(points[::2],points[1::2]))
        for p,q in zip(vertices,vertices[1:]+vertices[:1]):
            assert abs(math.dist(p,q)-116)<1
