"""Paid translations are found again after the captions moved: the times are not part of what is sent (QA F72)."""
import json

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st

WORDS = ['行くぞ', '待って', 'やばい', 'マジで', '強すぎる', '回復して', 'ナイス', '何それ', 'もう一回', 'おつかれ', '眠いな', 'またね']


class Service:
    provider_id, model = 'fake-provider', 'fake-model'

    def __init__(self):
        self.asked = []

    def structured_complete(self, messages, schema, **_kwargs):
        payload = json.loads(messages[-1]['content'])
        self.asked += payload['output_ids']
        return {'items': [{'id': line['id'], 'translation': '译文' + '甲乙丙丁戊己庚辛壬癸子丑'[int(line['id'][1:])]} for line in payload['lines'] if line['translate']]}


def film(shift=0, name='主播', words=()):
    said = [dict(words).get(i, text) for i, text in enumerate(WORDS)]
    project = SubtitleProject(media=StudioMedia(path='synthetic.mp4', duration_ms=600_000), speakers=[StudioSpeaker('S00', name)],
                              cues=[StudioCue(f'c{i}', 1000 * i + 700 + shift, 1000 * i + 1600 + shift, text, speaker_id='S00') for i, text in enumerate(said)])
    project.validate()
    project.generation_metadata['language'] = {'code': 'ja'}
    return project


def paid(project, cache):
    service = Service()
    result = st.translate(project, None, service, target='zh-Hans', cache=cache)
    assert len(result.translations) == len(WORDS), result.failed
    return sorted(set(service.asked), key=lambda key: int(key[1:]))


def test_moved_captions_are_not_paid_for_again():
    cache = {}
    assert len(paid(film(), cache)) == len(WORDS)
    assert paid(film(shift=40), cache) == []
    assert paid(film(shift=-600), cache) == []


def test_other_words_and_other_names_still_are():
    cache = {}
    paid(film(), cache)
    again = paid(film(words=[(5, '全然違う')]), cache)
    assert 'c5' in again and len(again) <= 7, 'the line and those that show it as a neighbour'
    assert len(paid(film(name='阿明'), cache)) == len(WORDS), 'the name is sent, so the answer may read differently'


def test_answers_kept_by_earlier_versions_are_found_and_then_move_along(monkeypatch):
    """The key had the times in it before: what was paid for then must not be lost, and is found under the new key from then on."""
    cache = {}
    with monkeypatch.context() as earlier:
        # Earlier releases only wrote the exact (timed) key. Make the two
        # current writes collide so the fixture has only that original entry.
        earlier.setattr(st, '_said_around', st.context_identity)
        paid(film(), cache)
    kept = len(cache)
    assert kept == len(WORDS)
    old = {key: dict(value) for key, value in cache.items()}
    assert paid(film(), cache) == []
    assert all(cache[k] == value for k, value in old.items())
    assert len(cache) == 2 * kept
    assert sorted(value['at'] for k, value in cache.items() if k not in old) == sorted(v['at'] for v in old.values())
    assert paid(film(shift=40), cache) == []


def test_exact_answer_never_replaces_a_distinct_move_entry(monkeypatch):
    cache = {}
    paid(film(), cache)
    exact = {}
    with monkeypatch.context() as earlier:
        earlier.setattr(st, '_said_around', st.context_identity)
        paid(film(), exact)
    assert len(cache) == 2 * len(exact)
    for key in cache.keys() - exact.keys():
        cache[key] = dict(cache[key], at='retained')
    saved = {k: dict(v) for k, v in cache.items()}
    assert paid(film(), cache) == []
    assert cache == saved
