"""pypinyin's phrase list as strings: the same readings, nothing left for the garbage collector to walk."""
import subprocess
import sys


def test_compact_phrase_readings_say_the_same():
    code = '''
import copy, gc
from pypinyin import lazy_pinyin, pinyin, Style
from pypinyin.constants import PHRASES_DICT
from twobyteasr.subtitle_rules.text_similarity import compact_phrase_readings
phrases = list(PHRASES_DICT)
kept = {phrase: copy.deepcopy(PHRASES_DICT[phrase]) for phrase in phrases}
said = lambda: [(lazy_pinyin(p), pinyin(p, heteronym=True), lazy_pinyin(p, style=Style.TONE3)) for p in phrases[::40]]
before = said()
gc.collect(); had = len(gc.get_objects())
compact_phrase_readings()
assert not any(gc.is_tracked(value) for value in PHRASES_DICT.values())
from pypinyin import converter
assert {phrase: converter.deepcopy(PHRASES_DICT[phrase]) for phrase in phrases} == kept
assert said() == before
gc.collect()
assert had - len(gc.get_objects()) > 150_000
compact_phrase_readings()               # a second time changes nothing
assert said()[:5] == before[:5]
'''
    result = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], capture_output=True, text=True, encoding='utf8')
    assert result.returncode == 0, result.stderr[-2000:]
