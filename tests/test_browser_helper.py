import io
import json
from pathlib import Path
import struct
import time
import zipfile

import pytest

from twobyteasr.app.browser_link_protocol import NATIVE_LIMIT, public_protocol, serve, validate
from twobyteasr.media.link_authorization import from_browser, from_netscape, private_request_directory


URL = "https://www.youtube.com/watch?v=zC88fer6JCA"
COOKIE = dict(domain=".youtube.com", path="/", secure=True, expires=0, name="YSC",
              value="fictional_test_value", http_only=True)
ROOT = Path(__file__).resolve().parents[1]


def frame(payload):
    data = json.dumps(payload).encode()
    return io.BytesIO(struct.pack("<I", len(data)) + data)


@pytest.mark.parametrize("version", [1, 2])
def test_browser_contact_keeps_the_browser_name_when_negotiating_protocol(version):
    ping = dict(version=version, action="ping", browser="Brave")
    assert validate(ping, allow_ping=True) == ping
    with pytest.raises(ValueError):
        validate({**ping, "browser": "unknown"}, allow_ping=True)


def test_manifest_pins_the_packaged_extension_public_key():
    import base64
    import hashlib
    extension = json.loads((ROOT / "assets/browser-helper/manifest.json").read_bytes())
    host = json.loads((ROOT / "assets/browser-helper-host.json").read_bytes())
    letter_id = "".join(chr(97 + int(n, 16)) for n in hashlib.sha256(base64.b64decode(extension["key"])).hexdigest()[:32])
    assert host["allowed_origins"] == [f"chrome-extension://{letter_id}/"]
    assert letter_id == "gnhdebdclianhhghhomcankgbbapkkom"
    assert host["path"] == "../2ByteASR.exe"
    assert extension["version"] == "0.3.1"
    assert set(extension["optional_host_permissions"]) == {
        "*://*.youtube.com/*", "*://*.bilibili.com/*"}
    assert "cookies" not in extension["permissions"]


def test_chromium_archive_is_reproducible_and_loadable_from_its_root():
    import hashlib
    from twobyteasr.app.browser_helper_release import chromium_archive

    name, payload, release = chromium_archive(ROOT / "assets")
    assert (name, payload, release) == chromium_archive(ROOT / "assets")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert set(archive.namelist()) == set(release["files"]) | {"RELEASE.json"}
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["manifest_version"] == 3
        assert "browser_specific_settings" not in manifest
        assert manifest["background"] == {"service_worker": "worker.js", "type": "module"}
        assert name.endswith(f'-v{manifest["version"]}.zip')
        for path, entry in release["files"].items():
            assert hashlib.sha256(archive.read(path)).hexdigest() == entry["sha256"]
    assert b"PRIVATE KEY" not in payload


def test_protocol_two_rejects_expired_requests_and_keeps_legacy_modes_separate():
    now = int(time.time())
    request = dict(version=2, action="download", url=URL, mode="audio",
                   request_id="a" * 32, issued_at=now)
    assert validate(request) == request
    for change in ({"issued_at": now - 61}, {"issued_at": now + 7}, {"request_id": "missing"}):
        with pytest.raises(ValueError):
            validate({**request, **change})
    with pytest.raises(ValueError):
        validate(dict(version=1, action="download", url=URL, mode="audio"))
    sink = io.BytesIO()
    serve(frame(dict(version=99, action="ping")), sink,
          lambda value: pytest.fail("Unsupported protocol must not deliver messages"))
    assert json.loads(sink.getvalue()[4:]) == {"ok": False, "code": "incompatible", "protocol": 2}


def test_bilibili_parts_and_generic_public_links_use_the_existing_wire_format():
    message = dict(version=1, action="download", mode="both")
    source = "https://m.bilibili.com/video/BV1az421X7jh?p=3&from=share"
    assert validate(dict(message, url=source))["url"] == "https://www.bilibili.com/video/BV1az421X7jh?p=3"
    generic = "https://example.org/media/demo.mp4"
    assert validate(dict(message, url=generic))["url"] == generic
    with pytest.raises(ValueError):
        validate(dict(message, url=generic, cookies=[dict(COOKIE, domain=".example.org")]))
    cookies = [dict(COOKIE, domain=".bilibili.com")]
    assert validate(dict(message, url=source, cookies=cookies))["cookies"] == cookies


def test_firefox_native_registration_is_bound_to_the_installed_manifest():
    from twobyteasr.app.browser_native_host import allowed_launch

    chromium = json.loads((ROOT / "assets/browser-helper-host.json").read_bytes())
    gecko = json.loads((ROOT / "assets/browser-helper/manifest.json").read_bytes())["browser_specific_settings"]["gecko"]
    firefox = json.loads((ROOT / "assets/browser-helper-host-firefox.json").read_bytes())
    assert firefox["name"] == chromium["name"] == "org.twobyteasr.helper"
    assert firefox["allowed_extensions"] == [gecko["id"]] == ["helper@twobyteasr.local"]
    assert gecko["data_collection_permissions"] == {
        "required": ["browsingActivity"],
        "optional": ["authenticationInfo", "websiteContent"],
    }
    manifest = ROOT / "assets/browser-helper-host-firefox.json"
    assert allowed_launch(ROOT, [str(manifest), gecko["id"]]) == "firefox"
    assert not allowed_launch(ROOT, [str(manifest), "other@example.org"])
    assert not allowed_launch(ROOT, [str(manifest.with_name("fake.json")), gecko["id"]])
    assert allowed_launch(ROOT, [chromium["allowed_origins"][0], "--parent-window=0"]) == "chromium"


def test_chrome_and_brave_use_the_shared_windows_registration(tmp_path, monkeypatch):
    from contextlib import nullcontext
    import sys
    from types import SimpleNamespace
    from twobyteasr.app import browser_helper_setup as setup

    manifest = tmp_path / "assets" / "browser-helper-host.json"
    manifest.parent.mkdir()
    manifest.touch()
    (tmp_path / "2ByteASR.exe").touch()
    paths = {
        name: rf"Software\{setup.BROWSERS[name][0]}\NativeMessagingHosts\{setup.HOST_NAME}"
        for name in ("Chrome", "Brave")
    }
    values = {paths["Brave"]: str(manifest)}

    def open_key(_hive, path):
        if path not in values:
            raise FileNotFoundError(path)
        return nullcontext(path)

    registry = SimpleNamespace(
        HKEY_CURRENT_USER=object(),
        REG_SZ=1,
        OpenKey=open_key,
        QueryValueEx=lambda path, _name: (values[path], 1),
        CreateKey=lambda _hive, path: nullcontext(path),
        SetValueEx=lambda path, _name, _reserved, _type, value: values.update({path: value}),
        DeleteKey=lambda _hive, path: values.pop(path),
    )
    monkeypatch.setattr(setup, "os", SimpleNamespace(name="nt"))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    assert not setup.registration(tmp_path, "Brave")
    assert setup.registration(tmp_path, "Brave", change="install")
    assert values == dict.fromkeys(paths.values(), str(manifest))
    assert setup.registration(tmp_path, "Chrome")
    assert setup.registration(tmp_path, "Brave")
    values[paths["Brave"]] = str(tmp_path / "another-installation.json")
    assert not setup.registration(tmp_path, "Chrome", change="remove")
    assert values == {paths["Brave"]: str(tmp_path / "another-installation.json")}


def test_rejects_other_sites_credentials_unknown_fields_and_oversized_input():
    message = dict(version=1, action="download", url=URL, mode="both")
    for changes in [dict(url="file:///C:/private"), dict(url="https://www.youtube.com@other.test/watch?v=zC88fer6JCA"),
                    dict(url=URL.replace("www.youtube.com", "youtube.com.attacker.test")),
                    dict(path="C:/private"), dict(cookies=[dict(COOKIE, domain=".other.test")])]:
        with pytest.raises(ValueError):
            validate(dict(message, **changes))
    sink = io.BytesIO()
    serve(io.BytesIO(struct.pack("<I", NATIVE_LIMIT + 1)), sink, lambda value: pytest.fail("invalid request delivered"))
    assert json.loads(sink.getvalue()[4:])["code"] == "invalid_message"
    assert public_protocol("2byteasr://video/zC88fer6JCA?mode=subtitles")["url"] == URL
    with pytest.raises(ValueError):
        public_protocol("2byteasr://video/zC88fer6JCA?cookie=x")


def test_native_reply_omits_payload_and_window_scope_can_be_revoked():
    message = dict(version=1, action="download", url=URL, mode="both", cookies=[COOKIE])
    sink = io.BytesIO()
    observed = []
    serve(frame(message), sink, lambda value: (observed.append(value), {"ok": True})[1])
    wire_response = sink.getvalue()
    assert struct.unpack("<I", wire_response[:4])[0] == len(wire_response[4:])
    assert b"fictional_test_value" not in wire_response
    auth = from_browser(URL, observed[0]["cookies"])
    assert auth.netscape(URL)
    assert not auth.netscape(URL.replace("zC88fer6JCA", "BaW_jenozKc"))
    auth.revoke()
    assert not auth.netscape(URL)


@pytest.mark.parametrize("value", ['quoted,"cookie"', "one,two", '"quoted"'])
def test_browser_cookie_keeps_comma_and_quote_in_one_netscape_field(value):
    cookies = [dict(COOKIE, value=value, secure=False)]
    auth = from_browser(URL, cookies)
    line = auth.netscape(URL).decode("ascii").splitlines()[1]
    assert line.split("\t") == ["#HttpOnly_.youtube.com", "TRUE", "/", "FALSE", "0", "YSC", value]
    assert auth.jar(URL)


@pytest.mark.parametrize("value", ["x\ty", "x\ry", "x\ny", "x\x00y", "x\x1fy", "x\x7fy"])
def test_browser_cookie_rejects_control_characters(value):
    cookies = [dict(COOKIE, value=value)]
    with pytest.raises(ValueError):
        from_browser(URL, cookies)
    sink = io.BytesIO()
    serve(frame(dict(version=1, action="download", url=URL, mode="both", cookies=cookies)),
          sink, lambda _: pytest.fail("Unsafe request delivered"))
    assert json.loads(sink.getvalue()[4:]) == {"ok": False, "code": "invalid_message"}


@pytest.mark.parametrize("code", ["desktop_busy", "desktop_unavailable"])
def test_native_reply_passes_through_desktop_failure(code):
    sink = io.BytesIO()
    serve(frame(dict(version=1, action="download", url=URL, mode="both")),
          sink, lambda _: {"ok": False, "code": code})
    assert json.loads(sink.getvalue()[4:]) == {"ok": False, "code": code}


@pytest.mark.parametrize("accepted, code", [(True, "queued"), (False, "desktop_busy")])
def test_native_host_gives_running_desktop_time_to_ack(monkeypatch, accepted, code):
    import sys
    from unittest.mock import Mock
    from PySide6 import QtCore
    from twobyteasr.app import browser_native_host, single_instance

    request = dict(version=1, action="download", url=URL, mode="both")
    source, sink = frame(request), io.BytesIO()
    origin = "chrome-extension://gnhdebdclianhhghhomcankgbbapkkom/"
    guard = Mock()
    guard.forward_browser.return_value = accepted
    guard._live_owner_responds.return_value = True
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(QtCore, "QCoreApplication", Mock())
    monkeypatch.setattr(single_instance, "SingleInstanceGuard", Mock(return_value=guard))
    monkeypatch.setattr(browser_native_host, "_std_binary", lambda index, *_: {-10: source, -11: sink}[index])
    assert browser_native_host.run(ROOT, [origin]) == 0
    assert guard.forward_browser.call_args.args == (request,)
    assert 2500 <= guard.forward_browser.call_args.kwargs["timeout_ms"] <= 3000
    assert json.loads(sink.getvalue()[4:]) == {"ok": accepted, "code": code}


def test_netscape_discards_unrelated_domains_and_private_temp_cleans_up():
    raw = (b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tYSC\tordinary_test\n"
           b".other.test\tTRUE\t/\tTRUE\t0\tsecret\tunrelated_test\n")
    auth = from_netscape(URL, raw)
    material = auth.netscape(URL)
    assert b"ordinary_test" in material and b"unrelated_test" not in material
    with private_request_directory() as directory:
        path = directory / "cookies.txt"
        path.write_bytes(material)
    assert not directory.exists()


def test_firefox_profile_read_only_selects_one_site_and_default_container(tmp_path):
    import sqlite3
    from twobyteasr.app.browser_profiles import load_firefox_site
    path = tmp_path / "cookies.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE moz_cookies (host, path, isSecure, expiry, name, value, isHttpOnly, originAttributes)")
        db.executemany("INSERT INTO moz_cookies VALUES (?, '/', 1, 0, ?, ?, 1, ?)", [
            (".youtube.com", "YSC", "chosen_test_site", ""),
            (".youtube.com", "YSC", "other_container", "^userContextId=2"),
            (".example.net", "test", "other_site", ""),
        ])
    before = path.read_bytes()
    result = load_firefox_site(URL, path)
    assert b"chosen_test_site" in result.netscape(URL)
    assert b"other_container" not in result.netscape(URL)
    assert b"other_site" not in result.netscape(URL)
    assert path.read_bytes() == before


def test_browser_download_asks_before_guessing_between_author_tracks(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.app.browser_link_intake import enqueue
    from twobyteasr.media.link_catalog import video_catalog

    tracks = {"en": [dict(ext="json3", url="https://www.youtube.com/api/timedtext?lang=en")],
              "de": [dict(ext="json3", url="https://www.youtube.com/api/timedtext?lang=de")]}
    catalog = video_catalog(dict(id="zC88fer6JCA", subtitles=tracks, automatic_captions={}))
    choices = []
    controller = SimpleNamespace(dialog=SimpleNamespace(preferences={}),
                                 offer_browser_choices=lambda *parts: choices.append(parts))
    assert enqueue(controller, (catalog, "both", None, {}, "")) is None
    assert choices == [(catalog, "both", None)]


def test_browser_intake_uses_the_same_proxy_for_analysis_and_enqueue(tmp_path):
    import threading
    from collections import deque
    from types import SimpleNamespace
    from unittest.mock import Mock
    from twobyteasr.app.browser_link_intake import enqueue, receive
    from twobyteasr.media.link_catalog import video_catalog

    catalog = video_catalog(dict(id="zC88fer6JCA", subtitles={}, automatic_captions={},
        formats=[dict(format_id="mp4", vcodec="avc1", acodec="aac", height=720, ext="mp4")]))
    engine = Mock()
    engine.analyze.return_value = catalog
    network = Mock(return_value={"proxy": "http://127.0.0.1:7890", "cookie_file": "unrelated.txt"})
    started = Mock()
    schedule = Mock()
    controller = SimpleNamespace(_closed=False, _browser_active=False, _browser_pending=deque(),
        _browser_cancel=threading.Event(), _background=started, network=network, engine=engine,
        dialog=SimpleNamespace(preferences={}), context=lambda: {"project_id": "open-project"},
        directory=lambda: str(tmp_path), enqueue=schedule)

    assert receive(controller, dict(url=URL, mode="video", cookies=[COOKIE]))
    work = started.call_args.args[2]
    network.return_value = {"proxy": "http://127.0.0.1:9999"}
    enqueue(controller, work())
    assert engine.analyze.call_args.kwargs["proxy"] == schedule.call_args.kwargs["proxy"] == "http://127.0.0.1:7890"
    assert engine.analyze.call_args.kwargs["cookie_file"] is schedule.call_args.kwargs["cookie_file"]
    assert not schedule.call_args.args[2]["auto_import"]
