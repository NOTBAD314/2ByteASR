"""One setting boundary for all pending repetition-cleanup proposals."""
from difflib import SequenceMatcher
import re

_SEPARATORS = re.compile(r'[\s，,、…呃嗯额唔]+')
_CLEANUP_KINDS = frozenset({'stutter', 'merge'})
_LEXICAL_KINDS = frozenset({'term', 'near', 'association', 'consistency'})


def whole_repetition(original, replacement):
    before,after=_SEPARATORS.sub('',original),_SEPARATORS.sub('',replacement)
    return bool(after and len(before)>len(after) and len(before)%len(after)==0
                and before==after*(len(before)//len(after)))


def repetition_cleanup(issue, text=''):
    """Classify the *edit*, not the presence of repeated letters in a cue.

    Explicit local cleanup includes both spoken restarts and unsupported
    merged duplicates. A confirmed glossary alias remains a lexical edit.
    AI/evidence deletions qualify only if every removed non-separator unit
    is an immediately repeated copy, with no insertion or substitution.
    """
    kind = issue.get('kind')
    if kind in _CLEANUP_KINDS:
        return True
    if kind in _LEXICAL_KINDS or issue.get('lexical'):
        return False
    if issue.get('cleanup'):
        return True
    if not text:
        return False
    a, b = issue['span']
    original = issue['original']
    if text[a:b] != original:
        return False
    operations = SequenceMatcher(None, original, issue['replacement'], autojunk=False).get_opcodes()
    deletions = []
    for tag, i, j, _x, _y in operations:
        if tag == 'equal':
            continue
        if tag != 'delete':
            return False
        unit = _SEPARATORS.sub('', original[i:j])
        if not unit:
            continue
        before = _SEPARATORS.sub('', text[:a+i])
        after = _SEPARATORS.sub('', text[a+j:])
        if not (before.endswith(unit) or after.startswith(unit)):
            return False
        deletions.append(unit)
    return bool(deletions)


def proposal_changes(issue, text):
    if issue.get('checked') or issue.get('kind') in {'suspect', 'merge'}:
        return True
    original, replacement = issue['original'], issue['replacement']
    start, end = issue['span']
    return (original != replacement and 0 <= start <= end <= len(text)
            and text[start:end] == original)


def issue_enabled(issue, cleanup=True, text=''):
    """Already-applied edits stay visible; the switch never reverts text."""
    from .proofread_constraints import punctuation_change_only
    if text and not proposal_changes(issue, text):
        return False
    if not issue.get('_allow_punctuation') and punctuation_change_only(issue.get('original',''),issue.get('replacement','')):
        return False
    if text and not issue.get('checked'):
        from .proofread_constraints import issue_allowed
        if not issue_allowed(issue, text, dict(cleanup=cleanup, punctuation=bool(issue.get('_allow_punctuation')))):
            return False
    if issue.get('kind') != 'suspect' and not issue.get('checked') and text:
        from ..subtitle_rules.machine_text_policy import machine_text_allowed
        span = issue.get('span')
        replacement = issue.get('replacement')
        if isinstance(span, (list,tuple)) and len(span)==2 and isinstance(replacement,str):
            a,b = span
            if not machine_text_allowed(text, text[:a]+replacement+text[b:]): return False
    return bool(cleanup or issue.get('checked') or not repetition_cleanup(issue, text))


def pending_issue(issue, cleanup=True, text=''):
    return (issue_enabled(issue, cleanup, text) and not issue.get('checked')
            and not issue.get('stale') and not issue.get('reviewed'))
