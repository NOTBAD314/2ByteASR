<div align="center">

<img src="assets/2byteasr-icon-transparent.png" width="96" alt="2ByteASR logo" />

# 2ByteASR

**拖进视频，出字幕 —— 面向中文游戏实况的本地字幕流水线**

[中文](README.md) · [English](README_EN.md) · [日本語](README_JA.md)

![License](https://img.shields.io/badge/license-Apache--2.0-green)
![Platform](https://img.shields.io/badge/platform-Windows-blue)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12-blue)
![GPU](https://img.shields.io/badge/GPU-NVIDIA%20CUDA-brightgreen)

</div>

**2026-10-07 本机日常入口已更新。** 原入口 `C:\Users\12\Desktop\2ByteASR\2ByteASR.exe` 及两条开始菜单快捷方式实际启动完整新 `dist/2ByteASR`；已接入 R3 集成成果与统一模型卡片、动作后版本选择及技术资料修正。Build ID `P9A-R7 2026-10-07 08:16:08 UTC git b77d1dd+`，运行源 `66a4d920…e84db`/1391。真实日常 1.5B 短识别→Studio→SRT、配置联动与退出重启已验；原 MOSS/FireRed/Qwen 组合及用户设置保留，DiariZen未自动开启。7B仍资源阻塞、推理未验证，公开发行许可未放行。[准确身份、实际截图、分项状态和旧版恢复](releases/local-model-workshop-daily-20261007/README.zh-CN.md)。这次已替换本机日常程序，旧独立候选记录中的“未替换日常”仅描述各自历史轮次。


---

## ✨ 特性

- 🎙️ **说话人分离**：自动识别多位主播，输出「主播分轨 SRT」，同时说话也不丢
- 🧬 **三路转写交叉校验**：MOSS 骨架 + FireRed 字级证据 + Qwen3-ASR API/本地复核，多模型仲裁减少错字
- 🔒 **后端可选**：Qwen 复核可选便宜的 DashScope API、本地 1.7B 或关闭；API 密钥用 Windows DPAPI 加密保存
- 🖥️ **一键安装**：Release 安装包自动配置环境并下载模型，断点续传
- 🧹 **自动回收安装缓存**：环境成功创建后删除项目内 `.uv-cache`，避免额外重复占用约 8 GB；失败时保留以便续传
- 📄 **多格式输出**：剪映文稿 TXT、总 SRT、主播分轨 SRT、任务报告（含每个错误修正的可追溯记录）
- ⚡ **断点续跑**：同一素材二次运行命中阶段缓存，通常快很多

## 🖼️ 界面一览

| 工作台 | 处理进度 | 完成结果 |
| --- | --- | --- |
| ![工作台](assets/screenshots/ui-settings.png) | ![进度](assets/screenshots/ui-progress.png) | ![结果](assets/screenshots/ui-result.png) |

## 🔄 处理流程

```mermaid
flowchart LR
  A[视频/音频] --> B[统一 16kHz 音频]
  B --> C[MOSS 转写 + 说话人分离]
  C --> D[FireRed 字级证据]
  C --> E[Qwen3-ASR API 或本地复核]
  D --> F[多模型仲裁]
  E --> F
  F --> G[云端受限校对 *]
  G --> H[断句 + 时间轴校准]
  H --> I[剪映文稿 / SRT / 主播分轨]
```

> \* 云端校对默认可用；开启后仅发送转写文本，原文保护与断句约束由内置只读提示词强制保证。

## 🚀 快速开始

| 版本 | 大小（0.1.15 实测） | 是否含模型 | 使用方式 |
|---|---:|---|---|
| Setup | 约 952 MB | 否 | 安装到当前用户目录，自动创建快捷方式，配置窗口下载模型 |
| Lite | 约 1.16 GB | 否 | 解压后运行 `setup_2byteasr.bat`，工具和 Python 依赖可离线安装，模型走国内镜像 |
| Portable | 约 10.05 GB | 是 | 解压后运行 `setup_2byteasr.bat`，模型、工具和 Python 依赖均在包内 |

### 方式一：便携精简版（推荐，国内网络友好）

1. 从 [Releases](https://github.com/NOTBAD314/2ByteASR/releases) 下载 `2ByteASR-Lite-<版本>.7z`（约 1 GB，内置 git/ffmpeg/python/uv 与全部 Python 依赖，离线安装）并解压到任意目录（如 `D:\2ByteASR`）
2. 双击 `setup_2byteasr.bat` —— 内置 git/ffmpeg/python/uv，**无需联网安装任何工具**
3. 自动完成：Python 环境（本地安装）→ 依赖包（优先使用包内 wheels）→ 模型下载（国内镜像，约 7 GB，可断点续传）
4. 双击 `2ByteASR.exe`，把视频或音频**拖进窗口**，点击开始

> 完整 Portable（约 10.05 GB）包含全部模型、工具和 Python 依赖，首次仍需运行 `setup_2byteasr.bat` 在本机创建环境，但不需要联网下载这些内容。因超过 GitHub 单文件限制，应通过网盘等渠道分发（见 Releases 说明）。

### 方式二：安装包

1. 从 [Releases](https://github.com/NOTBAD314/2ByteASR/releases) 下载 `2ByteASR-Setup-<版本>.exe` 并安装
2. 保持勾选「首次配置环境并下载模型」，等待模型下载完成（默认约 7 GB；Qwen 复核默认走 API，也可附加下载本地模型后约 11.7 GB）
3. 双击桌面「2ByteASR」，把视频或音频**拖进窗口**，点击开始

### 方式三：从源码运行

```bat
setup_environment.bat    :: 创建 Python 环境并获取固定版本依赖
download_models.bat      :: 下载模型（输入 YES 确认）
install_shortcut.bat     :: 安装桌面快捷方式
```

之后把媒体文件直接拖到 `2ByteASR.bat` 上即可。

### 系统要求

- Windows 10/11 x64
- NVIDIA 显卡（建议 8GB+ 显存；**显存更低或显卡稍弱也能运行，只是更慢**）
- 模型默认约 7 GB（含可选 Qwen 约 11.7 GB），建议安装盘预留 15GB 以上

### 🌐 国内网络

安装流程已针对国内网络优化，无需额外配置：

- **模型下载**：默认走 HuggingFace 国内镜像（hf-mirror.com）；如需官方源，设置环境变量 `HF_ENDPOINT=https://huggingface.co`
- **模型组合**：默认约 7GB（MOSS 转写/说话人、FireRed 字级时间轴、声纹）。本地 Qwen3-ASR 约 4.7GB，通常识别更准确，并为每个时间片段增加独立文字与词汇证据；DashScope API 更快、免下载且不占本地显存，但需要联网、账户额度和用户自行配置 API Key。安装时默认不勾选本地模型，之后仍可在软件内自由切换 API / 本地 / 关闭。

### Qwen ASR API 设置

1. 打开阿里云官方[获取 API Key](https://help.aliyun.com/zh/model-studio/get-api-key)页面，进入百炼控制台并创建 Key；Key 明文关闭弹窗后无法再次查看，请立即复制保存。
2. 在 2ByteASR 的“语音识别增强后端”中选择“API（更快、免下载，需配置 Key）”。
3. 保留程序预填的 `qwen3-asr-flash` 和 API 地址，将 Key 粘贴到“API 密钥”，点击“保存识别后端”。密钥只会以 Windows DPAPI 加密形式保存在本机。
4. 界面内也可以点击“API 设置教程”直接打开官方页面。若更看重精度与隐私，可下载并切换到本地 Qwen3-ASR。
- **Python 依赖**：默认走清华 PyPI 镜像；可用 `UV_DEFAULT_INDEX` 覆盖
- **Python 本体**：python.org 官方与华为云镜像自动切换
- **离线安装**：网络确实很差的机器，可下载离线素材包（`models/` + `third_party/`，约 12GB，见 Releases 附件说明）。用法：解压后把 `models` 和 `third_party` 两个文件夹复制到安装目录（便携版解压目录，或安装版 `%LOCALAPPDATA%\Programs\2ByteASR\`），再运行 `setup_2byteasr.bat` 会自动跳过模型与源码下载（首次仍会安装 Python 环境，约几分钟）

#### 环境变量一览

| 变量 | 作用 | 默认 |
|---|---|---|
| `HF_ENDPOINT` | HuggingFace 下载源 | `https://hf-mirror.com` |
| `UV_DEFAULT_INDEX` | Python 依赖源 | 清华 PyPI 镜像 |
| `UV_CACHE_DIR` | 依赖缓存目录（避免占系统盘） | 项目内 `.uv-cache` |
| `2BYTEASR_INCLUDE_QWEN` | `=1` 时跳过提问、直接包含 Qwen 复核模型 | 未设置（交互提问） |
| `2BYTEASR_NO_QWEN` | `=1` 时跳过提问且不下载 Qwen | 未设置 |
| `2BYTEASR_CPU_ONLY` | `=1` 时即使有 NVIDIA 显卡也不升级 CUDA torch | 未设置（自动检测） |

GPU 机器会安装固定且配套的 `torch/torchaudio 2.11.0 + cu126`。RTX 20/30/40/50 系列无需另外安装完整 CUDA Toolkit；通常只需可用的 NVIDIA 驱动。若旧版曾装入 `cu130` 或 CPU 版 PyTorch，请关闭程序后运行“配置或修复 2ByteASR”，配置器会自动替换两套 Python 环境中的错误版本并执行 CUDA 自检。
| `2BYTEASR_FORCE_SETUP` | `=1` 时强制重装（重建环境；正常重跑会自动跳过已配置项） | 未设置 |

## 🗣️ 主播声纹（可选）

想让人名跟着声音走？每人放一段 5–14 秒的清晰独白 WAV 到 `%LOCALAPPDATA%\2ByteASR\host_voiceprints\samples\`，然后运行：

```bat
.venv-main\Scripts\python.exe register_host_voiceprint.py
```

不注册也可以分轨，只是跨视频时 `S01/S02` 标签不保证对应同一位主播。

## ☁️ 云端数据

本地模型不联网。选择 Qwen ASR API 时，VAD 切出的短音频和上下文提示会发送到 DashScope；开启云端校对与全文断句时，转写文本会发送到选择的 OpenAI 兼容服务（默认阿里云百炼）。API 密钥仅保存在本机（DPAPI 加密），报告与日志不含密钥；有隐私要求时可切换为本地或关闭相应云端阶段。

## 🛠️ 开发

```bat
run_tests.bat                                    :: 离线单元测试（无需 GPU/网络）
python scripts\check_release_hygiene.py          :: 发布前检查
```

详细文档：[架构](ARCHITECTURE.md) · [配置](CONFIGURATION.md) · [术语候选与在线词库](docs/specs/terminology-learning.md) · [更新维护](UPDATING.md) · [安全](SECURITY.md)

## 📄 许可证

[Apache-2.0](LICENSE) · 第三方归属见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
