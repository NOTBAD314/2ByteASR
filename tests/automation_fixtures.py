"""Offline only. Keep Studio, the queue service and the delivery receipt real."""
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

from twobyteasr.acceptance.synthetic_queue import FakeLegacy, FakePipeline
from twobyteasr.projects.studio_project import create_studio_outputs
from twobyteasr.recognition.service import run_media_queue


class OfflineASR(FakePipeline):
    def process_media(self, media_path, file_index, file_total, legacy, runtime_context=None):
        root = Path(runtime_context.studio_project_path).parent
        name = Path(media_path).stem
        if self.failing and name in self.failing:
            raise RuntimeError("模拟第二条识别失败")
        cues = [SimpleNamespace(cue_id=f"line{i}", segment_id=i + 1, start=start, end=end,
                                text=text, speaker="S01", confidence=.93 if i else .41)
                for i, (start, end, text) in enumerate(((.08, .42, "开始录制"), (1.58, 1.93, "下一集再见")))]
        statuses = {"main": {"completed": True, "role": "primary_transcription", "model_id": "mock-offline"},
                    "review": {"failed": True, "failure_reason": "测试复核模型不可用"}}
        result = create_studio_outputs(
            media_path, cues, txt_path="", segments=cues, target_project_path=runtime_context.studio_project_path,
            generation_metadata={"job_id": runtime_context.job_id, "recognition_language": "zh",
                                 "media_identity": runtime_context.media_identity,
                                 "model_statuses": statuses}, decoded_audio_seconds=2.)
        runtime_context.committed_result_ref = json.loads(result["result_ref_json"])
        (root / f"{name}.json").write_text(json.dumps(dict(status="success", result={"model_statuses": statuses})))
        return "", "", .01


def offline_supervise(paths, options, token, event, console, *, failures=()):
    root = Path(options.studio_project_path).parent
    return run_media_queue(paths, options, event, cancel_token=token, _legacy=FakeLegacy(root),
                           _pipeline=OfflineASR(failing=failures), _skip_environment_preflight=True)


def movie(path, number=1, *, quiet=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    sound = f"sine=frequency={360 + number * 60}:sample_rate=48000:duration=2"
    if quiet:
        sound += ",volume=enable='between(t,0.44,1.56)':volume=0"
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color=c=0x1d3d{30 + number:02x}:s=480x270:r=25:d=2",
                    "-f", "lavfi", "-i", sound, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path)],
                   check=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return path


def offline_env(scratch):
    """Intercept only the dedicated test worker. No fixture branch in the product."""
    import os
    root = Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve()
    if "tmp" not in root.parts:
        raise RuntimeError("An isolated test root is required")
    scratch.mkdir(parents=True, exist_ok=True)
    (scratch / "sitecustomize.py").write_text(
        "import os\n"
        "if os.environ.get('TWOBYTEASR_PROCESS_ROLE') == 'recognition-queue':\n"
        "    try:\n"
        "        from tests.automation_fixtures import install_worker_stub\n"
        "        install_worker_stub()\n"
        "    except BaseException:\n"
        "        import traceback\n"
        "        traceback.print_exc()\n"
        "        os._exit(81)\n", encoding="utf8")
    return dict(os.environ, PYTHONPATH=os.pathsep.join([str(scratch), str(Path(__file__).resolve().parents[1])]),
                W6_OFFLINE_WORK=str(scratch), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")


def install_worker_stub():
    import os
    import time
    from twobyteasr.recognition import service
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    work = Path(os.environ["W6_OFFLINE_WORK"])

    class Controlled(OfflineASR):
        def process_media(self, media_path, file_index, file_total, legacy, runtime_context=None):
            name = Path(media_path).stem
            with (work / "calls.jsonl").open("a", encoding="utf8") as log:
                log.write(json.dumps(dict(name=name, pid=os.getpid())) + "\n")
            deadline = time.monotonic() + 90
            while (work / f"hold-{name}").exists():
                self.token.wait(.05)
                if time.monotonic() > deadline:
                    raise TimeoutError("offline hold timeout")
            if (work / f"fail-{name}").is_file():
                raise RuntimeError("离线注入识别失败")
            return super().process_media(media_path, file_index, file_total, legacy, runtime_context)

    def supervised(paths, options, event_sink=None, cancel_token=None, **kwargs):
        return run_media_queue(paths, options, event_sink, cancel_token,
                               _legacy=FakeLegacy(Path(options.studio_project_path).parent),
                               _pipeline=Controlled(), _skip_environment_preflight=True)
    service.run_media_queue = supervised
