"""設定：使用者改了什麼就存什麼；不能用的值要說出來，不可以安靜地換掉，也不可以連累別的設定。"""
import copy
import json

import pytest

from twobyteasr.storage import settings as store
from twobyteasr.storage.settings import DEFAULT_SETTINGS, load_runtime_settings, save_runtime_settings

EVERY = [(section, key) for section, values in DEFAULT_SETTINGS.items() if isinstance(values, dict) for key in values]


def candidates(value):
    """每種設定都試幾個新值：相反的開關、大一點與小一點的數字、別的文字。"""
    if isinstance(value, bool):
        return [not value]
    if isinstance(value, int):
        return [value + 1, max(0, value - 1), value * 2 or 7]
    if isinstance(value, str):
        return ["別的內容", "off", "zh-Hant"]
    if isinstance(value, list):
        return [["game", "公司"]]
    return [{"game": "one-way"}]


# 存的時候會整理成等價寫法的欄位
TIDIED = {("models", "oss_prefix"), ("models", "speaker_source"), ("subtitle_language", "recognition_language")}


@pytest.mark.parametrize("section, key", EVERY, ids=[f"{section}.{key}" for section, key in EVERY])
def test_a_changed_setting_survives_a_restart_or_is_explained(tmp_path, section, key):
    for number, value in enumerate(candidates(DEFAULT_SETTINGS[section][key])):
        wanted = copy.deepcopy(DEFAULT_SETTINGS)
        wanted[section][key] = value
        saved, _, warnings = save_runtime_settings(wanted, tmp_path)
        loaded, _, later = load_runtime_settings(tmp_path)
        assert loaded == saved and later == [], "已經存好的設定，下次讀取不應再變"
        if loaded[section][key] != value and (section, key) not in TIDIED:
            assert any(key in warning for warning in warnings), f"{value!r} 被換成 {loaded[section][key]!r} 卻沒有說明"
        for other, name in EVERY:
            if (other, name) != (section, key):
                assert loaded[other][name] == DEFAULT_SETTINGS[other][name], f"改 {key} 連帶改了 {name}"


def test_most_settings_really_accept_another_value(tmp_path):
    """避免上一個測試因為「全部都被拒絕」而空過。"""
    kept = 0
    for section, key in EVERY:
        for value in candidates(DEFAULT_SETTINGS[section][key]):
            wanted = copy.deepcopy(DEFAULT_SETTINGS)
            wanted[section][key] = value
            if save_runtime_settings(wanted, tmp_path)[0][section][key] == value:
                kept += 1
                break
    assert kept > len(EVERY) * .75


@pytest.mark.parametrize("supplied, expected", [(1, 300), (300, 300), (4000, 4000), (604_800, 604_800), (9_999_999, 604_800), ("壞值", 86_400), (None, 86_400)])
def test_the_link_lifetime_stays_within_what_the_service_allows(tmp_path, supplied, expected):
    path = tmp_path / store.SETTINGS_FILENAME
    path.write_text(json.dumps({"models": {"oss_signed_url_ttl": supplied}}), "utf-8")
    assert load_runtime_settings(tmp_path)[0]["models"]["oss_signed_url_ttl"] == expected


@pytest.mark.parametrize("damage", [{"models": "不是一組設定"}, {"switches": []}, {"ui": None}])
def test_one_damaged_section_does_not_reset_the_others(tmp_path, damage):
    wanted = copy.deepcopy(DEFAULT_SETTINGS)
    wanted["performance"]["render_cache_gib"] = 9
    (tmp_path / store.SETTINGS_FILENAME).write_text(json.dumps({**wanted, **damage}, ensure_ascii=False), "utf-8")
    loaded, _, warnings = load_runtime_settings(tmp_path)
    section, = damage
    assert loaded["performance"]["render_cache_gib"] == 9 and loaded[section] == DEFAULT_SETTINGS[section]
    assert any(section in warning for warning in warnings)


def test_a_file_that_cannot_be_read_is_reported_and_kept(tmp_path):
    path = tmp_path / store.SETTINGS_FILENAME
    assert "not found" in load_runtime_settings(tmp_path)[2][0]
    path.write_bytes(b'{"models": {"asr_backend"')
    loaded, _, warnings = load_runtime_settings(tmp_path)
    assert loaded == DEFAULT_SETTINGS and "could not be read" in warnings[0]
    assert path.read_bytes() == b'{"models": {"asr_backend"' or list(tmp_path.glob("*damaged*")), "壞掉的檔案要留著"


@pytest.fixture
def moved(tmp_path, monkeypatch):
    """舊版把設定放在程式旁邊；新版放在使用者資料夾。"""
    old, new = tmp_path / "程式" / store.SETTINGS_FILENAME, tmp_path / "使用者資料" / "設定"
    old.parent.mkdir()
    monkeypatch.setattr(store, "stable_settings_root", lambda: new)
    monkeypatch.setattr(store, "_legacy_settings_candidates", lambda: [old])
    return old, new / store.SETTINGS_FILENAME


@pytest.mark.parametrize("ready", [False, True], ids=["first start", "folder already there"])
@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"], ids=["plain", "saved by Notepad"])
def test_settings_from_an_older_version_move_along(moved, ready, bom):
    old, new = moved
    if ready:
        new.parent.mkdir(parents=True)
    raw = bom + json.dumps({"performance": {"render_cache_gib": 11}, "將來的欄位": 1}, ensure_ascii=False).encode()
    old.write_bytes(raw)
    assert load_runtime_settings()[0]["performance"]["render_cache_gib"] == 11
    assert new.read_bytes() == raw and old.read_bytes() == raw, "原樣搬過去，舊的留著"
    assert not [p for p in new.parent.iterdir() if p.suffix == ".tmp"], "暫存檔要收乾淨"
    old.write_text('{"performance": {"render_cache_gib": 99}}', "utf-8")
    assert load_runtime_settings()[0]["performance"]["render_cache_gib"] == 11, "搬過一次就不再被舊檔蓋掉"


@pytest.mark.parametrize("raw", [b"{ half", b"[1, 2]", b"\xff\xfe\x00"], ids=["cut off", "not settings", "not text"])
def test_damaged_old_settings_never_become_the_new_ones(moved, raw):
    old, new = moved
    old.write_bytes(raw)
    with pytest.raises(RuntimeError, match="旧设置保留"):
        load_runtime_settings()
    assert not new.exists() and old.read_bytes() == raw


def test_a_disk_error_while_moving_leaves_no_half_file(moved, monkeypatch):
    old, new = moved
    old.write_text('{"performance": {"render_cache_gib": 11}}', "utf-8")

    def full(_descriptor):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(store.os, "fsync", full)
    with pytest.raises(RuntimeError):
        load_runtime_settings()
    assert not new.exists() and old.is_file() and list(new.parent.iterdir()) == []
