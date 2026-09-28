# Third-party notices

本次 0.2.6-test.2 实际载荷的许可文件在 `licenses/`、各 npm 包、字体目录和 wheel 内。
具体版本与尚未关闭的公开分发条件见 `licenses/DISTRIBUTION-STATUS.md`。
不包含模型权重、完整 GIMP、系统 Git/Python/uv 安装器。按需准备的私有运行库不修改全局工具。
随包 Remotion 4.0.513 使用自定义 Free/Company License（非 MIT）；Node.js v24.13.0 的完整通知随包。
实际 FFmpeg 9.0 为 GPLv3-enabled 构建，不能用下表中 LGPL 的可能选项描述它。


2ByteASR release packages may bundle the following tools, source projects, fonts, Python packages, and (in the full portable package) model weights. Some components are downloaded during setup instead. All remain subject to their own licenses and model cards.

| Component | Upstream | License |
| --- | --- | --- |
| MOSS-Transcribe-Diarize source and model | [OpenMOSS](https://github.com/OpenMOSS/MOSS-Transcribe-Diarize) / [model card](https://huggingface.co/OpenMOSS-Team/MOSS-Transcribe-Diarize) | Apache-2.0 |
| FireRedASR2S source | [FireRedTeam](https://github.com/FireRedTeam/FireRedASR2S) | Apache-2.0 |
| FireRedASR2-AED | [model card](https://huggingface.co/FireRedTeam/FireRedASR2-AED) | Apache-2.0 |
| FireRedVAD | [model card](https://huggingface.co/FireRedTeam/FireRedVAD) | Apache-2.0 |
| Qwen3-ASR-1.7B | [model card](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) | Apache-2.0 |
| Qwen3-ForcedAligner-0.6B | [model card](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B) | Apache-2.0 |
| Whisper large-v3-turbo | [model card](https://huggingface.co/openai/whisper-large-v3-turbo) | MIT |
| SenseVoice Small | [model card](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) | See upstream model card / FunAudioLLM terms |
| Paraformer zh | [model card](https://huggingface.co/funasr/paraformer-zh) | MIT |
| Fun-ASR Nano 2512 | [model card](https://huggingface.co/FunAudioLLM/Fun-ASR-Nano-2512) | See upstream model card / FunAudioLLM terms |
| FunASR runtime toolkit | [modelscope/FunASR](https://github.com/modelscope/FunASR) | MIT |
| SpeechBrain ECAPA speaker embedding | [model card](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb) | Apache-2.0 |
| PySide6 / Qt for Python | [Qt for Python](https://doc.qt.io/qtforpython-6/) | LGPL-3.0-only / GPL-3.0-only / commercial, at the user's option |
| QtAwesome | [spyder-ide/qtawesome](https://github.com/spyder-ide/qtawesome) | MIT |
| Font Awesome Free icons used through QtAwesome | [Font Awesome Free](https://fontawesome.com/license/free) | CC BY 4.0 (icons), SIL OFL 1.1 (fonts), MIT (code) |
| Model-workshop vendor/project marks | Official GitHub organizations or upstream repositories for OpenMOSS, FireRedTeam, QwenLM, ModelScope/FunASR, OpenAI and Groq | Names and marks remain the property of their respective owners; inclusion is only for model/provider identification |
| Python runtime installers | [Python Software Foundation](https://www.python.org/downloads/) | Python Software Foundation License 2.0 |
| uv | [astral-sh/uv](https://github.com/astral-sh/uv) | Apache-2.0 OR MIT |
| Git for Windows / MinGit | [git-for-windows/git](https://github.com/git-for-windows/git) | GPL-2.0-only, with bundled components under their respective licenses |
| FFmpeg | [FFmpeg](https://ffmpeg.org/) / [gyan.dev builds](https://www.gyan.dev/ffmpeg/builds/) | LGPL-2.1-or-later or GPL-2.0-or-later, depending on build configuration |
| mpv, libass and bundled playback libraries | [mpv](https://github.com/mpv-player/mpv) / [shinchiro Windows build](https://github.com/shinchiro/mpv-winbuild-cmake) | GPL-2.0-or-later for the pinned build; bundled libraries retain their own licenses |
| Source Han Sans SC Heavy | [adobe-fonts/source-han-sans](https://github.com/adobe-fonts/source-han-sans) | SIL Open Font License 1.1 |
| Python wheels in offline packages | Package metadata inside each wheel and the corresponding project page on [PyPI](https://pypi.org/) | Individual upstream licenses |

Exact source/model revisions are recorded in [`dependencies.lock.json`](dependencies.lock.json). Tool versions and integrity hashes are pinned by the build scripts. Python wheel archives retain their upstream metadata. 2ByteASR does not grant rights to third-party names, logos, datasets, or model outputs beyond the applicable upstream terms.
