"""Home, ASR and the legacy entry can arrive in any order in fresh processes."""
import importlib
from itertools import permutations
from pathlib import Path
import subprocess
import sys

import pytest


ENTRIES = (
    "twobyteasr.subtitle_rules.text_rules",
    "twobyteasr.subtitle_rules.grouping_quality",
    "twobyteasr.recognition.asr",
    "subtitle_core",
)


def _run_cold(code, *args):
    done = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code, *args], cwd=Path(__file__).resolve().parents[1],
        timeout=30, capture_output=True, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("order", tuple(permutations(ENTRIES)), ids=lambda names: "-".join(
    name.rsplit(".", 1)[-1] for name in names))
def test_cold_entry_order(order):
    code = """
import importlib
import sys
for name in sys.argv[1:]:
    module = importlib.import_module(name)
    if name == sys.argv[1] and name != "subtitle_core":
        assert "subtitle_core" not in sys.modules
    if name.endswith(".text_rules"):
        assert module.content_exact("你，好") == "你好"
        from twobyteasr.glossary.catalog_metadata import unmoved_user_rows
        rows = unmoved_user_rows({"terms": [{"source": "user_manual", "canonical": "甲"}]}, [])
        assert [row["to"] for row in rows] == ["甲"]
import subtitle_core as core
from twobyteasr.subtitle_rules import text_rules, grouping_quality
from twobyteasr.recognition import asr, transcript_data
assert core.transcribe_qwen_reference is asr.transcribe_qwen_reference
assert core.display_length is text_rules.display_length is grouping_quality.display_length
assert core.SubtitleCue is transcript_data.SubtitleCue is text_rules.SubtitleCue
assert core.RUNTIME_SETTINGS is asr.RUNTIME_SETTINGS
"""
    _run_cold(code, *order)


def test_core_reexports_every_declared_stage_symbol():
    import subtitle_core as core
    for stage in ("recognition.cache", "recognition.asr", "subtitle_rules.text_rules", "subtitle_rules.correction",
                  "subtitle_rules.segmentation", "subtitle_rules.timing", "subtitle_rules.output"):
        module = importlib.import_module("twobyteasr." + stage)
        for name in module.__all__:
            assert getattr(core, name) is getattr(module, name), (stage, name)


def test_category_list_uses_the_current_window_duration():
    from subtitle_core import SubtitleCue, repair_category_field_list_cues
    left, right = repair_category_field_list_cues([
        SubtitleCue(1, 10, 12, "什么新手场"), SubtitleCue(2, 12, 14, "中级场高级场")])
    assert (left.text, right.text) == ("什么", "新手场中级场高级场")
    assert (left.start, right.end) == (10, 14)
    assert left.end == right.start == pytest.approx(10 + 4 * 2 / 11)


def test_home_counts_personal_and_bundled_words_before_the_pipeline_starts(tmp_path):
    import json
    profile = {"terms": [{"canonical": "兔白", "source": "user_manual"},
                         {"canonical": "新词", "source": "official"}]}
    (tmp_path / "game_profiles.json").write_text(json.dumps({"profiles": {"fixture": profile}}), encoding="utf-8")
    code = """
from pathlib import Path
import sys
from twobyteasr.app.recognition_entry import HomeSummary
from twobyteasr.glossary.library_words import words_in_library
summary = HomeSummary(Path(sys.argv[1]), ({}, None, ()))
assert words_in_library(summary, 'fixture', 'fixture', page_built=False) == 2
assert "subtitle_core" not in sys.modules
from twobyteasr.subtitle_rules import text_rules, grouping_quality
assert text_rules.content_exact is grouping_quality.content_exact
assert "subtitle_core" not in sys.modules
"""
    _run_cold(code, str(tmp_path))


@pytest.mark.parametrize("asr_first", [True, False])
def test_home_and_asr_share_one_initial_settings_object(asr_first):
    code = """
from pathlib import Path
import sys
from twobyteasr.app.recognition_entry import RecognitionEntry
from twobyteasr.storage import settings
loads = []
original = settings.load_runtime_settings
def counted(*args, **kwargs):
    loads.append(1)
    return original(*args, **kwargs)
settings.load_runtime_settings = counted
if sys.argv[1] == "True":
    from twobyteasr.recognition import asr
entry = RecognitionEntry(Path.cwd(), "launcher", "fixture")
from twobyteasr.recognition import asr
import subtitle_core as core
assert entry.legacy.RUNTIME_SETTINGS is asr.RUNTIME_SETTINGS is core.RUNTIME_SETTINGS
assert len(loads) == 1, loads
"""
    _run_cold(code, str(asr_first))

def test_home_count_and_worker_start_can_overlap_without_import_retry(tmp_path):
    import json
    profile = {"terms": [{"canonical": "兔白", "source": "user_manual"},
                         {"canonical": "新词", "source": "official"}]}
    (tmp_path / "game_profiles.json").write_text(json.dumps({"profiles": {"fixture": profile}}), encoding="utf-8")
    code = """
from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
import sys
from twobyteasr.app import home_content
from twobyteasr.app.recognition_entry import HomeSummary
summary = HomeSummary(Path(sys.argv[1]), ({}, None, ()))
received, retried = [], []
home_content.time = SimpleNamespace(sleep=retried.append)
probe = SimpleNamespace(counted=SimpleNamespace(emit=lambda *args: received.append(args)))
ready = Barrier(4, timeout=5)
def run(name):
    ready.wait()
    if name == 'home':
        home_content.HomeContent._count_words(probe, 7, summary, {'fixture': 'fixture'}, False)
    else:
        importlib.import_module(name)
with ThreadPoolExecutor(max_workers=4) as pool:
    list(pool.map(run, ['home', 'twobyteasr.recognition.asr',
                        'twobyteasr.subtitle_rules.grouping_quality', 'subtitle_core']))
assert received == [(7, {'fixture': 2})] and retried == [], (received, retried)
"""
    _run_cold(code, str(tmp_path))
