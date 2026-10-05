# 2026-09 UI Polish Recovery — 持续工作日志（recovery-worklog）

> **append-only 铁律**：本文件只允许在尾部追加新 session 区块，禁止重写/删除/重排历史。
> 每个 session（含额度中断前的最后一次）都必须留下区块——"做了什么/证据在哪/下一步"。
> 模板见文末。新执行者从这里最后一区块的「Recommended next step」续起。

---

## Session 1 — 2026-09-06 · 恢复审计与文档体系搭建

- **Session Time**: 2026-09-06（HEAD=e22b082，工作区 15 文件未提交）
- **Executor**: ZCode (GLM-5.3)，角色=恢复审计员+交接文档维护者（用户指定本阶段不做产品代码修改）
- **Goal**: 建立 4 份接力文档（master/worklog/bug-matrix/guidelines），完成字体/轨道/CTA
  三线现状诊断，产出 GPT-6 执行顺序。
- **Files inspected**（只读，零产品代码改动）:
  - 文档：`AGENTS.md`、`docs/PROJECT_STATE.md`（全）、
    `docs/exec-plans/active/2026-09-05-application-ui-ux-motion-polish.md`（polish 本体 plan）、
    `docs/KNOWN_ISSUES.md`（开放项）、`docs/exec-plans/active/` 目录清单。
  - 工作区 diff 全量过目（15 文件 +135/-82），逐文件分流（master §3 表）。
  - 源码：`twobyteasr/typography.py`（全）、`font_system.py`（全）、`design/tokens.py`（全）、
    `design/control_qss.py`（全）、`design/surface_qss.py`、`design/presentation.py`、
    `theme_manager.py:79-280`（_global_qss + apply_application_theme）、
    `main_ui_theme.py`（#primary/sectionTitle/roleCard 段）、`ui.py:5071-5104`（actionBar/CTA）、
    `ui.py:544-563/8747-8775`（字体注册/app 启动序）、
    `studio_video_flow.py:1155-1350/1447-1634`（代理/layers/compositor sync）、
    `video_compositor.py:195-338/371-480`（set_composition/paintEvent 帧龄判据）、
    `studio_media_pool.py:484-507`（active_video_clips z 序）。
  - 子代理穷举（Explore）：MainWindow 全类 3368-8442 行 setStyleSheet 路径 + #primary 三条
    规则级联 + 8beb621"窗口级优先"论据证伪。
- **Changes made**: 仅新增 4 份文档（本文件 + master + bug-matrix +
  `docs/design/2026-09-ui-polish-guidelines.md`）+ PROJECT_STATE 加本 plan 指针一行。
  **无任何产品代码改动**。
- **Verification done**: 代码级证据链（行号见 master §2/§8）；子代理穷举复核 M-1 机理；
  未做 headed 截图（本阶段范围外，且用户两张新截图未随会话提供=OPEN-Q2）。
- **Screenshots / evidence**: 无新截图。历史证据引用：polish plan M1 的
  `tmp/application-polish/before/` 15 张（2026-09-05，若 tmp 未清）；五十轮
  COMPOSITION_PAINT painted=1（EXE 进程内）。
- **Problems found**（详见 bug-matrix）:
  1. 【实证】CTA 塌权重=app 级三条 #primary 级联、control_qss 最后胜（13px/500）；
     8beb621 的"窗口级优先"说明与代码不符（窗口级 APP_QSS 副本只在 SpringDialog 上）。
  2. 【实证·方向】字重体系无治理：TYPE_SCALE 无字重维度；typography.py 明文弃 Heavy 与
     用户"思源 Heavy 主视觉"诉求冲突；CN/SC 族名混用+仅随包 Heavy 单字重 OTF，
     实际命中未钉死。
  3. 【待取证】V2 播放不显示=五十轮 EXE 修复真屏未证实，残余四候选（代理无帧/alpha 吃层/
     播放态重建退化/工程数据态），trace 三分支可定位。
  4. 【实证】按钮前景三源并存（icon on_accent 固定白 vs text_on_accent vs hub 硬编码）。
  5. 【实证】导出工作台一刀切 expanding+WrapLongRows（工作区未提交）违反字段宽度语义。
  6. 工作区 15 文件分流完成：✅9 / ⚠️4 / 🔶4（有重叠，见 master §3）。
- **Open issues**: OPEN-Q1（8beb621 0px 复验矛盾，机理已明、终裁靠 Session 0 截图）；
  OPEN-Q2（用户两张新截图未到）；OPEN-Q3（open_project trace 条件改动意图）；
  BM-03 全量（V2 trace 未取）。
- **Recommended next step**: GPT-6 从 **Session 0** 开始（master §10）：
  ①工作区 ✅ 项单独 commit；②headed 抓 5 张 before 截图 + 量 CTA 实际字号（终裁 OPEN-Q1）；
  ③然后 Chunk A（Typography recovery）。

---

## 区块模板（复制以下骨架到文末追加，不要改动历史区块）

```
## Session N — YYYY-MM-DD · <主题>
- **Session Time**:
- **Executor**:
- **Goal**:
- **Files inspected**:
- **Changes made**:
- **Verification done**:
- **Screenshots / evidence**:
- **Problems found**:
- **Open issues**:
- **Recommended next step**:
```

---

## Session 2 — 2026-09-06 · Session 0 备份/探针准备，运行验证阻塞

- **Session Time**: 2026-09-06；入口与结束 HEAD=83dcdaa，原有工作区 15 文件 +135/-82；暂存区始终为空。
- **Executor**: Codex；用户明确授权「照着 Session 0 和它建议的做」。
- **Goal**: 先完成 Session 0，再进入 Chunk A 字体恢复；本次停在运行权限门，未开始产品字体修改。
- **Files inspected**: AGENTS、project-manager skill、PROJECT_STATE、active plan 状态/恢复主计划与问题矩阵/规范、VERIFICATION、Studio 架构、agy review skill；15 文件完整 diff；typography/font_system/tokens/control与surface QSS/theme_manager/main_ui_theme/themed_icons/studio_theme；原 inventory/test runner；随包 OTF name table。
- **Changes made**:
  - 15 个既有修改原样保存到 `tmp/ui-polish-recovery/session0-entry/files/`，配套 `entry.patch` 与 `manifest.json`（SHA256）。
  - `keep-checkpoint.patch` 只包含 7 个完整✅文件 + studio_export_ui 的 assets 路径/前景色 2 个 hunk；字段一刀切和全部⚠️/🔶留在工作区。
  - 新增 `scripts/verify_ui_polish_recovery_headed.py`：真实字体注册→应用字体→主题启动序；工程首页/识别页/设置/导出/快捷键五表面截图与 QFontInfo/raw face/源码哈希。全部配置/QSettings/合成内容隔离到 tmp；导出是无媒体合成 cue 的真实 widget，不作为 V2 或视频导出证明。
  - master §10 追加执行状态；BM-04/guidelines/PROJECT_STATE 纠正已过时的“on_accent 固定白”判断并标明运行阻塞。未修改任何产品代码。
- **Verification done**: 原有 Python 文件 AST 与 JSON 解析通过；新探针 AST 通过；`git diff --check` 通过。**Qt 测试 NOT RUN / headed NOT RUN / frozen NOT RUN / USER VERIFIED: NOT VERIFIED**。
- **Screenshots / evidence**: 本次无截图。静态证据与补丁在 `tmp/ui-polish-recovery/session0-entry/`；预期截图由新探针写到 `tmp/ui-polish-recovery/before/warm/`，不可把预期路径当现有证据。
- **Problems found**:
  1. `.venv-main` 存在，沙箱内 PySide6.QtCore 导入在 Shiboken DLL 被拒绝访问；不是缺 venv。
  2. 请求沙箱外运行已隔离的 `tmp/run_polish_tests.py tests/test_application_presentation.py` 被自动审批拒绝：CC Switch 代理 HTTP 403，API key 无权使用 `codex-auto-review`。未绕过拒绝，未调用其它执行通道。
  3. 选择性补丁 `git apply --cached` 被沙箱 `.git/index.lock: Permission denied` 阻止，未暂存/提交。
  4. 当前 `themed_icons.icon_role_color(on_accent)` 已等于 text_on_accent 且已有全主题测试；剩余工程卡普通态字面色在 `studio_theme.py:419`，不是 studio_hub.py。
  5. 随包 OTF name1=Source Han Sans SC Heavy/思源黑体 Heavy，name16=Source Han Sans SC/思源黑体，name17=Heavy；name2=Regular 是命名表信息，不能据此推断笔画字重。实际 Qt face 待探针。
  6. 旧 `tmp/application_polish_inventory.py` 未注册随包字体；不能沿用它的字体截图推断生产字体命中。
- **Open issues**: Session 0 的两文件基线测试、5 张 before、CTA effective font 和✅ checkpoint 均未完成。BM-01/02/03 保持 open；BM-04 只更正源码事实，不销号。
- **Recommended next step**: 修复/恢复审批代理权限并获得沙箱外 Qt/Git 执行许可后，先核对入口副本哈希与当前 diff（保留后来新增的工作），再依次：①两个指定测试分进程隔离运行；②运行新 headed 探针 `--phase before --theme warm`，实际读图并做 agy 评审；③核对选择性补丁并单独 checkpoint commit；④开始 Chunk A。不要将本次静态准备写成 Session 0 完成。

> 当前流程更新（2026-10-05）：用户已要求删除agy审美skill，后续视觉验收采用本地真实画面直接审查。旧session的next-step、评审结果与当时授权仅保留历史事实，不恢复外部图审要求。
---

## Session 3 — 2026-09-06 · Session 0 完成，进入 Chunk A
- **Session Time**: 2026-09-06；用户恢复完全访问；入口83dcdaa，✅快照6adf5a8。
- **Executor**: Codex。
- **Goal**: 完成 Session 0，再实施字体恢复。
- **Files inspected**: 原15文件哈希再次核对，无变化；测试/harness/字体和QSS调用链。
- **Changes made**: ✅选择性补丁单独提交6adf5a8（8文件66+/35-）；截图探针修正无媒体fixture与本机不稳定的额外font查询；不混入⚠️/🔶。
- **Verification done**: presentation 6/6、theme_manager 4/4；五表面Windows headed全部采集；QFontInfo显示正文400实际Heavy，CTA13px/500/styleHeavy/30px；agy字体4.5/可读性5/整体5分。
- **Screenshots / evidence**: `tmp/ui-polish-recovery/before/warm/run-20260906-201657/`（5张PNG+inventory.json）；`tmp/ui-polish-recovery/agy-before.txt`。
- **Problems found**: 前次审计只看weight遗漏真实Heavy面扩散正文；CTA高度还受后置QSS影响（非52）；额外QRawFont/exactMatch探针native AV，移除后五表面成功，此故障不能当产品回归。
- **Open issues**: BM-01/02/03/04仍未关闭；未提交⚠️/🔶保留；未跑EXE；USER VERIFIED: NOT VERIFIED。
- **Recommended next step**: 按master新Chunk A边界，先正文与Heavy标题分面、字重token化，再回归与headed对比；CTA尺寸留Chunk B。
---

## Session 4 — 2026-09-06 · Chunk A 字体恢复验证
- **Session Time**: 2026-09-06；Session 0 checkpoint=6adf5a8。
- **Executor**: Codex；按用户要求停止使用 agy skill，改用原生视觉检查。
- **Goal**: 将正文从误命中的随包 Heavy 面分离，标题/模型名保留 Heavy，并完成验证。
- **Files inspected**: typography/font_system/design tokens/surface QSS、main_ui_theme、theme_manager、studio_theme、model_workshop、studio_export_ui、ui 的标题/正文调用点；工作区分流边界。
- **Changes made**: `UI_FONT_FAMILIES` 改为 Microsoft YaHei UI/Segoe 正文栈；`TITLE_FONT_FAMILIES` 统一 Source Han SC/CN/中文 Heavy 别名；新增 `WEIGHT_SCALE`（400/500/600/700/800）；标题、工程库、识别卡模型名、工坊、导出等接入 Heavy/正文语义；新增 `tests/test_ui_typography_recovery.py` 四项测试。与原有密度/导出字段/项目流/UI 改动重叠文件仍未提交。
- **Verification done**: `py_compile` 通过；沙箱外隔离 Qt：字体恢复测试 4/4、`test_application_presentation.py` 6/6、`test_theme_manager.py` 4/4。headed after 真实 Windows Qt 全 5 张完成，QFontInfo：app/body Microsoft YaHei UI Regular 400；页面标题/模型名 Source Han Sans SC Heavy 800；Studio 区块标题 Microsoft YaHei UI Bold 600。
- **Screenshots / evidence**: `tmp/ui-polish-recovery/after/warm/run-20260906-203951/` 五张 PNG + inventory.json；before 对照 `tmp/ui-polish-recovery/before/warm/run-20260906-201657/`；原生视觉复核确认设置页说明文字与控件值不再全员粗体，识别卡模型名保留主视觉重量。
- **Problems found**: offscreen 直接 pytest 仍可能触发 Shiboken DLL 拒绝，必须沙箱外隔离执行；旧 `is_heavy` 测试 helper 仅看 styleName 会把 Qt fallback 误判，已改为有效 weight 结合 style；Chunk A 选择性 commit 尝试被自动审批代理以 stream disconnected 拒绝，未绕过，当前工作区仍未提交。
- **Open issues**: BM-01 CTA 仍 13px/500/30px（留 Chunk B）；BM-03 V2 真屏仍待 trace/用户裁定；BM-04 工程卡普通态 #1F1408 未修；BM-05/07/08/11 及所有⚠️/🔶未决；USER VERIFIED: NOT VERIFIED。
- **Recommended next step**: 在 Git 索引写权限恢复后，只暂存 Chunk A 干净文件（避免带入 model_workshop/studio_export_ui/ui 的未决 hunk）并提交；随后重跑 headed after 与 4/4 字体测试，更新 BM-02 为 verified-headed（不标 USER VERIFIED），再开始 Chunk B CTA。
---

## Session 5 — 2026-09-06 · Chunk A 提交完成
- **Session Time**: 2026-09-06；提交 `49cafc8`。
- **Executor**: Codex。
- **Goal**: 按用户明确授权，仅提交本轮 typography 修复涉及的 8 个文件。
- **Changes made**: 仅暂存并提交 `typography.py`、`font_system.py`、`design/tokens.py`、`design/surface_qss.py`、`main_ui_theme.py`、`theme_manager.py`、`studio_theme.py`、`tests/test_ui_typography_recovery.py`；提交统计 132 insertions / 35 deletions。
- **Verification done**: 暂存文件名与 `git diff --cached --check` 通过；此前字体恢复测试 4/4、presentation 6/6、theme 4/4，headed after 五表面证据已完成。
- **Screenshots / evidence**: `tmp/ui-polish-recovery/after/warm/run-20260906-203951/`。
- **Problems found**: 未决的密度、导出字段、项目流、CTA 与 Studio 其它改动继续保留在工作区，未进入本提交。
- **Open issues**: BM-01 CTA 仍留 Chunk B；BM-03 V2 真屏待 trace/用户裁定；BM-04 工程卡普通态硬编码色待处理；USER VERIFIED: NOT VERIFIED。
- **Recommended next step**: 进入 Chunk B 前，先按分流表决定是否处理 CTA；保持本提交边界，不混入其它工作区改动。

---

## Session 6 — 2026-09-06 · 选择性 UI 修复与 V2 原生呈现
- **Executor / 授权**：Codex。用户要求选择性采用MD建议，并明确不使用agy；全程以原生视觉和当前运行行为裁定。
- **Changes made**：按钮尺寸级联与主题前景 `2d47242`；导出字段语义、预设管理菜单、消除水平溢出、固定导出底栏 `9734f2e`；V2原生呈现与分槽字幕 `740dbc5`。
- **取舍**：采用影响可读性与操作可达性的修复；未照搬统一卡片宽度、密度压缩、装饰A/B、全局弹窗重构。原有7个无关产品文件修改保持未提交；不动用户工程/配置/输出。
- **Root cause**：V2早期painted=1只证明Qt绘制。真屏与合成器对照显示D3D覆盖backing store；单帧桥接验证后改为常驻native bitmap发布。视频、字幕、两种交互分槽，普通字幕在实际存在次视频时复用LIVE前景；视频离场不作废web字幕epoch。
- **Verification done**：UI30项；V2相关42项，其中round50的5项重复，合计67项不同测试通过。均为隔离Qt单文件进程。p74b增加异步就绪等待、p68更新过时层级字符串后通过，不把原失败忽略。
- **UI evidence**：`tmp/ui-polish-recovery/before/warm/run-20260906-210759/`主CTA16px/700/50px；`tmp/ui-polish-recovery/after/warm/run-20260906-211725/`1024×700导出底栏完整；slate1280×800及四主题前景回归通过。
- **V2 evidence**：最终 `tmp/ui-polish-recovery/v2/20260906-215712/` 同时存Qt/真屏/mpv图；播放三样本V1/V2与普通字幕同时可见，真实seek至不同高级cue文本正确，45%透明度、绿色视频变换框、隐藏轨道、离场、关闭验证通过。native发布p95最高3.621ms，不等同端到端fps。
- **Probe corrections**：QSettings(org,app)显式重定向INI；Qt显示后再固定逻辑尺寸以消除175%DPI首显影响；字幕位置使用ASS像素；用实际_seek入口，避免只更新UI后播放返回旧位置；高级cue预先写入fixture，避免直接修改数据绕开编辑命令导致缓存歧义。
- **Documents**：更新PROJECT_STATE、KI-19、BM-01/03/04/05/06；ADR-0006记录原生呈现边界。两份本轮实施plan移入completed。
- **Open scope**：dist仍为前轮记录41443af，本轮没有EXE重建或Fidelity导出验收；BM-03仅verified-headed。USER VERIFIED: NOT VERIFIED。总恢复计划仍active，供发行版验收及后续真实问题使用。

---

## Session 7 — 2026-09-06 · 用户验收 EXE 重建
- **授权/范围**：用户明确要求“重建exe我先验收”；构建当前工作区，不新增产品改动。
- **构建**：已完成 `scripts/build_desktop_exe.ps1 -Clean`；Git67524ea + 当前7个既有产品diff，SourceSHA256=8292b46b0523ee6ffcc18f823b196849e64e18ef08c0e07f98618d30e5ca44ab，401源码文件。
- **产物**：dist/2ByteASR，1350.3MiB；mpv、ffmpeg/ffprobe、Node、renderer/third_party均已核对。
- **旧版备份**：tmp/ui-recovery-exe/run-20260906-223429/previous-build。实际旧包元数据是c0fbbff（非文档沿用的41443af），以读取的构建指纹为准。
- **验证进行中**：源码编译通过；release hygiene因既有scripts/verify_round46_headed.py含本机路径失败，记录为公开发布前问题，不将此本地验收包称为正式发布。接下来隔离配置冷启动，核对frozen指纹及首页首帧。
- **验证结果**：真实dist EXE两次冷启动成功；最后进程166380写出的packaged=true、SourceSHA256与包内元数据一致，并到INTERACTIVE；首页真实截图已读。stderr为空。截图helper修正DPI坐标并按本次PID过滤里程碑，避免旧trace误判。
- **交付**：`dist/2ByteASR/2ByteASR.exe`；SHA256=`68cf90ea2dd31ed3eb95032d1ff8643568becf4aed1ab377999426475ae39448`。证据 `tmp/ui-recovery-exe/run-20260906-223429/smoke-result.json` 与 `frozen-home.png`。仅冷启动验收通过，V2完整打包行为由用户接下来验收；未替用户声明USER VERIFIED。

---

## Session 8 — 2026-09-06 至 09-07 · 用户四图反馈落实并重建
- **授权/取舍**：按用户新反馈增强字体与首页密度、模型排序、主要入口与轻动画、统一设置及Studio面板；原生读图，未用agy。
- **交付改动**：真实思源Medium正文/Heavy重点；64px圆润生成按钮与480ms轻过场、专门Studio入口、顶部重要按钮；
  选择器当前模型置顶，本次取消保持，缓存面板重开重置排序；应用设置纳入原高级选项；Studio去侧边距、视频功能分组。
- **V2**：Loaded后回放最新seek、首帧预热、暂停保留最近帧、恢复清预滚；音频源映射/时钟双代际清旧PCM。
  取消WM_PAINT限速和重复Qt队列、去掉整帧多余拷贝；EXE直接解原始H264，非白名单源仍代理。
- **验证**：92项不同回归全部通过；四主题真实字体、1280×800与1600×960界面；普通/高级LIVE与透明度45%、变换框、隐藏、离场、关闭通过。
  UI/同步最终冻结证据 `tmp/home-v2-exe/audit-20260907-090259/`；完整图层真屏与mpv图 `tmp/ui-polish-recovery/v2/20260907-085647/`。
- **指标/限制**：最终包复测首帧215ms、双向seek69/60ms；不同帧59.8–60.3fps，视频/音频相对项目时钟误差p95≤88/73ms，二者差≤59ms。
  同包前次090033首次播放曾48fps/视频p95落后328ms，重跑未复现，保留为KI-20；不宣称所有负载60fps或声卡外部端到端精度。
- **构建**：89961e3加6个既有产品diff，2026-09-07 08:56:19 CST，403源码文件；当前源码指纹与包内/运行时一致。
  SourceSHA256=`1a48abc9f2c7d3b1fe52e6e38297d54856fa13575f1b7a8292a529db41629ec3`。
  `dist/2ByteASR/2ByteASR.exe` SHA256=`64ed892d95c6e00b20808393b85a45d708574d84de2b7c038e80c5e29ad5d39b`；
  旧包保留 `tmp/home-v2-exe/build-20260907-085616/previous-build`。用户数据未修改；真人验收待反馈。
