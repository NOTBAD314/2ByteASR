"""A stand-in for the search program: speaks the contract inside the test's process, for tests without a built one.

It finds words as they were typed and the homophones in ``SOUNDS``. It keeps the engine's rules about revisions, so a
client that sends a wrong one gets the engine's answer to it.
"""
from concurrent.futures import Future

from twobyteasr.studio import caption_search

SOUNDS = {'迪莫': ('底墨', '底末'), '底末': ('迪莫', '底墨')}


class StandIn:
    def __init__(self, _path):
        self.views, self.asked, self.terms, self.dead, self.silent = {}, [], None, False, False

    # ---- what caption_search uses of SubtitleSearch
    def send(self, do, **fields):
        if self.dead:
            raise caption_search.SearchEnded('gone')
        self.asked.append((do, fields))
        future = Future()
        if not self.silent:
            future.set_result(getattr(self, 'do_' + do)(**fields))
        else:
            self.waiting = future
        return future

    def cancel(self, future):
        if not future.done():
            future.set_result({'status': 'cancelled'})

    def kill(self):
        self.dead = True

    # ---- the contract
    def do_glossary(self, rows):
        self.terms = rows['terms']
        return {}

    def do_update(self, update):
        view = update.get('project_id')
        if update['op'] == 'drop':
            self.views.pop(view, None)
        elif update['op'] == 'reconcile':
            project = update['project']
            self.views[project['project_id']] = dict(project, rows={}, order=0)
        else:
            held = self.views.get(view)
            if held is None or (held['epoch'], held['revision']) != (update['epoch'], update['base_revision']):
                return {'outcome': 'out_of_sync'}
            for change in update['changes']:
                if change['op'] == 'put':
                    row = change['row']
                    assert row['layer'] == 'original'
                    held['rows'][row['cue_id']] = row
                elif change['op'] == 'remove':
                    del held['rows'][change['key']]
                else:
                    held[change['op']] = change[change['op']]
            held['revision'] = update['revision']
        return {'outcome': 'applied'}

    def do_search(self, query):
        for expected in query['expect']:
            held = self.views[expected['project_id']]
            if (held['epoch'], held['revision']) != (expected['epoch'], expected['revision']):
                return {'status': 'stale'}
        find, scope = query['find'], query['scope']
        wanted = {'exact': (find['text'],)}
        if find['match'] == 'smart' or 'homophone' in find['match']:
            wanted['homophone'] = SOUNDS.get(find['text'], ())
        if find['match'] != 'smart':
            wanted = {level: words for level, words in wanted.items() if level in find['match']}
        results, levels = [], {}
        for row in sorted((row for view in scope['projects'] for row in self.views[view]['rows'].values()),
                          key=lambda row: (row['start_ms'], row['cue_id'])):
            if 'keys' in scope and row['cue_id'] not in scope['keys']:
                continue
            spans = [{'chars': [at, at + len(word)], 'text': word, 'level': level} for level, words in wanted.items()
                     for word in words for at in range(len(row['text'])) if row['text'].startswith(word, at)]
            if spans:
                results.append({'start_ms': row['start_ms'], 'end_ms': row['end_ms'], 'level': spans[0]['level'],
                                'captions': [{'key': row['cue_id'], 'cue_id': row['cue_id'], 'text': row['text'],
                                              'speaker_id': row['speaker_id'], 'spans': spans}]})
                levels[spans[0]['level']] = levels.get(spans[0]['level'], 0) + 1
        start = int(query.get('cursor') or 0)
        end = start + query['limit']
        answer = {'status': 'ok', 'total': len(results), 'levels': levels, 'results': results[start:end]}
        return {**answer, 'cursor': str(end)} if end < len(results) else answer     # empty fields are left out, as the engine does

    def do_ask(self, question, moment, limit):
        words, rules, explain = question, ['words'], [f'找關鍵詞「{question}」']
        if question.startswith(('刚刚那个', '剛剛那個')):
            words, rules, explain = question[4:], ['near'], [f'找「{question[4:]}」', '最近的先列']
        find = {'kind': 'text', 'text': words, 'match': 'smart'}
        held = self.views[moment['project_id']]
        answer = self.do_search({'find': find, 'scope': moment['scope'], 'limit': limit, 'expect': [
            {'project_id': moment['project_id'], 'epoch': held['epoch'], 'revision': held['revision']}]})
        return {'understood': {'query': {'find': find}, 'rules': rules, 'explain': explain, 'sure': True}, 'answer': answer}


def install(monkeypatch, *, places=()):
    """Every ``CaptionSearch`` made from now on talks to a stand-in, and the Studio believes a program is there.

    Returns (the shared CaptionSearch, the stand-ins started so far). ``places``: modules that imported ``shared``."""
    started = []

    def start(path):
        started.append(StandIn(path))
        return started[-1]

    monkeypatch.setattr(caption_search, 'SubtitleSearch', start)
    monkeypatch.setattr(caption_search, 'program', lambda: 'stand-in')
    engine = caption_search.CaptionSearch()
    for place in (caption_search, *places):
        monkeypatch.setattr(place, 'shared', lambda: engine)
    return engine, started
