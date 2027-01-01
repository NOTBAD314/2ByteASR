"""Independent labels, real recorded signals, artificial voice stress and command-level retention."""
import pytest

from tests import w16_offline_evaluation as evaluation
from twobyteasr.recognition.evidence_graph import DEVELOPMENT_RELIABILITY


@pytest.fixture(scope='module', autouse=True)
def frozen():
    return evaluation.verify_inputs()


def test_independent_labels_and_reproducible_calibration(frozen):
    calibration, count = evaluation.calibrate()
    assert calibration == DEVELOPMENT_RELIABILITY
    assert count == 47 and frozen['development'] == 48
    training, regression, confirmation = [evaluation._read(split+'-answers.json')
                                           for split in ('development','heldout','confirmation/secondary')]
    assert set(training).isdisjoint(regression)
    assert set(confirmation).isdisjoint(training.keys() | regression.keys())
    assert set(confirmation.values()).isdisjoint(set(training.values()) | set(regression.values()))


@pytest.mark.parametrize('split, n, protected, before, after, accepted', [
    ('heldout', 53, 11, 40, 9, 31),
    ('confirmation/secondary', 28, 4, 16, 6, 10),
])
def test_frozen_suggestions_are_read_only_with_conflicting_evidence(split, n, protected, before, after, accepted):
    results = evaluation.score_names(DEVELOPMENT_RELIABILITY, split)
    assert (results['eligible'],results['protected']) == (n,protected)
    assert results['initial_errors'] == before
    assert len(results['high_only_remaining']) <= after
    assert results['high'] >= accepted and results['high_correct'] == results['high']
    assert not results['allowed_despite_protection'] and not results['high_errors']


def test_frozen_voice_identification_includes_rejections_and_a_new_all_neighbour_set(tmp_path, frozen):
    results = evaluation.score_voices(tmp_path)
    assert results['speakers'] == 192
    assert results['local_id_errors'] == 68
    assert results['decision_errors'] <= 42
    assert results['w16']['auto'] >= 66 and not results['auto_errors']['w16']
    limit = frozen['auto_voice_ceiling']
    assert len(results['false_ids']) / results['strangers'] <= limit
    for group in ('verification','hard'):
        check = results[group]
        assert check['counts']['auto'] / check['n'] <= limit
        assert check['wilson95'][1] <= limit


def test_real_w11_stems_and_visual_receipts():
    report = evaluation.replay_audio()
    zh, en = report['separation'].values()
    assert zh['reference'] and not en['reference']
    assert en['stem'] == pytest.approx(.540906, abs=1e-6)
    assert en['mix'] == pytest.approx(.706455, abs=1e-6)
    assert all(not row['blind'] and 'missing_confidence' in row['blind_reasons'] for row in (zh,en))
    assert not any(status == 'auto' for trial, _, status in report['ecapa_cosine_replay']
                   if trial in ('Huihui_only', 'Zira_only'))
    assert evaluation.replay_ocr() == [('1','月影箭','月影剑',400),('2','白雪岗','白雪港',1000)]


def test_five_saved_recuts_keep_every_unbroken_approval(tmp_path):
    assert evaluation.score_recut(tmp_path) == dict(
        undo_redo=11, reopened=5, retained=32, term_confirmations=10, paid=0, translation_requests=0)
