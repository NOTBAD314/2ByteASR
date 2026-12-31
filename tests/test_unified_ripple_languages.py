"""A newly created right fragment must not inherit unrelated deleted dialogue."""
import pytest

from tests.test_independent_caption_ripple import fixture
from twobyteasr.projects.studio_project import StudioCue, load_project, save_project
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


@pytest.mark.parametrize("managed", [False, True])
def test_two_removed_translations_are_not_a_merge_into_a_crossing_child(tmp_path,managed):
    p=fixture(words=True)
    p.cues.append(StudioCue("other",10500,11600,"不用",speaker_id="S1"))
    if managed:
        p.cues.extend(StudioCue(f"x{i}",100*i,100*i+80,"前",speaker_id="S1") for i in range(65))
    p.cues.sort(key=lambda row:row.start_ms)
    ensure_independent_captions(p)
    translations={"inside":"First deleted", "other":"Second deleted", "cross":"Original", "before":"Unrelated"}
    p.generation_metadata["translations"]=dict(translations)
    command=ripple_ranges_command(p,[(7100,7400),(10000,12000)])
    assert bool(getattr(command,"caption_roots",None))==managed
    command.redo()
    child=next(c for c in p.cues if c.id.startswith("cross-part-"))
    assert child.text=="44"
    assert not p.generation_metadata["translations"].get(child.id)
    assert p.generation_metadata["translations"]["before"]=="Unrelated"
    assert "inside" not in p.generation_metadata["translations"]
    reopened=load_project(save_project(p,tmp_path/"cut.2byteproj"))
    assert not reopened.generation_metadata["translations"].get(child.id)
    command.undo()
    assert p.generation_metadata["translations"]==translations
