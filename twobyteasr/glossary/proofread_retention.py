"""Persist one review round separately from text edits and pending proposals."""
from copy import deepcopy
from uuid import uuid4

from .proofread_constraints import issue_allowed
from .proofread_rules import text_version

REVIEW_KEY = 'glossary_proofread_review'
ISSUE_FIELDS = ('kind', 'span', 'original', 'replacement', 'checked', 'default', 'reason',
                'options', 'evidence', 'lexical', 'cleanup', 'provenance', 'ignored',
                'reviewed', 'stale', 'context', 'anchor', 'proposal_id', 'application_parts',
                'ai_generated', 'recognition_import', 'content_evidence_verified', 'issue_type', 'rule_source')
_PLAIN_SCALARS = (str, bool, int, float, type(None))


def _plain(value):
    t = type(value)
    if t in _PLAIN_SCALARS:
        return value
    if isinstance(value, str):
        return str(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def review_state(project, *, create=False):
    value = (getattr(project, 'studio_state', None) or {}).get(REVIEW_KEY)
    if isinstance(value, dict) and value.get('version') == 1 and isinstance(value.get('rows'), dict):
        return value
    if not create:
        return {'version': 1, 'round_id': '', 'rows': {}}
    value = {'version': 1, 'round_id': uuid4().hex, 'rows': {}}
    project.studio_state[REVIEW_KEY] = value
    return value


def row_record(row):
    from .proofread_moves import record_of
    policy = row.get('_edit_policy', {'cleanup': False, 'punctuation': False})
    base = row['base']
    enabled = [issue for issue in row['issues'] if issue_allowed(issue, base, policy)]
    for issue in enabled:
        if 'proposal_id' not in issue:
            issue['proposal_id'] = uuid4().hex
    target = row.get('target')
    return {
        'cue_id': row['cue_id'],
        'layer': target.layer if target else 'original',
        'target': target.to_dict() if target else None,
        'origin': row['origin'],
        'base': base,
        'text_sha': text_version(base),
        'retained': bool(row.get('review_retained')),
        'dismissed': bool(row.get('review_dismissed')),
        'issues': [{key: _plain(issue[key]) for key in ISSUE_FIELDS if key in issue}
                   for issue in enabled],
        'edit_policy': policy,
        **({'moves': kept} if (kept := record_of(row)) else {}),
    }


def restore_row(project, row):
    saved = review_state(project)['rows'].get(row['cue_id'])
    if not isinstance(saved, dict):
        return False
    target=row.get('target')
    if saved.get('target'):
        if target is None or saved['target']!=target.to_dict():return False
    elif saved.get('layer')!='original' or target is not None and (target.layer!='original' or target.storage!='cue'):
        return False
    row['origin'] = str(saved.get('origin', row['origin']))
    row['review_retained'] = bool(saved.get('retained'))
    row['review_dismissed'] = bool(saved.get('dismissed'))
    from .proofread_moves import restored
    row['moves'] = restored(saved.get('moves'))
    existing = {issue.get('proposal_id'): issue for issue in row['issues'] if issue.get('proposal_id')}
    row['issues'] = []
    for saved_issue in saved.get('issues', ()):
        if not isinstance(saved_issue, dict) or not {'kind', 'span', 'original', 'replacement'} <= saved_issue.keys():
            continue
        issue = existing.get(saved_issue.get('proposal_id'), {})
        hit = issue.get('hit')
        issue.clear()
        issue.update(checked=False, default=False, reason='', hit=hit, options=(), evidence='',
                     stale=False, reviewed=False)
        issue.update(deepcopy(saved_issue))
        issue.setdefault('ai_generated',issue['kind'] in {'ai','ai_review'})
        for key in ('span', 'options', 'context', 'anchor'):
            if key in issue:
                issue[key] = tuple(issue[key])
        row['issues'].append(issue)
    return str(saved.get('base', row['base']))


def put_records(project, records):
    """Update only changed rows; unrelated rows and newer suggestions survive."""
    rows = review_state(project, create=True)['rows']
    for cue_id, value in records.items():
        if value is None:
            rows.pop(cue_id, None)
        else:
            rows[cue_id] = deepcopy(value)
