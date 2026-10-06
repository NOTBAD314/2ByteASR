# MOSS 单任务整段上下文（2026-10-06）

## Goal
任务统一 PCM 从零开始，只由一个 MOSS worker 完成一次整段生成；消除应用层独立切片重置上下文与说话人编号的风险。

## Non-goals
不新增模型、声纹系统或改整个管线；FireRed/Qwen/VAD/校对断句策略及用户工程契约保持。无 Release/Setup，不清理用户缓存、模型、工程或已有 dirty 修改。

## Acceptance criteria
1. 正常冷任务 application_chunk_count/worker_count/generation_attempts 实测均为 1；223.296 秒/3572736 样本完整进入同一生成。旧设置无法重启分块路径。
2. 官方内部特征切块保留；模型真实上下文与输出预算、结束原因、显存/超时/取消明确。失败不回退独立块、不伪报成功。
3. 原生 speaker 贯穿单任务映射；重叠保留，自动人数与现有筛选策略不变，候选可恢复。
4. 新模式/实现/生成/提示/任务音频指纹入缓存，MOSS 派生缓存隔离，独立证据可复用。
5. 保存原输出/解析/各阶段标签/最终字幕及任务报告；真实阶段/活动/token/耗时可观测，缓存与重试次数分别记录。
6. 工程回归覆盖短/长/重叠、token/OOM/取消/旧缓存、剪后音频、保存重开与分轨；源码及冻结实际 worker 核验。识别质量听审与工程测试分列。

## Current state
进入时数百文件已有 dirty 修改，禁止 reset/clean/add-all。当前源码 >210s 走180s块/20s重叠和双 worker，短片重读原媒体；合并器跨块重标及声纹合并。实际 MOSS 环境 Python3.12/Torch2.11.0+cu128/Transformers5.14.1，editable 指向 third_party 官方实现；processor 内部30s特征块，展开超限报错。桌面指定素材存在。

## Tasks
- [ ] 保全入口基线、核对官方/本地/冻结链。
- [ ] 整段调度及原生标签衔接、缓存与状态报告。
- [ ] worker 完整输入、预算/结束/失败/内部编码批次。
- [ ] 定向回归与真实223.296s/短音频验证。
- [ ] 独立完整冻结候选与 Build Truth/worker运行核验。
- [ ] 文档、验收及可审增量提交。

## Verification strategy
所有新证据、配置、缓存、工程在 tmp/moss-full-context-20261006；原媒体和附件只读。Qt按文件独立offscreen。真实执行本地MOSS并保留日志/原稿，不调用云端。冻结用现有 build_release.py 的独立输出，不覆盖日常或运行会话。

## Findings
3/4局部标签形成5全局标签本身不是错误证据。旧180s策略确实存在。官方 generate_transcription 默认 max_length131072，实际 text_config 限制需另核对；旧worker输出上限8192且近上限会重复整块，次数未记录。

## Decisions
整段输入采用任务 shared_audio 的无损 float32 NPY，避免短片原媒体重解码及s16量化；它是应用运输格式，不是模型参数。保留旧合并器仅用于旧格式诊断，新的运行/缓存路径不得调用。

## Progress
- 进入：读取现状/相关计划/验证与架构；工作区现有修改保全，官方仓库只读接口已通过gh核对。
- 整段worker/运输/衔接已实现；15项工程回归通过（tests-r3.xml），包括真实子进程取消和同输入OOM两次上限。旧并行单测改为禁止旧路径契约。
- 官方main只读SHA61bc29cd…、官方inference_utils保留base64证据；实际本地text_config为131072。SDPA/eval/inference-mode及同次生成内Whisper编码batch2→OOM时batch1落实，不改官方前端。
- 真实端到端r1预检因隔离环境禁止引用边界外模型/解释器失败，未发生推理；r2使用独立venv启动器/.pth及只读权重硬链接，完整3572736样本进入同一次MOSS生成，正在运行。原模型/配置不写入。

## Blockers
无人工逐字/逐speaker标注，不能据工程计数宣称身份或重叠准确率修复。
