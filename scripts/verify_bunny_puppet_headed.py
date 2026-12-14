"""Real-window walk: 兔白 does the puppet with her own tools, and the card's 「照字幕排表情」 button.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_bunny_puppet_headed.py --out Z:/2ByteASR/tmp/bunny-puppet/walk

The window, the private desktop, the isolated data folders and the local core pack are those of
scripts/verify_puppet_tools_headed.py (through scripts/verify_puppet_character_headed.py, which also writes the sample
PSD); the user's desktop, mouse and keyboard are never touched and nothing is downloaded. A 24 s film with a sound and
twelve subtitles of two speakers, 阿明 and 小美. Her tools run as her chat runs them (``bunny_tools.run_turn``), first
under the default 「兔白权限」 and then as after 「帮我做」. The text AI is a stand-in that picks faces by words; no
request leaves the computer.

  1  puppet_status on an empty timeline; puppet_import of the sample PSD; her report once it is there.
  2  puppet_fit to 小美's lines: one undo step.
  3  puppet_follow_speech for 小美; her report.
  4  puppet_auto_faces: it waits for 「帮我做」 (the user's key), then the faces are on 小美's emotional lines, one undo step;
     her report.
  5  The card and the clip's rows: the mask in the line of 「跟着说话」, the 表演 row; the picture with a face against one without.
  6  The faces undone with Ctrl+Z, then the card's mask pressed: the busy window, the notice, the faces again.
  7  Saved, and opened again in English: the card's line.

Prints ``PASS|FAIL <check>`` per check and ``INFO`` lines, saves ``walk-*.png`` into --out and exits 0 only when every check
passed. A picture still has to be looked at.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import verify_puppet_character_headed as character  # noqa: E402

tools, base = character.tools, character.base
SECONDS = 24
LINES = [('S01', '大家好，今天我们来玩新出的恐怖游戏'), ('S02', '我有点怕，你先走吧'), ('S01', '哇！门自己打开了！'),
         ('S02', '我就说吧，这里肯定有问题'), ('S01', '太好了，终于找到钥匙了！'), ('S02', '可是我们的手电筒快没电了……'),
         ('S01', '没事没事，跟着我'), ('S02', '啊啊啊后面有东西！'), ('S01', '哈哈，那只是一只猫'), ('S02', '好累啊，今天先到这里吧'),
         ('S01', '谢谢大家收看，下次见'), ('S02', '拜拜')]
FEELINGS = (('啊啊|怕|东西', 'surprised'), ('哈哈|太好了', 'happy'), ('没电', 'sad'), ('累', 'sleepy'))
HERS = [2100, 23800]                    # the first and the last ms of 小美's lines


def two_voices(project, _clips):
    from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker
    project.cues[:] = [StudioCue(f'c{n}', n*2000+100, n*2000+1800, text, speaker_id=who) for n, (who, text) in enumerate(LINES)]
    project.speakers[:] = [StudioSpeaker('S01', '阿明'), StudioSpeaker('S02', '小美')]
    project.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=44100, channels=1)


class StandIn:
    """The text AI: a face for each of her lines whose words say one, of the faces the prompt offers."""

    def __init__(self):
        self.asked = []

    def complete(self, messages, **_kwargs):
        offered = set(re.findall(r'(\w+)（', messages[0]['content']))
        lines = json.loads(messages[1]['content'])['lines']
        self.asked.append(lines)
        faces = [{'cue_id': line['cue_id'], 'expression': face, 'strength': .9}
                 for line in lines if line['mine'] for words, face in FEELINGS if face in offered and re.search(words, line['text'])]
        return json.dumps({'faces': faces}, ensure_ascii=False)


class Her:
    """兔白's hands: her tools as her chat runs them, and what she is told afterwards."""

    def __init__(self, walk):
        from twobyteasr.app import bunny_chat
        bunny_chat.current_page = lambda _window: '字幕工作台'
        self.walk, self.window, self.told = walk, SimpleNamespace(built_page=lambda name: walk.page if name == 'studio' else None), []

    def ask(self, name, confirmed=True, **args):
        from twobyteasr.app import bunny_permissions, bunny_tools
        turn = bunny_tools.run_turn(self.window, [(name, args)], bunny_permissions.load(), confirmed=confirmed)
        self.walk.info.setdefault('receipts', []).append(turn.receipts)
        return '\n'.join(turn.receipts), turn

    def hear(self, seconds):
        from twobyteasr.app import bunny_puppet_tools
        lines = []
        self.walk.wait(lambda: lines.extend(bunny_puppet_tools.report(self.walk.page) or ()) or lines, seconds)
        self.told += lines
        return lines


def imported(walk, her):
    """1"""
    walk.seek(0)
    said, _turn = her.ask('puppet_status')
    walk.check('1 she sees the pack and no puppet', '已装好' in said and '还没有木偶' in said, said)
    began = time.monotonic()
    said, _turn = her.ask('puppet_import', path=str(character.SAMPLES / 'bunny.psd'))
    heard = her.hear(90)
    walk.info['import_s'] = round(time.monotonic()-began, 1)
    clip = walk.clip()
    walk.check('1 the PSD comes in by her tool and she is told', '开始导入' in said and clip is not None and heard
               and '放好了' in heard[0] and '开心' in heard[0], dict(receipt=said, heard=heard))


def fitted(walk, her):
    """2"""
    before = walk.step()
    said, _turn = her.ask('puppet_fit', speaker='小美')
    clip = walk.clip()
    walk.check('2 the clip covers 小美\'s lines, one step', [clip.timeline_in_ms, clip.timeline_out_ms] == HERS
               and walk.step() == before+1 and walk.page.undo_stack.undoText() == '木偶片段对准', dict(receipt=said, span=walk.spans()))


def spoke(walk, her):
    """3"""
    said, _turn = her.ask('puppet_follow_speech', speaker='小美')
    heard = her.hear(60)
    speech = walk.clip().effects['puppet'].get('speech') or {}
    walk.check('3 the puppet speaks with 小美 and she is told', speech.get('speaker') == 'S02' and heard and '好了' in heard[0],
               dict(receipt=said, heard=heard))


def faced(walk, her, ai):
    """4"""
    from twobyteasr.puppet import acts
    before = walk.step()
    asked, turn = her.ask('puppet_auto_faces', confirmed=False)
    waits = bool(turn.pending) and '帮我做' in asked and walk.step() == before
    said, _turn = her.ask('puppet_auto_faces')
    heard = her.hear(30)
    placed = acts.listed(walk.clip().effects['puppet'])
    walk.info['faces'] = [(act['expression'], round(act['start_ms']), round(act['end_ms'])) for act in placed]
    walk.check('4 it waits for 「帮我做」, then faces on her emotional lines in one step, and she is told',
               waits and len(placed) >= 3 and walk.step() == before+1 and walk.page.undo_stack.undoText() == '照字幕排表情'
               and heard and heard[0].startswith('排了') and all(line['mine'] == (line['cue_id'] in {f'c{n}' for n in range(1, 12, 2)})
                                                                 for line in ai.asked[-1]),
               dict(asked=asked, receipt=said, heard=heard, faces=walk.info['faces']))


def looked(walk, _her):
    """5"""
    from twobyteasr.puppet import acts
    character.choose(walk, walk.clip().id)
    card = walk.page.puppet_card.stage
    button = card.auto_faces
    walk.check('5 the card has the mask in the line of 「跟着说话」', button.isVisible() and button.parent() is card.speech
               and button.toolTip().startswith('照字幕排表情：'), button.toolTip())
    arrow = walk.rows.arrow(walk.track, walk.clip())
    walk.click(walk.page.timeline, arrow.center())
    if not walk.wait(lambda: walk.rows.rows('V2'), 3):
        walk.info['arrow'] = [arrow.x(), arrow.y(), arrow.width(), arrow.height()]
        walk.rows.toggle(walk.track.id, walk.clip().id)         # what the arrow does
    walk.still()
    rows = walk.rows.rows('V2')
    walk.info['rows'] = [str(getattr(row, 'name', row)) for row in rows][:12]
    first = acts.listed(walk.clip().effects['puppet'])[0]
    plain = walk.seek(HERS[0]+50)
    quiet = walk.canvas()
    walk.seek(round((first['start_ms'] + first['end_ms'])/2) + walk.clip().timeline_in_ms - walk.clip().source_in_ms)
    walk.recompose()
    walk.shot('01-faces', 'the faces on the 表演 row, the playhead inside the first one')
    walk.shot_of(walk.page.puppet_card.holder, '02-card', 'the card with 「照字幕排表情」')
    walk.check('5 the clip\'s rows are open and a face changes the picture', bool(rows) and character.far(quiet, walk.canvas()) > .02,
               dict(rows=walk.info['rows'], plain=plain, difference=character.far(quiet, walk.canvas())))


def pressed(walk, _her):
    """6"""
    from twobyteasr.puppet import acts
    walk.undo()
    gone = not acts.listed(walk.clip().effects['puppet'])
    notes, before = walk.expect_notice('04-notice', 'the notice after the button'), walk.step()
    card = walk.page.puppet_card.stage
    walk.press_button(card.auto_faces)
    from twobyteasr.app.busy_dialog import BusyDialog
    from PySide6.QtWidgets import QApplication
    busy = walk.wait(lambda: any(isinstance(w, BusyDialog) and w.isVisible() for w in QApplication.topLevelWidgets()) or notes.get('button'), 5)
    walk.wait(lambda: notes.get('button'), 30)
    walk.rest(.5)
    notes.pop('poll').stop()
    walk.shot('05-after-button', 'the faces back after the button')
    placed = acts.listed(walk.clip().effects['puppet'])
    walk.check('6 undone, then the button puts the faces back in one step with a notice',
               gone and busy and len(placed) >= 3 and walk.step() == before+1 and notes.get('heading') == '照字幕排表情'
               and notes.get('detail', '').startswith('排了'), dict(notice={k: notes.get(k) for k in ('heading', 'detail')}))


def english(walk, _her):
    """7: saved and opened again with English chosen, as the app starts in a language (the card is built in it)."""
    from twobyteasr.i18n import save_language
    path = walk.project_path
    walk.press_button(walk.page.save_button)
    walk.wait(lambda: walk.page.undo_stack.isClean(), 30)
    save_language('en')
    walk.close()
    walk.open(path, 'en', silent=True)
    character.choose(walk, walk.clip().id)
    button = walk.page.puppet_card.stage.auto_faces
    walk.shot_of(walk.page.puppet_card.holder, '06-card-en', 'the card in English')
    walk.check('7 the mask\'s tip in English', button.isVisible() and button.toolTip().startswith('Faces from subtitles:'), button.toolTip())


def walk_through(walk, until):
    from twobyteasr.providers import ai_providers, llm_config
    folder = walk.work / 'project'
    folder.mkdir()
    base.film = character.film
    path = Path(base.build_project(folder, 'bunny', film_s=SECONDS, arrange=two_voices))
    if not walk.check('the project opens', walk.open(path, silent=True)):
        return
    walk.project_path, walk.shown_ms = path, SECONDS*1000
    hint = walk.page._show_studio_hint
    walk.page._show_studio_hint = lambda words, *rest, **named: (walk.said.append(str(words)), hint(words, *rest, **named))[1]
    walk.page.activateWindow()
    ai = StandIn()
    llm_config.text_ai_key_missing = lambda settings, stage: False
    ai_providers.provider_for_stage = lambda settings, stage, **_named: ai
    her = Her(walk)
    steps = (imported, fitted, spoke, lambda walk, her: faced(walk, her, ai), looked, pressed, english)
    for number, step in enumerate(steps, 1):
        if number > until:
            break
        began = time.monotonic()
        try:
            step(walk, her)
        except Exception:
            import traceback
            walk.check(f'{number} runs to its end', False, traceback.format_exc()[-1500:])
            walk.shot(f'9{number}-stopped', 'where the step stopped')
            if number == 1:
                break
        walk.info[f'step_{number}_s'] = round(time.monotonic()-began)
    walk.info['told'] = her.told
    walk.info['hints'] = walk.said


tools.__file__ = str(Path(__file__).resolve())
tools.__doc__ = __doc__
tools.walk_through = walk_through
tools.LAST = 7


if __name__ == '__main__':
    character.samples()
    raise SystemExit(tools.main())
