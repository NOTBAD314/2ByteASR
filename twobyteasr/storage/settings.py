"""Loading and validation for the user-editable, non-secret runtime settings."""

import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from ..subtitle_rules.segmentation_profiles import prompt_languages,canonical_prompt_values


SETTINGS_FILENAME = "2byteasr_settings.json"

DEFAULT_SETTINGS = {
    "schema_version": 1,
    "models": {
        "primary_asr_backend": "moss",
        "qwen_asr_backend": "api",
        "haas_quantization": "q8_0",
        "haas_device": "auto",
        "haas_diarization": False,
        "qwen_asr_model": "Qwen/Qwen3-ASR-1.7B",
        "qwen_asr_api_provider": "qwen31_filetrans",
        "qwen_asr_api_protocol": "dashscope_filetrans",
        "qwen_asr_api_model": "qwen-audio-3.1-asr-flash-filetrans",
        "qwen_asr_api_url": "https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription",
        # 三十九轮：转写风格。clean=去语气词（字幕/纪要，默认）；verbatim=
        # 逐字保留嗯/那个/口误（合规/质检）。API 侧映射 MAI transcribeStyle，
        # 本地侧门控孤立语气词省略。
        "api_transcribe_style": "clean",
        "scribe_secondary": "", "scribe_numbers": "",
        "seed_standard_context": "", "seed_standard_app_id": "", "fun_flash_context": "",
        "speaker_source": "moss",
        # 2026-11-12 (user): Qwen Audio 3.1 (Qwen 官方 API) separates speakers
        # only when turned on in the model picker; its labels were poor.
        "qwen_audio_diarize": False,
        # 2026-12-31: Qwen-Audio-4-ASR. A streamer speaks into a microphone (near_field); far_field is a meeting room.
        # 2027-01-01 (user): it tells speakers apart unless switched off; it also writes down distant voices then.
        "qwen_audio_4_diarize": True,
        "qwen_audio_4_scene": "near_field",
        "qwen_audio_4_context": "",
        "asr_vocabulary_id": "",
        "asr_vocabulary_model": "",
        # 四十轮：OSS 临时音频中转（Qwen filetrans 需要公网 URL）。
        # 区域提供示例；存储桶必须由每位用户填写自己的实例。
        # AccessKey ID/Secret 不在这里——走 DPAPI（llm_config.save_oss_credentials）。
        "oss_region": "cn-hangzhou",
        "oss_endpoint": "https://oss-cn-hangzhou.aliyuncs.com",
        "oss_bucket": "",
        "oss_prefix": "asr-temp/",
        "oss_signed_url_ttl": 86400,
        "oss_auto_delete": True,
        # 录音文件识别的音频交接方式（2026-10-28 起同 10-13）：auto = Bucket 与 AccessKey 都已保存的
        # 沿用自己的 OSS；没有 Bucket 的用服务商临时空间（48 小时后自动删除，不需要 OSS）；
        # 有 Bucket、没有 AccessKey 的开始前停下说明。provider_temporary / own_oss 为用户明确选择。
        "filetrans_upload": "auto",
        "firered_asr_backend": "local",
        "qwen_alignment_head": False,  # advanced experiment, never enabled by installed files
        "qwen_alignment_profile": "official-v1",  # migrated only after current Ultra inference proof
        "polish_transport": "openai_compatible",
        "polish_protocol": "auto",
        "polish_provider": "bailian",
        "polish_model": "qwen3.7-flash-2026-07-15",
        "polish_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "polish_capabilities": ["text", "structured_output"],
        "polish_json_mode": True,
        "polish_structured_output": True,
        "polish_stream": True,
        "group_transport": "openai_compatible",
        "group_protocol": "auto",
        "group_provider": "bailian",
        "group_model": "qwen3.7-flash-2026-07-15",
        "group_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "group_capabilities": ["text", "structured_output"],
        "group_json_mode": True,
        "group_structured_output": True,
        "group_stream": True,
        "group_max_output_tokens": 10000,
        "polish_max_output_tokens": 10000,
        "group_enable_thinking": False,
        "polish_enable_thinking": False,
        "group_thinking_protocol": "auto",
        "polish_thinking_protocol": "auto",
        # 2026-11-16: resend still-failed format/truncation results once, thinking one level higher.
        "group_escalate_on_failure": True,
        "polish_escalate_on_failure": True,
        # 2026-11-18: DeepSeek strict tool call for structured answers (strict_tool_output); off
        # until measured on real material.
        "group_strict_output": True,
        "polish_strict_output": True,
        "ai_design_timeout_seconds": 150,
        "ai_design_cli_timeout_seconds": 300,
        "ai_design_wait_mode": "long30",
        "ai_design_vision_mode": "auto",
        "ai_design_vision_service": "auto",
        "ai_design_vision_model": "",
        "ai_design_no_response_seconds": 600,
        "ai_design_read_idle_seconds": 300,
        "ai_service": "",
        "provider_profiles": {},
        "reasoning_profiles": {},
    },
    "switches": {
        "enable_qwen_asr_reference": True,
        "enable_firered_boundary_refinement": True,
        "firered_full_pass_for_api": False,
        "show_speaker_labels_in_srt": False,
        "output_review_track": False,
        "output_jianying_txt": False,
        "output_speaker_tracks": False,
        "dialogue_coverage_mode": "all_dialogue",
        "enable_ai_polish": True,
        # 2026-12-25: send the AI only the lines with a sign of an error (proofread_scope); off = the whole film.
        "ai_polish_doubtful_only": False,
        "use_ai_grouping": True,
        "grouping_ai_editor": False,
        "background_lyrics": True,
        "unified_glm_processing": True,
        "prefer_arabic_numbers": True,
        # 2026-10-13：新任务的字幕标点。original=保留原文（升级与默认都不改变输出），
        # add=添加标点，none=不加标点。只影响显示与导出，识别文字原样保存。
        "subtitle_punctuation": "original",
        # 2026-10-14：已安装的日语 CTC 对齐模型是否用于日语识别的句首校正。
        # 默认使用（与之前安装即自动使用一致）；模型工坊卡片「使用 / 取消使用」切换。
        "use_ja_ctc_aligner": False,  # legacy read compatibility; no automatic stage
    },
    "cache": {
        "force_refresh_polish": False,
        "force_refresh_group": False,
    },
    "glossary": {
        "content_name": "",
        "selected_glossary": "",
        "enabled_glossary_ids": [],
        "enable_domain_terms": False,
        # Optional directional defaults for new recognition tasks; original
        # library identities/enablement retain their existing meanings.
        "translation_terminology": {},
    },
    "ui": {
        "language": "zh",
        "reduce_motion": False,
        # 2026-12-20: the recommended set of models (推荐搭配) the current models started from; "" = none.
        "recognition_pairing": "",
    },
    # Spoken language of the media and the subtitles to produce (not the UI language).
    "subtitle_language": {
        "recognition_language": "auto",
        "strict_language": True,
        "auto_language_repair": True,
        "language_backup_review": False,
        "repair_profile": "normal",
        "repair_max_requests": 12,
        "repair_max_audio_seconds": 120,
        "repair_max_elapsed_seconds": -1,
        "repair_max_cost_cents": -1,
        "output": "original",
        # Translation target (kept under its old name): zh-Hans, zh-Hant, en, ja
        # or ko since 2026-10-14; before only the two Chinese scripts.
        "translation_script": "zh-Hans",
        # Script of Chinese subtitles (2026-10-19): zh-Hant converts them to
        # Traditional after recognition. Set by the home menu's 繁体中文.
        "chinese_script": "zh-Hans",
    },
    # 2026-10-18: the user's own line-breaking guidance for the AI grouping
    # prompt, per subtitle language; empty = the built-in guidance. The prompt's
    # protocol and hard limits are not part of it (grouping_request).
    "grouping_prompts": {code: '' for code,_label in prompt_languages()},
    "performance": {
        "render_cache": True,
        # 2026-12-11: paused-studio background rendering is opt-in; manual
        # 「渲染工作区」 and playback of finished renders stay available.
        "render_cache_auto": False,
        "replay_mib": 1536,
        "render_cache_gib": 4,
        "render_cache_profile": "preview",
        "parallel_cloud_batches": True,
        "cloud_batch_workers": 4,
        "parallel_cpu_vad": True,
        # Compatibility keys retained; MOSS scheduling ignores both legacy values.
        "moss_parallel_workers": 1,
        "moss_parallel_min_vram_gb": 14,
        "qwen_asr_batch_size": 8,
        "parallel_gpu_asr": True,
        "parallel_gpu_asr_min_vram_gb": 14,
        # 工作台画面合成：auto=显卡能用时用 GPU 合成内核，不能用时退回原来的合成器；
        # off=始终用原来的合成器。环境变量 TWOBYTEASR_COMPOSITOR 优先于这里。
        "compositor_backend": "auto",
    },
}


def _legacy_settings_candidates():
    """Old settings locations, checked only to migrate into the stable root."""
    if os.environ.get('TWOBYTEASR_TEST_ROOT'):
        return []
    candidates = []
    try:
        candidates.append(Path(__file__).resolve().parents[2] / SETTINGS_FILENAME)
    except OSError:
        pass
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / SETTINGS_FILENAME)
    return candidates


def stable_settings_root():
    """Mutable config root shared by source, frozen GUI and workers.

    A packaged install directory is rewritten by every build/update, so the
    user's provider configuration must not live there. The frozen root follows
    runtime_paths.user_data_root() (honors 2BYTEASR_USER_DATA_ROOT) so tests,
    audits and the runtime registry share one data root.
    """
    if os.environ.get('TWOBYTEASR_TEST_ROOT'):
        from ..test_isolation import isolation_root
        return isolation_root() / 'config'
    try:
        from twobyteasr.runtime_paths import user_data_root

        return Path(user_data_root())
    except Exception:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "2ByteASR"


def project_settings_path(project_root=None):
    root = Path(project_root) if project_root else stable_settings_root()
    return root / SETTINGS_FILENAME


def _migrate_settings_into_stable_root(path):
    """Idempotently import intact legacy bytes; retain the source as recovery.

    A partial write (for example ENOSPC) must never become a settings file that
    the next startup mistakes for an empty/default configuration.
    """
    if path.is_file():
        return
    stable_root = stable_settings_root()
    for candidate in _legacy_settings_candidates():
        if not candidate.is_file() or candidate.parent == stable_root:
            continue
        temporary = None
        try:
            raw = candidate.read_bytes()
            if not isinstance(json.loads(raw.decode("utf-8-sig")), dict):
                raise ValueError("settings file root must be a JSON object")
            stable_root.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(
                prefix=f".{path.name}.legacy-", suffix=".tmp", dir=path.parent,
            )
            with os.fdopen(handle, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Another startup may have completed the same import meanwhile.
            if not path.exists():
                os.replace(temporary, path)
            return
        except (OSError, ValueError, UnicodeError) as exc:
            raise RuntimeError(
                f"无法迁移旧设置 {candidate} 到 {path}：{exc}。旧设置保留；未写入默认值。"
            ) from exc
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass


def _merge_known_settings(defaults, payload):
    result = copy.deepcopy(defaults)
    if not isinstance(payload, dict):
        return result, ["settings file root must be a JSON object"]
    warnings = []
    for section, values in defaults.items():
        if section == "schema_version":
            continue
        supplied = payload.get(section, {})
        if not isinstance(supplied, dict):
            warnings.append(f"{section} must be a JSON object; defaults were used")
            continue
        if section == 'grouping_prompts':
            supplied=canonical_prompt_values(supplied)
            for key,value in supplied.items():
                if key not in values and isinstance(key,str) and isinstance(value,str):
                    result[section][key] = value.strip()[:4000]
        for key, default in values.items():
            value = supplied.get(key, default)
            if isinstance(default, bool):
                if isinstance(value, bool):
                    result[section][key] = value
                else:
                    warnings.append(f"{section}.{key} must be true or false; default was used")
            elif isinstance(default, str):
                if isinstance(value, str) and value.strip():
                    result[section][key] = value.strip()
                elif isinstance(value, str) and default == "":
                    result[section][key] = ""
                elif section == "glossary" and key in {"content_name", "selected_glossary"}:
                    # 可空字符串字段：允许空（未选择内容/词库是合法状态）。
                    result[section][key] = str(value or "")
                elif key == "ai_service":
                    # 活动 Provider 服务 id：空表示尚未显式选择（按旧字段推导）。
                    result[section][key] = str(value or "").strip()
                elif section == "models" and key in {
                    "group_model", "group_base_url", "polish_model", "polish_base_url", "qwen_asr_api_model", "asr_vocabulary_id", "asr_vocabulary_model"
                } and isinstance(value, str):
                    # Empty is an explicit endpoint choice (including the CLI's
                    # default model), not permission to resurrect an API default.
                    result[section][key] = value.strip()
                else:
                    warnings.append(f"{section}.{key} must be a non-empty string; default was used")
            elif isinstance(default, dict):
                # Provider profile 等结构化字段：只接受字符串键的对象，值保持原样。
                if isinstance(value, dict):
                    result[section][key] = {
                        str(item_key): item_value
                        for item_key, item_value in value.items()
                    }
                elif value == default:
                    pass
                else:
                    warnings.append(f"{section}.{key} must be a JSON object; default was used")
            elif isinstance(default, int):
                lower = {'repair_max_requests': 0, 'repair_max_audio_seconds': 0,
                         'repair_max_elapsed_seconds': -1, 'repair_max_cost_cents': -1}.get(key, 1)
                if isinstance(value, int) and not isinstance(value, bool) and value >= lower:
                    result[section][key] = value
                else:
                    warnings.append(f"{section}.{key} must be an integer >= {lower}; default was used")
            elif isinstance(default, list):
                # 多词库等 list[str] 字段：只接受非空字符串元素，去重保序。
                if isinstance(value, list):
                    cleaned = []
                    seen = set()
                    for item in value:
                        if isinstance(item, str) and item.strip() and item not in seen:
                            cleaned.append(item.strip())
                            seen.add(item)
                    result[section][key] = cleaned
                else:
                    warnings.append(f"{section}.{key} must be a list; default was used")
    # 迁移：旧设置没有 glossary 段。enabled_glossary_ids 为空时从
    # selected_glossary / content_name 派生单元素列表，保持旧用户行为不变。
    supplied_glossary = payload.get("glossary", {}) if isinstance(payload, dict) else {}
    if isinstance(supplied_glossary, dict):
        if "enabled_glossary_ids" not in supplied_glossary:
            legacy_selection = str(supplied_glossary.get("selected_glossary", "") or "").strip()
            if not legacy_selection:
                legacy_selection = str(supplied_glossary.get("content_name", "") or "").strip()
            if legacy_selection:
                result["glossary"]["enabled_glossary_ids"] = [legacy_selection]
        if "enable_domain_terms" not in supplied_glossary:
            result["glossary"]["enable_domain_terms"] = bool(
                result["glossary"]["enabled_glossary_ids"]
            )
    # Resolve legacy shared profiles before filling missing role fields can make
    # an invented default look like a complete, explicitly saved role. Once the
    # role has been saved, ordinary loads never reapply the shared profile.
    supplied_models = payload.get("models", {})
    if isinstance(supplied_models, dict) and supplied_models.get("ai_service"):
        from ..providers.llm_config import AI_SERVICE_SPECS, active_service_values
        if supplied_models["ai_service"] in AI_SERVICE_SPECS:
            for role in ("polish", "group"):
                if all(f"{role}_{key}" in supplied_models for key in
                       ("provider", "model", "transport", "base_url")):
                    continue
                endpoint = active_service_values(payload, stage=role)
                for key in ("provider", "model", "transport", "base_url", "protocol", "capabilities", "stream"):
                    result["models"][f"{role}_{key}"] = copy.deepcopy(endpoint[key])
                warnings.append(f"models.{role}_* migrated from the saved legacy AI service")
    if result["models"]["ai_design_vision_mode"] not in {"auto", "off", "on"}:
        result["models"]["ai_design_vision_mode"] = "off"
        warnings.append("models.ai_design_vision_mode invalid; visual review disabled")
    allowed_backends = {
        "primary_asr_backend": {
            "moss",
            "firered",
            "qwen_local",
            "firered_llm",
            "whisper_turbo",
            "sensevoice",
            "paraformer",
            "funasr_nano",
            "haas_ja",
            "cohere_transcribe",
            "cohere_transcribe_nano",
            "glm_asr_nano",
            "canary_qwen",
            "mlx_qwen3_asr",
            "mlx_qwen3_asr_1_7b",
            "api",
            "none",
        },
        "qwen_asr_backend": {
            "api", "local", "firered", "firered_llm", "whisper_turbo", "sensevoice", "funasr_nano", "haas_ja",
            "cohere_transcribe", "cohere_transcribe_nano", "off"
        },
        "firered_asr_backend": {"local", "qwen_aligner", "qwen_ultra_aligner", "qwen_ultra_head", "mlx_qwen_aligner", "mfa_aligner", "cohere_aligner", "cohere_aligner_nano", "whisper_turbo", "paraformer", "haas_native", "off"},
    }
    allowed_backends["qwen_alignment_profile"]={"official-v1","ultra-v5"}
    allowed_backends["haas_quantization"] = {"q8_0", "f16", "q4_k"}
    allowed_backends["haas_device"] = {"auto", "cpu", "cpu_only", "cuda"}  # "cpu": the old default, same as "auto"
    for key, allowed in allowed_backends.items():
        value = result["models"][key]
        if value not in allowed:
            result["models"][key] = defaults["models"][key]
            warnings.append(
                f"models.{key} must be one of {sorted(allowed)}; default was used"
            )
    from ..recognition.qwen_family import normalize_models
    if not isinstance(result['models'].get('qwen_alignment_head'), bool):
        result['models']['qwen_alignment_head']=False
        warnings.append('models.qwen_alignment_head must be boolean')
    normalize_models(result['models'])
    from ..subtitle_rules.language_rules import SUPPORTED_REQUESTS,normalize_language
    from ..subtitle_rules.segmentation_profiles import language_tag
    from ..subtitle_rules.subtitle_translation import TARGETS
    raw_language=result['subtitle_language'].get('recognition_language','auto')
    if raw_language not in SUPPORTED_REQUESTS and normalize_language(raw_language) in SUPPORTED_REQUESTS:
        tag=language_tag(raw_language)
        result['subtitle_language']['recognition_language']=tag if tag in SUPPORTED_REQUESTS else normalize_language(raw_language)
    allowed_language = {"recognition_language": set(SUPPORTED_REQUESTS),
                        "output": {"original", "translation", "bilingual"},
                        "translation_script": set(TARGETS),
                        "chinese_script": {"zh-Hans", "zh-Hant"}}
    for key, allowed in allowed_language.items():
        if result["subtitle_language"].get(key) not in allowed:
            result["subtitle_language"][key] = defaults["subtitle_language"][key]
            warnings.append(f"subtitle_language.{key} must be one of {sorted(allowed)}; default was used")
    allowed_transports = {"openai_compatible", "antigravity_cli", "grok_cli", "codex_cli",
                          "claude_code_cli", "gemini_cli", "codebuddy_cli"}
    for key in ("polish_transport", "group_transport"):
        if result["models"][key] not in allowed_transports:
            result["models"][key] = defaults["models"][key]
            warnings.append(f"models.{key} has an unsupported AI transport; default was used")
    allowed_llm_protocols = {"auto", "responses", "chat_completions", "openai_compatible_chat", "anthropic_messages", "gemini_native"}
    for key in ("polish_protocol", "group_protocol"):
        if result["models"][key] not in allowed_llm_protocols:
            result["models"][key] = defaults["models"][key]
            warnings.append(f"models.{key} has an unsupported API protocol; default was used")
    from ..providers.recording_catalog import SERVICES
    allowed_api_protocols = {
        *SERVICES,
        "dashscope_multimodal",
        "openai_transcription",
        "azure_transcription",
        "openrouter_verbose_json",
        "dashscope_filetrans",
        "dashscope_asr_flash",
        "spark_wss",
        "mosi_transcriptions",
        # 2026-12-04: MAI-Transcribe through Azure Speech / Vercel AI Gateway.
        "azure_speech_transcribe",
        "vercel_gateway_transcription",
    }
    # 三十八轮：旧 openrouter multipart 通道已删除——存量配置迁移到字级通道
    # （同模型同端点，请求体升级为 JSON input_audio + word 粒度）。
    if result["models"]["qwen_asr_api_provider"] == "openrouter":
        result["models"]["qwen_asr_api_provider"] = "openrouter_word"
        if result["models"]["qwen_asr_api_protocol"] == "openai_transcription":
            result["models"]["qwen_asr_api_protocol"] = "openrouter_verbose_json"
        warnings.append(
            "models.qwen_asr_api_provider openrouter was migrated to openrouter_word"
            " (word-level timestamps channel)"
        )
    # Retired choices migrate only the cloud-ASR role. Existing endpoint,
    # workspace, OSS, main ASR choice and provider-owned credentials stay owned.
    # Idempotent recognition policy migration. Old speaker_enabled/single/
    # independent-backend values cannot overwrite newly returned ASR labels.
    # The chosen ASR itself is never changed.
    from ..recognition.speaker_strategy import resolve
    result["models"]["speaker_source"] = resolve(result)
    cloud = result["models"]
    retired_qwen = {"qwen_filetrans", "qwen31_flash", "dashscope_qwen_audio"}
    # Only this former preset/model pair is automatically upgraded. A user
    # supplied deployment or an unrelated provider is never renamed here.
    legacy_short = (cloud.get("qwen_asr_api_provider") == "dashscope"
                    and cloud.get("qwen_asr_api_model") == "qwen3-asr-flash")
    if cloud.get("qwen_asr_api_provider") in retired_qwen or legacy_short:
        old_provider = cloud["qwen_asr_api_provider"]
        cloud["qwen_asr_api_provider"] = "qwen31_filetrans"
        cloud["qwen_asr_api_protocol"] = "dashscope_filetrans"
        cloud["qwen_asr_api_model"] = "qwen-audio-3.1-asr-flash-filetrans"
        # A short-audio multimodal endpoint cannot accept asynchronous jobs.
        # Keep the same service host/workspace and only change its protocol path.
        url = str(cloud.get("qwen_asr_api_url") or "")
        suffix = "/api/v1/services/aigc/multimodal-generation/generation"
        if url.endswith(suffix):
            cloud["qwen_asr_api_url"] = url[:-len(suffix)] + "/api/v1/services/audio/asr/transcription"
        warnings.append(f"cloud ASR {old_provider} migrated to Qwen Audio 3.1 Filetrans; endpoint ownership retained")
    if result["models"]["qwen_asr_api_protocol"] not in allowed_api_protocols:
        result["models"]["qwen_asr_api_protocol"] = defaults["models"]["qwen_asr_api_protocol"]
        warnings.append(
            "models.qwen_asr_api_protocol must be dashscope_multimodal, openai_transcription,"
            " azure_transcription, openrouter_verbose_json or dashscope_filetrans; default was used"
        )
    # 四十轮：OSS 临时中转配置（非密钥字段；凭据在 DPAPI）。
    for key in ("oss_region", "oss_endpoint", "oss_bucket"):
        value = str(result["models"].get(key, "") or "").strip()
        if value != result["models"].get(key):
            result["models"][key] = value
    prefix = str(result["models"].get("oss_prefix") or "asr-temp/").strip().lstrip("/")
    result["models"]["oss_prefix"] = prefix if prefix.endswith("/") else prefix + "/"
    endpoint_value = str(result["models"].get("oss_endpoint") or "").strip()
    if endpoint_value and not endpoint_value.lower().startswith("https://"):
        result["models"]["oss_endpoint"] = defaults["models"]["oss_endpoint"]
        warnings.append("models.oss_endpoint must be an https URL; default was used")
    try:
        ttl = int(result["models"].get("oss_signed_url_ttl") or 86400)
    except (TypeError, ValueError):
        ttl = 86400
    result["models"]["oss_signed_url_ttl"] = min(604800, max(300, ttl))
    raw_auto_delete = result["models"].get("oss_auto_delete", True)
    if not isinstance(raw_auto_delete, bool):
        result["models"]["oss_auto_delete"] = (
            str(raw_auto_delete).strip().lower() not in {"false", "0", "no", "off"}
        )
    if result["models"].get("api_transcribe_style") not in {"clean", "verbatim"}:
        result["models"]["api_transcribe_style"] = "clean"
        warnings.append(
            "models.api_transcribe_style must be clean or verbatim; default was used"
        )
    allowed_dialogue_modes = {"all_dialogue", "host_priority", "host_only"}
    if result["switches"]["dialogue_coverage_mode"] not in allowed_dialogue_modes:
        result["switches"]["dialogue_coverage_mode"] = defaults["switches"][
            "dialogue_coverage_mode"
        ]
        warnings.append(
            "switches.dialogue_coverage_mode must be all_dialogue, host_priority or host_only; default was used"
        )

    if result["performance"]["compositor_backend"] not in {"auto", "off"}:
        result["performance"]["compositor_backend"] = defaults["performance"]["compositor_backend"]
        warnings.append("performance.compositor_backend must be auto or off; default was used")

    # 旧设置只有布尔开关。首次升级时保留用户原来的开/关意图。
    supplied_models = payload.get("models", {}) if isinstance(payload, dict) else {}
    supplied_switches = payload.get("switches", {}) if isinstance(payload, dict) else {}
    if "qwen_asr_backend" not in supplied_models and supplied_switches.get(
        "enable_qwen_asr_reference"
    ) is False:
        result["models"]["qwen_asr_backend"] = "off"
    if "firered_asr_backend" not in supplied_models and supplied_switches.get(
        "enable_firered_boundary_refinement"
    ) is False:
        result["models"]["firered_asr_backend"] = "off"
    return result, warnings


def load_runtime_settings(project_root=None):
    """Return validated settings, source path and non-fatal validation warnings."""
    path = project_settings_path(project_root)
    if not project_root:
        _migrate_settings_into_stable_root(path)
    try:
        from . import kept_copy
        payload = kept_copy.load(path)
    except (OSError, ValueError) as exc:
        return copy.deepcopy(DEFAULT_SETTINGS), str(path), [f"settings file could not be read: {exc}"]
    if payload is None:
        return copy.deepcopy(DEFAULT_SETTINGS), str(path), ["settings file was not found; defaults were used"]
    settings, warnings = _merge_known_settings(DEFAULT_SETTINGS, payload)
    if payload.get("schema_version", 1) != 1:
        warnings.append("unsupported schema_version; known settings were loaded")
    return settings, str(path), warnings


def save_runtime_settings(settings, project_root=None):
    """Persist validated non-secret settings with an atomic replace."""
    validated, warnings = _merge_known_settings(DEFAULT_SETTINGS, settings)
    validated["schema_version"] = 1
    path = project_settings_path(project_root)
    from . import kept_copy
    kept_copy.write_json(path, validated)
    return validated, str(path), warnings
