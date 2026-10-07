# 新模型卡片统一、版本动作与日常接入

## Goal
基于已验R3与用户两张截图，复用既有ModelCard统一VibeVoice/DiariZen卡；动作后紧凑版本选择、技术资料/许可章节修正；完整构建部署到核实的真实日常入口并针对性实测。

## Non-goals
不重设计工坊、不新增模型/全矩阵跑测、不公开发布/push/上传安装器，不修改GPL历史分界或掩盖7B资源/推理限制，不复制权重/cache/大量候选，不重置现有MOSS/FireRed/Qwen组合或自动开Diari，不强杀未保存实例。

## Acceptance criteria
- 两新卡直接共用MOSS/FireRed组件布局，无常驻版本下拉、许可横条/通栏操作；无虚构评分，常用宽度可见。
- Vibe下载/使用动作才弹版本选择；取消不写配置，download不切换，未安装明确下载，版本状态/路径/校验/卸载独立，无暗降级。
- 技术说明字段正确映射、1.5B/7B体积/条件/验证分别列，缺资料不留空章；许可原文/来源/Diari非商用限制保留，沿用首次确认。
- 入口/快捷方式/完整程序/稳定受管runtime核验，旧入口只有一可恢复备份；用户配置/模型/工程不动。
- 真日常入口正常GUI卡片/弹窗/取消/配置联动/重启验证；1.5B短素材实际worker/Studio/字幕导出，Diari开关相关边界；7B只签实测阶段。
- 新BuildID/固定源/入口与截图、实测/未执行、恢复方式交付，PROJECT_STATE/架构/计划更新与自有里程碑提交。

## Current state
完成本机日常接入。原根/两shortcut→完整新dist R2，Source66a4d9…84db/1391、EXEa8c594…64a43、Buildb77d1dd+/2026-10-07T08:16:08Z。固定17153输入不变/source-fixed指纹不变，单旧备份可恢复。actual root main72+restart50门、真实1.5B→Studio→2SRT及独立Diari开关通过，真实用户MOSS/local Fire/Qwen/设置保留。7B资源阻塞/推理未执行、声学真值/Mac/真实卸载重下未执行，公共许可仍开放。进入HEAD3f5f3c05和共享dirty保留；R3原件未改，R1失败原件不签收。

## Tasks
- [x] 保全进入范围，核验R3/日常/shortcut/runtime/运行实例。
- [x] 共用卡片、动作版本选择及状态/许可/技术资料修正。
- [x] 定向回归与源码正常窗口验证。
- [x] 固定完整构建、单备份、部署真实日常与稳定runtime。
- [x] 日常正常GUI/重启/1.5B短识别/Studio导出/Diari开关核验。
- [x] 准确交付、文档与计划归档。

## Verification strategy
临时工具/证据只在tmp/model-workshop-daily-20261007。并行子任务只在独立工作区写，主任务核对原SHA逐文件集成；模型/构建/正常GUI串行。先检查进程与dirty/saved状态，活动用户实例需正常保存退出。offscreen按文件测试，最终从原日常入口正常窗口与真实worker回执签收。正式模型定位/受管环境保持权重不复制，配置副本或可恢复事务测试，结束恢复原组合。

## Findings
R3当前ModelCard里新模型有独立special case重排，通栏version/license/actions；技术说明缺注册数据映射。实际入口/环境待核。

## Decisions
共用现有组件；Vibe始终单家族卡，操作期间选择版本，不以browse默认选择写入ASR配置。7B未验证与公开发行许可仍独立记录，不阻挡本机更新。

## Blockers
本机接入无剩余阻塞。7B资源与公开组合权利保留真实边界，未拿它们阻止本机更新；质量真值/Mac/真实删重下仍未执行。用户原实例已保存正常退出；测试自有实例均正常关闭，无强杀。

## Progress
- 初始化：读取规则/最新R3事实源与工坊关键源码，建立新计划。

- 代码里程碑：UI独立基线084964d7→502e92a7，data r2 30790867已逐SHA统一集成；ROOT新UI17/optional19/既有工坊17通过，data17通过；首次两次测试仅临时路径合同/父目录命令错误，修正harness后17通过。既有技术测试40过4失败保留，不以baseline代替正常窗口验收。
- 入口核验：两条实际StartMenu shortcut指根launcher→dist，用户PID96724已保存正常退出。实际user main/moss注册保留；四optional目录42固定SHA核验后稳定hardlink到ROOT/models，无物理权重复制。
- 环境里程碑：正式uv0.11.7回执/稳定Python3.12.13；Vibe1.5和Diari稳定Runtime短样本PASS，7B只一次resource BLOCKED/推理未执行；用户settings/model_root SHA保持、Diari真实用户首次许可回执仍缺且默认关闭。

- 正常quick_start源码UI 56门/8.359s/自然退出0/provider0，实际截图直接查看卡片/版本/技术字段。首轮审计容器直父假设FAIL、次轮技术面板topLevel假设超时均归审计器失误；实际改为既有action_controls祖先及ModalHost内容，原失败不覆盖，不当产品绿证据。自有改动patch按进入文件基线生成，未将1492行共享HEAD差异算成本轮。
- 固定构建边界开始；后续不修改固定source-stage输入。日常提升待build及完整backup确认。
- R1真实构建/全目录部署：源60ec0c…5098/1391、17153输入不变，EXEc13931…87f；根launcher/两shortcut原指向不变。旧程序17422文件逐SHA后同盘移动为releases/local-model-workshop-daily-20261007/previous-daily/2ByteASR，未复制权重、未强杀实例。R1正常根入口UI前54门通过，Qwen旧key仅属审计器失败，原失败保留。
- 短素材源码正常Home实际1.5B任务job1e3267d7…、worker50036、稳定受管3.12.13/固定权重revision，单原生流5块/session_complete/尾空块，3cue保存工程，MOSS未观察调用；degraded_success不签声学质量。自动SRT假设审计FAIL原件保留：Home工程交付有效，Studio才执行显式导出。
- 保留真实识别工程的正常Studio回放：source-export-r2 68门/exit0/实际确认窗/3份SRT通过；明确new_inference=false，不冒称又跑推理。前source-export异步确认窗harness失败原件保留。修正只等待真实成功Information框，错误框仍失败。
- R2构建边界：本次只修审计器，产品UI/data沿已验SHA不再变化；全新固定输入包含正常Home→Studio→显式字幕导出和根launcher实际GUI退出追踪。下一步R2真实日常入口重新短识别与重启，不以源码回放替代日常验收。
- 最终R2正常根main72/140.078s/GUI35444/job e816790e、1.5B44604/Fire37228/Qwen43852全当前调用；单原生流5块含尾空块完整，无MOSS主稿观察调用；3cue工程degraded保存，Studio真实按钮/Information确认与综合/S00两SRT各192B，SHA/文字/time回读完全等工程。入场Screenshot是准备层过渡，不冒充编辑页视觉证据。
- 同profile原根restart50/6.75s/GUI92628/exit0，版本/Home/工坊/组合/详情一致，无新推理；Diari独立开关保持主稿。原真实用户无hook2112/正常主窗关闭0，MOSS/local Fire/Qwen和settings/Qt主题键SHA保留，GUI首次同意未替用户写；正常bootstrap只更新install_root/renderer_asset_root/discovered_roots，用户存储/工程/模型选择保留。
- 外部真实用户第一次driver误找50px helper窗口，正常主窗未退出；准确owned98960/mainWindow WM_CLOSE退出0后新检查通过，未强杀。只读分析首版错误混用restart launcher94540与main35444，保留勘误，新V2准确main37008→35444 / restart94540→92628，不冒借PID。
- source-fixed同盘移动后66a4d9…84db/1391不变；BuildTruth1374raw/590compiled/7inputs/8assets errors0。52份/6.4MB targeted材料保留原SHA与绝对路径，并显式PNG迁移映射；无private配置/凭据/原视频/权重。ROOTREADME/PROJECT_STATE/packaging/VERIFICATION更新，旧17422单backup及默认只读恢复脚本交付，最后归档本计划。
- 最后按封存R3实际SOURCE_SNAPSHOT清单比较本次全部1391运行项：1385相同，修改4（工坊、build_release、studio_acceptance、unified_audit），新增2（技术helper、daily_audit）。差异范围仅本轮已核内容，不依赖GitHEAD/版本猜测，记录在交付r3-runtime-delta.json。
