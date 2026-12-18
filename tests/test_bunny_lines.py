"""Only complete public lines may cross the worker boundary."""
import json
from twobyteasr.app.bunny_lines import Reader, tool_words


def test_split_string_and_nested_data():
    out=[]
    r=Reader(out.append)
    r.event('thinking','{"lines":["hidden"]}')
    text=json.dumps(dict(detail=dict(lines=['nested']),lines=['先看这一句。','A"B\\C','第三句😀']),ensure_ascii=True)
    for c in text:
        r.event('delta',c)
    assert out==['先看这一句。','A"B\\C','第三句😀']


def test_no_early_line_or_argument():
    out=[]
    r=Reader(out.append)
    r.event('delta','{"tools":[{"args":{"lines":["never"]}}],"lines":["第一')
    assert not out
    r.event('delta','句。", "第二')
    assert out==['第一句。']
    r.event('delta','句。"]}')
    assert out==['第一句。','第二句。']
    assert not tool_words(None)
    assert not tool_words('{"secret":"no"}')
    assert tool_words('先看看第三句。')==['先看看第三句。']
    # A whole answer sent along with a lookup is not a "let me look" bubble: it was cut off and then said again.
    assert tool_words('字幕文件都是 UTF-8 编码，导出窗口没有换编码的选项。'*3)==[]

