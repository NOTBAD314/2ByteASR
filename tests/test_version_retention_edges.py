"""A prune, a clock correction, and a remounted folder must not break a recovery promise."""
import time

import pytest

from tests.test_unified_document import session  # noqa: F401
from tests.test_version_protection import edited_frame, first_version
from twobyteasr.projects import version_service as service
from twobyteasr.projects import version_vault as vaults


def test_discard_survives_count_one_clock_skew_and_a_later_concurrent_save(session, tmp_path, monkeypatch):
    page, project, _ = session
    vault = vaults.Vault(tmp_path / 'local')
    policy = vault.options(dict(count=1))
    first = first_version(session, vault)
    raw = vault.read(first)[0]
    page.project_path = tmp_path / 'studio.2byteproj'
    page._versions_enabled = True
    later = vault.archive(raw, page.project_path, '快照', 'fast clock', when=time.time() + 1)
    vault.safeguard(later)
    monkeypatch.setattr(service, 'Vault', lambda: vault)
    key = service.keep_discarded(page, lambda text: None).result(10)
    other = vaults.Vault(vault.root)
    next_key = other.archive(raw, page.project_path, '快照', 'other', when=time.time() + 2)
    other.safeguard(next_key)
    other.prune(policy)
    assert next(row for row in other.list() if row['id'] == key)['pinned']
    assert vault.read(key) == vault.standby().read(key)
    # A deliberate unpin must still give control back to the retention policy.
    other.protect(key, False)
    other.prune(policy)
    assert key not in {row['id'] for row in vault.list()}
    assert vault.list() == vault.standby().list()


def test_same_letter_and_path_cannot_redirect_a_previous_mirror(session, tmp_path):
    vault = vaults.Vault(tmp_path / 'local')
    volume = tmp_path / 'volume'
    volume.mkdir()
    policy = vault.options(dict(count=1, external=str(volume)))
    original = first_version(session, vault)
    raw = vault.read(original)[0]
    volume.rename(tmp_path / 'unmounted')
    volume.mkdir()
    service.schedule_retry(vaults.Vault(vault.root)).result(10)
    assert not list(volume.iterdir()) and original in vault.pending_mirrors()
    # Choosing a different disk explicitly starts future backups there.
    vault.options(dict(external=str(volume)))
    other = vault.archive(raw, 'sample', '快照')
    vault.safeguard(other)
    service.retry_mirrors(vault)
    assert [r['id'] for r in vaults.external_vault(volume).list()] == [other]
    vault.prune(policy)
    assert original in vault.pending_mirrors()
    assert vault.read(original)[0] == vault.standby().read(original)[0] == raw
    volume.rename(tmp_path / 'second')
    (tmp_path / 'unmounted').rename(volume)
    service.retry_mirrors(vault)
    assert not vault.pending_mirrors()
    assert vaults.external_vault(volume).read(original)[0] == raw


def test_unconfirmed_offline_destination_is_not_bound_by_an_automatic_retry(session, tmp_path):
    vault = vaults.Vault(tmp_path / 'local')
    folder = tmp_path / 'offline'
    vault.options(dict(external=str(folder)))
    key = first_version(session, vault)
    folder.mkdir()
    service.retry_mirrors(vault)
    assert not list(folder.iterdir()) and key in vault.pending_mirrors()
    vault.options(dict(external=str(folder)))
    service.retry_mirrors(vault)
    assert not vault.pending_mirrors()
    assert vault.read(key) == vaults.external_vault(folder).read(key)


@pytest.mark.parametrize('damaged', ('primary', 'standby', 'both'))
def test_prune_refuses_a_corrupt_retained_version_even_with_healthy_tables(session, tmp_path, damaged):
    vault = vaults.Vault(tmp_path / 'local')
    key = first_version(session, vault)
    saved = vault.read(key)
    latest = vault.archive(edited_frame(saved[0], {'anchor_test': 'latest'}, {}), 'sample', '快照')
    vault.safeguard(latest)
    for name, store in (('primary', vault), ('standby', vault.standby())):
        if damaged not in (name, 'both'):
            continue
        with store.connect(True) as db:
            assert db.execute("""UPDATE blocks SET data=x'00' WHERE k=(
                SELECT k FROM refs WHERE id=? EXCEPT SELECT k FROM refs WHERE id=? LIMIT 1)""",
                (latest, key)).rowcount == 1
            vaults.check_catalog(db)
    with pytest.raises((ValueError, vaults.zlib.error)):
        vault.prune(dict(vaults.DEFAULTS, count=1))
    assert vault.read(key) == vault.standby().read(key) == saved
