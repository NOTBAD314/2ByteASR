"""The looks among many captions: the same ones as asking every caption, but only touched leaves are asked again."""
import random

from twobyteasr.caption_style import scope_faces
from twobyteasr.caption_style.scope_faces import ScopeFaces, _appearance_inputs
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.studio_revisions import RenderCueDTO
from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost


def test_only_the_leaves_an_edit_made_are_asked_again(monkeypatch):
    rng, asked = random.Random(3), []
    cues = [StudioCue(f'c{i}', i * 1000, i * 1000 + 800, f'{i}', speaker_id=f'S{i % 2}') for i in range(3000)]
    for cue in cues[::50]:
        cue.appearance_override = {'original': {'font_size': rng.choice((40, 60))}}
    tree, faces = CaptionTree.capture(cues), ScopeFaces()
    words = {cue.id: rng.choice(('日本語', 'Test', '', '中文')) for cue in cues}
    monkeypatch.setattr(scope_faces, '_appearance_inputs', lambda *a: asked.append(a) or _appearance_inputs(*a))
    everyone = {cue.id for cue in cues}
    first = None
    for step in range(40):
        rows = list(tree)
        chosen = everyone if step % 3 else {row.id for row in rows if row.speaker_id == 'S0' or rng.random() < .1}
        asked.clear()
        found = list(faces.each(tree, chosen, ('original', 'translation'), words))
        count = len(asked)
        first = first or count
        assert {(language, key) for _, language, key in found if language == 'original'} == {
            ('original', _appearance_inputs(row, 'original', '')) for row in rows if row.id in chosen}
        assert {(row.speaker_id, key[1]) for row, language, key in found if language == 'translation'} == {
            (row.speaker_id, _appearance_inputs(row, 'translation', words[row.id])[4])
            for row in rows if row.id in chosen and words.get(row.id)}
        assert all(row.id in chosen for row, _, _ in found)
        assert not step or count <= 2 * 64 * 2, count
        row = rng.choice(rows)
        cue = StudioCue(row.id, row.start_ms, row.end_ms, row.text, speaker_id=row.speaker_id,
                        appearance_override={'original': {'font_size': rng.choice((40, 60, 70 + step))}})
        tree = tree.replace_row(row.id, (RenderCueDTO.capture(cue),), EditCost())
    assert first >= 2 * 2900
