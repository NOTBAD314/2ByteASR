"""Verify cold imports and all user-facing W11 strings independent of the display language."""
import ast
import json
from pathlib import Path
import os
import re
import subprocess
import sys

import pytest

from scripts.i18n_locales import fields, load
from twobyteasr.i18n import translate

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("flag", ["", "0", "yes", "1 ", "1"])
def test_cold_entry_does_not_load_unrequested_features(tmp_path, flag):
    code = """
import json, sys
from twobyteasr.studio import ai_actions
from twobyteasr.app import task_center_ui
from twobyteasr.projects import studio_project
prefixes = ('overlap_', 'director_', 'speaker_vault', 'live_ingest', 'nextgen_', 'multimodal_context', 'visual_glossary')
loaded = sorted(k.split('.')[-1] for k in sys.modules if k.startswith('twobyteasr.') and k.split('.')[-1].startswith(prefixes))
print(json.dumps(['director' in ai_actions.BY_ID, loaded]))
"""
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(tmp_path / "cold"), TWOBYTEASR_ASR_NEXTGEN=flag)
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code], env=env, cwd=ROOT,
                            check=True, timeout=30, capture_output=True, encoding="utf8")
    registered, loaded = json.loads(result.stdout.strip().splitlines()[-1])
    assert registered == (flag == "1")
    # The activated catalog registers one lightweight callback.
    assert loaded == (["director_agent_ui", "nextgen_delivery"] if registered else [])


@pytest.mark.parametrize("language", ["en", "ja", "zh-Hant"])
def test_all_w11_ui_strings_have_real_catalog_entries(language):
    strings = {"多模态导演", "高能、运镜、声纹与画面词", "音量骤升", "语速激增", "疑似笑声", "疑似尖叫"}
    paths = [ROOT / "twobyteasr/app/live_ingest_ui.py", *(ROOT / "twobyteasr/studio").glob("director*.py")]
    for file in paths:
        for node in ast.walk(ast.parse(file.read_text("utf8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr"
                    and node.args and isinstance(node.args[0], ast.Constant)):
                strings.add(node.args[0].value)
    assert len(strings) > 180
    catalogue = load(language)
    for key in strings:
        assert key in catalogue
        assert fields(catalogue[key]) == fields(key)
        assert translate(key, language)
        if language == "en":
            assert not re.search("[一-鿿]", catalogue[key]), key
