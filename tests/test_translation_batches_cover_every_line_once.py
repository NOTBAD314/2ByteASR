"""送去翻譯的每一批：要翻的字幕恰好各出現一次，不超過上限，旁邊附上該有的前後文，也不附多餘的。"""
import random

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules.subtitle_translation import plan_batches


def project(lengths):
    cues = [StudioCue(f"c{i}", i * 1000, i * 1000 + 900, chr(0x3042 + i % 60) * size, speaker_id="S1")
            for i, size in enumerate(lengths)]
    return SubtitleProject(media=StudioMedia(path="", duration_ms=len(lengths) * 1000 + 1000), cues=cues,
                           speakers=[StudioSpeaker("S1", "Host")])


@pytest.mark.parametrize("seed", range(40))
def test_batches(seed):
    pick = random.Random(seed)
    lengths = [pick.choice((1, 3, 10, 10, 10, 45)) for _ in range(pick.randint(1, 30))]
    subject, names = project(lengths), [f"c{i}" for i in range(len(lengths))]
    wanted = None if seed % 4 == 0 else {name for name in names if pick.random() < .5}
    items, chars, around = pick.randint(1, 6), pick.choice((10, 20, 40)), pick.randint(0, 3)
    known = {name: f"譯{name}" for name in names if pick.random() < .5}
    batches = plan_batches(subject, wanted, max_items=items, max_chars=chars, context_cues=around, known_translations=known)
    asked = [[line.id for line in batch.lines if line.translate] for batch in batches]
    assert [name for group in asked for name in group] == [name for name in names if wanted is None or name in wanted]
    for number, (group, batch) in enumerate(zip(asked, batches)):
        sizes = [lengths[int(name[1:])] for name in group]
        assert len(group) <= items and (len(group) == 1 or sum(sizes) <= chars)
        if number + 1 < len(asked):  # 還放得下就不該另開一批
            following = lengths[int(asked[number + 1][0][1:])]
            assert len(group) == items or sum(sizes) + following > chars
        near = {index for name in group for index in range(int(name[1:]) - around, int(name[1:]) + around + 1)}
        shown = [int(line.id[1:]) for line in batch.lines]
        assert shown == sorted(near & set(range(len(names))))
        for before, line in zip([None, *shown], batch.lines):
            assert line.gap_before == (before is not None and int(line.id[1:]) != before + 1)
            assert line.text == subject.cues[int(line.id[1:])].text
            assert line.translation == ("" if line.translate else known.get(line.id, ""))
