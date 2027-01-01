"""Retired paths are kept out even on an older builder. Current compatibility stays live."""
from pathlib import Path
from types import SimpleNamespace

from twobyteasr.diagnostics.build_identity import is_current_delivery_file


def test_delivery_has_no_retired_control_or_temporary_output():
    for path in ('twobyteasr/acceptance/container_preview.py', 'twobyteasr/acceptance/ultra_acoustics.py',
                 'twobyteasr/projects/recovery_source_review.py', 'twobyteasr/studio/rough_cut_ui.py',
                 'twobyteasr/studio/rough_review.py', 'outputs/roughcut-20261204/batch-forty.json'):
        assert not is_current_delivery_file(path)
        assert not is_current_delivery_file(path.replace('/', '\\'))
        assert not (Path(__file__).resolve().parents[1] / path).exists()
    for path in ('twobyteasr/studio/studio_autocut.py', 'twobyteasr/studio/cut_panel.py',
                 'twobyteasr/studio/rough_cut_guard.py', 'twobyteasr/acceptance/cut_panel_audit.py'):
        assert is_current_delivery_file(path)


def test_active_shelf_keeps_shared_selectors():
    folder = Path(__file__).resolve().parents[1] / 'twobyteasr/design'
    sheets = '\n'.join((folder / name).read_text('utf8')
                       for name in ('studio_theme.py', 'studio_qss.py', 'surface_qss.py'))
    for name in ('projectListRow', 'projectCardCover', 'projectRowStatus', 'projectGridHost', 'resumeProject',
                 'projectLibraryTitle', 'projectViewButton', 'recentProjectCard', 'libraryManageAction'):
        assert '#' + name not in sheets
    for name in ('studioEmptyState', 'projectLibrarySubtitle', 'projectLibrarySearch', 'hubPrimary',
                 'projectSort', 'libraryManageCount', 'libraryManageBar', 'projectRangeBar'):
        assert '#' + name in sheets


def test_snapshot_skips_legacy_profiles_without_chaining(monkeypatch):
    from twobyteasr.glossary import domain_terms as aliases, terminology
    import subtitle_core
    from tests.test_terminology_resolution import facade, confirmed
    from twobyteasr.recognition.transcript_data import SpeechSegment
    snapshot = terminology.snapshot_glossaries(facade([confirmed('蓝鲸', '青鲸')]), ['valorant-id'])
    ctx = SimpleNamespace(glossary_snapshot=snapshot, discovered_terms=set())
    for owner in (aliases, subtitle_core):
        monkeypatch.setattr(owner, 'get_runtime_context', lambda: ctx)
    calls = []
    monkeypatch.setattr(aliases, 'load_game_profiles', lambda: calls.append(True) or {
        '旧词库': dict(title_triggers=['海边'], terms=[dict(canonical='青鲸', confirmed=True, aliases=['蓝鲸'])])})
    line = SpeechSegment(1, 0., 2., '蓝鲸', .95, [])
    aliases.apply_title_profile_aliases([line], '海边散步')
    assert line.text == '青鲸' and not calls
    assert len(line.caption_arbitration['terminology_normalization']) == 1
    assert subtitle_core.apply_active_canonical_replacements(line.text) == '青鲸'
    ctx.glossary_snapshot = None
    line.text = '蓝鲸'
    aliases.apply_title_profile_aliases([line], '其他')
    assert line.text == '蓝鲸'
    aliases.apply_title_profile_aliases([line], '海边散步')
    assert line.text == '青鲸' and '青鲸' in ctx.discovered_terms and len(calls) == 2


def test_legacy_special_cases_read_pairs_once(monkeypatch):
    import subtitle_core
    calls = []
    monkeypatch.setattr(subtitle_core, 'active_canonical_replacements',
                        lambda: calls.append(True) or (('爆米花', '爆米花爆破'),))
    assert subtitle_core.apply_active_canonical_replacements('爆米花爆破和爆米花，刮一层寄生') == '爆米花爆破和爆米花爆破，挂一层寄生'
    assert calls == [True]
