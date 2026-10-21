# 2026-10-13 CTC 模型进模型工坊、0.7.0 安装包、清理本地临时目录

## Goal

1. 日语 CTC 对齐模型（`ja_ctc_aligner`）在模型工坊有下载入口：大陆可用的来源、下载后校验与实际加载验证、安装后显示“日语识别时自动使用”。
2. 把并行会话的模型下载修订（`releases/local-model-download-20261012`，已在日常 R3 / r6 里）一并带进新版本。
3. 打包 0.7.0 Setup（本地构建，不发布、不上传、不做更新清单与签名），隔离安装、升级、卸载验收。
4. 收尾清理或归档仓库内用不到的临时目录（`tmp/`、旧构建等）。

## Non-goals

- 不发布 GitHub Release、不上传附件、不改官网；不生成签名更新清单（需要发布者密钥，且用户没有要求）。
- 不改 CTC 的校正规则；不把它变成可选择的时间轴后端。
- 不动 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`；不删除并行会话仍在用的目录。

## Acceptance criteria

- 工坊“字幕时间轴”页出现“日语 CTC 对齐模型”卡；AUTO 先试 ModelScope（固定到与锁定 SHA-256 逐个相同的提交）再试 HF 官方，HF 镜像可手动选；下载后 `validate_prepared_model.py` 用内置样本实际跑 worker；状态文字不再是“接入中”。
- 版本 0.7.0：`2byteasr_version.json`、Windows 资源版本、renderer/website 包版本一致；Setup 由 `release_pipeline.py freeze` 从当前工作区快照构建，载荷扫描与 Build Truth 通过。
- 隔离安装、覆盖升级（从 0.6.5 Setup）、卸载验收通过，用户数据目录前后快照不变。
- 清理：只删除能证明不再需要的目录；归档的先核验再删；不穿越 junction。

## Current state（2026-10-13 01:10）

- 日常入口 = 候选 r6（源码 `b81f166a…`，0.6.0 测试通道）；工作区 = r6 内容 + 0.6.5 发布线文件（版本 0.6.5、组件更新程序、安装脚本等）。
- 并行会话最后一次写入 00:16，其模型下载修订已在 R3 / r6 与工作区内。

## Tasks

- [x] 核对 ModelScope 上的 `jonatasgrosman/wav2vec2-large-xlsr-53-japanese`：提交 `18a6b597…` 的 5 个必需文件 SHA-256 与锁定值逐个相同。
- [x] 依赖锁加 `modelscope_repository` / `modelscope_revision`。
- [x] 工坊卡（`auto_stage`）、`CANONICAL_MODEL_ORDER`、下载与运行库白名单、readiness 分支、参考指数缺口说明、技术说明（中/英/日）、Studio 提示文字。
- [x] `ctc_alignment.model_dir()` 不使用带“待完成”标记的目录。
- [x] 相关测试逐文件运行，与前几轮同名比较：没有本轮引入的失败。
- [x] 版本 0.7.0、发布说明草稿 `docs/releases/0.7.0.md`。
- [x] `release_pipeline.py freeze`，构建核对（载荷扫描、Build Truth、逐模块与逐文件比较）。
- [x] 隔离安装 / 升级 / 卸载验收；工坊下载入口实际验证；覆盖升级后的 0.7.0 实际窗口检查。
- [x] 文档、提交（`eff39e8c`、`bf295ab1`，之后的文档提交见 Git）。
- [x] 清理归档：盘点 → 证据压缩核验 → 移入 `archive/local-cleanup-20261013/_pending-delete`。
- [ ] 永久删除：由用户运行 `archive/local-cleanup-20261013/delete_pending.py --yes`。

## Findings

- AUTO 来源顺序是 ModelScope → HF 官方，不会自动走 HF 镜像（`repository_download.SOURCE_ORDER`）；工坊详情写的“依次尝试 ModelScope、HF 镜像与官方源”与实际不符（所有模型都如此）；本轮把这句改成实际顺序（中英日），记入已知问题。
- 主运行环境已含 `transformers 4.57.6`、`torch/torchaudio 2.11`，CTC 不需要新包；但主运行库身份包含模型清单，第一次下载 CTC 会按锁定版本新建一份主运行库（uv 缓存复用）。
- `tests/test_release_readiness.py` 的锁定模型集合原本就缺并行会话加的 `canary_qwen_tokenizer`，本轮一并补上。

## Decisions

- 不做“已安装即可选为时间轴后端”：它只做句首第二路证据，卡片新增 `auto_stage` 字段显示“已安装 · 日语识别时自动使用”，readiness 失败时显示加载未通过。
- ModelScope 固定提交而不是 `master`，与 MOSS 的做法一致（ADR 0107）。

## Blockers

- 2026-10-13 中午：推送 `build/macos-0.7.0` 到 GitHub 被本机权限规则拦下（“对外发布”类）；用户自行推送后已构建。下午的 `build/macos-0.7.0-r3` 同样需要用户推送。

## Progress

- 01:20 版本号改为 0.7.0（保留各文件换行格式）；发布说明草稿。
- 01:27 工坊入口代码与测试完成，开始跑相关测试。
- 01:42–01:50 freeze：快照 1230 个输入（源码指纹 `1990df89…`），PyInstaller、更新程序、元件清单、载荷扫描（只有已复核的 dotenv 占位）、Build Truth（零差异）、Setup `aa520192…`（1,014,090,733 字节）。与日常 r6 逐模块只差本轮 6 个模块与发布线 `ui`/`updater`，新增 `update_manifest`/`update_flow_audit`；逐文件另有 8 个 `.py` 只差换行；OpenSSL 与 0.6.5 同一份。
- 01:40 CTC 工坊下载实测（源码、隔离目录）：ModelScope 23 秒，5 个文件按锁定 SHA-256 校验；registry INSTALLED；readiness PASS（GPU）；三种来源 64 KiB 探测通过。
- 01:51–01:56 安装验收：全新安装 52 秒；0.6.5 → 0.7.0 覆盖，用户资料/模型/设置不变，移除 14 个旧程序文件；卸载只留 3 个设置文件；下载 worker 依赖闭包完整。
- 01:56–02:05 覆盖升级后的 0.7.0 实际窗口（私有桌面，身份 0.7.0 / `1990df89…`）：日语双语 24/24、日语识别 188 秒（CTC 53 条）、双语播放 2/2、角色 23/23、MCP 13/13、CTC 动作 8/8，均正常退出。资料目录快照前后一致。
- 交付：`releases/0.7.0-local/`（Setup 硬链接、SHA、README、evidence）。
- 02:08–02:15 第四轮清理（工具由第三轮派生，`archive/local-cleanup-20261013`）：75 个目标（tmp 3 个会话目录、本会话目录除 `scripts/`、`build/` 14 个候选、7 份旧 `previous-daily`、根 `Microsoft/` 缓存），无 Git 跟踪文件、无进程使用；按 inode 估计可释放 189.6GB。13 个与 `I:\movie` 原片逐字节相同的 mp4 副本、22 个运行环境内二进制不归档。证据 19,930 个文件 → 11,965 份内容 → `content-001.zip` 1.13GB，逐份解压核对；恢复抽测 163 个文件逐字节一致。`tmp/all-model-download-20261012` 整体改名被拒（字体文件夹被占用），逐层搬移 185 项，0 个文件留在原处。115 个保护文件 SHA 前后一致；资料目录快照不变。待删区 830,457 个文件、逻辑 233.5GB、559 个链接，等待用户运行删除。

## 2026-10-13 中午追加：日常换入、第三方声明、macOS DMG

用户追加：日常入口也换成 0.7.0；再打包 0.7.0 的 DMG；补第三方声明。随后授权使用 GitHub 的 macOS runner（项目有预算）。

- [x] 第三方声明：按 0.6.5 与 0.7.0 两个主程序的 PYZ 模块和载荷文件逐项比较，找出新增的 17 个发行包与 8 个转入 PYZ 的 wheel 组件；原许可文件从构建载荷复制到 `licenses/materials/frozen/`，组件目录第 605–622 条、机器索引（622 项、623 份材料）、模型表、`THIRD_PARTY_NOTICES.md`、`DISTRIBUTION-STATUS.md` 更新。
- [x] 重建 r2：`tmp/release-070/build-r2`，源码 `7ad9bbbd…`，Setup `71cbca33…`；与 r1 逐模块零差异。隔离安装/0.6.5 覆盖升级/卸载通过。
- [x] 日常换入：`dist/2ByteASR` ← r2 载荷副本（18,181 文件逐个 SHA 相同），r6 → `releases/0.7.0-local/previous-daily`；恢复脚本已放。原根入口复核：日语双语 24/24（检查工程改指向原片后）、双语播放 2/2、角色 23/23、MCP 13/13、CTC 8/8、日语识别完成（CTC 53 条）。
- [x] Mac 打包移植（本机）：`10e26156` 中 Mac 专用部分（工作流程 DMG/空工程步骤、`macos_package_dmg.py`、`verify_blank_project_macos.py`、收集与状态脚本、测试）移植；`blank_project_audit.py` 恢复 macOS 截图分支；Mac 依赖加 `mcp==2.3.0`，Mac spec 补 MCP 模块与版本读取；`macos_build.py`/`macos_package_dmg.py` 去掉写死的 0.5.0。两个过时测试替身更新（`_state_memo`、`render_settings`）；E/R 隐藏轨测试在 Mac 工作流程中排除并记入已知问题。Mac 回归 13 个测试文件在 Windows 上除平台性失败外通过。
- [x] 构建分支：`release_public_tree.py --stage tmp/release-070/mac-stage/source --base origin/main --branch build/macos-0.7.0`（r2 快照 + Mac 移植 + 工作流程用到的测试），提交 `dd715d40…`，扫描 0 项、4 项已复核（第三方许可里的作者邮箱）。
- [x] 推送（用户）并触发 `macOS arm64 experimental`：第一次 run 38347199267 因 `maximum_artifact_bytes=1073741824` 超过工作流程上限 629145600 在验证步骤退出；run 38347272526（629145600）16 分钟全部成功，DMG `736aa362…` 下载并逐字节核对。

允许推送后的命令（在仓库根）：

```
git push origin build/macos-0.7.0
gh workflow run macos-experimental.yml --repo NOTBAD314/2ByteASR --ref build/macos-0.7.0 -f source_sha=dd715d40202a2d703cb3aa9597bdc2391b0f2e3e -f run_model_smoke=false -f maximum_artifact_bytes=1073741824
```

## 2026-10-13 下午追加：PR #2 合流、r3、DMG 交付

- [x] PR #2 分析：四件事中，字体同步与压缩包忽略采用；翻译外置已被开发线取代；135 个审计模块移动不采用（128 个仍被打包版验收场景、`quick_start` 命令行、窗口检查导入；公开主线上这些入口已失效）。决定 0108；提交 `76e9692d`（贡献者署名）。
- [x] 渲染服务字体同步：只在缺失或大小不同时复制；隔离迷你目录实测与打包版实测都符合。相关测试 5 个文件通过（另 4 项失败与本次无关）。
- [x] r3：源码 `32d8342e…`，Setup `da2cf013…`；与 r2 逐模块只差仅 macOS 的空工程截图分支。隔离安装/升级/卸载通过；日常换成 r3；原根入口 5 项窗口检查全部通过。
- [x] DMG 交付：`releases/0.7.0-local/macos/`（r2 程序源码），证据 `evidence/macos-r2/`。
- [x] r3 同源 DMG：用户推送 `build/macos-0.7.0-r3`（`20528c4e`）后触发 run 38351176379，全部成功；DMG 531,678,753 字节 `af6c66e1…`，与回执逐字节一致，`.app` 内含 `populate-fonts.mjs`；已替换交付文件夹里的 r2 版。当时的命令：

```
gh workflow run macos-experimental.yml --repo NOTBAD314/2ByteASR --ref build/macos-0.7.0-r3 -f source_sha=20528c4e43ca620db259c220360c7c0f37388e9d -f run_model_smoke=false -f maximum_artifact_bytes=629145600
```

## 2026-10-13 下午追加：Mac 模型下载与识别实测；发布到 GitHub 还差什么

- [x] Mac 模型冒烟改为在 runner 上用 macOS 内置中文语音（Tingting）合成测试句，不再需要私有 SAPI 测试音（`ci-fixtures/ORIGIN.json` 标注不进公开源码）；没有中文语音时退回仓库已有的 `assets/diagnostics/speech_en.wav`，来源记入 `fixture-origin.json`；该步骤时限 12 → 20 分钟（提交 `e5759f07`）。
- [ ] 本机构建分支 `build/macos-0.7.0-r3-model`（`8471472f`，与 `build/macos-0.7.0-r3` 只差工作流程与收集脚本）待用户推送，然后运行（`run_model_smoke=true`：GUI 下载锁定的 SenseVoice、首页实际识别、进 Studio 编辑/剪切/保存重开、重启复用、导出解码）：

```
gh workflow run macos-experimental.yml --repo NOTBAD314/2ByteASR --ref build/macos-0.7.0-r3-model -f source_sha=8471472f013396d38356dfcd531dc9e5d3f1301d -f run_model_smoke=true -f maximum_artifact_bytes=629145600
```

发布前提（已核对）：v0.6.5 已公开且为 Latest，`2ByteASR-update.json` 可匿名下载（程序内更新的上一版）；签名密钥在 `%USERPROFILE%\.2byteasr-release`；`release_pipeline.py verify-source --build tmp/release-070/build-r3 --commit 20528c4e` 通过（1232 输入，0 缺 0 差，逐字节重现 `32d8342e…`），所以 `build/macos-0.7.0-r3` 这棵树就是 0.7.0 的公开源码。

发布到 GitHub 还差（按 `RELEASING.md` 顺序）：

1. 定稿 `docs/releases/0.7.0.md` 与 `0.7.0.in-app.json`：去掉“本地构建”字样，加 Mac 安装与“自行打开”说明、PR #2 贡献者致谢与合流说明（决定 0108）。
2. 0.7.0 版 GPL 附加许可文件（以作者名义，需用户确认；0.6.5 那份写明也适用于之后的版本）。
3. `feed`（`--build tmp/release-070/build-r3 --assets releases/0.7.0 --previous-manifest https://github.com/NOTBAD314/2ByteASR/releases/download/v0.6.5/2ByteASR-update.json`）：只为变化的元件打包，用发布密钥签名更新清单。
4. 程序内更新实测（`qa_update_feed.py` + `qa-local` 渠道）：隔离安装 0.6.5 → 检查更新 → 下载 → 退出时替换 → 以 0.7.0 启动，含断线/坏包等故障模式。需用发布密钥签 QA 清单。
5. `sources`（Source 与 ThirdParty-Materials 附件；0.5.0 第三方源码包沿用）、DMG 放进 `releases/0.7.0/`、`sums`、`release_signing.py sign`。
6. 公开源码：以 `20528c4e` 的树建 `release/v0.7.0`（正式提交信息），推送并把 `main` 快进到它（需用户推送）；公开线上 PR #2 的 `tests/legacy_audits/`、`catalog.json` 会被移除，在说明里解释。发布后可删除远端 `build/macos-*` 分支。
7. `upload` 建草稿并逐件核对 → 用户在 GitHub 检查后手动 Publish → `verify-public` 匿名核对。官网下载按钮自动指向新 Setup；Mac DMG 目前官网没有入口。

### 2026-10-13 14:00 后进度（用户：金钥可用、继续）

- [x] `feed`：`releases/0.7.0` 生成 4 个变化元件（app 34 MB、python-runtime 145 MB、renderer 237 MB、licenses 30 MB，共约 446 MB），assets/tools/wheels 引用 0.6.5 已公开附件；`2ByteASR-update.json` 用发布密钥（key id `21f1cb35659cfffd`）签名。
- [x] 程序内更新实测（`qa-local` 渠道，127.0.0.1，不发布）：A 0.6.5 → 0.7.0-qa.1，断线一次（每个包中途切断后续传）、识别进行中拒绝、未存工程取消/保存，退出时替换成功、新版本启动后检查通过，18,182 个文件 0 差异，模型与运行库不变，下载 447 MB。C 坏包：校验失败后拒绝并提示，程序可继续使用，仍为 0.6.5、17,432 个文件 0 差异、无文件改动或残留。（B 因我把 `--expect 0.6.5` 用错卡住，已停止该测试自己的进程并按 `expect_download_failure` 以 C 重跑。）
- [x] `sources`：`2ByteASR-Source-0.7.0.zip`（918,269,456 字节，`c1f38dda…`）、`2ByteASR-ThirdParty-Materials-0.7.0.zip`（`dec7686d…`），解压逐一核对 16,223 个文件；0.5.0 第三方源码包与 libiconv 源码沿用。按公开源码规则扫描：自有代码 0 个密钥/个人路径/个人邮箱。
- [x] 发布提交（本机，未推送）：`release/v0.7.0` = `34fda8eb`（与 `20528c4e` 同一棵树，父为公开 `main` `a48f89de`，`verify-source` 逐字节重现 `32d8342e…`）→ `48bac8e0`（只加 4 个 Mac 文件，见下）。
- [x] Mac 模型实测 run 38354453737：除模型准备外全部通过；模型工坊在 Mac 上准备 CPU 运行库时依赖检查失败——主运行库契约自说话人向量那轮起要求 `speechbrain==1.0.3`，Mac 清单没跟上，模型没开始下载。已修（`7ee6a6fb`，加契约一致性测试），并放进 `48bac8e0`。
- [ ] 用户推送 `release/v0.7.0` 后以 `source_sha=48bac8e0…`、`run_model_smoke=true` 重跑 Mac；通过后的 DMG 作为最终 Mac 安装包。
- [ ] 待用户决定：PR #2 贡献者那几行在 `renderer/service.mjs`（与 Remotion 组合运行），不在作者的 Remotion/GSAP 附加许可范围内（贡献按 CONTRIBUTING.md 是纯 GPL-3.0-only）。选项：请贡献者对 PR #2 的代码给同样的附加许可；或从 `service.mjs` 拿掉启动补字体（`populate-fonts.mjs` 是独立脚本，不受影响），需重建 r4。
- [ ] 0.7.0 版附加许可文件（草稿 `tmp/release-070/GPL-Additional-Permission-0.7.0.draft.txt`，待上项决定与用户确认）；`sums` + 签名；`upload` 草稿。

## 2026-10-13 傍晚：R3 → R4 → R5、Mac 实测时限、用户下载反馈

- [x] 发现 r3 不能发布：r3 的发布提交（`34fda8eb`/`48bac8e0`）会把公开 `main` 在 0.6.5 后写入的授权文件退回旧版——`PROJECT_LICENSE.md` 整节 Remotion/GSAP 第 7 节附加许可被删、`licenses/SOURCES.md` 少 69 行、`GPL3_ROUTE.md`/`DISTRIBUTION-STATUS.md` 回到“仍不能公开分发”。已从 `a48f89de` 同步这 4 个文件并加 0.7.0 与 PR #2 贡献者许可（`5542874f`），建 r4（程序模块与 r3 相同）。
- [x] Mac 模型实测 run 38357376453（`source_sha=48bac8e0`）在模型步骤中被工作流程的 24 分钟工作上限取消，日志（BlobNotFound）与产物都没留下；前 14 步全部成功。过去成功的 Mac 模型实测用 60 分钟上限。处理：只改工作流程的 CI 分支 `ci/macos-0.7.0-model-smoke`（工作上限 60、模型步骤 40 分钟，高于实测脚本自己的 25+10 分钟），`source_sha` 仍指发布提交，发布源码与指纹不变。
- [x] 用户反馈（RTX 4060 Laptop 8 GB，Win11 中国版）“无法下载”，截图是首次使用页的红字“当前设备还不能运行…修复 NVIDIA 驱动与 PyTorch”。原因：新安装还没有主运行库，CUDA 检查结果是 `torch_missing`，页面一律显示红字（0.6.5 与 r4 都有）；它不挡“确认组合并一键安装”。修正（`5921155f`）：看得到 NVIDIA 显卡时提示一键安装会同时装好 CUDA 版 PyTorch；看不到显卡或驱动才是红字；已有运行库的问题照旧。测试 3 项 + 原有 6 项通过，界面语言测试 18 项通过；中/英/日界面截图核对（离屏渲染，实际主题与字体）。真正的下载失败原因未知（截图没到下载那一步）。
- [x] r5 = r4 + 上项修正：`tmp/release-070/build-r5`，r5（Setup `d13d0800…81621b`，1,014,142,180 字节；源码指纹 `bada6e6b…`/1232 输入；公开发布提交 `e2c410ff`，父为公开 `main` `a48f89de`）。`verify-source` 逐字节重现；与 r4 主程序只差 `twobyteasr.ui`；载荷扫描与 Build Truth 无问题。
- [x] r5 发布附件（`releases/0.7.0`）：更新清单（app/python-runtime/renderer/licenses 共约 446 MB，assets/tools/wheels 引用 0.6.5，发布密钥签名）、`2ByteASR-Source-0.7.0.zip`（`0f62f7a5…`，解压核对 16,223 文件）、第三方材料包与固定上游源码。r3、r4 的附件移到 `releases/0.7.0-local/superseded-r3`、`superseded-r4`。
- [x] 程序内更新实测（0.6.5 → r5 QA 构建）：断线续传 + 识别中拒绝 + 未存工程取消/保存后替换，18,182 文件 0 差异，模型与运行库不变，下载 447 MB；坏包被拒、0.6.5 原样（17,432 文件 0 差异）。r4 同样的 A 组通过；r4 的坏包组因我给错参数（`--expect 0.6.5` 让审计走更新后路径）卡住，只停了该测试自己的进程，r5 用正确参数重跑通过。
- [ ] 用户推送 `release/v0.7.0-r5`（`e2c410ff`）与 `ci/macos-0.7.0-model-smoke`（`93b31b68`），然后派发 Mac 模型实测（`--ref ci/macos-0.7.0-model-smoke -f source_sha=e2c410ff… -f run_model_smoke=true -f maximum_artifact_bytes=629145600`）。
- [ ] Mac 通过后：DMG 与 GPL 附加许可文件（草稿 `tmp/release-070/GPL-Additional-Permission-0.7.0.r5.draft.txt`）放进 `releases/0.7.0` → `sums` → 签名 → `upload` 草稿 → 发布 → `main` 快进到 `e2c410ff`（用户推送）→ `verify-public`。用户 2026-10-13 傍晚已同意“没问题就更新 main、发布 0.7.0、放上 DMG 和 EXE”。

## 2026-10-13 傍晚（后）：0.7.0 发布（只发 Windows）

- [x] 用户推送 R5 分支、CI 分支与 `main`（`main` = `e2c410ff`，快进）。
- [x] Mac R5 run 38365833659（CI 分支，`source_sha=e2c410ff`）：.app、DMG（`f91695e4…`，531,640,616 字节）、拖装后新建空工程、视频帧与硬件都通过；**模型工坊在 Mac 上下载、校验、载入 SenseVoice 通过**，首页实际识别也跑完（24.5 秒、4 条字幕），但任务状态是“部分降级成功”（`degraded_success`），验收要求正常成功，所以进工作台、重启复用、导出没有执行；降级原因未查。用户决定这一版不等 Mac，先发 Windows，Mac 之后补。
- [x] GitHub Release v0.7.0（2026-10-13T08:45:30Z 发布，Latest，tag → `e2c410ff`）：14 个附件，草稿阶段逐件核对大小与 SHA-256、清单读回一致；发布后匿名核对全部下载 200、SHA-256 一致，最新更新清单 0.7.0、签名有效，引用的 0.6.5 元件也可下载。发布说明只写 Windows（`docs/releases/0.7.0.md`；含 Mac 的版本留在 `tmp/release-070/release-notes-0.7.0.with-mac.md`）。`2ByteASR-0.5.0-ThirdParty-Sources.zip`（1.28 GB）与 0.6.5 附件逐字节相同，没有重复上传，说明里直接链接 v0.6.5 的那份。
- [x] 上传：每条连接约 0.6 MB/s，Setup 与源码包并行上传约 30 分钟；一次连接中断由脚本删残档后重传。用 API 改草稿标题/说明时，没带 `tag_name` 会把草稿的标签变回 `untagged-…`，已补回 `v0.7.0` 再上传与发布。
- [x] 给测试者的 Mac 包：`releases/0.7.0-local/macos/2ByteASR-0.7.0-macos-arm64-Setup.dmg`（R5，`f91695e4…`，硬链接到 `tmp/release-070/mac-r5`）；旧的 r3 DMG（缺 `speechbrain`，模型下载必失败）移到 `superseded-r3`。
- [ ] Mac：查识别为什么是“部分降级成功”，修好后补发 DMG（已发布的 `SHA256SUMS.txt` 不改，DMG 另附校验和）；发布源码里的工作流程时限仍是 24 分钟。
- [ ] 用户“无法下载”反馈：等对方用 0.7.0 的“复制诊断”。
- [ ] 日常入口仍是 r3（与 r5 只差首次使用页与授权文件），可换成 r5；远端旧分支（`release/v0.7.0` r3、`release/v0.7.0-r5`、`ci/macos-0.7.0-model-smoke`、`build/macos-*`）可由用户清理。
