"""The renderer's Chrome must start from the user-data cache on Windows (2026-12-14).

With two 64-digit hashes in the cache path the browser sat about 300 characters deep and Windows refused to start
it ("Failed to launch the browser process"); exports and previews from a source tree without renderer packages
failed. The cache names are shorter now, the browser is reached through the link's target instead of the view,
and a path Windows cannot start is named in plain words or replaced by the system browser.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from twobyteasr.rendering import advanced_renderer, platform_browser
from twobyteasr.rendering import renderer_environment as env


def _source(tmp_path):
    source = tmp_path / 'program' / 'renderer'
    source.mkdir(parents=True)
    (source / 'package-lock.json').write_text('{"lockfileVersion": 3}')
    (source / 'service.mjs').write_text('// renderer')
    return source


def test_cache_route_keeps_the_browser_under_the_windows_limit_for_a_long_user_name(tmp_path, monkeypatch):
    profile = Path('C:\\Users\\abcdefghijklmnopqrst\\AppData\\Local\\2ByteASR')    # a 20-letter user name
    monkeypatch.setattr(env, 'user_data_root', lambda: profile)
    source = _source(tmp_path)
    cache = env._cache_dir(source)
    for deps in (cache / 'dependencies', cache / ('dependencies-' + 'f' * 32)):
        view = cache / (env._source_version(source)[:env._NAME_DIGITS] + '-' + deps.name)
        through_view = platform_browser.bundled_browser(view, platform='win32')
        direct = platform_browser.bundled_browser(deps, platform='win32')
        assert len(str(through_view)) < platform_browser.WINDOWS_PATH_LIMIT, (len(str(through_view)), through_view)
        assert len(str(direct)) < len(str(through_view))


def test_view_link_target_is_where_the_browser_is_looked_up(tmp_path, monkeypatch):
    seen = []

    def readlink(path):
        seen.append(Path(path))
        return '\\\\?\\C:\\cache\\dependencies\\node_modules'

    monkeypatch.setattr(platform_browser.os, 'readlink', readlink)
    assert platform_browser.dependency_root(tmp_path / 'view') == Path('C:\\cache\\dependencies')
    assert seen == [tmp_path / 'view' / 'node_modules']
    monkeypatch.setattr(platform_browser.os, 'readlink', lambda path: '\\\\?\\UNC\\host\\share\\deps\\node_modules')
    assert platform_browser.dependency_root(tmp_path / 'view') == Path('\\\\host\\share\\deps')


def test_a_folder_without_a_link_is_its_own_dependency_root(tmp_path):
    (tmp_path / 'node_modules').mkdir()
    assert platform_browser.dependency_root(tmp_path) == tmp_path
    assert platform_browser.dependency_root(tmp_path / 'missing') == tmp_path / 'missing'


def test_export_browser_through_a_real_view_link(tmp_path, monkeypatch):
    deps = tmp_path / 'deps'
    browser = platform_browser.bundled_browser(deps)
    browser.parent.mkdir(parents=True)
    browser.write_bytes(b'browser')
    view = tmp_path / 'view'
    view.mkdir()
    try:
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(deps / 'node_modules'), str(view / 'node_modules'))
        else:
            (view / 'node_modules').symlink_to(deps / 'node_modules', target_is_directory=True)
    except OSError as error:                                   # a network share may refuse links
        pytest.skip(f'links are not available here: {error}')
    monkeypatch.setattr(platform_browser, 'system_browser', lambda: tmp_path / 'no-chrome.exe')
    monkeypatch.setattr(platform_browser, 'launchable', lambda path, **_: True)   # pytest's folder is deep; length has its own test
    chosen = advanced_renderer._export_browser(view, web=True)
    assert os.path.samefile(chosen, browser)
    assert 'view' not in chosen.parts                          # reached through the link's target, not the view


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows refuses long program paths')
def test_too_long_browser_path_uses_the_system_browser_or_says_why(tmp_path, monkeypatch):
    deep = tmp_path / ('x' * 240)
    system = tmp_path / 'chrome.exe'
    system.write_bytes(b'chrome')
    monkeypatch.setattr(platform_browser, 'system_browser', lambda: system)
    assert advanced_renderer._export_browser(deep, web=True) == system
    monkeypatch.setattr(platform_browser, 'system_browser', lambda: tmp_path / 'no-chrome.exe')
    with pytest.raises(RuntimeError, match='启动不了') as refused:
        advanced_renderer._export_browser(deep, web=True)
    assert 'TWOBYTEASR_RENDERER_CHROME' in str(refused.value)


def test_launchable_counts_only_on_windows():
    long_path = Path('C:\\' + 'x' * 300 + '\\chrome.exe')
    assert not platform_browser.launchable(long_path, platform='win32')
    assert platform_browser.launchable(long_path, platform='darwin')
    assert platform_browser.launchable(Path('C:\\short\\chrome.exe'), platform='win32')
