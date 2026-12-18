"""Verify actual returned selections against frozen labels and a Studio undo stack."""
import copy
import json
import sys

from huazi_eval import OUT
from huazi_fixtures import rows, score
from huazi_cases import ASK

import subtitle_core
from PySide6.QtGui import QUndoStack
from twobyteasr.caption_design.huazi import cap, SCHEMA
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.huazi_commands import command, remove_command


def project(kind='live', path='fixture.mp4', width=1280, height=720):
    source = rows(kind) if kind != '200' else rows('live')+rows('tutorial')[:80]
    cues = [StudioCue(str(i+1), 4000*i, 4000*i+round((r['end']-r['start'])*1000), r['text'])
            for i,r in enumerate(source)]
    p = SubtitleProject(media=StudioMedia(path=str(path), duration_ms=len(cues)*4000, width=width, height=height),
                        cues=cues)
    p.validate()
    return p


def check(label):
    from jsonschema import validate
    for kind in ('live','tutorial','long'):
        data = json.loads((OUT/f'{label}-{kind}.json').read_text('utf8'))
        plan, source = data['plan'], rows(kind)
        validate(plan, SCHEMA)
        items = plan['items']
        stats = score(kind,[i['id'] for i in items])
        assert stats['passed'] and data['stats']['requests']==1
        assert len(items)<=cap(source, ASK) and len(plan['looks'])<=3
        last = -100.
        for i in items:
            row = source[i['id']-1]
            assert row['end']-row['start']>=1.2 and i['word'] and i['word'] in row['text']
            assert i['look'] in plan['looks'] and (row['start']-last>=6 or '递进笑点' in i['reason'])
            last = row['start']
        print(kind,stats)
        if kind=='live':
            edited = json.loads((OUT/f'{label}-edit.json').read_text('utf8'))
            expected = copy.deepcopy(plan)
            del expected['items'][2]
            sizes = ['small','medium','large','xl']
            target = next(i for i in expected['items'] if i['id']==108)
            target['size'] = sizes[sizes.index(target['size'])+1]
            assert edited == expected
        if items:
            p = project(kind)
            stack = QUndoStack()
            before = copy.deepcopy(p.to_dict())
            stack.push(command(p,plan))
            assert stack.count()==stack.index()==1
            assert all((c.text,c.start_ms,c.end_ms)==(r['text'],r['start_ms'],r['end_ms'])
                       for c,r in zip(p.cues,before['cues']))
            applied = copy.deepcopy(p.to_dict())
            stack.push(remove_command(p))
            assert not p.style_recipes
            stack.undo()
            assert p.to_dict()==applied
            stack.undo()
            assert p.to_dict()==before
            print('one-step undo, remove, exact project match')


if __name__ == '__main__':
    check(sys.argv[1])

