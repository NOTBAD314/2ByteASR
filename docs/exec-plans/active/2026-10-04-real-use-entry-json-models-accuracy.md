# 2026-10-04 真实入口、JSON、模型与整段准确率

## Goal
按本轮用户完整需求修复外部工程打开和启动页、恢复现有登录CLI原生JSON能力、移除Nemotron及独立说话人模型入口、永久卸载本地模型、整理最新云端ASR并完成Filetrans和术语适配；追查本片融合错误、整段校对超时和重叠/时间范围，更新实际日常程序与本地安装产物。

## Non-goals
不覆盖已有dirty代码、原工程/人工字幕/词库/密钥/登录；不提交或发布远端Release，不升级CLI或改变全局profile。人工确认与新ASR能力分别计数，不猜写未获证据的发言，不修改历史任务真实模型名称。

## Acceptance criteria
1. 工程/媒体/字幕统一外部类型分流，cold/running/starting排队，dirty取消与失败保留、同工程激活、素材重定位；稳定launcher参数和安装关联，显式工程优先于持久化启动页。
2. agy/Grok/现有HTTP通过同一生产适配器的中文JSON及字幕结构；原生Schema与兼容本地校验区分，草稿/保存/异步回调一致，有界终态/取消/重试。
3. 新任务注册、工坊、计数、下载及包内不存在Nemotron与独立speaker入口；历史speaker字幕仍可读。后台永久卸载明确归属、安全链接/共享边界、占用与部分失败真实反馈及历史.bin管理清理。
4. Qwen Audio仅3.1 Filetrans，新请求/报告/配置一致；MAI新版须实际服务商依据，无依据则明确未验证。Filetrans parameters、task持久恢复/子任务/本地结果/取消语义/preflight/ASR词库有效。
5. 本片源视频范围有据，整段基线/新ASR+canonical热词/新校对对照，普通词/实体/漏句/重叠/时间轴/成功比例/耗时分列。限定用户确认来源user_confirmed，撤销融合p→了/实体逐字投票错误且保留独立原ASR。
6. 日常根EXE和安装产物来自本轮源，相关离屏回归、真实headed/冻结/根入口/文件关联验证；完整修订工程及合并/分轨字幕单一交付，原件SHA保持。无法验收项准确开放。

## Current state
最终r5已提升当前daily并完成本地Setup与对应源附件：Source1ed7…4789d/count1008、EXE275ee…5d79、Setup3f892…f53c；候选/日常BuildTruth零差异，17286shipping逐SHA守恒。真实cold/saved55950/root-currentUserChoice各44门、独立源码44门/CRC/SHA、全片GUI导出3610帧/三pair/尾句/末端清屏均通过。Setup隔离install/upgrade/gui/uninstall/哨兵/真实registry保护通过。源、用户文件/秘密和历史基线按最终保护限制分别列，不称全保护或全测试绿。未完成的真实Explorer/global安装关联、缺失声部、MAI2.1/完整原生对应源码，以及settings历史SHA变更未知writer继续开放，不移completed。

## Tasks
- [ ] 保全相关before、原件SHA与实际启动/配置/源媒体身份。
- [x] 工程类型分流、单实例/启动页/launcher/安装关联（project_entry）。（按下方具体范围，未验项不计完成）
- [x] 登录式JSON与UI快照/有界终态（cli_json）。（按下方具体范围，未验项不计完成）
- [x] 注册清理、永久卸载、云端/Filetrans/术语（models_cloud）。（按下方具体范围，未验项不计完成）
- [x] 融合证据修复、紧凑整段校对、工程限定确认及真实音频对照（root）。（按下方具体范围，未验项不计完成）
- [x] 定向回归、headed与原生结果核验。（按下方具体范围，未验项不计完成）
- [x] 冻结、根启动器/日常提升、本地Setup与关联验收。（按下方具体范围，未验项不计完成）
- [x] 完整字幕工程/差异/性能/限制交付，更新状态和架构。（按下方具体范围，未验项不计完成）

## Verification strategy
测试配置/输出全部tmp隔离，用户数据仅只读。Qt逐文件offscreen；真实UI通过正常入口在私有Windows desktop运行。新供应商调用复用既有登录/生产适配器，原始答案保存前去凭据及私有URL；不以回放或mock作为新模型成功。构建与headed串行。删除用tmp明确管理模型沙箱，不清理原真实模型做验收。

## Decisions
三代理分别承担入口、CLI JSON、模型云端；root维护本计划、融合/音频/构建和交付。用户“不要擅自提交”按本轮禁止git commit处理，保存增量与构建不可变源。

## Findings
- running IPC走DesktopIntake媒体验证而cold argv另行特判工程，路径不一致。
- CLIProvider.structured_complete无条件丢schema，能力表所有CLI降为TEXT_JSON；实际两家help均提供Schema参数，需逐版本验证。
- Filetrans全新生产请求7.116s，task `36506f56-a3d5-43dd-a4de-dbe5d1dac482`已SUCCEEDED、本地结果落盘、OSS对象已删除。14原生行、4说话人、0.08–56.19s；3个canonical热词权重2、context长度40、零alias。仍有柏林/SOP/折、无原生重叠行，不能宣称实体或叠话已由新ASR解决。
- 源音频AAC首包PTS=-3.946604、SkipSamples=189440/48k，实际解码899413/16k=56.2133125s；容器60.160s保留了剪辑预滚时长，不能据此拉伸字幕。旧稿到55.633s，新原生结果到56.19s，尾句差异需单列。
- 实际OpenRouter transcription目录仅暴露MAI 2（canonical_slug含20260903），没有2.1映射依据；新版必须待配置，不能伪造稳定别名升级。

## Progress
2026-10-04：已读完整请求、五截图、上一轮README、当前状态与瓦罗兰特活动计划；开始三路并行修复，原始字幕与历史任务保持。
2026-10-04 里程碑：source外部工程15门、启动中桥接15门、library/home懒加载、launcher16门已通过；JSON连接按钮AG/Grok/现有HTTP真实成功，HTTP生产2cue校对成功0回退2.641s。生产AG与Grok整段字幕任务继续有界运行。原视频/原工程/原报告/原设置/密钥SHA未变。

## Blockers
MAI2.1当前服务商没有验证映射；原混音漏失叠话仍缺可靠文本/身份；native computer APIs禁用，真实Explorer鼠标双击未验。当前真实UserChoice可只读核对并执行普通ShellExecute，不能当作Explorer点击。

## 2026-10-04 r1冻结与后续尾端修复里程碑

- r1冻结sourceSHA `bea2d42b002c1ae497fd67372c0d099628942d9638ab6f68317decb64409daad`，1007输入/990原文件/523编译模块/7构建输入，BuildTruth零差异；candidate和daily GUI SHA `8f070404…503b5`。17285文件/1945589487bytes整包提升前后SHA一致，原daily/root完整保留。r1 Setup `dfde1161…0175`，已真实AUDIT安装/升级/安装GUI退出0/卸载，配置词库及用户哨兵保护，真实关联/注册不写；该审计不覆盖全局关联注册。
- 候选入口/starting/临时class ShellExecute/library/home/entity共67门，原真实36副本再15门通过。源码两个原重叠区域三pair真实像素/保存重开/6SRT通过；55.95严格seek失败（mpv55.05）保持，未放宽门。
- Grok最终frozen35实际native singlelow 70.641s、35成功/0回退，3条S0pp建议可接受入Preview，audit取消未改原件；AG2native66.140s、HTTP2生产2.641s，各0回退。先前120秒超时/缺完整checked IDs等失败不覆盖。
- 唯一完整工程同UUID36cue SHA `16ae1bfc…1bbf0`：原35时间/媒体/原ASR保持，旧有证明投票补丁4处撤销、5处用户限定专名、第30普通词回合→汇合（Filetrans+FireRed及连续语境支持，Qwen3仍回合，非模型一致或user_confirmed名）、新增原生55.730–56.190尾句。6份SRT全部逐文本/时间/范围一致。root94、CLI80、模型48定向测试分别通过，不相加冒称全库绿。
- **必须继续的已证实生产bug**：原video start0.066687/duration55.000→end55.066687；AAC实际56.2133125，容器60.160含预滚。正常54.5秒播放在timeline55.096直接跳60.160，AudioEngine被切SILENT，cue36没有render。根因 `_handle_source_eof` 用映射clip结束无条件advance/finish，AudioClock仅audio_only启用。不是cue36无声音、项目duration夹到55.05或可通过时间拉伸补齐。
- 决定解除r1source冻结，仅project_entry改此尾端clock/EOF/字幕owner最小相关生产文件并补实际natural/seek/短导出验收；r1产物保留为中间版本，修后重新冻结r2及daily/Setup/源附件。clip/音视频offset/有效音频范围不变，不写原视频和原工程；独立cli_json只读审查transport/EOF/session边界。该新增结论已先记录，不能以已有安装包为由停修。
- 追加实际生产短压制54.5+1.8s复现输出时长失败；已有video filtergraph只延帧0.1s，承载不了视频EOF后的音轨尾和cue36。授权cli_json仅修有限帧保持/精确范围trim及有效回归/生产原片短压制；音频/offset/rate不变。project_entry专注UI时钟。models_cloud补dirty Save/Discard和root异步sender完成审计，审计文件独占。
- root根据已直接看见的卸载Yes/No和硬编码中文修补确认/完成文字与按钮到现有catalog；实际中英日正常headed各23项通过（包含真实文件占用→部分失败→永久重试），退出0，截图直接检查文字/路径/按钮。语言只写tmp测试profile；不把错误的OS本地语言或文件名重新翻译，也未删除原用户模型。r2需要包含该source增量。
- 源码入口完整36工程的启动中转发/duplicate/dirty Cancel、Save、Discard/损坏/版本/缺素材已正常UI44门通过（`entry-save-discard-source-full36-starting-r4`），真实receiver完成后再核入口进程，GUI退出0；未改交付SHA。原root关联异步sender审计误判保留为失败，不以根launcher先退出当接收完成。
- 导出修复仅视频piece：有限延帧在精确trim之前，音频/ASS graph和非filter参数逐字节不变。24项回归及真实生产服务四导出/全解码通过：54.5+1.8→54帧，纯尾55.73+.46→14帧，两个原叠话范围21/39帧；三pair及cue36真实PNG可见。既有ASS30fps量化（56190→56.20）/AVTB边界如实记录，未改变字幕时轴。此为生产服务层，r2 EXE正常按钮仍须另验。
- 删除/历史.bin及新Qwen/MAI卡片三语headed最终zh33/en37/ja37通过，真实文件占用/后台永久删除/重试/未知文件保留，GUI0。旧API回归三项仍要求3.0/旧MAI key，按本轮明确版本迁移更新登记期望后32项相关测试通过；首失败XML保留。新增截图外发agy被自动审批拒绝，已用本地直接读图完成视觉检查，不声称r2外部agy验证。
- r1 Setup/源码ZIP/材料ZIP与配对metadata逐SHA保全移动至`releases/local-real-use-20261004/intermediate-r1`，原README另存；r2构建与source/Setup使用新fresh输出。原`previous-daily`从未替换。
- r2实际冻结SourceSHA `de21570f…29f49a`、EXE `8d89e901…4f2b26`，1008输入/991原文件/524模块，BuildTruth零差异；正常按钮全片60.160s导出已exit0成功、原音频至56.213后仅既有静音填充不stretch。但**不能提升r2**：两次既有44门虽然通过，saved55950冷启动自动播放的首张真实截图仍cue35，timeline56.085/列表cue36；启动play intent后owner从ownedAudio回到MPV。source强制暂停/再seek/reopen104门没有覆盖这个实际冷启动顺序。授权仅entry修此必要竞态并补cold-source/frozen原生像素验收；r2保持中间候选，不覆盖日常。r2 Setup/源码归档自然完成后保全，不安装；随后重新冻结r3。

- r3新冷启动顺序修复后实际候选两组44门通过，保存55.950首图真实末句；正常全片60.160秒GUI导出18.464秒，全解码3610帧/60.166667秒、三pair/尾句/56.5秒后PCM零通过。源87回归、104门与自然暂停恢复通过，r3不提升：最后清理发现仍有generic qwen_api同步短入口，不符合用户只留Filetrans。按精确旧provider/model迁移并删除active卡/preset，保其它部署、合法host/workspace与read-only scoped凭据；不臆称官方同代alias。
- r4在cloud freeze-ready后开始封存，随即又发现旧方案回填及scoped-key placeholder需修；已通过自有exec session停止exit1，尚无snapshot.json/pyinstaller，partial tmp目录保留，不算构建或交付。必要收尾只限UI兼容，待最终回归/三语正常headed后使用fresh build-r5。

## 最终r5交付与逐项验收（2026-10-04）

- final1ed7/count1008/275ee构建成功；candidate及daily BuildTruth991/524/7/8、errors[]。日常17286/1945655605bytes、旧r1完整目录全SHA保持；实际用户旧app含导出占用先请求保存关闭，收到“已关闭”后CIM0，最终提升。首次WinError32与TMP helper已存在parent.mkdir失败保留，未强杀/删除用户数据。
- cold/saved55950各44及根真正当前UserChoice44、source独立解压44通过，全GUI/launcher/senders0、registry0writes；saved55.950首图直接见“所谓的走”和时间轴。启动/dirty Save/Discard/Cancel/损坏/版本/缺素材对应实际接收完成事件，无stub替代GUI。真正Explorer双击和installer全局关联未验。
- 最终生产全片GUI按键21.137s到可用，独立全解码3610帧/60.166667s、7本次PNG逐张view三pair/尾句/音尾后清空，postaudio PCM0；音频/字时间/rate不stretch、ASS量化保留。r2首图失败已由r5真像素关闭，不删旧失败证据。
- Setup3f892…f53c install54.047/upgrade63.906/uninstall2.953s全0、两正常GUI0，17286shipping与daily一致；4安装内与1外部用户哨兵、真实UserChoice/ProgID/Uninstall保持、ownedAUDITkey清理。运行新增2cache单列，不把naive全目录missing cache误算安装缺失；首sandbox AUDIT写失败/rollback也保全。
- source4622…bb9a/material6089…d7ab独立16562CRC/16561files/1008inputs及sourceGUI44/0/postGUI再SHA通过；配对与历史第三方源码缺口分列，无公开发布/commit。最终60cloud回归，中英日38/42/42、r5main337/0网络通过。
- 单一36工程16ae、9旧text变化+1尾cue、6SRT精确一致；CSV/JSON已声明字段和原35非text/原31ASR/历史4tracks守恒。5names user_confirmed与r1cancelled3Preview/0AIapplied分列，ordinary汇合模型分歧保留。r5七AI文件/ASR之外llm_config等价，r1live35/0不是新的r5providercall。
- 最终27manifest成员全SHA/bytes一致，60文档/收据文件中49文本无新增secret/signed/privateURL；1历史custom.base_url官方性unknown保持人工复核。原保护32/33，15保全copies正确/5源路径missing，realsettingsaca→d68 writer和原差异无直接证据，337TMP/time不支持越界写、exactbefore未找到，未恢复/回滚；current-root前后d68保持。保护旧baseline失败不改绿。

| 验收标准 | 结论 |
| --- | --- |
| 1 入口/启动/launcher/关联 | 实现、真实source/candidate/root及currentUserChoice通过；Explorer鼠标双击/全局installer关联未验。 |
| 2 原生JSON/任务快照/全文预算 | 正常连接/实际字幕/完整35及31/保存/异步通过，失败终态与cleanup1保留。 |
| 3 Nemotron/永久卸载 | 活路径清理和历史兼容/管理归属真实partial-retry及三语通过，未用删除用户真实模型作测试。 |
| 4 最新云ASR/协议 | 仅Qwen3.1 Filetrans、参数/恢复/缓存/术语通过；MAI2.1当前service无证据，明确pending。 |
| 5 全片准确率及守恒 | 完整范围、新ASR/整段校对/来源/普通词/时间/既有overlap及单一36交付有据；缺失第二声部/完整人工gold仍未解决。 |
| 6 最终binary/Setup/保护/交付 | r5日常/Setup/source/full-export/文档通过；历史settings1项drift、5旧source路径missing、真Explorer/global注册/cleanVM/源码完整性限制开放。 |

剩余不扩展为无关功能：timecode叠绘及dirtySave黑客户区截图不声称已修，既有font overflow/两factoryspy失败保留。计划保持active，未使用无证据“全修复”关闭。
