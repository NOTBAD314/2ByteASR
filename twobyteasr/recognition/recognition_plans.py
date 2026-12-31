"""Small, deterministic recognition-plan layer for the desktop workflow.

The UI should let a new user choose an outcome before exposing model details.
These plans are intentionally data-only: applying one still goes through the
existing backend selectors and persistence path, so advanced users retain the
same controls and validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


FOREIGN = "foreign"        # a plan's language: every one but Chinese and Japanese


def chinese_or_auto(language: str) -> bool:
    return str(language or "") in ("", "auto", "zh", "zh-Hant")


@dataclass(frozen=True)
class CloudModel:
    """A cloud transcription model a plan uses, and the services that run it (any one with a key)."""
    name: str
    providers: tuple[str, ...]
    model_id: str               # what the services' model names contain, any case

    def is_it(self, provider: str | None, model: str | None = None) -> bool:
        return provider in self.providers and (not model or self.model_id in str(model).casefold())


CLOUD_MODELS = {
    "mai": CloudModel("MAI 2.5", ("openrouter_word", "azure_speech_mai", "vercel_ai_gateway"), "mai-transcribe-2.5"),
    "qwen_audio_4": CloudModel("Qwen Audio 4", ("qwen_audio_4",), "qwen-audio-4-asr"),
    "qwen_audio": CloudModel("Qwen-Audio 3.1", ("qwen31_filetrans", "qwen_cloud_filetrans"),
                             "qwen-audio-3.1-asr-flash-filetrans"),
    "moss_pro": CloudModel("MOSS Pro", ("mosi_moss_pro",), "moss-transcribe-diarize-pro"),
}


@dataclass(frozen=True)
class RecognitionPlan:
    key: str
    label: str                  # the material it is for
    description: str            # why these models
    primary: str
    timeline: str
    review: str
    estimated_vram_gb: float
    # "main": a button of the home strip; "situation": in the pairing book and the Studio sheet only.
    group: str = "main"
    needs: tuple[str, ...] = ()     # "gpu" (an NVIDIA card) and/or "key" (an API key)
    # The spoken language these models are named after when nobody chose the plan ("" = any).
    language: str = ""
    cloud: str = ""             # CLOUD_MODELS key when ``primary`` is "api"
    # Timeline for a spoken language other than Chinese / auto, and on a
    # computer that cannot run ``timeline`` ("" = always ``timeline``).
    foreign_timeline: str = ""

    @property
    def cloud_model(self) -> CloudModel | None:
        return CLOUD_MODELS.get(self.cloud)

    @property
    def api_provider(self) -> str:
        """The service to set up when none of the plan's services has a key yet ("" = a local plan)."""
        return self.cloud_model.providers[0] if self.cloud_model else ""

    def backends(self, language: str = "", host=None) -> tuple[str, str, str]:
        """(primary, timeline, review) this plan selects for the spoken language.

        ``host``: a ``recognition_choices.HostProfile``; FireRedASR2 needs an
        NVIDIA GPU, so without one the plan's other timeline is used. A review model
        this computer cannot run is left out.
        """
        timeline, review = self.timeline, self.review
        if self.foreign_timeline:
            unavailable = False
            if host is not None:
                from .recognition_choices import unavailable_on_host
                unavailable = bool(unavailable_on_host("timeline", timeline, host))
            if unavailable or not chinese_or_auto(language):
                timeline = self.foreign_timeline
        if timeline == "qwen_aligner" and host is not None and host.apple_silicon:
            timeline = "mlx_qwen_aligner"       # the same aligner, as it runs on an Apple Silicon Mac
        if host is not None and review != "off":
            from .recognition_choices import unavailable_on_host
            review = "off" if unavailable_on_host("review", review, host) else review
        return self.primary, timeline, review

    @property
    def timelines(self) -> frozenset[str]:
        """Every timeline that still counts as this plan."""
        found = {self.timeline, self.foreign_timeline} - {""}
        return frozenset(found | ({"mlx_qwen_aligner"} if "qwen_aligner" in found else set()))

    def speaks(self, language: str) -> bool:
        """Whether a video in this language can be what the plan is named after."""
        if self.language == FOREIGN:
            return not chinese_or_auto(language) and str(language) != "ja"
        return not self.language or str(language or "auto") in ("auto", self.language)

    def same_models(self, primary: str, timeline: str, review: str, provider: str | None = None,
                    model: str | None = None) -> bool:
        return (self.key != "custom" and (str(primary), str(review)) == (self.primary, self.review)
                and str(timeline) in self.timelines
                and (self.cloud_model is None or self.cloud_model.is_it(provider, model)))


# 2026-12-20: the user's own answers about which models go together (推荐搭配). The first three are the
# home strip; the others are for when the material or the computer asks for it. ``app/bunny_pairings.py``
# says the same, with what this computer can run. 2027-01-01 (user): Qwen Audio 4 takes the place of
# Qwen-Audio 3.1 in them; 3.1 stays the cheap choice (about a twelfth of the price).
RECOGNITION_PLANS: tuple[RecognitionPlan, ...] = (
    RecognitionPlan("quality", "中文", "分得清谁在说话，中文有逐字时间，全在本机",
                    "moss", "local", "local", 10.8, needs=("gpu",)),
    RecognitionPlan("japanese", "日语", "多人对话、动画、影视都用这组，全在本机",
                    "moss", "qwen_aligner", "local", 10.8, needs=("gpu",), language="ja"),
    RecognitionPlan("english", "英语和其他语言", "韩语、欧洲语言，中英或中日夹着说也用这组",
                    "api", "qwen_aligner", "off", 0.0, needs=("key",), cloud="mai"),
    RecognitionPlan("cloud_long", "没有显卡，或录音很长", "Qwen Audio 4 分得清谁在说话。想省钱换 3.1，想快换 MAI 2.5",
                    "api", "qwen_aligner", "off", 0.0, "situation", ("key",), cloud="qwen_audio_4"),
    # What the first-run chooser's 本机识别 sets up for these languages (外语 until 2026-12-20).
    RecognitionPlan("foreign_local", "外语，全在本机", "不上传、不花钱，英语、韩语、欧洲语言都行",
                    "moss", "qwen_aligner", "local", 10.8, "situation", ("gpu",), language=FOREIGN),
    RecognitionPlan("japanese_solo", "日语单人、歌回", "只有一个人说话时用。唱歌很难认，要多检查",
                    "cohere_transcribe", "qwen_aligner", "off", 0.0, "situation"),
    RecognitionPlan("dialect", "粤语和方言", "云端出字，FireRed 听方言最准",
                    "api", "local", "off", 4.5, "situation", ("key", "gpu"), cloud="qwen_audio_4"),
    # The first-run chooser's cloud plan (MOSS Pro gives free credit); word times by FireRedASR2 for
    # Chinese and auto, by Qwen3 对齐 for other languages or without an NVIDIA GPU.
    RecognitionPlan("moss_pro_qwen", "先用免费额度试试", "MOSS Pro 注册和每天签到都送免费额度，也分得清谁在说话",
                    "api", "local", "off", 4.5, "situation", ("key",), cloud="moss_pro", foreign_timeline="qwen_aligner"),
    RecognitionPlan("custom", "自己搭配的", "按下面三张卡选的模型", "", "", "", 0.0, ""),
)

_BY_KEY = {plan.key: plan for plan in RECOGNITION_PLANS}


#: Plans removed on 2026-10-22; saved profiles naming them read as custom.
REMOVED_PLANS = frozenset({"speed", "low_memory", "transcribe_only", "api"})


def recognition_plan(key: str) -> RecognitionPlan:
    """Return a known plan, falling back to custom for stale settings."""
    return _BY_KEY.get(str(key), _BY_KEY["custom"])


def matching_plan(primary: str, timeline: str, review: str, language: str = "",
                  provider: str | None = None, model: str | None = None) -> str:
    """The plan with these models, "custom" when there is none.

    ``provider`` / ``model``: the selected cloud service and its model; they tell the cloud plans apart.
    日语 is not named for a video in another language with the same models."""
    for plan in RECOGNITION_PLANS:
        if (plan.same_models(primary, timeline, review, provider, model)
                and plan.speaks(language)):
            return plan.key
    return "custom"


def lightweight_media_profile(paths: Sequence[str | Path], *, has_gpu: bool | None = None) -> dict[str, object]:
    """Build a cheap recommendation profile without decoding media or calling AI."""
    files = []
    total_bytes = 0
    for raw in paths:
        path = Path(str(raw))
        try:
            stat = path.stat()
        except OSError:
            continue
        files.append(path)
        total_bytes += int(stat.st_size)
    audio_like = all(path.suffix.lower() in {".wav", ".mp3", ".m4a", ".flac", ".aac", ".ogg"} for path in files) if files else False
    # Without a GPU the recordings go to the cloud. No expensive media inspection is needed here.
    if files and has_gpu is False:
        recommended = "cloud_long"
    else:
        recommended = "quality"
    plan = recognition_plan(recommended)
    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "audio_only": audio_like,
        "has_gpu": has_gpu,
        "recommended_plan": plan.key,
        "estimated_vram_gb": plan.estimated_vram_gb,
        "estimated_minutes_per_hour": 18 if plan.primary == "api" else 42,
    }


def plan_options(group: str = "") -> tuple[RecognitionPlan, ...]:
    """The plans people choose from; 自己搭配的 is a state, shown only when it is the current one."""
    return tuple(plan for plan in RECOGNITION_PLANS if plan.key != "custom" and group in ("", plan.group))
