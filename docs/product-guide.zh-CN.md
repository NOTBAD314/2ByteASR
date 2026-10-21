# 兔白字幕：安装、模型与高级使用

0.5.0 平台状态：Windows 修复版已完成本地识别、编辑剪切、字幕和短视频导出验证；macOS Apple Silicon 实验版已完成 SenseVoice CPU 主流程验证，仅 ad hoc 签名，未作 Developer ID 签名/公证。当前尚无公开安装包；Docker 产品方向已撤下。

## 安装与准备

当前尚无公开安装包；内部测试候选不是公开下载版本。此仓库仅提供独立源码范围，不是现有完整 Setup 的全部对应源码。

1. 阅读[源码范围与构建条件](../SOURCE_ONLY_SCOPE.md)，在独立环境中准备有权使用的外部依赖。后续步骤描述依赖准备后的产品使用。
2. 打开模型工坊，下载所选模型的权重并准备运行环境。
3. 使用在线服务时，填写对应服务的账号或 API 密钥。不知道怎么申请：在模型工坊「在线 API」里点服务卡片的“配置”，会打开「申请与设置 API」，每家服务都有从零申请的步骤、官方链接和测试按钮；文字版见[教程目录](api-setup/README.md)。没有 NVIDIA 显卡时能用哪些方案，见[各平台能力与证据](architecture/platform-support.md)。
4. 导入视频或音频，选择识别方案，开始生成字幕。

**模型和运行环境放在哪里**：新安装放在程序所在的文件夹里（`models`、`runtimes`），按所选模型需要几 GB 到几十 GB，所以 C 盘空间少时，安装时请选其他磁盘。2026-10-17 以前装好的，运行环境仍在 `%LOCALAPPDATA%\2ByteASR\runtimes`，继续可用。想腾出 C 盘：「应用设置 → 存储与缓存 → 移到其他位置…」，选一个其他磁盘上的空文件夹，模型和运行环境会一起移过去；新位置检查能正常启动后才删除旧文件，出错会还原，不用重新下载。识别、下载或导出进行中不能移动。

默认采用深葡萄紫主题。进入外观设置，可以更换配色。

## 选择模型

主力转写、字词时间轴和文字复核各有用途，可以按语言、设备与接口条件自由组合。

| 角色 | 作用 | 常用方案 |
| --- | --- | --- |
| 主力转写 | 识别语音、生成文本，按模型提供说话人区分 | MOSS、SenseVoice、Whisper |
| 字词时间轴 | 定位字词边界，辅助断句和时间校准 | FireRedASR2-AED、Paraformer、独立对齐器 |
| 文字复核 | 对照文本候选，校对错词、专名和上下文 | Qwen3-ASR、本地或在线复核方案 |

在模型工坊查看各方案的运行要求。SenseVoice 支持 CPU；MOSS、FireRedASR2-AED、Qwen3-ASR 1.7B 和 Qwen3-ForcedAligner 使用 NVIDIA CUDA。模型下载完成后，本地识别可离线运行。

AI 断句、文本校对、术语搜索、字幕设计和片段分析按需启用。在线服务使用自己的账号或密钥，并按服务提供方的规则计费；相应素材或文本会发送到所选服务。

## 输入与输出

| 用途 | 格式 |
| --- | --- |
| 视频输入 | MP4、MOV、MKV、WebM、FLV、AVI |
| 音频输入 | MP3、WAV、M4A、FLAC、AAC |
| Studio 字幕导入 | SRT、ASS |
| 字幕与文稿输出 | SRT、ASS、TXT、JSON、说话人分轨 |
| 视频输出 | MP4、MKV、MOV |

在 Studio 中选择字幕和片段，调整文本、时间、样式与画面，再导出所需格式。工程保留编辑状态，方便下次接着制作。

## 从源码运行与构建

在 Windows 仓库目录中准备环境并启动：

```powershell
.\setup_environment.bat
.\.venv-main\Scripts\python.exe quick_start.py
```

开发与测试步骤见[贡献指南](../CONTRIBUTING.md)；外部依赖、缺少的输入及构建限制见[源码范围](../SOURCE_ONLY_SCOPE.md)和[构建说明](../BUILD_FROM_SOURCE.md)。此源码树未验证可直接完整打包。

## 反馈问题

在[Issues](https://github.com/NOTBAD314/2ByteASR/issues)附上版本、模型、复现步骤和截图，便于定位问题。

[返回产品介绍](../README.md) · [界面与功能展示](product-demo.zh-CN.md) · [第三方组件](../THIRD_PARTY_NOTICES.md)
