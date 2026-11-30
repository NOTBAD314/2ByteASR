from scripts.check_cover_interaction_gates import GATES, evaluate


def test_gate_rejects_missing_bad_and_mixed_revision_samples(tmp_path):
    (tmp_path / 'raw.json').touch()
    key = 'find_first_screen_frame_ms'
    record = {'commit': 'a', 'evidence': ['raw.json'], 'samples': [48] * 29}

    def score():
        report = evaluate('a', {key: record}, tmp_path)
        assert not report['source_passed']
        assert not report['eligible_for_daily']
        return next(gate for gate in report['gates'] if gate['id'] == key)

    assert score()['status'] == 'NOT_TESTED'
    record['samples'].append(None)
    assert score()['status'] == 'FAIL'
    record['samples'][-1] = 49
    assert score()['status'] == 'PASS'
    record['commit'] = 'b'
    assert score()['status'] == 'FAIL'


def test_packaging_cannot_unlock_daily_when_a_source_gate_failed(tmp_path):
    (tmp_path / 'raw.json').touch()
    records = {
        key: {'commit': 'a', 'evidence': ['raw.json'], 'samples': [limit] * minimum}
        for key, _, limit, minimum, _ in GATES
    }
    assert evaluate('a', records, tmp_path)['passed']
    assert any(goal['status'] == 'FAIL' for goal in evaluate('a', records, tmp_path)['long_term_goals'])
    assert not evaluate('a', records, tmp_path, clean=False)['eligible_for_daily']
    first = records['find_first_screen_frame_ms']['samples']
    first[-2:] = [101, 102]
    assert not evaluate('a', records, tmp_path)['eligible_for_daily']
