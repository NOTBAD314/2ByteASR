# macOS 追加原生构建与真实应用验收

## Goal
接续完整私有 0.5.0 输入，取得真实 Apple Silicon .app ZIP，并分别记录搬移启动、CPU 模型、Studio 实际结果。用户先授权额外两次CI，已执行两个；随后在上下文中“再追加三次CL测试吧”，接续为三个追加Mac CI上限。本任务最多五个新run，均attempt1；只在真实失败需要时使用后续槽。

## Non-goals
不恢复 Docker、Windows/冻结 VM 工作，不调用云端 AI，不改 GPL、README 主体、旧 refs、Release 或仓库可见性，不新增收费或预算。

## Acceptance criteria
- 每次先读取当次分钟/存储/零美元 Stop usage；一个 macos-15 arm64 job，60 分钟内，无矩阵、自动重跑。
- 准确记录 workflow ref/commit 与完整私有 source SHA；原开发 HEAD/index 保持。
- 固定官方媒体输入和取得摘要、keg/receipt、执行路径/摘要、架构、运行输出，不以公式声明替代安装身份。
- 真实 .app/ZIP 保留，与搬移启动、模型、Studio 各自状态区分；失败证据长期落本地。
- 必要修订普通追加私有分支，旧 push CI 暂停后恢复，不合并整条内部历史。
- 新 refs/run/artifacts 在 HANDOFF 登记，内部资源不扩入有限 C。

## Current state
五次新增运行全部结束，最新36893768101/attempt1固定61ccea07e22ba8434030a2561779da801b4ad7c4，实际媒体/app/签名/解压搬移及两路最小PATH正常启动通过；全部独立QVideoSink预览、VideoToolbox25帧与61native回归/2跳过通过。GUI依赖安装/pip check与SenseVoice五文件校验完成，但正式worker加载报No module named funasr，模型准备failed、Home/Studio未执行，整job严格failure。五份应用及诊断已全部逐GitHub digest/成员SHA/CRC保全。准确快照62本机通过/1跳过单列；不改已测试源冒充新修复，不再自动第六次。

## Tasks
- [x] 每次新额度/远端/工作流核对，前两个独立dispatch槽已使用。
- [x] 第一次追加原生运行、诊断与应用ZIP已全部入站逐摘要/CRC验证。
- [x] 第二次必要修订与执行，应用/诊断均已逐SHA保全。
- [x] 后续三次授权内按真实失败修订，第三/第四/第五全部实际结束。
- [x] 记录分阶段结果，更新状态/交接/必要有限源码。

## Verification strategy
先以每次真实 run 的 workflow-identity、媒体回执、app构建/归档/搬移/启动回执判定；下载 artifact 后校验 API digest、ZIP CRC、成员 SHA。必要本地定向测试清除 AI 凭据并隔离用户配置，只作为回归证据，不替代 Mac 原生结果。

## Findings
历史失败及本地修订详见 completed/2026-10-01-macos-media-native-r2.md。旧 run 通过项不移植至新 source。

## Decisions
本轮沿用原分支 codex/macos-desktop-0.5.0-20261001，第一槽使用 e132；不存在新推送需求时不暂停旧 CI。每次 dispatch 用独占 guard，不对不明响应重复 POST。

## Blockers
模型加载失败，中文Home/Studio缺真实ready前置；worker完整解释器路径未记录。代码候选resolve追随Mac venv Python符号链接可能丢失venv身份为待验证推断。五次授权槽已全部使用，不自动第六次；本轮真实app/搬移启动与可交付证据仍完成收尾。

## Progress
2026-10-01 15:40 UTC：建立本轮计划，开始读取当次额度。

2026-10-01 15:42 UTC：认证账单本次显示20.7/2000分钟、存储0/0.5GB（取整），Actions预算0美元且Stop usage=Yes；两个60分钟Mac任务最坏1200计费分钟，两个2GiB/24小时产物的月平均0.1432GB+0.05预留低于免费范围，第二槽仍须重新读取。第一次追加run36886410053/attempt1/job110450752189已实际接受，workflow/source均e132fda98f284928771e8a7c2e3bf6f77773d275，--ref专用分支。没有新增推送，main/旧CI状态保持。

2026-10-01 15:56 UTC：第一槽真实媒体/CPU运行库/arm64 app/外部动态库/签名/Unicode解压搬移均通过，真实ZIP472737139bytes/SHA1db0f5ebfcde6194a57e09d1c2a9f9be6888d21d61d0ce6cc81c318fe2e8f7fe。正常启动 open返回0却无应用回执，原因未确证；模型/Studio此前置不满足未执行。QVideoSink真帧、暂停seek、中文字栅格/合成通过，焦点断言失败后后续速率/EOF没跑；硬件VideoToolbox实际探针通过，原生回归step通过。第二槽修订：对macOS -psn参数健壮解析（尚非确证根因），窗口激活/实际文本框点击、独立键盘失败不跳过播放探针；两种搬移入口分别严格取得应用回执并保留内部启动日志。57本机定向通过1跳过，不替代第二槽原生结果。

2026-10-01 16:07 UTC：第二槽run36888709835/attempt1/job110458561877，workflow/source同为e0a4994cae658d657705921a90a510837e741c17。真实ZIP472740482bytes/SHAf42680e1c6efed9fe4bdb6be858e12a93a64ebed7d700acd8613099049f50ffa；媒体/构建/签名/搬移仍通过，启动失败。两路日志确证正常主窗口构建ModelWorkshopPage._refresh_detail的badge字典缺platform_unavailable，抛KeyError；-psn不是本次已证实根因。焦点/QWE/速率/EOF/seek等已过，Qt Replace标准绑定无Mac配置导致默认Command-H与原生断言失败。模型/Studio未执行。两份ZIP分别下载保全，第二份入站进行中。用户追加三个CI额度，本地定点补状态徽标与无Qt Replace时Option-Command-F回退，再固定下一输入，零付费边界不变。

2026-10-01 16:15 UTC：第三槽run36890647270/attempt1/job110465116137，准确source/workflow均5a499d6e75a4c2251bd610dfc7046e1661a7d78e，5文件普通追加父e0，main不变，旧push CI暂停后恢复active。Qt6.9.2官方qkeysequence.cpp明确Replace的Mac列为(none)，采用仅此标准缺省时Ctrl+Alt+F显式回退；真实ModelWorkshopPage构造回归防KeyError，准确冻结源码59通过1跳过。认证账单本次31/2000min、Actions应付0、存储0/0.5GB取整，预算0且StopYes；既有两份957994885bytes和三个2GiB/1day最坏月均约0.246681GB，加0.05预留低于0.5GB。显示延迟与取整不隐藏；后续每次重核额度，不自动重跑。

2026-10-01 16:25 UTC：第三槽最终failure，但媒体/真实app/签名/解压搬移、全部QVideoSink预览及硬件通过。真实ZIP472739360bytes/SHAe731bd3fa602db12c05fb81765ef1e73979c2466d4412bb7365e4b08ce9f6776，诊断已入站、应用下载中。两路应用result都passed、MainWindow和GuidedSetupDialog可见、资源完整，启动进程却75秒超时。准确代码是app.exit在同步首次wizard.exec内退出后run_desktop_app又进入外层app.exec，日志停在正常入口，模型/Studio未执行。QA修订先正常reject模态再排队退出外层；真实嵌套Qt事件循环回归通过，超时保留可见应用回执但仍失败。完整桌面QA用实际Escape取消首次向导，再做普通工坊点击准备，不注入模型或识别结果。61本机定向通过1跳过。准备第四槽，旧失败不改写为正常启动全通过。

2026-10-01 16:30 UTC：第四槽run36892355738/attempt1/job110470838398，source/workflow同ce9874df，4文件普通追加父5a；旧push CI恢复active。当次Actions应付0、gross1.36全折扣，预算0StopYes，显示31/2000min有延迟；三个实际1437468366bytes与剩余两个2GiB/1day最坏月均约0.191061GB，加0.05预留低于0.5GB。媒体再通过，CPU准备进行中；其余不得提前宣称通过。第三次实际XML为60测试/58通过/2平台跳过；本机59/1单列。已有两份app逐SHA/CRC保全，第三份入站中。

2026-10-01 16:37 UTC：第四槽最终failure；真实app472742513bytes/SHA0b817f5fd22dc889bf6eefb93aaa594a24b7827bca2168329f315c7bc5cb3e83保留，媒体/签名/搬移/全部预览/硬件与60native回归+2跳过通过。两路仍75秒超时，但实际MainWindow/资源passed保存在失败回执内；未执行模型/Studio。真实SpringDialog的done有异步关闭动画，自定义exec须finished才退出；先reject便马上排队app.exit仍过早。原标准QDialog回归不足，换成真实SpringDialog后复现1失败/60通过/1跳过，原失败XML/日志已保全；等待所有实际finished后退出修订通过，新真实GuidedSetupDialog+QTest Escape取消/异步回执测试通过，完整62本机通过1跳过。准备第五且最后授权槽，不重复第四源码、不放宽超时门。

2026-10-01 16:40 UTC：第五且最后授权run36893768101/attempt1/job110475545964，source/workflow同61ccea07e22ba8434030a2561779da801b4ad7c4，3文件普通追加父ce9874，旧push CI恢复active。精确快照62本机通过1跳过；两次新增+三次后加全部已使用，不能自动再dispatch或rerun。认证当次Actions应付0/预算0StopYes，display31/2000min与0/0.5GB有延迟/取整，gross1.36/discount1.86异步刷新如实保留。已知前四短job<30实分钟与最后600计费分钟上界仍在2000内；四份实际1916950000bytes加最后2GiB/1day最坏月均约0.135481GB+0.05预留低于0.5GB。完整数据/guard登记；结果仍待本run回执。

2026-10-01 16:54 UTC：第五最终failure，实际ZIP472740506bytes/SHA860d351369eec2583d7b89387d50a4304310176fe5dd7c4185d736f1f7914cd6先归档并已上传；诊断已入站，应用下载中。两路正常入口均应用资源/可见MainWindow回执passed且退出0，最小PATH不含Homebrew/构建venv/源码；全部预览和硬件通过，native XML63tests/61passed/2skipped。真实GUI工坊冷安装funasr1.4.1等依赖、pip check通过，五模型文件校验完成；加载worker ModuleNotFoundError，模型failed，Home/Studio未执行，没有注入或新AI调用。真实Mac失败界面/主窗口像素已查看。前四app全部已入站/成员SHA/CRC通过，原失败保留。终账单310/2000min、Actions应付0、预算0StopYes，存储0/0.5GB有取整；远端仍private/main不变/专用61、三workflowactive，原HEAD/index保持。有限C只准备最新允许清单内源/测试/说明，内部包/完整输入/样本/新refs不扩入。


收尾：五个实际运行与五份app/诊断全部本地保全；最新472740506bytes/SHA860d3513…14cd6正常搬移启动通过，模型failed、Home/Studio未执行。新有限C2474载荷/2477成员、12更新1新增0移除、139链接/CRC/成员SHA与审阅8e400608的2474原blob通过，原Caf4fc2c2保持；GPL/第三方声明与资源排除沿用。HANDOFF/BUILD_VALIDATION/MEDIA_FINDINGS/MODEL_FAILURE/REMOTE_OBJECTS/完整私有bundle/最终远端与账单回执齐全。此计划按有界五次授权的实际结果完成交接，Mac产品模型/Studio开放项保留KNOWN_ISSUES，不宣称全流程完成，不自动追加CI。
