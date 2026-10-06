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
工程范围完成，质量人工标注未做且单独披露。以下第一段是进入时基线；最终证据见Acceptance audit及Progress。

进入时数百文件已有 dirty 修改，禁止 reset/clean/add-all。当前源码 >210s 走180s块/20s重叠和双 worker，短片重读原媒体；合并器跨块重标及声纹合并。实际 MOSS 环境 Python3.12/Torch2.11.0+cu128/Transformers5.14.1，editable 指向 third_party 官方实现；processor 内部30s特征块，展开超限报错。桌面指定素材存在。

## Tasks
- [x] 保全入口基线、核对官方/本地/冻结链。
- [x] 整段调度及原生标签衔接、缓存与状态报告。
- [x] worker 完整输入、预算/结束/失败/内部编码批次。
- [x] 定向回归与真实223.296s/短音频验证。
- [x] 独立完整冻结候选与 Build Truth/worker运行核验。
- [x] 文档、验收及可审增量提交。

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
- r2完成：MOSS1/1/1、2990→3197/预算5360、EOS到223.11s、8内部feature块、SDPA/bf16、峰值allocated3.409/reserved3.510GiB；135原段/4标签；三模型本地流程234.722s、163cue保存，报告degraded_success因89待审而非MOSS截断（warning0）。云端功能在本次验证关闭，不能以163对旧132评价质量。
- 真实18秒短片完成：288000样本/一次生成、316输入/144输出、7原段/2标签、EOS到17.98s。源GUI私有桌面r2七阶段/不定进度/名字颜色/保存重开/10份合并分轨SRT及JSON均通过，provider0/exit0；已查看generation原图。沙箱r1停在单实例guard不计通过。
- 回归r1为79pass/3fail及一个不存在selector；3fail在准确入口before-source副本复现（baseline/unchanged-failures.log），未扩修旧分组/旧轨文件名断言。r2实际100pass/0fail，但另一个不存在selector使总runner未通过；保留原始记录，不称全仓green。
- 首里程碑552ba63e仅新文件及原先干净worker/测试，已有dirty文件未全量提交。build-r1封存Source24678e3c…/1097、channel local-moss-full-context-20261006，已构建及BuildTruth1080raw/580compiled/7inputs/8assets errors0；中间EXE正常UI验收也通过。该包早于最后任务owner/取消报告修订，仅为中间证据；没有覆盖dist或用户会话。

- 最终取消/旧任务报告护栏16项通过；regressions-final实际118pass/2fail，另一个不存在的schema selector保留错误。两失败分别是旧Qwen默认API断言和直接写legacy全局而缓存已从RuntimeContext读取；正在按原始before副本复核。发布hygiene是既有失败，不称全仓green。
- build-r2因工作区同时发生的pipeline/model_workshop及新增prepare_optional_models变化被标准源码一致性门拒绝，未产生最终包；build-r3以全新目录重新封存，保留所有现有修改，不回滚其他工作。已有dirty文件精确patch无法直接应用HEAD，不提交整文件以免混入既有或同时发生的修改。

- 固定输入f18e0a59…/1101完成14文件/selector共113项定向回归，全部通过且前后指纹一致（fixed-regressions/result.json）。baseline/settings-cache-failures.log复现上述两项，额外旧本地配置断言也失败。
- 活工作区第二快照build-r3仍被并行变化门拒绝；固定副本核对12项任务文件，11项逐SHA相同，pipeline差异仅其他optional-model分支，10个MOSS相关函数AST完全相同。按现有脚本在固定输入复建遇到已有generated licenses/python目录；保留错误和目录，从一致的完整二级源码续行相同spec/PyInstaller flags，固定/二级源码hash都f18e0a59…/1101，未改产品构建脚本或原工作区。

- 首冻结冷任务完成：worker实际为release/2ByteASR/workers/moss_worker.py，223.296s、1/1/1、2990/5360/3197、EOS、MOSS114.640s，整条256.550s/163cue/exit0。原生135段与source逐项完全一致；最终2cue文字不同，speaker/时刻同，差异在下游，未判因，不称最终正文逐字相同（source-frozen-semantic.json）。最终窗口7阶段/名字颜色/保存重开/10导出通过，原图已看/provider0/exit0。
- 首缓存复用0/0/0，但新job输出同一旧工程路径被owner保护拒绝，原工程逐字节保持；保全本轮自有旧工程并腾出未占用路径后再跑，正常通过。观察到顶层尚携来源PID/token/耗时，已收紧为本轮空PID/0调用/无token/0耗时及source_execution完整原回执，新增17th回归。固定输入第二轮114项全过、前后源指纹一致，正在按标准固定输入完整重建最终版本，不以旧包代替。

## Acceptance audit
1. 最终冷任务223.296s/3572736样本，1/1/1真实执行；完整输入样本/指纹、>180s边界及旧配置拒绝均过。
2. 内部8特征块保持、真实context131072/budget5360/EOS；17新测试覆盖token/context/OOM有界同输入/真实子进程取消。实际设备无OOM，故障注入不当声学质量证明。
3. 原生135段/4标签的解析→全局→注册阶段一致、候选/筛选分布和raw→internal可追踪；单人/轮流/同时重叠fixture兼容，未新增声纹系统或合并真实人物。
4. 旧MOSS缓存不接受，新签名/派生隔离和独立证据保留；最终缓存0/0/0、空PID/无新token/0耗时/source_execution通过。
5. 真实worker原稿/解析/最终字幕/报告/阶段及峰值保存；正常窗口七阶段、不定进度通过。worker/runtime实际入口与源码/包两份worker SHA相同。
6. 固定源码114项通过；剪后FFmpeg输入/全PCM运输、工程保存重开/人工名字颜色/实际10分轨SRT+JSON通过。旧失败及误selector、第一缓存owner拦截、并行源码变化门拒绝原日志保留，不声称全仓green。

## Blockers
无工程交付阻塞。逐字/逐speaker人工听审仍未执行，不能宣称身份稳定性或重叠漏识别已经改善/消除。

## Final evidence
最终完整2ByteASR-final/source-final/evidence-final，Source1e652727…/1101、EXE8e29cfb6…a9db1、最终标准build_release完成。冷任务4391c3d5…，MOSS132.641s/全流程281.183s/163cue；缓存正常队列成功且0调用/空PID/无新token；最终窗口/运行后BuildTruth errors0。交付说明为releases/local-moss-full-context-20261006/README.zh-CN.md。
