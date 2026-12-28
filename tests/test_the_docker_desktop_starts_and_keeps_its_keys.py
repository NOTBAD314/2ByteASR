"""Docker 版：桌面要開得起來、存得了金鑰、找得到映像裡的 Python，並且只提供這個映像真的跑得動的模型。

這些接點在 0.8.2 之後不見了。每一項都在「Docker」和「一般 Linux」兩種情況各看一次：一般電腦的行為不可以跟著變。
程式照 Dockerfile 設的 ``TWOBYTEASR_CONTAINER=1`` 認出自己在容器裡；有些選擇在載入時就決定，所以另開一個程序問。
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Docker 版只在 Linux 上跑")


# As the program itself leaves (quick_start.py). Taking a window apart while Python shuts down can hang or crash.
LEAVE = """
import os, sys
sys.stdout.flush()
os._exit(0)
"""


def ask(folder, code, *, container=True, **named):
    """What a fresh program answers: the last line it prints, as JSON."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(("TWOBYTEASR_", "2BYTEASR_"))}
    env.update({"QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(folder),
                "LOCALAPPDATA": str(folder / "local"), "XDG_CONFIG_HOME": str(folder / "xdg"),
                "2BYTEASR_USER_DATA_ROOT": str(folder / "config"), "2BYTEASR_MODEL_ROOT": str(folder / "models"),
                "2BYTEASR_RUNTIME_ROOT": str(folder / "config" / "runtimes"), **named})
    if container:
        env["TWOBYTEASR_CONTAINER"] = "1"
    run = subprocess.run([sys.executable, "-c", "import json\n" + code + LEAVE], env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_the_first_start_writes_settings_the_program_reads_back(tmp_path):
    answer = ask(tmp_path, """
from twobyteasr.container.launch import configure, seed_settings
configure(); seed_settings()
from twobyteasr.storage.settings import load_runtime_settings, project_settings_path
models = load_runtime_settings()[0]["models"]
print(json.dumps([project_settings_path().is_file(), models["primary_asr_backend"], models["firered_asr_backend"], models["qwen_asr_backend"]]))
""")
    assert answer == [True, "api", "qwen_aligner", "off"]


def test_every_module_the_launcher_and_the_downloader_name_exists():
    """The hooks broke when modules moved; nothing noticed, because each is imported only when it is used."""
    import importlib
    for path in (ROOT / "twobyteasr" / "container").glob("*.py"):
        for module, names in re.findall(r"^\s*from (twobyteasr[\w.]*) import ([\w, ]+)", path.read_text("utf8"), re.M):
            loaded = importlib.import_module(module)
            assert not [name for name in names.replace(" ", "").split(",") if not hasattr(loaded, name)], (path.name, module)


KEYS = """
from twobyteasr.providers import llm_config as config
config.save_api_key_for("mosi_moss_pro", "https://api.mosi.cn/v1", "test-only-not-a-real-key")
"""


def test_a_key_is_kept_encrypted_and_read_by_the_next_start(tmp_path):
    ask(tmp_path, KEYS + "print(1)")
    value, label = ask(tmp_path, "from twobyteasr.providers import llm_config as config\n"
                                 "print(json.dumps(config.read_asr_api_key('mosi_moss_pro', 'https://api.mosi.cn/v1')))")
    assert value == "test-only-not-a-real-key" and "Docker" in label and "Windows" not in label
    kept = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert kept and not [path for path in kept if b"test-only-not-a-real-key" in path.read_bytes()]


def test_an_ordinary_linux_still_refuses_to_keep_keys(tmp_path):
    answer = ask(tmp_path, """
from twobyteasr.providers import llm_config as config
try:
    config.save_api_key_for("mosi_moss_pro", "https://api.mosi.cn/v1", "test-only-not-a-real-key"); print(json.dumps("kept"))
except RuntimeError: print(json.dumps("refused"))
""", container=False)
    assert answer == "refused"


def test_what_the_program_says_about_keys_names_docker(tmp_path):
    say = "from twobyteasr.providers.llm_config import credential_storage_notice\nprint(json.dumps(credential_storage_notice()))"
    assert "Docker" in ask(tmp_path, say) and "Windows" not in ask(tmp_path, say)
    assert "Docker" not in ask(tmp_path, say, container=False)


@pytest.mark.parametrize("container", [True, False])
def test_the_python_of_the_image_is_found_only_in_the_image(tmp_path, container):
    """It lies in /opt, outside the user's folder, where an installed program accepts no other Python."""
    answer = ask(tmp_path, """
from twobyteasr.system.runtime_registry import resolve_runtime_python
print(json.dumps([resolve_runtime_python("main"), resolve_runtime_python("moss")]))
""", container=container, TWOBYTEASR_MAIN_PYTHON=sys.executable)
    assert bool(answer[0]) is container and answer[1] == ""
    if container:
        assert Path(answer[0]).samefile(sys.executable)


WORKSHOP = """
from twobyteasr.local_models import model_workshop as workshop
seen = [model for model in workshop.MODELS if workshop.model_platform_available(model)]
print(json.dumps([sorted(model.key for model in seen if not model.api_preset), sorted(model.key for model in seen if model.api_preset),
                  sorted(model.key for model in workshop.MODELS if model.recommended),
                  sorted({key for model in seen if not model.api_preset for key in model.install_keys})]))
"""


def test_the_workshop_offers_what_the_image_can_run(tmp_path):
    from twobyteasr.container.models import SUPPORTED_MODELS
    local, cloud, recommended, keys = ask(tmp_path, WORKSHOP)
    assert {"qwen_aligner", "whisper", "paraformer", "sensevoice", "funasr_nano"} <= set(local) and "mosi_moss_pro" in cloud
    assert not {"moss", "firered", "qwen_local"} & set(local) and set(keys) <= SUPPORTED_MODELS
    assert recommended == ["mosi_moss_pro", "qwen_aligner"]
    everywhere, cloud_everywhere, others, _keys = ask(tmp_path, WORKSHOP, container=False)
    assert "moss" in everywhere and cloud_everywhere == cloud and others != recommended


def test_every_offered_model_is_in_the_lock_the_downloader_checks_against():
    from twobyteasr.container.models import SUPPORTED_MODELS
    models = json.loads((ROOT / "dependencies.lock.json").read_text("utf8"))["models"]
    assert SUPPORTED_MODELS <= set(models)


DOWNLOAD = """
import sys
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
app = QApplication([])
from pathlib import Path
from twobyteasr.local_models import model_workshop as workshop
model = next(model for model in workshop.MODELS if model.key == %r)
dialog = workshop.ModelDownloadDialog(Path.cwd(), model)
started, failed = [], []
dialog.process.start = lambda program, arguments: started.append([program == sys.executable, list(arguments)])
dialog.process.waitForStarted = lambda *_a: True
finish = dialog._finish_with_error
dialog._finish_with_error = lambda text: (failed.append(text), finish(text))
dialog.start()
print(json.dumps([started, failed, dialog.log.toPlainText()]))
"""


def test_a_download_runs_in_the_python_of_the_image(tmp_path):
    started, failed, log = ask(tmp_path, DOWNLOAD % "sensevoice")
    assert not failed and "requires Windows" not in log
    (own_python, arguments), = started
    assert own_python and arguments[:2] == ["-m", "twobyteasr.container.models"]
    assert arguments[arguments.index("--keys") + 1] == "sensevoice"
    assert arguments[arguments.index("--models") + 1] == str(tmp_path / "models")


def test_a_model_the_image_cannot_run_is_refused_with_a_reason(tmp_path):
    started, failed, _log = ask(tmp_path, DOWNLOAD % "moss")
    assert not started and failed and "Docker" in failed[0]


def test_the_first_choice_offers_cloud_with_word_times_and_the_light_plan(tmp_path):
    ask_plans = """
from PySide6.QtWidgets import QApplication
app = QApplication([])
from twobyteasr.app import quick_setup
dialog = quick_setup.QuickSetupDialog(size_of=lambda backends: 1.8)
print(json.dumps([sorted(dialog.cards), quick_setup.cloud_timeline(), quick_setup.plan_backends("cloud", "zh", quick_setup.cloud_timeline())]))
"""
    cards, timeline, backends = ask(tmp_path, ask_plans)
    assert cards == ["cloud", "light"] and timeline == "qwen_aligner" and backends == ["api", "qwen_aligner", "off"]
    assert "local" in ask(tmp_path, ask_plans, container=False)[0]


def test_the_picture_is_drawn_inside_the_window_only_in_the_image(monkeypatch):
    from twobyteasr.playback.platform_mpv import native_video_arguments
    monkeypatch.delenv("TWOBYTEASR_CONTAINER", raising=False)
    assert native_video_arguments(7, platform="linux") == ["--gpu-api=auto"]
    monkeypatch.setenv("TWOBYTEASR_CONTAINER", "1")
    assert native_video_arguments(7, platform="linux") == ["--vo=x11", "--hwdec=no", "--wid=7"]
    assert native_video_arguments(7, platform="win32") == ["--gpu-api=d3d11", "--wid=7"]
    assert "--wid=7" not in native_video_arguments(7, platform="darwin")
    with pytest.raises(ValueError):
        native_video_arguments(0, platform="linux")


def test_the_image_installs_what_the_desktop_needs():
    """Whatever the desktop asks for by version is asked for in the image, and pinned there."""
    def pins(path):
        rows = [row.split(";")[0].strip() for row in (ROOT / path).read_text("utf8").splitlines() if "win32" not in row]
        return {name.lower(): version for name, _, version in (row.partition("==") for row in rows if "==" in row and row[0] != "#")}
    wanted, asked, pinned = (pins(path) for path in ("requirements-main.txt", "packaging/docker/requirements.txt",
                                                      "packaging/docker/constraints.txt"))
    assert {name: asked.get(name) for name in wanted} == wanted
    assert {name: pinned[name].split("+")[0] for name in asked if name in pinned} == {name: asked[name] for name in asked if name in pinned}
