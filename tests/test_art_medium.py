import pytest
from twobyteasr.caption_design.art_medium import drawing, timing


def test_a_saved_drawing_is_not_a_source_of_arbitrary_html():
    with pytest.raises(ValueError):
        drawing(dict(kind='javascript:'),'pop')


def test_storyboard_measures_real_director_timing():
    plan=dict(storyboard=[dict(build=1230, direction='left'),dict(ignition=.43),dict(pulseMs=1221),dict(resolve=757)])
    out=timing(plan,{})
    assert (out['build'],out['direction'],out['resolve'],out['pulseMs'])==(1230,-1,757,1221)
