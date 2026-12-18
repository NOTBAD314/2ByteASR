from pathlib import Path
import hashlib
import json
import pytest
from twobyteasr.caption_design import title_fonts as t, web_theme_fonts as wf

ROOT = Path(__file__).resolve().parents[1]


def test_title_font_sources():
    for family, (file, _) in t.BUNDLED.items():
        rec = t.manifest()[file]
        for name, key in ((file, 'sha256'), (rec['license_file'], 'license_sha256')):
            for folder in ['assets/fonts', 'renderer/public/fonts']:
                assert hashlib.sha256((ROOT/folder/name).read_bytes()).hexdigest() == rec[key]
        assert family in wf.FONT_FILES
        assert rec['license_file'] in (ROOT/'THIRD_PARTY_NOTICES.md').read_text('utf8')


def test_whole_sentence_fallback():
    full = t.coverage_for("ZCOOL XiaoWei")
    missing = full - t.coverage_for("Zhuque Fangsong")
    code = next((c for c in sorted(missing) if 0x4e00 <= c < 0x9fff), None)
    if code is None:
        code = next(c for c in sorted(t.coverage_for("Source Han Serif SC") - t.coverage_for("Zhuque Fangsong")) if 0x4e00 <= c < 0x9fff)
    text = '星海' + chr(code)
    chosen = t.family_for("zhuque", text)
    assert chosen != "Zhuque Fangsong"
    assert set(map(ord,text)) <= t.coverage_for(chosen)
    assert t.family_for("zhuque","星海") == "Zhuque Fangsong"
    assert t.family_for("orbitron", "ABC 123") == "Orbitron"
    assert t.family_for("oxanium", "星海 ABC") != "Oxanium"
    source = dict(appearance=dict(fontFamily="Zhuque Fangsong"))
    assert t.resolve_theme(source, '星海') is source
    assert t.resolve_theme(source, text)['appearance']['fontFamily'] == chosen
    assert source['appearance']['fontFamily']=="Zhuque Fangsong"
    with pytest.raises(ValueError):
        t.family_for("zhuque", chr(0x10ffff))


def test_optional_font_rejects_invalid_download(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(t, 'get_runtime_paths', lambda: SimpleNamespace(cache_root=tmp_path))
    path = tmp_path/'test.ttf'
    monkeypatch.setattr(t,'wenkai_path',lambda:path)
    path.write_bytes(b'old')
    assert not t.wenkai_installed()
    class Download:
        def __enter__(self): return self
        def __exit__(self,*e): pass
        def raise_for_status(self): pass
        def iter_content(self,chunk_size):yield b'truncated'
    import requests
    monkeypatch.setattr(requests,'get', lambda *a,**k:Download())
    with pytest.raises(ValueError):
        t.install_wenkai()
    assert path.read_bytes()==b'old'
    assert len(list(tmp_path.iterdir()))==1


def test_wenkai_localized_browser_family():
    diagnostics = dict(rendered_fonts=[dict(fonts=[dict(familyName="霞鶩文楷",glyphCount=4)])])
    assert not wf.font_use_receipt("LXGW WenKai", diagnostics)["warning"]
    assert wf.font_use_receipt("Orbitron", diagnostics)["warning"]
