# 打包 / 安装 / 运行环境架构

## 先读这段

这篇解释“怎样把开发中的程序交给另一台电脑使用”。程序、配套工具和识别模型不是同一件东西：安装包带什么、模型是否需要另下、更新是否保留设置，都要按具体版本说明。

本机更新成功，只证明这台电脑的日常入口接入了那次交付。公开安装包还要核对第三方使用条件与分发资料。现在可以选择模型的新下载目录，已有模型不会自动迁走。

下方是构建与环境的精确记录；其中较早构建指纹只代表当时版本，最新日常程序看[当前状态](../PROJECT_STATE.md)，操作方法从[文档首页](../README.md)找。

## 实现与历次调整

## 2026-10-11 本地资料第三轮清理

日常 dist、根 launcher、`releases/local-proofread-open-search-20261010`（含上一版 previous-daily）、`releases/0.6.5` 与 `releases/0.6.0` 保持原路径。其余 6 个旧日常交付只移走 `previous-daily/` 旧程序，README、证据和恢复脚本留原处（脚本已无程序可回退）。`build/` 全部、tmp 下 0.6.5 发布准备与 10 月 10 日各项检查目录移入 `archive/local-cleanup-20261011/_pending-delete`：证据按 SHA 去重 ZIP + SQLite 归档；QA 环境中下载的模型与运行环境、安装后的程序、候选 Setup/元件包（SHA 见 `packages.json`；`build-r9` 的 Setup 与发布附件同 SHA）不归档。tmp 中 `studio-workflow-20261004/moss-real-r1`、`visual-refresh-20261007/fixtures`、`isolated-tests`、`pytest-user-data`、`website-redesign-20261009` 保留原位。QA 隔离环境里被测试登记的 `local/Microsoft/Windows/Fonts` 字体被 Windows 占用，168 个字体文件与空文件夹留到注销后再删。同日删除，实测释放 246.6GB。索引与恢复见[归档说明](../../archive/local-cleanup-20261011/README.zh-CN.md)。

## 2026-10-10 本地资料第二轮清理

日常 dist、根 launcher、`releases/local-perf-daily-r4-20261010`（含上一版 previous-daily）与 `releases/0.6.0` 保持原路径。其余旧 releases 交付只删 `2ByteASR/`、`previous-daily/`、`superseded/` 完整程序和 `source-fixed/`（源码快照去掉 node_modules/tools/wheels 后归档）；README、证据和 Git 跟踪文件留原位，历史恢复脚本因此不再可用。10 月 8 日移入 `archive/local-cleanup-20261008/releases` 的旧候选整体处理：小文件与源码快照归档，0.2.6-test.3 / test.4 安装包、源码与第三方材料移到 `archive/local-cleanup-20261010/kept-releases`，其余中间候选安装包、完整程序和 macOS CI 产物删除（SHA 及是否在 GitHub 草稿上见该目录 `packages.json`）。tmp 证据由 SHA 去重 ZIP + SQLite 按原路径恢复；播放代理、构建目录、配置缓存、字体与已核对的模型副本不归档。`tmp/studio-workflow-20261004/moss-real-r1` 与 `tmp/visual-refresh-20261007/fixtures` 是脚本输入，保留原位。删除前先同盘移入待删目录，测试 junction 只删链接本身。索引与恢复见[归档说明](../../archive/local-cleanup-20261010/README.zh-CN.md)；资料恢复机制不是发布或用户数据格式协议。

## 2026-10-09 窗口、校对与前轮修订进入原日常入口

根`2ByteASR.exe`保持，原入口继续调用`dist/2ByteASR/2ByteASR.exe`。本轮新包从完整固定输入构建，包含窗口留边、当前工程AI校对、前轮封面/性能和紧凑重叠/交接规则。固定源码1a5aad52…493011e/1163，EXE4f67e8e2…7f239caf；1144原文件/601编译模块核对零差异。`releases/local-window-proofread-20261009/source-fixed`保存完整构建输入，不能用后来共享工作区变化代替该身份。

候选全目录先复制暂存并核对17,443文件；无运行中的日常EXE才同盘移动旧目录到`previous-daily/2ByteASR`并安装新完整目录，失败移动会恢复旧目录。旧17,426文件与原launcher逐SHA核对，用户工程/模型/配置不迁移。恢复脚本默认只读，显式-Restore且日常GUI关闭才交换目录。原根入口验收经bridge等待EARLY_INSTANCE_OWNER实际GUI自然退出；本机更新不等于网上安装包发布。证据见[交付说明](../../releases/local-window-proofread-20261009/README.zh-CN.md)。

## 2026-10-08 模型下载目录设置

本机日常完整包已由固定1130输入构建提升；source8149fb8c…728fec、EXEb907db7e…4e2da，17416文件。原入口不变、前版同盘保留；提升后BuildTruth与原根实际GUI24门/exit0通过。相同构建环境的Python许可证按build_release.py规则补齐，运行指纹保持。见[交付与恢复](../../releases/local-user-feedback-20261008/README.zh-CN.md)。

应用设置→存储与缓存增加模型下载目录文本与浏览入口。save_model_download_root要求绝对路径、实际写探针和无占用任务后复用set_model_root；沿用runtime_paths.json v1的model_root/discovered_model_roots，没有新schema或搬迁协议。新模型与`.downloads`均沿当前根；既有PowerShell/QProcess环境传入MODEL_ROOT_ENV。保存后刷新工坊发现，重启读取持久根；发现列表合并历史明确根，旧自定义目录中的现有权重继续可用，不自动复制或删除。无效路径/活动任务保持原配置，取消走既有Save/Discard/Cancel。

## 2026-10-08 当前日常交付移除两家族

原根launcher/shortcut继续指向完整dist，当前固定源f9dc601a…f01a/1125、EXEe4d79e9b…48c3/17405文件，0.5.0 / local-remove-optional-models-20261008 / c4096067 dirty。build_identity、build_release与spec共用精确退役输入排除策略；两家族worker/vendor/requirements/prepare及专属PYZ模块缺席，旧许可证材料保留并加入CURRENT_STATUS。旧Vibe/Diari runtime role退役，模型登记四key删除，直接准备/下载接口拒绝。正式模型、明确QA硬链接与专属env清理，共享Python/cache/其他模型不动。完整程序同盘移动提升，原visual-refresh r6单份恢复树保留，不复制权重，不混旧资源；真实原根main/restart正常退出且配置保持。首R1验证动作错误、最终R2新固定输入与失败留存见[交付](../../releases/local-remove-optional-models-20261008/README.zh-CN.md)。下方历史交付/可选集成状态不代表当前模型可用性。

## 2026-10-08 本地交付资料归档

日常 dist、根 launcher、local-visual-refresh-20261007 与 local-model-workshop-daily-20261007 两份直接交付及恢复树保持原路径。其余旧 releases 目录/大文件同盘移入 `archive/local-cleanup-20261008/releases`，逐文件大小/mtime核对；原路径映射和恢复步骤见[归档索引](../../archive/local-cleanup-20261008/README.zh-CN.md)。Git跟踪的README/证据部分留原位置，历史条目中的EXE或source-fixed路径可能已冷存放，应先恢复原目录再执行依赖相对层级的旧恢复脚本。临时原件由SHA去重ZIP+SQLite按原路径恢复，生成的环境/缓存及正式模型的已核对临时副本不重复归档；用户数据、当前运行环境及已归档许可证材料保持。资料恢复机制不是新的发布或用户数据格式协议。

## 2026-10-07 模型工坊本机日常接入

原根C#launcher和两条StartMenu shortcut不变，日常实际dist/2ByteASR完整树由固定R2提升；原旧树单份同盘移动到releases/local-model-workshop-daily-20261007/previous-daily/2ByteASR，不合并旧DLL/worker/resources、不复制权重/cache。BuildID P9A-R7 2026-10-07 08:16:08 UTC gitb77d1dd+，Source66a4d9…84db/1391，固定source-fixed与17153项manifest配对，BuildTruth1374raw/590compiled/7inputs/8assets errors0。后续README/验收材料在交付外层，固定输入内保留当时状态。恢复脚本默认read-only，显式-Restore且无GUI时两次原生Move-Item，失败还原新程序，不触用户配置或模型。

ModelCard直接共用旧MOSS/FireRed组件；Vibe仅单家族key，ModelVersionDialog动作期间选择1.5B/7B，取消不写配置，下载不改主稿，安装/权重/检查/卸载/实际backend各用variant key。技术资料由optional_model_details映射现有technical profile，版本条件和分层许可列入技术页，无虚构性能条、空章或新反复许可弹窗。Diari独立speaker_source，与主稿相互独立，首次权重许可确认原机制继续。

optional Runtime通过正式pinned uv0.11.7/受管Python3.12.13和hash锁准备在LOCALAPPDATA/2ByteASR/runtimes/vibevoice或diarizen，保留既有有效main/MOSS注册；固定pyannote fork位于稳定Diari env/fixed-source。ROOT/models四optional目录42清单成员完整核SHA后逐文件hardlink，源临时目录清理不影响硬链接成员。冻结实际worker脚本位于日常bundle/workers，解释器/stdlib/weights不引用临时测试env、旧候选env或源码worker。7B权重完整与就绪BLOCKED分别记录，不能用小版receipt换7B状态。

原根实际无hook用户启动使用原MOSS/local Fire/Qwen；bootstrap只将install_root/renderer_asset_root及发现列表同步到新稳定日常程序，用户models/project/storage选择保留。隔离profile同一原根的main72和restart50门与当前PID/job绑定，真实小版识别及Studio显式SRT回读通过；重启不算新推理。日常升级只为本机使用，原R3/Setup/封存许可不重写，Remotion和其他公开组合权利未清，不声称发行许可已解决。


## 2026-10-07 R3 最终交付与独立运行边界

唯一新onedir入口releases/local-unified-candidate-20261007-r3/2ByteASR/2ByteASR.exe，BuildID P9A-R7 2026-10-07 05:31:13 UTC git152e712+；运行源17e367…f680/1389、完整输入17149，与同源源码ZIP4ca08…3b48a和canonical增补4ab39…b3d5e实物配对。构建输入开始后冻结不变，后续验收文档/证据在交付外层新增，不假称重新编入源码ZIP。50路径本轮显式差异和2729进入非本轮文件独立记录，未把全部共享dirty提交为本轮。

独立profile正式准备四角色managed底层解释器/stdlib并逐SHA定位模型，默认不包Diari权重；正常冻结GUI运行期间外置源码副本原路径缺席，18628完整文件恢复不变。实际source比较产生80pyc与Git index元数据变化单列，不伪称完整副本从prepare起没有生成文件。识别当前worker命令/基座不引用源码ROOT、旧dist或其他候选env；取消补充桥接走固定源，结论范围明确。866验收文件不包含原视频/权重/private profile/凭据，原指针保留另加相对索引。

Remotion实物19包/锁/自动安装/模板/原生/源码材料审计只签内容身份：请求豁免拒绝、精确原生材料及组合权利未解决。旧材料不删除，新最小非Remotion证明不能签全候选许可已清。日常/Setup/旧A/B/C均保持，不发布Release或推送；最新分项结论见新README。

## 2026-10-06 可选模型环境与交付边界

DiariZen/VibeVoice各有独立Py3.12环境及哈希锁；DiariZen从固定官方pyannote fork构建。显式准备脚本沿现有续传/SHA/原子下载器，GUI不升级主环境。冻结包附fixed source、完整分层许可及pyd隔离worker入口；权重默认不入包。回执绑定revision、worker/环境锁和模型元数据；7B的真实资源阻塞独立于小版通过状态。Windows本机实测与Mac未验证分列。

新候选完整入口为`releases/local-optional-models-20261007/2ByteASR/2ByteASR.exe`；Source7966a7bf…/1386、EXE490d53b7…080cec。固定内部A在`tmp/optional-models-20261006/build-final-r3/source`；B实际配对源码/材料ZIP已解包16891文件核对，固定源码文档保留构建时状态，后续验证见候选目录BUILD_VALIDATION.md；C从最新快照按既有r2理由独立增量选2885文件，不作为永久2431路径白名单，也不能替代B。所有固定MIT上游文件（含被通用models/.wav规则忽略的源码/公开样例）显式纳入指纹与包，新增集成测试防止漏入；权重不在默认包/源码包。

新包运行前后BuildTruth1369raw/586compiled/7inputs/8assets errors0；源码、完整源码输入与真实EXE身份互配，不混旧DLL。标准构建两次拒绝并行工作区变动，保留失败快照；最终从已验证材料与最新固定完整源码执行原spec/PyInstaller完整构建，输入清单/恢复脚本可追溯，不伪称首次标准流程成功。旧日常、封存Setup/test.4/r2/A/B/C、用户模型和实际配置不覆盖；现存旧Setup/B/C按原清单SHA只读复核。DiariZen的正式组合许可及既有原生输入对应源码缺口保持开放；提示、MIT代码或独立进程不抹去权重条款。无本轮Setup/Mac/远端Release。

## 2026-10-06 MOSS 整段上下文独立本地候选

完整新入口为 `releases/local-moss-full-context-20261006/2ByteASR-final/2ByteASR.exe`，当前根启动器/dist日常保留，不能把独立候选冒称日常已更新。固定源码与完整payload同盘移入该目录，不混旧DLL或仅覆盖worker。0.5.0/local-moss-full-context-20261006，Source 1e652727…4269d/1101，EXE8e29cfb6…a9db1；初次BuildTruth1084raw/583compiled/7inputs/8assets errors0。源码、bundle根及workers目录的 `moss_worker.py` SHA均B2F220BA…54AC，真实冻结调用路径还由推理报告确认。

最终1e652727…源码的完整标准 `build_release.py` 流程成功，无手工续行；114项回归和最终EXE的冷推理、缓存重用、正常窗口、前后BuildTruth均已核验。下段113项与手工续行仅描述保留的中间候选，不是最终产物。

标准快照两次因其他并行工作改变输入被拒绝，原日志保留。固定副本的11项任务文件逐SHA相同，pipeline差异为其他optional-model分支，10个MOSS函数AST相同；固定/二级源码指纹一致，113项回归绑定同一固定输入。嵌套标准流程因已有generated licenses/python目录停止后，保留同环境许可和目录，从已一致的完整源码续行相同spec/PyInstaller flags，未修改产品构建脚本。封存源码无原Git历史，因此构建metadata诚实记git_sha=unknown/dirty=true；原快照git1c3d302a…与恢复原因另在fixed-source-manifest保留，不伪造commit身份。

本轮无Setup、Release或远端发布。真实素材与正常窗口验证进度和最终签收以[交付](../../releases/local-moss-full-context-20261006/README.zh-CN.md)与[计划](../exec-plans/completed/2026-10-06-moss-full-context.md)为准；旧日常仍承接下面既有签收。

## 2026-10-06 真实修复完整候选提升日常

用户授权后，新候选全树逐SHA及当前构建源核对→fresh确认daily和候选无活动消费者→旧完整daily同盘保全→新完整候选从release同盘移入dist。根稳定launcher不变；当前EXE3eb60e…/Source746f2a…/1093沿用已签收channel/git，不重建、不混DLL、不复制另一新整包。release固定source/evidence保持，旧17374文件/1948009658B逐SHA保全，指定87ba与用户r4会话保持。

真实根224388→dist GUI112552父image/创建时刻及两自然exit0，正常UI195/provider0通过且宽窄原图已查看；运行后17373文件/1950400255B逐SHA零增删改，BuildTruth1076raw/577compiled/7inputs/8assets errors0。8项用户原件SHA/mtime保持，RuntimePaths未改、无Setup/发布或新ASR/API/编码。前轮真实清理、名称、整片及UV未执行/主题整窗抓图/短片码率等边界沿用，不能靠路径提升增加验证结论。[日常签收/整包回退](../../releases/local-daily-real-repair-20261006/README.zh-CN.md)、[完成计划](../exec-plans/completed/2026-10-06-daily-real-repair-promotion.md)。下方独立候选未提升陈述属于之前阶段。

## 2026-10-06 真实维护与唯一最终候选边界

应用专用 uv 缓存手动维护用固定 uv 官方 `cache clean`，空闲自动用 `cache prune --ci`；均不 force、不手工删 blob，不扩展到全局缓存。安装事务 OS 锁、活动安装检查、链接证明及固定解释器离线健康约束共同生效。真实4.81GiB工具范围尚未取得单独确认，本轮未执行；小型隔离官方流程通过不替代真实范围清理。

开发维护只在明确项目根生成只读计划；完整包按 PE、source／channel／PythonDLL／Qt 身份及逐叶 fresh 核查，保留个人配置契约、源码、模型、强工程资产与明确恢复依赖。用户批准35份载荷后实际删除69,361,675,067逻辑B，并保留小型追溯索引；日常 dist、指定87ba回退、正在使用的r4保持。四根 after 盘点非原子且 tmp 有读取错误／链接跳过，不能代表296GB整根完整统计；整卷free差值不作独占物理释放。

独立最终完整程序与固定源码在 `releases/local-real-storage-glossary-toolbar-20261006/`；EXE3eb60e…、Source746f2a…／1093、构建git4d9a15bb…、dirty=true。前后BuildTruth1076raw／577compiled／7inputs／8assets errors0；17,373文件／1,950,400,255 B运行前后全树逐SHA无新增／删改。旧e6为被替代对象，保留证据和两个源码差异且证明固定输入仅这两产品文件变动＋一个新测试，随后回收本轮自有旧完整副本及work；不能用旧回执的同名入口路径冒充新身份。当前日常未提升，无Setup或发布。

真实模型175文件总15,131,368,427B与大项元数据／小项SHA保持，Main／MOSS最小offline导入成功；不代表完整推理健康，已登记FireRedLLM11B非PE、Nemotron缺解释器均未运行或修复。[实际交付／身份／限制](../../releases/local-real-storage-glossary-toolbar-20261006/README.zh-CN.md)、[完成计划](../exec-plans/completed/2026-10-06-real-storage-glossary-toolbar-repair.md)。下方同日 uv 仅 prune 及旧候选存续说明属于此前阶段。

## 2026-10-06 模型与下载存储边界

模型工坊明确永久删除实际归属文件，不再把权重长期移入内部bin；外部默认仅解除关联，外部永久删除另确认，模型共享权重／硬链接／正在准备任务与未知文件保护。历史回收与明确receipt残片单独列出，部分失败保持可重试。unused运行环境独立确认：当前registry、完整清单、健康替代环境及OS进程核验，基底／共享环境不随权重偷偷删除。

uv缓存保持应用专属 `runtimes/download-cache`，固定bootstrap版本使用官方 `cache prune --ci`，不force、不手工删除内部blob、不接触全局缓存。先核链接和离线健康，安装事务OS锁与成功marker控制空闲维护；paused下载保留14天。状态receipt为有界单文件。开发维护仅明确project-root默认只读，scope下钻及derived声明不能绕过运行完整包／当前引用／源码／工程保护；归档逐SHA后才删源，逻辑字节和卷free变化分列。

本轮只构建独立完整候选，日常／根launcher与旧包保持。源指纹及配套Build Truth明确验证包含新增模块，未生成Setup或远端发布。

本轮最终独立入口、实际正常GUI和源码／冻结验证范围见[交付说明](../../releases/local-storage-model-completion-input-20261006/README.zh-CN.md)及[完成计划](../exec-plans/completed/2026-10-06-storage-model-completion-input.md)。分发17360文件运行后逐SHA保持；此前日常和r4作为独立身份保留。

## 2026-10-06 两轮候选完整提升至日常

根稳定launcher保持53772f41…c525，实际正常接力到完整dist/2ByteASR。完成页/目标码率候选9b280f95…与本轮识别候选3100be73…封存源码对比确认前轮17关键文件及5共享方法字节保持，当前1047输入完全匹配后者；本次未改产品/混合DLL/重建不必要的二进制。日常版本0.5.0/local-recognition-correctness-20261006、EXE7f22a024…208d；Build Truth1030raw/546compiled/7inputs/8assets errors0。最终正常root识别117/完成1382/取消重试263门，parent PID和确切image绑定、launcher/GUI自然0，provider0。完整159.4s目标10000实测10327.760753kbps，与前候选成片SHA一致。

提升采用owned ready整包SHA核对→无活动用户会话→旧whole onedir保全→新whole onedir移动；旧17361文件/1952634916bytes保全到releases/local-daily-integration-20261006/previous-daily/2ByteASR，新17325文件/1947793987bytes在root运行后全树保持。原件25/launcher SHA保持；没有Setup/注册表/远端发布或新推理。既有Grok4.7/听审/物理IME/DPI/GPU/并行/stream-copy限制继续保留。见[日常签收/回退](../../releases/local-daily-integration-20261006/README.zh-CN.md)。

## 2026-10-05 当前完成页对称平衡日常整包

0.5.0/local-completion-symmetry-20261005，SourceSHA `99cbef662fc3405e80eecef94497006c5070cf8253e8a57646eb7ab218720c34` /1027、日常EXE `f359c940b48cec5c58dea3a44a61e023dd40ad2b85671def4472aee7265e4e73`。source/候选/实际root普通及额外倍率六组各1225门，28行为回归通过；完整主体而非旧主卡center验收，按钮272×50/864/24与主次64、三语矩形精确稳定。实际root父PID/image确认自有GUI与launcher均自然0、provider0；两BuildTruth 1010原文件/532模块/7构建输入/8资源 errors0、17305候选/daily全树SHA一致、旧17305整包完整保全。

5586本轮基线5584保持/2预期产品更新/诊断append0，全部用户原件与登录保持。产品覆盖ZIP1027成员CRC/逐SHA及封存源保持通过，完整依赖复建采用保留的完整source ZIP；此覆盖包不是独立完整依赖分发。audit仅after_step等待起算修正，不把前轮收起异常当因果定位；无新ASR/API/外部图审、Setup或远端发布。agy审美skill保持已移除而非本轮再删除，普通CLI/provider保持。见[本轮交付与回退](../../releases/local-completion-symmetry-20261005/README.zh-CN.md)。


## 2026-10-05 当前完成页版式日常整包

0.5.0/local-completion-layout-20261005，SourceSHA `4cb705226ca9d31d3bc303cb753cf331d20fbc45a2bdb08f42d2e5e4cc6e5e48` /1027，日常EXE `7247493fcacd4a650a286f3cf3c1baa955197713eaf8424b55a4f3c7e31d397c`。独立封存build-r1→候选普通/放大各1119→整包保全旧daily→整体提升→实际root普通/放大各1119，自有GUI父PID/image/自然exit0均核对，启动器单独exit0不代替GUI。候选/日常Build Truth 1010原文件/532模块/7构建输入/8资源 errors0，17305文件全相对路径/bytes/SHA一致，旧17305文件previous-daily完整保全。5586本轮新保护基线严格无append或用户数据变化，仅2预期产品更新。

产品源码覆盖ZIP1027成员CRC/逐SHA及封存源保持通过；完整复建复用已保全上轮完整source依赖ZIP，覆盖包不冒充独立完整分发。无新ASR/API/外部图审/Setup/远端发布；只改完成页，普通Provider/CLI不卸载。见[本轮交付与回退](../../releases/local-completion-layout-20261005/README.zh-CN.md)。


## 2026-10-05 完成页修订与最终 r2 日常整包

0.5.0/local-completion-status-20261005，SourceSHA6db8c2bb3968e52571116ca85b6c62d97f22c56228e1a59e88205209fa5dd36c/1027，日常EXE4d762ec19bdc904cfc7489760ddbab8582cc341c75cf714b83bf01dbf65cb943。独立封存source→PyInstaller整包→候选真实Qt→whole-tree比对→保全旧整包→完整提升→实际根launcher与准确GUI接力，自有child父PID/image/OSexit必须核对；根启动器0不能代替GUI自然退出。源码与候选、实际根普通DPR1.75/额外DPR2.625均371门通过，最终root+GUI均0且Source/EXE身份一致。

候选及SEALEDsource验证daily BuildTruth1010 raw/532 compiled/7 build inputs/8 assets零差异；17305文件/1945975515bytes候选→daily全相对路径/bytes/SHA一致。旧17350文件完整previous-daily与r1中间17305文件分别保全逐SHA，不混合DLL。构建时git f77e6d02/dirty=true，完整sourceSHA固定实际dirty代码，后续文档提交不代替该封存身份。原用户数据、launcher及配置保护，前期startup-trace只追加诊断221行/原前缀保持，严格originals_unchanged=false单列；后续所有审计显式tmp trace。未修改Setup、注册表关联或远端发布。见[交付](../../releases/local-completion-status-20261005/README.zh-CN.md)与[完成计划](../exec-plans/completed/2026-10-04-completion-status-search.md)。


2026-10-04 最新日常续验：当前完整onedir为0.5.0/local-completion-current-20261004，SourceSHA a583d48f…b6c615、EXE a5dc9e8d…c4628。不可变build-r1的1004输入/987原文件/519编译模块及真实worker来源BuildTruth零差异；先验候选DPR2.625，整体换入dist/2ByteASR，完整旧包保存在releases/local-completion-current-20261004/previous-daily/2ByteASR，不混复制单模块。根启动器不改，真实rootPID56088→GUI17204双exit0，当前35cue终态/宽窄/状态/生产操作原生验收通过；独立两处校对副本另由root39344→GUI45756双exit0验证五SRT。新日常词库输入/编辑/保存与新进程恢复通过，无新ASR或额外模型调用。用户数据/凭据保持，未重建Setup或发布远端；UI/core已有dirty依赖不整体暂存，本轮精确增量和不可变源另保全。[当前交付](../../releases/local-completion-current-20261004/README.zh-CN.md)


2026-10-04 完成页居中日常补充：不可变build-r1冻结0.5.0/local-completion-centered-20261004，SourceSHAd4e3b6b5…f508、EXE337030dc…ad83。BuildTruth1002输入/985原文件/518编译模块零差异，冻结正常/放大原生完成页各51项通过后全包换入dist/2ByteASR；上一完整日常另保留releases/local-completion-centered-20261004/previous-daily/2ByteASR，前一交付及其备份不覆盖。根启动器保持原SHA，实际根与准确daily GUIexit0、51项通过、宽窄中心delta0。只回放保全真实任务终态，不调用ASR/模型；没有重建Setup或发布远端。[交付与回退](../../releases/local-completion-centered-20261004/README.zh-CN.md)


2026-10-04 完成页/真实规范词修复：当前工作区不可变build-r3冻结为0.5.0/local-completion-valorant-20261004，SourceSHA0b242a9f698f1258331b9e492811471731ec1decf0e9de51b50d16d02782b771，EXEf78e4474…5ece。985原文件/518编译模块及真实worker文件与source一致；未启动新ASR worker。候选正常/放大原生完成页、词库两进程恢复、真实回复Studio回放通过后整体复制换入dist/2ByteASR，旧整包保留releases/local-completion-valorant-20261004/previous-daily/2ByteASR。根C#启动器不重建，实际root与daily GUI各exit0、同SourceSHA；完整已实测模型回复在冻结与根入口离线回放，不追加API。build-r1源在并行准备中变化而中止，r2因最终省略视觉修正主动终止，均保留；未生成Setup/发布远端。见[本地交付](../../releases/local-completion-valorant-20261004/README.zh-CN.md)。


2026-10-03安装包远端分发：本地验收文件不重建，原private/draft/prerelease401637986新增Windows日期修复名（981d62c8…cdf1ea/1,004,739,914bytes）、Mac原DMG名（2c3d8a19…3aeaf/520,628,566bytes）和独立校验表；避免clobber旧Windows同名附件，原5附件完整保持。正文首表指向新安装包，旧源码ZIP和旧SHA256SUMS保持原配对边界，不自动成为新二进制对应源码。GitHub服务端digest/size与小型校验表实际下载通过；main仅README追加e17d415d，skip ci，无工作流派发或可见性变化。实际远端分发与“公开发布”分别记录，当前仍为原私有草稿。见[完成计划](../exec-plans/completed/2026-10-03-setup-release-readme.md)。

2026-10-03安装包链：Windows按已验日常清单复制17,067准确载荷，不将后生webpack/pyc缓存收入Setup；实际AUDIT隔离安装/36项GUI/BuildTruth及卸载通过。Mac准确私有源10e26156新增真实UDZO DMG，只读挂载后ditto到隔离Unicode安装目录，逐18,739条内容/权限/链接/身份/签名回读并finally正常卸载；安装副本36项空工程GUI通过。同一built.app的ZIP解压搬移副本独立验证CPU/Home/Studio/重启/导出；不把该入口写成DMG安装目录执行。DMG、空工程、搬移启动和请求CPU主流程均为最终强制门，实际CI37109978524全部通过。只上传DMG与浅层诊断，不回退上传应用ZIP；workflow/collector硬限600MiB/1天，实际135选入文件541,260,253bytes，两官方ZIP/137成员CRC/SHA及最终DMG通过。完整私有源bundle与传输/失败证据本地保全，日常/用户数据/预算/远端发布保持。[完成计划](../exec-plans/completed/2026-10-03-blank-project-windows-macos-setup.md)

2026-10-03 空工程修复日常包：dist/2ByteASR 已提升为0.5.0/local-blank-project-fix-20261003，EXE SHAac814b9e…4b5ff，SourceSHA75f9d61c…42e73。根EXE/BAT路径不改；根启动器实际子进程36项GUI/正常exit0通过。17,067固定载荷文件提升前后全SHA相同，Build Truth981/964/502/7及8资源零差异；不可变身份标准文件为2byteasr_build.json。上一日常完整目录保存在releases/0.5.0-blank-project-fix-20261003/previous-daily/2ByteASR，不改用户数据。旧Setup仍是其原配对版本，本轮未更新安装包。见[交付与回退](../../releases/0.5.0-blank-project-fix-20261003/README.zh-CN.md)。

2026-10-02 日常入口与清理：用户明确授权后，已验工程36修复载荷整体提升到 dist/2ByteASR（0.5.0/local-project36-repair-20261002，EXE SHA6f649ff1…d659，SourceSHA41a637d6…ba79d）。根C#启动器及BAT不重建，两个开始菜单链接均指向根启动器；临时安装的三个过期卸载登记先导出再清除。17,260文件提升前后/旧目录清理后全SHA一致，Build Truth零差异；根入口清理前后各17项真实GUI检查通过。原dist/tmp旧路径的有用材料统一进入[本地归档](../../releases/local-archives/2026-10-02-dist-tmp/README.zh-CN.md)，原路径索引/内容SHA/恢复工具及外部发行依赖清单齐全；旧安装通用依赖、测试缓存及可丢弃VM删除。完整旧日常包和原VM备份直接保留，被Windows字体缓存占用的少量残留移动归档。下方历史tmp/dist路径按此次清单查询恢复，历史日期的版本和验收结论不改写成当前默认身份。现有Setup和用户数据契约不变。

2026-09-30 本地化交付覆盖前述日常版本：根 `2ByteASR.exe` 启动器仍委派 `dist/2ByteASR/2ByteASR.exe`，新包test.2/channel `i18n-20260930`、SourceSHA `29936054d3d38d80b8f6ce8e36ebc34174acbd8b3a8d9a54a27de6396f54a799`。继续使用现有 PyInstaller spec 与工厂设置，包含 Qt qtbase 英/日/简中资源；无新的翻译加载通路。Setup在 `releases/i18n-20260930`，实际AUDIT模式安装到tmp中文路径，16950载荷文件逐SHA一致；候选、日常启动器子进程、安装EXE均90＋2检查通过，Build Truth零差异。六图/verification.json提供同包证据。旧日常备份在 `dist/previous-i18n-20260930/2ByteASR`，未覆盖用户配置或已有安装。此为本地验证产物，不代表公开发布、签名或干净VM验收。 构建完成后另一项并行工作修改了 Qt 裁剪 spec；最终复核的应用原文件与484编译模块仍零差异，仅当前构建清单不同。本包构建时 spec 原件及 SHA 已留存于 releases/i18n-20260930/2byteasr_main.build.spec 与 build-input-snapshot.json，使用该快照重算源码指纹仍为29936054…f54a799；未改动或回滚并行修改。

2026-09-29 数据根纠偏：源码与冻结版settings统一遵循RuntimePaths.user_data_root；Studio配置/索引也遵循相同用户根。模型目录优先选必需文件非空的候选，登记损坏/失联不自动覆盖为空目录；写登记使用原子替换。QSettings测试替身按TEST_ROOT重绑定且保留原类型，演示窗口显式标记隔离。独立data-roots-local-20260929-r3已打包并做只读根检查，尚未提升日常或制作新Setup；test.2附件保持原SHA。

2026-09-29发布准备保留PyInstaller+冻结Inno方案。`scripts/build_release.py --output <新的tmp目录>`从当前工作区建立全文件SHA快照及独立work/payload，保留80个校验wheels，排除个人设置/工程/模型；spec随包保留licenses。`check_release_payload.py`检查实际载荷，`build_frozen_setup.ps1`只接受指定载荷及新输出。最终test.2 Setup位于`releases/0.2.6-test.2/`，SHA `9c64952be8f0540786c3919d82ac63a246ab08630f4e2dfa733366ba43c857b6`；日常入口和旧dist保持不变。冻结GUI及外部worker的启动追踪改写user_data_root/logs；managed uv约束参数相对于固定cwd传递；FunASR worker在Windows以Python Unicode IO读SentencePiece protobuf。这3项只处理实证安装阻断，没有修改模型/工程契约。完整14826输入manifest和SenseVoice worker补充SHA弥补历史SourceSHA漏项，不能仅凭历史SourceSHA区分r4/r5。宿主实际安装、升级卸载、核心GUI、SenseVoice/MOSS冷准备已验；用户确认干净VM未验，普通只读安装树全流程仍未验。第三方对应源码/Remotion分发条件和渠道仍阻断对外发布，不触发旧源码式tag/CI流程。详见[活动计划](../exec-plans/active/2026-09-29-windows-release-preparation.md)。

2026-09-28 MOSS/QWE/分页包已提升`dist/2ByteASR`，根启动器实际子进程PID120760完成62项验收。SourceSHA `070075948ca91ee37492683c66297c63a23564a422c1a41d2ace7a570894619f`、EXE SHA `332ec033df7872f9edc87102d8ed4c128713bbfe1c90e4dead9df2da6d173589`，906输入/895原文件/473编译模块/7主题资源Build Truth零差异，构建Git99ce499/dirty。旧包完整保留于`dist/previous-moss-cue-paging-20260928/2ByteASR`，根启动器与Setup未改。新`verify_moss_cue_paging.py`等待根启动器的实际子进程回执，不以启动器提前退出充当通过。最终EXE其它防回退37/28/29/20项通过。源码发布卫生仍有既有诊断WAV/旧审计绝对路径两条问题，不宣称全仓库检查全绿。见[完成计划](../exec-plans/completed/2026-09-28-moss-cue-edit-paging.md)。

2026-09-29 cue/affix/checks包已提升`dist/2ByteASR`，根启动器SHA E7160C12…9708664未变、实际子进程PID128084路径和Build Identity已确认。SourceSHA `4410a3909ffbeec705c80294190bd714efa1ec6da588e1d7648199e9ed7629de`、EXE SHA `0dc701baf6b2e034f3e1b02305cec1a6cf4c019debe788da7a2d5481934e54f0`；Git c06aa34/dirty（原未提交工作保留），910输入/899原文件/476编译模块/7主题资源零差异。候选55、日常55及重启10、交叉37/28/29/20门通过。旧包完整在`dist/previous-cue-affix-checks-20260929/2ByteASR`；Setup未更新。旧multisource/config runner因启动器先退出而提前读取结果exit1，tmp wrapper等待真实子进程receipt并保留原退出码，不把启动器或早退错误当作产品结论。详见[完成计划](../exec-plans/completed/2026-09-29-cue-target-affix-checks.md)。

2026-09-28 通用片段/说话人展示名包现已提升`dist/2ByteASR`，根启动器未改且实际子进程路径已验证。SourceSHA `10160b2d9c5f8777b06668cb4d1877e13ad2f3a79774c1ec99ab35fe0a218edb`，EXE SHA `a50ed96c0c1ada177a46129c33941e9f5b8529aaf50c05a2434a8434149c1027`，903输入/892原文件/472编译模块/7主题资源Build Truth零差异。旧日常目录完整保留于`dist/previous-universal-20260928/2ByteASR`；Setup仍旧版。正常日常入口隔离GUI28/37/29/20/4项分组通过（非独立总覆盖数），目标EXE音频进程1x/2x回采有效。启动器先退出、子进程继续运行，验收必须等待子进程结果，旧runner过早读JSON的返回1在wrapper回执中保留；不得把启动器退出当作GUI验收结束。证据见[活动计划](../exec-plans/active/2026-09-28-universal-tracks-speaker-quality.md)。

2026-09-28 配置/音频保真最终包已提升`dist/2ByteASR`，根`2ByteASR.exe`正常创建该目录真实子进程（启动器自身会先退出，验收等待子进程退出）。SourceSHA `19816ec77e27a5c3462e979b39287b5f6e024a18b5b44d760cea6c3780d4120f`，EXE SHA `2ea747fa0ce6fc2326f630efd1f38825fb38e4ec9b885990fa06942d1f85b715`，900输入/889原文件/471编译模块/7主题资源Build Truth零差异。原日常包完整保存在`tmp/config-audio-fidelity/previous-daily-20260928`。`verify_config_audio_fidelity.py`经正常quick_start/EXE入口、独立Windows desktop和配置/工程副本验收；本地编译`capture_process_loopback.cpp`只捕获目标音频PID子树，不设置设备/静音/音量。此次更新日常onedir，未重做Setup安装包。

2026-09-25 持续动效/自救独立候选：仍用标准spec和完整renderer资源，冻结新增caption_living_motion/design_recovery模块；Build Truth检查846输入/447编译模块/835原文件无差异。最终EXE内三条本地HTTP故障恢复路径已完成真实Studio采用、保存重开与生产导出；脚本为verify_living_caption_entry.py，调用来源明确为local-caption-fixture。真实DeepSeek的一次新生成和本地故障验收分列，主题档案与6秒/1.5秒样片随独立交付目录，不写用户配置或日常包。详情见本轮完成计划。

2026-09-23 发布阻断候选：仅启动已有本地 Chromium，系统 Chrome 字体参考可缺省，缺所有浏览器明确失败、不自动下载。`resource-boundary.mjs` 纳入 Build Truth。此轮以独立 distpath/workpath/metadata 构建，禁止覆盖日常包/根启动器；固定 `release-blockers` 进程内场景要求 cwd/tmp 工程与隔离配置，不执行任意脚本。候选身份及源码/自动化/冻结/真实桌面四类门见 [修复计划](../exec-plans/active/2026-09-23-release-blocker-fixes.md)。

已构建 `dist/release-blockers-20260923 candidate/2ByteASR`（0.2.5/3b4cc68，SourceSHA bffe036b…991db6a，EXE c9a17ee8…12f0a13）。787输入/776原文件/412编译模块零差异，EXE内15门离屏通过；含空格目录的候选自带渲染工具链实际导出通过。真实桌面与系统Chrome特殊隔离profile复核开放，未提升日常包。

2026-09-23 工坊/播放头/提醒包已按用户“换到日常入口吧”提升至日常 `dist/2ByteASR`：0.2.5 / bc9b98a，保留原构建 channel=workshop-playhead-20260923，独立目录 `dist/workshop-playhead-20260923/2ByteASR` 仍保留。SourceSHA14974506…9ff97；EXE13,192,338 bytes/SHA7fff6357…a9e77b4；780输入、769原文件、409编译模块、1spec、4主题资源安装后 Build Truth 无差异。16,463 文件暂存副本逐项 SHA256 一致后整体换入，旧 0.2.4 整体保留到 `dist/before-workshop-playhead-20260923-2ba8ea4/2ByteASR`；根启动器 SHA e7160c12…8664 不变。原根入口正常启动后，实际子程序身份、42项UI检查、6秒成片完整解码及一次完成提醒通过，压制0.829秒；本轮测试配置/工程均隔离至tmp，所有测试子进程自然退出。证据随独立包外层 `evidence/daily-root` 保留。完整onedir不得拆分。见[完成计划](../exec-plans/completed/2026-09-23-workshop-playhead-completion.md)。

2026-09-22 日常提升：用户明确要求“改好后接入到日常入口”，0.2.4/2ba8ea4在独立目录构建并验证后整体换入 `dist/2ByteASR`，旧0.2.0完整移动至 `dist/before-local-cover-fonts-20260922-888d610/2ByteASR`。根启动器字节不变，沙箱外根入口实际子程序的offscreen字体自检通过；沙箱内启动器未返回的单次试验单列记录，不当作成功。安装后Build Truth零差异，23份字体/模板资源匹配。SourceSHA3f9a022d…808ff0，EXE SHA7530d72e…3d9aeb；不包含完整GIMP。未终止用户既有进程或改配置/工程，实际屏幕交互未新增验收。以下均为历史。

2026-09-22 最新：0.2.3 / 3fec45e 本地封面候选位于 `dist/local-cover-20260922/2ByteASR`，渠道 local-cover-candidate。封面入口仅用 Qt，本地模板模块随主包；历史桥接源码/资源保留但无产品启动入口，继续不捆绑完整 GIMP。静态 Build Truth 无差异，21 项封面素材/字体/模块资源哈希一致，新模块已编译；根启动器及日常 0.2.0/888d610 的 EXE/metadata 哈希未变。SourceSHA 548706eb…ad1b4d；实际候选图形入口未运行，仅定向 offscreen 检查。见 [ADR0053](../adr/0053-local-only-cover-templates.md)。以下均为历史包说明。

2026-09-22：主 spec 不再纳入 `tools/gimp-3.2.6`。桥接插件、`assets/gimp/cover-sessionrc`、应用字体、XCF/PSD 模板仍随主包；工作区配置纳入构建指纹。GIMP 由用户自行安装/选择，现有仓库测试部署保留。0.2.2 独立候选输出到 `dist/gimp-optional-20260922/2ByteASR`，不得通过构建或后续脚本覆盖根日常 `dist/2ByteASR`。实际图形未在本轮验收，静态 Build Truth 与定向无界面检查分开记录。见 [ADR0052](../adr/0052-optional-gimp-cover-runtime.md)。

该候选实际构建为 d904a71，SourceSHA ef6b3e72…e2fc63，静态 Build Truth 无差异，桥接/工作区/字体/模板15资源哈希一致，未包含完整 GIMP。根启动器、旧日常 EXE 与 metadata 的前后哈希相同。构建渠道 gimp-optional-candidate；dirty 仅既存 .v2c/，不是待提交生产代码。

2026-09-21 GIMP 候选 **bdb2560 / 0.2.1** 已构建并运行，位置 `dist/gimp-candidate-r7/2ByteASR`，尚未提升日常 `dist/2ByteASR`（仍888d610）。固定官方 GIMP3.2.6 x64 及自带 Python/GI 随 `tools/gimp-3.2.6` 部署；专用 profile/字体/插件位于封面工作区，不写个人 GIMP 设置或系统字体。`scripts/deploy_gimp_runtime.py` 校验官方安装器/源码后提取；来源、原许可、桥接 GPL 源码、GIMP 对应源归档与逐文件清单保留。此为同机部署，不声称已完成公共第三方重打包分发的全部依赖源码合规。

候选 spec 排除只被旧 Photopea 使用的 QtWebEngine Core/Widgets/Quick；既有字幕 Remotion/Chromium 保留。旧 Photopea 源码仅作历史兼容参考，不是新默认或在线转换路径。SourceSHA `d2e9ff45…534c03c`，763输入/752原文件/404编译模块与包一致。候选总计约2.282GB；旧回退包约2.069GB，不能宣称迁移后更轻。完整888d610回退位于 `dist/before-cover-gimp-20260921-888d610/2ByteASR`。用户停止后续验收；自动审批拒绝生产切换，保留候选和原入口。详细版本、验收边界及材料见 [GIMP说明](../integrations/GIMP_COVER.md)。

2026-09-21 封面第二轮已交付888d610：新增 Qt WebEngine 官方 Photopea 运行时、`third_party/cover-psd.cjs`（固定 ag-psd 31.0.2，相关许可证随包）和 `assets/cover-templates` 两份自包含 PSD/缩略图。Node 继续复用应用自带版本，无在线 npm 安装和原生 canvas 依赖。封面 PSD bundle、许可证及模板均纳入 Build Truth 源指纹；官方网页仍需联网，不把打包 WebEngine 解释成 Photopea 离线化。

实际日常包747输入/736原文件/398编译模块/1spec/4主题资源零差异，SourceSHA f2d16da7a9c8b7d8ec5de8b37f622011b987ce401b7b3e61cf9b100d8bc406a9；EXE13,169,386B/SHA ce517c6a7bf360d2124acdb980f61c7476c6a4004f770961b1f44ee6af81a56b。整包19,039文件/2,069,074,329B，旧e555197完整保存在dist/before-cover-photopea-20260921-e555197/2ByteASR；根启动器未改且实际子进程恢复/模板/导出通过。Photopea联网、缺字体与PSD兼容范围随交付说明保留。

**2026-09-21 当前日常包e555197**：本轮沿用最新437977d封面/隔离功能，新增真实时间材质节奏与主题事件指导20260921.3。独立staged构建后核验727输入/716原文件/391嵌入模块/1spec/4资源零差异；SourceSHA b84289f0d2c2ccd269cade186cd6d3588f8d457970a7130ff061ef1f25d2fc73，EXE13,110,208B/SHA ce06107c230e4e8c68a5feffd7f551acc3691be7fe9a52511eb8bd04e310c513。日常根入口实际子进程分别通过CRT6s/木刻1.5s各23门并完成导出。原437977d完整包在dist/before-theme-event-20260921-437977d，根启动器哈希未改；中间a55a4f6在before-theme-event-final-20260921-a55a4f6。源码dirty只有既存.v2c未跟踪，不含入包。作品及证据见dist/ai-theme-event-delivery-20260921，模型两次截断与实时起播交接边界必须随报告保留，不称生成稳定或播放零时延。

2026-09-21封面包沿用单一onedir规格，`cover_*`/`theme_visual_bounds` 与所有原始Python随包，静态编辑使用既有Qt/Pillow/字体资源，无额外模型运行时。构建候选使用独立dist/work路径；验证实际EXE后才将完整旧包移入回退目录并提升日常 `dist/2ByteASR`。根启动器不需修改。`TWOBYTEASR_TEST_ROOT` 在包首次导入即安装，正常根启动器保留该绝对路径，保证冻结验收不写用户QSettings及配置；普通启动不设置此变量。

**2026-09-21 历史日常包：fb88d10**。字面材质指导20260921.2与完整主体长短动效图证据进入实际日常包；SourceSHA `c36f065fc91da21b8faa2b70959c088e9a990b482783b95709755fa2f68187c8`，EXE13,046,293B/SHA `bc2ee2451e338adeeed6e35e1e8ef45d683eff984e17a2e9b141f5ad232d1560`。715输入/704原文件/382模块/1spec/4资源Build Truth零差异。独立staged构建，关闭实例检查后整目录保留99e4810至`dist/before-material-detail-20260921-99e4810`，根启动器不变。CRT v3/木刻v5是明确人工精修档案；最终根入口分别完成23项导入验证、采用、完整播放、存库/存工程、新进程重开/播放与实际成片，无新增模型生成请求或用户配置改动。交付`dist/ai-material-delivery-20260921`，包含旧/当前/精修正常速度长短对照与来源/规范化hash映射；源JSON与导入规范化hash分别记录。

**2026-09-21 前轮日常包：99e4810（已替换，历史记录）**。主题框体/认可动作保护与重开时钟修复已进入 `dist/2ByteASR`，根启动器不变。SourceSHA `beb0e296b9e46c167cf40454b30db65ccfc911a42dff25c3cf4858f62c1f958e`，EXE 13,042,206B / SHA `e80e2ca9d5e3f4cd73f2b215288865986ced1a230f6c6e5fb77da833260dae7f`。714输入、703原文件、381嵌入模块、1spec、4资源 Build Truth 零差异。安装后16391文件清单无缺失或改动，额外项仅启动日志与实际导出产生的两个webpack缓存；dirty仅既有.v2c。回退目录 `dist/before-framed-theme-20260921-ceb71a4` 及 `dist/before-framed-reopen-20260921-9c991c5`。实际生成生产者是9c991c5（新纸牌三稿均有框但美术/裁切拒绝）；99e4810仅追加时钟修复与审计诊断，真实采用/播放/保存重开/短片导出分列验证，不伪称最终包重新生成成功。作品、来源、完整长短动画与独立记录见 `dist/ai-framed-delivery-20260921`。

**2026-09-21上一轮日常包（已被本轮替代）**：生产`ceb71a442c42c7306b9221ae92862ac8e33a3839`，SourceSHA`e4add02a0ce70464df26c95a80500704413971fa69d5d4ab616f12398d80127e`；EXE13,036,174B/SHA`ff5ffea793bfc672e0d4df9fd73261815dca814d1a280f046036651a8fa14504`。沿用spec独立staged构建后保留旧整包换入，根启动器未改；713输入/702原文件/380嵌入模块/1spec/4资源安装后核对零差异。dirty=true仅既有.v2c。COLLECT对照16391实际文件零缺失零改动，2个启动日志+2个webpack缓存作为验收产生项留在最终manifest。回退`dist/before-ai-art-20260921-a59d5e6`与`dist/before-ai-art-final-20260921-0c77a4c`。最终包根入口实际全新DeepSeek生成/预览/采用/播放/保存；同包重开后真实9秒导出及独立mpv画面有证据，两个旧审计辅助错误、一次准备遮罩和美术质量限制单列，不能称全部通过。详见[本轮活动计划](../exec-plans/active/2026-09-20-ai-typography-art-direction.md)。下面有日期条目为历史包记录。

2026-09-20本轮日常包：`dist/2ByteASR/2ByteASR.exe`生产4c107c5，SourceSHA f9bfa234…73752b8e，13,013,823B，707输入/696原文件/377嵌入模块/1spec/4资源核对零差异。原启动器SHA未变且实际子进程确认此身份；旧935b15a整包保留在`dist/before-single-track-4c107c5/2ByteASR`。metadata dirty=true仅构建前既有未跟踪`.v2c/`。冻结连续51门、真实12秒阿里识别及同进程6门、根入口重启3门分列；封包后依据COLLECT清单移出93个本次生成的日志/pyc至tmp证据目录。详见[完成计划](../exec-plans/completed/2026-09-20-single-track-cut-range-frame.md)。

2026-09-20：快速分离的 `speaker_embed_worker.py` 同时纳入构建指纹、根目录原文件与 `workers/` 隔离副本；运行优先选择 workers 副本。交付 a64db1e 的688输入/677原文件/363嵌入模块核对通过，日常启动器对子进程身份单独验证。

**2026-09-20 · 时间轴识别与完成页日常包**：`dist/2ByteASR/2ByteASR.exe` 已更新，生产提交 `7ae24c038ef7f9a155d383376e062a23defb6c82`，dirty=false，674 个固定输入，SourceSHA `86808bfea2e8340f48060e636041b470c9b39536efd787b1962e4851e002a2ae`。EXE 12,905,000 字节，SHA256 `51ea7522c182b758bbd8afdd7c6b399caa8f231383a6306ecbb410d12609c4ee`；Build Truth 663 原文件 / 355 编译模块 / 1 spec / 4 主题资源零差异。根目录 `2ByteASR.exe` 实际启动后，子进程自报 packaged=true、相同提交和 SourceSHA、executable_path 指向本包；100% 的播放/拖入/完成页/直接导出通过。日常启动器会把 cwd 切到包目录，因此该次隔离验收证据位于 `dist/2ByteASR/tmp/timeline-daily-entry/`，用户配置与原工程未写入；直接包验收放仓库 tmp。上一日常包完整保留于 `dist/before-timeline-20260920/2ByteASR/`。真实模型全流程由源码入口执行，冻结 UI 回放其实际 QueueResult，不将该回放声称为 EXE 中又一次付费识别。三缩放最终状态与未完性能/人工门见 [本轮计划](../exec-plans/active/2026-09-19-timeline-recognition-speakers-delivery.md)。

**2026-09-18 · 三问题轮默认包重建入位**：staged 流程 205s（.venv-main/PyInstaller 6.22.2，dist-staging → swap）。`dist/2ByteASR/2ByteASR.exe` 生产 `a1c3577e865175b1bc0c932c9ee3e7bf3bfecae7`（**工作区全净，dirty=false**）/ SourceSHA `48f9169115dbd2664af752028637f46f408b6d542ef079507710b27f48e27d48`，644 输入；Build Truth 632 原文件/335 编译模块/1 spec/4 主题资源零差异（`tmp/flv-build-20260918/build-truth/`）。EXE 12,622,004 bytes / SHA256 `98168290c42962c41ae13673b692771f7f9399897b348bfe94babb59708a1cb7`，包 16,297 文件 / 1,624,435,970 字节。冻结验收升级为**带洞 FLV 全链**：合成 3min 单洞（150s 处 2s 联合洞）工程 → 冻结形态内 remux(MP4)→AVSyncCheck→continuous proxy（`continuous_proxy_ready` 1.2s，产物逐字节在缓存）→渐进波形（coarse/outline/partial/full）→无残留 ffmpeg→优雅退出，staged 与默认路径两跑全绿；`StudioPlaybackSource` 换绑 trace 在首个 transport tick（播放/seek）出现，暂停空转无 tick 属预期。`verify_flv_frozen_smoke` 波形完成阈值改为按工程时长推导（旧 700s 硬编码只适配 12min 模板）。旧默认包 68a328f 备份 `dist-prev-68a328f-prebuild`（16,298 文件）。

**2026-09-17 · FLV 优化副本轮默认包重建入位**：正式 staged 流程（`.venv-main`/PyInstaller 6.22.2，188 秒，`--distpath dist-staging` → `swap_staged_build.ps1`）。`dist/2ByteASR/2ByteASR.exe` 生产 `68a328f6850e62ced3a52ed8bf33251cd1b342a0` / SourceSHA `4d06643778090692edcb0a2880552b0bee0f57c741a886aa880d5984b17aed9a`，642 输入；Build Truth 630 原文件/334 编译模块/1 spec/4 主题资源零差异（`tmp/flv-build-20260917/build-truth/`），dirty=true 仅既有用户 README 修改。EXE 12,602,659 bytes / SHA256 `5ab0597a061d979209f25d0617763d05f96c90042a5a916e39fda4fa2fad663d`，包 16,295 文件/1,624,350,296 字节，ffmpeg/mpv/renderer 资产齐。冻结验收 `scripts/verify_flv_frozen_smoke.py` 三跑（staged×2+默认路径，argv 开 12min FLV 工程、LOCALAPPDATA/APPDATA 隔离）：包内 remux 0.53–0.58s（h264+aac→MP4）、全量波形 1.42–1.47s、trace 事件在 `studio-open.log`、无残留 ffmpeg、优雅退出；该脚本运行会让包目录重生 `2byteasr-startup.log/2byteasr_settings.json`（应用既有 cwd 行为，旧包同有），交付前已清回构建原貌。旧默认包 8cd1730 备份 `dist-prev-8cd1730-prebuild`（16658 文件，EXE SHA `a5ea8c7d9832…`）。注意：Git Bash 下 robocopy 参数被吞（备份出空目录），整包复制用 Python `shutil.copytree` 重做；Build Truth 需 `.venv-main`（含 PyInstaller）。

**2026-09-16 · 识别与设计独立包**：`dist/recognition-design-20260916-r1/2ByteASR/2ByteASR.exe`，0.2.0 / 生产0108cca99a10e253d3bc09c5b08eb81b9450a60a / 渠道recognition-design-acceptance。SourceSHA `464d95a79f8c2bbc9e4486820060b4d719fd90c6cd9963977726d4bd1251c690`；EXE12,589,453字节，SHA `c2bc3c78b194a444090e2e9729949682c9f8434de5377d5b837603fd2bd167bb`。640构建输入、628原文件/334模块/1spec/4主题资源一致。dirty仅用户原有历史README，默认入口未改。最终EXE1127条恢复编辑保存重开播放及普通按钮两主题新生成通过技术检查；定向重做A已应用保存重开及真实视频导出，视觉自检非用户确认。随包恢复工程、新作示例/九秒媒体、主题HTML、六秒成片、图文验收与SHA清单；整目录交付。短输入稳定性/API实际重叠/Grok实际外部取消与缺稿恢复保持未验，继承stage9旧模拟契约自检失败保留。详见[活动计划](../exec-plans/active/2026-09-16-recognition-delivery-and-design-workflow.md)。

**2026-09-16 · AI质量r5独立完整包**：`dist/user-acceptance-20260916-r5/2ByteASR/2ByteASR.exe`，0.2.0，生产75399bcc2a02d67cb738c4a036d71eb598ceb9cd，SourceSHA `efeb82ce9516259ab285b6056204fa5083ed87517f1d3e68c3da9d5596944401`。619固定输入、607原文件/322模块/1spec/4主题资源Build Truth零差异；EXE 12,541,629 bytes / SHA256 `187dbea65137137f040c7f549da76ae6c037482d21aafee1aa57cd2d203706f5`。独立dist/work构建85.651秒，dirty仅既有用户README。metadata渠道字段仍stable，不代表提升默认包。r4初次流程成功后发现长句宽度遗漏，已在r5修复重建并真实新生成（f1ce…）完成41+7项保存重开导出；不复用旧响应。随包README、Build Truth、全量比较、有限关键帧与3秒样片，默认包/启动器/用户配置不变。详见[完成计划](../exec-plans/completed/2026-09-16-ai-design-quality-and-reliability.md)。

**2026-09-16 · r3反馈修复独立包**：`dist/user-acceptance-20260916-r3/2ByteASR/2ByteASR.exe`，生产提交`eff720b45085a9513c4cede30a12ee2fbb6342fe` / SourceSHA `b615b5c372bc6077c3c77d42999810b3da28a18bc24c4658b19b70ae37f4a757`，607固定输入；595原文件/317编译模块/1spec/4主题资源Build Truth零差异。EXE12,520,328字节，SHA256 `cd676a783c9b0bc9d37ed148fe37d0f2054dfc94bbd2d69371f9854777c2e204`，复用现有环境独立构建110.140秒。metadata dirty=true仅原有用户文档修改；cac223b/f887c1e中间构建作废。完整onedir、README、verification一并保留，默认入口及r2未变。

最终eff720b进程实际点击新生成、离线片段菜单真实文件框、最后片段删除成对空行及撤销均已走通；正常UI27+4项、11组PCM、三/四字幕及4秒导出通过。新请求`40930336a41d469db7a8b5cbf0d917c7`的三稿15图被Astra全部拒绝，AI应用保存重开闭环未过；不得把新请求有返回表述成AI全功能验收通过。24文件最新复测汇总321通过，历史短cue/严格性能门未改。身份与证据见[本轮计划](../exec-plans/completed/2026-09-16-r3-user-feedback.md)。

**2026-09-16 · 用户故障独立包**：`dist/user-acceptance-20260916-r2/2ByteASR/2ByteASR.exe`，版本0.2.0，渠道`user-acceptance-20260916-r2`；生产提交`39f5249e122446d75411c6a293dfa09529ddb89e` / SourceSHA `50c4b73be4eb3ed49764271492535a3a7d6a64b103c446c0d1dc2dacc2247e94`，604输入。48文件390项相关回归通过后固定输入构建；最终包592原文件/315编译模块/1spec/4主题资源Build Truth零差异。EXE 12,507,087字节、SHA256 `160d231c1fb08581b5bf70a1880744f07ec615025a3fcebe8012faace5d75a5c`；完整目录16,278文件 / 1,460,185,637字节。构建metadata的dirty=true来自原有用户文档修改，不是未固定的生产源码。

复用现有`.venv-main`和本轮构建缓存，r2构建87.045秒；`TWOBYTEASR_BUILD_METADATA`指向的文件须命名为`2byteasr_build.json`，spec按basename复制，应用只读取该固定名字。首次误用带r2后缀名称已在首次Build Truth暴露，修正为同份metadata后才执行最终`package-*-final`验收，不把此前中止运行计为通过。各独立正常UI实例记录packaged/提交/SourceSHA，配置及单实例命名空间隔离到tmp，避免转交旧应用。

包内六门通过：三/四轨实际字幕、脱机/重链接、真实PCM Solo混音、焦点Delete与撤销重开、真实AI草稿继续应用保存、三轨实际导出。AI额外冷启动观察15秒确认完整HTML接管，最初近似LIVE预览另列限制。严格50ms连续字幕与性能四门仍失败，按用户明确授权交付独立包；默认启动器/默认包/9月15日旧验收包均保持，不push。完整onedir必须整目录保留；外层README与verification清单随包提供，详细证据见9月16日completed plan。

**2026-09-15 · 用户追加授权的独立验收包**：`dist/cli-acceptance-20260915/2ByteASR/2ByteASR.exe`，e63252812c0724c4e4a435f1106eafb53c6b0fbd / SourceSHA `f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a`（597输入）。现有spec独立dist/work/cache构建107.105秒；585原文件/309编译模块/1spec/4主题资源Build Truth零差异。EXE 12,449,874字节，SHA `eb256d0a134fbd5add78f702d28ac2c502d36267a7191e0489d3c81738a68fd3`。包内正常UI6批96条、保存新进程重开通过，新增模型调用0；字幕离线15门及删除构建缓存后复验通过。ASR旧离线夹具缺checked_ids导致模拟次数断言失败，源/包一致，见KNOWN_ISSUES。此包按用户新指令提供人工验收，短cue/重叠/严格播放/AI旧门仍未通过；随包验收说明明确列出，默认包不提升。完整onedir必须整目录保留。

**2026-09-15 · 桌面入口与完整包**：正式根 `2ByteASR.exe` 转交默认完整 `dist/2ByteASR`，本轮最终包8cd1730，SourceSHA `10e750e46b296a0f9546a30972d04d66cb06664ffb6d727430b26f0eb37bb110`，597构建输入/585原文件/309编译模块，Build Truth零差异。新增轻量CLI、现有single-instance多文件转交及统一异步媒体入口；23项相关测试通过。此包包含构建时其他并行任务代码，**不代表旧字幕/播放/AI严格门已通过**。默认旧包和启动器可从 `tmp/windows-file-workflow/default-backup/` 恢复。原生DOpus Everything Local/Global已验证范围；Listary动作配置已保存，实际菜单点击受桌面工具接口限制，计划仍active。详见 [Windows工作流](../integrations/windows-file-workflow.md)、ADR0034和活动计划。

**2026-09-12 MotionSpec/选框独立包**：`dist/motion-selection-20260912-r1/2ByteASR/2ByteASR.exe`，构建6333101，SourceSHA `0908e32bc15144b0e3f7e6009305a6a373283fa94b0699a1f54fa3e1319eacae`，575输入/563原文件/296编译模块/4主题资源Build Truth零差异。新dist/work/cache构建86.723秒；EXE12,364,332bytes，SHA256 `ac782e40ba8c6323bfb7fab71a126f4119fc50a691aa9cff5638b72930302c76`。mpv通过sub-fonts-dir使用包内同份字体，新测量和审计模块已编入。包内四DPI代表矩阵256门、全屏装饰18门通过；离线自检12过1败（2343.06px长句超过1814px，源码和旧包同失败），不能称全绿。三路/取消/完整清单最终证据见[交接](../reports/archive/2026-09-12-motion-selection/README.md)。默认入口、旧包和用户修改保持；独立包必须整目录交付。

**2026-09-12 名称/播放头/receipt 独立包，部分严格门未通过**：`dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe`，9683056，SourceSHA `be435c60a9d3b5ae9c7c637956629c71bc21a271e02a3ef61d58bba21c483bdd`。570 输入、558 原文件、293 编译模块与 4 项主题资源核对零差异；完整 PyInstaller onedir 从当前代码构建，保留 Node、浏览器、字体、FFmpeg/mpv 等资源。EXE 12,348,697 bytes，SHA256 `f0265a0f1612bda6b61056162f7e3fe1dac482fd6fdc3920e06e2bc56b8ee43d`。构建216.722秒；包内三DPI完成页、三条导出/独立完整解码、P6.2及正常取消通过，普通/静态相对r6耗时−2.33%/+2.75%，均在10%门内。实际六场景及1000段性能未全过；真实AI三稿15帧技术通过但视觉拒绝，未走应用/保存/重开。默认根启动器/默认包/用户修改的上轮README保留；不能只复制EXE。逐文件清单、SHA及失败门见[本轮交付](../reports/archive/2026-09-12-name-playhead-receipt/README.md)。

**2026-09-12 独立回归包**：`dist/cli-playhead-html-20260912-r6/2ByteASR/2ByteASR.exe`，22dce5c，SourceSHA`f8eab2f40831e90c2d3e54aa5c7ddd19d8a74222698efe594b8e9844b342e274`；557输入/545原文件/284编译模块/4资源Build Truth无差异，真实CLI、三条完整压制与完成页复验。严格性能/相位/视频PTS限制见[交付](../reports/archive/2026-09-12-cli-playhead-html/README.md)，不能称全部验收。r1–r5保留为中间包，r5的HTML提前退场判定已撤销。默认入口仍99df3e1，完整onedir不可拆分。

2026-09-12新增HTML批处理入口`renderer/render-overlays.mjs`及字体兼容层`renderer/export-browser.mjs`，均纳入Build Truth源指纹；完整renderer目录必须包含随包Chrome Headless Shell。`--caption-cli-audit <cwd/tmp目录>`在GUI前运行一次真实Codex合成字幕生成并记录包内身份，不访问私人字幕。正常入口的preset-export接受html夹具，先验预设再打开HTML工程执行完整压制与完成页截图；所有配置隔离在本轮tmp。该入口不改变分发默认目标，独立包仍须整目录保留。

**2026-09-11 预设/导出独立修复包**：`dist/preset-export-release-20260911/2ByteASR/2ByteASR.exe`对应c482ab2，SourceSHA43b30f04bf04782caf81b580c14c30b3765ce6cc44624b10836d8102e0581f80。548构建输入、536原文件、277编译模块与4额外主题资源核对零差异；正常Studio入口真实57.55秒普通/静态高级/HTML全片均通过。字体需同时随Qt和renderer/public/fonts提供，独立FFmpeg显式fontsdir不能依赖Qt注册。根默认包仍99df3e1，完整onedir目录不能只复制EXE。详见[实测交付](../reports/archive/2026-09-11-preset-export/README.md)。

**2026-09-11 当前默认入口**：根目录 `2ByteASR.exe` 是 C# 启动器，优先启动完整 `dist/2ByteASR/2ByteASR.exe`，并将子进程工作目录设为该包目录。用户已明确授权将 `caption-object-motion-20260911` 独立包提升为默认包；当前运行 99df3e1，主 EXE 12,241,924 字节，SHA256=`fa02b3b91a6e21dc623f0acadbff0b58960cef1feb3df47bda656637c0f80d60`，SourceSHA=`6300cf30ea5491fd06dc940722bb1c7f617beae7d91a488cefe779b61aa43b6e`。16,225 文件完整复制及逐文件哈希相同；默认路径 Build Truth、根入口离线 13 门及三稿真实 Studio 导入短播通过。旧默认 8f242df 与根启动器备份在 `tmp/default-exe-20260911/`。启动器不能代替 onedir 资源，移动分发仍需保留完整目录结构。下面有日期的独立包记录为历史交付，不代表当前默认版本。

2026-09-10四回归轮最新独立包为`dist/studio-four-regressions-20260910/2ByteASR/2ByteASR.exe`，运行c082108，12,177,582字节，SHA256=`b3fe309956570d2348f437f94900fe5c4ff1bb61b1760f7d28f7a514ad351bde`，SourceSHA=`eaa7c40211a0762b63ecc9c3b090332736e16e6db3831e60552511c321d2ce2f`。仅一次174.416秒构建，509输入/497原文件/259归档模块一致；包内离线自检0请求，正常入口187门通过，最长场景0.828秒静音，新增7.8秒播放硬保护。当前源码与旧默认dist/2ByteASR的8f242df不可混称；不覆盖旧目录，具体运行身份来自新EXE进程内自检与Build Truth。

2026-09-10人工确认追加的唯一独立A验收包为`dist/confirmed-speakers-20260910/2ByteASR/2ByteASR.exe`，运行a037af4，12,158,938字节，SHA256=`23f1f78fd84164f7d66dd42cd790637da3f032ce57d84f43a68fc842d088c21a`。89.839秒构建，505输入/493原始文件/258归档模块与源码一致，包内无网络Stage9自检及正常入口183项通过。此包包含内嵌快捷键与人工S03恢复，后续V3静态设计源码单独提交，不构建第二包。旧包未覆盖。

2026-09-10说话人恢复轮仅构建一次`dist/speaker-recovery-20260910/2ByteASR/2ByteASR.exe`（c5f1470）。Build Truth对该提交504输入/492原文件/258归档模块零差异，Stage9离线自检通过；正常入口105门通过不等于像素验收全过，随后确认其窄工具栏重叠。最终源码90ae0de已修正，受用户一次构建上限约束未重建，故该包不是最终HEAD全匹配交付。新`TWOBYTEASR_ACCEPTANCE_SCENARIO=speaker-workflow`沿用tmp/配置隔离守卫，经正常主窗口验证本地工具和静音短倍率状态；不会运行ASR或外部Provider。

2026-09-10新增`--asr-provider-self-test <cwd/tmp目录>`固定入口：在GUI、音视频和用户配置迁移之前运行包内离线ASR快照/缓存夹具，网络及CLI被禁用。结果写`result.json`，含包内BuildIdentity、Stage8/9实际适配器身份和cache复用。只验证本轮ASR修复，不代替完整ASR或真人验收。

> 深入安装器、冻结运行时、模型下载、环境修复时读本文。

## 分发形态（三选一，行为一致）

| 形态 | 体积量级 | 模型 | 启动路径 |
|---|---|---|---|
| Setup | ~1 GB | 否（配置窗口按需下载） | 安装到用户目录，快捷方式 |
| Lite | ~1.2 GB | 否 | 解压后 `setup_2byteasr.bat`，依赖可离线装，模型走国内镜像 |
| Portable | ~10 GB | 是 | 解压即用 |

## 关键脚本与模块

2026-09-08当前独立人工测试包为 `dist/studio-reliability-20260908-r3/2ByteASR/`（runtime `ad3dc5c97b1fbac51bdc57bc28b12484f7685e12`，442源码输入），使用独立work/dist目录保留旧包。EXE为9,533,249字节，SHA256=`6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3`；source SHA256=`11fd6e76d97dd9ba931e9f97f6920dca277068f88881d4dfe91b4d388e6444e9`。这是含配套运行库的onedir包，不能只复制EXE。

`scripts/verify_studio_build_truth.py`对比430原始文件、226个PYZ/CArchive模块递归code object（忽略机器路径）、1个构建spec，以及2个Balatro资源，均一致；包内metadata与实际EXE进程BuildIdentity/source hash相同。原始与归档模块对比存在重叠，不把二者相加冒充输入总数。当前source指纹不含所有普通assets，完整发布仍需资源清单门。固定`--studio-audio-worker`从同一冻结EXE启动隐藏单音频端点，入口先于GUI/配置/认证初始化。冻结reliability129、feedback27（含五种实际成片音频图）、providers23、live-edit102、web-clock9功能检查通过；数值门与人工gate见PROJECT_STATE和[本轮报告](../reports/archive/2026-09-studio-startup-audio-login.md)。

- `scripts/bootstrap_install.ps1` — 首装/修复主流程；`environment-lock.ps1` 锁定 Python 依赖版本；
  `repair_environment*.ps1` 配置或修复两套 GPU 环境（主流程 + MOSS）。
- `scripts/build_launcher.ps1` / `launcher/2ByteASRLauncher.cs` — C# 启动器（安装期引导、断点续装）。
- `scripts/build_desktop_exe.ps1` + `packaging/` — PyInstaller 冻结；产物 `dist/2ByteASR/`（扁平布局，
  含 PySide6、内置 Python 3.10 运行时、`renderer/` Remotion 资产、`2byteasr_build.json` 构建指纹）。
- `twobyteasr/build_identity.py` — 构建 ID；与根四文件横幅互验（详见 recognition.md 的 schema 契约节）。
- `twobyteasr/model_storage.py` / `repository_download.py` / `download_sources.py` — 模型存储与下载源
  （ModelScope / HF 国内镜像 / HF 官方并行测速选线，分片断点续传，SHA-256 校验，失败自动换源）。
- `twobyteasr/environment*.py`（probe/repair）+ `hardware.py` — 运行时环境探测与自修复
  （torch/cu 版本与 NVIDIA 驱动匹配检测等）。
- `twobyteasr/updater.py` — 应用内小型增量更新（代码/UI；不携带大体积 torch wheels）。
- API 密钥：Windows DPAPI 加密存储，绝不明文落盘、绝不入库（`.gitignore` 已封堵 secrets/密钥模式）。

## 运行时目录契约（`runtime_paths.json`，用户级）

```text
install_root   = dist/2ByteASR（冻结应用，开发机即此路径）
user_data_root = %LOCALAPPDATA%\2ByteASR（settings、Projects、SubtitleStudio、logs、cache、tmp）
model_root     = 开发机仓库内 models/（persisted；发布版在用户目录）
```

`reports/`（仓库根）与 `%LOCALAPPDATA%\2ByteASR\Projects` 是**用户任务数据**，治理/清理任务一律不碰。

## 打包验收模式（P9A 起固化）

- 2026-09-08人工反馈新增`feedback`固定验收场景，覆盖主题窗口刷新、真实适配/G操作、逐轨增益存储与成片、多轨首尾PCM和传输生命周期。由`verify_theme_track_playback_headed.py --exe ...`设置隔离环境；首次向导跳过与自动打开fixture只作用于验收子进程。
- 本轮独立包目录`dist/feedback-20260908/2ByteASR/`，旧pipeline与原包保留。仍以`2byteasr_build.json`和冻结进程内BuildIdentity核对420个源码文件指纹；不要用源码窗口结果代替包内结果。

- 2026-09-08新增固定`pipeline`验收场景，检查三轨进程解码、主时钟seek确认、性能页排版/复制、恢复图和实际成片/关停回收。继承现有临时目录与设置隔离守卫，普通启动不触发。
- 旧EXE占用时使用独立dist/work构建，不直接清理原包。本轮新包独立位于`dist/2ByteASR-pipeline/`；install_root仍由实际可执行文件位置确定。构建元数据必须名为`2byteasr_build.json`，自定义临时路径不得改变最终文件名；以EXE进程内身份与源码SHA互验。

- 打包后的问题必须在**打包 EXE 内**验证（frozen 识别有五层阻断链：DLL 冲突、ffprobe 探测、依赖门等，
  开发环境复现不了）。方式：EXE 进程内审计模块（`twobyteasr/p9a_r*_packaged_audit.py` 等）+
  EXE argv 自动开跑（带参启动直接执行指定流程，无 GUI 阻塞）。
- 历史教训：frozen 环境里 Qwen finally-torch 吞结果、路径断裂（editable 安装路径）等只存在于打包形态。
- UI/V2 可用 `studio_acceptance_audit.py` 进入正常 `QApplication.exec` 内审计。
  仅显式设置 `TWOBYTEASR_ACCEPTANCE_DIR` 时启用；输出必须位于 `cwd/tmp`，启动工程副本、
  APPDATA 和 LOCALAPPDATA 必须位于此次输出目录。启动前重定向 QSettings 与应用设置，普通启动无此行为。
  保存冷首帧/双向seek/暂停恢复/入场的PTS与音频时钟差、不同帧和实际mpv提交率，以及原生/真屏/UI截图。
- 字体资产随主包包含思源黑体 `SourceHanSansSC-Medium.otf` 和 `SourceHanSansSC-Heavy.otf`；
  正文与普通控件默认Medium，标题及主要动作Heavy，启动时注册真实字面，不依赖系统安装。

## 已知技术债

- `p64/p73b/p74*/p8*/p9a_*` 共 15 个阶段审计模块驻留 `twobyteasr/` 包内（当年为打包验收内嵌），
  应逐步收敛到单一审计框架或移入 scripts。见 `docs/KNOWN_ISSUES.md`。
- `dist-r7/`、`dist-r7b/` 是历史构建快照（已 gitignore，物理保留供对照）。


## 2026-09-20 渐变/字词修复日常包

日常dist/2ByteASR生产86ada35，SourceSHA80e7a35a…445957dc，692源输入/681原文件/366编译模块/1spec/4资源零差异；根启动器子进程、包内身份与正常退出验证通过。旧包在dist-prev-a64db1e-before-gradient-20260920。最终三档DPI、真实剃刀四秒成片、普通/渐变短导出均由冻结包完成。六分钟唯一综合导出由25730f9产生，最终仅补进度UI，九个编码模块编译代码相同，不重复长导出。详见本轮完成plan。

冻结优化级别1会移除assert；本轮验收改显式require，并由外部脚本独立核验逐条checks和子审计。审计关闭必须走应用异步清理链；不得紧接QApplication.quit。失败候选与记录保留，不能以汇总passed替代全部明细和实际GPU像素。

## 2026-09-20 AI设计包与根入口审计

本轮最终换入dist/2ByteASR，生产935b15a，SourceSHA 8248e726…574f35a，EXE SHA e919d107…72f31e80。旧86ada35与中间d83265c整包保存在dist/before-ai-design-20260920-86ada35和dist/before-ai-design-20260920-d83265c。698源码输入、687原文件、370嵌入模块、1spec、4资源零差异；安装后哈希及两次实际进程内身份均通过。新增authored_generation/authored_preview/theme_persistence/saved_theme_tasks随常规模块收集，研究项目代码与资产不入包。

根C#启动器异步启动payload并退出，child工作目录是安装目录；隔离验收通过TWOBYTEASR_INVOKER_CWD找回仓库tmp，仍核验所有写入位于隔离数据根。verify_normal_ai_entry等待实际子进程的completed结果及aboutToQuit标记，不能以启动器exit0或中间结果代替验收。窗口提前关闭视为未完成并保留已有记录。d83265c完成第三轮真实生成，但审查期间选择失败；935b15a从根入口零模型调用恢复第三轮已保存稿，完整动画/采用/保存重开/六秒导出45+7门通过。最终构建没有重新从空需求生成三稿；这一证据边界和原失败保留在活动计划。1bbbf38候选构建期输入变化导致Build Truth失败，未部署。

## 2026-09-26 Noita r3 日常提升

日常根启动器保持原路由，整体运行包为 `dist/2ByteASR`（`noita-focus-daily-20260926`）。从工作区实际源构建，保留 dirty/source SHA 身份，不能只根据提交SHA推断包内容。Build Truth覆盖863输入/852原文件/456编译模块/7主题资源且零差异；候选包及根启动器各两进程51项通过，3候选真实采用、保存重开与生产导出可用。旧运行包完整移至 `archive/2026-09-26-daily-noita-cleanup/daily-before-20260926`；原reports内容复制校验后保留在原日常路径。

历史dist/tmp清理采用内容去重ZIP卷和路径/哈希SQLite清单；独立解压SHA校验后才删除原件。重解析点只记录/解除链接，不进入目标。用户配置实际引用的GIMP工具和当前示例保留；历史文档中旧dist/tmp路径可通过归档README按原前缀恢复。

最终清理：451个计划项移除，dist/tmp保留4.26GiB；归档5卷14.24GiB，137,552份唯一内容，完整CRC/SHA及原件集合核验无差异。首轮因字体锁导致的剩余目录经逐文件继续清理，13个锁定字体残余目录移至归档locked-residue，不改变Windows字体服务。用户配置中的所有现存引用继续可达。清理后原根入口43项UI、生产成片全解码及Build Truth再次通过。回退与历史路径恢复见归档README，原清理失败/续作记录不覆盖。

2026-10-04 Studio本轮候选与根入口验收：四个normal-entry audit仅在私有test_isolation目录与Windows desktop运行，真实工程复制，不使用用户配置或进行模型下载。scripts.audit_launch_bridge由EARLY_INSTANCE_OWNER获得实际GUI进程handle，等待OS退出、检查GUIreceipt，再判断entry/root exit；根launcher早退0不等同GUI成功。startuptrace也位于该audit目录。
新daily只在fresh tmp build_release候选BuildTruth与四工作流验收后提升；旧dist整包移到本轮release previous-daily保全，源和分发完整清单逐SHA核对。root launcher本身保持字节一致，必须最终重新跑root正常入口。全source快照包括既存dirty，git提交仅本轮可隔离增量；依赖baseline上下文无法安全套HEAD的变更另存准确increment patch，不整包stage用户改动。


本轮最终提升完成：build-r4/source固定SourceSHA deb63de…5614d3/1023、EXE b648bca7…591833，候选和实际daily BuildTruth raw1006/compiled529/inputs7/assets8零差异。新17301与旧17288文件全部提升前后SHA一致，旧整包保全previous-daily，root launcher保持；四正常root场景各28/43/36/43项及entry+actualGUI各exit0。source ZIP CRC/16580文件解包SHA通过，源码仍dirty，现有第三方对应源码缺口不改。此次不重建Setup或公开发布；[身份、回执与保全](../../releases/local-studio-workflow-20261004/README.zh-CN.md)。
