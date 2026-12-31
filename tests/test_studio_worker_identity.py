"""Pin both executable roles independently of filenames and of their outer manifest."""
import json
from types import SimpleNamespace
import pytest
from scripts import studio_worker_identity as evidence


@pytest.mark.parametrize('wrong', [None,'role','tree','commit','version'])
def test_identity_matches_both_pinned_inputs(tmp_path, monkeypatch, wrong):
    commit, tree = 'f'*40, 'c'*40
    for name in evidence.ROLES:
        (tmp_path/name).write_bytes(b'test')
    def run(args, **options):
        path, command = args
        assert command=='--studio-build-info' and options['timeout']==15
        row=dict(commit=commit,tree=tree,role=evidence.ROLES[path.name],version='0.1')
        if wrong and row['role']=='render':
            row[wrong]=None if wrong=='version' else 'wrong'
        return SimpleNamespace(stdout=json.dumps(row).encode())
    monkeypatch.setattr(evidence.subprocess,'run',run)
    if wrong:
        with pytest.raises(ValueError,match='Stale'):
            evidence.inspect(tmp_path,commit,tree)
    else:
        assert set(evidence.inspect(tmp_path,commit,tree))==set(evidence.ROLES)


def test_unlisted_experimental_and_incomplete_inputs_are_refused():
    evidence.verify_roles(evidence.NATIVE,evidence.ROLES)
    with pytest.raises(ValueError):
        evidence.verify_roles(evidence.NATIVE|{'experimental.exe'},evidence.ROLES)
    with pytest.raises(ValueError):
        evidence.verify_roles(evidence.NATIVE,{'twobyte-document.exe':{}})
