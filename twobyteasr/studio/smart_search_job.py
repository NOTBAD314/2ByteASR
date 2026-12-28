"""智能查找 of the find card: the search engine's results as the card's own occurrences, outside the GUI event loop.

What the engine finds is a proposal. The words shown and changed are read from the frozen entries, never from the
engine, and only words written as they were typed (letter case aside) come ticked; a replacement goes through the same
checks and the same command as an ordinary one.
"""
import re
from threading import Event, Thread

from .caption_search import SearchCancelled, Texts, glossary_terms, shared
from .studio_text_tools import TextOccurrence

# How a result was found, as the card says it. The first two are what was typed.
LEVELS = {'exact': '', 'case': '', 'fold': '繁简/符号', 'number': '数字写法', 'alias': '别名', 'known_error': '常见错字',
          'pinyin': '拼音', 'initials': '拼音首字母', 'homophone': '同音', 'near_sound': '近音', 'asr': '易听错', 'fuzzy': '相近'}
AS_TYPED = ('exact', 'case')


def occurrences(answer, lookup, replacement, *, body_only=False):
    """The card's rows of an answer. With a replacement, places that already read like it are left out."""
    hits = []
    for result in answer['results']:
        for caption in result['captions']:
            entry = lookup.get(caption['key'])
            if entry is None:
                continue
            tags = [match.span() for match in re.finditer(r'\{[^}]*\}', entry.text)] if body_only else ()
            for span in caption['spans']:
                start, end = span['chars']
                words = entry.text[start:end]
                if not words or replacement and words == replacement or any(start < b and a < end for a, b in tags):
                    continue
                hits.append(TextOccurrence(
                    cue_id=entry.target.cue_id, start_ms=entry.start_ms, original=words, replacement=replacement,
                    span=(start, end), reason=span['level'], default_selected=span['level'] in AS_TYPED,
                    target=entry.target, baseline=entry.text, context_snapshot=entry))
    return hits


def left_out(answer):
    """Everyday words the engine heard but did not list, such as '没有×1242' for 猫又; '' for none."""
    mark = 'everyday_words_left_out: '
    return next((note[len(mark):] for note in answer.get('notes', ()) if note.startswith(mark) and '×' in note), '')


def start_smart_job(snapshot, entries, query, locked, project_id, glossary_ids, *, engine=None):
    """``entries``: the part of ``snapshot`` to look through; ``locked``: captions to leave out."""
    job = {'cancel': Event(), 'hits': [], 'left_out': ''}
    needle, replacement, case_sensitive, whole_word, body_only = query[0], query[1], query[3], query[4], query[6]

    def run():
        try:
            allowed = [entry.key for entry in entries if entry.target.cue_id not in locked]
            if not allowed:
                return
            texts = Texts('find', project_id, snapshot.key, snapshot.lookup)
            find = {'kind': 'text', 'text': needle, 'match': 'smart', 'case_sensitive': case_sensitive,
                    'whole_word': whole_word, 'across_captions': False}
            answer = (engine or shared()).find(texts, find, keys=allowed if len(allowed) < len(snapshot.lookup) else None,
                                               terms=glossary_terms(glossary_ids), cancelled=job['cancel'].is_set)
            job['hits'] = occurrences(answer, snapshot.lookup, replacement, body_only=body_only)
            job['left_out'] = left_out(answer)
        except SearchCancelled:
            pass
        except Exception as exc:
            job['error'] = str(exc)[:200] or type(exc).__name__

    job['thread'] = Thread(target=run, name='studio-smart-search', daemon=True)
    job['thread'].start()
    return job
