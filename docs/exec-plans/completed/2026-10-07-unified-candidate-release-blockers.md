# 统一候选与发布阻塞收口

## Goal
逐文件核对MOSS与可选模型两组固定源码，统一同一冻结输入并构建新的完整onedir；更新Remotion特殊豁免被拒绝的真实状态，审计代码/原生材料/产物及最小非Remotion保留作品验证；在不依赖旧开发临时环境的测试根复测识别与编辑导出。

## Non-goals
不新增模型、不删除AI特效整体功能、不推送/公开Release、不覆盖日常/旧Setup/候选/封存A/B/C、不改GPL-3.0-only及0.2.6-test.3分界、不改用户工程/模型/配置、不以进程隔离代替许可。替代大迁移只交验证与方案，等待用户确认后改变日常。

## Acceptance criteria
- 两组固定输入、构建身份、关键文件SHA与验收基线可追溯，实际差异合并，不用HEAD替代完整dirty快照。
- 同一候选含MOSS完整单上下文及官方内部特征块、Diari逐段归属、Vibe家族版本实际一致、术语/数字/工程/人工保护；冷MOSS1/1/1，缓存真实0。
- 定位已留存2条MOSS下游文字差异具体来源；合并前后有证据。
- Remotion特殊GPL下游授权请求已拒绝；准确原生构建材料与组合权利分别未解决。组件→具体文件/版本→功能→许可→发布影响清单覆盖固定源码/锁/构建/运行自动路径/真实onedir/B材料。
- 已认可实际作品的非Remotion预览/任意帧/透明60fps/Studio缩放合成，验证字体/资源/首尾/入退场/重复seek/取消错误和实际依赖；不能用简化设计或原compositor冒称独立。
- 同音频/配置all_dialogue对照MOSS原生、同稿Diari、Vibe小版原生，再单列host_priority；保存raw/映射/结果，无人工真值不签声学质量。
- 新唯一onedir与身份/源指纹、配对材料仅写全新目录。独立正式运行环境不复用另候选的tmp/源码/.pth；实际启动/工坊/选择/识别/编辑保存导出取消缓存核验。
- 失败/阻塞/未执行和公开发布剩余条件分列，既存失败若影响实际新用户须处理。

## Current state
本轮收口交付完成：唯一R3入口`releases/local-unified-candidate-20261007-r3/2ByteASR/2ByteASR.exe`，固定Source17e367…f680/1389，Build ID P9A-R7 2026-10-07 05:31:13 UTC git152e712+。工程执行与证据交付完成，公开发行BLOCKED；7B资源阻塞/推理未验证、声学真值/Mac未执行、完整AI迁移待确认。进入HEAD7094b317及既有dirty基线保留，日常仍旧dist。

## Tasks
- [x] 保全进入基线、两固定输入/源码差异、关键哈希及独立子任务工作区；载荷实际复核。
- [x] MOSS下游2cue具体原因追溯、统一合同及同配置实际复测。
- [x] Remotion真实依赖审计/拒绝状态/组件文件清单；源码ZIP/新集成载荷/配对材料实际复核。
- [x] 保留现有设计的非Remotion最小验证、最终冻结Studio合成及迁移影响交付。
- [x] 修复实际复现的 alternate 覆盖筛选与视频尾帧缺口；定向回归及本轮正常冻结 UI 验证。
- [x] 冻结完整输入、真实同源独立onedir及新交付副本/最终验收。
- [x] 独立正式环境及A/B/C/host_priority/冷缓存/取消/编辑导出验证；声学真值/Mac/7B推理单列未执行。
- [x] 配对材料、文档状态与通过/失败/阻塞/未执行的准确分项交付。

## Verification strategy
所有本轮写入`tmp/unified-candidate-20261007`及新的release目录。子任务仅在各自独立源码工作区写入，由root合并显式差异；模型/GUI/GPU与最后构建串行。固定输入开始构建后禁止改；后续修订另一个全新固定输入。正式环境使用项目bootstrap/已SHA验证检查点独立定位，不用.pth引用开发环境。许可清单结合固定原文及官方资料，不凭名称定违法。

## Findings
用户提供的新授权事实：Remotion4.0.513拒绝所请求GPL下游特殊豁免；Rust/FFmpeg各自许可；准确原生构建材料及额外组合权利未提供，分别保持未解决。

- A固定source-final按其自己的build_identity求得1e652727…/1101；B固定build-final-r3/source为7966a7bf…/1386。27项共享文件实际改变，A独有运行源文件为0；所有MOSS调度相关函数AST逐项一致，MOSS worker等关键文件字节一致。主工作区进入指纹等于B；不复制A旧目录覆盖工作区。
- 两条历史cue差异首次出现在Qwen参考窗口49/99，原始MOSS和FireRed不变。source用实际标题163字符context/160tokens/float32/inprocess；firstfreeze用shared_audio144字符context/512tokens/PCM16/worker。生产下游重放A/B各四目标全部MATCH。不能解释成同配置随机性。
- legacy共识粒子遗漏哦/呃/嗯会绕过canonical保护，现统一拒绝直接替换、保留未决候选；支持同音替换的其他规则保留。
- 现存认可木刻v5主题及现有website c2演示（不是追认具体影片的新审美签收）完成独立CDP+FFmpeg原型。忠实126帧/60fps/2.1s及透明尾保护127帧/2.116667s都保留原设计；浏览器重复125/126帧逐SHA一致，第17帧有99分量最多2色阶微差。Studio模块offscreen合成已过，最终正常窗口仍待验。

## Decisions
保留功能审计与最小验证并行在独立源码工作区，统一集成/冻结/GUI与真实GPU由主任务串行。所有QA是工程证明，未经人工标注不声明人物/文字准确率。

## Progress
- 最终实物保护重新读字节验证PASS：6旧树144668文件+21封存项完全相同；原R3源码18548含Git、原/交付payload各17671完整集合与SHA相同，源1389指纹重算17e367。SourceZIP/canonical ZIP/EXE/两项目许可证均复算匹配，receipt b2b9d917…4299及完整actual inventories已交付。新增外层evidence/README不冒称编入固定源码ZIP，所有程序输入不变。
- 非Remotion v6收集器已实际纯CPU成功：原117材料+2生成补充119文件逐SHA核验，ROOT另复制收据/工具形成123项新补充；20守卫通过。旧v4错误字段和v5同源截图重复引发的收集工具FAIL保留。v6仅同源同SHA去重记录引用2次，不捏造此前同名截图；真正GUI检查未放宽。功能最新表和迁移方案已交付，全部生产AI仍保留。
- 最终 R3 v3 封存 CPU 分析实际完成：219 PASS、0 FAIL、0 BLOCKED、8声学/身份 NOT_EXECUTED；9组共1323cue匿名听审材料生成，human栏空。正式同输入 all_dialogue、host单列与主模型缓存0/辅助真实调用核验，不能把工程通过当声学质量通过。
- v4完整源码副本隔离期间，正常冻结Studio181/工坊43/完成页11检查均PASS、各自然exit0/provider0；18628项隔离前后逐path/bytes/SHA相同恢复，运行源1389/17e367不变。已查看木刻1/.7/1.25缩放、中文手改、模型卡1.5B/7B、取消及完成页原图。真实2.117s请求写入/最终128帧、60fps、末PTS127/60，视频量化时长2.133333s；该GUI案例无音轨，音频原请求trim证明仅归真实CPU四例。正常编码取消、人工保存重开、分轨字幕及原件保护均有本轮回执。
- 完整验收证据已复制至R3/evidence/acceptance-final-r3-v3：866项/379372059B，全部原→新逐SHA相同，排除权重、原输入视频、私有profile/环境/凭据，原绝对指针保持并另存相对索引。非Remotion最终GUI补充收集v4因模型verification字段名错误失败，实际GUI回执未变；另存v5工具并核验真实schema，不回写旧v4/历史FAIL。
- R3 v3九组实际controller PASS，当前任务LIVE全齐/无锁/无模型残留；cancel3（固定源production bridge的MODEL_LOADED/首confirmed块取消）均真实PASS，7B单次正式加载前guard PASS证明BLOCKED/load0/generate0/推理未执行。hostB实际executed135→135/匿名UNCONFIRMED保守保留，hostC另一77块原生会话131→129真实筛选、最终131cue；不以allC133/hostC131数量称准确率。B141完整cue仅job身份前缀变化，旧新文字时间相同；C旧新65块原生文字不同、Qwen一致/allDialogue130→130全部保留，已有65区间听审CSV，随机声学代码路径存在但无RNG回执不能唯一归因。
- 首次本轮外置源码GUI隔离包装器NO_GUI_LAUNCHED：实际改名后plain env SystemRoot大小写KeyError，finally恢复完整18628项逐SHA保持、运行源17e367不变。相对正式prepare18548项，新增80个pyc（78个第三方、model_integrity/runtime_paths两个自有helper，含CPython3.10/3.12）、变化仅.git/index、无缺失，准确runtime副本delta回执73159587…abd9c；原build-r3/source不动，不删除生成文件掩盖。仅新v4测试包装器修订，原FAIL保留；最新正常冻结结果见上条，旧条目是过程记录。
- v3冻结A实际新job99635386b5f34e64910b58bbc45e840b也已PASS冷MOSS1/1/1与完整当前MOSS/Qwen LIVE，204.1999s、163cue、正文摘要与source-A同为0e1203d…abe18。控制器继续同稿Diari B，原输入/源/EXE/工具均固定不变；这证明同合同工程一致性，不签声学文字正确率。
- 新v3采集器双方canonical+samefile/private边界核验解决Python junction alias误拒绝，13项CPU守卫在ROOT实际复验通过；初次受限运行只因独立W夹具访问拒绝，后以明确自有夹具范围的正常权限执行通过，无用户数据写入。新工具3文件独立命名，原产品/旧工具/旧FAIL不改。fresh配置SHA c3b969b0…41cafc、QA recognition-unified-final-r3-v3，实际source-A新joba3c5ac1b3a6a4623949ebae90d181aa2已PASS执行与LIVE门，冷MOSS1/1/1、202.8078s、163cue、正文摘要0e1203d…abe18；Qwen与MOSS两份真实当前CIM均捕获，控制器继续冻结A及其余矩阵，不签声学准确率。
- R3固定构建及完整交付已完成：git152e712/dirty，2026-10-07T05:31:13Z；Source17e367…f680/1389，完整输入17149，EXE917a398c…16bbe；BuildTruth1372/588/7/8 errors0，配对SourceZIP4ca08d2d…3b48a/native增补4ab39bef…b3d5e均逐SHA闭合。六棵旧产物树及封存文件保持，进入基线非本轮2729项保持；纠正明确本轮Qwen文件归属清单的root路径，不把共享dirty归为本轮。
- R3独立环境/检查点正式准备及逐文件副本核验完成，runtime1389源码合同与完整17149构建输入分开。实际第一组source-A新job056d42036a834b9d8cf5050ebe9e7ad7 driver exit0、degraded_success、冷MOSS1/1/1及当前worker退出核验通过；新LIVE采集器未捕获真实native子进程，控制器BLOCKED，后续8组和补充取消队列立即停止。原失败证据保留，不能追补旧PID或冒称全矩阵已执行；在独立W修订采集核验工具，再由ROOT全新QA实际重跑。
- R3最终只读许可/环境审计实际完成：19 Remotion包源码ZIP/onedir逐SHA一致、31native、canonical1238成员及25Rust/93crate/386展开、1067proof文件/297runtime及四角色底层环境核验；receipt7aa08ecc…1e7c3。只签实物配对/环境身份，公开BLOCKED，特殊豁免REJECTED、准确材料/额外组合权利分别NOT_PROVIDED_UNRESOLVED。R2产品FAIL与R3GUI未执行分别保留。
- R2 八组真实运行已完成并封存；组合manifest `52d398140114064a33610cad602b994bc606408c0df8ae99436ef9a8e58b18de`引用前4 r4、后4全新r6。严格识别170 PASS/2 FAIL/8人工声学未执行，FAIL为host-B/C alternate分支完全未执行主播筛选，无末端回补；host A155/B141/C140的数量不用于准确率。hostC第二次原生会话与all C157不同，缺实际筛选回执，不能归因于过滤成功。r5错误更换实际素材路径导致缓存键不同/冷运行已严格停止own43356树，日志/锁/partial保留；r6保留同一已验证正式音频路径，各新输出/job，MOSS缓存0。cached-A最终163与冷A同摘要；cached-C纯封存v2确认小版0/MOSS0、FireRed1/Qwen1当前job，derived signature含瞬态FireRed PID引起派生cache抖动仅记性能限制，不冒称整个pipeline0GPU。
- R2 真取消均通过：Diari MODEL_LOADED后、小版MODEL_LOADED后、首个confirmed native chunk后，current新进程退出/readers停止/无残留。7B仅一次加载前正式资源guard，显存总量不足，load0/gen0/inference NOT_EXECUTED，正式ready BLOCKED；不降小版、不重试推理。8组1223cue匿名听审材料已生成，真人identity/文字judgement均空、PENDING_HUMAN。
- R2 正常冻结Studio140前置门通过后，2.117s/60fps成片尾帧检查FAIL：实际Python/decoder128采样、FFV1/final命令原-t2.117、成片127。编辑、保存重开、分轨字幕、原木刻三档缩放原件SHA保持已有证据；取消/最终decoded frame因早停未执行，不能把R2 Studio整体改PASS。两个产品阻塞在独立W准备最小提案，主任务集成全新R3固定输入，禁止修改已冻结R2或覆盖历史交付。原生字幕结构/用户工程/音频时钟及AI功能保留。
- R2 独立正式环境与基础对照实际完成：四角色底层解释器/标准库/sys.path 均在本轮 private profile；main 3.10.19，其余 3.12.13。source-A 与 frozen-A 各自新 job 冷运行 MOSS 1/1/1、135 原段、8 原生 feature 块、EOS3197、最终163 cue，正文摘要相同 `0e1203d…abe18`。frozen-B 复用同一封存 MOSS 主稿，MOSS 0/0/0、空当前 PID；真实 Diari105分析影响归属，最终141 cue，三批正文边界保守保留进入待审，旧 batch3 FAIL 已在新输入消除。frozen-C 实际小版 checkpoint/code 固定版本、一次77块原生连续会话与尾部收口，MOSS0、最终157 cue；原生目前均 Speaker0，不签说话人声学质量。全部为 degraded_success，不以数量比较准确率。
- extra cached-C 实际队列成功、Vibe 主稿缓存命中且本轮小版/MOSS均0；旧审计误把本轮新 FireRed/Qwen辅助 PID 算历史 PID，原 FAIL 保留，独立 v2 审计按模型与当前 job 收口中。FireRed/Qwen实际调用不得写成0。
- 权限切换/主动 turn interruption 中断剩余 cached-A 控制器，本轮 live CIM 两次确认无剩余 Python/EXE；r4 原 partial run/lock 原样保留。新增独立 QA r5，仅逐 SHA复制 A/B/C 已封存 cache seed 与原回执，保存 recovery-preparation.json；剩余四项以新 job 串行执行，不原地覆盖失败或改固定输入。
- R2 配对材料恢复完成：原中断的自有部分 ZIP/metadata 可恢复封存，完整固定 source/build/onedir 前后逐 SHA保持。新 source ZIP `2f51e7a0…2919` /1,037,204,621B、canonical paired native supplement `3d20882e…d372` /123,266,949B；实际源ZIP/载荷/材料审计 identity 匹配。木刻原型完整1018文件/297 runtime/13对应生产输入已复制核验，最终 frozen 正常窗口仍待执行。R1 与 A/B/C、旧 Setup、日常未替换。
- 第二次固定构建已完成：`build-r2` / channel `local-unified-candidate-20261007-r2` / HEAD `68983d197fa3862cb41e21340906425dda59f3b8` / dirty=true / build_time `2026-10-06T19:11:48Z`。源指纹 `176f01e9e51e002c40674415b13061f7a02b8d3ab8b14f5c3bc6553921f5a102` / 1389 runtime files，完整材料输入17147项。EXE 16,377,710B / `c21bbcaac942a5656519b47572e9568469afa03bbcfc10b3cf288e8532d8cff9`；固定源码脚本对其Build Truth：1372 raw、588 compiled、7 build inputs、8 theme assets、errors=[]。正式optional准备r4已完成Diari107包（含私有pyannote构建）/Vibe58包，二者均管理Python3.12.13；只签环境准备，不签推理。全新交付复制/材料及本轮矩阵继续。
- 初始化：读项目规则、当前状态、验证约定及两组实际交付入口；保留既有工作区。
- 进入基线：2762项实际文件SHA与完整dirty列表保存在本轮before/；三个子任务工作区从该实际基线复制，主任务逐文件集成。
- Qwen里程碑：四文件基线SHA逐一匹配后集成，保留原有BOM编码；固定context、float32-NPY、batch/tokens及完整尾批协议，回执policy/PCM SHA/samples/range/context校验并保留raw证据。根环境定向7项PASS（1.91s），真实推理待执行。
- 环境准备：全新外部validation目录正式bootstrap已获得校验uv0.11.7、Python3.10.19，CUDA依赖正在准备；检查点采用已有文件的独立NTFS硬链接路径，未删除/修改原用户模型，未复用旧venv/.pth。
- 定向回归最终105项PASS/23.40s；旧facade人数测试改走真正RunOptions active context，旧Qwen inprocess mock改核正式worker回执，关键断言保留。许可查看器/构建外部身份6项PASS/0.29s。各组重叠不累加。
- 授权里程碑：7文档准确baseline SHA核对后集成，特殊豁免拒绝与材料/组合未解决分开。A/B各249已安装锁内包/31关键native逐SHA，B ZIP实成员及默认npm-cache只读核验；完整25helper/93crate实际在另存增补，没有冒称旧B已含。
- 正式bootstrap r1工程源拷贝缺完整MOSS包pyproject，失败保留；补97项已固定vendor输入并改用准确FireRed AED/VAD键后main/MOSS正式准备成功。Vibe58包、Diari107包正式锁准备成功，目前两者仅environment ready/PENDING，实际推理尚未计PASS。Diari许可确认仅自动测试profile，不代表商用/公开组合授权。
- GUI验收首轮沙箱实例锁失败保留；正常Windows权限r2启动但新audit漏实际导入工程（不是播放器慢），已改为Home→工程库→导入并加真实状态诊断，r3正在执行，不继承offscreen PASS。
- GUI r3/r4实际透明木刻三档缩放和保存重开通过。r4真实短范围导出被整片clip独占尾端预检阻塞，已按共同实际输出帧钟修订；新8项定向测试通过。真实223.296s源最后223.266667s帧已解码，full输出最后223.283333s使用原有一源帧边界hold并明确报告，超边界仍失败，不改工程/文字。
- r5真实2.117s/60fps libx264导出及最终解码已产生视频，但新audit对子进程命令的粗略`remotion`子串匹配误中本轮`non-remotion-*`输出名，77门中该门失败，未计正常GUI整体PASS，正精确分类后重跑。实际退出音频接收器关闭竞争TypeError已定向修订，只忽略可证退休连接，活动错误继续可见。
- 完成页legacy齐宽门错误地比较内标题与外content，漏掉真实1px边线。新audit要求外panel与content严格齐宽，header左/右/上精确内缩1px、四layout margins=1；保留旧false原值，未调整生产UI或松成2px容差。4项保护测试通过，正常新回执待验。
- 工坊定向回归24PASS/1FAIL；当前失败为旧`qwen_api`card断言。需核当前已支持provider行为再判断，不再以before也失败豁免新用户功能。

- 正常源码窗口最终r11通过177门/exit0/provider0：原ASR证据、人工中文、名称颜色位置、真实8份分轨/组合字幕、保存重开、透明素材1/.7/1.25缩放、实际2.117s/60fps/128帧压制和编码中取消。旧r1至r10失败原值保留，不冒称旧结果已通过。完成页正常11门、工坊正常43门通过；后者SpringDialog自有NonModal exec必须从真实顶层窗口查找，旧audit模态误判已修订，不改生产窗口。最终冻结及同输入推理仍待执行。

- 固定构建：build-r1完整17144输入/1,715,571,567B、runtime source1389/18a092a3703747b4182c42fc19db34671fbf48f23d48a74feb573538bb54d9a8；EXE16377425B/899aa1f63e36568480db505911ac5f2c527c5b03bb0eda1e4a3810668a7803a2。BuildTruth1372raw/588compiled/7inputs/8assets errors0，禁止修改此固定输入。新交付与外置整个程序/源码副本逐SHA准备中。
- 外置木刻原型自身Node/CDP/Chrome/FFmpeg实际重渲染126帧/60fps/透明MOV通过，所有126PNG与原canonical逐SHA一致，影片同SHA e7233979…d7245。这是本次实际复现结果，保留先前独立浏览器重复125/126一致的微差原值，不泛称全部渲染永久逐字节确定性。仅本轮自有bootstrap-source可恢复改名隔离，原用户素材/环境未动；正式识别环境下一步验证不依赖其安装来源路径。

## Blockers
当前R3：固定构建、配对材料、独立正式环境、九组实际识别、三worker取消及三正常冻结GUI工程验收完成。公开发行仍BLOCKED：Remotion所请求GPL下游特殊豁免REJECTED，准确原生材料及额外组合权利分别NOT_PROVIDED_UNRESOLVED；替代浏览器/编码器/GSAP及其他原生组件的精确构建/许可条件未全部关闭。7B下载完成/资源阻塞/未验证推理，人工声学真值与Mac未执行；完整AI迁移待用户确认。以下原样保留历史失败/阻塞，不能据旧记录把新R3签失败，也不能把旧失败改PASS。

R3预冻结：独立W提案逐文件进入SHA核验后集成，仅moss_firered_pipeline.py与四视频模块、两项新测试为本次增量，保留共享进入dirty。HOST11门通过；frame-clock18门通过；实际CPU四案例、专设尾帧与原音频区间通过，回执`tmp/unified-candidate-20261007/workspaces/non-remotion-proof/prototype/export-frame-count-r3/cpu-actual-r1/result.json` SHA c99c5b91697196053c0f77ab239488b0c5be864a44ef7665b3d0c995c3b523fb。隔离原生11门/高级5门通过。错误未隔离测试调用的3个沙箱目录拒绝原输出保留，未向用户日志目录授权写入。仍待全新固定build-r3、same-input八项识别、新job缓存/CIM、正常EXE编辑/合成/128帧导出/取消/工坊/完成页、最终材料审计；固定R2的真实三项FAIL不改判。公开许可与声学/Mac未执行边界继续保持。

已主集成最小grouping修订及正式optional bootstrap修订：逐文件baseline SHA核对，保留进入dirty。12项重叠/缓存、15项Qwen/人数/context及19项可选模型工程回归分别PASS（范围不累加）；managed边界11门PASS含真实PS5/7子进程。失败缓存CPU14批复放成功、3/7/11批保留完整源句并warning，最终匿名标签显示去碰撞局限仍明确。修订的正式PS准备正在私有profile执行，Diari107包及本地pyannote实际安装已完成，Vibe继续；不把安装当推理成功。之后全新build-r2冻结，再执行同配置完整矩阵。

冻结B r3真实Diari身份分析后，本地断句批次3/14触发“未保持来源正文”并终态FAIL，未保存工程；不得按模型已返回或进入基线也失败豁免。另live CIM发现optional venv基础home指向系统Python312，不能签脱离开发机通过。固定build-r1及失败记录保留，正在独立子任务工作区修订正文保护及正式managed解释器准备；主统一集成到全新build-r2输入，不能修改已冻结r1或拼二进制。新私有optional venv已创建，基础Python为本轮正式managed3.12.13，锁及模型版本不变，推理继续前完成准备核验。

固定源码与新冻结A冷运行均实际终态：各应用/worker/generate=1/1/1、EOS3197tokens、135原始段、163最终cue；最终cue_digest均为0e1203d284f4de8f3fde1a14c67ce39018fd280144affe0358fe05d1c88abe18。均degraded_success（匿名说话人待确认），没有模型失败或error/warning，仍不签声学质量。MOSS/Qwen外层Popen PID与原生os.getpid语义不同；本轮冻结Qwen live CIM证明228732→226628父子关系。旧验收器错误要求PID相等，将保留旧false并另存精确v2，不修改产品固定输入或回填旧PID。

新增交付目录`releases/local-unified-candidate-20261007`完成完整17671项onedir及配对源码/原生增补，原build-r1输入与产物全SHA未变。外置SOURCE-A r3实际完成223.296s任务：本轮MOSS应用/worker/generate=1/1/1、EOS3197tokens、8原生feature块、163最终cue；状态degraded_success且89个review，不能签声学质量。SOURCE-A r1/r2在推理前分别缺完整workbench jieba与source-only speechbrain门，0 MOSS调用，保留失败；按固定requirements-main及明示speechbrain1.0.3补齐正式main后执行r3。源码准备声明缺口另附准确材料，未改固定源或豁免新用户影响。冻结A及其余同配置矩阵执行中。

已知7B参数BF16下限超过当前显存；Mac及人工标注不可由Windows工程测试替代。其他实际发布阻塞待审计。

## Final acceptance review

| 验收项 | 最终状态 | 证据与边界 |
|---|---|---|
| 固定A/B/基线/合并 | PASS | 实际源/EXE/SHA、27共享差异、MOSS AST/worker，50显式路径/2729进入非本轮文件保持 |
| 同一真实R3候选 | PASS | 唯一新EXE、1389运行源/17149完整输入、配对ZIP/BuildTruth无差异；未替换日常 |
| MOSS两cue原因 | PASS取证 | Qwen49/99不同context/token/PCM/执行合同，重放分别匹配，统一源码/冻结新正文一致；正确文字待人工 |
| Remotion状态/依赖清单 | PASS审计，PUBLIC BLOCKED | 请求豁免REJECTED；精确原生材料和额外组合权利分别未提供未解决，实际19包/31inventory及原生/缓存/模板/自动路径清单 |
| 保留设计最小替代 | PASS本例 | 原木刻CDP→指定帧→透明60fps→正常冻结三档缩放/128帧合成；许可和完整AI迁移不因此通过 |
| 实际识别基础/host/缓存 | PASS工程 | 9当次job/LIVE/退出、219PASS/0FAIL/8声学身份NOTEXEC；1323cue human空，hostB保守保留/hostC另一原生会话差异单列 |
| 独立环境与真实功能 | PASS所列范围 | 四managed角色/实际checkpoint定位、源副本隔离期间正常GUI181/43/11，编辑保存分轨/编码取消；模型worker同源bridge取消3项，不借称冻结模型UI按钮取消 |
| 视频/音频/其他平台 | PASS视频；部分NOT_EXECUTED | 真128帧@60、尾帧解码；GUI音轨NONE、CPU音频trim单列；7B下载完成/资源BLOCKED/未验证推理，Mac未执行 |
| 原件与准确交付 | PASS | 144668旧文件+21封存完全保持，fixed source/payload不变；新证据/README/许可和迁移状态、所有失败原件完整保留 |

本计划的范围是统一候选、真实验证与发布阻塞交付，已完成；不表示公开Release获准或声学/全模板迁移已通过。实际证据集中于新候选README及evidence目录，较大迁移等待用户确认，未进行远端push/发布/Setup替换。
