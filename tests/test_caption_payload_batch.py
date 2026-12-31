from dataclasses import replace

import pytest
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.studio_revisions import RenderCueDTO
from twobyteasr.studio.managed_projection import _Rows, _tree, _same_geometry
from twobyteasr.timeline.caption_interval_tree import CaptionTree


@pytest.mark.parametrize("ordered", [False, True])
@pytest.mark.parametrize("offset", [0, 307])
def test_published_payload_keeps_rank_and_addresses(ordered,offset):
    cues=[RenderCueDTO.capture(StudioCue(f"c{i}",100*i,100*i+80,"文字",speaker_id=f"S{i%2}"))
          for i in range(4096)]
    if not ordered:
        cues.reverse()
    source=CaptionTree.capture(cues)
    if offset:
        source=source.open_gap(10000,offset,())
    rows=_Rows(source,True)
    changed={}
    for n in range(15,1211):
        item=rows[n]
        item["text"]="漢字💡"+str(n)
        changed[item["id"]]=(n,replace(rows.old[n],text=item["text"]))
    new=_tree(rows,changed,set())
    assert new.addresses is source.addresses and new.overrides is source.overrides
    assert len(new)==len(source)
    for i,old in enumerate(rows.old):
        updated=new.get_by_id(old.id)
        assert updated==changed.get(old.id,(None,old))[1]
        assert new.row_number(old.id)==source.row_number(old.id)
        assert source.get_by_id(old.id).text=="文字"
        assert new[i]==updated
    assert new.max_end_ms==source.max_end_ms
    key=rows.old[24].id
    changed[key]=(24,replace(rows.old[24],end_ms=999999))
    assert _same_geometry(rows,changed) is None
    rows.parts[0],rows.parts[1]=rows.parts[1],rows.parts[0]
    changed[key]=(24,rows.old[24])
    assert _same_geometry(rows,changed) is None
