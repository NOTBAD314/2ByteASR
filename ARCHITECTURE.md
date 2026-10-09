# 2ByteASR 架构总览

## 先用白话了解它怎么工作

软件主要做五件事：读入视频和录音，把话写出来，安排每句字幕的出现时间，让人编辑和做效果，最后输出字幕或视频。不同模型提供各自的识别结果，软件把它们放在一起对照；人工改过的内容需要受到保护。

播放时看到的剪辑与最后导出的内容应使用同一套时间安排。安装包负责把程序和必要工具带到电脑上，识别模型则按实际方案准备。检查必须区分源码、打包程序和用户日常入口。

| 想了解哪部分 | 去哪里 |
| --- | --- |
| 语音怎么变成字幕 | [识别说明](docs/architecture/recognition.md) |
| 编辑、播放和导出怎么配合 | [工作台说明](docs/architecture/studio.md) |
| 安装、模型下载和更新 | [安装说明](docs/architecture/packaging.md) |
| 项目现在有什么变化 | [当前状态](docs/PROJECT_STATE.md) |

下方是给维护者的模块地图，保留精确名称，便于找到代码。陌生词可查[白话词表](docs/GLOSSARY.md)。

## 原有模块地图

> 本文是**地图**：一眼看清系统分层与模块家族，然后按需深入。
> 深度文档：`docs/architecture/recognition.md`（转写管线）· `docs/architecture/studio.md`（Studio/播放/视觉）·
> `docs/architecture/packaging.md`（安装/冻结/模型下载）。
> 当前项目状态见 `docs/PROJECT_STATE.md`；Agent 工作规则见 `AGENTS.md`。

## 产品一句话

拖进视频 → 本地三路 ASR 仲裁（MOSS 骨架 + FireRed 字级证据 + Qwen 复核）→ 断句/时间轴 →
剪映文稿 / SRT / 主播分轨；Subtitle Studio 提供逐 cue 编辑、特效预览与压制导出。

## 运行入口

```text
2ByteASR.bat / 2ByteASR.exe
  → quick_start.py（环境探测与启动跟踪）
  → twobyteasr.ui.MainWindow（PySide6 主界面）
  → twobyteasr.service.run_media_queue（UI ↔ 字幕核心唯一队列接口）
  → moss_firered_pipeline.process_media（11 阶段媒体流程）
```

## 分层与模块家族

| 层 | 模块家族（代表） | 边界要点 |
|---|---|---|
| 入口/壳 | `quick_start.py`、`__main__.py`、`ui.py`、`main_ui_*`、`single_instance`、`updater` | UI 只消费 `PipelineEvent`；设置/进度/结果展示 |
| 队列服务 | `service.py`、`runtime.py`、`pipeline_runtime.py` | headless 编排；`RuntimeContext` 为每队列唯一事实源 |
| 转写核心 | `moss_firered_pipeline.py`、`asr.py`、`asr_schema.py`、`correction*`、`segmentation*`、`grouping`、`cue_cleanup`、`text_rules`、`timing`、`output`、`cache`、`reporting` | 模型只出证据不写成品；缓存签名含影响输出的参数 |
| 术语/词库 | `domain_terms`、`glossary_*`、`term_constants` | 只从稳定人工编辑学习；多词库合并 |
| AI 适配 | `llm_adapter`、`llm_config`、`ai_providers`、`provider_service` | 常驻 broker；密钥 DPAPI 加密 |
| Studio 编辑 | `studio_ui` + `studio_*`（~45 模块：workspace/timeline/cue/edit/style/media/ai/export…）、`studio_project` | save/autosave 留在 `studio_ui`；统一 Undo 栈 |
| Studio 播放 | `studio_mpv`、`playback_clock`、`media_service`、`audio_*`、`waveform_cache` | `playback_clock` 单一时钟权威；transport 同源派生 |
| 视觉渲染 | `advanced_live_renderer`、`advanced_renderer`、`renderer_service`、`visual_runtime`、`live_layer_cache`、`style_recipe`、`effect_dsl`、`motion_library` | LIVE 近似立即发布 + Remotion Fidelity 后台；双端同步实现原语 |
| UI 系统 | `ui_theme`、`theme_manager`、`qss_retheme`、`design/`（tokens/components、`control_qss`/`surface_qss`/`semantic_qss`/`studio_qss` 最后一层）、`progress_widgets`、`ui_widgets`、`ui_motion`、`typography`、`themed_icons` | 主题 token 化；运行时重主题走 `qss_retheme`；状态色/身份色/字重规则见 ADR0094 |
| 环境/打包 | `environment*`、`hardware`、`model_*`、`repository_download`、`build_identity`、`packaging/`、`scripts/*_install*.ps1` | 详见 packaging.md |
| 兼容门面 | `subtitle_core.py` | 只读常量与旧 API；新算法禁止入内 |

## 性能依赖图（转写）

```text
统一 16k 音频
  ├─ MOSS（GPU，长素材最多双路分块） ─┐
  ├─ FireRedVAD（CPU，与 MOSS 并行） ─┼─ 主播主稿
  └─ FireRed-AED（GPU） ───────────────┘
          └─ Qwen3-ASR（与 FireRed 并行，VAD 短块 batch=8）

主播主稿 → 云端受限校对 → 云端全文断句 → 本地时间轴保护 → 事务输出
```

## 修改边界（最常被引用的五条）

1. UI 不直接调模型/字幕规则，只走 `service.run_media_queue`。
2. 会改变模型输出的参数必须进缓存签名。
3. Studio 播放状态一律从 `playback_clock` / active service 派生，禁止第二份状态。
4. 视觉效果改动的验收 = 双渲染器语义测试 + 真实窗口像素验证（见 `docs/VERIFICATION.md`）。
5. 一切子进程经 `twobyteasr/processes.py` 隐藏启动；打包形态的验收必须重建 EXE 后在 frozen 进程内审计
  （Build Truth，见 `docs/VERIFICATION.md`）。

## 历史布局说明

- `moss_firered_pipeline.py`（根目录，~17 万字符）与根目录 worker 脚本
  （`moss_worker.py`、`qwen_asr_worker.py`、`firered_aed_worker.py`、`speaker_embed_worker.py` 等）
  是多进程 worker 布局的历史既成事实，重排需要专门一轮，日常不要顺手搬动。
- 阶段审计模块（`p*_runtime_audit.py`、`p9a_r*_packaged_audit.py`）历史上为打包验收内嵌，待收敛（KNOWN_ISSUES）。
