"""Keep the accepted job when submission preparation or result delivery fails."""
import errno
import json

import numpy as np
import pytest

from tests.test_no_cuda_cloud_asr import QWEN3_RESULT, Response, Storage, qwen3_endpoint
from twobyteasr.providers import cloud_asr_jobs as jobs
from twobyteasr.providers.qwen31_asr import ASRProtocolError


class Filetrans:
    def __init__(self, folder):
        self.folder = folder
        self.storage = Storage()
        self.submits = self.downloads = 0
        self.reply = QWEN3_RESULT
        self.submission_error = None

    def post(self, url, **kwargs):
        self.submits += 1
        if self.submission_error:
            raise self.submission_error
        return Response({"output": {"task_id": "accepted-1", "task_status": "PENDING"}})

    def get(self, url, **kwargs):
        if url.endswith("/tasks/accepted-1"):
            return Response({"output": {"task_status": "SUCCEEDED", "result": {
                "transcription_url": "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/fixture.json"}}})
        self.downloads += 1
        assert "headers" not in kwargs
        if isinstance(self.reply, Exception):
            raise self.reply
        return Response(self.reply)

    def run(self, **kwargs):
        return jobs.filetrans(np.zeros(32000), qwen3_endpoint(), self.folder, self.storage,
                              client=self, sleep=lambda *_: None, **kwargs)


@pytest.mark.parametrize("failure", [
    {"code": "ServiceUnavailable"},
    {"transcripts": [{"sentences": [{"text": "錯誤時間", "begin_time": 300, "end_time": 100}]}]},
    ConnectionError("offline"),
])
def test_bad_result_can_be_fetched_again_without_a_new_paid_job(tmp_path, failure):
    fake = Filetrans(tmp_path)
    fake.reply = failure
    with pytest.raises((ASRProtocolError, ConnectionError)):
        fake.run()
    assert fake.storage.deletes == 0
    fake.reply = QWEN3_RESULT
    assert fake.run()[0]["text"].startswith("欢迎使用")
    assert fake.downloads == 2 and fake.submits == fake.storage.uploads == 1
    assert fake.run()[0]["text"].startswith("欢迎使用")
    assert fake.downloads == 2 and fake.storage.deletes == 1


@pytest.mark.parametrize("broken", ['{"transcripts":', '{"error":"temporary"}'])
def test_old_broken_result_with_a_task_id_recovers_from_that_task(tmp_path, broken):
    fake = Filetrans(tmp_path)
    fake.run()
    result = next(tmp_path.rglob("result.json"))
    result.write_text(broken, encoding="utf8")
    assert fake.run()[0]["text"].startswith("欢迎使用")
    assert fake.downloads == 2 and fake.submits == fake.storage.uploads == 1
    assert json.loads(result.read_text("utf8"))["transcripts"]


def test_disk_full_before_post_does_not_block_a_safe_retry(tmp_path, monkeypatch):
    fake = Filetrans(tmp_path)
    save = jobs.save

    def full(path, payload):
        if path.name == "submission-parameters.json":
            raise OSError(errno.ENOSPC, "disk full")
        return save(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(jobs, "save", full)
        with pytest.raises(OSError, match="disk full"):
            fake.run()
    assert fake.submits == 0
    assert fake.run()[0]["text"].startswith("欢迎使用")
    assert fake.submits == fake.storage.uploads == 1


@pytest.mark.parametrize("before_send", [True, False])
def test_dispatch_uncertainty_blocks_only_a_possible_duplicate_charge(tmp_path, before_send):
    fake = Filetrans(tmp_path)
    fake.submission_error = ConnectionError("offline")
    fake.submission_error.transport_not_dispatched = before_send
    with pytest.raises(ConnectionError):
        fake.run()
    fake.submission_error = None
    if before_send:
        assert fake.run()[0]["text"].startswith("欢迎使用")
        assert fake.submits == 2 and fake.storage.uploads == 1
    else:
        with pytest.raises(ASRProtocolError) as error:
            fake.run()
        assert error.value.category == "submission_uncertain"
        assert fake.submits == 1


def test_cancel_during_download_keeps_the_result_for_retry_but_does_not_deliver(tmp_path):
    fake = Filetrans(tmp_path)

    def check():
        if fake.downloads:
            raise InterruptedError("cancelled")

    with pytest.raises(InterruptedError, match="cancelled"):
        fake.run(check=check)
    assert fake.run()[0]["text"].startswith("欢迎使用")
    assert fake.downloads == fake.submits == fake.storage.uploads == 1
