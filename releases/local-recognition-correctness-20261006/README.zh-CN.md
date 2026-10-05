# 2026-10-06 识别身份、交接、词库与等待修订

Windows 真实候选已构建并通过正常窗口验证。四项修订已接入现有程序；云端同质量性能对照仍受当前 CLI 拒绝 `grok-4.7` 影响，不能把降级运行的更短耗时当成成功提速。

- [启动本轮候选 EXE](../../tmp/recognition-correctness-20261006/build-r1/payload/2ByteASR/2ByteASR.exe)。请保留整个 `2ByteASR` 目录，不能只拷贝 EXE。原根入口/日常包未替换，没有安装、发布或上传。
- [本轮真实 57 条结果及完整结果引用](../../tmp/recognition-correctness-20261006/e2e/live-r3/result.json)、[源输入/配置与隔离范围](../../tmp/recognition-correctness-20261006/e2e/live-r3/scope.json)。结果工程确切路径在该回执 `project_path`，原件保留。
- [冻结 EXE 正常窗口回执](../../tmp/recognition-correctness-20261006/ui-frozen-r1/result.json)、[源码窗口回执](../../tmp/recognition-correctness-20261006/ui-source-r11/result.json)、[Build Truth](../../tmp/recognition-correctness-20261006/build-truth-r1.json)。
- [13 秒真实压制片段](../../tmp/recognition-correctness-20261006/ui-frozen-r1/video/live-r3-15-28.mp4)、[CHIOCHOO 压制抽帧](../../tmp/recognition-correctness-20261006/ui-frozen-r1/burned-CHIOCHOO.png)、[autumn 压制抽帧](../../tmp/recognition-correctness-20261006/ui-frozen-r1/burned-autumn.png)。

## 根因与修改

| 实际问题 | 已确认原因与处理 | 主要实现 |
|---|---|---|
| 同名新任务继承旧工程 | basename 路径会复用旧 project_id/媒体轨；原 job 元数据虽更新，旧 AV 裁入点仍为 10926ms。新 Home 每次独立 job/目录/project；保存引用绑定路径、字幕摘要、媒体内容、持久媒体图及人工修订，完成页与 Studio 实际对象严格核验。重复完成先幂等检查再写；取消、迟到/旧任务和人工变更均不覆盖。 | `recognition_result.py`、`service.py`、`pipeline_runtime.py`、`studio_project.py`、`studio_project_controller.py`、`ui.py` |
| 67.653s 与约70.2s | 原 PCM 全字节与新解码一致，旧音频缓存没有错误证据。AAC 首 packet 有 2.533333s SkipSamples；容器/音轨头约70.1867s不是有效解码尾。新 Home 取解码音频/已知视频尾较大者，不拉伸。正常打开还发现波形块67.664s异步扩写媒体时长：现只补未知时长，不改已保存有效时钟。 | `studio_project.py`、`moss_worker.py`、`studio_timeline.py` |
| 18.4/25s 假重叠 | FireRed ±80ms 搜索邻域与其它 speaker 的附近 refs 被当声学区间，再叠加阅读尾部/bridge。新增窗口来源标记；仅当前 speaker 来源、排除搜索 padding，来源已分开时限制显示尾；不按短阈值裁真实/不确定插话。各处理阶段保留边界，半开区间共用交接点。 | `moss_firered_pipeline.py`、`display_timing.py`、`pipeline_runtime.py` |
| 链式上爬/人工位置 | 连通长链内字形高度的细小差异会连续碰撞、逐次升高。改为一次测量的等高槽，仅实际同时区间占槽、及时复用；保存后播放/seek/重绘读取锚点。旧工程需要预览、一次 undo；默认保护手动坐标及关键帧。 | `subtitle_stacking.py`、`subtitle_layout_ui.py`、`display_handoff_ui.py`、`studio_workspace.py` |
| 已确认别名未落实 | 原 revision51 与当前只读 DB均无“球球/奥特曼”的映射；只有 `CHICHOO`，与要求的 `CHIOCHOO` 不同。并非86条摘要就包含两目标。已启用域的 confirmed 无歧义别名通用本地落实，独立于网络；正文/词数组/规范大小写保持，英文 ID 使用原昵称发音 span，标明派生而非英文新声学对齐。 | `terminology.py`、`terminology_retrieval.py`、`terminology_support.py`、`cue_word_alignment.py`、`polishing.py` |
| 无效等待/碎请求 | 可选核验共享45s总预算，包含准备/排队/重试/来源下载/清理；关闭零请求，unknown confidence 不当低分。受保护 ID/说话人 turn 批量发送，短完整片段使用标注的本地路径；拒绝型号后本任务抑制重复发送。精确计时区分并行跨度、CLI退出及有效终态。 | `domain_terms.py`、`grouping.py`、`provider_input_budget.py`、`provider_service.py`、`provider_diagnostics.py`、`ai_providers.py`、`processes.py` |
| Qwen/FireRed 附带问题 | 冷跑发现 Qwen 记录器被局部导入遮蔽，现窄修。原 FireRed 日志乱码是 `-I` 忽略编码环境变量而父按UTF8读；结果 JSON 及50条 FireRed refs中文正常。FireRed/Qwen隔离 argv显式 `-X utf8`，两个真实无模型子进程验证 stdout/stderr/UTF8 JSON与正常退出。 | `asr.py`；`test_asr_worker_utf8_payload.py`、`test_qwen_terminology_execution_audit.py` |

## 任务到真实 Studio 的关联

输入媒体 SHA-256：`46e273eda232df13bb5eafbe2aae5f5e1a034e5a9798b7c80f026d727ad1fca2`，31284790字节。第三轮保留原 basename/title，全新隔离缓存，本地 MOSS/FireRed/Qwen 全部实际执行；未下载或替换模型。

| 关联项 | 实际第三轮结果 |
|---|---|
| job_id | `75ce2121b508499ea394e97e1c86f775` |
| project_id | `131b064271aa4ccb878c675574998bf5` |
| 结果修订 | `53d543bbb4e8f00ffb8ca3e4086cdbc2fcfef6c0e787908cd4ceb5fd02ec78da` |
| cue摘要/条数 | `5782bee4a71fe538abfa240eff2b197b3a4336cfb0a4082f10b0c64ddd42de17` /57 |
| 媒体指纹 | `6231cc79129311a95e56d4853089951773b998b859f7b2adb108106f74724061` |
| 持久输入图 | `37e3b62e9cec44dd2b0bea9271f3b928fb2cd82c8c59c8ddcce194c3f4e8d3fc` |
| 新 AV 图 | 视频/音频各一轨，source/timeline in均0，out均67653ms |
| 实际打开 | 源码及冻结包使用原 `result_ref_json` → 正常结果页按钮 → 实际57cue对象；不重建fixture或重算ref代替验证 |

源码/冻结窗口均验证 ready、播放后、反复 seek、窗口变化和独立保存副本后图/字幕摘要/锚点保持。原真实结果工程 SHA `90255432c462c2c90c0513a55007631727413f7eb80f698ace6e8cec7ca62914` 不变。保存导出副本仅正常范围/界面状态与updated_at变化，未覆盖该结果。

## 重点时间与词库证据

旧48条副本显式预览后：cue9结束18450→18383ms；cue13结束25217→25117ms。MOSS 来源分别18.25→18.38、25.09→25.11，FireRed邻域不能推翻此来源。真实或证据不足的重叠保留待审。这是对旧记录的有据显示修订，不声称重新听证了所有叠话。

新57条结果保留六个处理阶段以及15–21、22–28秒全部相关cue，详见[边界与术语逐项数据](../../tmp/recognition-correctness-20261006/e2e/final-timing-and-terms.json)。新推理与旧48条转写有差异，两者不混充同一字幕结果。正常窗口实际 seek18.400/25.110/21.600/26.100秒，播放/暂停/resize保持锚点；100条仅两条同时显示的链复用两槽，人工和关键帧保持。

原个人词库没有被改写。测试在隔离副本的正常术语页面保存并启用 `球球→CHIOCHOO`、`奥特曼→autumn`，其持久快照用于真实冷跑。第一次本地应用扫描50段、命中8段、修改6段/6次替换；第二次扫描50段、保留已规范写法而无重复修改。CHICHOO已有条目保持。若要日常使用这两别名，请在真实词库界面确认规范 ID 的拼写后添加映射；本轮不会依据描述擅自重写个人库。

SRT/ASS/TXT/JSON四格式各57条有效；body/词数组/时间/大小写一致。源码与冻结包实际按钮压制15–28秒，1920×1080/60fps/libx264+AAC、13.000秒；已直接查看真实编码后的 CHIOCHOO/autumn 抽帧，完整且在底部。SRT不承载位置能力；没有真人声学听审，不以截图替代发音核验。

## 性能实测与限制

| 测量 | 原报告 | cold-r2诊断 | cold-r3完整本地执行 |
|---|---:|---:|---:|
| 文件报告 wall 秒 | 632.483 | 178.306 | 149.283 |
| 含preflight/队列 wall 秒 | 未记录 | 208.916（driver） | 196.340（driver），196.249（queue） |
| domain/polish/group记录attempt | 2/1/22 | 2/2/6 | 1/1/4 |
| 实际group CLI进程 | 22 | 见明细 | 2（其余拒绝/显式回退） |
| 最终cue | 48 | 53 | 57 |
| 质量/服务限制 | domain约241s超时；远端实际型号未提供，CLI非零退出仍被旧代码接受 | Qwen失败，云端配置拒绝 | 三本地模型完成；云端配置拒绝、保留降级与待审 |

测量次数：一次预检失败（22.746s、0推理）、两次真实完整服务尝试（r2含Qwen失败，r3三模型完成）；没有把GUI回放、协议mock或缓存命中当成冷跑。原报告命中audio/VAD缓存；r3 cache hits为空。MOSS55s、FireRed37s、Qwen13s以报告精确阶段值为准，不累加并行阶段冒充完整时间。启用术语的新版快照与旧revision51也不完全相同。

离线原50段规划将22碎请求改为5个受保护批次；提示词20180→17916字符，减少11.22%。这些是规划与协议证据。45s预算有deadline测试，实际r3因型号拒绝更早结束，未用这轮拒绝耗时证明完整超时上限。当前官方CLI/ACP无法选择`grok-4.7`，不据此断言服务端停售；原实际远端型号也未知。因此尚无同质量速度提升结论。完整明细：[性能对照JSON](../../tmp/recognition-correctness-20261006/e2e/performance-comparison.json)。

## 实际验证与构建

| 验证 | 结果/证据 |
|---|---|
| 最终交接、布局、别名、任务回调、预算/配置拒绝 | [76 passed](../../tmp/recognition-correctness-20261006/final-tests-r2/results.xml) |
| 身份/媒体图/人工编辑保护 | [104 passed](../../tmp/recognition-correctness-20261006/identity-tests-r13/results.xml)；timeline integration另8项 |
| 异步波形时钟、缓存、zoom及exactref | [42 passed](../../tmp/recognition-correctness-20261006/waveform-clock-tests-r1/results.xml) |
| Qwen schema/记录器/MOSS真实输入观测 | [10 passed](../../tmp/recognition-correctness-20261006/qwen-schema-final-r1/results.xml) |
| FireRed/Qwen真实无模型isolated child及编码门 | [11 passed](../../tmp/recognition-four-fixes-20261006/worker-utf8-tests-r4/results.xml)，其中2项实际子进程 |
| 正常源码/冻结 EXE | 各117门、20张native窗口图、2张真实压制解码帧、OS退出0，GUI阶段0模型/0网络调用 |
| Build Truth | 1030原文件、546编译模块、7构建输入、8主题资源一致；errors0 |

以上suite有交叉，不加总成唯一用例数量。其余185词库保真/188性能回归及前轮13开关/37数据安全门保留在各自tmp回执。没有实际macOS/覆盖安装/本轮EXE内新ASR权重推理；此处冻结验收覆盖实际结果交付、时间与词库呈现、播放、undo/save及生产导出。

版本`0.5.0/local-recognition-correctness-20261006`；SourceSHA `3100be73977a72a1a36b248f588bcb7b513a4d1a955e1ffd6ca0e94b287165e4` /1047；EXESHA `7f22a0240dcdbc0199f7f793df07465f1bfececa55f30104bbf7ebe5b7cb208d`。完整只读源码构建快照在 `tmp/recognition-correctness-20261006/build-r1/source`；不是从Git clean HEAD假定当前软件内容，保留原大量dirty工作。

实际命令（仓库根目录，Windows）：

```powershell
$taskLiveInput = Get-Content tmp/recognition-correctness-20261006/e2e/cold-r3-input.json -Raw | ConvertFrom-Json
.venv-main/Scripts/python.exe -B scripts/verify_recognition_identity_live.py --media $taskLiveInput.media --source-data C:/Users/12/AppData/Local/2ByteASR --glossary-snapshot $taskLiveInput.snapshot --grok-home C:/Users/12/.grok --output tmp/recognition-correctness-20261006/e2e/live-r3 --enable-term-search --run
.venv-main/Scripts/python.exe -B scripts/build_release.py --output tmp/recognition-correctness-20261006/build-r1 --channel local-recognition-correctness-20261006
.venv/Scripts/python.exe -B scripts/verify_recognition_correctness.py --exe tmp/recognition-correctness-20261006/build-r1/payload/2ByteASR/2ByteASR.exe --live-result tmp/recognition-correctness-20261006/e2e/live-r3/result.json --output tmp/recognition-correctness-20261006/ui-frozen-r1
.venv-main/Scripts/python.exe -B scripts/verify_studio_build_truth.py tmp/recognition-correctness-20261006/build-r1/payload/2ByteASR/2ByteASR.exe --output tmp/recognition-correctness-20261006/build-truth-r1.json
```

各工具输出要求fresh目录，以上记录命令不要直接覆盖重跑。测试使用`run_isolated_tests.py`、offscreen与tmp basetemp，具体文件/命令在对应console.log/XML。真实识别临时登录只借短期access、禁refresh、finally删除，原auth/config/settings/secrets/registry逐SHA保持；用户原视频、旧工程、词库与模型没有清理/覆盖。

## 尚待外部条件

当前模型目录的独立只读联网查询被自动审批拒绝，理由是未明确授权使用现有登录凭据联系Grok。已停止该查询，没有绕过或换模型。得到明确授权和用户选定的可用型号后，才能重新进行成功云端校对/分组及同素材质量/速度核对。活计划继续保留此项；未把全部验收标为完成。
