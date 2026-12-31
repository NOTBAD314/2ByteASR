"""Studio's ASS event clock includes any lead between the header and the cue."""
import re
from copy import deepcopy

import pytest
from PySide6.QtWidgets import QApplication
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules import karaoke_timing as kt


def _clock(stamp):
    h, m, s = stamp.split(':')
    return (3600*int(h)+60*int(m))*1000+round(1000*float(s))


def _cue(key, text, start, marks):
    duration = marks[-1]+1
    timing = kt.make_timing(text, duration, 'char', [(i, i+1) for i in range(len(text))], marks, 'manual')
    return StudioCue(key, start, start+duration, text, transform={kt.KEY: timing})


@pytest.mark.parametrize('tag', ['k', 'kf', 'ko'])
def test_authored_boundaries_are_relative_to_the_actual_event(tmp_path, tag):
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(StudioMedia(str(tmp_path/'synthetic.mkv'), duration_ms=12000,
                                   width=320, height=180), cues=[
        _cue('c2', '桃花', 4205, [1,177,515]),
        _cue('c6', '桃燈', 4205, [1,177,805]),
        _cue('c3', '桃林', 6206, [1,177,514]),
        _cue('dense', '連續字', 7010, [5,15,25,199]),
        _cue('lead', '開頭', 8068, [93,251,507]),
    ])
    p.validate()
    p.media_pool[0].video_metadata.update(fps=25)
    before = deepcopy([c.transform for c in p.cues])
    options = SubtitleExportOptions(frozenset({'ass','srt'}), karaoke_tag=tag)
    export_subtitle_artifacts(p, tmp_path, 'timed', options)
    body = (tmp_path/'timed.ass').read_text('utf-8-sig')
    selected = None
    found = {}
    for line in body.splitlines():
        if line.startswith('; CollisionCue='):
            selected = line.split('=',1)[1]
        elif line.startswith('Dialogue:'):
            fields = line.split(',',9)
            parts = kt.ass_karaoke_units(fields[9])
            t = _clock(fields[1])
            if parts[0][2] == '':
                kind, n, _ = parts.pop(0)
                assert kind == 'k' and n > 0
                t += 10*n
            steps = [t]
            for kind,n,_ in parts:
                assert kind == tag and n > 0
                steps.append(steps[-1]+10*n)
            found[selected] = (''.join(x[2] for x in parts), steps)
    for c in p.cues:
        shown, steps = found[c.id]
        assert shown == c.text
        targets = [c.start_ms+t for t in c.transform[kt.KEY]['marks']]
        assert len(steps) == len(targets)
        assert max(abs(x-y) for x,y in zip(steps,targets)) <= 5, (c.id, steps, targets)
    assert found['c6'][1][-1] == 5010
    assert found['c3'][1][-1] == 6720
    assert [c.transform for c in p.cues] == before
    export_subtitle_artifacts(p,tmp_path,'plain',SubtitleExportOptions(frozenset({'ass','srt'})))
    assert not re.search(r'\\k[of]?\d', (tmp_path/'plain.ass').read_text('utf-8-sig'))
    assert (tmp_path/'plain.srt').read_bytes() == (tmp_path/'timed.srt').read_bytes()
    app.processEvents()


@pytest.mark.parametrize('stream', [False, True])
def test_karaoke_clock_belongs_to_the_positioned_event_stream(tmp_path, stream):
    """Both large preformatted scopes and single-pass writers use this boundary."""
    from twobyteasr.exports.studio_subtitle_export import _compile_positioned_ass

    app = QApplication.instance() or QApplication([])
    cue = _cue('c6', '桃燈', 4205, [1, 177, 805])
    project = SubtitleProject(StudioMedia(str(tmp_path/'clip.mkv'), duration_ms=12000,
                                         width=320, height=180), cues=[cue])
    project.validate()
    project._export_karaoke_tag = 'kf'
    data = _compile_positioned_ass(project, cues=project.cues, stream=stream)
    text = ''.join(data) if stream else data
    line = next(row for row in text.splitlines() if row.startswith('Dialogue:'))
    fields = line.split(',', 9)
    steps = kt.ass_karaoke_units(fields[9])
    assert _clock(fields[1]) + 10 * sum(n for _, n, _ in steps) == 5010
    assert ''.join(word for _, _, word in steps) == '桃燈'
    assert cue.transform[kt.KEY]['marks'] == [1, 177, 805]
    app.processEvents()


def test_only_complete_matching_generated_units_are_rewritten():
    from twobyteasr.exports.studio_subtitle_export import _karaoke_event_clock

    cue = _cue('c6', '桃燈', 4205, [1, 177, 805])
    # A fragment, an expanded syllable with multiple looks, and an unrelated cue.
    lines = [
        '; CollisionCue=c6\n',
        r'Dialogue: 0,0:00:04.20,0:00:04.48,a,,0,0,0,,{\kf18}桃{\kf62}燈' + '\n',
        r'Dialogue: 0,0:00:04.20,0:00:05.02,a,,0,0,0,,{\kf9}桃{\kf9}{\kf62}燈' + '\n',
        '; CollisionCue=c6#tr\n',
        r'Dialogue: 0,0:00:04.20,0:00:05.02,b,,0,0,0,,{\kf18}A{\kf62}B' + '\n',
    ]
    assert list(_karaoke_event_clock(iter(lines), [cue], 'kf', 25)) == lines
