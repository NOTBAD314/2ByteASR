# 0109 云端识别不依赖本地运行环境；时间来源如实标记；对齐后端可替换；Mac 本地用独立 MLX 运行环境

日期：2026-10-13　状态：采用（源码，未打包；Mac 部分未在真机运行）

## 背景

没有 NVIDIA 显卡的电脑（含所有 Mac）以前走不完字幕流程：

- 选了云端识别也要先有本地 main 运行环境（PyTorch 等全套），因为云端 worker 借用它的 Python；Mac 上这个环境只有准备 SenseVoice 时才会出现。
- 时间轴默认 FireRed 或 Qwen 对齐，两者都被当成“必须 CUDA”，报错文字还写成“MOSS 无法运行”。
- 云端只给句段时间时，流程把句段按字数平均切开，再当成“实测字时间”写进工程（合成基准上中位误差 217 毫秒、最大 1.26 秒）。
- 非日语任务选了 Qwen 对齐时间轴时，对齐器因为探测函数写错从来没有运行（静默退回原时间）。
- 密钥在 Mac 上只能留在本次会话。

## 决定

1. **云端 worker 用程序自己的解释器**：冻结版启动 `2ByteASR.exe --asr-api-worker`（Mac 为 `.app` 内的同名入口），源码版用当前 Python 运行 `asr_api_worker.py`。运行环境门槛只按实际选用的本地组件计算；CUDA 门槛只列真正需要 CUDA 的组件；没有本地 GPU 组件时不探测显卡。
2. **云端引擎各按官方协议接入，不互相替代**：MOSS-Transcribe-Diarize Pro（MOSI，异步任务、断线后先查询不重提、超过 60 分钟按官方限制分块、跨块说话人不冒充同一人）；百炼 Qwen3-ASR-Flash-Filetrans（`input.file_url` + `enable_words=true`）与 Qwen-Audio-3.1 Filetrans（`input.file_urls`、说话人、热词）分开处理。失败时不偷偷改用别家服务或付费服务；本地失败也不偷偷改用云端。
3. **时间来源如实标记**：每条云端结果记录 `timestamp_source`（`mosi_native`、`qwen3_filetrans_native`、`qwen31_native`、`vad_window`…）。只有句段时间、又没有对齐器测量的字幕，工程里标 `word_timing.basis = uniform_display_estimate`，审阅清单提示“只有句段时间”；不再算作实测。
4. **对齐后端可替换且回执相同**：Qwen3-ForcedAligner 在 CUDA、CPU（PyTorch）、Apple Silicon（MLX）三种执行方式下输出同一种回执（`qwen-aligner-units-v1`），下游一视同仁；“云端识别 + 本地对齐”是正式路线。对齐不改文字、不上传音频。
5. **Mac 本地模型用独立的 `mlx` 运行环境**：不含 PyTorch，依赖逐个哈希锁定（`packaging/macos/requirements-mlx.txt`），模型按锁定哈希下载（Hugging Face 与 ModelScope 同哈希），准备完成前用自带样本实际推理一次。设置里用不同的后端值表示 0.6B/1.7B，不新增设置键。
6. **密钥**：Windows 继续 DPAPI；macOS 存登录钥匙串（`security -i` 经标准输入写入，命令行不出现密钥）；钥匙串不可用时只留本次会话，不写明文。钥匙串项目按数据目录区分：日常目录用固定名称，测试、验收、便携目录各用自己的项目。
7. **执行前说明**：开始识别前列出本次实际使用的识别引擎、说话人来源、时间来源、是否上传、是否可能计费；首次上传音频时要你确认一次。

## 影响

- 云端方案在无运行环境、CUDA 对 PyTorch 隐藏的条件下，真实窗口与冻结版 EXE 各 32/32 通过（2026-10-13）；真正没有 NVIDIA 驱动的电脑尚未实测。
- 已有用户的 MOSS + Qwen 对齐配置，以后中文任务也会真的运行对齐器（以前静默退回 MOSS 时间）。
- 文字复核阶段有同样的探测错误，**本决定不修**：修好后选了 API 复核的用户会开始上传音频，需要你决定。
- MLX、钥匙串都还没在真 Mac 上运行；结论以后由 Mac CI 或实体机补上。
- 相关：[0105 日语字级时间只取对齐模型实测](0105-task-language-forced-alignment-and-bilingual-records.md)、[各平台能力与证据](../architecture/platform-support.md)、[本轮计划](../exec-plans/active/2026-10-13-macos-no-cuda-cloud-asr.md)。
