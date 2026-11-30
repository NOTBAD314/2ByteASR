from pathlib import Path

import pytest

from twobyteasr.cover.cover_export_path import checked_export_path, suggested_export_path


@pytest.mark.parametrize(('project', 'source', 'expected'), [
    ('新的 工程・日本語 English', '底图.png', '新的 工程・日本語 English.png'),
    ('夜班.PNG.png.JpEg', '', '夜班.png'),
    ('草稿:秋/冬\\春*?"<>|\x01', '', '草稿_秋_冬_春_______.png'),
    ('NUL', '', '_NUL.png'),
    ('con .subtitle', '', '_con .subtitle.png'),
    ('LPT²', '', '_LPT².png'),
    ('...', '素材 .jpeg', '素材.png'),
    ('  ', '', '我的封面.png'),
])
def test_suggested_export_name(tmp_path, project, source, expected):
    assert suggested_export_path(str(tmp_path), project, source).name == expected


def test_long_unicode_name_uses_windows_utf16_budget(tmp_path):
    path = suggested_export_path(str(tmp_path), 'ゲーム🎮' * 400)
    assert path.parent == tmp_path
    assert path.stem and path.stem.startswith('ゲーム🎮')
    assert len(str(path).encode('utf-16-le')) // 2 < 260
    assert path.suffix == '.png'


def test_jpeg_uses_the_same_name_rules(tmp_path):
    path = suggested_export_path(str(tmp_path), '工程.PNG', suffix='.jpg')
    assert path == Path(tmp_path, '工程.jpg')


def test_edited_filename_preserves_unicode_and_infers_the_chosen_format(tmp_path):
    assert checked_export_path(str(tmp_path), '改名 日本語.01', '.png') == tmp_path / '改名 日本語.01.png'
    assert checked_export_path(str(tmp_path), '改名.JPEG', '.jpg') == tmp_path / '改名.JPEG'


@pytest.mark.parametrize('name', ['..', 'CON.txt', 'NUL.png', 'a:b', 'a/b', 'a\\b', 'a.', 'a '])
def test_edited_filename_does_not_escape_folder_or_write_a_device(tmp_path, name):
    with pytest.raises(ValueError):
        checked_export_path(str(tmp_path), name, '.png')
