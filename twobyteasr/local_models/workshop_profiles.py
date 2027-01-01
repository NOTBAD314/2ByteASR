"""Static workshop ordering, ratings and technical profiles. No GUI or runtime probes."""

from ..providers.recording_catalog import SERVICES as RECORDING_SERVICES


CANONICAL_MODEL_ORDER = (
    'mai_latest',  # 2026-12-04 (user): MAI-Transcribe 2.5 is the first card in 主力转写 and 在线 API
    'mosi_moss_pro',  # 2026-11-10: first card in 主力转写 and 在线 API
    'qwen_audio_4',  # 2027-01-01 (user): third
    *(key for key in RECORDING_SERVICES if key != 'seed_standard'),
    'qwen_cloud_filetrans','spark_asr_v2','qwen31_filetrans',
    "moss",
    "firered",
    "qwen_local",
    "firered_llm",
    "glm_asr_nano",
    "canary_qwen",
    "omni_asr_llm_7b",
    "sensevoice",
    "haas_ja",
    "cohere_transcribe",
    "cohere_transcribe_nano",
    "paraformer",
    "whisper",
    "funasr_nano",
    "qwen_aligner",
    "qwen_ultra_aligner",
    "qwen_ultra_head",
    "mfa_aligner",
    "mlx_qwen3_asr_0_6b",
    "mlx_qwen3_asr_1_7b",
    "mlx_qwen_aligner",
    "groq_api",
    "openai_api",
    'seed_standard',  # 2027-01-01 (user): far down, hardly anyone can open an account
    "custom_asr_api",
)


_RATING_WORDS = {1: "低", 2: "偏低", 3: "中", 4: "高", 5: "很高"}
_RATING_WORDS_EN = {1: "low", 2: "below average", 3: "medium", 4: "high", 5: "very high"}


# Structured technical notes are intentionally concise and conservative.  The
# model card stays newcomer-friendly; this data powers the opt-in detail panel
# with operating constraints and the role each model actually plays here.
_TECHNICAL_PROFILES = {
    "moss": {
        "purpose": "中文长音频的第一遍转写与说话人区分。",
        "strengths": "先保留完整语义，再向后续时间轴与文字复核提供稳定骨架。",
        "limits": "需要 NVIDIA CUDA；说话人标签是区分依据，不等同于自动识别真实姓名。",
        "io": "输入本地音频；输出初稿文本、分段和说话人证据。",
        "source": "2ByteASR 内置 MOSS 转写与说话人工作进程。",
        "url": "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize",
        "official": {
            "developer": "OpenMOSS",
            "series": "MOSS-Transcribe-Diarize",
            "params": "0.9B（端到端长音频多说话人模型）",
            "languages": ["中文"],
            "repo": "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize",
        },
        "capabilities": ["长音频", "说话人区分", "时间戳", "事件感知"],
        "benchmarks": [
            # Traceable from MOSS-Audio Technical Report (arXiv) Table 5 dataset-level CER.
            # We record as "reported CER on internal long-form multi-speaker sets" with conditions.
            {"metric": "CER", "value": "按 MOSS-Audio 技术报告 Table 5 在特定长音频/多说话人集合上报告", "dataset": "内部长音频多说话人集合", "condition": "端到端联合建模（转写+说话人+事件）", "hardware": "官方测试环境", "source": "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize"},
        ],
        "resources": "官方未提供统一硬件需求（2ByteASR 要求 NVIDIA CUDA）",
        "twobyte": {
            "position": "主力转写",
            "reason": "中文长音频 + 说话人区分，适合作为第一遍主力转写保留完整语义骨架。",
        },
    },
    "firered": {
        "purpose": "中文/方言语音识别与细粒度时间轴。",
        "strengths": "擅长补足字词首尾边界，适合作为 MOSS 初稿之后的时间轴阶段。",
        "limits": "本机运行需要 CUDA；时间戳质量仍会受原始音频、多人重叠说话影响。",
        "io": "输入音频；输出识别文字与可用于字幕切分的时间边界。",
        "source": "FireRedASR 官方项目。",
        "url": "https://github.com/FireRedTeam/FireRedASR",
        "hf": "https://huggingface.co/FireRedTeam/FireRedASR2-AED",
        "official": {
            "developer": "FireRedTeam",
            "series": "FireRedASR / FireRedASR2-AED",
            "params": "AED 模型（工业级全流程 ASR）",
            "languages": ["中文", "方言", "English"],
            "repo": "https://github.com/FireRedTeam/FireRedASR",
        },
        "capabilities": ["时间戳", "长音频", "方言", "歌词识别"],
        "benchmarks": [
            # FireRedTeam GitHub claims new SOTA on public Mandarin ASR benchmarks.
            # No exact CER numbers in primary README; record the SOTA claim with conditions.
            {"metric": "SOTA claim", "value": "公开 Mandarin ASR benchmarks 新 SOTA", "dataset": "公开中文 ASR benchmark", "condition": "官方报告（Mandarin ASR）", "hardware": "官方测试环境", "source": "https://github.com/FireRedTeam/FireRedASR"}
        ],
        "resources": "官方未提供统一硬件需求（2ByteASR 要求 NVIDIA CUDA 用于本地）",
        "twobyte": {
            "position": "字幕时间轴",
            "reason": "时间边界能力更适合第二阶段字幕时间轴。",
        },
    },
    "qwen_local": {
        "purpose": "多语言文字复核与术语证据补充。",
        "strengths": "对专名、多语言片段和文字差异提供第二路本地参考。",
        "limits": "下载体积与显存占用较高；它在本项目中是复核角色，不替代完整任务流程。",
        "io": "输入已分段的音频/文本上下文；输出文字候选和复核证据。",
        "source": "Qwen3-ASR 官方发布版本与 2ByteASR 本地适配。",
        "url": "https://github.com/QwenLM/Qwen3-ASR",
        "hf": "https://huggingface.co/Qwen/Qwen3-ASR-1.7B",
        "official": {
            "developer": "Qwen Team / Alibaba",
            "series": "Qwen3-ASR",
            "params": "1.7B",
            "languages": ["多语言"],
            "repo": "https://github.com/QwenLM/Qwen3-ASR",
        },
        "capabilities": ["多语言", "文字精度"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（本地运行需要 CUDA，较高显存）",
        "twobyte": {
            "position": "文字复核",
            "reason": "文字准确度与专名复核能力适合作为第三阶段复核。",
        },
    },
    "sensevoice": {
        "purpose": "轻量多语言语音识别与文字复核。",
        "strengths": "CPU 也可使用，对中文、粤语和常见多语种较友好。",
        "limits": "当前不提供 MOSS 的多人说话人骨架；更适合做独立文字证据。",
        "io": "输入音频；输出多语言文字结果及可选事件/情感信息。",
        "source": "FunAudioLLM SenseVoice 官方项目。",
        "url": "https://github.com/FunAudioLLM/SenseVoice",
        "hf": "https://huggingface.co/FunAudioLLM/SenseVoiceSmall",
        "official": {
            "developer": "FunAudioLLM (Alibaba)",
            "series": "SenseVoiceSmall",
            "params": "Small",
            "languages": ["中文", "粤语", "English", "日本語", "한국어"],
            "repo": "https://github.com/FunAudioLLM/SenseVoice",
        },
        "capabilities": ["多语言", "LID", "情感", "音频事件"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（轻量，可 CPU）",
    },
    "paraformer": {
        "purpose": "中文长音频识别与轻量时间轴后端。",
        "strengths": "非自回归路线、支持热词，可与 VAD/标点组件配合，速度取向明显。",
        "limits": "当前 2ByteASR 将它用于时间轴角色；主力多人转写仍以 MOSS 为准。",
        "io": "输入音频与可选热词；输出中文文字和后端提供的时间信息。",
        "source": "ModelScope FunASR 官方项目。",
        "url": "https://github.com/modelscope/FunASR",
        "modelscope": "https://modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch/summary",
        "official": {
            "developer": "FunASR / ModelScope",
            "series": "Paraformer Large",
            "params": "Large",
            "languages": ["中文"],
            "repo": "https://github.com/modelscope/FunASR",
        },
        "capabilities": ["热词", "时间戳", "长音频"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（轻量本地部署友好）",
    },
    "whisper": {
        "purpose": "通用多语言语音转写与复核。",
        "strengths": "语言覆盖广，适合混合语种或非中文内容提供第二路证据。",
        "limits": "不包含 MOSS 的说话人区分；不同硬件上的速度差异较大。",
        "io": "输入音频；输出转写文字和片段级时间信息。",
        "source": "OpenAI Whisper 官方项目。",
        "url": "https://github.com/openai/whisper",
        "official": {
            "developer": "OpenAI",
            "series": "Whisper large-v3-turbo",
            "params": "large-v3-turbo",
            "languages": ["多语言"],
            "repo": "https://github.com/openai/whisper",
        },
        "capabilities": ["多语言", "时间戳"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（本地部署需 GPU 加速效果佳）",
    },
    "qwen_aligner": {
        "purpose": "根据已有文字生成字级或词级强制对齐时间轴。",
        "strengths": "适合已有可靠初稿时精修字幕边界，并支持多语种对齐。",
        "limits": "它不是从零转写模型；需要已有文字。没有 NVIDIA CUDA 时用 CPU 运行，较慢。",
        "io": "输入音频加已有文本；输出字/词与音频时间边界的对齐结果。",
        "source": "Qwen3-ForcedAligner 官方模型卡。",
        "url": "https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B",
    },
    "funasr_nano": {
        "purpose": "中文方言与多语种的本地文字复核。",
        "strengths": "覆盖中文方言与多语种，可为已有主流程补充文本证据。",
        "limits": "当前在 2ByteASR 中不是多人主力骨架；性能取决于本机设备与音频条件。",
        "io": "输入音频；输出多语种文字结果，供复核阶段使用。",
        "source": "FunAudioLLM Fun-ASR 官方项目。",
        "url": "https://github.com/FunAudioLLM/Fun-ASR",
    },
}

_TECHNICAL_PROFILES_EN = {
    "moss": {
        "purpose": "First-pass transcription and speaker separation for long Chinese audio.",
        "strengths": "Keeps a complete semantic backbone for later timeline and text-review stages.",
        "limits": "Requires NVIDIA CUDA. Speaker labels distinguish voices; they do not identify real people.",
        "io": "Input: local audio. Output: draft transcript, segments and speaker evidence.",
        "source": "2ByteASR's bundled MOSS transcription and speaker worker.",
        "url": "https://github.com/OpenMOSS/MOSS-Audio",
        "official": {
            "developer": "OpenMOSS / 2ByteASR integration",
            "series": "MOSS-Audio transcription + diarization worker",
            "params": "Packaged worker (no single public checkpoint)",
            "languages": ["Chinese"],
            "repo": "https://github.com/OpenMOSS/MOSS-Audio",
        },
        "capabilities": ["Long audio", "Speaker separation"],
        "benchmarks": [],
        "resources": "Official uniform hardware requirements not published (2ByteASR requires NVIDIA CUDA)",
    },
    "firered": {
        "purpose": "Chinese / dialect recognition with fine-grained subtitle timing.",
        "strengths": "Improves word-boundary timing after a MOSS draft.",
        "limits": "Local use requires CUDA; timestamp quality still depends on the audio and overlapping speakers.",
        "io": "Input: audio. Output: recognized text and subtitle-ready time boundaries.",
        "source": "FireRedASR official project.",
        "url": "https://github.com/FireRedTeam/FireRedASR",
        "hf": "https://huggingface.co/FireRedTeam/FireRedASR2-AED",
        "official": {
            "developer": "FireRedTeam",
            "series": "FireRedASR / FireRedASR2-AED",
            "params": "AED",
            "languages": ["Chinese", "Dialects", "English"],
            "repo": "https://github.com/FireRedTeam/FireRedASR",
        },
        "capabilities": ["Timestamp", "Long audio", "Dialect", "Lyrics"],
        "benchmarks": [
            {"metric": "SOTA", "value": "New SOTA on public Mandarin ASR benchmarks", "dataset": "Public Mandarin ASR", "condition": "Official report", "hardware": "Official test env"}
        ],
        "resources": "Official hardware requirements not uniformly published (2ByteASR uses CUDA locally)",
    },
    "qwen_local": {
        "purpose": "Multilingual text review and terminology evidence.",
        "strengths": "Offers a second local reference for named entities, multilingual clips and wording differences.",
        "limits": "Needs a large download and GPU memory; it is a review role here, not a replacement for the full workflow.",
        "io": "Input: segmented audio / text context. Output: text candidates and review evidence.",
        "source": "Qwen3-ASR official release with the 2ByteASR local adapter.",
        "url": "https://github.com/QwenLM/Qwen3-ASR",
        "hf": "https://huggingface.co/Qwen/Qwen3-ASR-1.7B",
        "official": {
            "developer": "Qwen Team / Alibaba",
            "series": "Qwen3-ASR",
            "params": "1.7B",
            "languages": ["Multilingual"],
            "repo": "https://github.com/QwenLM/Qwen3-ASR",
        },
        "capabilities": ["Multilingual", "Text precision"],
        "benchmarks": [],
        "resources": "Official hardware requirements not uniformly published (local needs CUDA, higher VRAM)",
    },
    "sensevoice": {
        "purpose": "Lightweight multilingual recognition and text review.",
        "strengths": "Can run on CPU and works well for Chinese, Cantonese and common languages.",
        "limits": "Does not provide MOSS's multi-speaker backbone; best used as independent text evidence.",
        "io": "Input: audio. Output: multilingual text plus optional event / emotion signals.",
        "source": "FunAudioLLM SenseVoice official project.",
        "url": "https://github.com/FunAudioLLM/SenseVoice",
        "hf": "https://huggingface.co/FunAudioLLM/SenseVoiceSmall",
        "official": {
            "developer": "FunAudioLLM (Alibaba)",
            "series": "SenseVoiceSmall",
            "params": "Small",
            "languages": ["Chinese", "Cantonese", "English", "Japanese", "Korean"],
            "repo": "https://github.com/FunAudioLLM/SenseVoice",
        },
        "capabilities": ["Multilingual", "LID", "Emotion", "Audio event"],
        "benchmarks": [],
        "resources": "Official uniform hardware requirements not published (lightweight, CPU-capable)",
    },
    "paraformer": {
        "purpose": "Chinese long-audio recognition and a lightweight timeline backend.",
        "strengths": "Non-autoregressive design with hot-word support; pairs with VAD and punctuation components and favors speed.",
        "limits": "2ByteASR currently uses it for the timeline role; MOSS remains the reference for primary multi-speaker transcription.",
        "io": "Input: audio plus optional hot words. Output: Chinese text and backend timing information.",
        "source": "ModelScope FunASR official project.",
        "url": "https://github.com/modelscope/FunASR",
        "modelscope": "https://modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch/summary",
        "official": {
            "developer": "FunASR / ModelScope",
            "series": "Paraformer Large",
            "params": "Large",
            "languages": ["Chinese"],
            "repo": "https://github.com/modelscope/FunASR",
        },
        "capabilities": ["Hotword", "Timestamp", "Long audio"],
        "benchmarks": [],
        "resources": "Official uniform hardware requirements not published (lightweight-friendly local deploy)",
    },
    "whisper": {
        "purpose": "General multilingual transcription and review.",
        "strengths": "Broad language coverage makes it useful as a second source for mixed-language content.",
        "limits": "No MOSS-style speaker separation; speed varies notably by hardware.",
        "io": "Input: audio. Output: transcription text and segment-level timing.",
        "source": "OpenAI Whisper official project.",
    },
    "qwen_aligner": {
        "purpose": "Character- or word-level forced alignment from existing text.",
        "strengths": "Refines subtitle boundaries when a reliable draft already exists and supports multilingual alignment.",
        "limits": "It is not a from-scratch transcriber: existing text is required. Without NVIDIA CUDA it runs on the CPU, more slowly.",
        "io": "Input: audio plus existing text. Output: character / word alignment time boundaries.",
        "source": "Qwen3-ForcedAligner official model card.",
    },
    "funasr_nano": {
        "purpose": "Local text review for Chinese dialects and multiple languages.",
        "strengths": "Covers Chinese dialects and multilingual content, adding evidence to an existing pipeline.",
        "limits": "It is not the multi-speaker primary backbone in 2ByteASR; performance depends on the machine and audio conditions.",
        "io": "Input: audio. Output: multilingual text for the review stage.",
        "source": "FunAudioLLM Fun-ASR official project.",
    },
}
