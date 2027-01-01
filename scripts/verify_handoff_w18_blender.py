"""Run Blender's W14 exchange fixture, then merge its two real OTIO returns into an edited Studio copy."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(folder):
    from tests import test_nle_exchange_w14 as fixture
    from twobyteasr.projects.nle_import import merge_nle
    from twobyteasr.projects.semantic_merge import payload
    from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project
    from twobyteasr.subtitle_rules import subtitle_translation as tr
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    from twobyteasr.timeline.studio_edit_sequence import sequence_of

    results = []
    export_file = fixture.export_nle
    for fps, rate in fixture.RATES:
        case = folder / str(fps)
        case.mkdir()
        captured = []

        def capture_base(p, filename):
            # Retain the exact in-memory project at the W14 export boundary.
            captured.append(SubtitleProject.from_dict(payload(p)))
            return export_file(p, filename)

        with patch.object(fixture, 'export_nle', capture_base):
            fixture.test_external_vse_real_cut_and_text_edit(case, fps, rate)
        base, = captured
        local = SubtitleProject.from_dict(payload(base))
        local.styles[0].bold = True
        tr.set_manual(local, 'a2', 'Local goodbye')
        for name in ('edited', 'resolve'):
            with warnings.catch_warnings():
                warnings.filterwarnings('ignore', message='.*Resolve.*')
                result = merge_nle(base, local, case / f'{name}.otio', exported=case / 'in.otio').resolve()
                reopened = load_project(save_project(result, case / f'merged-{name}.2byteproj'))
                assert [s.id for s in sequence_of(reopened).segments] == ['clip0', 'clip2']
                assert reopened.cues[1].text == '外部改字' and reopened.styles[0].bold
                assert reopened.generation_metadata['translations']['a2'] == 'Local goodbye'
                competing = SubtitleProject.from_dict(payload(local))
                SetCueFieldsCommand(competing, 'a2', {'text': '本地修改'}, 'Edit').redo()
                plan = merge_nle(base, competing, case / f'{name}.otio', exported=case / 'in.otio')
                item, = plan.conflicts
                assert item.cue_id == 'a2' and item.ours == '本地修改' and item.theirs == '外部改字'
                assert plan.resolve({item.key: 'ours'}).cues[1].text == '本地修改'
                assert plan.resolve({item.key: 'theirs'}).cues[1].text == '外部改字'
            results.append(dict(rate=str(rate), metadata=name, clip_count=2, local_translation=True,
                                local_style=True, competing_text_conflicts=1))
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--blender', type=Path, default=os.environ.get('TWOBYTE_W14_BLENDER'))
    args = parser.parse_args()
    if not args.blender or not args.blender.is_file():
        parser.error('Provide a Blender 5.3 installation with OTIO via --blender or TWOBYTE_W14_BLENDER')
    os.environ['TWOBYTE_W14_BLENDER'] = str(args.blender.resolve())
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    with TemporaryDirectory(prefix='w18-blender-') as work:
        report = run(Path(work))
    print(json.dumps(report, indent=2))
