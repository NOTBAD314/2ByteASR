"""The newest version with one deliberate fault in its save. The laboratory has to notice every one of them.

An adapter as ``pmlab.sources`` describes it: it takes the place of ``driver.py`` for one source. PMLAB_SABOTAGE names
the fault."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pmlab"))
import driver  # noqa: E402 - reads sys.argv: the tree and the sandbox

_load = driver.load


def _translation(p): p.generation_metadata["translations"].popitem()
def _time(p): p.cues[1].start_ms += 1
def _text(p): p.cues[0].text = p.cues[0].text.rstrip("。！")
def _order(p): p.cues.reverse()
def _speaker(p): p.speakers[0].name = "S01"
def _style(p): p.styles[0].font_size += .5
def _float(p): p.video_tracks[-1].clips[0].transform.position_x = round(p.video_tracks[-1].clips[0].transform.position_x, 4)
def _gain(p): p.audio_tracks[0].clips[0].gain_db = 0.0
def _path(p): p.media_pool[0].canonical_source = p.media_pool[0].canonical_source.replace("\\", "/")
def _asset(p): p.media_pool[0].display_name = "wrong name"
def _evidence(p): p.asr_evidence.pop(next(iter(p.asr_evidence)))
def _history(p): p.edit_history.pop()
def _state(p): p.studio_state.pop("clip_transitions")
def _word(p): next(iter(p.asr_evidence.values()))["words"][0]["end_ms"] += 1


FAULTS = {name[1:]: value for name, value in list(globals().items()) if name.startswith("_") and callable(value)
          and name not in ("_load",) and not name.startswith("__")}


def load(path, depth="window"):
    project = _load(path, depth)
    FAULTS[os.environ["PMLAB_SABOTAGE"]](project)
    return project


driver.load = load
if __name__ == "__main__":
    driver.main()
