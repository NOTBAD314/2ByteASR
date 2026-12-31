"""Locked whole lanes cannot be moved, muted or rewritten to make nesting fit."""
import pytest
from tests.test_a_nest_keeps_every_sound import film, heard, lanes, everything
from tests.test_the_sound_of_a_nest_follows_its_picture import drawn
from twobyteasr.timeline import nested_sequences as nests, nest_sound


def test_never_change_a_locked_sound_or_its_identity():
    p = film()
    for t in lanes(p):
        t.locked = True
    before = everything(p)
    played = heard(p)
    ids = [(t.id, c.id) for t in lanes(p) for c in t.clips]
    command, _ = nests.nest_command(p, ["cx"], render=drawn)
    command.redo()
    assert ids == [(t.id, c.id) for t in lanes(p) for c in t.clips]
    assert all(t.locked for t in lanes(p)) and heard(p) == played
    command.undo()
    assert everything(p) == before
    command.redo()
    assert heard(p) == played


@pytest.mark.parametrize("changed", ["volume", "timeline", "id", "unlocked", "stream", "muted"])
def test_any_locked_change_is_refused(changed):
    p = film()
    for lane in lanes(p):
        lane.locked = True
    before = everything(p)
    w = nests._working(p)
    nest_sound.stay(w, {"cx"})
    t = lanes(w)[0]
    c = t.clips[0]
    if changed == "volume":
        c.gain_db += 0.25
    elif changed == "timeline":
        c.timeline_in_ms += 1
    elif changed == "id":
        c.id += "-clone"
    elif changed == "unlocked":
        t.locked = False
    elif changed == "stream":
        c.stream_index += 1
    else:
        t.muted = not t.muted
    with pytest.raises(ValueError, match="锁定"):
        nest_sound.verify_locked(p, w, {"cx"})
    assert everything(p) == before
