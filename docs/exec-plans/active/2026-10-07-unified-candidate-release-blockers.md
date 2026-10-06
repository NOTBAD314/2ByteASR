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
2026-10-07进入HEAD7094b317，数百既有dirty/untracked项；日常仍旧dist。MOSS候选Source1e652727…/1101，可选模型候选Source7966a7bf…/1386，不先假设包含关系。已有7B显存BLOCKED，Mac/人工声学质量未执行。

## Tasks
- [x] 保全进入基线、两固定输入/源码差异与独立子任务工作区；载荷复核继续。
- [x] MOSS下游2cue差异追溯及实际合并；同配置真实复测待执行。
- [x] Remotion真实依赖审计/拒绝状态/组件清单；新集成载荷及新B最后复核待执行。
- [x] 保留现有设计的非Remotion最小替代验证及迁移影响；最终冻结Studio合成继续复验。
- [ ] 修复影响新用户的实际阻塞、定向回归/正常UI。
- [ ] 冻结完整输入与同源集成onedir。
- [ ] 独立正式环境及A/B/C/host_priority/冷缓存/取消/编辑导出验证。
- [ ] 配对材料、文档状态与准确分项交付。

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

## Blockers
已知7B参数BF16下限超过当前显存；Mac及人工标注不可由Windows工程测试替代。其他实际发布阻塞待审计。
