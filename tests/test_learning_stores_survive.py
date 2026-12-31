"""2026-12-25: small holes around the glossary: another program's words, the dictionary register, notes in another encoding."""
import sys

import pytest

import subtitle_core as core


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / 'learned_game_terms.json'
    monkeypatch.setattr(core, 'LEARNED_TERMS_PATH', str(path))
    return path


def test_every_writer_of_the_glossary_holds_its_lock(path, monkeypatch):
    """Without it, words another program had just been told were saved were gone (51 of 89 in 15 s of editing)."""
    from twobyteasr.glossary import glossary_hub as hub, term_editing
    from twobyteasr.glossary.learning_review import _held
    core.add_learned_mapping('测试', '错字', '词')
    held, real = [], core.atomic_write_json
    def write(target, payload):
        held.append(bool(getattr(_held, 'paths', None)))
        real(target, payload)
    monkeypatch.setattr(core, 'atomic_write_json', write)
    key = next(iter(core.load_learned_term_payload()['games']))
    record, = (t for t in term_editing.library_terms(term_editing.snapshot_glossaries(core, (key,))) if t.canonical == '词')
    edit = term_editing.edit_term(core, record, '新词', ('错字',))
    edit.undo(core)
    payload = core.load_learned_term_payload()
    row = {'from': '甲', 'to': '乙', 'hub': 'x'}
    payload['games'][key].update(mappings=[*payload['games'][key]['mappings'], row],
                                 hub={'id': 'x', 'version': '1', 'title': 't', 'installed': {hub.row_key(row): '其他'}, 'declined': [], 'created': False})
    real(str(path), payload)
    hub.uninstall('x', legacy=core)
    assert len(held) >= 3 and all(held)


@pytest.fixture
def dictionaries(tmp_path, monkeypatch):
    from twobyteasr.glossary import official_dictionary as module
    from twobyteasr.glossary.corpus_bundle import Concept
    monkeypatch.setattr(module, 'store_dir', lambda: tmp_path / 'official')
    def install(name):
        concept = Concept(key='k', kind='character', names={'zh': {f'名{n}': 1 for n in range(3)}, 'ja': {'ナマエ': 1}})
        result = module.install_concepts(name, f'{name} 词典', concepts={'k': concept}, game_names=['游戏'], version='7')
        assert not result.refused, result.message
    return module, install


@pytest.mark.parametrize('lost', [None, b'', b'\0' * 300, b'[]'])
def test_a_lost_register_is_rebuilt_from_the_dictionaries_themselves(dictionaries, lost):
    from twobyteasr.storage import kept_copy
    module, install = dictionaries
    for name in ('one', 'two'):
        install(name)
    before = module.load_registry()['dictionaries']
    register = module._registry_path()
    kept_copy.forget(register)                     # no copy either
    if lost is not None:
        register.write_bytes(lost)
    install('three')
    after = module.load_registry()['dictionaries']
    assert set(after) == {'one', 'two', 'three'}
    for name in ('one', 'two'):
        for field in ('title', 'version', 'file', 'enabled'):
            assert after[name][field] == before[name][field]
        assert list(after[name]['game_names']) == ['游戏'] and set(after[name]['languages']) == {'zh', 'ja'}


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig', 'gb18030', 'utf-16'])
def test_notes_in_another_encoding_keep_their_words(tmp_path, monkeypatch, encoding):
    from twobyteasr.glossary import knowledge_base as kb
    monkeypatch.setattr(kb, 'root', lambda: tmp_path)
    path = tmp_path / 'general' / 'a.md'
    path.parent.mkdir()
    text = '# 主播\n\n## 专有名词\n- 兔白 = Tubai\n- 梅花十三\n'
    path.write_bytes(text.encode(encoding))
    profile = kb.load(path)
    assert '梅花十三' in profile.body
    kb.save(profile, kb.read(path) + '- 新的一行\n')
    assert kb.read(path) == text + '- 新的一行\n' and path.read_bytes().decode('utf-8')
    assert path.with_name('a.md.last-good').read_bytes() == text.encode(encoding)
    assert [p.path for p in kb.load_all()] == [path]
    kb.delete(profile)
    assert not list(path.parent.iterdir())


def test_a_speaker_cache_that_was_cut_short_is_made_again(tmp_path, monkeypatch):
    """It was read for ever after, failed every time, and that recording never got its speakers."""
    import numpy as np
    from twobyteasr.recognition import speaker_diarization as module
    from twobyteasr.system import processes
    model, worker, ran = tmp_path / 'model', tmp_path / 'worker.py', []
    model.mkdir()
    for name in ('embedding_model.ckpt', 'hyperparams.yaml', 'mean_var_norm_emb.ckpt'):
        (model / name).write_bytes(b'x')
    worker.write_text('x')
    def embed(**options):
        ran.append(1)
        return {str(n): [1.0] + [0.0] * 191 for n, _ in enumerate(options['manifest']['chunks'][0]['segments'])}
    monkeypatch.setattr(processes, 'run_speaker_embed_worker', embed)
    monkeypatch.setattr(module, 'cluster_windows', lambda windows, _e: [dict(w, speaker='S01') for w in windows])
    monkeypatch.setattr(module, 'assign_identities', lambda references, _w: references)
    def run():
        return module.diarize([], np.zeros(16000 * 20, np.float32), [(0, 20)], sample_rate=16000, model_dir=model,
                              cache_dir=tmp_path, worker_path=worker, python=sys.executable)[1]['cache_hit']
    assert [run(), run()] == [False, True]
    cached, = (tmp_path / 'speaker-fast').glob('*.json')
    cached.write_bytes(cached.read_bytes()[:40])
    assert [run(), run()] == [False, True] and len(ran) == 2


def test_paid_word_suggestions_are_replaced_as_a_whole(tmp_path, monkeypatch):
    from tests.fault_injection import Faults
    from twobyteasr.glossary import glossary_build as module
    monkeypatch.setattr(module, '_model_cache_path', lambda: tmp_path / 'cache.json')
    module.save_model_cache({f'k{n}': 'paid' for n in range(40)})
    with Faults(tmp_path, full_after=50):
        module.save_model_cache({f'k{n}': 'paid' for n in range(41)})
    assert len(module.load_model_cache()) == 40
