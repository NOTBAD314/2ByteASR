# 完成页摘要、正常词库链与游戏场景校对（2026-10-06）

本轮完整独立候选入口：[2ByteASR-r4/2ByteASR.exe](2ByteASR-r4/2ByteASR.exe)。`2ByteASR/` 下为r2中间包，`2ByteASR-r3/`也是中间包；本轮请使用r4整目录内的EXE。原根launcher与日常dist保持，本轮没有覆盖日常、生成Setup或远端发布。

本轮围绕实际任务 `538e88c9bf7c4471ae55b3807103f3f0` 修改当前项目。此前两轮候选已经联合进入日常 `dist/2ByteASR`；不能仅根据目录名字认定用户运行旧代码。原日常Source `3100be73977a72a1a36b248f588bcb7b513a4d1a955e1ffd6ca0e94b287165e4` /1047，EXE `7f22a024…208d`。最终r4完成页、普通词库保存启用重启、第三人工名字差异应用撤销、正常Studio与四格式/视频导出已验证。真实云端文字复核57/57成功、0回退，9条仍待审、2项改词建议拒绝、AI采纳0；原冷Home云端失败和后续导出审计控件失败分列保留，详见末尾最终r4结果。

r4身份：0.5.0／`local-completion-glossary-context-20261006`，build_time `2026-10-06T06:14:09Z`，git `3b0086eb8b8f496cd4dcc11465058e39bb755a53`／dirty=true；Source `36a1a6d72f3b0f96dd2bba94aa0b1230fc2763de0bce82efc44a3882c04138b1`／1062，EXE `12a410f082dcaab08fb17c90c1bd141bcb0fc3bb1bf7651dba1b7537da27511c`／16,127,216字节。完整15611构建输入固定后冻结，运行前后Build Truth1045raw／556compiled／7inputs／8assets、errors=[]；迁移及全部运行后完整17340文件／1,948,139,624字节逐SHA完全一致，新增/删除/改写0。1062指纹输入与r3逐字相比仅审计文件改变，产品源码保持，完整包未使用DLL/模块补丁。[运行后Build Truth](evidence/r4/build-truth-after-r4.json)、[完整目录保护](evidence/r4/candidate-r4-runtime-tree-analysis.json)、[10个指定原文件保护](evidence/r4/protected-user-data-after-r4.json)。

## 已确认的问题和修改

- 完成页此前默认只显示两个折叠标题。现在默认显示实际任务4行、日志6行摘要，警告优先；“摘要／查看全部／收起”分别表示。字体、逻辑 viewport 和内容行数共同分配高度，普通尺寸底边28逻辑像素，保持主次操作共用三列与约88%宽。窄窗减少摘要行数并滚动，用户手动收起不会被 resize 撤销。极端4K逻辑高度超出真实4/6行容纳能力时保留有界行距，不用巨型按钮或空日志框填满。
- 实际个人库 revision51／86有效术语，没有球球、奥特曼、CHIOCHOO 或 autumn；只有已确认 `CHICHOO → CHICHOO`。现有显式添加／编辑已正确读当前控件并保存别名方向；能确认的缺口是未提交输入可被离页／开始识别忽略，以及旧“试一下”只看浏览库而不说明本批启用。历史上用户哪次操作未入库，没有提交证据，不能推断成数据库损坏或缓存故障。
- 增加通用“关联别名…”预览／确认，保留目标逐字拼写；未提交草稿明确保存／放弃／取消，固定原编辑词库归属，失败阻止冻结快照并保留输入。本批诊断区分缺词、未关联、未启用、旧快照、歧义、过滤和拒绝。没有启动硬编码映射，也没有静默修改真实个人库。
- 已确认且领域适用的别名通过通用本地规则落实，网络关闭仍有效，记录为名称规范化，不冒称 ASR 听出了英文 ID。普通动画／童年话题保留“奥特曼”；仅“比赛”不能压过明确的电影／观看语义，明确指代选手时才采用对应范围。
- 统一 `content-scene-v2-clause-topic`：用户明确场景优先，其次唯一启用词库元数据，否则未知／混合。场景、来源、语言、类型、词库 revision 和规范化策略进入 Qwen 上下文、候选检索、校对、断句及当前词库重新校对，不额外请求模型猜游戏。
- 定向对照时的校对协议 `correction-edits-v12-scene-position-validated-receipts`（当前生产v13见下方）：公共词条及证据定义只发送一次，多路近音／英文近似／实体与局部语义候选按位置分配。疑似词回执须对应真实位置、候选、非空依据与实际编辑；空修改列表不会被记成所有疑似词已核对。保护器不让已有 CHICHOO 或模型记忆覆盖用户保存的 CHIOCHOO。
- 当前词库差异预览复用原 ASR，不重新启动三模型，严格 revision／文档／digest 检查并支持一次 undo。真实 GUI 发现“点击差异条目自身导航”使 revision 增加、阻止 Apply 的问题：现在只在先前绑定有效、只有 `select_cue` 事务且完整可编辑文档不变时重绑；外部人工文字、位置、关键帧、时间和说话人变更仍拒绝旧提案。
- 本轮实际 `panda → padman` 建议：修正了原 `moss-host` 前缀遗漏 `moss-dialogue` 的 FireRed 来源选择。真实 FireRed 文本支持 padman 一票，Qwen“帕德曼”不构成第二个精确文本票，启用库没有该规范词；模型写 `firered+qwen3` 不会自动增加支持。保留待审和拒绝原因，不删除保护器。
- 短素材断句不再机械每10条一批：有限完整 ID 批保存全部原文和说话人强制边界，实际编码预算仍校验；外层调度匹配本机 broker／交互 governor 的可用并发。`unified_glm_processing` 仍是配置共用，校对和断句分别请求。没有开启新多模型 GPU 并行或削减 Qwen 实际 VAD 复核范围。
- Qwen 缺失置信度占位0改记 unknown；真实可用低分才标 low，避免50个占位低分冒称声学质量分数。Qwen 阶段明确展示 VAD 短块实际复核，并记录所发送上下文版本／SHA。

## 正常保存证据与用户数据边界

[最终r4正常保存／启用／关闭重开结果](evidence/r4/glossary-frozen-r4/result.json) 两进程48+21门通过、exit0。普通关联预览及提交保存了 `球球 → CHIOCHOO`、`奥特曼 → autumn` 和第三个未写在用户示例中的 `星星七号 → Sable7Alias`，重开首页本批启用集合冻结 revision57／89有效术语，snapshot `f6cc788ce04b68cd6894a9a938d481223910863e38ca6d63f3133ae7ce96e5d7`。原 CHICHOO 仍独立保留。副本用正常操作，不以脚本直接注入词条或快照。

[最终r4 Studio 正常差异／应用／撤销／保存／四格式结果](evidence/r4/glossary-apply-frozen-r4-r2/result.json) 49门通过、exit0、无ASR/AI调用。第三名字在真实 Studio 编辑控件中作为人工样本录入，再经当前词库差异应用成 Sable7Alias；未选两目标条目保持，正文／时间／说话人保护，CtrlZ/Y各一次，SRT／ASS／TXT／JSON解析一致。第三条是下游通用规则证据，素材未读出该名字，不能当作声学或新识别证据。首次沙箱启动停在单实例错误对话框，尚未进入Apply；正常权限新输出重验通过，[原失败摘要](evidence/r4/glossary-apply-startup-failure.json) 保留，不能仅凭日志分辨存活owner或IPC权限哪个是具体原因。

真实个人库始终只读，SHA `f6b6ce1eb6ee1bf7cc60f0511e58760c84ee040e3c40ed1fae40a99ad39a9ce3`；正常操作发生在 `tmp` 中的独立副本。原报告／原工程／媒体／真实配置／模型元数据／登录材料按指定文件逐 SHA 保护；不覆盖真实工程或用户输出。早期默认隔离模型控件因不借用用户运行环境显示 none/off/off，仅证明保存链；后续完整 Home 验收须记录实际三模型执行。

## 当前实测基线

最新原任务有效音频67.653秒、最终50条，缓存 hits=[]、联网术语核验 disabled／requested=false。文件299.112秒，整个队列339.749秒；三本地 worker 均完成，校对0回退，实际5批断句均通过正文与边界校验。状态仍 degraded_success／待检查24项，不能当作质量全部通过。

| 原任务阶段 | 秒 |
| --- | ---: |
| MOSS | 55.634 |
| FireRedASR2-AED | 37.819 |
| Qwen3-ASR | 34.941 |
| 云端校对 | 57.269 |
| 云端断句，5批 | 96.406 |

实际云端6次应用调用均 attempt1，CLI exit1但有完整 assistant／terminal success 及清理完成，依当前适配器契约成功。断句外层配置4、本机实际最多2个 CLI 同时运行，provider 等待约20–35秒；这不是已知的账号或服务器并发额度。22是 protected turn 数，不能写成22批。本轮关闭联网，与旧含两次联网超时的任务不构成同功能提速比较。

MOSS CUDA allocator峰值 allocated1.992／reserved2.068GiB，FireRed2.489／2.764GiB，Qwen未采集；不是整机显存峰值，不能据15.894GiB容量证明三模型并行安全。FireRed decode20.779秒／推理22.304秒；MOSS块处理44.895秒。文件开始前 Main／MOSS 环境检查11.321／18.205秒，不是模型加载，队列与文件差额40.637秒不能全部归给这两项。本轮未宣称未测的环境探测或进程复用收益。

## 实际定向对照与完整 Home 验收

用户明确授权最多10次已选 Grok 官方 CLI／grok-4.7 应用模型请求：旧代码6、新代码2、一次正常 Home 最多2。首次自动审批因缺少明确载荷／接收方授权拒绝，CreateProcess未发生、发送0；得到授权后才运行。只发送字幕与 ASR 文字参考及启用词库候选，不发送原视频或更换服务。应用重试／拆批同样计入硬预算；服务内部不可见 HTTP 尝试或计费次数不能从应用计数推断。

定向两分支使用相同正常 UI 保存的 revision57快照、相同50条真实保留 ASR、相同所选服务、网络关闭、缓存不复用；旧代码是已保全1047输入版本。原299.112秒任务用 revision51，属于不同快照的历史参考，不充当公平对照旧分支。

独立 raw FireRed 词表未找到；组合 `firered_primary` 缓存中的398词实际为 MOSS派生，已明确拒绝冒充独立 FireRed 字级证据。对照两分支同样明示缺原独立词表，不伪造；新完整 Home 须使用实际 pipeline 新生成的词证据。

这1组按旧→新顺序的实际对照已通过，[完整对照 JSON](evidence/actual-text-comparison.json) 与[逐请求／疑似／质量详表](../../tmp/completion-glossary-context-20261006/text-replay-analysis.zh-CN.md)。CLI实际传输含 envelope，和消息正文字符分开；schema另作参数。

| 相同条件实际测量 | 旧分支 | 新分支 |
| --- | ---: | ---: |
| 应用模型请求 | 1校对＋5断句 | 1校对＋1断句 |
| 两阶段总墙钟 | 189.111s | 164.851s |
| 校对阶段 | 61.661s | 101.337s |
| 断句阶段 | 127.391s | 63.449s |
| 校对实际CLI prompt字符 | 22,151 | 11,846 |
| 全部实际CLI prompt字符 | 44,228 | 22,118 |
| 校对覆盖／回退 | 50/50／0 | 50/50／0 |
| 最终cue | 51 | 49 |
| AI文字编辑采纳／拒绝 | 0／1 | 0／2 |

总减少24.261s／12.83%，断句少63.942s，校对反而多39.676s／64.35%；校对wire少46.52%。只有这一对，没有多次分布或严格硬件冷／热对照，不能宣称稳定加速、实时识别或准确率提高。本地规划11,807字符或冷0.938／暖0.238秒不替代实际传输与耗时。

旧断句 broker 队列0.016／0.031／52.656／72.422／33.094秒，第5批还在外层等待52.765秒；新唯一断句 broker 0.016秒／外层0.006ms。旧／新校对首正文分别53.266／84.922秒，adapter55.188／93.931秒；服务响应等待不能归因为本地GPU。8个实际 CLI 均完整assistant／terminal success／cleanup_complete，exit1符合成功后清理契约。每进程只有1个可见completion，但隐私trace没有保留num_turns，不能证明供应商内部尝试次数。

两分支本地统一名称均6次：autumn×2、CHIOCHOO×4、CHICHOO×0，后处理没有改回或重复新增替换，原发音跨度保持。新分支11处预生成疑似词均有回执（2replace／5keep／3review／1missing），2replace未被本地采纳且回执标invalid；另4个实际原文新跨度保留待确认。Stew虽在全局表但不在两个stu跨度的候选范围内，实际支持0／1票，修改拒绝；panda身份仍缺候选。仍有4条多余CHIOCHOO→CHICHOO近形待审元数据，模型已keep、字幕没有反向改写。没有把0缺回执写成0质量问题。

实际新校对发送了瓦罗兰特／enabled_glossary_metadata／revision57，断句实际1批保存50稳定ID及22保护turn。[真正发送的脱敏校对消息](evidence/actual-polish-prompt.txt)、[实际消息／schema／诊断](evidence/new-actually-dispatched.json)，版本 `correction-edits-v12-scene-position-validated-receipts`。本地记录消息内容11,828字符，CLI加envelope为11,846字符；并非README示例模板。

正常Home实测并非完整AI成功，见下方失败链与下游独立验收，不能用277.693秒代替上表公平对照。

### 真实正常Home与接收器修订

普通词库保存启用、关闭重开后，正常选择素材/开始识别得到job `be35a8be16774f9ab449ac7cfb955b36`：[原始Home回执](../../tmp/completion-glossary-context-20261006/glossary-frozen-r1/live-home-result.json)，三模型全部真实完成、无任务缓存。MOSS59.980秒、FireRed37.065秒、Qwen40.944秒、文件277.693秒，67.653秒音频，保存57cue。本地6处名称规范化进入新exactref、正常完成卡、Studio及SRT/ASS/TXT/JSON，CHIOCHOO/autumn大小写与原发音span保留。

首Grok响应有成功终态、checked_ids与50输入ID一致；未保存可恢复的完整响应正文，后续编辑保护器尚未执行。但可选new_suspects把cue29“反手还能再推叶林”（长度8）的“叶林”给成[7,9)，原文正确位置是[6,8)。旧接收器整批抛错并重发JSON repair，剩余17.671秒超时，校对阶段120.306秒/50fallback。断句第3次请求在发送前被两请求硬预算挡住，3.407秒仅本地降级。不是CLI退出码误判或服务完全没返回；[精确失败链](../../tmp/completion-glossary-context-20261006/live-home-cloud-failure-analysis.json)。初始10次授权已经用尽，之后发送须另获授权。

生产现为 `correction-edits-v13-optional-suspect-local-quarantine`：可选新增疑似词逐行保留原始row、跨度/类型/归属错误与待审状态；它不会授权正文编辑，也不会因单条坏注释消耗整批repair。无法归属的信息保存为全局待审，mandatory覆盖/正文/最小编辑继续严格，缓存签名同步升级。52项真实坏跨度/合法编辑/强制契约/全局cache回归与25项provider/cache回归通过；上表远端数据属于修订前v12，没有冒充v13性能。

原Home压制审计首轮因键盘选项行号受disabled标题影响而停止。另以明确delivery-only模式正常打开同一真实工程、原ref→Studio、播放/seek/四格式/13秒MP4/保存copy/人工位置回归[117项通过](../../tmp/completion-glossary-context-20261006/partial-home-delivery-frozen-r2/result.json)，provider0，原失败回执/工程/素材SHA保持。两张完整1920×1080编码帧已人工检查：[CHIOCHOO](../../tmp/completion-glossary-context-20261006/partial-home-delivery-frozen-r2/burned-CHIOCHOO.png)、[autumn](../../tmp/completion-glossary-context-20261006/partial-home-delivery-frozen-r2/burned-autumn.png)。下游导出通过不等于原云端校对质量通过。

不为修复文字重新跑三模型。正常Studio当前词库AI预览请求针对57最终cue及按时间裁切的50份原ASR证据；0修改回执只在对话框，普通保存不会自动持久到工程。用户已追加授权最多2次同服务、同素材文字请求，重试计入上限。r3首轮审计守卫忽略typed ProviderSnapshot，在真正provider submit之前误判为未选CLI profile，实际新增发送0、全部fallback，不能声称云端覆盖成功；失败证据保留。生产配置及身份正确，仅窄修审计并重建完整r4，原冷Home失败状态始终保留。

无法归属的坏注释也已传到Studio/失败重试回执：保留raw row、错误、原批次/记录来源，`pending_optional_metadata`单列，不能借0fallback声称质量全通过。39项消费方回归通过（与前52项部分重复，不累加成独立总数），新验收硬预算/57cue覆盖/全局待审8项通过。仅新增接收器及消费方的待审诊断，未扩张0建议保存策略。

### 正常使用入口

在新候选的普通词库页面选择“瓦罗兰特”，用“关联别名…”查看规范词和别名方向、范围，确认后保存；不要合并独立的CHICHOO。首页本批勾选该库，启动前若有未提交输入会明确要求保存/放弃/返回；“试一下”可区分浏览库与本批有效集合。已有工程在Studio的“更多工作区操作”→文本工具→词库页查看当前已提交词库差异，勾选后应用，支持一次撤销。这个可见确认路径用于补齐确实缺少的映射；程序没有自动重写你的个人库。

## 验证与局限

相关场景／候选／保护／置信度／批次／provider／缓存、草稿／诊断、预览导航／人工修改测试已逐文件 offscreen 通过。指定保留回归156项通过，`test_cue_boundary_ownership.py` 两个夹具缺 cue_controller；精确 HEAD 测试和精确 HEAD 运行方法同样复现，列入 KNOWN_ISSUES，不宣称全套测试绿。

源码与完整r2/r3完成页自然 DPI／受控Qt倍率1.5已通过默认／完整／收起／最大／窄窗／中文英文日文整窗；受控倍率不是更改物理 Windows DPI。r3两组共18原始整窗已逐张人工审阅、provider0，各73检查通过，默认与最大化底边28逻辑px。[整窗及逐图SHA](evidence/r3/completion-visual-review.json)；详情需滚动、手动收起允许空白、窄窗品牌裁切和部分翻译覆盖限制保留。r3正常词库保存/启用/第二进程重开通过，r3明确delivery-only原工程/四格式/13秒视频117项通过；原Home云端失败仍为失败。构建r1在metadata与复制之间发生验收文件修改，指纹门在PyInstaller前停止、没有EXE；r3误用取证回执作为数据库/配置的隔离词库首轮失败，改用实际只读原件副本的新目录通过，失败均保留。

r3中间包身份：Source `a359e87c79ab15791f71c7bf2c7347a83c27f65ff4fe9c75c8b361e6143ca0a4`／1062，EXE `4ff8b8c369313634438af32a508b578d49c3b30d7ce9fbf4669046cb80971f47`，入口 `2ByteASR-r3/2ByteASR.exe`，0.5.0／local-completion-glossary-context-20261006。运行前后Build Truth1045raw／556compiled／7inputs／8assets、errors=[]；整个17340文件在迁移和全部r3运行后逐SHA一致，新增/删改0。该中间包封存，最终r4使用全量新源码构建，没有补丁覆盖。

## 最终r4真实Studio复核与整窗签收

追加授权2次已经用完，总计初始10+追加2＝12次实际应用请求，没有越预算外发。r3审计守卫的本地误判实际0发送，r4完整重建仅窄修typed ProviderSnapshot消费和截图等待，没有把它冒称生产配置缺陷。

| 追加实际调用 | 结果 |
| --- | --- |
| 第1次 | 约109.902s total_timeout；120s共享预算已用于本地准备10.218s，持续thinking但无完整回复/终态，57fallback |
| 第2次 | 87.444s请求阶段、首正文80.062s，完整响应及成功终态，mandatory覆盖精确1..57，57success/0fallback |
| 质量与修改 | 9疑似回执全覆盖：4review/1keep/4missing；9cue仍待审；2个stu→Stew因实际独立精确支持0票被拒绝；AI采纳0 |
| 新optional | cue50“御城”原位置[2,4)合法、保留待审；本次坏optional=0，坏跨度局部隔离只由定向回归证明 |
| 正常保存 | 0建议，57正文/时间/说话人/词数据及50原ASR证据保持；原冷Home失败状态不重盖；0建议回执仍仅dialog/审计 |

[云端与保存分阶段签收](evidence/r4/recheck-r4-r2-phase-signoff.json)。**原全程审计仍passed=false**：上述云端/保存成功后，脚本点击当时隐藏的“选择文件夹”控件失败，未产生该阶段导出。[原完整失败回执](evidence/r4/recheck-frozen-r4-r2/original-result.json) 字节不改。另以最终r4的普通Studio入口对同一字幕正文验证：[四格式/13秒视频/保存/布局117门通过](evidence/r4/partial-home-delivery-frozen-r4/result.json)，provider0；[57cue语义连续性](evidence/r4/real-v13-review-caption-continuity.json) 逐项保持。原失败与独立通过分别签收，不把整份云端审计改绿。两张完整编码帧实际可读 [而且CHIOCHOO](evidence/r4/partial-home-delivery-frozen-r4/burned-CHIOCHOO.png) 和 [autumn这个位置](evidence/r4/partial-home-delivery-frozen-r4/burned-autumn.png)；画面自带CHICHOO与用户字幕CHIOCHOO保持各自拼写。

真正发送的v13提示词：[实际CLI prompt](evidence/r4/actual-v13-cli-prompt.txt)、[独立native schema](evidence/r4/actual-v13-native-schema.json)、[来源与精确SHA](evidence/r4/actual-v13-prompt-provenance.json)。实际场景瓦罗兰特/启用词库元数据/revision57，28相关条均送（6位置候选+22公共相关词），不声称89条整库全传。消息正文12,029字符，CLI角色envelope12,047字符/15,919 UTF8字节；诊断JSON空格按生产compact恢复后，精确匹配原实际prompt SHA `e626c8b4fcd8a076ff8b842639d0b20c427a922ba00791e1fdc7354b0064a7d5`，没有新调用或用模板冒充。schema952字节，重建SHA/原始计数和独立hash未保留限制单列。当前文字复核固定120s共享预算含本地准备，没有normalUI等待调节；`ai_design_*`属于视觉任务，不能拿来伪造文本预算可调。成功时9待审、未听原音，不从0fallback推出质量全通过/准确率改善或v13提速。

最终r4两组18原始整窗全部逐张审阅、各73检查通过，provider0：[逐图SHA与视觉限制](evidence/r4/frozen-completion-r4-visual-review.json)。普通/默认最大底边28逻辑px，自然DPR1.75最大行距37–38、受控1.5最大57较松但有界；详情需要滚动、主动收起允许空白、极高逻辑窗口不强填，窄窗品牌尾R及部分EN/JA中文保留。受控倍率没有修改Windows DPI，没有真人IME验收。

修改前原用户整窗：

![修改前：默认全折叠，上半屏集中](evidence/before-user-completion.png)

最终r4默认整窗（回放原50cue真实结果；截图revision51/旧警告属于原任务，不是新推理）：

![最终r4：真实任务与日志摘要、正常底边](evidence/r4/completion-frozen-r4-natural/01-default-summary-whole-window.png)

[最大化整窗](evidence/r4/completion-frozen-r4-natural/04-default-maximized-whole-window.png)、[全部详情](evidence/r4/completion-frozen-r4-natural/02-full-details-whole-window.png)、[主动收起](evidence/r4/completion-frozen-r4-natural/03-manual-collapsed-whole-window.png)、[窄窗](evidence/r4/completion-frozen-r4-natural/05-default-narrow-whole-window.png)、[窄窗按钮可达](evidence/r4/completion-frozen-r4-natural/06-narrow-actions-reachable-whole-window.png)、[受控1.5最大化](evidence/r4/completion-frozen-r4-dpi150/04-default-maximized-whole-window.png)。

[完成计划和AC1–7逐条范围](../../docs/exec-plans/completed/2026-10-06-completion-summary-glossary-context.md)，[ADR0090](../../docs/adr/0090-committed-glossary-scene-and-position-adjudication.md)，[r4证据清单](evidence/r4/manifest.json)。指定原文件及所有候选文件保护已通过，失败记录保留，真实个人库仍缺映射未改，普通可见关联确认路径已可用。
