from pathlib import Path

from twobyteasr.recognition.recognition_plans import (
    lightweight_media_profile,
    matching_plan,
    recognition_plan,
)


def test_quality_plan_maps_to_independent_primary_timeline_and_review():
    plan = recognition_plan("quality")
    assert (plan.primary, plan.timeline, plan.review) == ("moss", "local", "local")
    assert matching_plan("moss", "local", "local") == "quality"


def test_unknown_backend_combination_is_custom():
    assert matching_plan("firered_llm", "qwen_aligner", "api") == "custom"
    assert recognition_plan("stale-setting").key == "custom"


def test_lightweight_profile_recommends_quality_or_cloud_without_gpu(tmp_path):
    # Without a GPU the recordings go to the cloud (2027-01-01: Qwen Audio 4 in the place of 3.1).
    audio = Path(tmp_path) / "sample.wav"
    audio.write_bytes(b"0" * 1024)
    profile = lightweight_media_profile([audio])
    assert profile["audio_only"] is True
    assert profile["recommended_plan"] == "quality"
    assert lightweight_media_profile([audio], has_gpu=False)["recommended_plan"] == "cloud_long"
    assert lightweight_media_profile([])["recommended_plan"] == "quality"


def test_plans_are_named_after_the_material():
    # 2026-12-20 (user): the sets are what she uses herself; three on the home strip, the rest in the book.
    from twobyteasr.recognition.recognition_plans import REMOVED_PLANS, plan_options
    assert [(plan.key, plan.label) for plan in plan_options("main")] == [
        ("quality", "中文"), ("japanese", "日语"), ("english", "英语和其他语言")]
    assert [(plan.key, plan.label) for plan in plan_options("situation")] == [
        ("cloud_long", "没有显卡，或录音很长"), ("foreign_local", "外语，全在本机"), ("japanese_solo", "日语单人、歌回"), ("dialect", "粤语和方言"),
        ("moss_pro_qwen", "先用免费额度试试")]
    assert len(plan_options()) == 8 and not REMOVED_PLANS & {plan.key for plan in plan_options()}
    assert recognition_plan("api").key == "custom"


def test_each_plan_selects_the_models_the_user_named():
    from twobyteasr.recognition.recognition_plans import plan_options
    assert {plan.key: (plan.backends(plan.language), plan.cloud) for plan in plan_options()} == {
        "quality": (("moss", "local", "local"), ""),
        "japanese": (("moss", "qwen_aligner", "local"), ""),
        "english": (("api", "qwen_aligner", "off"), "mai"),
        "cloud_long": (("api", "qwen_aligner", "off"), "qwen_audio_4"),
        "foreign_local": (("moss", "qwen_aligner", "local"), ""),
        "japanese_solo": (("cohere_transcribe", "qwen_aligner", "off"), ""),
        "dialect": (("api", "local", "off"), "qwen_audio_4"),
        "moss_pro_qwen": (("api", "local", "off"), "moss_pro"),
    }


def test_the_free_credit_plan_times_by_language_and_by_computer():
    from twobyteasr.recognition.recognition_choices import HostProfile
    cloud = recognition_plan("moss_pro_qwen")
    assert (cloud.primary, cloud.review, cloud.api_provider) == ("api", "off", "mosi_moss_pro")
    # FireRedASR2 for Chinese / auto, Qwen3 对齐 for other languages.
    assert cloud.backends("zh") == cloud.backends("auto") == ("api", "local", "off")
    for language in ("en", "ja", "ko", "de"):
        assert cloud.backends(language) == ("api", "qwen_aligner", "off")
    # FireRedASR2 needs an NVIDIA GPU; without one the plan uses Qwen3 对齐.
    no_gpu = HostProfile("win32", "amd64", False, True, False, True)
    assert cloud.backends("zh", no_gpu) == ("api", "qwen_aligner", "off")


def test_the_cloud_service_and_its_model_tell_the_cloud_plans_apart():
    named = lambda *values, **more: matching_plan("api", *values, **more)
    for timeline in ("local", "qwen_aligner"):
        assert named(timeline, "off", provider="mosi_moss_pro") == "moss_pro_qwen"
        assert named(timeline, "off", "en", provider="mosi_moss_pro") == "moss_pro_qwen"
    assert named("qwen_aligner", "off", provider="openrouter_word", model="microsoft/mai-transcribe-2.5") == "english"
    assert named("qwen_aligner", "off", "ja", provider="azure_speech_mai", model="MAI-Transcribe-2.5") == "english"
    assert named("qwen_aligner", "off", provider="openrouter_word", model="openai/whisper-large-v3") == "custom"
    assert named("qwen_aligner", "off", provider="qwen_audio_4", model="qwen-audio-4-asr") == "cloud_long"
    assert named("local", "off", provider="qwen_audio_4", model="qwen-audio-4-asr") == "dialect"
    # Whoever uses 3.1 keeps it; it is a set of their own now, not the recommended one.
    assert named("qwen_aligner", "off", provider="qwen31_filetrans", model="qwen-audio-3.1-asr-flash-filetrans") == "custom"
    assert named("qwen_aligner", "off", provider="groq") == "custom"
    assert named("off", "api") == "custom"


def test_the_same_local_models_are_named_after_the_language():
    japanese = recognition_plan("japanese")
    assert (japanese.primary, japanese.timeline, japanese.review, japanese.language) == ("moss", "qwen_aligner", "local", "ja")
    assert matching_plan("moss", "qwen_aligner", "local", "ja") == "japanese"
    assert matching_plan("moss", "qwen_aligner", "local") == "japanese"
    for language in ("en", "ko", "es", "ru"):
        assert matching_plan("moss", "qwen_aligner", "local", language) == "foreign_local"
    assert matching_plan("moss", "qwen_aligner", "local", "zh") == "custom"
    assert matching_plan("moss", "local", "local", "ja") == "quality"


def test_an_apple_silicon_mac_runs_the_same_set_with_its_own_aligner():
    from twobyteasr.recognition.recognition_choices import HostProfile
    mac = HostProfile("darwin", "arm64", False, True, True, True)
    plan = recognition_plan("cloud_long")
    assert plan.backends("zh", mac) == ("api", "mlx_qwen_aligner", "off")
    assert matching_plan(*plan.backends("zh", mac), provider=plan.api_provider) == "cloud_long"
